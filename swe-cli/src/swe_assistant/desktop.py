"""Native desktop entry point. No web server, shell or arbitrary host-path API."""
import os
import secrets
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .credentials import STORE_FILENAME
from .reporting import Recorder
from .runtime import Runtime
from .settings import Preferences
from .tools import BLOCKED, project_files
from .viewer import render_dashboard_html
from .web import BUSY, PROVIDERS, Studio, _upload, studio_page


class Desktop:
    def __init__(self, assets: Path, runs_dir: Path):
        self.studio = Studio(assets, runs_dir)
        self.runtime = Runtime(assets)
        self.studio.sandbox_factory = self.runtime.sandbox
        self.preferences = Preferences(self.studio.configs)
        self.token = secrets.token_hex(32)
        self.window = None

    def _image(self, provider):
        if provider not in self.studio.configs:
            raise ValueError("未知的模型配置")
        return self.studio.configs[provider].docker_image

    def _folder(self):
        from webview import FileDialog
        paths = self.window.create_file_dialog(FileDialog.FOLDER)
        if not paths:
            return None
        selected = Path(paths[0])
        files = project_files(selected, exclude_names=BLOCKED | {STORE_FILENAME})
        # The native chooser supplies the path. Never accept a host path from JS.
        return _upload(files, selected)

    def _save_project(self, run_id):
        from webview import FileDialog
        data = self.studio.archive(run_id)
        selected = self.window.create_file_dialog(
            FileDialog.SAVE, save_filename=f"project-{run_id[:8]}.zip", file_types=("ZIP (*.zip)",))
        if not selected:
            return False
        path = Path(selected if isinstance(selected, str) else selected[0])
        if path.suffix.lower() != ".zip":
            path = path.with_name(path.name + ".zip")
        try:
            with path.open("xb") as stream:
                stream.write(data)
        except FileExistsError:
            raise ValueError("文件已存在，请换一个 ZIP 文件名。") from None
        return True

    def _open_result(self, run_id):
        directory, _ = self.studio._read(run_id)
        if sys.platform == "win32":
            os.startfile(directory)
        else:
            opener = "/usr/bin/open" if sys.platform == "darwin" else "xdg-open"
            env = {k: v for k, v in os.environ.items() if k not in {"DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY"}}
            subprocess.run([opener, str(directory)], check=True, timeout=10, capture_output=True, env=env)
        return True

    def _change(self, route, body):
        if route in ("archive", "open-result"):
            if set(body) != {"id"}:
                raise ValueError("仅接受运行编号")
            return self._save_project(body["id"]) if route == "archive" else self._open_result(body["id"])
        name = body.get("provider")
        if route == "environment":
            return self.runtime.perform(self._image(name), body.get("action"), body.get("confirm"))
        if name not in PROVIDERS or self.studio.configs[name].provider != name:
            raise ValueError("请检查模型配置")
        if route == "preferences":
            return self.preferences.apply(name, body.get("values"))
        if route == "key":
            return self.preferences.edit_key(name, body)
        if route == "probe":
            return self.preferences.probe(name, body.get("confirm"))
        raise ValueError("未知操作")

    def _dispatch(self, route, body):
        studio = self.studio
        if body is not None:
            if not isinstance(body, dict):
                raise ValueError("任务数据无效")
            if route == "tasks":
                return studio.start(body)
            if route == "stop":
                return studio.stop(body.get("id"))
            with studio.lock:
                if studio.closing or studio.job["state"] in BUSY or not studio.operation.acquire(blocking=False):
                    raise RuntimeError("有任务或环境操作正在进行，请等待完成")
            try:
                return self._change(route, body)
            finally:
                studio.operation.release()
        if route == "options":
            return {**studio.options(), "default": self.preferences.default, "warning": self.preferences.warning}
        if route == "job":
            return studio.snapshot()
        if route == "runs":
            return studio.recent()
        if route == "records":
            return studio.recent(limit=None)
        if route.startswith("runs/"):
            return studio.result(route.removeprefix("runs/"))
        if route.startswith("draft/"):
            return studio.draft(route.removeprefix("draft/"))
        if route == "folder":
            return self._folder()
        if route.startswith("settings/"):
            provider = route.removeprefix("settings/")
            if provider in PROVIDERS:
                return self.preferences.info(provider)
        url = urlsplit(route)
        if url.path == "docker":
            name = parse_qs(url.query).get("provider", ["demo"])[0]
            return self.runtime.status(self._image(name))
        if url.path == "history":
            run_id = parse_qs(url.query).get("run_id", [None])[0]
            return render_dashboard_html(studio.runs, run_id=run_id)
        raise ValueError("未知页面")

    def request(self, token, route, body):
        if token != self.token or not isinstance(route, str):
            return {"error": "无效的窗口会话"}
        try:
            result = self._dispatch(route, body)
            return {"data": Recorder(self.studio.runs).clean(result)}
        except (ValueError, RuntimeError) as exc:
            return {"error": Recorder(self.studio.runs).clean(str(exc))}
        except Exception:
            # Do not forward native tracebacks, HTTP responses or key material.
            return {"error": "操作失败，请检查文件、权限或运行环境"}

    def closing(self):
        with self.studio.lock:
            self.window.confirm_close = self.studio.job["state"] in BUSY or self.studio.operation.locked()


def launch_desktop(assets: Path, runs_dir: Path):
    try:
        import webview
    except ImportError:
        raise ValueError("缺少 PyWebView，请使用项目 .venv 解释器并安装 requirements.lock 中的依赖") from None

    app = Desktop(assets, runs_dir)
    webview.settings["ALLOW_FILE_URLS"] = False
    webview.settings["ALLOW_DOWNLOADS"] = True
    app.window = webview.create_window(
        "软件开发助手", html=studio_page(app.token, desktop=True),
        width=1280, height=820, min_size=(900, 620), resizable=True, text_select=True,
        background_color="#F4F6F9", localization={
            "global.quit": "退出", "global.cancel": "取消", "global.ok": "确定", "global.saveFile": "保存文件",
            "global.quitConfirmation": "仍有操作进行中。退出将停止当前任务，已发送的请求可能计费。确认退出？",
            "cocoa.menu.view": "显示", "cocoa.menu.fullscreen": "切换全屏", "cocoa.menu.edit": "编辑",
            "cocoa.menu.cut": "剪切", "cocoa.menu.copy": "复制", "cocoa.menu.paste": "粘贴",
            "cocoa.menu.selectAll": "全选", "cocoa.menu.quit": "退出",
        })

    def request(token, route, body):
        return app.request(token, route, body)

    app.window.expose(request)
    app.window.events.closing += app.closing
    try:
        # Cocoa's private_mode clears the default WebKit data store. This local
        # HTML uses no browser storage, so leave existing WebKit data untouched.
        webview.start(private_mode=sys.platform != "darwin", debug=False)
    finally:
        app.studio.close()
