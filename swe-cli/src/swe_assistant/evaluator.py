from dataclasses import asdict
from pathlib import Path
import json
import re
import tempfile
import time
import uuid

from .agent import Agent
from .datasets import hidden_tests, load_manifest, public_task, reference_files, sha256, write_json
from .models import RunResult
from .reporting import Recorder, now
from .tools import FileTools, is_test, safe_path


def independent_evaluation(result, directory, sandbox, tests, timeout):
    # Runs once, in a fresh container, after the Agent has irrevocably finished.
    # Result is recorded but NEVER appended to the Agent's messages.
    started = time.monotonic()
    recorder = Recorder(directory, secret_envs=(result.config.get("api_key_env", ""),))
    if result.status == "no_change":
        result.resolved = False
        result.independent_tests = {"ok": False, "error_kind": "no_change", "collected": 0}
    elif result.status == "invalid_output" or not any(not is_test(p) and p.endswith(".py") for p in result.generated_files):
        result.resolved = False
        result.independent_tests = {"ok": False, "error_kind": "missing_artifact", "collected": 0}
    else:
        outcome = sandbox.run(directory / "workspace", timeout=timeout, hidden_tests=tests)
        result.independent_tests = asdict(outcome)
        result.resolved = None if outcome.error_kind == "sandbox_error" else bool(outcome.ok and outcome.collected > 0)
    result.environment["sandbox"] = getattr(sandbox, "metadata", {})
    result.independent_duration = time.monotonic() - started
    result.total_duration = result.duration + result.independent_duration
    recorder.event("independent_evaluation", outcome=result.independent_tests, resolved=result.resolved)
    recorder.result(result)


