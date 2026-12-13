from typer.testing import CliRunner

from swe_assistant.cli import app

runner = CliRunner()


def test_help_and_subcommand_help():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0 and "generate" in result.output
    for name in ("interactive", "configure-key", "doctor", "generate", "fix", "prepare-data", "validate-data", "evaluate", "report", "demo"):
        assert runner.invoke(app, [name, "--help"]).exit_code == 0


def test_doctor_reports_live_adapter_without_network(monkeypatch):
    monkeypatch.setattr("swe_assistant.cli.DockerSandbox.check", lambda _: (False, "not installed"))
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 1
    assert '"online_request_sent": false' in result.output and '"cloud_adapter": "live"' in result.output


def test_generate_missing_credential_preserves_result(tmp_path, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    task = tmp_path / "task.md"
    task.write_text("实现加法函数")
    result = runner.invoke(app, ["generate", "--task-file", str(task), "--runs-dir", str(tmp_path / "runs")])
    assert result.exit_code == 1 and "api_error" in result.output
    assert len(list((tmp_path / "runs").rglob("result.json"))) == 1


def test_doctor_checks_stored_qwen_key_and_reports_insecure_store(monkeypatch):
    import json
    from swe_assistant import credentials
    from swe_assistant.cli import ASSETS
    monkeypatch.setattr("swe_assistant.cli.DockerSandbox.check", lambda _: (True, {"verified": True}))
    credentials.save_credential("DASHSCOPE_API_KEY", "qwen-stored-unit-key")
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    qwen_res = runner.invoke(app, ["doctor", "--config", str(ASSETS / "configs/qwen-coder.toml")])
    qwen_info = json.loads(qwen_res.output)
    assert qwen_info["credential_present"] is True and qwen_info["credential_error"] is None

    path = credentials.save_credential("DEEPSEEK_API_KEY", "insecure-unit-key")
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    path.chmod(0o644)
    bad_res = runner.invoke(app, ["doctor"])
    assert bad_res.exit_code == 1
    bad_info = json.loads(bad_res.output)
    assert bad_info["credential_present"] is False and "600" in bad_info["credential_error"]
