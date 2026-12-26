"""Browser entry, offline tasks and protections for local web submissions."""
from http.client import HTTPConnection
from io import BytesIO
import errno
import json
import socket
from threading import Event, Thread
from unittest.mock import MagicMock
from zipfile import ZipFile

import pytest
from typer.testing import CliRunner

from swe_assistant import cli, web
from swe_assistant.costs import estimate_cny
from swe_assistant.models import ModelResponse, ToolCall, ToolResult
from swe_assistant.providers import ScriptedModel


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setattr(web.DockerSandbox, "check", lambda self: (True, {}))
    instance = web.Studio(cli.ASSETS, tmp_path / "runs")
    yield instance
    instance.close()


def wait(studio):
    studio.worker.join(5)
    assert not studio.worker.is_alive()
    return studio.snapshot()


def test_desktop_default_and_explicit_browser_options(monkeypatch, tmp_path):
    calls = []
    desktop = MagicMock()
    monkeypatch.setattr(cli, "launch_desktop", desktop)
    monkeypatch.setattr(cli, "serve_web", lambda *args, **kwargs: calls.append((args, kwargs)))
    runner = CliRunner()
    assert runner.invoke(cli.app, []).exit_code == 0
    desktop.assert_called_once_with(cli.ASSETS, cli.ROOT / "runs")
    assert runner.invoke(cli.app, ["desktop", "--runs-dir", str(tmp_path)]).exit_code == 0
    desktop.assert_called_with(cli.ASSETS, tmp_path)
    assert runner.invoke(cli.app, ["web", "--port", "8800", "--runs-dir", str(tmp_path), "--no-open"]).exit_code == 0
    assert calls == [((cli.ASSETS, tmp_path), {"port": 8800, "open_browser": False})]
    assert runner.invoke(cli.app, ["web", "--port", "70"]).exit_code != 0
    assert runner.invoke(cli.app, ["--help"]).exit_code == 0 and len(calls) == 1 and desktop.call_count == 2


def test_automatic_open_only_after_successful_bind(monkeypatch, tmp_path, capsys):
    listener = MagicMock(origin="http://127.0.0.1:15763")
    listener.serve_forever.side_effect = KeyboardInterrupt
    occupied = OSError(errno.EADDRINUSE, "busy")
    bind = MagicMock(side_effect=[occupied, listener, listener, occupied])
    launch = MagicMock()
    monkeypatch.setattr(web, "LocalServer", bind)
    monkeypatch.setattr(web.webbrowser, "open", launch)
    web.serve_web(cli.ASSETS, tmp_path)
    assert [call.args[1] for call in bind.call_args_list] == [8766, 0]
    assert listener.origin in capsys.readouterr().out
    web.serve_web(cli.ASSETS, tmp_path, port=15763, open_browser=False)
    with pytest.raises(OSError):
        web.serve_web(cli.ASSETS, tmp_path, port=8766)
    launch.assert_called_once_with(listener.origin + "/", new=2)
    assert listener.serve_forever.call_count == 2


MANUAL = {"kind": "generate", "requirement": "实现 average(values)", "provider": "deepseek",
          "entry_point": "average", "confirm": True}


@pytest.mark.parametrize("patch", [
    {"confirm": False}, {"confirm": 1}, {"kind": "other"}, {"requirement": "  "},
    {"provider": "mock"}, {"provider": "../deepseek"}, {"entry_point": "abc()"},
    {"tdd": True}, {"files": {"source.py": ""}}, {"kind": "demo"},
    {"kind": "fix", "files": {"a.py": "a", "A.py": "b"}},
    {"kind": "fix", "files": {"a.py": "a", "credentials.json": ""}},
    {"kind": "fix", "files": {"a.py": "x" * 128001}},
    {"kind": "fix", "files": {"a.py": 1}},
])
def test_invalid_inputs_never_start_worker(studio, patch):
    with pytest.raises(ValueError):
        studio.start({**MANUAL, **patch})
    assert studio.snapshot()["state"] == "idle" and not studio.runs.exists()


@pytest.mark.parametrize("name", ["../a.py", "/tmp/a.py", "a/../b.py", "a//file.py", "conftest.py",
                                  "venv/a.py", ".git/a.py", "setup.py", "source.txt", "bad.py\\a.py"])
def test_upload_boundaries(studio, name):
    with pytest.raises(ValueError):
        studio.start({**MANUAL, "kind": "fix", "files": {name: "code"}})
    assert studio.worker is None


