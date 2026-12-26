"""Finder entry point. Only the signed bundle supplies application resources."""
import os
from pathlib import Path
import sys

from swe_assistant import credentials
from swe_assistant.desktop import launch_desktop


def main():
    if sys.platform != "darwin" or not getattr(sys, "frozen", False):
        raise RuntimeError("源码启动请运行 swe_cli.py")
    assets = Path(sys.executable).resolve().parents[1] / "Resources" / "assistant"
    data = credentials.macos_data_dir()
    credentials._check_directory(data)
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (data / "runs").is_symlink() or (data / "sandbox").is_symlink():
        raise ValueError("运行数据目录不能是符号链接")
    os.environ.setdefault("SWE_SANDBOX_TMPDIR", str(data / "sandbox"))
    os.environ.setdefault("SSL_CERT_FILE", str(assets / "cacert.pem"))
    launch_desktop(assets, data / "runs")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Finder has no terminal. Show a useful error without exposing secrets or task data.
        from AppKit import NSAlert, NSApplication
        NSApplication.sharedApplication()
        alert = NSAlert.alloc().init()
        alert.setMessageText_("AI 软件开发助手无法启动")
        alert.setInformativeText_(
            f"请确认应用包完整，并检查当前用户对应用数据目录的访问权限。\n"
            f"{credentials.macos_data_dir()}\n错误类型：{type(exc).__name__}"
        )
        alert.addButtonWithTitle_("退出")
        alert.runModal()
        raise SystemExit(1) from exc
