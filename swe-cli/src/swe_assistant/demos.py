"""Built-in, strictly offline tasks shared by both local entry points."""
import json
from pathlib import Path

from .config import load_config
from .models import Task
from .providers import ScriptedModel, create_model
from .tools import project_files


EXAMPLES = {"generate": "average", "average": "buggy_average", "search": "buggy_search", "tdd": "buggy_search"}


def prepare_demo(assets: Path, case: str):
    if not isinstance(case, str) or case not in EXAMPLES:
        raise ValueError("--case 必须为 generate、average、search 或 tdd")
    settings = load_config(assets / "configs/mock.toml")
    if settings.provider != "mock":
        raise ValueError("离线示例只允许 mock 配置")
    folder = assets / "examples" / EXAMPLES[case]
    task = Task("demo/" + case, "generate" if case == "generate" else "fix",
                (folder / "task.md").read_text(encoding="utf-8"),
                initial_files={} if case == "generate" else project_files(folder / "project"), source="offline-demo")
    if case == "tdd":
        replay = json.loads((folder / "ablation.json").read_text(encoding="utf-8"))
        model = ScriptedModel(replay["bug/binary_search"]["agent"])
    else:
        model = create_model(settings, folder / "responses.json")
    return task, settings, model