def test_preflight_and_missing_credentials_do_not_call_model(studio, monkeypatch):
    calls = []
    monkeypatch.setattr(web, "create_model", lambda c: calls.append("model"))
    monkeypatch.setattr(web, "load_credential", lambda key: calls.append(key))
    monkeypatch.setattr(web.DockerSandbox, "check", lambda self: (False, "Docker unavailable"))
    assert not studio.docker("deepseek")["ready"]
    assert "deepseek" in studio.options()["models"]
    studio.start(MANUAL)
    assert "Docker unavailable" in wait(studio)["error"] and not calls
    monkeypatch.setattr(web.DockerSandbox, "check", lambda self: (True, {}))
    studio.start({**MANUAL, "provider": "qwen"})
    assert "configure-key" in wait(studio)["error"]
    assert calls == ["DASHSCOPE_API_KEY"] and not studio.runs.exists()


def test_manual_generation_with_local_double(studio, monkeypatch):
    seen = []
    monkeypatch.setattr(web, "load_credential", lambda key: "test-only-key")
    def replay(cfg):
        seen.append(cfg.provider)
        return ScriptedModel(json.loads((cli.ASSETS / "examples/average/responses.json").read_text()))
    monkeypatch.setattr(web, "create_model", replay)
    monkeypatch.setattr(web.DockerSandbox, "run", lambda *a, **kw: ToolResult("", True, collected=1, passed=1))
    studio.start(MANUAL)
    job = wait(studio)
    assert job["state"] == "finished" and seen == ["deepseek"]
    row = studio.result(job["run_id"])
    assert row["status"] == "completed" and row["dev"]["passed"] == 1
    assert row["requirement"] == MANUAL["requirement"] and "def average" in row["files"]["solution.py"]
    assert "test_average" in row["patch"] and "config" not in row and "environment" not in row
    assert studio.recent()[0]["run_id"] == row["run_id"]
    assert studio.recent()[0]["title"] == MANUAL["requirement"]
    assert any("执行开发测试" in line for line in job["log"])
    assert 'test-only-key' not in json.dumps(row)
    assert studio.draft(row["run_id"])["entry_point"] == "average"
    assert job["input_tokens"] is job["estimated_cost_cny"] is None
    task, tdd = web.manual_task({**MANUAL, "kind": "fix", "tdd": True, "files": {"src/code.py": "x=1"}}, studio.runs)
    assert tdd and task.entry_point == "" and task.initial_files == {"src/code.py": "x=1"}


def test_live_usage_failure_repair_and_replay(studio, monkeypatch):
    paused, release = Event(), Event()
    model = MagicMock()
    model.backend_kind = "test"
    secret = "secret-test-value"
    monkeypatch.setenv("DEEPSEEK_API_KEY", secret)
    monkeypatch.setattr(web, "create_model", lambda _: model)
    def answer(*args, **kwargs):
        paused.set()
        assert release.wait(5)
        return ModelResponse("[现象] 返回 0\n[根因] 返回常量\n[假设] 修改返回值\nPRIVATE_MODEL",
                             [ToolCall("patch", "apply_patch", {"path": "src/f.py", "old": "0", "new": "1"}),
                              ToolCall("after", "run_tests", {})], 50, 7, 0)

    replies = iter([ModelResponse("PRIVATE_MODEL", [ToolCall("read", "read_file", {"path": "src/f.py"}),
                                                    ToolCall("before", "run_tests", {})], 120, 9, 20),
                    answer, ModelResponse("PRIVATE_MODEL", [], 10, 2, 0)])
    def complete(*args, **kwargs):
        value = next(replies)
        return value() if callable(value) else value
    model.complete.side_effect = complete
    outcomes = iter([ToolResult("", False, stdout="PRIVATE_OUTPUT\nFAILED test_f.py::test_f - " + secret,
                                collected=2, passed=1, error_kind="failed_tests"),
                     ToolResult("", True, collected=2, passed=2)])
    monkeypatch.setattr(web.DockerSandbox, "run", lambda *a, **kw: next(outcomes))
    files = {"src/f.py": "def f(): return 0\n", "test_f.py": "def test_f(): pass\n"}
    body = {**MANUAL, "kind": "fix", "files": files, "requirement": "修复" * 2200}
    studio.start(body)
    try:
        assert paused.wait(5)
        live = studio.snapshot()
        assert live["state"] == "running" and live["duration"] > 0 and live["calls"] == 2
        assert (live["input_tokens"], live["output_tokens"]) == (120, 9)
        assert live["estimated_cost_cny"] == estimate_cny(studio.configs["deepseek"], 120, 9, 20)
        assert live["events"][1]["name"] == "read_file"
        assert live["events"][-2]["failure"] == "FAILED test_f.py::test_f - [REDACTED]"
        assert "PRIVATE_" not in str(live) and secret not in str(live)
    finally:
        release.set()
    job = wait(studio)
    row = studio.result(job["run_id"])
    assert row["status"] == "completed" and row["repairs"] == 1
    assert row["events"] == job["events"] and "ok" not in live["events"][-1]
    assert job["estimated_cost_cny"] == row["estimated_cost_cny"] and row["input_tokens"] == 180
    events = {e["event"]: e for e in row["events"]}
    assert events["reflection"]["root_cause"] == "返回常量"
    assert events["repair"]["kind"] == "code" and events["tool_call"]["after"] == "1"
    assert "PRIVATE_" not in str(row) and secret not in str(row)
    assert list(row["changes"]) == ["src/f.py"]
    assert row["changes"]["src/f.py"]["blocks"][0][0] == "replace"
    draft = studio.draft(job["run_id"])
    assert draft["files"] == files and draft["requirement"] == body["requirement"]
    assert "confirm" not in draft and "return 1" in row["files"]["src/f.py"]
    with pytest.raises(ValueError, match="确认"):
        studio.start(draft)
    with ZipFile(BytesIO(studio.archive(job["run_id"]))) as archive:
        assert set(archive.namelist()) == files.keys()
        assert archive.read("src/f.py").decode() == row["files"]["src/f.py"]


