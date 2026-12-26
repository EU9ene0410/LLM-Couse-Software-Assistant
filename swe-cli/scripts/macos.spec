# -*- mode: python ; coding: utf-8 -*-
"""Run from swe-cli with python -m PyInstaller scripts/macos.spec on macOS."""
import os
from pathlib import Path
import sys
import sysconfig
import tomllib

import certifi

if sys.platform != "darwin":
    raise SystemExit("请在 macOS 上打包")
root = Path(SPECPATH).resolve().parent
sys.path.insert(0, SPECPATH)
from macos_icon import make_icon

app_name = "AI 软件开发助手"
destination = Path(DISTPATH) / (app_name + ".app")
if destination.exists() or destination.is_symlink():
    raise SystemExit("目标已存在。请通过 --distpath 选择新的输出目录，保留旧版应用。")
os.environ["PYINSTALLER_STRICT_BUNDLE_CODESIGN_ERROR"] = "1"
os.environ["PYINSTALLER_VERIFY_BUNDLE_SIGNATURE"] = "1"
version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
target = str(sysconfig.get_config_var("MACOSX_DEPLOYMENT_TARGET") or "11.0")
package = root / "src" / "swe_assistant"

# Explicit files only. Do not include the virtual environment, runs, datasets or reports.
resources = [
    "configs/deepseek.toml", "configs/qwen-coder.toml", "configs/mock.toml",
    "docker/Dockerfile", "docker/requirements.txt",
    "examples/average/task.md", "examples/average/responses.json",
    "examples/buggy_search/ablation.json",
]
for example in ("buggy_average", "buggy_search"):
    for name in ("task.md", "responses.json", "project/solution.py", "project/tests/test_solution.py"):
        resources.append(f"examples/{example}/{name}")

datas = [(certifi.where(), "assistant")]
for path in resources:
    source = root / path
    if source.resolve() != source or not source.is_file():
        raise SystemExit(f"缺少常规资源文件 {path}")
    datas.append((str(source), str(Path("assistant") / Path(path).parent)))
for name in ("studio.html", "studio.css", "studio.js", "studio_results.js", "dashboard.html"):
    source = package / name
    if source.resolve() != source or not source.is_file():
        raise SystemExit(f"缺少常规界面文件 {name}")
    datas.append((str(source), "swe_assistant"))

analysis = Analysis(
    [str(package / "macos_app.py")],
    pathex=[str(root / "src")],
    datas=datas,
    hiddenimports=["webview.platforms.cocoa", "UniformTypeIdentifiers"],
    excludes=["pytest", "typer", "tkinter", "webview.platforms.qt", "webview.platforms.gtk",
              "webview.platforms.android", "webview.platforms.winforms", "webview.platforms.cef"],
)
pyz = PYZ(analysis.pure)
exe = EXE(pyz, analysis.scripts, [], exclude_binaries=True, name="SWEAssistant",
          console=False, upx=False, argv_emulation=False)
app = BUNDLE(
    exe, analysis.binaries, analysis.datas,
    name=destination.name,
    icon=make_icon(Path(workpath)),
    bundle_identifier="local.llmsoftware.SWEAssistant",
    version=version,
    info_plist={
        "CFBundleName": app_name,
        "CFBundleDisplayName": app_name,
        "CFBundleVersion": version,
        "CFBundleDevelopmentRegion": "zh_CN",
        "LSMinimumSystemVersion": target if "." in target else target + ".0",
        "LSApplicationCategoryType": "public.app-category.developer-tools",
        "NSHighResolutionCapable": True,
    },
)
