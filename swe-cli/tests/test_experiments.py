"""Synthetic verdicts exercise counting. Only Docker runs the actual example."""
import ast
import csv
from dataclasses import asdict
import json

import pytest
from typer.testing import CliRunner

from swe_assistant.ablation import run_ablation
from swe_assistant.bug_tasks import custom_tasks
from swe_assistant.cli import ASSETS, app
from swe_assistant.datasets import load_manifest, sha256, write_json
from swe_assistant.evaluator import validate_data
from swe_assistant.experiments import ARMS
from swe_assistant.models import AgentConfig, RunResult, ToolResult
from swe_assistant.mutation import evaluate_mutations, mutants
from swe_assistant.reporting import build_report
from swe_assistant.sandbox import DockerSandbox
from swe_assistant.tools import file_map
from swe_assistant.viewer import render_dashboard_html


@pytest.fixture
def search_manifest(tmp_path):
    case = next(case for case in custom_tasks() if case["task"]["id"] == "bug/binary_search")
    row = {key: case["task"][key] for key in ("id", "kind", "source")}
    for key, name in (("task", "task.json"), ("hidden", "hidden.py"), ("reference", "reference.py")):
        path = tmp_path / name
        if key == "task":
            write_json(path, case[key])
        else:
            path.write_text(case[key], encoding="utf-8")
        row[key] = {"path": name, "sha256": sha256(path)}
    manifest = tmp_path / "manifest.json"
    write_json(manifest, {"schema_version": 1, "tasks": [row]})
    return manifest


def test_mutants_are_stable_single_edits_across_modules():
    sources = {"pkg/b.py": "ok = True\n", "pkg/a.py": "def f(x): return 0 < x <= 1 and x + 1\n",
               "tests/test_old.py": "assert False", "docs.md": "text"}
    items = list(mutants(sources, 20))
    assert items[:3] == list(mutants(dict(reversed(list(sources.items()))), 3))
    assert [m["path"] for m, _ in items[:2]] == ["pkg/a.py", "pkg/b.py"]
    assert len({m["id"] for m, _ in items}) == len(items) == 8
    assert {m["operator"] for m, _ in items} == {"Lt->LtE", "LtE->Lt", "And->Or", "Add->Sub", "bool", "0->1", "1->0"}
    for change, code in items:
        before = ast.dump(ast.parse(sources[change["path"]])).split()
        after = ast.dump(ast.parse(code)).split()
        assert sum(a != b for a, b in zip(before, after, strict=True)) == 1


@pytest.mark.parametrize("expression,expected", [
    ("''.join(xs)", "' '.join(xs)"), ("' '.join(xs)", "''.join(xs)"),
    ("list(xs)", "[]"), ("[x for x in xs if x]", "[]"),
])
def test_collection_mutants_without_numeric_or_comparison_operators(expression, expected):
    variants = list(mutants({"solution.py": f"def f(xs): return {expression}"}, 1))
    assert len(variants) == 1 and variants[0][1].endswith("return " + expected + "\n")


class Verdicts:
    metadata = {"id": "fixture"}

    def __init__(self, *statuses):
        self.statuses = iter(statuses)
        self.runs = []

    def check(self):
        return True, self.metadata

    def run(self, workspace, *, timeout, hidden_tests=None):
        self.runs.append((file_map(workspace), hidden_tests))
        status = next(self.statuses)
        node = next(iter(hidden_tests)) + "::test_example"
        if status == "pass":
            return ToolResult("", True, collected=1, passed=1, exit_code=0, passed_ids=[node])
        if status == "skip":
            return ToolResult("", True, collected=2, passed=1, exit_code=0, passed_ids=[node])
        if status == "fail":
            return ToolResult("", False, collected=1, exit_code=1, failed_ids=[node], error_kind="failed_tests")
        if status == "setup":
            return ToolResult("", False, collected=1, exit_code=1, error_kind="failed_tests")
        return ToolResult("", False, timed_out=status == "timeout", error_kind=status)


