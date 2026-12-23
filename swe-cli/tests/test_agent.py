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
        self.schemas = []

    def complete(self, messages, tools, **kwargs):
        self.messages.append(deepcopy(messages))
        self.schemas.append([tool["function"]["name"] for tool in tools])
        return super().complete(messages, tools, **kwargs)


def task():
    return Task("unit/fix", "fix", "修复 f()", initial_files={"solution.py": "def f():\n    return 0\n"})


REGRESSION = "tests/test_regression.py::test_f"
NEW_TEST = call("new", "write_file", path="tests/test_regression.py",
                content="from solution import f\n\ndef test_f(): assert f() == 1\n")
FIX = call("fix", "apply_patch", path="solution.py", old="return 0", new="return 1")
RED = ToolResult("", False, stdout="development_failure", exit_code=1, collected=1,
                 error_kind="failed_tests", failed_ids=[REGRESSION])
GREEN = ToolResult("", True, exit_code=0, collected=1, passed=1, passed_ids=[REGRESSION])


def test_tdd_blocks_early_and_same_turn_edits_then_freezes_test(tmp_path):
    model = CaptureModel([
        response({**FIX, "id": "early"}, NEW_TEST, call("red", "run_tests"), {**FIX, "id": "same"}),
        response(call("rewrite", "write_file", path="tests/test_regression.py", content=""),
                 call("extra", "write_file", path="test_bypass.py", content=""), FIX, call("green", "run_tests")),
        response(content="完成"),
    ])
    sandbox = FakeSandbox([RED, GREEN])
    result, directory = Agent(AgentConfig(provider="mock"), model, sandbox, tmp_path).run(task(), tdd=True)
    assert result.status == "completed" and result.tdd["state"] == "verified"
    assert result.tdd["failed_ids"] == [REGRESSION] and result.tdd["red_turn"] == 1
    assert result.repairs == 1 and result.repair_types == ["code"]
    events = [json.loads(line) for line in (directory / "events.jsonl").read_text().splitlines()]
    denied = [e["call_id"] for e in events if e.get("error_kind") == "policy"]
    assert denied == ["early", "same", "rewrite", "extra"]
    assert [e["state"] for e in events if e["event"] == "regression_check"] == ["reproduced", "verified"]
    assert (directory / "workspace/tests/test_regression.py").read_text() == NEW_TEST["arguments"]["content"]
    assert len(sandbox.requests) == 2


@pytest.mark.parametrize("outcome", [
    GREEN,
    ToolResult("", False, exit_code=2, collected=1, error_kind="failed_tests", failed_ids=[REGRESSION]),
    ToolResult("", False, exit_code=1, collected=1, error_kind="failed_tests"),
    ToolResult("", False, exit_code=1, collected=1, error_kind="timeout", timed_out=True),
    ToolResult("", False, exit_code=1, collected=1, error_kind="failed_tests", failed_ids=["test_old.py::test_f"]),
])
def test_tdd_rejects_wrong_failure_before_repair(tmp_path, outcome):
    initial = task()
    initial.initial_files["test_old.py"] = "def test_f(): assert False"
    model = ScriptedModel([response(NEW_TEST, call("red", "run_tests")), response(FIX), response(), response()])
    sandbox = FakeSandbox([outcome])
    result, directory = Agent(AgentConfig(provider="mock"), model, sandbox, tmp_path).run(initial, tdd=True)
    assert result.status == "not_reproduced" and result.tdd["state"] == "awaiting_failure"
    assert result.changed_source_files == [] and result.repairs == 0
    independent_evaluation(result, directory, sandbox, {"test_hidden.py": "hidden"}, 10)
    assert result.resolved is False and len(sandbox.requests) == 1


@pytest.mark.parametrize("final", [
    ToolResult("", True, exit_code=0, collected=1, passed=1, passed_ids=["other.py::test_f"]),
    ToolResult("", True, exit_code=0, collected=2, passed=1, passed_ids=[REGRESSION]),
])
def test_tdd_requires_original_case_to_pass_without_skips(tmp_path, final):
    model = ScriptedModel([response(NEW_TEST, call("red", "run_tests")), response(FIX), response(), response()])
    agent = Agent(AgentConfig(provider="mock"), model, FakeSandbox([RED, final]), tmp_path)
    result, _ = agent.run(task(), tdd=True)
    assert result.status != "completed" and result.tdd["state"] == "reproduced"


def test_tdd_invalidates_green_after_later_change(tmp_path):
    model = ScriptedModel([response(NEW_TEST, call("red", "run_tests")), response(FIX, call("green", "run_tests")),
                           response(call("edit", "write_file", path="solution.py", content="def f(): return 2")),
                           response(), response()])
    agent = Agent(AgentConfig(provider="mock"), model, FakeSandbox([RED, GREEN, RED]), tmp_path)
    result, _ = agent.run(task(), tdd=True)
    assert result.test_runs == 3 and result.tdd["state"] == "reproduced"


