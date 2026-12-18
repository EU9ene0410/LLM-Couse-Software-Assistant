from io import BytesIO
import json
import ssl
import urllib.error

import pytest
from typer.testing import CliRunner

from swe_assistant.agent import Agent
from swe_assistant.cli import app
from swe_assistant.costs import estimate_cny
from swe_assistant.models import AgentConfig, ModelError, ModelResponse, Task, ToolCall, ToolResult
from swe_assistant.providers import DeepSeekModel, NoRedirect, QwenModel, create_model


def payload(**message):
    return {"id": "test-request", "model": "deepseek-flash", "choices": [{"finish_reason": "stop", "message": {"content": "OK", **message}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 10, "prompt_cache_hit_tokens": 80}}


def install_response(monkeypatch, data):
    requests = []
    def opened(self, request, timeout):
        requests.append((request, timeout))
        return BytesIO(json.dumps(data).encode())
    monkeypatch.setattr(DeepSeekModel, "_open", opened)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "unit-test-key-never-real")
    return requests


def test_complete_preserves_history_tools_limits_and_usage(monkeypatch):
    requests = install_response(monkeypatch, payload(content=None, tool_calls=[{"id": "call-7", "type": "function", "function": {"name": "read_file", "arguments": '{"path":"solution.py"}'}}]))
    messages = [{"role": "tool", "tool_call_id": "earlier", "content": "actual tool result"}]
    tools = [{"type": "function", "function": {"name": "read_file"}}]
    response = DeepSeekModel(AgentConfig()).complete(messages, tools, max_tokens=128, timeout=7)
    request, timeout = requests[0]
    body = json.loads(request.data)
    assert body["messages"] == messages and body["tools"] == tools
    assert body["max_tokens"] == 128 and timeout == 7 and body["thinking"] == {"type": "disabled"}
    assert request.full_url == "https://api.deepseek.com/chat/completions"
    assert response.content == "" and response.tool_calls[0].id == "call-7"
    assert response.tool_calls[0].arguments == {"path": "solution.py"}
    assert (response.input_tokens, response.output_tokens, response.cached_tokens) == (100, 10, 80)


def test_missing_key_fails_before_network(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    with pytest.raises(ModelError) as error:
        DeepSeekModel(AgentConfig()).complete([], [], max_tokens=32, timeout=1)
    assert error.value.request_sent is False and "DEEPSEEK_API_KEY" in str(error.value)


@pytest.mark.parametrize("status,retryable", [(400, False), (401, False), (402, False), (404, False), (422, False), (429, True), (500, True), (503, True)])
def test_http_failures_classified_without_raw_secret(monkeypatch, status, retryable):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "unit-test-key-never-real")
    def fail(*args):
        raise urllib.error.HTTPError("https://api.deepseek.com/chat/completions", status, "raw-secret-should-not-appear", {}, BytesIO())
    monkeypatch.setattr(DeepSeekModel, "_open", fail)
    with pytest.raises(ModelError) as error:
        DeepSeekModel(AgentConfig()).complete([], [], max_tokens=32, timeout=1)
    assert error.value.retryable is retryable and error.value.request_sent is True
    assert str(status) in str(error.value) and "raw-secret" not in str(error.value)


@pytest.mark.parametrize("reason", [TimeoutError(), ssl.SSLCertVerificationError()])
def test_network_timeout_and_tls_failure(monkeypatch, reason):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "unit-test-key-never-real")
    def fail(*args):
        raise urllib.error.URLError(reason)
    monkeypatch.setattr(DeepSeekModel, "_open", fail)
    with pytest.raises(ModelError) as error:
        DeepSeekModel(AgentConfig()).complete([], [], max_tokens=32, timeout=1)
    assert error.value.retryable is isinstance(reason, TimeoutError)


@pytest.mark.parametrize("data", [{}, {"choices": []}, payload(tool_calls=[{"id": "x", "function": {"name": "run_tests", "arguments": "[]"}}])])
def test_malformed_responses_do_not_execute_tools(data):
    with pytest.raises(ModelError, match="响应格式"):
        DeepSeekModel._parse(json.dumps(data))


