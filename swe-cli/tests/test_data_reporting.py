from dataclasses import asdict
import ast
import gzip
import json

import pytest

from swe_assistant.bug_tasks import custom_tasks, multifile_tasks
from swe_assistant.config import load_config
from swe_assistant.datasets import prepare_data, load_manifest, public_task, manifest_file, sha256, write_json
from swe_assistant.evaluator import validate_data
from swe_assistant.models import AgentConfig, RunResult, ToolResult
from swe_assistant.reporting import build_report
from swe_assistant.sandbox import RUNNER
from swe_assistant.viewer import export_dashboard, serve_dashboard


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
    with pytest.raises(ValueError, match="套件"):
        prepare_data(one, raw, suite="extended")
    # A v1 plan may have been validated against its original byte-for-byte hash.
    legacy = {k: v for k, v in a.items() if k not in {"suite", "multifile_bug_count"}}
    legacy["schema_version"] = 1
    write_json(one, legacy)
    old_hash = sha256(one)
    restored, created = prepare_data(one)
    assert not created and restored["suite"] == "standard" and sha256(one) == old_hash
    extended, _ = prepare_data(one.with_name("extended.json"), raw, suite="extended")
    assert len(extended["tasks"]) == 34 and load_manifest(one)["suite"] == "standard"
    target = manifest_file(one, a["tasks"][0]["task"])
    target.write_text("tampered")
    with pytest.raises(ValueError, match="哈希"):
        load_manifest(one)
    with pytest.raises(ValueError, match="拒绝覆盖"):
        prepare_data(one.with_name("different.json"), raw)
    assert target.read_text() == "tampered"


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


def test_multifile_suite_manifest_and_report_batch_filters_and_viewer(tmp_path, monkeypatch):
    mf_manifest = tmp_path / "mf" / "multifile_manifest.json"
    data, created = prepare_data(mf_manifest, suite="multifile")
    assert created and len(data["tasks"]) == 4 == len(multifile_tasks())
    for row in load_manifest(mf_manifest)["tasks"]:
        task = public_task(mf_manifest, row)
        assert "reference_files" not in task.public_dict() and "test_hidden.py" not in task.initial_files

    class MultifileSandboxDouble:
        metadata = {"id": "mf-double"}
        def check(self):
            return True, self.metadata
        def run(self, workspace, *, timeout, hidden_tests=None):
            # Buggy files in initial_files lack reference markers such as 'copy.deepcopy' / 'heapq' / '100.0' / 'round('
            texts = "\n".join(p.read_text() for p in workspace.rglob("*.py"))
            is_ref = any(token in texts for token in ("value / 100.0", "heapq", "status >= 500", "copy.deepcopy"))
            return ToolResult("", is_ref, collected=1, passed=1 if is_ref else 0, error_kind="" if is_ref else "failed_tests")

    outcome = validate_data(mf_manifest, MultifileSandboxDouble())
    assert outcome["valid"] is True

    runs = tmp_path / "runs"
    batch_run = RunResult("pkg_bug/order_pricing", "r-batch", "agent", "deepseek", "deepseek-flash",
                          "custom-multifile-v1", status="completed", resolved=True, batch_id="b1",
                          reflections=1, stagnations=0, duration=2.5, estimated_cost_cny=0.003)
    adhoc_run = RunResult("interactive/1", "r-adhoc", "agent", "deepseek", "deepseek-flash",
                          "interactive", status="api_error", resolved=None, batch_id=None, duration=0.5)
    write_json(runs / "batch-b1" / "r-batch" / "result.json", asdict(batch_run))
    (runs / "batch-b1" / "r-batch" / "events.jsonl").write_text(
        json.dumps({"event": "reflection", "count": 1, "structured": True, "phenomenon": "<script>alert(1)</script>", "root_cause": "tax order", "hypothesis": "fix"}) + "\n",
        encoding="utf-8",
    )
    write_json(runs / "batch-b1" / "batch.json", {"batch_id": "b1", "mode": "agent", "provider": "deepseek", "model": "deepseek-flash", "task_ids": ["pkg_bug/order_pricing"], "manifest_sha256": "h1"})
    write_json(runs / "r-adhoc" / "result.json", asdict(adhoc_run))

    filtered_md = tmp_path / "filtered.md"
    count, errors = build_report(runs, filtered_md, batches_only=True)
    assert count == 1 and not errors and "interactive/1" not in filtered_md.read_text()

    by_id_md = tmp_path / "by_id.md"
    count_id, _ = build_report(runs, by_id_md, batch_ids=["b1"])
    assert count_id == 1 and "100.0%" in by_id_md.read_text()

    with pytest.raises(ValueError, match="未找到指定批次"):
        build_report(runs, tmp_path / "missing.md", batch_ids=["nonexistent"])

    monkeypatch.setenv("DEEPSEEK_API_KEY", "viewer-secret-token")
    dashboard = export_dashboard(runs, tmp_path / "dashboard.html", batches_only=True)
    html_text = dashboard.read_text(encoding="utf-8")
    assert "pkg_bug/order_pricing" in html_text and "interactive/1" not in html_text
    assert "</script><script>" not in html_text and "<\\/script>" in html_text
    with pytest.raises(ValueError, match="回环地址"):
        serve_dashboard(runs, host="0.0.0.0")


