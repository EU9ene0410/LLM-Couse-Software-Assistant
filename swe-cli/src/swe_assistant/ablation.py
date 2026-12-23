"""Run the same ordered tasks under four fixed feature sets."""
from dataclasses import asdict
import json
import uuid

from .datasets import sha256, write_json
from .evaluator import evaluate, validated_manifest
from .experiments import ARMS
from .mutation import MAX_MUTANTS
from .providers import ScriptedModel, create_model
from .reporting import build_report, now


def _load_replay(path, task_ids):
    scripts = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(scripts, dict) or not scripts or not scripts.keys() <= set(task_ids):
        raise ValueError("离线回放必须按清单中的任务 ID 提供非空脚本")
    for task_id, group in scripts.items():
        if not isinstance(group, dict) or group.keys() != ARMS.keys():
            raise ValueError(f"{task_id} 缺少完整的四组回放")
        for arm, responses in group.items():
            if not isinstance(responses, list) or not responses or not all(isinstance(r, dict) for r in responses):
                raise ValueError(f"{task_id} 的 {arm} 应为非空响应列表")
    return scripts


def run_ablation(manifest, config, sandbox, runs_dir, *, replay=None, mutants=0, progress=None):
    simulated = config.provider == "mock"
    if simulated != (replay is not None):
        raise ValueError("仅 mock 实验可用且必须提供回放脚本")
    if not 0 <= mutants <= MAX_MUTANTS:
        raise ValueError("变异体数量超出范围")
    data = validated_manifest(manifest, sandbox)
    task_ids = [row["id"] for row in data["tasks"]]
    scripts = _load_replay(replay, task_ids) if simulated else None
    if scripts:
        task_ids = [task_id for task_id in task_ids if task_id in scripts]
    experiment_id = uuid.uuid4().hex
    directory = runs_dir / ("ablation-" + experiment_id)
    directory.mkdir(parents=True, exist_ok=False)
    checkpoint = directory / "ablation.json"
    plan = {"experiment_id": experiment_id, "status": "running", "started_at": now(),
            "config": asdict(config), "manifest_sha256": sha256(manifest), "sandbox_id": sandbox.metadata["id"],
            "task_ids": task_ids, "mutants": mutants, "tdd": False, "simulated": simulated,
            "replay_sha256": sha256(replay) if replay else None,
            "arms": {mode: asdict(arm) for mode, arm in ARMS.items()}, "batches": {}}
    write_json(checkpoint, plan)
    for mode in ARMS:
        if progress:
            progress(f"{mode} | {len(task_ids)} 道任务 | {directory}")
        if sha256(manifest) != plan["manifest_sha256"] or not sandbox.check()[0] or sandbox.metadata["id"] != plan["sandbox_id"]:
            raise ValueError("实验过程中数据清单或沙箱镜像发生变化，已停止对照")
        if scripts:
            responses = iter(scripts[task_id][mode] for task_id in task_ids)

        def factory():
            return ScriptedModel(next(responses)) if scripts else create_model(config)

        batch_dir = evaluate(manifest, mode, config, factory, sandbox, directory, progress,
                             experiment_id=experiment_id, mutants=mutants, task_ids=task_ids)
        batch = json.loads((batch_dir / "batch.json").read_text(encoding="utf-8"))
        plan["batches"][mode] = batch["batch_id"]
        write_json(checkpoint, plan)
        if batch["status"] != "completed":
            plan["status"] = batch["status"]
            break
    else:
        plan["status"] = "completed"
    plan["finished_at"] = now()
    write_json(checkpoint, plan)
    _, errors = build_report(directory, directory / "comparison.md", batches_only=True)
    if errors:
        raise ValueError(f"实验记录不完整，请检查 {directory / 'comparison.md'}")
    return directory, plan
