"""Native bridge, configuration and local runtime tests. No paid service requests."""
from io import BytesIO
import json
import os
import stat
import sys
from tarfile import TarFile
from zipfile import ZipFile
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from swe_assistant import cli, credentials, desktop, runtime, settings, web
from swe_assistant.models import ModelError

VALUES = {"budget_cny": 0.31, "max_calls": 7, "max_repairs": 1}


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    client = desktop.Desktop(cli.ASSETS, tmp_path / "runs")
    yield client
    client.studio.close()


def call(app, route, body=None):
    reply = app.request(app.token, route, body)
    assert "error" not in reply, reply
    return reply["data"]


def test_desktop_opens_offline_without_server_or_docker(tmp_path, monkeypatch):
    engine = MagicMock(settings={})
    monkeypatch.setitem(sys.modules, "webview", engine)
    check = MagicMock(side_effect=AssertionError("synchronous startup probe"))
    monkeypatch.setattr(runtime.DockerSandbox, "check", check)
    monkeypatch.setattr(web, "LocalServer", MagicMock(side_effect=AssertionError("browser server")))
    desktop.launch_desktop(cli.ASSETS, tmp_path / "runs")
    window = engine.create_window.call_args.kwargs
    assert "html" in window and "url" not in window and window["resizable"]
    assert "环境管理" in window["html"] and "模型设置" in window["html"] and "__STUDIO_" not in window["html"]
    assert "const desktop = true" in window["html"] and "const desktop = false" in web.studio_page("test")
    assert engine.settings["ALLOW_FILE_URLS"] is False
    engine.create_window.return_value.expose.assert_called_once()
    engine.start.assert_called_once()
    assert not check.called and not (tmp_path / "runs").exists()


def test_bridge_rejects_other_sessions_and_unknown_routes(app):
    assert "error" in app.request("invalid", "options", None)
    for route in ("unknown", "runs/../test", "settings/mock", "docker?provider=unknown"):
        assert "error" in app.request(app.token, route, None)
    assert "error" in app.request(app.token, "key", {"provider": "mock"})
    assert "error" in app.request(app.token, "folder", {"path": "/tmp"})
    assert "error" in app.request(app.token, "environment", {"action": "start", "provider": "other"})
    assert not app.studio.runs.exists()


def test_result_actions_use_run_id_and_native_save_only(app, tmp_path, monkeypatch):
    run_id = "c" * 32
    folder = app.studio.runs / run_id
    (folder / "workspace").mkdir(parents=True)
    (folder / "result.json").write_text(json.dumps({"run_id": run_id}))
    monkeypatch.setenv("DASHSCOPE_API_KEY", "SECRET-EXAMPLE")
    (folder / "workspace/main.py").write_text("# SECRET-EXAMPLE")
    (folder / "events.jsonl").write_text(json.dumps({"event": "started", "task": {
        "kind": "generate", "requirement": "编写函数"}}))
    assert call(app, "draft/" + run_id)["requirement"] == "编写函数"
    app.window = MagicMock()
    opener = MagicMock()
    monkeypatch.setattr(desktop.subprocess, "run", opener)
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    for route in ("open-result", "archive"):
        for bad in ({"id": "../secret"}, {"id": run_id, "path": "/tmp"}, {"id": None}):
            assert "error" in app.request(app.token, route, bad)
    assert not opener.called and not app.window.create_file_dialog.called
    body = {"id": run_id}
    assert call(app, "open-result", body)
    assert opener.call_args.args[0] == ["/usr/bin/open", str(folder)]
    assert "DASHSCOPE_API_KEY" not in opener.call_args.kwargs["env"]
    target = tmp_path / "project.zip"
    app.window.create_file_dialog.side_effect = [None, (str(target),), str(target)]
    assert not call(app, "archive", body) and not target.exists()
    assert call(app, "archive", body)
    with ZipFile(target) as archive:
        assert archive.namelist() == ["main.py"] and archive.read("main.py") == b"# [REDACTED]"
    assert "已存在" in app.request(app.token, "archive", body)["error"]