def test_mutation_separates_oracle_public_and_generated_and_excludes_unknowns(tmp_path, search_manifest):
    workspace = tmp_path / "workspace"
    (workspace / "tests").mkdir(parents=True)
    (workspace / "solution.py").write_text("CANDIDATE_MUST_NOT_RUN")
    (workspace / "tests/test_public.py").write_text("EVEN_IF_EDITED")
    (workspace / "tests/test_extra.py").write_text("ONLY_GENERATED")
    sandbox = Verdicts("pass", "pass", "fail", "fail", "fail", "pass", "pass", "timeout",
                       "setup", "fail", "skip", "fail", "sandbox_error")
    row = load_manifest(search_manifest)["tasks"][0]
    result = evaluate_mutations(search_manifest, row, workspace, sandbox, 7, 10)
    assert result["score"] == 0.5 and result["valid"] == 2 and result["excluded"] == 5
    assert result["counts"] == {"killed": 1, "survived": 1, "undetected": 1, "timeout": 1,
                                "invalid": 2, "sandbox_error": 1}
    for code, suite in sandbox.runs:
        assert list(code) == ["solution.py"] and "CANDIDATE" not in code["solution.py"]
        assert list(suite) == ["test_hidden.py"] or suite == {"tests/test_extra.py": "ONLY_GENERATED"}
    assert "def binary_search" not in str(result) and "test_hidden.py" not in str(result)


@pytest.mark.parametrize("statuses,expected", [
    ([], "missing_tests"), (["fail"], "invalid_tests"), (["skip"], "invalid_tests"),
    (["pass", "fail"], "invalid_reference"), (["timeout"], "timeout"),
    (["pass", "pass", "pass"], "no_valid_mutants"),
])
def test_mutation_never_assigns_a_score_without_valid_mutants(tmp_path, search_manifest, statuses, expected):
    workspace = tmp_path / "submitted"
    workspace.mkdir()
    if statuses:
        (workspace / "test_new.py").write_text("generated")
    row = load_manifest(search_manifest)["tasks"][0]
    result = evaluate_mutations(search_manifest, row, workspace, Verdicts(*statuses), 1, 10)
    assert result["status"] == expected and result["score"] is None and result["valid"] == 0


def test_ablation_rejects_incomplete_scripts_before_launch(search_manifest, tmp_path):
    sandbox = Verdicts("pass", "fail")
    assert validate_data(search_manifest, sandbox)["valid"]
    replay = tmp_path / "replay.json"
    write_json(replay, {"bug/binary_search": {"baseline": [{}]}})
    with pytest.raises(ValueError, match="四组"):
        run_ablation(search_manifest, AgentConfig(provider="mock"), sandbox, tmp_path / "runs", replay=replay)
    assert not (tmp_path / "runs").exists()


def test_ablate_requires_opt_in_for_live_config(search_manifest, tmp_path, monkeypatch):
    monkeypatch.setattr("swe_assistant.cli.create_model", lambda *_: pytest.fail("unexpected provider access"))
    result = CliRunner().invoke(app, ["ablate", "--config", str(ASSETS / "configs/deepseek.toml"),
                                     "--manifest", str(search_manifest), "--runs-dir", str(tmp_path / "runs")])
    assert isinstance(result.exception, ValueError) and "--online" in str(result.exception)
    assert not (tmp_path / "runs").exists()


def test_paired_deltas_exclude_unknown_and_mismatched_conditions(tmp_path):
    runs = tmp_path / "runs"
    for mode, success in zip(ARMS, (False, True, False, True), strict=True):
        for case in ("same", "unknown", "tdd", "limit"):
            bid = f"{case}-{mode}"
            is_agent = mode == "agent"
            result = RunResult(case, bid, mode, "qwen", "synthetic", "fixture", batch_id=bid,
                               resolved=None if is_agent and case == "unknown" else success,
                               response_model="fixture", task_fingerprint=case, config={"max_calls": 10},
                               environment={"sandbox": {"id": "image"}})
            write_json(runs / bid / "result.json", asdict(result))
            write_json(runs / bid / "batch.json", {"batch_id": bid, "mode": mode, "experiment_id": "same",
                       "manifest_sha256": "hash", "task_ids": [case], "run_ids": [bid],
                       "tdd": is_agent and case == "tdd", "mutants": int(is_agent and case == "limit")})
    build_report(runs, tmp_path / "report.md", batches_only=True)
    comparisons = json.loads((tmp_path / "report.json").read_text())["comparisons"]
    assert [(q["left"], q["right"], q["matched"], q["delta"]) for q in comparisons] == [
        ("baseline", "agent", 1, 1), ("baseline", "tools", 4, 1),
        ("tools", "feedback", 4, -1), ("feedback", "agent", 1, 1),
    ]