def _populate_workspace(workspace: Path, files: dict[str, str]):
    for rel, content in files.items():
        if is_test(rel):
            continue
        target = safe_path(workspace, rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


def validate_data(manifest: Path, sandbox, timeout=30.0, progress=None):
    data = load_manifest(manifest)
    ok, reason = sandbox.check()
    if not ok:
        raise ValueError(str(reason))
    results = []
    for row in data["tasks"]:
        if progress:
            progress(f"验证参考实现和初始 Bug：{row['id']}")
        hidden = hidden_tests(manifest, row)
        with tempfile.TemporaryDirectory(prefix="swe-reference-") as tmp_ref:
            ref_ws = Path(tmp_ref)
            _populate_workspace(ref_ws, reference_files(manifest, row))
            correct = sandbox.run(ref_ws, timeout=timeout, hidden_tests=hidden)
        buggy = None
        if row["kind"] == "fix":
            with tempfile.TemporaryDirectory(prefix="swe-buggy-") as tmp_bug:
                bug_ws = Path(tmp_bug)
                _populate_workspace(bug_ws, public_task(manifest, row).initial_files)
                buggy = sandbox.run(bug_ws, timeout=timeout, hidden_tests=hidden)
        valid = correct.ok and correct.collected > 0 and (buggy is None or (not buggy.ok and buggy.error_kind == "failed_tests" and buggy.collected > 0))
        results.append({"id": row["id"], "valid": valid, "reference": asdict(correct), "buggy": asdict(buggy) if buggy else None})
    record = {"manifest_sha256": sha256(manifest), "time": now(), "sandbox": sandbox.metadata,
              "valid": all(r["valid"] for r in results), "tasks": results}
    write_json(manifest.with_suffix(".validation.json"), record)
    return record


def _resume_batch(batch_dir, plan):
    checkpoint = batch_dir / "batch.json"
    if batch_dir.is_symlink() or checkpoint.is_symlink():
        raise ValueError("续评路径不能是符号链接")
    batch = json.loads(checkpoint.read_text(encoding="utf-8"))
    if batch.get("status") != "interrupted" or any(batch.get(k) != v for k, v in plan.items()):
        raise ValueError("仅能续评配置、数据清单、实验编号与镜像均一致的中断批次")
    if len(batch["run_ids"]) > len(plan["task_ids"]):
        raise ValueError("续评记录超出计划任务数")
    pending = None
    for index, run_id in enumerate(tuple(batch["run_ids"])):
        directory = batch_dir / run_id
        record = directory / "result.json"
        if not re.fullmatch("[0-9a-f]{32}", run_id) or directory.is_symlink() or record.is_symlink():
            raise ValueError("无效的续评记录路径")
        result = RunResult(**json.loads(record.read_text(encoding="utf-8")))
        if (result.run_id != run_id or result.batch_id != plan["batch_id"] or result.config != plan["config"]
                or result.task_id != plan["task_ids"][index] or result.mode != plan["mode"]):
            raise ValueError("续评记录与批次任务不一致")
        if result.independent_tests is None:
            if index != len(batch["run_ids"]) - 1:
                raise ValueError("批次中间存在未验收记录")
            if result.status == "interrupted":
                batch.setdefault("interrupted_run_ids", []).append(run_id)
                batch["run_ids"].pop()
            else:
                workspace = directory / "workspace"
                if (not workspace.is_dir() or workspace.is_symlink()
                        or FileTools(workspace, None).fingerprint() != batch.get("pending_fingerprint")):
                    raise ValueError("待验收产物发生变化，无法续评")
                pending = result, directory
    return batch, pending


def evaluate(manifest: Path, mode, config, model_factory, sandbox, runs_dir: Path, progress=None,
             *, experiment_id="", resume=None):
    data = load_manifest(manifest)
    validation_path = manifest.with_suffix(".validation.json")
    if not validation_path.exists():
        raise ValueError("正式评估前请运行 validate-data，在 Docker 中验证参考实现与已知 Bug")
    validation = json.loads(validation_path.read_text(encoding="utf-8"))
    ok, reason = sandbox.check()
    if not ok:
        raise ValueError(str(reason))
    if not validation.get("valid") or validation.get("manifest_sha256") != sha256(manifest) or validation.get("sandbox", {}).get("id") != sandbox.metadata.get("id"):
        raise ValueError("数据验证未通过、清单改变或镜像不同，请重新 validate-data")
    if resume is not None and not re.fullmatch("[0-9a-f]{32}", resume):
        raise ValueError("续评需要完整的 32 位批次 ID")
    batch_id = resume or uuid.uuid4().hex
    batch_dir = runs_dir / ("batch-" + batch_id)
    plan = {"batch_id": batch_id, "mode": mode, "provider": config.provider, "model": config.model,
            "config": asdict(config), "manifest_sha256": sha256(manifest), "task_ids": [r["id"] for r in data["tasks"]],
            "simulated": config.provider == "mock", "experiment_id": experiment_id.strip(),
            "sandbox_id": sandbox.metadata["id"]}
    if resume:
        batch, pending = _resume_batch(batch_dir, plan)
    else:
        batch_dir.mkdir(parents=True, exist_ok=False)
        batch = {**plan, "started_at": now(), "finished_at": None, "run_ids": []}
        pending = None
    checkpoint = batch_dir / "batch.json"
    batch["status"] = "running"
    write_json(checkpoint, batch)
    try:
        start = len(batch["run_ids"]) - int(pending is not None)
        for row in data["tasks"][start:]:
            if pending is not None:
                result, directory = pending
                pending = None
            else:
                task = public_task(manifest, row)
                result, directory = Agent(config, model_factory(), sandbox, batch_dir, progress).run(task, mode, batch_id)
                batch["run_ids"].append(result.run_id)
                if result.status == "interrupted":
                    batch["status"] = "interrupted"
                    break
                batch["pending_fingerprint"] = FileTools(directory / "workspace", None).fingerprint()
                write_json(checkpoint, batch)
            independent_evaluation(result, directory, sandbox, hidden_tests(manifest, row), config.test_timeout)
            batch.pop("pending_fingerprint", None)
            write_json(checkpoint, batch)
        else:
            batch["status"] = "completed"
            batch["finished_at"] = now()
    except KeyboardInterrupt:
        batch["status"] = "interrupted"
    write_json(checkpoint, batch)
    return batch_dir
