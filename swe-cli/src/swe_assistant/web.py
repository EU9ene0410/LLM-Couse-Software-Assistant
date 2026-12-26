"""Loopback-only task UI. No shell, client-supplied host paths or model endpoints."""
import errno
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path, PurePosixPath
import re
import secrets
from socketserver import TCPServer
from threading import Event, Lock, Thread
from urllib.parse import parse_qs, urlsplit
import uuid
import webbrowser

from .agent import Agent
from .config import load_config
from .credentials import STORE_FILENAME, load_credential
from .demos import EXAMPLES, prepare_demo
from .models import Task
from .providers import create_model
from .reporting import Recorder
from .sandbox import DockerSandbox
from .tools import (BLOCKED, MAX_FILES, MAX_FILE_BYTES, MAX_WORKSPACE_BYTES,
                    _path_key, file_map, safe_path)
from .viewer import _counts, _details, render_dashboard_html


PROVIDERS = {"deepseek": "deepseek.toml", "qwen": "qwen-coder.toml"}
RUN_ID = re.compile(r"[0-9a-f]{32}")
BUSY = ("running", "stopping")
# A newline, quote or backslash may take two bytes in a JSON string.
MAX_BODY = 2 * (MAX_WORKSPACE_BYTES + 128_000) + 64_000


def _upload(files, root):
    if not isinstance(files, dict) or not files or len(files) > MAX_FILES:
        raise ValueError(f"请为修复任务选择 1 至 {MAX_FILES} 个文件")
    total, names = 0, set()
    for name, content in files.items():
        if not isinstance(name, str) or len(name.encode()) > 1024 or not isinstance(content, str):
            raise ValueError("文件路径或文本无效")
        path = PurePosixPath(name)
        if path.as_posix() != name or _path_key(name) in names:
            raise ValueError("有重复或不规范的文件路径")
        if path.name.lower() == STORE_FILENAME or any(
            p.lower() in {"venv", "__pycache__", "node_modules"} for p in path.parts
        ):
            raise ValueError("不能导入凭证、依赖或缓存目录")
        safe_path(root, name)
        names.add(_path_key(name))
        size = len(content.encode())
        total += size
        if "\x00" in content or size > MAX_FILE_BYTES or total > MAX_WORKSPACE_BYTES:
            raise ValueError("仅支持 UTF-8 文本，单文件最多 128 KB，合计最多 2 MB")
    if not any(name.endswith(".py") for name in files):
        raise ValueError("请至少选择一个 Python 文件")
    return files


def manual_task(body, root):
    kind = body.get("kind")
    if kind not in ("generate", "fix") or body.get("provider") not in ("deepseek", "qwen"):
        raise ValueError("请选择任务类型和模型")
    if body.get("confirm") is not True:
        raise ValueError("请确认本次允许发送任务内容并使用可能计费的云端模型")
    text, tdd = body.get("requirement"), body.get("tdd", False)
    if not isinstance(text, str) or not text.strip():
        raise ValueError("请输入任务需求")
    if not isinstance(tdd, bool) or (kind == "generate" and (tdd or body.get("files"))):
        raise ValueError("仅修复项目支持导入文件和测试驱动修复")
    files = _upload(body.get("files"), root) if kind == "fix" else {}
    task = Task(kind + "/web/" + uuid.uuid4().hex[:8], kind, text.strip(),
                entry_point=body.get("entry_point", "") if kind == "generate" else "",
                initial_files=files, source="web")
    return task, tdd