@pytest.mark.docker
def test_offline_cli_tdd_mutation_and_four_arms(search_manifest, tmp_path):
    sandbox = DockerSandbox()
    available, reason = sandbox.check()
    if not available:
        pytest.skip(f"Docker 集成未执行: {reason}")
    assert validate_data(search_manifest, sandbox)["valid"]
    runner = CliRunner()
    example = ASSETS / "examples/buggy_search"
    replay = json.loads((example / "ablation.json").read_text())["bug/binary_search"]
    script = tmp_path / "tdd.json"
    write_json(script, replay["agent"])
    before = file_map(example / "project")
    outcome = runner.invoke(app, ["fix", "--tdd", "--project", str(example / "project"),
                                 "--task-file", str(example / "task.md"), "--script", str(script),
                                 "--config", str(ASSETS / "configs/mock.toml"), "--runs-dir", str(tmp_path / "fix")])
    assert outcome.exit_code == 0, (outcome.output, outcome.exception)
    assert before == file_map(example / "project")
    result_path, = (tmp_path / "fix").rglob("result.json")
    result = json.loads(result_path.read_text())
    assert result["tdd"]["state"] == "verified" and result["test_runs"] == 2
    assert result["tdd"]["failed_ids"] == ["tests/test_regression.py::test_singleton"]
    assert result["tdd"]["failed_ids"][0] in result["dev_tests"]["passed_ids"]
    command = ["mutate", "--task-id", "bug/binary_search", "--manifest", str(search_manifest),
               "--workspace", str(result_path.parent / "workspace"), "--limit", "3"]
    outcome = runner.invoke(app, command)
    assert outcome.exit_code == 0, (outcome.output, outcome.exception)
    mutation = json.loads(outcome.output)
    assert mutation["counts"] == {"killed": 2, "undetected": 1} and mutation["valid"] == 2
    # A midpoint-only assertion passes even when the last candidate is skipped.
    weak = tmp_path / "weak"
    weak.mkdir()
    (weak / "test_mid.py").write_text(
        "from solution import binary_search\n\ndef test_mid(): assert binary_search([1, 2, 3], 2) == 1\n")
    row = load_manifest(search_manifest)["tasks"][0]
    survived = evaluate_mutations(search_manifest, row, weak, sandbox, 1, 30)
    assert survived["counts"] == {"survived": 1} and survived["score"] == 0
    outcome = runner.invoke(app, ["ablate", "--manifest", str(search_manifest), "--mutants", "1",
                                  "--runs-dir", str(tmp_path / "matrix")])
    assert outcome.exit_code == 0, (outcome.output, outcome.exception)
    directory, = (tmp_path / "matrix").iterdir()
    plan = json.loads((directory / "ablation.json").read_text())
    assert plan["status"] == "completed" and list(plan["arms"]) == list(ARMS)
    report = json.loads((directory / "comparison.json").read_text())
    assert {b["experiment_id"] for b in report["batches"]} == {plan["experiment_id"]}
    assert all(b["task_ids"] == ["bug/binary_search"] and b["config"] == plan["config"] for b in report["batches"])
    rows = {row["mode"]: row for row in report["runs"]}
    assert rows.keys() == ARMS.keys()
    assert all(row["simulated"] and row["resolved"] and row["status"] == "completed" for row in rows.values())
    assert {mode: row["test_runs"] for mode, row in rows.items()} == dict(baseline=1, tools=1, feedback=2, agent=2)
    assert rows["agent"]["reflections"] == 1 and rows["feedback"]["reflections"] == 0
    assert all(r["mutation"]["score"] == 1 and r["mutation"]["valid"] == 1 for r in rows.values())
    assert all(q["matched"] == 0 and q["delta"] is None for q in report["comparisons"])
    assert len(report["quality"]) == 4 and "真实模型 0 条" in (directory / "comparison.md").read_text()
    assert (directory / "comparison.md").read_text().count("|1|1|1|1|模拟，未计分|1|") == 4
    dashboard = render_dashboard_html(tmp_path)
    assert '"event": "regression_check"' in dashboard and '"event": "mutation_evaluation"' in dashboard
    assert "离线模拟，未计分" in dashboard and '"solved": 1' in dashboard
    with (directory / "comparison.csv").open() as stream:
        assert all(row["mutation_valid"] == "1" for row in csv.DictReader(stream))