def test_absent_usage_is_unknown_and_fallback_cache_is_read():
    data = payload()
    data.pop("usage")
    assert DeepSeekModel._parse(json.dumps(data)).input_tokens is None
    data["usage"] = {"prompt_tokens": 5, "completion_tokens": 2, "prompt_tokens_details": {"cached_tokens": 3}}
    assert DeepSeekModel._parse(json.dumps(data)).cached_tokens == 3


def test_length_preserves_usage_and_stops_agent_before_any_tool(tmp_path):
    data = payload(tool_calls=[{"function": {"arguments": "incomplete"}}])
    data["choices"][0]["finish_reason"] = "length"
    response = DeepSeekModel._parse(json.dumps(data))
    class Truncated:
        def complete(self, *args, **kwargs):
            return response
    result, _ = Agent(AgentConfig(provider="mock"), Truncated(), None, tmp_path).run(Task("length", "generate", "实现 f"))
    assert result.status == "limit_reached" and result.tool_calls == 0 and result.input_tokens == 100


def test_official_endpoint_and_disabled_thinking_only():
    for url in ("http://api.deepseek.com", "https://example.com", "https://api.deepseek.com?secret=x", "https://user@api.deepseek.com"):
        with pytest.raises(ValueError):
            DeepSeekModel(AgentConfig(base_url=url))
    with pytest.raises(ValueError, match="disabled"):
        DeepSeekModel(AgentConfig(thinking="enabled"))
    assert NoRedirect().redirect_request(None, None, 302, "", {}, "https://other.example") is None


def test_cache_aware_cny_cost_and_budget_preflight(tmp_path):
    config = AgentConfig(provider="mock", budget_cny=.000001, input_cny_per_million=2,
                         cached_input_cny_per_million=.04, output_cny_per_million=8, price_date="2026-11-11")
    assert estimate_cny(config, 100, 10, 80) == pytest.approx(.0001232)
    assert estimate_cny(config, None, 10) is None
    class NeverCalled:
        def complete(self, *args, **kwargs):
            pytest.fail("budget should stop before request")
    result, _ = Agent(config, NeverCalled(), None, tmp_path).run(Task("budget", "generate", "实现 f"))
    assert result.status == "limit_reached" and result.calls == 0
    assert "人民币预算" in result.stop_reason


def test_doctor_online_uses_one_small_request_and_reports_docker_separately(monkeypatch):
    requests = install_response(monkeypatch, payload())
    monkeypatch.setattr("swe_assistant.cli.DockerSandbox.check", lambda _: (False, "not installed"))
    result = CliRunner().invoke(app, ["doctor", "--online"])
    data = json.loads(result.output)
    assert result.exit_code == 1 and data["api_check"]["ok"] and not data["docker_available"]
    assert len(requests) == 1 and json.loads(requests[0][0].data)["max_tokens"] <= 32
    assert "unit-test-key-never-real" not in result.output


def test_cny_usage_records_cache_discount_and_response_model(tmp_path):
    responses = iter([
        ModelResponse(tool_calls=[ToolCall("code", "write_file", {"path": "solution.py", "content": "def f(): return 1"}),
                                  ToolCall("test", "write_file", {"path": "tests/test_f.py", "content": "def test_f(): pass"}),
                                  ToolCall("run", "run_tests", {})], input_tokens=100, output_tokens=10, cached_tokens=80,
                      finish_reason="tool_calls", response_model="reported-test-model"),
        ModelResponse(content="完成", input_tokens=100, output_tokens=10, cached_tokens=80)])
    class ModelDouble:
        def complete(self, *args, **kwargs):
            return next(responses)
    class SandboxDouble:
        def run(self, *args, **kwargs):
            return ToolResult("", True, collected=1, passed=1)
    config = AgentConfig(provider="mock", input_cny_per_million=2, cached_input_cny_per_million=.04, output_cny_per_million=8)
    result, _ = Agent(config, ModelDouble(), SandboxDouble(), tmp_path).run(Task("usage", "generate", "实现 f"))
    assert result.status == "completed" and result.estimated_cost_cny == pytest.approx(.0002464)
    assert result.estimated_cost_usd is None and result.response_model == "reported-test-model"


