"""Explicit, small paid integration check. Credentials are hidden and memory-only."""
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import getpass
import json
import os

from swe_assistant.agent import Agent
from swe_assistant.config import load_config
from swe_assistant.costs import estimate_cny
from swe_assistant.models import ModelError, Task
from swe_assistant.providers import create_model
from swe_assistant.sandbox import DockerSandbox


def main():
    root = Path(__file__).resolve().parents[1]
    config = load_config(root / "configs/deepseek.toml")
    model = create_model(config)
    if not os.environ.get(config.api_key_env):
        os.environ[config.api_key_env] = getpass.getpass("DeepSeek API Key（仅本次进程，不回显）: ").strip()
    tools = [{"type": "function", "function": {"name": "echo_probe", "description": "Return the supplied probe value.",
               "parameters": {"type": "object", "properties": {"value": {"type": "string"}}, "required": ["value"], "additionalProperties": False}}}]
    messages = [{"role": "system", "content": "Call echo_probe exactly once with value 'swe-cli-probe' before answering. After receiving its result, reply 'probe-ok' and stop."},
                {"role": "user", "content": "Run the connectivity probe now."}]
    first = model.complete(messages, tools, max_tokens=128, timeout=30)
    if len(first.tool_calls) != 1 or first.tool_calls[0].name != "echo_probe" or first.tool_calls[0].arguments != {"value": "swe-cli-probe"}:
        raise ModelError("模型未按探测要求调用工具；未执行任何生成代码。")
    call = first.tool_calls[0]
    messages.append({"role": "assistant", "content": first.content, "tool_calls": [{"id": call.id, "type": "function",
                     "function": {"name": call.name, "arguments": json.dumps(call.arguments)}}]})
    messages.append({"role": "tool", "tool_call_id": call.id, "content": "swe-cli-probe"})
    second = model.complete(messages, tools, max_tokens=64, timeout=30)
    if second.tool_calls or second.finish_reason != "stop" or not second.content:
        raise ModelError("工具反馈后的模型响应未正常结束。")
    config = replace(config, max_calls=4, max_retries=0, max_output_tokens=2048,
                     max_input_tokens=16000, task_timeout=120, request_timeout=30, budget_cny=.10)
    task = Task("api-integration/average", "generate",
                "在 solution.py 实现 average(values)，返回数字列表算术平均值，空列表返回 0。"
                "用 tests/test_solution.py 编写正常、空列表、负数输入的 pytest 开发测试。请用工具创建文件并运行测试。",
                entry_point="average", source="api-integration-smoke")
    result, directory = Agent(config, create_model(config), DockerSandbox(config.docker_image), root / "runs/api-integration", print).run(task)
    record = {"verified_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
              "provider": config.provider, "model": config.model, "thinking": config.thinking,
              "credential_storage": "process environment only, not persisted", "tool_roundtrip": {"ok": True,
              "first": asdict(first), "second": asdict(second)}, "agent_result": asdict(result), "run_directory": str(directory)}
    costs = [estimate_cny(config, r.input_tokens, r.output_tokens, r.cached_tokens) for r in (first, second)]
    record["tool_roundtrip"]["estimated_cost_cny"] = sum(costs) if all(c is not None for c in costs) else None
    output = root / "reports/deepseek-integration.json"
    output.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"tool_roundtrip": True, "agent_status": result.status,
                      "files": result.generated_files, "report": str(output),
                      "tool_check_estimate_cny": record["tool_roundtrip"]["estimated_cost_cny"],
                      "agent_estimate_cny": result.estimated_cost_cny}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except ModelError as exc:
        print(f"API 检查失败：{exc}")
        raise SystemExit(1) from None