def test_suite_and_count_must_agree_with_manifest_tasks(tmp_path):
    manifest = tmp_path / "mf.json"
    data, _ = prepare_data(manifest, suite="multifile")
    for change in ({"suite": "standard"}, {"multifile_bug_count": 3}, {"schema_version": 999}):
        write_json(manifest, {**data, **change})
        with pytest.raises(ValueError, match="清单"):
            load_manifest(manifest)


def test_report_pairs_repeats_by_experiment_model_and_image_and_preserves_unknowns(tmp_path):
    runs = tmp_path / "runs"
    for experiment in ("one", "two", "wrong-model", "wrong-image"):
        for mode in ("baseline", "agent"):
            bid = f"{experiment}-{mode}"
            run_id = f"run-{bid}"
            is_agent = mode == "agent"
            model = "other" if is_agent and experiment == "wrong-model" else "model"
            image = "other" if is_agent and experiment == "wrong-image" else "image"
            result = RunResult("bug/one", run_id, mode, "qwen", "alias", "custom", batch_id=bid,
                               status="completed", resolved=is_agent, response_model=model, task_fingerprint="fp",
                               environment={"sandbox": {"id": image}}, config={"max_calls": 4}, duration=1.25,
                               independent_tests={"collected": 1, "duration": 0.25}, repairs=1, repair_types=["mixed"])
            write_json(runs / bid / run_id / "result.json", asdict(result))
            write_json(runs / bid / "batch.json", {"batch_id": bid, "mode": mode, "experiment_id": experiment,
                       "manifest_sha256": "hash", "task_ids": [result.task_id], "run_ids": [run_id]})
            write_json(runs / bid / run_id / "workspace" / "result.json", {"user_file": "ignored"})
    output = tmp_path / "paired.md"
    count, errors = build_report(runs, output, batches_only=True)
    assert count == 8 and errors == []
    text = output.read_text()
    assert "配对 2 组" in text and "Agent 成功 2" in text and "联合 8" in text
    assert "0.25s|1.50s" in text and "total_duration" in output.with_suffix(".csv").read_text()
    payload = export_dashboard(runs, tmp_path / "view.html").read_text()
    assert '"cost_cny": null' in payload and '"unknown_costs": 1' in payload


def test_duplicate_task_does_not_inflate_batch_success(tmp_path):
    runs = tmp_path / "runs"
    for rid in ("first", "second"):
        run = RunResult("a", rid, "agent", "qwen", "model", "custom", batch_id="batch", resolved=True)
        write_json(runs / rid / "result.json", asdict(run))
    write_json(runs / "batch.json", {"batch_id": "batch", "mode": "agent", "task_ids": ["a"]})
    count, errors = build_report(runs, tmp_path / "report.md")
    assert count == 1 and errors and "200.0%" not in (tmp_path / "report.md").read_text()
