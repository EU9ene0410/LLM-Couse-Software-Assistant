"""Official HTTPS adapters for DeepSeek and Qwen (DashScope OpenAI-compatible). No implicit retries."""
import json
import math
from pathlib import Path
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request

from .models import AgentConfig, ModelError, ModelResponse, ToolCall
from .credentials import load_credential

QWEN_OFFICIAL_HOSTS = {
    "dashscope.aliyuncs.com",
    "dashscope-intl.aliyuncs.com",
    "dashscope-us.aliyuncs.com",
}
QWEN_MAAS_HOST_RE = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)*\.maas\.aliyuncs\.com$")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # Never forward the Authorization header to another endpoint.


class OpenAICompatibleModel:
    ready = True
    backend_kind = "live"
    provider_label = "Cloud"

    def __init__(self, config: AgentConfig, endpoint: str):
        self.config = config
        self.endpoint = endpoint
        try:
            load_credential(config.api_key_env)
        except (OSError, ValueError):
            pass  # Deferred to complete() or doctor() for structured diagnostics.

    def _open(self, request, timeout):
        return urllib.request.build_opener(NoRedirect()).open(request, timeout=timeout)

    def _extra_body(self) -> dict:
        return {}

    def complete(self, messages, tools, *, max_tokens, timeout):
        try:
            key = load_credential(self.config.api_key_env)
        except (OSError, ValueError):
            raise ModelError("本地密钥文件无法安全读取，请使用 configure-key 重新配置。", request_sent=False) from None
        if not key:
            raise ModelError(f"未找到凭证：请设置 {self.config.api_key_env}、运行 configure-key，或在交互模式隐藏输入 Key。", request_sent=False)
        if any(c.isspace() for c in key):
            raise ModelError("API Key 含空白字符，请重新设置凭证。", request_sent=False)
        if type(max_tokens) is not int or max_tokens <= 0 or not math.isfinite(timeout) or timeout <= 0:
            raise ModelError("输出 Token 上限或请求超时无效。", request_sent=False)
        body = {"model": self.config.model, "messages": messages, "stream": False,
                "max_tokens": max_tokens, "temperature": self.config.temperature,
                **self._extra_body()}
        if tools:
            body["tools"] = tools
        request = urllib.request.Request(
            self.endpoint,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        label = self.provider_label
        try:
            with self._open(request, timeout) as response:
                content = response.read(2_000_001)
            if len(content) > 2_000_000:
                raise ModelError(f"{label} 响应超过 2 MB，已拒绝处理。", request_sent=True)
            return self._parse(content, label=label)
        except urllib.error.HTTPError as exc:
            status = exc.code
            exc.close()
            messages_by_status = {400: "请求格式错误，请检查参数与工具历史", 401: "认证失败，请检查 API Key",
                                  402: "账户余额不足", 403: "账户或模型访问被拒绝", 404: "模型或接口不存在",
                                  422: "模型参数无效", 429: "请求限流", 500: "服务端故障", 503: "服务繁忙"}
            detail = messages_by_status.get(status, "API 请求失败")
            raise ModelError(f"{label} HTTP {status}：{detail}。", retryable=status in {408, 429, 500, 502, 503, 504}, request_sent=True) from None
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, ssl.SSLCertVerificationError):
                raise ModelError("HTTPS 证书验证失败，请检查本机 CA 证书；未关闭 TLS 验证。", request_sent=False) from None
            raise ModelError(f"{label} 网络连接失败或超时，请检查网络。", retryable=True) from None
        except (TimeoutError, ConnectionError, OSError):
            raise ModelError(f"{label} 网络连接中断或请求超时；该请求可能已经产生费用。", retryable=True) from None

    @staticmethod
    def _parse(content, *, label="DeepSeek"):
        try:
            data = json.loads(content)
            choice = data["choices"][0]
            message = choice["message"]
            text = message.get("content")
            if text is None:
                text = ""
            if not isinstance(text, str):
                raise ValueError("content 格式错误")
            finish = choice.get("finish_reason", "stop")
            if finish not in {"stop", "length", "content_filter", "tool_calls", "insufficient_system_resource", "aborted"}:
                raise ValueError("finish_reason 无效")
            calls = []
            if finish != "length":
                for item in message.get("tool_calls") or []:
                    function = item["function"]
                    raw_args = function["arguments"]
                    if not isinstance(raw_args, str):
                        raise ValueError("工具参数原文必须为字符串")
                    arguments = {} if not raw_args.strip() else json.loads(raw_args)
                    if item.get("type", "function") != "function" or not isinstance(arguments, dict):
                        raise ValueError("工具参数必须为 JSON 对象")
                    if not all(isinstance(value, str) and value for value in (item["id"], function["name"])):
                        raise ValueError("工具 ID/名称无效")
                    calls.append(ToolCall(item["id"], function["name"], arguments))
            usage = data.get("usage") or {}
            cached = usage.get("prompt_cache_hit_tokens")
            if cached is None:
                cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
            values = [usage.get("prompt_tokens"), usage.get("completion_tokens"), cached]
            if any(v is not None and (type(v) is not int or v < 0) for v in values):
                raise ValueError("usage 格式无效")
            if values[0] is not None and cached is not None and cached > values[0]:
                raise ValueError("缓存 Token 超过输入 Token")
            return ModelResponse(text, calls, *values, finish_reason=finish,
                                 response_model=str(data.get("model", "")), request_id=str(data.get("id", "")))
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            raise ModelError(f"{label} 响应格式或工具参数无效；未执行响应中的工具。", request_sent=True) from None


