"""模型唯一可见的文件边界；不提供任意 shell 或依赖安装。"""
from dataclasses import asdict
from pathlib import Path, PurePosixPath
import ast
import json
import os
import re
import time

from .models import ToolCall, ToolResult
from .credentials import STORE_DIRECTORY

MAX_FILE_BYTES = 128_000
MAX_WORKSPACE_BYTES = 2_000_000
MAX_FILES = 100
BLOCKED = {"conftest.py", "pytest.py", "pytest.ini", "pyproject.toml", "setup.cfg", "setup.py",
           "tox.ini", "sitecustomize.py", "usercustomize.py"}


def safe_path(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or "\\" in relative or "\x00" in relative or ":" in relative:
        raise ValueError("路径必须是工作区内的相对路径")
    pure = PurePosixPath(relative)
    if pure.is_absolute() or any(p in {"..", "."} or p.startswith(".") for p in pure.parts):
        raise ValueError("拒绝绝对路径、上级目录或隐藏目录")
    if any(p.lower() in BLOCKED for p in pure.parts) or pure.suffix not in {".py", ".md", ".txt", ".json"}:
        raise ValueError("只允许普通 Python/文本文件，拒绝测试配置、插件和启动注入文件")
    path = root
    for part in pure.parts:
        path = path / part
        if path.is_symlink():
            raise ValueError("拒绝符号链接")
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("路径越过任务工作区")
    return path


def file_map(root: Path) -> dict[str, str]:
    result = {}
    if not root.exists():
        return result
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"拒绝符号链接: {path.name}")
        if path.is_file():
            relative = path.relative_to(root).as_posix()
            safe_path(root, relative)
            if path.stat().st_size > MAX_FILE_BYTES:
                raise ValueError(f"文件超过大小限制: {relative}")
            result[relative] = path.read_text(encoding="utf-8")
    if len(result) > MAX_FILES or sum(len(t.encode()) for t in result.values()) > MAX_WORKSPACE_BYTES:
        raise ValueError("任务工作区超过文件数或总大小限制")
    return result


def project_files(project: Path) -> dict[str, str]:
    """只导入明确允许的文本，不复制 .env、虚拟环境或版本库。"""
    if not project.is_dir() or project.is_symlink():
        raise ValueError("--project 必须为普通项目目录")
    resolved = project.resolve()
    if STORE_DIRECTORY in resolved.parts or any((p / "pyvenv.cfg").is_file() for p in (resolved, *resolved.parents)):
        raise ValueError("不能将虚拟环境或密钥目录作为待修复项目")
    result = {}
    for directory, dirs, files in os.walk(project, followlinks=False):
        kept = []
        for name in sorted(dirs):
            child = Path(directory) / name
            if name.startswith(".") or name in {"__pycache__", "venv", "node_modules"}:
                continue
            if child.is_symlink():
                raise ValueError(f"输入项目包含符号链接: {child.relative_to(project)}")
            if not (child / "pyvenv.cfg").is_file():
                kept.append(name)
        dirs[:] = kept
        for name in sorted(files):
            if name.startswith("."):
                continue
            path = Path(directory) / name
            relative = path.relative_to(project)
            if path.is_symlink():
                raise ValueError(f"输入项目包含符号链接: {relative}")
            if path.suffix not in {".py", ".md", ".txt", ".json"}:
                continue
            safe_path(project, relative.as_posix())
            if path.stat().st_size > MAX_FILE_BYTES:
                raise ValueError(f"输入文件过大: {relative}")
            result[relative.as_posix()] = path.read_text(encoding="utf-8")
            if len(result) > MAX_FILES or sum(len(v.encode()) for v in result.values()) > MAX_WORKSPACE_BYTES:
                raise ValueError("输入项目过大")
    if not any(p.endswith(".py") for p in result):
        raise ValueError("输入项目没有可修复的 Python 文件")
    return result


def is_test(relative: str) -> bool:
    p = PurePosixPath(relative)
    return "tests" in p.parts or p.name.startswith("test_") or p.name.endswith("_test.py")