def test_preferences_persist_per_provider_without_changing_toml(app):
    path = cli.ASSETS / "configs/qwen-coder.toml"
    before = path.read_bytes()
    call(app, "preferences", {"provider": "qwen", "values": VALUES})
    fresh = desktop.Desktop(cli.ASSETS, app.studio.runs)
    assert call(fresh, "options")["default"] == "qwen"
    assert call(fresh, "options")["models"]["qwen"]["budget"] == 0.31
    assert all(getattr(fresh.studio.configs["qwen"], k) == v for k, v in VALUES.items())
    assert fresh.studio.configs["deepseek"] == app.studio.configs["deepseek"]
    assert path.read_bytes() == before
    assert not credentials.credential_path().exists()
    assert stat.S_IMODE(settings._location().stat().st_mode) == 0o600


@pytest.mark.parametrize("change", [
    {"budget_cny": -1}, {"budget_cny": float("nan")}, {"budget_cny": None}, {"max_calls": True},
    {"max_calls": 0}, {"max_repairs": -1}, {"max_repairs": 1.2}, {"base_url": "http://invalid"},
    {"api_key_env": "OTHER"}, {"docker_image": "other"},
])
def test_invalid_limits_and_server_overrides_are_rejected(app, change):
    before = app.studio.configs["qwen"]
    reply = app.request(app.token, "preferences", {"provider": "qwen", "values": {**VALUES, **change}})
    assert "error" in reply and before == app.studio.configs["qwen"]
    assert not settings._location().exists()


def test_broken_preference_file_never_overwritten(tmp_path):
    path = settings._location()
    path.parent.mkdir(mode=0o700)
    path.write_text("not json")
    app = desktop.Desktop(cli.ASSETS, tmp_path)
    assert call(app, "options")["warning"]
    assert "error" in app.request(app.token, "preferences", {"provider": "qwen", "values": VALUES})
    assert path.read_text() == "not json"


