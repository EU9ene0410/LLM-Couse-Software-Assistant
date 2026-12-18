"""Input lifecycle and CLI compatibility; model output is never executed on host."""
from pathlib import Path
from types import SimpleNamespace
import json

import pytest
from typer.testing import CliRunner

from swe_assistant.cli import app

runner = CliRunner()


def capture_tasks(monkeypatch, tmp_path, status="completed"):
    tasks = []
    def execute(task, config, runs_dir, script, mode):
        tasks.append(task)
        return SimpleNamespace(status=status), tmp_path
    monkeypatch.setattr("swe_assistant.cli.run_task", execute)
    return tasks


@pytest.mark.parametrize("command", [[], ["interactive"]])
@pytest.mark.parametrize("exit_word", ["0", "exit", "quit"])
def test_default_and_explicit_entry_exit_cleanly(command, exit_word):
    result = runner.invoke(app, command, input=exit_word + "\n")
    assert result.exit_code == 0 and "交互模式" in result.output
    assert "1. 根据需求生成代码" in result.output and "已退出" in result.output


def test_help_does_not_start_interactive_input():
    for args in (["--help"], ["interactive", "--help"]):
        result = runner.invoke(app, args)
        assert result.exit_code == 0 and "请选择或输入需求>" not in result.output


def test_multiline_direct_requirement_and_repeated_tasks(monkeypatch, tmp_path):
    tasks = capture_tasks(monkeypatch, tmp_path)
    result = runner.invoke(app, ["interactive"], input="1\n实现加法\n支持浮点数\n/end\n实现列表求和\n空列表返回零\n/end\n0\n")
    assert result.exit_code == 0 and len(tasks) == 2
    assert tasks[0].requirement == "实现加法\n支持浮点数"
    assert tasks[1].requirement == "实现列表求和\n空列表返回零"
    assert tasks[0].id != tasks[1].id and all(t.kind == "generate" for t in tasks)
    assert result.output.count("任务已结束") == 2


def test_fix_reprompts_bad_path_and_copies_project(monkeypatch, tmp_path):
    tasks = capture_tasks(monkeypatch, tmp_path)
    project = tmp_path / "project with spaces"
    project.mkdir()
    original = "def f():\n    return 0\n"
    (project / "solution.py").write_text(original)
    result = runner.invoke(app, ["interactive"], input=f'2\n\n{tmp_path / "missing"}\n"{project}"\n修复返回值\n/end\nAssertionError: 0 != 1\n0\n')
    assert result.exit_code == 0 and len(tasks) == 1
    assert "项目路径不能为空" in result.output and "项目无法读取" in result.output
    assert tasks[0].kind == "fix" and tasks[0].initial_files == {"solution.py": original}
    assert "AssertionError: 0 != 1" in tasks[0].requirement
    assert (project / "solution.py").read_text() == original


def test_invalid_menu_and_empty_requirement_are_recoverable(monkeypatch, tmp_path):
    tasks = capture_tasks(monkeypatch, tmp_path)
    result = runner.invoke(app, ["interactive"], input="\n9\n/end\nhelp\n1\n\n/end\n实现 f\n/end\n0\n")
    assert result.exit_code == 0 and len(tasks) == 1
    assert "无效选项" in result.output and "需求不能为空" in result.output
    assert tasks[0].requirement == "实现 f"


@pytest.mark.parametrize("text", ["1\n未提交的需求\n/cancel\n0\n", "2\n/cancel\n0\n"])
def test_cancel_returns_to_menu_without_submitting(monkeypatch, tmp_path, text):
    tasks = capture_tasks(monkeypatch, tmp_path)
    result = runner.invoke(app, ["interactive"], input=text)
    assert result.exit_code == 0 and not tasks and "已取消" in result.output


@pytest.mark.parametrize("text", ["", "1\n未提交的需求\n", "2\n"])
def test_eof_exits_without_submitting_incomplete_task(monkeypatch, tmp_path, text):
    tasks = capture_tasks(monkeypatch, tmp_path)
    result = runner.invoke(app, ["interactive"], input=text)
    assert result.exit_code == 0 and not tasks and "已退出" in result.output


def test_keyboard_interrupt_during_input(monkeypatch, tmp_path):
    tasks = capture_tasks(monkeypatch, tmp_path)
    def interrupted(prompt):
        raise KeyboardInterrupt
    monkeypatch.setattr("builtins.input", interrupted)
    result = runner.invoke(app, ["interactive"])
    assert result.exit_code == 130 and not tasks and "已中断" in result.output


