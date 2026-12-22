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


def test_search_files_and_check_syntax_tools(tmp_path):
    tools = FileTools(tmp_path, None)
    tools.write("pkg/calc.py", "class PricingEngine:\n    pass\n\ndef compute_discount(total):\n    return total * 0.8\n")
    tools.write("pkg/broken.py", "def bad(\n    return 1\n")

    hit = tools.execute(ToolCall("s1", "search_files", {"query": "compute_discount"}), 1)
    assert hit.ok and "[符号] pkg/calc.py:4: def compute_discount" in hit.stdout

    cls_hit = tools.execute(ToolCall("s2", "search_files", {"query": "PricingEngine"}), 1)
    assert cls_hit.ok and "[符号] pkg/calc.py:1: class PricingEngine" in cls_hit.stdout

    miss = tools.execute(ToolCall("s3", "search_files", {"query": "nonexistent_symbol_xyz"}), 1)
    assert miss.ok and "未找到匹配项" in miss.stdout

    ok_syn = tools.execute(ToolCall("c1", "check_syntax", {"path": "pkg/calc.py"}), 1)
    assert ok_syn.ok and "语法预检通过" in ok_syn.stdout

    bad_syn = tools.execute(ToolCall("c2", "check_syntax", {"path": "pkg/broken.py"}), 1)
    assert not bad_syn.ok and bad_syn.error_kind == "syntax_error" and "pkg/broken.py:" in bad_syn.stderr

    all_syn = tools.execute(ToolCall("c3", "check_syntax", {"path": "*"}), 1)
    assert not all_syn.ok and "pkg/broken.py:" in all_syn.stderr


def test_read_line_ranges_and_invalid_bounds(tmp_path):
    tools = FileTools(tmp_path, None)
    tools.write("mod.py", "first\nsecond\nthird\n")
    def read(**args):
        return tools.execute(ToolCall("id", "read_file", {"path": "mod.py", **args}), 1)
    assert read(start_line=2, end_line=2).stdout == "second\n"
    assert read(end_line=1).stdout == "first\n"
    assert read(start_line=3).stdout == "third\n"
    for args in ({"start_line": 0}, {"end_line": True}, {"start_line": 4},
                 {"start_line": 2, "end_line": 1}, {"offset": 3}):
        assert not read(**args).ok


def test_protected_tests_reject_patches_and_aliases_but_allow_new_tests(tmp_path):
    tools = FileTools(tmp_path, None)
    tools.initialize({"tests/test_base.py": "x = 1", "test_root.py": "x = 1"})
    for path in ("tests/./test_base.py", "tests//test_base.py", "TESTS/test_base.py", "test_root.py"):
        with pytest.raises(ValueError, match="原有测试只读"):
            tools.write(path, "x = 0")
    result = tools.execute(ToolCall("bad", "apply_patch", {"path": "test_root.py", "old": "1", "new": "0"}), 1)
    assert not result.ok
    assert tools.write("tests/test_added.py", "a = 1") == "tests/test_added.py"
    assert tools.write("tests/test_added.py", "a = 2") == "tests/test_added.py"
