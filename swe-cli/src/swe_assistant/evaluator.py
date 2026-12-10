from dataclasses import asdict
from pathlib import Path
import json
import tempfile
import uuid

from .agent import Agent
from .datasets import hidden_tests, load_manifest, manifest_file, public_task, sha256, write_json
from .reporting import Recorder, now


def independent_evaluation(result, directory, sandbox, tests, timeout):
    # Runs once, in a fresh container, after the Agent has irrevocably finished.
    # Result is recorded but NEVER appended to the Agent's messages.
    recorder = Recorder(directory)
    if not any(not p.startswith("tests/") and p.endswith(".py") for p in result.generated_files):
        result.resolved = False
        result.independent_tests = {"ok": False, "error_kind": "missing_artifact", "collected": 0}
    else:
        outcome = sandbox.run(directory / "workspace", timeout=timeout, hidden_tests=tests)
        result.independent_tests = asdict(outcome)
        result.resolved = None if outcome.error_kind == "sandbox_error" else bool(outcome.ok and outcome.collected > 0)
    result.environment["sandbox"] = getattr(sandbox, "metadata", {})
    recorder.event("independent_evaluation", outcome=result.independent_tests, resolved=result.resolved)
    recorder.result(result)


def validate_data(manifest: Path, sandbox, timeout=30.0, progress=None):
    data = load_manifest(manifest)
    ok, reason = sandbox.check()
    if not ok:
        raise ValueError(str(reason))
    results = []
    for row in data["tasks"]:
        if progress:
            progress(f"验证参考实现和初始 Bug：{row['id']}")
        with tempfile.TemporaryDirectory(prefix="swe-reference-") as tmp:
            workspace = Path(tmp)
            reference = manifest_file(manifest, row["reference"]).read_text(encoding="utf-8")
            (workspace / "solution.py").write_text(reference, encoding="utf-8")
            correct = sandbox.run(workspace, timeout=timeout, hidden_tests=hidden_tests(manifest, row))
            buggy = None
            if row["kind"] == "fix":
                (workspace / "solution.py").write_text(public_task(manifest, row).initial_files["solution.py"], encoding="utf-8")
                buggy = sandbox.run(workspace, timeout=timeout, hidden_tests=hidden_tests(manifest, row))
            valid = correct.ok and correct.collected > 0 and (buggy is None or (not buggy.ok and buggy.error_kind == "failed_tests" and buggy.collected > 0))
            results.append({"id": row["id"], "valid": valid, "reference": asdict(correct), "buggy": asdict(buggy) if buggy else None})
    record = {"manifest_sha256": sha256(manifest), "time": now(), "sandbox": sandbox.metadata,
              "valid": all(r["valid"] for r in results), "tasks": results}
    write_json(manifest.with_suffix(".validation.json"), record)
    return record


def evaluate(manifest: Path, mode, config, model_factory, sandbox, runs_dir: Path, progress=None):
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
    batch_id = uuid.uuid4().hex
    batch_dir = runs_dir / ("batch-" + batch_id)
    batch_dir.mkdir(parents=True, exist_ok=False)
    batch = {"batch_id": batch_id, "mode": mode, "provider": config.provider, "model": config.model,
             "config": asdict(config), "manifest_sha256": sha256(manifest), "task_ids": [r["id"] for r in data["tasks"]],
             "simulated": config.provider == "mock", "started_at": now(), "finished_at": None, "run_ids": []}
    write_json(batch_dir / "batch.json", batch)
    for row in data["tasks"]:
        task = public_task(manifest, row)
        result, directory = Agent(config, model_factory(), sandbox, batch_dir, progress).run(task, mode, batch_id)
        if result.status != "interrupted":
            independent_evaluation(result, directory, sandbox, hidden_tests(manifest, row), config.test_timeout)
        batch["run_ids"].append(result.run_id)
        write_json(batch_dir / "batch.json", batch)
        if result.status == "interrupted":
            break
    batch["finished_at"] = now()
    write_json(batch_dir / "batch.json", batch)
    return batch_dir