def reject_plugin_injection(files: dict[str, str]):
    for name, content in files.items():
        if not name.endswith(".py"):
            continue
        try:
            tree = ast.parse(content)
        except SyntaxError:
            continue  # Syntax errors are real test failures, not tool validation errors.
        if any(isinstance(node, ast.Name) and node.id == "pytest_plugins" for node in ast.walk(tree)):
            raise ValueError(f"拒绝额外 pytest 插件声明: {name}")


def schema(name, description, properties):
    return {"type": "function", "function": {"name": name, "description": description,
            "parameters": {"type": "object", "properties": properties,
                           "required": list(properties), "additionalProperties": False}}}


TOOL_SCHEMAS = [
    schema("list_files", "列出任务工作区文件", {}),
    schema("search_files", "在工作区内检索关键词、正则表达式或 Python 函数/类符号定义", {"query": {"type": "string"}}),
    schema("read_file", "读取任务文件", {"path": {"type": "string"}}),
    schema("write_file", "写入代码或开发测试；测试使用 tests/test_*.py", {"path": {"type": "string"}, "content": {"type": "string"}}),
    schema("apply_patch", "精确替换唯一匹配的文本，old 必须非空", {"path": {"type": "string"}, "old": {"type": "string"}, "new": {"type": "string"}}),
    schema("check_syntax", "使用 AST 静态预检 Python 语法（path 传具体 .py 路径，或传 '*' 检查全部 Python 文件）", {"path": {"type": "string"}}),
    schema("run_tests", "在无网络 Docker 沙箱内运行开发测试", {}),
]


