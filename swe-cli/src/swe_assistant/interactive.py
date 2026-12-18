"""Persistent terminal input for independent development tasks.

The CLI supplies the same task runner used by generate/fix. This module never
executes shell input or runs candidate code itself.
"""
from pathlib import Path
import getpass
import os
import sys
import warnings
import uuid

import typer

from .config import load_config
from .models import Task
from .providers import create_model
from .tools import project_files

EXIT_WORDS = {"exit", "quit", "/exit"}


class ExitSession(Exception):
    pass


class CancelTask(Exception):
    pass


def read_line(prompt: str) -> str:
    text = input(prompt)
    command = text.strip().lower()
    if command in EXIT_WORDS:
        raise ExitSession
    if command == "/cancel":
        raise CancelTask
    return text


def read_requirement(first_line: str | None = None) -> str:
    typer.echo("输入开发需求，可输入多行；单独一行 /end 提交，/cancel 取消，exit 退出。")
    lines = [] if first_line is None else [first_line]
    size = sum(len(line.encode("utf-8")) + 1 for line in lines)
    while True:
        line = read_line("需求> " if not lines else "...> ")
        if line.strip().lower() == "/end":
            requirement = "\n".join(lines).strip()
            if requirement:
                return requirement
            typer.echo("需求不能为空，请输入需求后再用 /end 提交。")
            lines = []
            size = 0
            continue
        size += len(line.encode("utf-8")) + 1
        if size > 128_000:
            raise ValueError("需求超过 128000 字节；本次输入已取消")
        lines.append(line)


def read_project():
    while True:
        text = read_line("待修复项目路径（/cancel 返回菜单）> ").strip()
        if not text:
            typer.echo("项目路径不能为空，请重新输入。")
            continue
        if len(text) >= 2 and text[0] == text[-1] and text[0] in {"'", '"'}:
            text = text[1:-1]
        try:
            path = Path(text).expanduser()
            return project_files(path)
        except (OSError, ValueError) as exc:
            typer.echo(f"项目无法读取：{exc}。请重新输入路径。")


def show_menu():
    typer.echo("\n1. 根据需求生成代码\n2. 修复已有项目\n0. 退出")
    typer.echo("也可直接输入生成需求；help 查看操作说明。")


def prompt_for_credential(settings):
    if os.environ.get(settings.api_key_env):
        return
    if not sys.stdin.isatty():
        typer.echo(f"未设置 {settings.api_key_env}；非终端输入不会读取密钥，请先设置环境变量。")
        return
    typer.echo("尚未设置 API Key。下面的输入不会回显，仅用于本次会话；直接回车可暂不设置。")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            label = "DeepSeek" if settings.provider == "deepseek" else "Qwen (DashScope)" if settings.provider == "qwen" else settings.provider
            key = getpass.getpass(f"{label} API Key（{settings.api_key_env}，隐藏输入）: ").strip()
    except getpass.GetPassWarning:
        typer.echo(f"当前终端无法隐藏输入，请改用 {settings.api_key_env} 环境变量。")
        return
    if key:
        if any(character.isspace() for character in key):
            typer.echo("Key 含空白字符，未保存；请检查后通过环境变量设置。")
            return
        os.environ[settings.api_key_env] = key
        typer.echo("凭证已用于本次会话，未保存到文件。")


def run_interactive(*, config: Path, runs_dir: Path, script: Path | None, mode: str, task_runner) -> int:
    if mode not in {"agent", "baseline"}:
        raise ValueError("--mode 必须为 agent 或 baseline")
    settings = load_config(config)
    backend = create_model(settings, script)
    typer.echo("AI 软件开发助手 · 交互模式")
    typer.echo("每次提交一个开发任务，完成后可继续输入；exit / quit / 0（菜单中）退出。")
    typer.echo("Ctrl+C 中断并退出；Ctrl+D 结束输入。")
    if getattr(backend, "backend_kind", "") == "reserved":
        typer.echo("当前云端 API 尚未接入。提交任务会保存需求和未接入原因，暂时无法生成或修复代码。")
    elif settings.provider == "mock":
        typer.echo("当前使用离线响应回放，不计入真实模型实验；代码测试仍需 Docker。")
    else:
        typer.echo(f"模型：{settings.provider}/{settings.model}；提交任务后调用云端接口。")
        if settings.budget_cny is not None:
            typer.echo(f"每任务预算上限：{settings.budget_cny:.2f} 元（按配置价格保守估算）。")
    try:
        if getattr(backend, "ready", False) and settings.provider != "mock":
            prompt_for_credential(settings)
        while True:
            show_menu()
            try:
                choice = read_line("请选择或输入需求> ").strip()
                command = choice.lower()
                if command == "0":
                    raise ExitSession
                if not choice:
                    typer.echo("请输入 1、2、0，或直接输入开发需求。")
                    continue
                if command in {"help", "?", "/help", "帮助"}:
                    typer.echo("选择 1 输入生成需求；选择 2 先输入项目路径，再输入修复需求和可选报错。")
                    typer.echo("需求可跨多行，用 /end 提交；/cancel 放弃当前输入；exit / quit 退出。")
                    continue
                if command.startswith("/"):
                    typer.echo("当前在菜单，请选择 1、2 或输入需求；/end 仅用于提交正在输入的需求。")
                    continue
                if command in {"2", "fix", "修复"}:
                    initial_files = read_project()
                    requirement = read_requirement()
                    error = read_line("已有报错（可留空；多行报错可写入需求）> ").strip()
                    if error:
                        requirement += "\n用户提供的错误信息：\n" + error
                    task = Task("interactive/fix/" + uuid.uuid4().hex[:12], "fix", requirement,
                                initial_files=initial_files, source="interactive")
                else:
                    if choice.isdecimal():
                        if command != "1":
                            typer.echo("无效选项，请选择 1、2 或 0。")
                            continue
                    first_line = None if command in {"1", "generate", "生成"} else choice
                    task = Task("interactive/generate/" + uuid.uuid4().hex[:12], "generate",
                                read_requirement(first_line), source="interactive")
                typer.echo(f"\n提交任务：{task.id}")
                result, _ = task_runner(task, config, runs_dir, script, mode)
                if result.status == "interrupted":
                    typer.echo("任务已中断，运行记录已保留。已退出交互模式。")
                    return 130
                typer.echo("任务已结束，可继续提交下一项任务。")
            except CancelTask:
                typer.echo("已取消当前输入，返回菜单。")
            except (OSError, ValueError, TypeError, KeyError) as exc:
                typer.echo(f"任务无法执行：{exc}。可以重新输入。")
    except (ExitSession, EOFError):
        typer.echo("\n已退出交互模式。")
        return 0
    except KeyboardInterrupt:
        typer.echo("\n已中断并退出交互模式。")
        return 130
