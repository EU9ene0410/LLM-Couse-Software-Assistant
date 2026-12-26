import json
from dataclasses import asdict
from pathlib import Path

from typer.testing import CliRunner

from swe_assistant.cli import app
from swe_assistant.datasets import write_json
from swe_assistant.models import RunResult
from swe_assistant.viewer import render_dashboard_html


def payload(html):
    return json.loads(html.split('id="payload" type="application/json">', 1)[1].split("</script>", 1)[0])


def record(root, key, *, simulated=False):
    directory = root / ("batch-" + key) / ("directory-" + key)
    row = RunResult("task/" + key, key, "agent", "mock" if simulated else "qwen", "fixture", "custom",
                    simulated=simulated, status="completed", resolved=True, batch_id=key,
                    independent_tests={"ok": True, "passed": 1, "collected": 1, "stdout": "PRIVATE_TEST"},
                    config={"api_key_env": "PRIVATE_CONFIG"}, environment={"executable": "PRIVATE_PATH"})
    write_json(directory / "result.json", asdict(row))
    write_json(directory.parent / "batch.json", {"batch_id": key, "mode": "agent", "simulated": simulated,
               "task_ids": [row.task_id, "unattempted"], "run_ids": [key]})
    return directory


def test_single_index_and_planned_denominators(tmp_path, monkeypatch):
    for key in ("a", "b", "c"):
        directory = record(tmp_path, key, simulated=key == "c")
        (directory / "changes.patch").write_text("diff-" + key)
        write_json(directory / "workspace" / "result.json", {"task_id": "ignore"})
    calls = []
    original = Path.rglob

    def counted(self, pattern, *args, **kwargs):
        calls.append(pattern)
        return original(self, pattern, *args, **kwargs)

    monkeypatch.setattr(Path, "rglob", counted)
    data = payload(render_dashboard_html(tmp_path))
    assert calls.count("result.json") == 1
    assert data["error_count"] == 0
    assert {r["run_id"]: r["patch"] for r in data["runs"]} == {k: "diff-" + k for k in "abc"}
    assert all(b["planned"] == 2 and b["solved"] == 1 and b["cost_cny"] is None for b in data["batches"])
    assert sum(r["simulated"] for r in data["runs"]) == 1


def test_cli_export_one_case_hides_unrelated_records_and_private_fields(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "private-key-12345")
    root = tmp_path / "runs"
    directory = record(root, "chosen")
    record(root, "unrelated")
    events = [
        {"event": "started", "task": {"kind": "fix", "requirement": "修复边界", "initial_files": {"secret": "PRIVATE_FILE"}}},
        {"event": "tool_call", "name": "run_tests", "id": "one", "arguments": {}},
        {"event": "tool_result", "call_id": "one", "ok": False, "passed": 1, "collected": 2,
         "stdout": "PRIVATE_TRACE\nFAILED tests/test_a.py::test_x"},
        {"event": "tool_call", "name": "apply_patch", "id": "two",
         "arguments": {"path": "a.py", "old": "return 0", "new": "return 1"}},
        {"event": "tool_result", "call_id": "two", "ok": True},
        {"event": "model_response", "content": "PRIVATE_RESPONSE"},
        {"event": "independent_evaluation", "resolved": True, "outcome": {"stderr": "PRIVATE_ERROR"}},
    ]
    (directory / "events.jsonl").write_text("\n".join(map(json.dumps, events)) + "\n{bad")
    (directory / "changes.patch").write_text("</script><script>alert(1)</script>\nprivate-key-12345")
    out = tmp_path / "one.html"
    args = ["view", "--runs-dir", str(root), "--export", str(out), "--run-id", "chosen"]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.exception
    html = out.read_text()
    data = payload(html)
    assert data["single"] and data["batches"] == []
    row, = data["runs"]
    assert row["requirement"] == "修复边界" and row["kind"] == "fix"
    assert row["events"][0]["failure"] == "FAILED tests/test_a.py::test_x"
    assert row["revisions"] == [events[3]["arguments"]] and row["warnings"]
    assert all(word not in html for word in ("PRIVATE_", "unrelated", "private-key-12345", "</script><script>alert"))
    for invalid in (args[:-1]+["cho"], args+["--batch-id", "unrelated"]):
        failed = CliRunner().invoke(app, invalid)
        assert isinstance(failed.exception, ValueError) and out.read_text() == html


def test_export_skips_links_and_rejects_failed_patch_as_evidence(tmp_path):
    directory = record(tmp_path, "chosen")
    secret = tmp_path / "private"
    secret.write_text("OUTSIDE_SECRET")
    (directory / "changes.patch").symlink_to(secret)
    events = [{"event": "tool_result", "ok": False, "collected": 1, "passed": 0},
              {"event": "tool_call", "name": "apply_patch", "id": "x", "arguments": {"old": "never applied"}},
              {"event": "tool_result", "call_id": "x", "ok": False}]
    (directory / "events.jsonl").write_text("\n".join(map(json.dumps, events)))
    html = render_dashboard_html(tmp_path)
    assert "OUTSIDE_SECRET" not in html and "never applied" not in html
    assert payload(html)["runs"][0]["revisions"] == []


def test_tdd_demo_uses_mock_and_real_gate(tmp_path, monkeypatch):
    from swe_assistant.models import ToolResult
    from swe_assistant.sandbox import DockerSandbox

    node = "tests/test_regression.py::test_singleton"
    runs = []

    def check(self, workspace, **kwargs):
        runs.append((workspace / "solution.py").read_text())
        if len(runs) == 1:
            return ToolResult("", False, error_kind="failed_tests", exit_code=1, collected=1, failed_ids=[node])
        return ToolResult("", True, exit_code=0, collected=1, passed=1, passed_ids=[node])

    monkeypatch.setattr(DockerSandbox, "run", check)
    result = CliRunner().invoke(app, ["demo", "--case", "tdd", "--runs-dir", str(tmp_path)])
    assert result.exit_code == 0 and "verified" in result.output
    assert len(runs) == 2 and "lo < hi" in runs[0] and "lo <= hi" in runs[1]
    row, = payload(render_dashboard_html(tmp_path))["runs"]
    assert row["simulated"] and row["provider"] == "mock"
    assert [e["state"] for e in row["events"] if e["event"] == "regression_check"] == ["reproduced", "verified"]
