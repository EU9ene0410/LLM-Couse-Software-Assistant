"""Only Docker executes candidate code. There is no host execution fallback."""
from pathlib import Path, PurePosixPath
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import uuid

from .models import ToolResult
from .tools import file_map, is_test, reject_plugin_injection

RUNNER = '''import sys, os, json
sys.dont_write_bytecode = True
os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
import pytest
candidate, tests, nonce = sys.argv[1:]
sys.path.insert(0, candidate)
if os.path.isdir(candidate + "/src"):
    sys.path.insert(0, candidate + "/src")
class Counts:
    collected = 0
    passed = 0
    failed = 0
    passed_ids = []
    failed_ids = []
    id_bytes = 0
    def pytest_collection_finish(self, session):
        self.collected = len(session.items)
    def pytest_runtest_logreport(self, report):
        if report.failed:
            self.failed += 1
        elif report.when == "call" and report.passed:
            self.passed += 1
        # Only test-body outcomes provide evidence. Collection/setup errors do not.
        if report.when == "call" and (report.failed or report.passed):
            size = len(json.dumps(report.nodeid)) + 2
            if self.id_bytes + size <= 12000:
                self.id_bytes += size
                (self.failed_ids if report.failed else self.passed_ids).append(report.nodeid)
counts = Counts()
code = pytest.main(["-q", "--noconftest", "-c", "/harness/pytest.ini",
    "--rootdir", tests, "--import-mode=importlib", "-p", "no:cacheprovider", tests], plugins=[counts])
print("\\nSWE_RESULT_" + nonce + "=" + json.dumps({"exit_code": int(code),
    "collected": counts.collected, "passed": counts.passed, "failed": counts.failed,
    "failed_ids": counts.failed_ids, "passed_ids": counts.passed_ids,
    "python": sys.version, "pytest": pytest.__version__}), flush=True)
sys.exit(int(code))
'''


def _staging_root() -> Path:
    explicit = os.environ.get("SWE_SANDBOX_TMPDIR", "").strip()
    if explicit:
        base = Path(explicit).expanduser().resolve()
    else:
        repo_root = Path(__file__).resolve().parents[2]
        if (repo_root / "pyproject.toml").is_file():
            base = repo_root / "runs"
        else:
            base = Path.home() / ".cache" / "swe-assistant-sandbox"
    base.mkdir(parents=True, mode=0o755, exist_ok=True)
    return base


