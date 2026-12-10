"""项目入口：直接运行进入交互模式，使用 --help 查看所有子命令。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "swe-cli" / "src"))

if __name__ == "__main__":
    from swe_assistant.cli import main
    main()
