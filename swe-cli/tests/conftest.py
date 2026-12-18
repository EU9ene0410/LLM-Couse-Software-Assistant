"""Ordinary tests cannot make paid provider requests, even with a real env Key."""
import os
import pytest

from swe_assistant.models import ModelError
from swe_assistant.providers import OpenAICompatibleModel
from swe_assistant import credentials


@pytest.fixture(autouse=True)
def isolate_private_credentials(monkeypatch, tmp_path, request):
    if request.node.get_closest_marker("api") and os.environ.get("SWE_ASSISTANT_RUN_API_TESTS") == "1":
        return
    prefix = tmp_path / "credential-test-venv"
    prefix.mkdir()
    path = prefix / credentials.STORE_DIRECTORY / credentials.STORE_FILENAME
    monkeypatch.setattr(credentials, "credential_path", lambda: path)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)


@pytest.fixture(autouse=True)
def block_paid_requests(monkeypatch, request):
    if request.node.get_closest_marker("api") and os.environ.get("SWE_ASSISTANT_RUN_API_TESTS") == "1":
        return
    def blocked(*args, **kwargs):
        raise ModelError("离线测试禁止真实网络调用", request_sent=False)
    monkeypatch.setattr(OpenAICompatibleModel, "_open", blocked)