def test_tools_arm_hides_feedback_even_when_requested_by_model(tmp_path):
    model = CaptureModel([response(FIX, call("forged", "run_tests")), response(), response()])
    sandbox = FakeSandbox([RED])
    agent = Agent(AgentConfig(provider="mock"), model, sandbox, tmp_path)
    result, _ = agent.run(task(), "tools")
    assert result.calls == 2 and result.status == "failed_tests" and result.repairs == 0
    assert len(sandbox.requests) == result.test_runs == 1
    assert all("run_tests" not in names and "apply_patch" in names for names in model.schemas)
    assert "development_failure" not in str(model.messages) and "policy" in str(model.messages)


@pytest.mark.parametrize("mode", ["baseline", "tools"])
def test_tdd_requires_test_feedback(tmp_path, mode):
    with pytest.raises(ValueError, match="feedback"):
        Agent(AgentConfig(provider="mock"), None, None, tmp_path).run(task(), mode, tdd=True)


@pytest.mark.parametrize("mode,expected", [("feedback", 0), ("agent", 1)])
def test_feedback_and_reflection_are_separate(tmp_path, mode, expected):
    model = CaptureModel([response(NEW_TEST, call("red", "run_tests")),
                          response(FIX, call("green", "run_tests"), content="[现象] 失败\n[根因] 常量\n[假设] 修改"),
                          response()])
    result, _ = Agent(AgentConfig(provider="mock"), model, FakeSandbox([RED, GREEN]), tmp_path).run(task(), mode)
    assert result.status == "completed" and result.reflections == expected
    assert all("run_tests" in names for names in model.schemas)
    assert "development_failure" in str(model.messages[1])
    assert ("[根因]" in str(model.messages[1])) == bool(expected)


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
    result, directory, model, sandbox = run(tmp_path, [
        response(call("edit", "apply_patch", path="solution.py", old="return 0", new="return 1"),
                 call("test", "run_tests")), response()])
    before = deepcopy(model.messages)
    independent_evaluation(result, directory, sandbox, {"test_hidden.py": "SECRET_HIDDEN_CHECK"}, 10)
    assert result.resolved is True and model.messages == before
    assert sandbox.requests[-1]["hidden_tests"] == {"test_hidden.py": "SECRET_HIDDEN_CHECK"}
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


@pytest.mark.parametrize("first", [
    call("same", "write_file", path="solution.py", content="def f():\n    return 0\n"),
    call("comment", "apply_patch", path="solution.py", old="return 0", new="return 0  # unchanged"),
    call("onlytest", "write_file", path="tests/test_more.py", content="def test_ok(): pass\n"),
    call("docs", "write_file", path="README.md", content="done"),
    call("read", "list_files"),
])
def test_fix_requires_real_implementation_change(tmp_path, first):
    result, directory, _, sandbox = run(tmp_path, [response(first, call("run", "run_tests")), response()])
    assert result.status == "no_change" and result.changed_source_files == []
    independent_evaluation(result, directory, sandbox, {"test_hidden.py": "hidden"}, 10)
    assert not result.resolved and result.independent_tests["error_kind"] == "no_change"
    assert len(sandbox.requests) == 1


@pytest.mark.parametrize("kind", ["code", "test", "mixed"])
def test_repair_classification_and_reflection_lifecycle(tmp_path, kind):
    failure = ToolResult("", False, error_kind="failed_tests", collected=1)
    source = call("patch", "apply_patch", path="solution.py", old="return 0", new="return 1")
    test_edit = call("newtest", "write_file", path="tests/test_new.py", content="def test_ok(): pass\n")
    changes = {"code": [source], "test": [test_edit], "mixed": [source, test_edit]}[kind]
    result, _, _, _ = run(tmp_path, [
        response(call("test1", "run_tests")),
        response(*changes, call("test2", "run_tests"), content="[现象] 断言失败"),
        response(content="[现象] 完成\n[根因] 摘要\n[假设] 不应计数"),
    ], FakeSandbox([failure]))
    assert result.repairs == 1 and result.repair_types == [kind]
    assert result.reflections == 0
    assert result.status == ("no_change" if kind == "test" else "completed")