def test_unknown_request_reserves_cny_budget_before_retry(tmp_path, monkeypatch):
    monkeypatch.setattr("swe_assistant.agent.time.sleep", lambda _: None)
    class FailedRequest:
        def complete(self, *args, **kwargs):
            raise ModelError("timeout", retryable=True)
    config = AgentConfig(provider="mock", budget_cny=.05, input_cny_per_million=2,
                         output_cny_per_million=8, price_date="2026-11-11")
    result, _ = Agent(config, FailedRequest(), None, tmp_path).run(Task("retry-budget", "generate", "实现 f"))
    assert result.calls == 1 and result.unknown_cost_requests == 1
    assert result.status == "limit_reached" and "人民币预算" in result.stop_reason


def test_credential_prompt_is_hidden_and_not_written(monkeypatch, capsys):
    from types import SimpleNamespace
    from swe_assistant.interactive import prompt_for_credential
    import os
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setattr("swe_assistant.interactive.sys.stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("swe_assistant.interactive.getpass.getpass", lambda _: "unit-test-hidden-key")
    prompt_for_credential(AgentConfig())
    assert os.environ["DEEPSEEK_API_KEY"] == "unit-test-hidden-key"
    assert "unit-test-hidden-key" not in capsys.readouterr().out


def test_qwen_coder_config_endpoint_validation_and_empty_tool_args(monkeypatch):
    from swe_assistant.cli import ASSETS
    from swe_assistant.config import load_config

    cfg = load_config(ASSETS / "configs/qwen-coder.toml")
    assert cfg.provider == "qwen" and cfg.model == "qwen3-coder-plus"
    assert cfg.api_key_env == "DASHSCOPE_API_KEY"
    model = create_model(cfg)
    assert isinstance(model, QwenModel) and model.ready is True and model.backend_kind == "live"

    for valid_url in (
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
        "https://ws-123.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
    ):
        m = QwenModel(AgentConfig(provider="qwen", model="qwen3-coder-plus", base_url=valid_url, api_key_env="DASHSCOPE_API_KEY"))
        assert m.endpoint == valid_url + "/chat/completions"

    for bad_url in (
        "http://dashscope.aliyuncs.com/compatible-mode/v1",
        "https://api.deepseek.com",
        "https://dashscope.aliyuncs.com/v1",
        "https://dashscope.aliyuncs.com/compatible-mode/v1?token=x",
        "https://user@dashscope.aliyuncs.com/compatible-mode/v1",
    ):
        with pytest.raises(ValueError):
            QwenModel(AgentConfig(provider="qwen", model="qwen3-coder-plus", base_url=bad_url, api_key_env="DASHSCOPE_API_KEY"))

    with pytest.raises(ValueError, match="模型名称"):
        QwenModel(AgentConfig(provider="qwen", model="USER_TO_CONFIRM_QWEN_CODER",
                              base_url="https://dashscope.aliyuncs.com/compatible-mode/v1", api_key_env="DASHSCOPE_API_KEY"))

    requests = []
    qwen_payload = {
        "id": "chatcmpl-qwen",
        "model": "qwen3-coder-plus",
        "choices": [{
            "finish_reason": "tool_calls",
            "message": {
                "content": "",
                "tool_calls": [{"id": "call_q1", "type": "function", "function": {"name": "run_tests", "arguments": ""}}],
            },
        }],
        "usage": {"prompt_tokens": 200, "completion_tokens": 20, "prompt_tokens_details": {"cached_tokens": 100}},
    }

    def opened(self, request, timeout):
        requests.append((request, timeout))
        return BytesIO(json.dumps(qwen_payload).encode())

    monkeypatch.setattr(QwenModel, "_open", opened)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "qwen-unit-test-key")
    resp = model.complete([{"role": "user", "content": "test"}], [{"type": "function", "function": {"name": "run_tests"}}], max_tokens=256, timeout=15)
    sent_req, sent_timeout = requests[0]
    sent_body = json.loads(sent_req.data)
    assert sent_req.full_url == "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
    assert "thinking" not in sent_body and sent_body["model"] == "qwen3-coder-plus" and sent_timeout == 15
    assert resp.tool_calls == [ToolCall("call_q1", "run_tests", {})]
    assert (resp.input_tokens, resp.output_tokens, resp.cached_tokens) == (200, 20, 100)
    assert estimate_cny(cfg, resp.input_tokens, resp.output_tokens, resp.cached_tokens) == pytest.approx((100 * 6.0 + 100 * 0.6 + 20 * 24.0) / 1_000_000)