def test_credentials_not_echoed_or_cached_after_edit(app, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    body = {"action": "save", "provider": "deepseek", "key": "fake-unit-value"}
    assert "error" in app.request(app.token, "key", body)
    assert not credentials.credential_path().exists()
    body["confirm"] = True
    assert call(app, "key", body)["saved"]
    status = call(app, "settings/deepseek")
    assert status["saved"] and not status["external"] and not os.getenv("DEEPSEEK_API_KEY")
    assert "fake-unit-value" not in json.dumps(status)
    assert credentials.load_credential("DEEPSEEK_API_KEY") == "fake-unit-value"
    call(app, "key", {**body, "key": "next-test-value"})
    assert credentials.load_credential("DEEPSEEK_API_KEY") == "next-test-value"
    assert not call(app, "key", {"action": "delete", "provider": "deepseek", "confirm": True})["saved"]
    assert not credentials.load_credential("DEEPSEEK_API_KEY")


def test_environment_key_takes_precedence(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "env-test-value")
    app = desktop.Desktop(cli.ASSETS, tmp_path)
    action = {"provider": "deepseek", "action": "save", "confirm": True, "key": "stored-test-value"}
    status = call(app, "key", action)
    assert status["external"] and status["saved"]
    call(app, "key", {**action, "action": "delete"})
    assert credentials.load_credential("DEEPSEEK_API_KEY") == "env-test-value"


def test_connection_probe_is_opt_in_limited_and_redacted(app, monkeypatch):
    provider = MagicMock()
    provider.complete.return_value = SimpleNamespace(content="OK")
    factory = MagicMock(return_value=provider)
    monkeypatch.setattr(settings, "create_model", factory)
    monkeypatch.setattr(settings.credentials, "load_credential", lambda name: "test-only")
    assert "error" in app.request(app.token, "probe", {"provider": "deepseek", "confirm": 1})
    call(app, "preferences", {"provider": "qwen", "values": {**VALUES, "budget_cny": 0}})
    assert "error" in app.request(app.token, "probe", {"provider": "qwen", "confirm": True})
    assert not factory.called
    request = {"provider": "deepseek", "confirm": True}
    assert call(app, "probe", request) == {"ok": True}
    args = provider.complete.call_args
    assert args.args == ([{"role": "user", "content": "Reply with OK."}], [])
    assert args.kwargs["max_tokens"] == 16 and args.kwargs["timeout"] <= 15
    provider.complete.side_effect = ModelError("provider-private-error")
    assert "provider-private-error" not in str(app.request(app.token, "probe", request))


def test_zero_budget_prevents_manual_requests(app, monkeypatch):
    call(app, "preferences", {"provider": "deepseek", "values": {**VALUES, "budget_cny": 0}})
    factory = MagicMock()
    monkeypatch.setattr(web, "create_model", factory)
    monkeypatch.setattr(web, "load_credential", factory)
    monkeypatch.setattr(runtime.DockerSandbox, "check", lambda self: (True, {}))
    call(app, "tasks", {"kind": "generate", "provider": "deepseek", "confirm": True, "requirement": "实现加法"})
    app.studio.worker.join(5)
    assert "预算为零" in call(app, "job")["error"]
    assert not factory.called and not app.studio.runs.exists()


def test_task_and_environment_mutations_are_exclusive(app, monkeypatch):
    perform = MagicMock()
    monkeypatch.setattr(app.runtime, "perform", perform)
    with app.studio.operation:
        assert "error" in app.request(app.token, "tasks", {"kind": "demo", "case": "generate"})
    assert app.studio.worker is None
    app.studio.job["state"] = "running"
    assert "error" in app.request(app.token, "environment", {"provider": "demo", "action": "stop", "confirm": True})
    assert not perform.called
    assert "error" in app.request(app.token, "preferences", {"provider": "qwen", "values": VALUES})
    app.window = SimpleNamespace()
    app.closing()
    assert app.window.confirm_close is True


@pytest.mark.parametrize("action, running", [("start", False), ("stop", True), ("build", True)])
def test_environment_commands_are_scoped_and_build_excludes_project(app, monkeypatch, action, running):
    before = {"installed": True, "running": running, "ready": False}
    after = {"installed": True, "running": action != "stop", "ready": action != "stop"}
    monkeypatch.setattr(app.runtime, "status", MagicMock(side_effect=[before, after]))
    monkeypatch.setattr(app.runtime, "colima", True)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-env-value")
    cmd = MagicMock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr(runtime.subprocess, "run", cmd)
    body = {"provider": "demo", "action": action, "confirm": True, "image": "untrusted", "path": "/tmp"}
    assert call(app, "environment", body) == after
    args, kwargs = cmd.call_args
    assert "shell" not in kwargs and "DEEPSEEK_API_KEY" not in kwargs["env"]
    if action == "build":
        assert args[0] == ["docker", "--context", "colima", "build", "-t", "swe-assistant-sandbox:local",
                           "-f", "docker/Dockerfile", "-"]
        with TarFile(fileobj=BytesIO(kwargs["input"])) as archive:
            assert archive.getnames() == ["docker/Dockerfile", "docker/requirements.txt"]
            for entry in archive.getnames():
                assert archive.extractfile(entry).read() == (cli.ASSETS / entry).read_bytes()
    elif action == "start":
        assert args[0] == ["colima", "start", "default", "--activate=false", "--save-config=false", "--ssh-config=false"]
    else:
        assert args[0] == ["colima", "stop", "default"]


def test_environment_no_shell_no_unconfirmed_stop_or_build(app, monkeypatch):
    run = MagicMock()
    monkeypatch.setattr(runtime.subprocess, "run", run)
    for action in ("stop", "build", "other", ["start"]):
        body = {"action": action, "provider": "demo"}
        assert "error" in app.request(app.token, "environment", body)
    assert not run.called
    monkeypatch.setattr(app.runtime, "status", lambda image: {"installed": True, "running": True, "ready": True})
    for action in ("start", "build"):
        call(app, "environment", {"action": action, "confirm": True, "provider": "demo"})
    assert not run.called


def test_folder_chooser_accepts_only_native_selection(app, tmp_path):
    app.window = MagicMock()
    app.window.create_file_dialog.return_value = None
    assert call(app, "folder") is None
    project = tmp_path / "source"
    project.mkdir()
    (project / "code.py").write_text("x = 1")
    (project / ".env").write_text("private")
    (project / "credentials.json").write_text("private")
    (project / "conftest.py").write_text("not imported")
    app.window.create_file_dialog.return_value = (str(project),)
    assert call(app, "folder") == {"code.py": "x = 1"}
    (project / "outside.py").symlink_to(tmp_path / "secret")
    assert "error" in app.request(app.token, "folder", None)
