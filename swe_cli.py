"""项目入口。点击运行打开桌面工作台，web 启动浏览器版，interactive 使用终端菜单。"""
from importlib.util import find_spec
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "swe-cli" / "src"))

if __name__ == "__main__":
    # An IDE may start this file with the system Python instead of the project venv.
    venv = Path(__file__).resolve().parent / ".venv"
    python = venv / "bin" / "python"
    if (len(sys.argv) == 1 and Path(sys.prefix).resolve() != venv and (venv / "pyvenv.cfg").is_file()
            and Path(sys.executable).absolute() != python and python.is_file()
            and (find_spec("webview") is None or find_spec("typer") is None)):
        os.execv(str(python), [str(python), str(Path(__file__).resolve())])
    from swe_assistant.cli import main
    main()
