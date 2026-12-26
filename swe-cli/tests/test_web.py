"""Browser entry, offline tasks and protections for local web submissions."""
from http.client import HTTPConnection
import errno
import json
import socket
from threading import Event, Thread
from unittest.mock import MagicMock

import pytest
from typer.testing import CliRunner

from swe_assistant import cli, web
from swe_assistant.models import ToolResult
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
    task, tdd = web.manual_task({**MANUAL, "kind": "fix", "tdd": True, "files": {"src/code.py": "x=1"}}, studio.runs)
    assert tdd and task.entry_point == "" and task.initial_files == {"src/code.py": "x=1"}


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
            data = response.read().decode()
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
            assert "demo/tdd" in fetch("/history?run_id=" + row["run_id"])[1]
            assert fetch("/api/runs/../../secret")[0] == 400 and fetch("/files")[0] == 404
        finally:
            server.shutdown()
            thread.join(5)