def test_offline_rerun_and_missing_original(studio, monkeypatch):
    monkeypatch.setattr(web, "load_credential", lambda _: pytest.fail("no cloud credentials"))
    monkeypatch.setattr(web.DockerSandbox, "run", lambda *a, **kw: ToolResult("", True, collected=2, passed=2))
    studio.start({"kind": "demo", "case": "average"})
    first = wait(studio)["run_id"]
    draft = studio.draft(first)
    assert draft["case"] == "average" and "provider" not in draft
    studio.start({"kind": "demo", "case": draft["case"]})
    second = wait(studio)["run_id"]
    assert second != first and studio.result(first)["files"] == studio.result(second)["files"]
    directory = studio.runs / second
    (directory / "initial.json").write_text(json.dumps({"solution.py": "missing_tests = True"}))
    assert studio.draft(second)["warning"] and not studio.draft(second)["files"]
    (directory / "initial.json").write_text(json.dumps({"../unsafe.py": "PRIVATE"}))
    assert studio.draft(second)["warning"] and not studio.draft(second)["files"]
    assert not studio.result(second)["changes"]
    (directory / "workspace" / "credentials.json").write_text("PRIVATE")
    with pytest.raises(ValueError):
        studio.archive(second)


def test_line_comparison_handles_empty_files_deletions_and_limits():
    changes = web._changes({"gone.txt": "removed", "code.py": "a\nb", "large.txt": "x\n" * 3000},
                           {"new.py": "", "code.py": "a\nadd\nb", "large.txt": "y\n" * 3000})
    assert changes["new.py"]["kind"] == "added" and changes["gone.txt"]["kind"] == "deleted"
    assert changes["code.py"]["blocks"] == [("equal", 0, 1, 0, 1), ("insert", 1, 1, 1, 2), ("equal", 1, 2, 2, 3)]
    assert changes["large.txt"]["blocks"] is None and changes["large.txt"]["before"].startswith("x")


def test_stop_during_preflight_and_reject_duplicate(studio, monkeypatch):
    release = Event()
    monkeypatch.setattr(web.DockerSandbox, "check", lambda self: (release.wait(3), {}))
    monkeypatch.setattr(web, "load_credential", lambda key: pytest.fail("must stop before credentials"))
    job = studio.start(MANUAL)
    try:
        with pytest.raises(RuntimeError):
            studio.start(MANUAL)
        with pytest.raises(RuntimeError):
            studio.stop("old")
        assert studio.stop(job["id"])["state"] == "stopping"
    finally:
        release.set()
    assert "已停止" in wait(studio)["error"] and not studio.runs.exists()


