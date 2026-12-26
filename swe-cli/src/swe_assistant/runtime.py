"""Desktop Docker controls. Only the configured local runtime and build inputs are used."""
from io import BytesIO
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tarfile import TarFile, TarInfo

from .sandbox import DockerSandbox


class Runtime:
    def __init__(self, assets: Path):
        self.assets = assets
        # IDE launches do not necessarily inherit Homebrew's interactive PATH.
        if sys.platform == "darwin":
            paths = os.get_exec_path()
            for folder in ("/opt/homebrew/bin", "/usr/local/bin"):
                if folder not in paths and Path(folder).is_dir():
                    paths.append(folder)
            os.environ["PATH"] = os.pathsep.join(paths)
        self.colima = bool(shutil.which("colima"))
        self.name = "Colima" if self.colima else "Docker Desktop"

    def sandbox(self, image):
        # Keep the probe, execution and cleanup on the same engine. Never
        # change the Docker context selected by other applications.
        return DockerSandbox(image, context="colima" if self.colima else None)

    def status(self, image):
        sandbox = self.sandbox(image)
        ready, info = sandbox.check()
        installed = bool(shutil.which("docker"))
        running = sandbox.daemon_ready or ready
        if not installed:
            message = "缺少 Docker 命令行工具。请安装 Docker Desktop 或 Docker CLI 和 Colima。"
        elif not running:
            message = f"{self.name} 未就绪。请启动后重新检测，仍可编写需求和浏览记录。"
        elif not ready:
            message = "沙箱镜像未就绪，请检查或构建镜像。"
        else:
            message = "Docker 和测试镜像均已就绪"
        return {"engine": self.name, "installed": installed, "running": running, "ready": ready,
                "message": message, "image": image, "version": info.get("docker", "") if ready else ""}

    def _archive(self):
        # Never send the repository, venv, credentials or run history as a build context.
        buffer = BytesIO()
        docker = self.assets / "docker"
        with TarFile(fileobj=buffer, mode="w") as archive:
            for name in ("Dockerfile", "requirements.txt"):
                path = docker / name
                if docker.is_symlink() or path.is_symlink() or not path.is_file():
                    raise ValueError("缺少可信的镜像构建文件，请检查项目 docker 目录")
                data = path.read_bytes()
                entry = TarInfo("docker/" + name)
                entry.size = len(data)
                archive.addfile(entry, BytesIO(data))
        return buffer.getvalue()

    def perform(self, image, action, confirm):
        if action not in ("start", "stop", "build"):
            raise ValueError("未知环境操作")
        if action != "start" and confirm is not True:
            raise ValueError("请先确认环境操作")
        state = self.status(image)
        if not state["installed"]:
            raise ValueError(state["message"])
        data = None
        if action == "build":
            if not state["running"]:
                raise ValueError("请先启动 Docker")
            if state["ready"]:
                return state
            command = [*self.sandbox(image).command, "build", "-t", image, "-f", "docker/Dockerfile", "-"]
            data = self._archive()
        else:
            if state["running"] == (action == "start"):
                return state
            if self.colima:
                command = ["colima", action, "default"]
                if action == "start":
                    command += ["--activate=false", "--save-config=false", "--ssh-config=false"]
            else:
                command = ["docker", "desktop", action]
        clean_env = {k: v for k, v in os.environ.items() if k not in {"DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY"}}
        try:
            result = subprocess.run(command, input=data, capture_output=True, env=clean_env,
                                    timeout=600 if action == "build" else 180)
        except subprocess.TimeoutExpired:
            raise ValueError("操作超时，请重新检测实际状态") from None
        except OSError:
            raise ValueError(f"无法运行 {self.name}，请检查是否安装完成") from None
        if result.returncode:
            if action == "build":
                raise ValueError("镜像构建失败。请检查网络、基础镜像和 docker 目录下的构建文件。")
            raise ValueError(f"{self.name} 操作失败，请检查运行环境或重新检测")
        return self.status(image)