class DeepSeekModel(OpenAICompatibleModel):
    provider_label = "DeepSeek"

    def __init__(self, config: AgentConfig):
        parsed = urllib.parse.urlsplit(config.base_url)
        if (parsed.scheme != "https" or parsed.netloc != "api.deepseek.com"
                or parsed.path.rstrip("/") not in {"", "/v1"} or parsed.query or parsed.fragment):
            raise ValueError("DeepSeek 适配器使用官方 HTTPS 地址 https://api.deepseek.com（可带 /v1）")
        if config.thinking != "disabled":
            raise ValueError("当前 DeepSeek 适配器仅支持 thinking='disabled'；思考模式工具历史尚未启用")
        super().__init__(config, config.base_url.rstrip("/") + "/chat/completions")

    def _extra_body(self) -> dict:
        return {"thinking": {"type": "disabled"}}


class QwenModel(OpenAICompatibleModel):
    provider_label = "Qwen"

    def __init__(self, config: AgentConfig):
        parsed = urllib.parse.urlsplit(config.base_url)
        host = parsed.hostname or ""
        valid_host = host in QWEN_OFFICIAL_HOSTS or bool(QWEN_MAAS_HOST_RE.fullmatch(host))
        if (parsed.scheme != "https" or parsed.username or parsed.password or parsed.port is not None
                or not valid_host or parsed.path.rstrip("/") != "/compatible-mode/v1"
                or parsed.query or parsed.fragment):
            raise ValueError(
                "Qwen 适配器仅支持阿里云百炼官方 HTTPS OpenAI 兼容地址 "
                "https://dashscope.aliyuncs.com/compatible-mode/v1（或国际站/专属 MaaS 兼容端点）"
            )
        if not config.model.strip() or config.model == "USER_TO_CONFIRM_QWEN_CODER":
            raise ValueError("请在配置中指定有效的 Qwen 代码模型名称，例如 qwen3-coder-plus")
        if config.thinking != "disabled":
            raise ValueError("当前 Qwen 同步适配器仅支持 thinking='disabled'")
        super().__init__(config, config.base_url.rstrip("/") + "/chat/completions")


class ReservedCloudModel:
    ready = False
    backend_kind = "reserved"

    def __init__(self, config: AgentConfig):
        self.config = config
        try:
            load_credential(config.api_key_env)
        except (OSError, ValueError):
            pass

    def complete(self, messages, tools, *, max_tokens, timeout):
        # TODO 用户提供模型 ID、base_url、凭证环境变量和接口约定后，
        # 在此接入官方兼容 SDK；保持消息内 tool_call_id 一一对应。
        # 返回 ModelResponse，usage 缺失时保持 None；不要记录 Key 或私有思维链。
        # SDK 自带重试需关闭，由 Agent 统一执行有限退避与预算预留。
        # 完成真实接入和冒烟测试后，将 ready=True、backend_kind="live"。
        raise ModelError(
            f"{self.config.provider} 接口按要求暂未接入。请提供 API 配置后实现 "
            "swe_assistant/providers.py 中 ReservedCloudModel.complete；当前没有发送网络请求。",
            request_sent=False,
        )


class ScriptedModel:
    """可审查的离线响应回放，不是通用模型，也不是正式评估。"""
    backend_kind = "mock"
    def __init__(self, responses: list[dict]):
        self.responses = iter(responses)

    def complete(self, messages, tools, *, max_tokens, timeout):
        try:
            row = next(self.responses)
        except StopIteration as exc:
            raise ModelError("离线脚本已结束；未获得更多模型响应") from exc
        if "error" in row:
            raise ModelError(str(row["error"]), retryable=row.get("retryable", False))
        try:
            calls = [ToolCall(**c) for c in row.get("tool_calls", [])]
            content = row.get("content", "")
            if not isinstance(content, str):
                raise ValueError("content 必须是文本")
            return ModelResponse(content=content, tool_calls=calls)
        except (TypeError, ValueError, KeyError) as exc:
            raise ModelError(f"离线响应格式无效: {exc}") from exc


def create_model(config: AgentConfig, script: Path | None = None):
    if config.provider == "mock":
        if script is None:
            raise ValueError("mock provider 必须指定 --script；模拟结果不会计入正式实验")
        data = json.loads(script.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("响应脚本必须是 JSON 列表")
        return ScriptedModel(data)
    if script is not None:
        raise ValueError("真实 provider 不允许使用 --script")
    if config.provider == "deepseek":
        return DeepSeekModel(config)
    if config.provider == "qwen":
        return QwenModel(config)
    return ReservedCloudModel(config)
