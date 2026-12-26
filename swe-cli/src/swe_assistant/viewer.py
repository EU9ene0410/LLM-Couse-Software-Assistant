"""Read-only experiment dashboard and self-contained, portable case exports."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path

from .reporting import Recorder, selected_runs, now


# Only display fields are exported. In particular, never serialize raw hidden test
# output, credentials, provider configuration, initial snapshots or model messages.
RUN_FIELDS = (
    "task_id", "run_id", "batch_id", "experiment_id", "source", "mode", "provider", "model",
    "response_model", "status", "resolved", "simulated", "started_at", "calls", "repairs",
    "reflections", "test_runs", "tool_calls", "duration", "total_duration", "independent_duration",
    "input_tokens", "output_tokens", "cached_tokens", "estimated_cost_cny",
)
EVENT_FIELDS = {
    "reflection": ("phenomenon", "root_cause", "hypothesis", "summary"),
    "stagnation_detected": ("streak", "unchanged_files"),
    "regression_check": ("state", "failed_ids"),
    "mutation_evaluation": ("score", "status", "killed", "valid", "excluded"),
    "finished": ("status",),
    "independent_evaluation": ("resolved",),
}
PATCH_LIMIT = 64_000


def _counts(result):
    return {key: result[key] for key in ("ok", "collected", "passed", "error_kind") if key in result}


def _failure(ev):
    # A single pytest diagnostic is enough. Do not forward arbitrary output.
    lines = (str(ev.get("stdout", "")) + "\n" + str(ev.get("stderr", ""))).splitlines()
    for prefixes in (("FAILED ", "ERROR "), ("E   ", "SyntaxError:", "ImportError:", "ModuleNotFoundError:")):
        for line in lines:
            if line.lstrip().startswith(prefixes):
                return line.strip()[:280]
    ids = ev.get("failed_ids")
    return str(ids[0])[:280] if isinstance(ids, list) and ids else ""


class Timeline:
    """Project local audit records into the same public steps live and on replay."""
    def __init__(self, *, studio=False):
        self.studio = studio
        self.events = []
        self.revisions = []
        self.pending = {}
        self.model = None
        self.failed = False

    def observe(self, ev):
        event = ev.get("event")
        if event == "tool_call":
            args = ev.get("arguments")
            args = args if isinstance(args, dict) else {}
            name = ev.get("name")
            if name == "run_tests":
                step = {"event": "test"}
            else:
                step = {"event": event, "name": name, "path": str(args.get("path", ""))[:1024]}
            self.pending[ev.get("id")] = (step, args)
            self.events.append(step)
        elif event == "tool_result":
            step, args = self.pending.pop(ev.get("call_id"), ({}, {}))
            if not step and "collected" in ev:  # Older controller-initiated tests
                step = {"event": "test"}
                self.events.append(step)
            if not step:
                return
            step["ok"] = ev.get("ok")
            if step["event"] == "test":
                step.update(_counts(ev))
                self.failed = not ev.get("ok")
                if self.failed:
                    step["failure"] = _failure(ev)
            elif not ev.get("ok"):
                step["error_kind"] = ev.get("error_kind", "")
            elif step["name"] == "apply_patch":
                revision = {k: str(args.get(k, ""))[:6000] for k in ("path", "old", "new")}
                if self.failed:
                    self.revisions.append(revision)
                if self.studio:
                    step["before"] = revision["old"][:400]
                    step["after"] = revision["new"][:400]
        elif event in EVENT_FIELDS:
            if event == "finished":
                if self.model is not None:
                    self.model["ok"] = False
                for step, _ in self.pending.values():
                    step.update(ok=False, error_kind="interrupted")
            self.events.append({"event": event, **{k: ev[k] for k in EVENT_FIELDS[event] if k in ev}})
        elif self.studio and event == "model_request":
            self.model = {"event": "model", "call": ev.get("call")}
            self.events.append(self.model)
        elif self.studio and event in ("model_response", "api_error") and self.model is not None:
            usage = ev.get("usage")
            usage = usage if isinstance(usage, dict) else {}
            self.model.update(ok=event == "model_response" and ev.get("finish_reason", "stop") in ("stop", "tool_calls"),
                              input=usage.get("input"), output=usage.get("output"))
            self.model = None
        elif self.studio and event == "repair":
            self.events.append({"event": event, "count": ev.get("count"), "kind": ev.get("kind"),
                                "path": ev.get("path")})


def _details(directory: Path, *, studio=False):
    timeline = Timeline(studio=studio)
    detail = {"requirement": "", "kind": "", "events": timeline.events, "revisions": timeline.revisions,
              "patch": "", "warnings": []}
    patch = directory / "changes.patch"
    if patch.is_file() and not patch.is_symlink():
        with patch.open(encoding="utf-8", errors="replace") as stream:
            text = stream.read(PATCH_LIMIT + 1)
        detail["patch"] = text[:PATCH_LIMIT]
        if len(text) > PATCH_LIMIT:
            detail["warnings"].append("补丁仅显示前 64,000 个字符")
    path = directory / "events.jsonl"
    if not path.is_file() or path.is_symlink():
        detail["warnings"].append("缺少可读取的事件日志")
        return detail
    with path.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            try:
                ev = json.loads(line)
            except ValueError:
                ev = None
            if not isinstance(ev, dict):
                if "部分事件无法读取" not in detail["warnings"]:
                    detail["warnings"].append("部分事件无法读取")
                continue
            event = ev.get("event")
            if event == "started":
                task = ev.get("task") or {}
                requirement = str(task.get("requirement", "")).strip()
                detail["requirement"] = requirement[:4000]
                if len(requirement) > 4000:
                    detail["warnings"].append("仅显示需求前 4,000 个字符")
                detail["kind"] = task.get("kind", "")
            else:
                timeline.observe(ev)
    return detail


def _batch_summary(batch, rows):
    subset = [r for r in rows if r.get("batch_id") == batch["batch_id"] and r["simulated"] == bool(batch.get("simulated"))]
    costs = [r.get("estimated_cost_cny") for r in subset]
    return {
        "batch_id": batch["batch_id"], "mode": batch["mode"], "planned": len(batch["task_ids"]),
        "simulated": bool(batch.get("simulated")), "model": batch.get("model") or (subset[0]["model"] if subset else ""),
        "provider": batch.get("provider") or (subset[0]["provider"] if subset else ""),
        "solved": sum(r.get("resolved") is True for r in subset),
        "cost_cny": round(sum(costs), 6) if costs and None not in costs else None,
        "unknown_costs": costs.count(None),
    }


def render_dashboard_html(runs_dir: Path, *, batches_only: bool = False, batch_ids: list[str] | None = None,
                          run_id: str | None = None) -> str:
    directories = {}
    rows, batches, errors = selected_runs(runs_dir, batches_only, batch_ids, directories=directories)
    if run_id is not None:
        rows = [r for r in rows if r["run_id"] == run_id]
        if not rows:
            raise ValueError("当前筛选范围内未找到指定 run_id，请使用完整编号")
        batches, errors = [], []
    cleaner = Recorder(runs_dir)
    records = []
    for row in rows:
        record = {key: row.get(key) for key in RUN_FIELDS}
        record["reserved"] = row.get("model_backend") == "reserved"
        record["dev"] = _counts(row.get("dev_tests") or {})
        record["independent"] = _counts(row.get("independent_tests") or {})
        record.update(_details(directories[row["run_id"]]))
        records.append(record)
    data = {"generated_at": now(), "single": run_id is not None, "error_count": len(errors),
            "batches": [_batch_summary(b, records) for b in batches], "runs": records}
    payload = json.dumps(cleaner.clean(data), ensure_ascii=False, allow_nan=False)
    payload = payload.replace("</", "<\\/").replace("<!", "\\u003c!")
    template = Path(__file__).with_name("dashboard.html").read_text(encoding="utf-8")
    return template.replace("__SWE_DATA__", payload, 1)


def export_dashboard(runs_dir: Path, output: Path, *, batches_only: bool = False, batch_ids: list[str] | None = None,
                     run_id: str | None = None) -> Path:
    html_text = render_dashboard_html(runs_dir, batches_only=batches_only, batch_ids=batch_ids, run_id=run_id)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html_text, encoding="utf-8")
    return output


def serve_dashboard(runs_dir: Path, *, host: str = "127.0.0.1", port: int = 8765,
                    batches_only: bool = False, batch_ids: list[str] | None = None,
                    run_id: str | None = None):
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("可视化服务仅允许绑定本机回环地址（127.0.0.1 / localhost）")
    if not (1024 <= port <= 65535):
        raise ValueError("端口必须在 1024～65535 之间")

    if run_id is not None:
        render_dashboard_html(runs_dir, batches_only=batches_only, batch_ids=batch_ids, run_id=run_id)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in {"/", "/index.html"}:
                self.send_response(404)
                self.end_headers()
                return
            body = render_dashboard_html(runs_dir, batches_only=batches_only, batch_ids=batch_ids, run_id=run_id).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    with HTTPServer((host, port), Handler) as server:
        server.serve_forever()