def test_cancel_during_task_preserves_existing_work(studio, monkeypatch):
    started, release = Event(), Event()
    def run(*a, **kw):
        started.set()
        release.wait(3)
        return ToolResult("", True, collected=1, passed=1)
    monkeypatch.setattr(web.DockerSandbox, "run", run)
    job = studio.start({"kind": "demo", "case": "generate"})
    try:
        assert started.wait(3)
        studio.stop(job["id"])
    finally:
        release.set()
    row = studio.result(wait(studio)["run_id"])
    assert row["status"] == "interrupted" and "solution.py" in row["files"] and row["calls"] == 1


def test_result_rejects_paths_links_and_batch_runs(studio, tmp_path):
    run_id = "b" * 32
    directory = studio.runs / run_id
    directory.mkdir(parents=True)
    path = directory / "result.json"
    path.write_text(json.dumps({"run_id": run_id, "batch_id": "x"}))
    with pytest.raises(ValueError):
        studio.result(run_id)
    path.write_text(json.dumps({"run_id": run_id}))
    (directory / "workspace").symlink_to(tmp_path)
    assert studio.result(run_id)["files"] == {}
    with pytest.raises(ValueError):
        studio.archive(run_id)
    (studio.runs / ("c"*32)).symlink_to(directory)
    for item in ("c"*32, "../", "unknown", "workspace", "/" + run_id):
        with pytest.raises(ValueError):
            studio.result(item)


@pytest.mark.docker
def test_loopback_http_demo(tmp_path, monkeypatch):
    """Exercise the HTTP boundary through a real Docker TDD run, with no keys."""
    def forbidden(*a, **kw):
        raise AssertionError("a demo must not load a cloud model")
    monkeypatch.setattr(web, "load_credential", forbidden)
    monkeypatch.setattr(web, "create_model", forbidden)
    monkeypatch.setattr(socket, "getfqdn", lambda *_: pytest.fail("loopback startup must not wait on DNS"))
    studio = web.Studio(cli.ASSETS, tmp_path / "runs")
    with web.LocalServer(studio, 0) as server:
        assert server.server_name == "127.0.0.1"
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        def fetch(path, body=None, **headers):
            connection = HTTPConnection(*server.server_address, timeout=20)
            common = {"Origin": server.origin, "X-Studio-Token": server.token, "Content-Type": "application/json"}
            connection.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body),
                               {**common, **headers})
            response = connection.getresponse()
            data = response.read()
            if response.getheader("Content-Type") != "application/zip":
                data = data.decode()
            connection.close()
            return response.status, data
        try:
            home = fetch("/")[1]
            assert "新建任务" in home and server.token in home
            assert fetch("/api/job", Host="other.example")[0] == 403
            assert fetch("/api/job", **{"X-Studio-Token": ""})[0] == 403
            demo = {"kind": "demo", "case": "tdd"}
            assert fetch("/api/tasks", demo, Origin="https://other.example")[0] == 403
            assert fetch("/api/tasks", demo, **{"Content-Type": "text/plain"})[0] == 400
            assert fetch("/api/tasks", {**MANUAL, "confirm": False})[0] == 400
            assert fetch("/api/tasks", {**demo, "case": "../outside"})[0] == 400
            assert studio.worker is None and not studio.runs.exists()
            assert fetch("/api/tasks", demo)[0] == 202
            studio.worker.join(90)
            job = json.loads(fetch("/api/job")[1])
            assert job["state"] == "finished", job
            row = json.loads(fetch("/api/runs/" + job["run_id"])[1])
            assert row["simulated"] and row["status"] == "completed" and row["regression"] == "verified"
            assert "lo <= hi" in row["files"]["solution.py"]
            assert "lo < hi" in row["changes"]["solution.py"]["before"]
            draft = json.loads(fetch("/api/draft/" + row["run_id"])[1])
            assert draft["case"] == "tdd" and draft["tdd"] and "confirm" not in draft
            path = "/api/archive/" + row["run_id"]
            assert fetch(path, **{"X-Studio-Token": ""})[0] == 403
            with ZipFile(BytesIO(fetch(path)[1])) as archive:
                assert set(archive.namelist()) == row["files"].keys()
            assert fetch("/api/open-result", {"id": row["run_id"]})[0] == 404
            assert "demo/tdd" in fetch("/history?run_id=" + row["run_id"])[1]
            assert fetch("/api/runs/../../secret")[0] == 400 and fetch("/files")[0] == 404
        finally:
            server.shutdown()
            thread.join(5)
