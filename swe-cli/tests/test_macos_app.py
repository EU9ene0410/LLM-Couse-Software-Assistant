"""Offline checks for the Finder entry point and a locally built macOS app."""
import os
from pathlib import Path
import plistlib
import stat
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from swe_assistant import cli, credentials, desktop, macos_app
from swe_assistant.credentials import credential_path
from swe_assistant.demos import EXAMPLES, prepare_demo
from swe_assistant.runtime import Runtime


@pytest.fixture
def frozen(tmp_path, monkeypatch):
    contents = tmp_path / "移动位置" / "AI 软件开发助手.app" / "Contents"
    system = SimpleNamespace(platform="darwin", frozen=True, executable=str(contents / "MacOS/SWEAssistant"))
    monkeypatch.setattr(macos_app, "sys", system)
    monkeypatch.setattr(credentials, "sys", system)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    # Test the real path selector only after redirecting both the platform and home.
    monkeypatch.setattr(credentials, "credential_path", credential_path)
    monkeypatch.setattr(macos_app, "launch_desktop", MagicMock())
    for key in ("SSL_CERT_FILE", "SWE_SANDBOX_TMPDIR", "DASHSCOPE_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(tmp_path)
    return contents, tmp_path / "home/Library/Application Support/SWEAssistant"


def test_bundle_uses_private_persistent_data_outside_app(frozen):
    contents, home = frozen
    macos_app.main()
    assets = contents / "Resources/assistant"
    macos_app.launch_desktop.assert_called_once_with(assets, home / "runs")
    assert os.environ["SSL_CERT_FILE"] == str(assets / "cacert.pem")
    assert os.environ["SWE_SANDBOX_TMPDIR"] == str(home / "sandbox")
    assert stat.S_IMODE(home.stat().st_mode) == 0o700
    assert not contents.exists() and not (Path.cwd() / "runs").exists()
    app = desktop.Desktop(cli.ASSETS, home / "runs")
    assert not app.preferences.info("deepseek")["saved"]
    app.preferences.apply("deepseek", {"max_calls": 4, "budget_cny": 0, "max_repairs": 1})
    path = credentials.save_credential("DEEPSEEK_API_KEY", "offline-test-placeholder")
    assert path == home / ".swe-assistant/credentials.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    macos_app.main()
    restored = desktop.Desktop(cli.ASSETS, home / "runs").preferences.info("deepseek")
    assert restored["budget_cny"] == 0 and restored["saved"]
    assert "offline-test-placeholder" not in str(restored)


@pytest.mark.parametrize("child", ["", "runs", "sandbox"])
def test_bundle_rejects_linked_data_directories(frozen, tmp_path, child):
    _, home = frozen
    link = home / child
    link.parent.mkdir(mode=0o700, parents=True)
    link.symlink_to(tmp_path)
    with pytest.raises(ValueError, match="符号链接"):
        macos_app.main()
    macos_app.launch_desktop.assert_not_called()


@pytest.mark.skipif(sys.platform != "darwin", reason="requires a local macOS bundle")
def test_built_macos_bundle():
    app = cli.ASSETS / "dist" / "AI 软件开发助手.app"
    if not app.exists():
        pytest.skip("build scripts/macos.spec to check the signed app")
    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(app)], check=True)
    contents = app / "Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    assert info["CFBundlePackageType"] == "APPL" and not info.get("LSBackgroundOnly")
    assert os.access(contents / "MacOS" / info["CFBundleExecutable"], os.X_OK)
    resources = contents / "Resources"
    assert (resources / info["CFBundleIconFile"]).is_file()
    assert (resources / "webview/js/api.js").is_file()
    for name in ("studio.html", "studio.js", "studio_results.js", "studio.css", "dashboard.html"):
        assert (resources / "swe_assistant" / name).is_file()
    assets = resources / "assistant"
    assert (assets / "cacert.pem").is_file()
    assert Runtime(assets)._archive()
    for case in EXAMPLES:
        task, config, _ = prepare_demo(assets, case)
        assert config.provider == "mock" and task.id == "demo/" + case
    private = {".venv", ".swe-assistant", "credentials.json", "desktop-settings.json", ".env", "runs", "reports", "data"}
    for path in app.rglob("*"):
        assert path.resolve(strict=True).is_relative_to(app.resolve())
        assert path.name not in private
