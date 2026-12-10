from io import BytesIO
import json
import os
import stat

import pytest
from typer.testing import CliRunner

from swe_assistant import credentials
from swe_assistant.agent import Agent
from swe_assistant.cli import app
from swe_assistant.models import AgentConfig, ModelError, Task
from swe_assistant.providers import DeepSeekModel
from swe_assistant.tools import project_files


def test_private_save_auto_load_and_environment_precedence(monkeypatch):
    path = credentials.save_credential("DEEPSEEK_API_KEY", "stored-unit-key")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert credentials.load_credential("DEEPSEEK_API_KEY") == "stored-unit-key"
    assert os.environ["DEEPSEEK_API_KEY"] == "stored-unit-key"
    monkeypatch.setenv("DEEPSEEK_API_KEY", "explicit-unit-key")
    assert credentials.load_credential("DEEPSEEK_API_KEY") == "explicit-unit-key"
    assert json.loads(path.read_text())["DEEPSEEK_API_KEY"] == "stored-unit-key"
    assert not list(path.parent.glob(".credentials-*"))


def test_delete_preserves_other_provider_and_removes_last_file():
    path = credentials.save_credential("DEEPSEEK_API_KEY", "first-unit-key")
    credentials.save_credential("DASHSCOPE_API_KEY", "other-unit-key")
    assert credentials.delete_credential("DEEPSEEK_API_KEY")
    assert json.loads(path.read_text()) == {"DASHSCOPE_API_KEY": "other-unit-key"}
    assert credentials.delete_credential("DASHSCOPE_API_KEY") and not path.exists()
    assert not credentials.delete_credential("DEEPSEEK_API_KEY")


@pytest.mark.parametrize("target", ["file", "directory"])
def test_symlink_store_is_rejected(tmp_path, target):
    path = credentials.credential_path()
    if target == "directory":
        destination = tmp_path / "elsewhere"
        destination.mkdir()
        path.parent.symlink_to(destination, target_is_directory=True)
    else:
        path.parent.mkdir(mode=0o700)
        destination = tmp_path / "elsewhere.json"
        destination.write_text("{}")
        path.symlink_to(destination)
    with pytest.raises(ValueError, match="符号链接"):
        credentials.save_credential("DEEPSEEK_API_KEY", "fake-unit-key")


def test_world_readable_store_is_not_loaded():
    path = credentials.save_credential("DEEPSEEK_API_KEY", "private-unit-key")
    path.chmod(0o644)
    with pytest.raises(ValueError, match="600"):
        credentials.load_credential("DEEPSEEK_API_KEY")
    assert "DEEPSEEK_API_KEY" not in os.environ


def test_invalid_store_does_not_echo_key():
    path = credentials.save_credential("DEEPSEEK_API_KEY", "private-unit-key")
    path.write_text('{"DEEPSEEK_API_KEY": "sensitive-malformed-unit-key')
    with pytest.raises(ValueError) as error:
        credentials.load_credential("DEEPSEEK_API_KEY")
    assert "sensitive-malformed-unit-key" not in str(error.value)


def test_no_venv_refuses_to_save(monkeypatch):
    monkeypatch.setattr(credentials, "credential_path", lambda: None)
    with pytest.raises(ValueError, match="虚拟环境"):
        credentials.save_credential("DEEPSEEK_API_KEY", "fake-unit-key")
    assert credentials.load_credential("DEEPSEEK_API_KEY") == ""


def test_configure_cli_and_next_start_do_not_prompt(monkeypatch):
    monkeypatch.setattr("swe_assistant.cli.getpass.getpass", lambda _: "cli-unit-key")
    runner = CliRunner()
    saved = runner.invoke(app, ["configure-key"])
    assert saved.exit_code == 0 and "600" in saved.output and "cli-unit-key" not in saved.output
    def unexpected(*args, **kwargs):
        pytest.fail("stored credentials should avoid another password prompt")
    monkeypatch.setattr("swe_assistant.interactive.getpass.getpass", unexpected)
    started = runner.invoke(app, ["interactive"], input="0\n")
    assert started.exit_code == 0 and "尚未设置 API Key" not in started.output
    removed = runner.invoke(app, ["configure-key", "--delete"])
    assert removed.exit_code == 0 and not credentials.credential_path().exists()


def test_loaded_key_used_by_provider_and_redacted_from_logs(tmp_path, monkeypatch):
    key = "local-private-unit-key"
    credentials.save_credential("DEEPSEEK_API_KEY", key)
    requests = []
    def opened(self, request, timeout):
        requests.append(request)
        return BytesIO(json.dumps({"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]}).encode())
    monkeypatch.setattr(DeepSeekModel, "_open", opened)
    model = DeepSeekModel(AgentConfig())
    assert model.complete([], [], max_tokens=32, timeout=1).content == "OK"
    assert requests[0].get_header("Authorization") == "Bearer " + key
    def failed(*args):
        raise ModelError("test failure includes " + key)
    monkeypatch.setattr(DeepSeekModel, "_open", failed)
    result, directory = Agent(AgentConfig(), model, None, tmp_path / "runs").run(Task("redaction", "generate", "实现 f"))
    assert result.status == "api_error"
    for name in ("events.jsonl", "result.json"):
        assert key not in (directory / name).read_text()


def test_project_import_excludes_private_store_and_venvs(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "solution.py").write_text("def f(): return 1")
    nested = project / "custom-environment"
    nested.mkdir()
    (nested / "pyvenv.cfg").write_text("version = test")
    store = nested / credentials.STORE_DIRECTORY
    store.mkdir()
    (store / credentials.STORE_FILENAME).write_text('{"DEEPSEEK_API_KEY":"fake-secret"}')
    (nested / "sensitive.py").write_text("private = True")
    assert project_files(project) == {"solution.py": "def f(): return 1"}
    for path in (nested, store):
        with pytest.raises(ValueError, match="虚拟环境或密钥目录"):
            project_files(path)