def test_keyboard_interrupt_during_agent_keeps_logs_and_exits(tmp_path, monkeypatch):
    class InterruptedModel:
        def complete(self, *args, **kwargs):
            raise KeyboardInterrupt
    monkeypatch.setattr("swe_assistant.cli.create_model", lambda *args: InterruptedModel())
    result = runner.invoke(app, ["interactive", "--runs-dir", str(tmp_path)], input="1\n实现加法\n/end\n")
    rows = [json.loads(path.read_text()) for path in tmp_path.rglob("result.json")]
    assert result.exit_code == 130 and len(rows) == 1 and rows[0]["status"] == "interrupted"
    assert "运行记录已保留" in result.output


def test_reserved_api_saves_each_task_and_session_continues(tmp_path, monkeypatch):
    from swe_assistant.models import AgentConfig
    from swe_assistant.providers import ReservedCloudModel
    config = tmp_path / "reserved.toml"
    config.write_text('provider = "qwen"\n')
    monkeypatch.setattr("swe_assistant.cli.create_model", lambda settings, script=None: ReservedCloudModel(settings))
    monkeypatch.setattr("swe_assistant.interactive.create_model", lambda settings, script=None: ReservedCloudModel(settings))
    result = runner.invoke(app, ["interactive", "--config", str(config), "--runs-dir", str(tmp_path)], input="1\n实现加法\n/end\n1\n实现减法\n/end\n0\n")
    rows = [json.loads(path.read_text()) for path in tmp_path.rglob("result.json")]
    assert result.exit_code == 0 and len(rows) == 2
    assert all(row["status"] == "api_error" and row["model_backend"] == "reserved" for row in rows)
    assert len({row["run_id"] for row in rows}) == 2
    assert "API 尚未接入" in result.output and result.output.count("任务状态：api_error") == 2


def test_qwen_live_missing_key_saves_each_task_and_session_continues(tmp_path, monkeypatch):
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    config = tmp_path / "qwen.toml"
    config.write_text('provider = "qwen"\n')
    result = runner.invoke(app, ["interactive", "--config", str(config), "--runs-dir", str(tmp_path)], input="1\n实现加法\n/end\n0\n")
    rows = [json.loads(path.read_text()) for path in tmp_path.rglob("result.json")]
    assert result.exit_code == 0 and len(rows) == 1
    assert rows[0]["status"] == "api_error" and rows[0]["model_backend"] == "live"
    assert rows[0]["provider"] == "qwen" and rows[0]["model"] == "qwen3-coder-plus"
    assert "模型：qwen/qwen3-coder-plus" in result.output


def test_unavailable_docker_in_mock_mode_is_recoverable(tmp_path, monkeypatch):
    config, script = tmp_path / "mock.toml", tmp_path / "responses.json"
    config.write_text('provider = "mock"\n')
    script.write_text(json.dumps([{"tool_calls": [
        {"id": "code", "name": "write_file", "arguments": {"path": "solution.py", "content": "def f(): return 1"}},
        {"id": "test", "name": "write_file", "arguments": {"path": "tests/test_f.py", "content": "def test_f(): pass"}},
        {"id": "run", "name": "run_tests", "arguments": {}}]}]))
    monkeypatch.setattr("swe_assistant.cli.DockerSandbox.check", lambda _: (False, "Docker unavailable in offline test"))
    result = runner.invoke(app, ["interactive", "--config", str(config), "--script", str(script), "--runs-dir", str(tmp_path / "runs")],
                           input="1\n实现 f\n/end\n1\n实现 f\n/end\n0\n")
    rows = [json.loads(path.read_text()) for path in (tmp_path / "runs").rglob("result.json")]
    assert result.exit_code == 0 and len(rows) == 2
    assert all(row["status"] == "sandbox_error" and row["simulated"] for row in rows)
    assert "离线响应回放" in result.output and result.output.count("任务状态：sandbox_error") == 2


def test_execution_error_returns_to_menu(monkeypatch, tmp_path):
    def failing(*args):
        raise ValueError("offline configuration error")
    monkeypatch.setattr("swe_assistant.cli.run_task", failing)
    result = runner.invoke(app, ["interactive"], input="1\n实现加法\n/end\n0\n")
    assert result.exit_code == 0 and "任务无法执行" in result.output and "已退出" in result.output


@pytest.mark.parametrize("status,code", [("completed", 0), ("api_error", 1), ("interrupted", 130)])
def test_original_generate_still_uses_one_shot_exit_codes(monkeypatch, tmp_path, status, code):
    capture_tasks(monkeypatch, tmp_path, status)
    task_file = tmp_path / "task.md"
    task_file.write_text("实现 f")
    result = runner.invoke(app, ["generate", "--task-file", str(task_file)])
    assert result.exit_code == code and "请选择或输入需求>" not in result.output
