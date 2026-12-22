"""Control-loop tests use explicit fake model/sandbox; they never execute candidates."""
from copy import deepcopy
from dataclasses import asdict
import json

import pytest

from swe_assistant.agent import Agent
from swe_assistant.models import AgentConfig, Task, ToolResult
from swe_assistant.providers import ScriptedModel, ReservedCloudModel
from swe_assistant.evaluator import independent_evaluation


def call(identifier, name, **arguments):
    return {"id": identifier, "name": name, "arguments": arguments}


def response(*calls, content=""):
    return {"content": content, "tool_calls": list(calls)}


class FakeSandbox:
    metadata = {"test_double": True}

    def __init__(self, outcomes=None):
        self.outcomes = iter(outcomes or [])
        self.requests = []

    def run(self, workspace, *, timeout, hidden_tests=None):
        self.requests.append({"workspace": str(workspace), "hidden_tests": hidden_tests})
        return deepcopy(next(self.outcomes, ToolResult("", True, collected=1, passed=1, exit_code=0)))


class CaptureModel(ScriptedModel):
    def __init__(self, responses):
        super().__init__(responses)
        self.messages = []

    def complete(self, messages, tools, **kwargs):
        self.messages.append(deepcopy(messages))
        return super().complete(messages, tools, **kwargs)


def task():
    return Task("unit/fix", "fix", "修复 f()", initial_files={"solution.py": "def f():\n    return 0\n"})


def run(tmp_path, rows, sandbox=None, **settings):
    model = CaptureModel(rows)
    sandbox = sandbox or FakeSandbox()
    result, directory = Agent(AgentConfig(provider="mock", **settings), model, sandbox, tmp_path).run(task())
    return result, directory, model, sandbox


def test_read_failure_repair_pass_tool_ids_and_snapshot(tmp_path):
    fail = ToolResult("", False, stdout="assert 0 == 1", exit_code=1, collected=1, error_kind="failed_tests")
    result, directory, model, sandbox = run(tmp_path, [
        response(call("read", "read_file", path="solution.py"),
                 call("testwrite", "write_file", path="tests/test_f.py", content="def test_f(): pass\n"), call("first", "run_tests")),
        response(call("patch", "apply_patch", path="solution.py", old="return 0", new="return 1"), call("second", "run_tests"), content="返回值错误，修正为 1"),
        response(content="完成")], FakeSandbox([fail]))
    assert result.status == "completed"
    assert (result.calls, result.repairs, result.test_runs, result.tool_calls) == (3, 1, 2, 5)
    assert result.simulated and result.estimated_cost_usd is None
    assert "return 0" in json.loads((directory / "initial.json").read_text())["solution.py"]
    assert "+    return 1" in (directory / "changes.patch").read_text()
    tool_messages = [m for m in model.messages[-1] if m["role"] == "tool"]
    assert [m["tool_call_id"] for m in tool_messages] == ["read", "testwrite", "first", "patch", "second"]
    assert len(sandbox.requests) == 2


def test_final_edit_invalidates_previously_passing_test(tmp_path):
    result, _, _, sandbox = run(tmp_path, [response(call("pass", "run_tests"), call("edit", "write_file", path="solution.py", content="def f(): return 1\n")), response(content="完成")])
    assert result.status == "completed" and len(sandbox.requests) == 2


@pytest.mark.parametrize("kind", ["zero_tests", "timeout", "failed_tests"])
def test_bad_test_results_never_complete(tmp_path, kind):
    fail = ToolResult("", False, error_kind=kind, exit_code=5, timed_out=kind == "timeout")
    result, *_ = run(tmp_path, [response(call("t", "run_tests")), response(), response()], FakeSandbox([fail]))
    assert result.status != "completed"


def test_sandbox_unavailable_is_distinct(tmp_path):
    result, *_ = run(tmp_path, [response(call("t", "run_tests"))], FakeSandbox([ToolResult("", False, stderr="no docker", error_kind="sandbox_error")]))
    assert result.status == "sandbox_error" and result.test_runs == 1


def test_no_tool_progress_stops_after_one_reminder(tmp_path):
    result, _, model, _ = run(tmp_path, [response(content="解释"), response(content="更多解释")], FakeSandbox([ToolResult("", False)]))
    assert result.status == "limit_reached" and result.calls == 2
    assert len(model.messages) == 2


def test_repair_limit_excludes_initial_write(tmp_path):
    fail = ToolResult("", False, collected=1, error_kind="failed_tests")
    result, *_ = run(tmp_path, [response(call("w", "write_file", path="solution.py", content="def f(): return 1\n"), call("t", "run_tests")),
                               response(call("r", "write_file", path="solution.py", content="def f(): return 2\n"))], FakeSandbox([fail]), max_repairs=0)
    assert result.status == "limit_reached" and result.repairs == 0


