from dataclasses import asdict

from swe_assistant.datasets import write_json
from swe_assistant.models import RunResult
from swe_assistant.reporting import build_report


def test_reserved_adapter_errors_are_not_real_model_experiments(tmp_path):
    result = RunResult("pending", "reserved-1", "agent", "deepseek", "pending", "user",
                       status="api_error", model_backend="reserved")
    write_json(tmp_path / "runs" / "reserved-1" / "result.json", asdict(result))
    build_report(tmp_path / "runs", tmp_path / "report.md")
    text = (tmp_path / "report.md").read_text()
    assert "真实模型 0 条，离线模拟 0 条，预留接口未接入 1 条" in text