class Studio:
    """One job per local service. Refreshing the page only reads its snapshot."""
    def __init__(self, assets: Path, runs_dir: Path):
        self.assets, self.runs = assets, runs_dir.resolve()
        self.configs = {key: load_config(assets / "configs" / name) for key, name in PROVIDERS.items()}
        self.configs["demo"] = load_config(assets / "configs/mock.toml")
        self.lock = Lock()
        self.job = {"state": "idle", "id": "", "log": []}
        self.cancel = Event()
        self.worker = None
        self.closing = False
        self.operation = Lock()
        self.sandbox_factory = DockerSandbox

    def options(self):
        return {
            "models": {name: {"model": self.configs[name].model, "budget": self.configs[name].budget_cny}
                       for name in PROVIDERS},
            "examples": {case: (self.assets / "examples" / folder / "task.md").read_text(encoding="utf-8")
                         for case, folder in EXAMPLES.items()},
            "blocked": sorted(BLOCKED | {STORE_FILENAME}),
            "limits": {"count": MAX_FILES, "single": MAX_FILE_BYTES, "total": MAX_WORKSPACE_BYTES},
        }

    def docker(self, provider):
        if provider not in self.configs:
            raise ValueError("未知模型")
        ok, info = self.sandbox_factory(self.configs[provider].docker_image).check()
        return {"ready": ok, "message": "Docker 已就绪" if ok else str(info)}

    def snapshot(self):
        with self.lock:
            return {**self.job, "log": self.job["log"].copy()}

    def start(self, body):
        if body.get("kind") == "demo":
            if set(body) != {"kind", "case"}:
                raise ValueError("离线示例仅接受内置案例")
            task, settings, model = prepare_demo(self.assets, body["case"])
            tdd = body["case"] == "tdd"
        else:
            task, tdd = manual_task(body, self.runs / uuid.uuid4().hex)
            settings, model = self.configs[body["provider"]], None
            if settings.provider != body["provider"]:
                raise ValueError("模型与本地配置不一致，请检查配置文件")
        with self.lock:
            if self.closing or self.operation.locked() or self.job["state"] in BUSY:
                raise RuntimeError("已有任务运行中，请等待任务结束")
            self.cancel.clear()
            self.job = {"state": "running", "id": uuid.uuid4().hex, "requirement": task.requirement[:4000],
                        "kind": task.kind, "provider": settings.provider, "log": ["检查 Docker 和沙箱镜像"]}
            self.worker = Thread(target=self._execute, args=(task, settings, model, tdd))
            self.worker.start()
        return self.snapshot()

    def _progress(self, message):
        with self.lock:
            self.job["log"].append(message.split(" | ", 1)[-1])

    def _execute(self, task, settings, model, tdd):
        try:
            sandbox = self.sandbox_factory(settings.docker_image)
            ok, detail = sandbox.check()
            if not ok:
                raise ValueError(f"{detail}。未调用模型，请检查后重试。")
            if self.cancel.is_set():
                raise ValueError("已停止任务，未调用模型")
            if model is None:
                if settings.budget_cny == 0:
                    raise ValueError("当前单任务预算为零，未调用模型。请调整预算或选择离线示例。")
                if not load_credential(settings.api_key_env):
                    raise ValueError(f"缺少 {settings.api_key_env}。请在桌面工作台的「模型设置」中保存密钥，"
                                     "也可通过 configure-key 配置。")
                model = create_model(settings)
            agent = Agent(settings, model, sandbox, self.runs, self._progress)
            result, _ = agent.run(task, tdd=tdd, cancelled=self.cancel.is_set)
            outcome = {"state": "finished", "run_id": result.run_id}
        except ValueError as exc:
            outcome = {"state": "error", "error": str(exc)}
        except Exception as exc:
            # Neither tracebacks nor provider payloads should reach the browser.
            outcome = {"state": "error", "error": f"无法执行任务（{type(exc).__name__}），请检查本地环境和运行目录"}
        with self.lock:
            self.job.update(outcome)

    def stop(self, job_id):
        with self.lock:
            if job_id != self.job["id"]:
                raise RuntimeError("当前任务已更换，请刷新页面")
            if self.job["state"] in BUSY:
                self.job["state"] = "stopping"
                self.cancel.set()
        return self.snapshot()

    def close(self):
        with self.lock:
            self.closing = True
            self.cancel.set()
        if self.worker:
            self.worker.join()

    def _read(self, run_id):
        if not RUN_ID.fullmatch(run_id):
            raise ValueError("运行编号无效")
        directory = self.runs / run_id
        path = directory / "result.json"
        if directory.is_symlink() or path.is_symlink() or not path.is_file():
            raise ValueError("找不到单次运行记录")
        row = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(row, dict) or row.get("run_id") != run_id or row.get("batch_id"):
            raise ValueError("运行记录无效")
        return directory, row

    def recent(self, limit=12):
        rows = []
        for path in self.runs.glob("*/result.json"):
            try:
                _, row = self._read(path.parent.name)
                rows.append({k: row.get(k) for k in ("run_id", "task_id", "started_at", "status", "simulated")})
            except (OSError, ValueError):
                continue
        latest = sorted(rows, key=lambda row: str(row["started_at"]), reverse=True)[:limit]
        for row in latest:
            # Only inspect the initial public task, never the full trace or workspace.
            path = self.runs / row["run_id"] / "events.jsonl"
            if not path.is_symlink() and path.is_file():
                try:
                    with path.open(encoding="utf-8") as stream:
                        first = json.loads(stream.readline(512_000))
                    if first.get("event") == "started":
                        task = first["task"]
                        row["title"] = str(task["requirement"]).strip().split("\n", 1)[0][:100]
                except (AttributeError, OSError, TypeError, ValueError, KeyError):
                    pass  # Older or incomplete records can still be opened by ID.
        return latest

    def result(self, run_id):
        directory, row = self._read(run_id)
        result = {key: row.get(key) for key in ("run_id", "status", "stop_reason", "model", "simulated",
                  "duration", "calls", "repairs", "estimated_cost_cny", "started_at", "test_runs",
                  "input_tokens", "output_tokens")}
        result.update(_details(directory))
        result["dev"] = _counts(row.get("dev_tests") or {})
        result["regression"] = (row.get("tdd") or {}).get("state")
        result["folder"] = str(directory)
        workspace = directory / "workspace"
        result["files"] = {}
        try:
            if workspace.is_symlink() or not workspace.is_dir():
                raise ValueError("缺少工作区")
            result["files"] = file_map(workspace)
        except (OSError, ValueError):
            result["warnings"].append("工作区不可读取，仍可查看测试记录与变更")
        return result