def test_noop_write_consumes_no_repair_and_original_tests_are_protected(tmp_path):
    t = task()
    t.initial_files["tests/test_public.py"] = "def test_public(): assert False\n"
    model = CaptureModel([
        response(call("t", "run_tests")),
        response(call("noop", "apply_patch", path="solution.py", old="return 0", new="return 0"),
                 call("blocked", "write_file", path="tests/test_public.py", content="")),
        response(call("fix", "apply_patch", path="solution.py", old="return 0", new="return 1")),
        response(),
    ])
    sandbox = FakeSandbox([ToolResult("", False, error_kind="failed_tests", collected=1)])
    result, directory = Agent(AgentConfig(provider="mock"), model, sandbox, tmp_path).run(t)
    assert result.repair_types == ["code"] and result.changed_source_files == ["solution.py"]
    assert json.loads(model.messages[2][-1]["content"])["error_kind"] == "invalid_tool"
    assert (directory / "workspace/tests/test_public.py").read_text() == t.initial_files["tests/test_public.py"]


def test_agent_indexes_files_and_baseline_keeps_full_input_and_ignores_text_note(tmp_path):
    _, _, model, _ = run(tmp_path, [response(call("read", "read_file", path="solution.py")), response()])
    first = json.loads(model.messages[0][1]["content"])
    assert "initial_files" not in first and first["file_index"] == {"solution.py": len(task().initial_files["solution.py"])}
    assert "return 0" in model.messages[1][-1]["content"]
    data = {"files": {"solution.py": "def f(): return 42"}, "note": "unused"}
    model = CaptureModel([response(content=json.dumps(data))])
    result, _ = Agent(AgentConfig(provider="mock"), model, FakeSandbox(), tmp_path).run(task(), "baseline")
    assert result.status == "completed"
    assert "run_tests" not in model.messages[0][0]["content"]
    assert json.loads(model.messages[0][1]["content"]) == task().public_dict()


def test_partial_baseline_output_cannot_override_initial_test_or_score(tmp_path):
    t = task()
    t.initial_files["tests/test_existing.py"] = "def test_existing(): assert False"
    data = {"files": {"solution.py": "def f(): return 1", "tests/test_existing.py": "def test_skip(): pass"}}
    sandbox = FakeSandbox()
    model = CaptureModel([response(content=json.dumps(data))])
    result, directory = Agent(AgentConfig(provider="mock"), model, sandbox, tmp_path).run(t, "baseline")
    assert result.status == "invalid_output"
    assert (directory / "workspace/solution.py").read_text() == t.initial_files["solution.py"]
    assert (directory / "workspace/tests/test_existing.py").read_text() == t.initial_files["tests/test_existing.py"]
    independent_evaluation(result, directory, sandbox, {"test_hidden.py": "hidden"}, 1)
    assert result.resolved is False and not sandbox.requests


def test_multiturn_token_estimate_anchors_on_usage_and_keeps_real_input_bytes(tmp_path):
    from swe_assistant.agent import _estimate_text_tokens
    from swe_assistant.tools import TOOL_SCHEMAS

    class UsageModel(CaptureModel):
        def complete(self, messages, tools, **kwargs):
            answer = super().complete(messages, tools, **kwargs)
            answer.input_tokens = 100 if len(self.messages) == 1 else None
            return answer
    model = UsageModel([response(call("list", "list_files")), response(call("read", "read_file", path="solution.py")), response()])
    _, directory = Agent(AgentConfig(provider="mock"), model, FakeSandbox(), tmp_path).run(task())
    requests = [row for row in map(json.loads, (directory / "events.jsonl").read_text().splitlines())
                if row["event"] == "model_request"]
    assert [r["calibrated_messages"] for r in requests] == [0, 2, 2]
    for req, messages in zip(requests[1:], model.messages[1:]):
        assert req["input_bound"] == 100 + _estimate_text_tokens(json.dumps(messages[2:], ensure_ascii=False)) + 64
        assert req["input_bytes"] == len((json.dumps(messages, ensure_ascii=False) + json.dumps(TOOL_SCHEMAS, ensure_ascii=False)).encode())


def test_compaction_keeps_ids_and_last_result_and_invalidates_estimate():
    from swe_assistant.agent import _InputEstimate, _compact_old_reads
    def turn(identifier, ok=True):
        return [{"role": "assistant", "tool_calls": [{"id": identifier, "function": {"name": "read_file"}}]},
                {"role": "tool", "tool_call_id": identifier, "content": json.dumps({"ok": ok, "stdout": "x" * 2000})}]
    history = turn("1") + turn("2", False) + turn("3")
    estimate = _InputEstimate([])
    estimate.calibrate(history, 800, 2000)
    assert _compact_old_reads(history) == 1
    assert estimate.measure(history)[2] == 0
    assert history[1]["tool_call_id"] == "1" and json.loads(history[1]["content"])["truncated"]
    assert history[2:] == turn("2", False) + turn("3")