class FileTools:
    def __init__(self, root: Path, sandbox):
        self.root, self.sandbox = root.resolve(), sandbox
        self.root.mkdir(parents=True, exist_ok=True)
        self.last_test = None
        self.last_test_fingerprint = None

    def write(self, relative: str, content: str):
        if not isinstance(content, str) or len(content.encode()) > MAX_FILE_BYTES:
            raise ValueError("文件必须为 UTF-8 文本，且不超过 128000 字节")
        path = safe_path(self.root, relative)
        files = file_map(self.root)
        files[relative] = content
        if len(files) > MAX_FILES or sum(len(v.encode()) for v in files.values()) > MAX_WORKSPACE_BYTES:
            raise ValueError("工作区超过文件数或大小限制")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def fingerprint(self):
        import hashlib
        return hashlib.sha256(json.dumps(file_map(self.root), sort_keys=True).encode()).hexdigest()

    def _search_files(self, query: str) -> str:
        if not isinstance(query, str) or not query.strip() or len(query) > 500:
            raise ValueError("query 必须为 1～500 字符的非空检索词")
        needle = query.strip()
        files = file_map(self.root)
        try:
            pattern = re.compile(needle)
        except re.error:
            pattern = re.compile(re.escape(needle), re.IGNORECASE)
        lower_needle = needle.lower()
        hits = []
        for rel, content in files.items():
            if rel.endswith(".py"):
                try:
                    tree = ast.parse(content, filename=rel)
                    for node in ast.walk(tree):
                        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                            if lower_needle in node.name.lower() or pattern.search(node.name):
                                kind = "class" if isinstance(node, ast.ClassDef) else "def"
                                hits.append(f"[符号] {rel}:{node.lineno}: {kind} {node.name}")
                except SyntaxError:
                    pass
            for idx, line in enumerate(content.splitlines(), start=1):
                if pattern.search(line) or lower_needle in line.lower():
                    preview = line.strip()
                    if len(preview) > 180:
                        preview = preview[:180] + "..."
                    hits.append(f"{rel}:{idx}: {preview}")
                    if len(hits) >= 80:
                        break
            if len(hits) >= 80:
                break
        return "\n".join(hits) if hits else "未找到匹配项"

    def _check_syntax(self, target_arg: str) -> tuple[bool, str]:
        if not isinstance(target_arg, str) or not target_arg.strip():
            raise ValueError("path 必须为非空 .py 相对路径或 '*'")
        spec = target_arg.strip()
        if spec == "*":
            files = {k: v for k, v in file_map(self.root).items() if k.endswith(".py")}
            if not files:
                return False, "工作区尚无 Python 文件"
        else:
            path = safe_path(self.root, spec)
            if path.suffix != ".py":
                raise ValueError("check_syntax 仅支持 .py 文件或 '*'")
            if not path.is_file():
                raise ValueError(f"文件不存在: {spec}")
            files = {spec: path.read_text(encoding="utf-8")}
        errors = []
        for rel, source in sorted(files.items()):
            try:
                tree = ast.parse(source, filename=rel)
                if any(isinstance(node, ast.Name) and node.id == "pytest_plugins" for node in ast.walk(tree)):
                    errors.append(f"{rel}: 拒绝额外 pytest 插件声明 pytest_plugins")
            except SyntaxError as exc:
                errors.append(f"{rel}:{exc.lineno or 0}:{exc.offset or 0}: SyntaxError: {exc.msg}")
        if errors:
            return False, "\n".join(errors)
        return True, f"语法预检通过（共 {len(files)} 个 Python 文件）"

    def execute(self, call: ToolCall, timeout: float) -> ToolResult:
        started = time.monotonic()
        try:
            if not isinstance(call.id, str) or not call.id or not isinstance(call.arguments, dict):
                raise ValueError("调用 ID 或参数格式无效")
            expected = {"list_files": set(), "search_files": {"query"}, "read_file": {"path"},
                        "write_file": {"path", "content"}, "apply_patch": {"path", "old", "new"},
                        "check_syntax": {"path"}, "run_tests": set()}
            if call.name not in expected:
                raise ValueError(f"未知工具: {call.name}")
            if set(call.arguments) != expected[call.name]:
                raise ValueError(f"{call.name} 参数必须为 {sorted(expected[call.name])}")
            args = call.arguments
            if call.name == "list_files":
                output = "\n".join(file_map(self.root))
            elif call.name == "search_files":
                output = self._search_files(args["query"])
            elif call.name == "read_file":
                path = safe_path(self.root, args["path"])
                if path.stat().st_size > MAX_FILE_BYTES:
                    raise ValueError("文件过大")
                output = path.read_text(encoding="utf-8")
            elif call.name == "write_file":
                self.write(args["path"], args["content"])
                output = f"已写入 {args['path']}"
            elif call.name == "apply_patch":
                path = safe_path(self.root, args["path"])
                text = path.read_text(encoding="utf-8")
                if not isinstance(args["old"], str) or not args["old"] or not isinstance(args["new"], str):
                    raise ValueError("old 必须是非空文本，new 必须为文本")
                count = text.count(args["old"])
                if count != 1:
                    raise ValueError(f"old 需要恰好匹配一次，实际 {count} 次")
                self.write(args["path"], text.replace(args["old"], args["new"], 1))
                output = f"已修改 {args['path']}"
            elif call.name == "check_syntax":
                ok, detail = self._check_syntax(args["path"])
                return ToolResult(call.id, ok, stdout=detail if ok else "", stderr="" if ok else detail,
                                  error_kind="" if ok else "syntax_error", duration=time.monotonic() - started)
            else:
                result = self.sandbox.run(self.root, timeout=timeout)
                result.call_id = call.id
                self.last_test = result
                self.last_test_fingerprint = self.fingerprint()
                return result
            return ToolResult(call.id, True, stdout=output[:16000], truncated=len(output) > 16000,
                              duration=time.monotonic() - started)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            return ToolResult(str(call.id), False, stderr=str(exc)[:4000], error_kind="invalid_tool",
                              duration=time.monotonic() - started)

    def history_message(self, result):
        payload = asdict(result)
        if result.exit_code is not None:
            for field, half in (("stdout", 4000), ("stderr", 2000)):
                text = payload.get(field) or ""
                if len(text) > half * 2:
                    payload[field] = text[:half] + "\n...[中间输出已省略]...\n" + text[-half:]
                    payload["truncated"] = True
        return {"role": "tool", "tool_call_id": result.call_id,
                "content": json.dumps(payload, ensure_ascii=False)}
