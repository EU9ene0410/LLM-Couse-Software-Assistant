"""Synthetic manifest + explicit doubles verify batch accounting, not benchmark scores."""
from pathlib import Path
import json

import pytest

from swe_assistant.datasets import sha256, write_json
from swe_assistant.evaluator import evaluate, validate_data
from swe_assistant.models import AgentConfig, Task, ToolResult
from swe_assistant.providers import ScriptedModel


class BatchSandboxDouble:
    metadata = {"id": "unit-test-double-image"}

    def check(self):
        return True, self.metadata

    def run(self, workspace, *, timeout, hidden_tests=None):
        return ToolResult("", True, collected=1, passed=1)


def synthetic_manifest(tmp_path):
    entries = []
    for index in range(3):
        task = Task(f"unit/{index}", "generate", "Return one", entry_point="f", source="synthetic-unit-fixture")
        paths = {"task": tmp_path / "tasks" / f"{index}.json", "hidden": tmp_path / "private" / f"test_{index}.py", "reference": tmp_path / "private" / f"ref_{index}.py"}
        write_json(paths["task"], task.public_dict())
        paths["hidden"].parent.mkdir(exist_ok=True)
        paths["hidden"].write_text("EVALUATOR_ONLY_SECRET")
        paths["reference"].write_text("def f(): return 1")
        entries.append({"id": task.id, "kind": task.kind, "source": task.source,
                        **{k: {"path": p.relative_to(tmp_path).as_posix(), "sha256": sha256(p)} for k, p in paths.items()}})
    manifest = tmp_path / "manifest.json"
    write_json(manifest, {"schema_version": 1, "tasks": entries})
    return manifest


def test_batch_keeps_api_failure_and_unique_runs_without_hidden_context(tmp_path):
    manifest = synthetic_manifest(tmp_path)
    sandbox = BatchSandboxDouble()
    assert validate_data(manifest, sandbox)["valid"]
    models = []
    class Capture(ScriptedModel):
        def complete(self, messages, *args, **kwargs):
            assert "EVALUATOR_ONLY_SECRET" not in json.dumps(messages)
            return super().complete(messages, *args, **kwargs)
    def factory():
        rows = [{"error": "injected transport failure"}] if len(models) == 1 else [{"content": json.dumps({"files": {"solution.py": "def f(): return 1", "tests/test_f.py": "def test_f(): pass"}})}]
        model = Capture(rows)
        models.append(model)
        return model
    config = AgentConfig(provider="mock")
    batch = evaluate(manifest, "baseline", config, factory, sandbox, tmp_path / "runs")
    plan = json.loads((batch / "batch.json").read_text())
    assert len(plan["task_ids"]) == len(plan["run_ids"]) == 3
    rows = [json.loads(p.read_text()) for p in batch.rglob("result.json")]
    assert sorted(row["status"] for row in rows) == ["api_error", "completed", "completed"]
    assert len({row["run_id"] for row in rows}) == 3
    assert all(row["simulated"] for row in rows)
    second = evaluate(manifest, "baseline", config, lambda: ScriptedModel([{"error": "offline fixture"}]), sandbox, tmp_path / "runs")
    assert second != batch and len(list((tmp_path / "runs").rglob("result.json"))) == 6


def test_evaluation_requires_current_reference_validation(tmp_path):
    manifest = synthetic_manifest(tmp_path)
    sandbox = BatchSandboxDouble()
    with pytest.raises(ValueError, match="validate-data"):
        evaluate(manifest, "baseline", AgentConfig(provider="mock"), lambda: None, sandbox, tmp_path / "runs")
    validate_data(manifest, sandbox)
    manifest.write_text(manifest.read_text() + "\n")
    with pytest.raises(ValueError, match="重新 validate-data"):
        evaluate(manifest, "baseline", AgentConfig(provider="mock"), lambda: None, sandbox, tmp_path / "runs")


