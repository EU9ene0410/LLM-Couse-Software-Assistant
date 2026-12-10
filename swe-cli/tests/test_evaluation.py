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