@pytest.mark.parametrize("setting", [{"max_calls": 1}, {"max_tool_calls": 1}, {"max_total_output_tokens": 1}])
def test_limits_terminate(tmp_path, setting):
    result, *_ = run(tmp_path, [response(call("l", "list_files"), call("r", "read_file", path="solution.py")), response()], **setting)
    assert result.status == "limit_reached"


def test_budget_stops_before_first_request(tmp_path):
    result, _, model, _ = run(tmp_path, [], budget_usd=0.000001, input_usd_per_million=1, output_usd_per_million=1, price_date="2026-11-11")
    assert result.calls == 0 and not model.messages and result.status == "limit_reached"


def test_auth_error_is_not_retried_and_secret_is_redacted(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fake-secret-for-unit-test")
    result, directory, *_ = run(tmp_path, [{"error": "auth failed: fake-secret-for-unit-test"}])
    assert result.status == "api_error" and result.calls == 1 and result.retries == 0
    assert "fake-secret-for-unit-test" not in (directory / "events.jsonl").read_text()
    assert "fake-secret-for-unit-test" not in (directory / "result.json").read_text()


def test_transient_errors_have_bounded_retries(tmp_path, monkeypatch):
    monkeypatch.setattr("swe_assistant.agent.time.sleep", lambda _: None)
    result, *_ = run(tmp_path, [{"error": "429", "retryable": True}] * 4, max_retries=2)
    assert result.calls == 3 and result.retries == 2 and result.unknown_cost_requests == 3
    assert result.status == "api_error" and result.estimated_cost_usd is None


def test_duplicate_ids_rejected(tmp_path):
    result, *_ = run(tmp_path, [response(call("a", "list_files"), call("a", "list_files"))])
    assert result.status == "api_error" and result.tool_calls == 0


def test_baseline_single_inference_even_when_tests_fail(tmp_path):
    model = CaptureModel([{"content": json.dumps({"files": {"solution.py": "def f(): return 1\n", "tests/test_f.py": "def test_f(): assert False\n"}})}, response()])
    sandbox = FakeSandbox([ToolResult("", False, collected=1, error_kind="failed_tests")])
    result, _ = Agent(AgentConfig(provider="mock"), model, sandbox, tmp_path).run(task(), "baseline")
    assert result.status == "failed_tests" and result.calls == 1 and result.repairs == 0
    assert len(model.messages) == 1


def test_hidden_tests_only_reach_independent_evaluator(tmp_path):
    result, directory, model, sandbox = run(tmp_path, [response(call("test", "run_tests")), response()])
    before = deepcopy(model.messages)
    independent_evaluation(result, directory, sandbox, {"test_hidden.py": "SECRET_HIDDEN_CHECK"}, 10)
    assert result.resolved is True and model.messages == before
    assert "SECRET_HIDDEN_CHECK" not in json.dumps(model.messages)
    assert not list((directory / "workspace").rglob("*hidden*"))


def test_reserved_cloud_adapter_sends_no_request(tmp_path):
    settings = AgentConfig()
    result, _ = Agent(settings, ReservedCloudModel(settings), FakeSandbox(), tmp_path).run(task())
    assert result.status == "api_error" and ("尚未接入" in result.stop_reason or "暂未接入" in result.stop_reason)
    assert result.unknown_cost_requests == 0


def test_interruption_keeps_result(tmp_path):
    class Interrupt:
        def complete(self, *a, **kw):
            raise KeyboardInterrupt
    result, directory = Agent(AgentConfig(provider="mock"), Interrupt(), FakeSandbox(), tmp_path).run(task())
    assert result.status == "interrupted" and (directory / "result.json").exists()
    assert result.input_tokens is None and result.estimated_cost_usd is None


def test_task_deadline_checked_after_model_response(tmp_path, monkeypatch):
    clock = [10.0]
    monkeypatch.setattr("swe_assistant.agent.time.monotonic", lambda: clock[0])
    class SlowModel:
        def complete(self, *args, **kwargs):
            from swe_assistant.models import ModelResponse
            clock[0] += 601
            return ModelResponse()
    result, _ = Agent(AgentConfig(provider="mock"), SlowModel(), FakeSandbox(), tmp_path).run(task())
    assert result.status == "limit_reached" and result.calls == 1


def test_controller_verification_preserves_chronological_message_order(tmp_path):
    fail = ToolResult("", False, stdout="assert 0 == 1", exit_code=1, collected=1, error_kind="failed_tests")
    result, _, model, _ = run(
        tmp_path,
        [response(call("w", "write_file", path="tests/test_f.py", content="def test_f(): assert False\n")),
         response(content="我已经完成了修改"),
         response(content="仍未调用工具")],
        FakeSandbox([fail]),
    )
    assert result.status == "limit_reached"
    roles = [m["role"] for m in model.messages[-1]]
    assert roles == ["system", "user", "assistant", "tool", "assistant", "user"]
    assert "控制程序开发测试结果：" in model.messages[-1][-1]["content"]


def test_intermediate_read_after_failed_test_does_not_duplicate_failure_prompt(tmp_path):
    fail = ToolResult("", False, stdout="failed", exit_code=1, collected=1, error_kind="failed_tests")
    ok = ToolResult("", True, stdout="passed", exit_code=0, collected=1, passed=1)
    result, _, model, _ = run(
        tmp_path,
        [response(call("t1", "run_tests")),
         response(call("r1", "read_file", path="solution.py")),
         response(call("p1", "apply_patch", path="solution.py", old="return 0", new="return 1"), call("t2", "run_tests")),
         response(content="修复完成")],
        FakeSandbox([fail, ok]),
    )
    assert result.status == "completed"
    failure_prompts = [m for m in model.messages[2] if m["role"] == "user" and "开发测试失败" in m["content"]]
    assert len(failure_prompts) == 1


def test_cjk_heavy_context_uses_character_aware_token_bound(tmp_path):
    cjk_doc = "中文需求说明" * 2000  # 12000 chars = 36000 UTF-8 bytes, but <= ~15000 tokens
    cjk_task = Task("unit/cjk", "generate", cjk_doc)
    model = CaptureModel([
        response(call("w1", "write_file", path="solution.py", content="def f(): return 1\n"),
                 call("w2", "write_file", path="tests/test_f.py", content="def test_f(): pass\n"),
                 call("t1", "run_tests")),
        response(content="完成"),
    ])
    result, _ = Agent(AgentConfig(provider="mock", max_input_tokens=20000), model, FakeSandbox(), tmp_path).run(cjk_task)
    assert result.status == "completed"


def test_baseline_parses_fenced_json_with_prose_and_classifies_bad_output(tmp_path):
    wrapped = '下面是生成结果：\r\n```\r\n{"files": {"solution.py": "def f(): return 1\\n", "tests/test_f.py": "def test_f(): assert True\\n"}}\r\n```\r\n请查收。'
    ok_model = CaptureModel([{"content": wrapped}])
    ok_result, _ = Agent(AgentConfig(provider="mock"), ok_model, FakeSandbox(), tmp_path / "ok").run(task(), "baseline")
    assert ok_result.status == "completed"

    bad_model = CaptureModel([{"content": "这不是 JSON 输出"}])
    bad_result, _ = Agent(AgentConfig(provider="mock"), bad_model, FakeSandbox(), tmp_path / "bad").run(task(), "baseline")
    assert bad_result.status == "invalid_output"

    tool_model = CaptureModel([response(call("l", "list_files"))])
    tool_result, _ = Agent(AgentConfig(provider="mock"), tool_model, FakeSandbox(), tmp_path / "tool").run(task(), "baseline")
    assert tool_result.status == "invalid_output"


def test_structured_reflection_and_stagnation_detection(tmp_path):
    same_fail = ToolResult("", False, stdout="FAILED tests/test_f.py::test_f\nE   AssertionError: assert 0 == 1",
                           exit_code=1, collected=1, passed=0, error_kind="failed_tests")
    ok = ToolResult("", True, stdout="1 passed", exit_code=0, collected=1, passed=1)
    result, directory, model, _ = run(
        tmp_path,
        [
            response(call("w0", "write_file", path="tests/test_f.py", content="def test_f(): assert False\n"), call("t1", "run_tests")),
            response(
                call("t2", "run_tests"),
                content="[现象] test_f 断言 0 == 1 失败\n[根因] solution.py 返回了常量 0\n[假设] 修改返回值为 1 并重测",
            ),
            response(
                call("p1", "apply_patch", path="solution.py", old="return 0", new="return 1"),
                call("c1", "check_syntax", path="*"),
                call("t3", "run_tests"),
                content="[现象] 之前未实际应用补丁\n[根因] 文件未修改\n[假设] 应用补丁后语法预检并测试",
            ),
            response(content="已完成修复"),
        ],
        FakeSandbox([same_fail, same_fail, ok]),
    )
    assert result.status == "completed"
    assert result.reflections == 2 and result.stagnations == 1
    events = [json.loads(line) for line in (directory / "events.jsonl").read_text().splitlines()]
    reflections = [e for e in events if e["event"] == "reflection"]
    stagnations = [e for e in events if e["event"] == "stagnation_detected"]
    assert len(reflections) == 2 and reflections[0]["structured"] is True
    assert reflections[0]["root_cause"] == "solution.py 返回了常量 0"
    assert len(stagnations) == 1 and stagnations[0]["unchanged_files"] is True
    assert any("检测到停滞" in m["content"] for m in model.messages[2] if m["role"] == "user")
