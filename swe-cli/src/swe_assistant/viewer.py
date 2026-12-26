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


def _details(directory: Path):
    detail = {"requirement": "", "kind": "", "events": [], "revisions": [], "patch": "", "warnings": []}
    events = detail["events"]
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
    pending = {}
    failed = False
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
            elif event == "tool_call":
                args = ev.get("arguments") or {}
                if not isinstance(args, dict):
                    args = {}
                call = {"event": event, "name": ev.get("name"), "path": args.get("path", "")}
                pending[ev.get("id")] = (call, args)
                if call["name"] != "run_tests":
                    events.append(call)
            elif event == "tool_result":
                call, args = pending.pop(ev.get("call_id"), ({}, {}))
                if call:
                    call["ok"] = ev.get("ok")
                if call.get("name") == "run_tests" or (not call and "collected" in ev):
                    failed = not ev.get("ok")
                    entry = {"event": "test", **_counts(ev)}
                    if failed:
                        entry["failure"] = next((s[:280] for s in ev.get("stdout", "").splitlines()
                                                 if s.startswith(("FAILED ", "ERROR "))), "")
                    events.append(entry)
                elif failed and ev.get("ok") and call.get("name") == "apply_patch":
                    # A final unified patch alone loses edits to newly generated tests.
                    detail["revisions"].append({k: str(args.get(k, ""))[:6000] for k in ("path", "old", "new")})
            elif event in EVENT_FIELDS:
                events.append({"event": event, **{key: ev[key] for key in EVENT_FIELDS[event] if key in ev}})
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
