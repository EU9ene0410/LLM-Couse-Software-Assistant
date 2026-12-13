from pathlib import Path
import pytest

from swe_assistant.models import ToolCall
from swe_assistant.tools import FileTools, safe_path, project_files


@pytest.mark.parametrize("path", ["../secret.py", "/tmp/secret.py", "nested/../../a.py", ".env", "C:\\a.py", "a\\b.py", "conftest.py", "pytest.py", "sitecustomize.py", "pytest.ini", "tests/pytest.py", ".hidden/a.py"])
def test_reject_escaping_and_injection_paths(tmp_path, path):
    with pytest.raises(ValueError):
        safe_path(tmp_path, path)


def test_symlink_and_hidden_files_not_visible(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "hidden.py"
    outside.write_text("secret")
    (root / "escape").symlink_to(tmp_path, target_is_directory=True)
    tools = FileTools(root, None)
    read = tools.execute(ToolCall("r", "read_file", {"path": "escape/hidden.py"}), 1)
    assert not read.ok and "符号链接" in read.stderr
    assert not tools.execute(ToolCall("r2", "read_file", {"path": "../hidden.py"}), 1).ok


def test_invalid_tools_and_patch_feedback(tmp_path):
    tools = FileTools(tmp_path, None)
    for name, arguments in [("shell", {"cmd": "ls"}), ("read_file", {}), ("run_tests", {"command": "ls"}), ("write_file", {"path": "a.py", "content": 7})]:
        result = tools.execute(ToolCall("id", name, arguments), 1)
        assert not result.ok and result.error_kind == "invalid_tool"
    tools.write("a.py", "x = 1\nx = 1\n")
    patch = tools.execute(ToolCall("p", "apply_patch", {"path": "a.py", "old": "x = 1", "new": "x = 2"}), 1)
    assert not patch.ok and "2 次" in patch.stderr


def test_file_limits_and_output_truncation(tmp_path):
    tools = FileTools(tmp_path, None)
    result = tools.execute(ToolCall("w", "write_file", {"path": "a.py", "content": "a" * 128001}), 1)
    assert not result.ok and not (tmp_path / "a.py").exists()
    tools.write("a.py", "a" * 20000)
    result = tools.execute(ToolCall("r", "read_file", {"path": "a.py"}), 1)
    assert result.truncated and len(result.stdout) == 16000


def test_fix_import_skips_credentials_and_preserves_source(tmp_path):
    (tmp_path / ".env").write_text("secret")
    (tmp_path / "solution.py").write_text("x = 1")
    imported = project_files(tmp_path)
    assert imported == {"solution.py": "x = 1"}
    assert (tmp_path / "solution.py").read_text() == "x = 1"


def test_history_message_truncates_chatty_test_output_head_and_tail(tmp_path):
    import json
    from swe_assistant.models import ToolResult
    tools = FileTools(tmp_path, None)
    noisy_stdout = "HEAD_TRACEBACK\n" + ("x" * 12000) + "\nTAIL_SUMMARY"
    raw_result = ToolResult("t1", False, stdout=noisy_stdout, stderr="E" * 6000, exit_code=1, collected=2, passed=1)
    msg = tools.history_message(raw_result)
    payload = json.loads(msg["content"])
    assert payload["truncated"] is True
    assert "HEAD_TRACEBACK" in payload["stdout"] and "TAIL_SUMMARY" in payload["stdout"]
    assert "中间输出已省略" in payload["stdout"] and len(payload["stdout"]) < 8500
    assert len(payload["stderr"]) < 4500
    assert raw_result.stdout == noisy_stdout
