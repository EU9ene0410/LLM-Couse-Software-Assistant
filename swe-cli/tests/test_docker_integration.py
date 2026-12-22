import pytest
import os

from swe_assistant.sandbox import DockerSandbox


@pytest.fixture
def sandbox():
    runner = DockerSandbox()
    available, reason = runner.check()
    if not available:
        pytest.skip(f"Docker 集成未执行: {reason}")
    return runner


@pytest.mark.docker
@pytest.mark.parametrize("content,expected", [("def test_ok(): assert 1 + 1 == 2", ""),
                                               ("def test_fail(): assert False", "failed_tests"),
                                               ("def test_hang():\n    while True: pass", "timeout"),
                                               ("x = 1", "zero_tests")])
def test_container_pass_fail_timeout_zero(tmp_path, sandbox, content, expected):
    (tmp_path / "test_example.py").write_text(content)
    outcome = sandbox.run(tmp_path, timeout=3 if expected == "timeout" else 30)
    assert outcome.error_kind == expected
    assert outcome.ok is (expected == "")


@pytest.mark.docker
def test_binary_search_public_pass_needs_implementation_edit(tmp_path, sandbox):
    from swe_assistant.agent import Agent
    from swe_assistant.bug_tasks import custom_tasks
    from swe_assistant.evaluator import independent_evaluation
    from swe_assistant.models import AgentConfig, Task
    from swe_assistant.providers import ScriptedModel

    case = next(row for row in custom_tasks() if row["task"]["id"] == "bug/binary_search")
    task = Task(**case["task"])
    check = {"id": "test", "name": "run_tests", "arguments": {}}
    edit = {"id": "edit", "name": "apply_patch",
            "arguments": {"path": "solution.py", "old": "while lo < hi:", "new": "while lo <= hi:"}}
    for calls, expected in (([check], "no_change"), ([edit, check], "completed")):
        model = ScriptedModel([{"tool_calls": calls}, {"content": "完成"}])
        result, directory = Agent(AgentConfig(provider="mock"), model, sandbox, tmp_path).run(task)
        assert result.dev_tests["ok"] and result.status == expected
        independent_evaluation(result, directory, sandbox, {"test_hidden.py": case["hidden"]}, 30)
        assert result.resolved is (expected == "completed")
        assert result.independent_tests["collected"] == (1 if expected == "completed" else 0)


@pytest.mark.api
def test_real_deepseek_api_smoke():
    if os.environ.get("SWE_ASSISTANT_RUN_API_TESTS") != "1":
        pytest.skip("真实 API 测试需显式设置 SWE_ASSISTANT_RUN_API_TESTS=1；普通测试不发请求")
    from swe_assistant.credentials import load_credential
    if not load_credential("DEEPSEEK_API_KEY"):
        pytest.skip("真实 API 测试还需要环境变量或当前虚拟环境中保存的 Key")
    from swe_assistant.models import AgentConfig
    from swe_assistant.providers import DeepSeekModel
    response = DeepSeekModel(AgentConfig()).complete([{"role": "user", "content": "Reply OK."}], [], max_tokens=32, timeout=20)
    assert response.content and response.finish_reason == "stop" and response.input_tokens is not None