class DockerSandbox:
    def __init__(self, image="swe-assistant-sandbox:local", *, context=None):
        self.image = image
        self.command = ["docker", "--context", context] if context else ["docker"]
        self.daemon_ready = False
        self.metadata = {"image": image, "verified": False}

    def check(self):
        self.daemon_ready = False
        if not shutil.which("docker"):
            return False, "未安装 Docker；不会在宿主机运行生成的代码"
        try:
            server = subprocess.run([*self.command, "version", "--format", "{{.Server.Version}}"],
                                    capture_output=True, text=True, timeout=5)
            if server.returncode:
                return False, "Docker daemon 不可用，请先启动 Docker"
            self.daemon_ready = True
            inspect = subprocess.run([*self.command, "image", "inspect", self.image, "--format", "{{json .}}"],
                                     capture_output=True, text=True, timeout=5)
            if inspect.returncode:
                return False, f"沙箱镜像不存在，请构建 {self.image}"
            data = json.loads(inspect.stdout)
            self.metadata = {"image": self.image, "id": data.get("Id"), "digests": data.get("RepoDigests"),
                             "architecture": data.get("Architecture"), "docker": server.stdout.strip(), "verified": True}
            return True, self.metadata
        except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
            return False, f"Docker 检查失败: {type(exc).__name__}"

    def run(self, workspace: Path, *, timeout: float, hidden_tests: dict[str, str] | None = None):
        started = time.monotonic()
        ok, message = self.check()
        if not ok:
            return ToolResult("", False, stderr=str(message), error_kind="sandbox_error")
        remaining = timeout - (time.monotonic() - started)
        if remaining <= 0:
            return ToolResult("", False, stderr="沙箱检查超时", timed_out=True, error_kind="timeout")
        name, nonce = "swe-" + uuid.uuid4().hex, uuid.uuid4().hex
        try:
            staging_base = _staging_root()
            with tempfile.TemporaryDirectory(prefix=".swe-sandbox-", dir=staging_base) as temporary:
                root = Path(temporary)
                root.chmod(0o755)
                candidate, tests, harness = [root / p for p in ("candidate", "tests", "harness")]
                for p in (candidate, tests, harness):
                    p.mkdir(mode=0o755)
                files = file_map(workspace)
                reject_plugin_injection(files)
                if hidden_tests is None:
                    for relative, content in files.items():
                        target = candidate / relative
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_text(content, encoding="utf-8")
                    has_tests = any(
                        relative.endswith(".py") and (PurePosixPath(relative).name.startswith("test_") or PurePosixPath(relative).name.endswith("_test.py"))
                        for relative in files
                    )
                    mounts = ((candidate, "/candidate"), (harness, "/harness"))
                    workdir = "/candidate"
                    tests_target = "/candidate"
                else:
                    for relative, content in files.items():
                        if not relative.endswith(".py") or is_test(relative):
                            continue
                        target = candidate / relative
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_text(content, encoding="utf-8")
                    for relative, content in hidden_tests.items():
                        from .tools import safe_path
                        target = safe_path(tests, relative)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_text(content, encoding="utf-8")
                    has_tests = any(p.name.startswith("test_") or p.name.endswith("_test.py") for p in tests.rglob("*.py"))
                    mounts = ((candidate, "/candidate"), (tests, "/tests"), (harness, "/harness"))
                    workdir = "/tmp"
                    tests_target = "/tests"
                if not has_tests:
                    return ToolResult("", False, stderr="未生成开发测试或未提供独立验收测试", exit_code=5, error_kind="zero_tests")
                (harness / "runner.py").write_text(RUNNER, encoding="utf-8")
                (harness / "pytest.ini").write_text("[pytest]\naddopts =\n", encoding="utf-8")
                command = [*self.command, "run", "--rm", "--pull=never", "--name", name,
                           "--network=none", "--user=65534:65534", "--cap-drop=ALL",
                           "--security-opt=no-new-privileges", "--cpus=1", "--memory=256m",
                           "--memory-swap=256m", "--pids-limit=64", "--read-only", "--log-driver=none",
                           "--tmpfs=/tmp:rw,noexec,nosuid,size=64m,mode=1777", f"--workdir={workdir}",
                           "--env=PYTEST_DISABLE_PLUGIN_AUTOLOAD=1", "--env=PYTHONDONTWRITEBYTECODE=1"]
                for source, target in mounts:
                    if "," in str(source):
                        raise ValueError("Docker 挂载路径不能包含逗号")
                    command += ["--mount", f"type=bind,source={source},target={target},readonly"]
                command += [self.image, "python", "-I", "/harness/runner.py", "/candidate", tests_target, nonce]
                # Drain both streams concurrently, keeping only a bounded tail in memory.
                # Neither a chatty test nor Docker may fill host RAM or a temporary log file.
                with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
                    buffers, sizes = [bytearray(), bytearray()], [0, 0]
                    def drain(stream, index, capacity):
                        while block := stream.read(4096):
                            sizes[index] += len(block)
                            buffers[index].extend(block)
                            if len(buffers[index]) > capacity:
                                del buffers[index][:-capacity]
                    threads = [threading.Thread(target=drain, args=(stream, index, capacity), daemon=True)
                               for index, (stream, capacity) in enumerate(((process.stdout, 32000), (process.stderr, 8000)))]
                    for thread in threads:
                        thread.start()
                    timed_out = False
                    try:
                        process.wait(timeout=max(0.01, remaining))
                    except subprocess.TimeoutExpired:
                        timed_out = True
                        process.kill()
                        process.wait(timeout=5)
                    except BaseException:
                        process.kill()
                        process.wait(timeout=5)
                        raise
                    finally:
                        subprocess.run([*self.command, "rm", "-f", name], capture_output=True, timeout=5)
                        for thread in threads:
                            thread.join(timeout=5)
                    length, err_len = sizes
                    stdout = buffers[0].decode("utf-8", errors="replace")
                    stderr = buffers[1].decode("utf-8", errors="replace")
                summary = None
                prefix = "SWE_RESULT_" + nonce + "="
                kept_lines = []
                for line in stdout.splitlines():
                    if line.startswith(prefix):
                        summary = json.loads(line[len(prefix):])
                    else:
                        kept_lines.append(line)
                if summary is not None:
                    stdout = "\n".join(kept_lines).strip()
                collected = summary.get("collected", 0) if summary else 0
                passed = summary.get("passed", 0) if summary else 0
                failed = summary.get("failed", 0) if summary else 0
                if summary:
                    self.metadata.update({"python": summary.get("python"), "pytest": summary.get("pytest")})
                success = (not timed_out and process.returncode == 0 and summary is not None
                           and collected > 0 and passed > 0 and failed == 0)
                kind = ("timeout" if timed_out else "sandbox_error" if process.returncode in {125, 126, 127} or summary is None
                        else "zero_tests" if collected == 0 else "" if success else "failed_tests")
                return ToolResult("", success, stdout, stderr, process.returncode, time.monotonic() - started,
                                  timed_out, collected, passed, kind, length > 32000 or err_len > 8000,
                                  failed_ids=summary.get("failed_ids", []) if summary else [],
                                  passed_ids=summary.get("passed_ids", []) if summary else [])
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            return ToolResult("", False, stderr=str(exc)[:4000], duration=time.monotonic() - started, error_kind="sandbox_error")
