"""Docker process doubles inspect invocation/cleanup; never claim container execution."""
from io import BytesIO
from pathlib import Path
import json
import subprocess

import pytest

from swe_assistant.sandbox import DockerSandbox
from swe_assistant.tools import reject_plugin_injection


class ProcessDouble:
    def __init__(self, command, *, timed_out=False, noisy=False):
        self.command = command
        self.timed_out = timed_out
        self.returncode = 0
        prefix = "x" * 40000 + "\n" if noisy else ""
        marker = "SWE_RESULT_" + command[-1] + "="
        self.stdout = BytesIO((prefix + marker + json.dumps({"exit_code": 0, "collected": 1, "passed": 1, "python": "test-double", "pytest": "test-double"}) + "\n").encode())
        self.stderr = BytesIO()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.stdout.close()
        self.stderr.close()

    def wait(self, timeout):
        if self.timed_out:
            self.timed_out = False
            raise subprocess.TimeoutExpired(self.command, timeout)
        return self.returncode

    def kill(self):
        self.returncode = -9


@pytest.mark.parametrize("timeout,noisy", [(False, False), (True, False), (False, True)])
def test_docker_flags_hidden_file_selection_bounded_output_and_cleanup(tmp_path, monkeypatch, timeout, noisy):
    (tmp_path / "solution.py").write_text("def answer(): return 42\n")
    (tmp_path / "test_development.py").write_text("DEVELOPMENT_TEST_MARKER = True\n")
    (tmp_path / "note.txt").write_text("NOT_A_CODE_ARTIFACT")
    sandbox = DockerSandbox()
    monkeypatch.setattr(sandbox, "check", lambda: (True, "process double"))
    commands, cleanup = [], []
    def popen(command, **kwargs):
        commands.append(command)
        mounts = [command[i + 1] for i, arg in enumerate(command) if arg == "--mount"]
        candidate_mount = next(m for m in mounts if "target=/candidate" in m)
        tests_mount = next(m for m in mounts if "target=/tests" in m)
        candidate = Path(candidate_mount.split("source=", 1)[1].split(",", 1)[0])
        tests = Path(tests_mount.split("source=", 1)[1].split(",", 1)[0])
        assert (candidate / "solution.py").exists()
        assert not (candidate / "note.txt").exists()
        assert not (tests / "test_development.py").exists()
        assert (tests / "test_hidden.py").read_text() == "HIDDEN_MARKER"
        assert all("readonly" in m for m in mounts)
        return ProcessDouble(command, timed_out=timeout, noisy=noisy)
    monkeypatch.setattr("swe_assistant.sandbox.subprocess.Popen", popen)
    monkeypatch.setattr("swe_assistant.sandbox.subprocess.run", lambda command, **kw: cleanup.append(command))
    outcome = sandbox.run(tmp_path, timeout=2, hidden_tests={"test_hidden.py": "HIDDEN_MARKER"})
    command = commands[0]
    for required in ("--network=none", "--user=65534:65534", "--read-only", "--cap-drop=ALL", "--pids-limit=64", "--memory=256m", "--security-opt=no-new-privileges"):
        assert required in command
    assert "--privileged" not in command and not any("docker.sock" in arg for arg in command)
    assert cleanup[0][:3] == ["docker", "rm", "-f"]
    assert outcome.timed_out is timeout and outcome.ok is (not timeout)
    if noisy:
        assert outcome.truncated and len(outcome.stdout.encode()) <= 32000


def test_additional_pytest_plugin_is_rejected():
    with pytest.raises(ValueError, match="插件"):
        reject_plugin_injection({"tests/test_sneaky.py": "pytest_plugins = ['sneaky']\n"})


@pytest.mark.parametrize("collected,passed,failed,expected_ok,expected_kind", [
    (3, 2, 0, True, ""),
    (2, 0, 0, False, "failed_tests"),
    (2, 1, 1, False, "failed_tests"),
])
def test_dev_sandbox_layout_marker_stripping_and_skip_semantics(tmp_path, monkeypatch, collected, passed, failed, expected_ok, expected_kind):
    (tmp_path / "solution.py").write_text("def answer(): return 42\n")
    (tmp_path / "fixture.json").write_text('{"v": 42}')
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_app.py").write_text("def test_ok(): pass\n")
    sandbox = DockerSandbox()
    monkeypatch.setattr(sandbox, "check", lambda: (True, "process double"))

    class CustomProcess(ProcessDouble):
        def __init__(self, command):
            super().__init__(command)
            self.returncode = 1 if failed else 0
            marker = "SWE_RESULT_" + command[-1] + "="
            summary = {"exit_code": self.returncode, "collected": collected, "passed": passed, "failed": failed}
            self.stdout = BytesIO(("pytest output line\n" + marker + json.dumps(summary) + "\n").encode())

    def popen(command, **kwargs):
        assert "--workdir=/candidate" in command
        mounts = [command[i + 1] for i, arg in enumerate(command) if arg == "--mount"]
        assert not any("target=/tests" in m for m in mounts)
        candidate_mount = next(m for m in mounts if "target=/candidate" in m)
        candidate = Path(candidate_mount.split("source=", 1)[1].split(",", 1)[0])
        assert (candidate / "solution.py").exists()
        assert (candidate / "fixture.json").exists()
        assert (candidate / "tests" / "test_app.py").exists()
        return CustomProcess(command)

    monkeypatch.setattr("swe_assistant.sandbox.subprocess.Popen", popen)
    monkeypatch.setattr("swe_assistant.sandbox.subprocess.run", lambda command, **kw: None)
    outcome = sandbox.run(tmp_path, timeout=2)
    assert outcome.ok is expected_ok
    assert outcome.error_kind == expected_kind
    assert "SWE_RESULT_" not in outcome.stdout
    assert outcome.stdout == "pytest output line"