def test_resume_mutation_does_not_repeat_model_or_independent_acceptance(tmp_path):
    manifest = synthetic_manifest(tmp_path)
    validate_data(manifest, BatchSandboxDouble())
    events = []

    class InterruptMutation(BatchSandboxDouble):
        def run(self, workspace, *, timeout, hidden_tests=None):
            if workspace.name == "workspace":
                events.append("accept" if hidden_tests else "develop")
                return super().run(workspace, timeout=timeout, hidden_tests=hidden_tests)
            if "interrupt" not in events:
                events.append("interrupt")
                raise KeyboardInterrupt
            node = next(iter(hidden_tests)) + "::test_f"
            if "return 0" in (workspace / "solution.py").read_text():
                return ToolResult("", False, exit_code=1, error_kind="failed_tests", collected=1, failed_ids=[node])
            return ToolResult("", True, exit_code=0, collected=1, passed=1, passed_ids=[node])

    def factory():
        events.append("model")
        return ScriptedModel([{"content": json.dumps({"files": {
            "solution.py": "def f(): return 1", "test_f.py": "def test_f(): pass",
        }})}])

    args = manifest, "baseline", AgentConfig(provider="mock"), factory, InterruptMutation(), tmp_path / "runs"
    root = evaluate(*args, mutants=1, task_ids=["unit/1"])
    interrupted = json.loads((root / "batch.json").read_text())
    assert interrupted["status"] == "interrupted"
    resume = interrupted["batch_id"]
    with pytest.raises(ValueError, match="配置"):
        evaluate(*args, resume=resume, mutants=2, task_ids=["unit/1"])
    evaluate(*args, resume=resume, mutants=1, task_ids=["unit/1"])
    assert events == ["model", "develop", "accept", "interrupt"]
    assert json.loads((root / "batch.json").read_text())["status"] == "completed"
    result = json.loads((root / interrupted["run_ids"][0] / "result.json").read_text())
    assert result["mutation"]["score"] == 1.0 and result["resolved"]
    assert result["total_duration"] == pytest.approx(
        result["duration"] + result["independent_duration"] + result["mutation"]["duration"])


@pytest.mark.parametrize("phase", ["model", "independent"])
def test_resume_reuses_evaluated_tasks_and_unscored_artifacts(tmp_path, phase):
    from swe_assistant.reporting import selected_runs
    manifest = synthetic_manifest(tmp_path)
    sandbox = BatchSandboxDouble()
    validate_data(manifest, sandbox)
    config = AgentConfig(provider="mock")
    calls = []
    class Model:
        def complete(self, messages, tools, **kwargs):
            calls.append(json.loads(messages[1]["content"])["id"])
            if phase == "model" and len(calls) == 2:
                raise KeyboardInterrupt
            from swe_assistant.models import ModelResponse
            return ModelResponse(content=json.dumps({"files": {"solution.py": "def f(): return 1"}}))

    class InterruptedSandbox(BatchSandboxDouble):
        stopped = False
        def run(self, workspace, *, timeout, hidden_tests=None):
            if phase == "independent" and hidden_tests and not self.stopped and len(calls) == 2:
                self.stopped = True
                raise KeyboardInterrupt
            return super().run(workspace, timeout=timeout, hidden_tests=hidden_tests)
    args = manifest, "baseline", config, Model, InterruptedSandbox(), tmp_path / "runs"
    root = evaluate(*args, experiment_id="one")
    plan = json.loads((root / "batch.json").read_text())
    assert plan["status"] == "interrupted" and len(plan["run_ids"]) == 2
    resume = plan["batch_id"]
    with pytest.raises(ValueError, match="配置"):
        evaluate(*args, experiment_id="two", resume=resume)
    if phase == "independent":
        artifact = root / plan["run_ids"][1] / "workspace/solution.py"
        original = artifact.read_bytes()
        artifact.write_text("# changed")
        with pytest.raises(ValueError, match="产物"):
            evaluate(*args, experiment_id="one", resume=resume)
        artifact.write_bytes(original)
    assert evaluate(*args, experiment_id="one", resume=resume) == root
    finished = json.loads((root / "batch.json").read_text())
    assert finished["status"] == "completed" and finished["finished_at"]
    assert calls == ["unit/0", "unit/1"] + (["unit/1"] if phase == "model" else []) + ["unit/2"]
    assert finished["run_ids"][0] == plan["run_ids"][0]
    rows, _, errors = selected_runs(root, True, None)
    assert not errors and len(rows) == 3 and all(r["resolved"] and r["total_duration"] >= r["duration"] for r in rows)
    with pytest.raises(ValueError, match="中断批次"):
        evaluate(*args, experiment_id="one", resume=resume)
