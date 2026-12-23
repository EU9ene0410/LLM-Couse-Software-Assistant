"""Validated public task structures and provider-neutral messages.

Hidden tests and reference solutions deliberately do not belong to Task.
"""
from dataclasses import asdict, dataclass, field
import math
from typing import Any, Protocol


@dataclass
class Task:
    id: str
    kind: str
    requirement: str
    entry_point: str = ""
    initial_files: dict[str, str] = field(default_factory=dict)
    source: str = "user"

    def __post_init__(self):
        if not isinstance(self.id, str) or not self.id.strip() or len(self.id) > 200:
            raise ValueError("任务 ID 必须为 1～200 字符")
        if self.kind not in {"generate", "fix"}:
            raise ValueError("任务类型必须为 generate 或 fix")
        if not isinstance(self.requirement, str) or not self.requirement.strip():
            raise ValueError("任务需求不能为空")
        if len(self.requirement.encode()) > 128_000:
            raise ValueError("任务需求过长")
        if not isinstance(self.entry_point, str) or (self.entry_point and not self.entry_point.isidentifier()):
            raise ValueError("entry_point 必须为 Python 函数名")
        if not isinstance(self.source, str) or not isinstance(self.initial_files, dict):
            raise ValueError("任务来源或初始文件格式错误")
        if any(not isinstance(k, str) or not isinstance(v, str) for k, v in self.initial_files.items()):
            raise ValueError("initial_files 必须是文件路径到文本的映射")

    def public_dict(self):
        return asdict(self)


@dataclass
class AgentConfig:
    provider: str = "deepseek"
    model: str = "deepseek-flash"
    base_url: str = "https://api.deepseek.com"
    api_key_env: str = "DEEPSEEK_API_KEY"
    thinking: str = "disabled"
    temperature: float = 0.0
    max_output_tokens: int = 4096
    max_calls: int = 10
    max_repairs: int = 3
    max_tool_calls: int = 80
    test_timeout: float = 30.0
    task_timeout: float = 600.0
    request_timeout: float = 60.0
    max_retries: int = 2
    max_input_tokens: int = 64000
    max_total_output_tokens: int = 32768
    budget_usd: float | None = None
    input_usd_per_million: float | None = None
    output_usd_per_million: float | None = None
    price_date: str = ""
    budget_cny: float | None = None
    input_cny_per_million: float | None = None
    cached_input_cny_per_million: float | None = None
    output_cny_per_million: float | None = None
    docker_image: str = "swe-assistant-sandbox:local"

    def __post_init__(self):
        if self.provider not in {"deepseek", "qwen", "mock"}:
            raise ValueError("provider 必须为 deepseek、qwen 或 mock")
        for name in ("model", "base_url", "api_key_env", "thinking", "price_date", "docker_image"):
            if not isinstance(getattr(self, name), str):
                raise ValueError(f"{name} 必须为文本")
        for name in ("max_output_tokens", "max_calls", "max_tool_calls", "max_input_tokens", "max_total_output_tokens"):
            value = getattr(self, name)
            if type(value) is not int or value <= 0:
                raise ValueError(f"{name} 必须为正整数")
        for name in ("max_repairs", "max_retries"):
            if type(getattr(self, name)) is not int or getattr(self, name) < 0:
                raise ValueError(f"{name} 必须为非负整数")
        for name in ("test_timeout", "task_timeout", "request_timeout"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} 必须为有限正数")
        if (isinstance(self.temperature, bool) or not isinstance(self.temperature, (int, float))
                or not math.isfinite(self.temperature) or not 0 <= self.temperature <= 2):
            raise ValueError("temperature 必须在 0～2 之间")
        for name in ("budget_usd", "input_usd_per_million", "output_usd_per_million", "budget_cny",
                     "input_cny_per_million", "cached_input_cny_per_million", "output_cny_per_million"):
            value = getattr(self, name)
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0):
                raise ValueError(f"{name} 必须为有限非负数")
        if self.budget_usd is not None and (self.input_usd_per_million is None or self.output_usd_per_million is None or not self.price_date):
            raise ValueError("启用美元预算必须提供输入/输出价格和 price_date；未知费用不能按零处理")
        if self.budget_cny is not None and (self.input_cny_per_million is None or self.output_cny_per_million is None or not self.price_date):
            raise ValueError("启用人民币预算必须提供输入/输出价格和 price_date")
        if self.thinking not in {"disabled", "enabled"}:
            raise ValueError("thinking 必须为 disabled 或 enabled")


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class ToolResult:
    call_id: str
    ok: bool
    stdout: str = ""
    stderr: str = ""
    exit_code: int | None = None
    duration: float = 0.0
    timed_out: bool = False
    collected: int = 0
    passed: int = 0
    error_kind: str = ""
    truncated: bool = False
    changed_path: str = ""
    failed_ids: list[str] = field(default_factory=list)
    passed_ids: list[str] = field(default_factory=list)


@dataclass
class ModelResponse:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_tokens: int | None = None
    finish_reason: str = "stop"
    response_model: str = ""
    request_id: str = ""


class ModelError(Exception):
    def __init__(self, message: str, *, retryable: bool = False, request_sent: bool | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.request_sent = request_sent


class Model(Protocol):
    def complete(self, messages: list[dict], tools: list[dict], *, max_tokens: int, timeout: float) -> ModelResponse: ...


@dataclass
class RunResult:
    task_id: str
    run_id: str
    mode: str
    provider: str
    model: str
    source: str
    status: str = "invalid_task"
    stop_reason: str = ""
    generated_files: list[str] = field(default_factory=list)
    dev_tests: dict | None = None
    independent_tests: dict | None = None
    resolved: bool | None = None
    calls: int = 0
    retries: int = 0
    repairs: int = 0
    reflections: int = 0
    stagnations: int = 0
    tool_calls: int = 0
    test_runs: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_tokens: int | None = None
    estimated_cost_usd: float | None = None
    estimated_cost_cny: float | None = None
    response_model: str = ""
    unknown_cost_requests: int = 0
    duration: float = 0.0
    started_at: str = ""
    simulated: bool = False
    config: dict = field(default_factory=dict)
    environment: dict = field(default_factory=dict)
    batch_id: str | None = None
    task_fingerprint: str = ""
    model_backend: str = "external"
    changed_source_files: list[str] = field(default_factory=list)
    repair_types: list[str] = field(default_factory=list)
    independent_duration: float | None = None
    total_duration: float | None = None
    tdd: dict | None = None
    mutation: dict | None = None

