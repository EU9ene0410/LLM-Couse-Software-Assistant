from dataclasses import asdict
import ast
import gzip
import json

import pytest

from swe_assistant.bug_tasks import custom_tasks
from swe_assistant.config import load_config
from swe_assistant.datasets import prepare_data, load_manifest, public_task, manifest_file, sha256, write_json
from swe_assistant.models import AgentConfig, RunResult
from swe_assistant.reporting import build_report
from swe_assistant.sandbox import RUNNER


def test_runner_is_valid_python():
    ast.parse(RUNNER)


def test_config_rejects_misspellings_and_invalid_limits(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("max_call = 3\n")
    with pytest.raises(ValueError, match="未知配置"):
        load_config(path)
    for settings in ({"max_calls": 0}, {"test_timeout": float("nan")}, {"max_calls": True}, {"budget_usd": 1}, {"budget_cny": 1}, {"temperature": "zero"}):
        with pytest.raises(ValueError):
            AgentConfig(**settings)


def test_fixed_sampling_hashes_and_no_answer_leakage(tmp_path, monkeypatch):
    # Explicit synthetic raw fixture tests the importer, not benchmark correctness.
    rows = [{"task_id": f"HumanEval/{i}", "prompt": "def f():\n    \"\"\"Return one.\"\"\"\n", "test": "def check(candidate):\n    assert candidate() == 1\n", "canonical_solution": "    return 1\n", "entry_point": "f"} for i in range(164)]
    raw = tmp_path / "fixture.gz"
    raw.write_bytes(gzip.compress("\n".join(json.dumps(r) for r in rows).encode()))
    monkeypatch.setattr("swe_assistant.datasets.EXPECTED_SHA256", sha256(raw))
    one, two = tmp_path / "one" / "manifest.json", tmp_path / "two" / "manifest.json"
    a, created = prepare_data(one, raw)
    b, _ = prepare_data(two, raw)
    assert created and len(a["tasks"]) == 30
    assert [r["id"] for r in a["tasks"]] == [r["id"] for r in b["tasks"]]
    assert sum(r["source"] == "HumanEval" for r in a["tasks"]) == 20
    for row in load_manifest(one)["tasks"]:
        task = public_task(one, row)
        assert "canonical_solution" not in task.public_dict() and "test_hidden.py" not in task.initial_files
    _, created = prepare_data(one, raw)
    assert not created
    target = manifest_file(one, a["tasks"][0]["task"])
    target.write_text("tampered")
    with pytest.raises(ValueError, match="哈希"):
        load_manifest(one)


def test_all_custom_references_pass_and_bugs_fail_trusted_authored_checks():
    # Only repository-authored fixtures execute here; never model output.
    assert len(custom_tasks()) == 10
    for row in custom_tasks():
        # Translate the known 'from solution import ...' line into an injected namespace.
        assertions = "\n".join(row["hidden"].splitlines()[1:])
        for implementation, expected in [(row["reference"], True), (row["task"]["initial_files"]["solution.py"], False)]:
            namespace = {}
            exec(compile(implementation, "trusted_reference", "exec"), namespace)
            exec(compile(assertions, "trusted_checks", "exec"), namespace)
            passed = True
            try:
                namespace["test_hidden"]()
            except (Exception, pytest.fail.Exception):
                passed = False
            assert passed is expected, row["task"]["id"]


def test_reports_preserve_infrastructure_failures_and_mock_exclusion(tmp_path):
    runs = tmp_path / "runs"
    rows = [RunResult("a", "1", "baseline", "deepseek", "m", "HumanEval", status="api_error", batch_id="b", duration=1),
            RunResult("b", "2", "baseline", "deepseek", "m", "HumanEval", status="completed", resolved=True, batch_id="b", duration=2),
            RunResult("a", "3", "agent", "mock", "script", "demo", status="completed", resolved=True, simulated=True)]
    for row in rows:
        write_json(runs / row.run_id / "result.json", asdict(row))
    write_json(runs / "batch-b" / "batch.json", {"batch_id": "b", "mode": "baseline", "task_ids": ["a", "b"], "manifest_sha256": "s"})
    broken = runs / "broken" / "result.json"
    broken.parent.mkdir()
    broken.write_text("{bad")
    output = tmp_path / "report.md"
    count, errors = build_report(runs, output)
    text = output.read_text()
    assert count == 3 and len(errors) == 1
    assert "50.0%" in text and "api_error" in text and "unknown" in text
    assert "真实模型 2 条，离线模拟 1 条" in text
    assert output.with_suffix(".csv").exists()


def test_recorder_does_not_redact_non_secret_env_substrings(tmp_path, monkeypatch):
    from swe_assistant.reporting import Recorder
    monkeypatch.setenv("TOKENIZERS_PARALLELISM", "disabled")
    monkeypatch.setenv("MAX_TOKENS", "100000")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "real-secret-value-123")
    rec = Recorder(tmp_path, secret_envs=("DEEPSEEK_API_KEY",))
    cleaned = rec.clean({"thinking": "disabled", "limit": "100000", "leak": "err: real-secret-value-123"})
    assert cleaned["thinking"] == "disabled"
    assert cleaned["limit"] == "100000"
    assert cleaned["leak"] == "err: [REDACTED]"
