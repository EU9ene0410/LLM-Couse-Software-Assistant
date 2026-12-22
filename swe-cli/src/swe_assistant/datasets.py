"""Pinned HumanEval sampling; private answers never enter Task or tool roots."""
from pathlib import Path
import gzip
import hashlib
import json
import random
import re
import urllib.request

from .bug_tasks import custom_tasks, multifile_tasks
from .models import Task

HUMANEVAL_REVISION = "b9453e8f1865df0a0057a1383767caa400acfbcf"
SOURCE_URL = f"https://raw.githubusercontent.com/openai/human-eval/{HUMANEVAL_REVISION}/data/HumanEval.jsonl.gz"
EXPECTED_SHA256 = "b796127e635a67f93fb35c04f4cb03cf06f38c8072ee7cee8833d7bee06979ef"
SEED = 20261111
MANIFEST_NAMES = {"standard": "eval_manifest.json", "multifile": "multifile_manifest.json",
                  "extended": "extended_manifest.json"}


def sha256(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def prepare_data(manifest: Path, source_file: Path | None = None, *, suite: str = "standard"):
    if suite not in MANIFEST_NAMES:
        raise ValueError("suite 必须为 standard、multifile 或 extended")
    manifest = manifest.resolve()
    if manifest.exists():
        data = load_manifest(manifest)
        if data.get("suite") != suite:
            raise ValueError(f"已有清单套件 {data.get('suite', '未知')} 与请求的 {suite} 不一致，请指定其他清单路径")
        return data, False
    root = manifest.parent
    root.mkdir(parents=True, exist_ok=True)
    selected = []
    raw_info = None
    if suite in {"standard", "extended"}:
        raw = root / "raw" / "HumanEval.jsonl.gz"
        raw.parent.mkdir(parents=True, exist_ok=True)
        if source_file is not None:
            content = source_file.read_bytes()
        elif raw.exists():
            content = raw.read_bytes()
        else:
            with urllib.request.urlopen(SOURCE_URL, timeout=30) as response:
                content = response.read(5_000_001)
        if len(content) > 5_000_000:
            raise ValueError("基准数据下载超过大小限制")
        if hashlib.sha256(content).hexdigest() != EXPECTED_SHA256:
            raise ValueError("HumanEval 原始数据与固定官方提交的 SHA-256 不匹配")
        records = [json.loads(line) for line in gzip.decompress(content).decode().splitlines() if line.strip()]
        if len(records) != 164 or len({r["task_id"] for r in records}) != 164:
            raise ValueError("预期官方 HumanEval 的 164 个唯一任务")
        if any(not re.fullmatch(r"HumanEval/\d+", r["task_id"]) or not all(isinstance(r.get(k), str) for k in ("prompt", "test", "entry_point", "canonical_solution")) for r in records):
            raise ValueError("HumanEval 数据格式无效")
        if raw.exists() and raw.read_bytes() != content:
            raise ValueError("已有原始数据不同，拒绝覆盖；请使用新的数据目录")
        if not raw.exists():
            raw.write_bytes(content)
        selected = random.Random(SEED).sample(sorted(records, key=lambda r: int(r["task_id"].split("/")[-1])), 20)
        selected.sort(key=lambda r: int(r["task_id"].split("/")[-1]))
        raw_info = {"url": SOURCE_URL, "revision": HUMANEVAL_REVISION, "license": "MIT",
                    "sha256": sha256(raw), "imported_from_local_file": source_file is not None}
    entries = []
    pending = {}

    def store(task_data, hidden, reference=None, reference_files=None):
        task = Task(**task_data)
        slug = task.id.replace("/", "_")
        paths = {"task": root / "tasks" / (slug + ".json"),
                 "hidden": root / "private" / slug / "test_hidden.py"}
        if reference_files is not None:
            paths["reference_files"] = root / "private" / slug / "reference_files.json"
        else:
            paths["reference"] = root / "private" / slug / "reference.py"
        pending[paths["task"]] = json.dumps(task.public_dict(), ensure_ascii=False, indent=2) + "\n"
        pending[paths["hidden"]] = hidden
        if reference_files is not None:
            pending[paths["reference_files"]] = json.dumps(reference_files, ensure_ascii=False, indent=2) + "\n"
        else:
            pending[paths["reference"]] = reference
        entries.append({"id": task.id, "kind": task.kind, "source": task.source,
                        **{k: {"path": p.relative_to(root).as_posix(), "sha256": hashlib.sha256(pending[p].encode()).hexdigest()}
                           for k, p in paths.items()}})

    for row in selected:
        entry = row["entry_point"]
        hidden = row["test"] + f"\n\ndef test_humaneval():\n    from solution import {entry}\n    check({entry})\n"
        store({"id": row["task_id"], "kind": "generate", "requirement": row["prompt"],
               "entry_point": entry, "initial_files": {}, "source": "HumanEval"}, hidden, row["prompt"] + row["canonical_solution"])
    if suite in {"standard", "extended"}:
        for row in custom_tasks():
            store(row["task"], row["hidden"], row["reference"])
    multifile_count = 0
    if suite in {"multifile", "extended"}:
        mf_rows = multifile_tasks()
        multifile_count = len(mf_rows)
        for row in mf_rows:
            store(row["task"], row["hidden"], reference_files=row["reference_files"])
    # Suites share files. Never rewrite a task that another validated manifest may reference.
    for path, text in pending.items():
        if path.is_symlink() or any(p.is_symlink() for p in path.parents if p.is_relative_to(root)):
            raise ValueError(f"数据目录禁止符号链接: {path}")
        if path.exists() and path.read_bytes() != text.encode():
            raise ValueError(f"已有数据文件内容不一致，拒绝覆盖: {path}")
    for path, text in pending.items():
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(text.encode())
    data = {"schema_version": 2, "suite": suite, "seed": SEED,
            "human_eval_count": len(selected),
            "custom_bug_count": 10 if suite in {"standard", "extended"} else 0,
            "multifile_bug_count": multifile_count,
            "source": raw_info or {"license": "MIT", "type": "repository-authored-multifile"},
            "reference_validation": "not_run", "tasks": entries}
    write_json(manifest, data)
    return data, True


def manifest_file(manifest: Path, record: dict):
    relative = record["path"]
    if not isinstance(relative, str) or Path(relative).is_absolute() or ".." in Path(relative).parts:
        raise ValueError("数据清单路径必须位于清单目录内")
    root = manifest.parent.resolve()
    path = root / relative
    cursor = root
    for part in Path(relative).parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise ValueError("数据清单禁止符号链接")
    if not path.resolve().is_relative_to(root) or sha256(path) != record["sha256"]:
        raise ValueError(f"数据文件哈希不匹配或路径越界: {relative}")
    return path


def load_manifest(manifest: Path):
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if data.get("schema_version") not in {1, 2} or not isinstance(data.get("tasks"), list) or not data["tasks"]:
        raise ValueError("无效数据清单")
    ids = [row["id"] for row in data["tasks"]]
    if len(ids) != len(set(ids)):
        raise ValueError("清单任务 ID 重复")
    for row in data["tasks"]:
        task = Task(**json.loads(manifest_file(manifest, row["task"]).read_text(encoding="utf-8")))
        if (task.id, task.kind, task.source) != (row["id"], row["kind"], row["source"]):
            raise ValueError("清单与任务内容不一致")
        manifest_file(manifest, row["hidden"])
        if "reference_files" in row:
            manifest_file(manifest, row["reference_files"])
        elif "reference" in row:
            manifest_file(manifest, row["reference"])
        else:
            raise ValueError("清单缺少参考实现记录")
    # Historical v1 standard manifests have no suite or multifile count. Only normalize
    # in memory so their original bytes and Docker validation hashes stay unchanged.
    counts = {key: sum(r["source"] == source for r in data["tasks"]) for key, source in (
        ("human_eval_count", "HumanEval"), ("custom_bug_count", "custom-bug-v1"),
        ("multifile_bug_count", "custom-multifile-v1"))}
    if data["schema_version"] == 1 and "suite" not in data and tuple(counts.values()) == (20, 10, 0):
        data["suite"] = "standard"
    if "suite" in data or data["schema_version"] == 2:
        expected = {"standard": (20, 10, 0), "multifile": (0, 0, 4), "extended": (20, 10, 4)}
        if expected.get(data.get("suite")) != tuple(counts.values()) or sum(counts.values()) != len(ids):
            raise ValueError("清单套件与任务来源或数量不一致")
        for key, value in counts.items():
            if data["schema_version"] == 1:
                data.setdefault(key, value)
            if data.get(key) != value:
                raise ValueError(f"清单计数不一致: {key}")
    return data


def reference_files(manifest: Path, row: dict) -> dict[str, str]:
    if "reference_files" in row:
        data = json.loads(manifest_file(manifest, row["reference_files"]).read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not data or any(not isinstance(k, str) or not isinstance(v, str) for k, v in data.items()):
            raise ValueError("reference_files 格式无效")
        return data
    return {"solution.py": manifest_file(manifest, row["reference"]).read_text(encoding="utf-8")}


def load_development_tasks(path: Path) -> list[Task]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list) or not raw:
        raise ValueError("开发集文件必须为非空任务列表")
    tasks = [Task(**item) for item in raw]
    if len({t.id for t in tasks}) != len(tasks):
        raise ValueError("开发集任务 ID 重复")
    return tasks


def public_task(manifest, row):
    return Task(**json.loads(manifest_file(manifest, row["task"]).read_text(encoding="utf-8")))


def hidden_tests(manifest, row):
    return {"test_hidden.py": manifest_file(manifest, row["hidden"]).read_text(encoding="utf-8")}