def studio_page(token, *, desktop=False):
    template = Path(__file__).with_name("studio.html")
    html = template.read_text(encoding="utf-8")
    html = html.replace("__STUDIO_CSS__", template.with_suffix(".css").read_text(encoding="utf-8"))
    html = html.replace("__STUDIO_JS__", template.with_suffix(".js").read_text(encoding="utf-8"))
    return html.replace("__STUDIO_TOKEN__", token).replace("__STUDIO_DESKTOP__", json.dumps(desktop))


class LocalServer(ThreadingHTTPServer):
    def server_bind(self):
        # The address is fixed to IPv4 loopback. HTTPServer's reverse DNS
        # lookup can block offline startup for the entire resolver timeout.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address

    def __init__(self, studio, port):
        self.studio = studio
        self.token = secrets.token_hex(32)
        self.page = studio_page(self.token)
        super().__init__(("127.0.0.1", port), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = "http://" + self.host

    def server_close(self):
        super().server_close()
        self.studio.close()


class Handler(BaseHTTPRequestHandler):
    timeout = 15

    def log_message(self, *args):
        pass

    def _send(self, value, status=200, *, html=False):
        if html:
            data = value.encode("utf-8")
        else:
            cleaned = Recorder(self.server.studio.runs).clean(value)
            data = json.dumps(cleaned, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ("text/html" if html else "application/json") + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; "
                         "script-src 'unsafe-inline'; connect-src 'self'; img-src data:; frame-src 'self'; "
                         "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def _request(self):
        server, studio = self.server, self.server.studio
        url = urlsplit(self.path)
        path, params = url.path, parse_qs(url.query)
        post = self.command == "POST"
        if (self.headers.get("Host") != server.host or url.netloc or url.scheme
                or self.headers.get("Origin", "" if post else server.origin) != server.origin
                or ((post or path.startswith("/api/")) and self.headers.get("X-Studio-Token") != server.token)):
            return self._send({"error": "仅允许从当前本机页面访问，请重新打开终端中的地址"}, 403)
        if post:
            if path not in {"/api/tasks", "/api/stop"}:
                return self._send({"error": "地址不存在"}, 404)
            length = int(self.headers.get("Content-Length", "0"))
            if self.headers.get_content_type() != "application/json" or not 0 < length <= MAX_BODY:
                return self._send({"error": "请提交大小符合限制的 JSON 任务"}, 400)
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError("任务格式无效")
            if path == "/api/stop":
                return self._send(studio.stop(body.get("id")))
            return self._send(studio.start(body), 202)
        if path == "/":
            return self._send(server.page, html=True)
        if path == "/history":
            run_id = params.get("run_id", [None])[0]
            return self._send(render_dashboard_html(studio.runs, run_id=run_id), html=True)
        if path == "/api/options":
            return self._send(studio.options())
        if path == "/api/docker":
            return self._send(studio.docker(params.get("provider", ["demo"])[0]))
        if path == "/api/job":
            return self._send(studio.snapshot())
        if path == "/api/runs":
            return self._send(studio.recent())
        if path == "/api/records":
            return self._send(studio.recent(limit=None))
        if path.startswith("/api/runs/"):
            return self._send(studio.result(path.removeprefix("/api/runs/")))
        self._send({"error": "地址不存在"}, 404)

    def do_GET(self):
        try:
            self._request()
        except (ConnectionError, TimeoutError):
            pass
        except (UnicodeError, json.JSONDecodeError, RecursionError):
            self._send({"error": "无法解析数据，请使用 UTF-8 文本"}, 400)
        except ValueError as exc:
            self._send({"error": str(exc)}, 400)
        except RuntimeError as exc:
            self._send({"error": str(exc)}, 409)
        except (OSError, KeyError, TypeError, AttributeError):
            self._send({"error": "无法读取本地数据或配置，请检查任务文件和记录目录"}, 500)

    do_POST = do_GET


def serve_web(assets: Path, runs_dir: Path, *, port: int | None = None, open_browser=True):
    studio = Studio(assets, runs_dir)
    try:
        server = LocalServer(studio, 8766 if port is None else port)
    except OSError as exc:
        if port is not None or exc.errno != errno.EADDRINUSE:
            raise
        server = LocalServer(Studio(assets, runs_dir), 0)
    with server:
        url = server.origin + "/"
        print(f"软件开发助手已启动，请打开 {url} （按 Ctrl+C 停止服务）", flush=True)
        if open_browser:
            try:
                webbrowser.open(url, new=2)
            except (webbrowser.Error, OSError):
                print("无法自动打开浏览器，请使用上方地址。", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\n正在停止本机服务，等待当前操作结束。", flush=True)
