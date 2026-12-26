from dataclasses import asdict
import getpass
from pathlib import Path
import json
import os
import platform
import sys
import uuid
import warnings

import typer

from .ablation import run_ablation
from .agent import Agent
from .config import load_config
from .credentials import load_credential, save_credential, delete_credential
from .datasets import MANIFEST_NAMES, prepare_data, load_manifest, load_development_tasks
from .demos import prepare_demo
from .desktop import launch_desktop
from .evaluator import evaluate as evaluate_batch, validate_data as validate_dataset
from .experiments import ARMS, select_arm
from .models import Task, ModelError
from .mutation import MAX_MUTANTS, evaluate_mutations
from .costs import estimate_cny
from .interactive import run_interactive
from .providers import create_model
from .reporting import build_report
from .sandbox import DockerSandbox
from .tools import project_files
from .viewer import export_dashboard, serve_dashboard
from .web import serve_web

SOURCE_ROOT = Path(__file__).resolve().parents[2]
ASSETS = SOURCE_ROOT if (SOURCE_ROOT / "pyproject.toml").exists() else Path(sys.prefix) / "share/swe-assistant"
ROOT = SOURCE_ROOT if (SOURCE_ROOT / "pyproject.toml").exists() else Path.cwd() / "swe-assistant-workspace"
MODE_HELP = " / ".join(ARMS)
app = typer.Typer(help="AI 软件开发助手。无参数打开桌面工作台，浏览器版用 web，终端菜单用 interactive。",
                  no_args_is_help=False, invoke_without_command=True, pretty_exceptions_enable=False)


def progress(text):
    typer.echo(text)


def run_task(task, config, runs_dir, script, mode, *, tdd=False):
    select_arm(mode, tdd)
    settings = load_config(config)
    model = create_model(settings, script)
    return _run_model(task, settings, model, runs_dir, mode, tdd=tdd)


def _run_model(task, settings, model, runs_dir, mode, *, tdd=False):
    result, directory = Agent(settings, model, DockerSandbox(settings.docker_image), runs_dir, progress).run(task, mode, tdd=tdd)
    typer.echo(f"任务状态：{result.status}\n结束原因：{result.stop_reason}")
    if result.dev_tests:
        typer.echo(f"开发测试：收集 {result.dev_tests.get('collected', 0)}，通过 {result.dev_tests.get('passed', 0)}")
    if result.tdd:
        typer.echo(f"测试驱动修复 {result.tdd['state']}，新增失败用例 {len(result.tdd['failed_ids'])} 个")
    if result.input_tokens is not None or result.output_tokens is not None:
        typer.echo(f"Token：输入 {result.input_tokens}，输出 {result.output_tokens}，缓存命中 {result.cached_tokens}")
    if result.estimated_cost_cny is not None:
        typer.echo(f"费用估算：{result.estimated_cost_cny:.6f} 元（配置价格，账单以服务商为准）")
    typer.echo(f"产物：{directory / 'workspace'}\n补丁：{directory / 'changes.patch'}\n结果：{directory / 'result.json'}")
    return result, directory


def task_exit_code(result):
    return 0 if result.status == "completed" else 130 if result.status == "interrupted" else 1


@app.callback()
def entry(ctx: typer.Context):
    if ctx.invoked_subcommand is None:
        launch_desktop(ASSETS, ROOT / "runs")


@app.command()
def desktop(runs_dir: Path = typer.Option(ROOT / "runs", help="任务运行记录目录")):
    """在独立的 PyWebView 窗口中使用开发助手。"""
    launch_desktop(ASSETS, runs_dir)


@app.command()
def web(runs_dir: Path = typer.Option(ROOT / "runs", help="任务运行记录目录"),
        port: int | None = typer.Option(None, min=1024, max=65535, help="固定本机端口，默认优先 8766，忙时自动分配"),
        no_open: bool = typer.Option(False, "--no-open", help="只打印本机地址，不自动打开浏览器")):
    """在本机浏览器中创建任务、查看进度、代码、测试和历史记录。"""
    serve_web(ASSETS, runs_dir, port=port, open_browser=not no_open)


@app.command()
def interactive(config: Path = typer.Option(ASSETS / "configs/deepseek.toml", help="模型 TOML 配置"),
                runs_dir: Path = typer.Option(ROOT / "runs", help="任务运行记录目录"),
                script: Path | None = typer.Option(None, help="仅 mock：离线响应 JSON"),
                mode: str = typer.Option("agent", help=MODE_HELP)):
    """持续接收开发需求，完成任务后返回菜单；exit 或 0 退出。"""
    raise typer.Exit(run_interactive(config=config, runs_dir=runs_dir, script=script, mode=mode, task_runner=run_task))


@app.command("configure-key")
def configure_key(config: Path = typer.Option(ASSETS / "configs/deepseek.toml"),
                  delete: bool = typer.Option(False, "--delete", help="删除当前虚拟环境中保存的 Key")):
    """隐藏输入 Key 并保存在当前虚拟环境；默认 600 文件权限。"""
    settings = load_config(config)
    if delete:
        removed = delete_credential(settings.api_key_env)
        typer.echo("已删除虚拟环境中保存的 Key。" if removed else "虚拟环境中没有该 Key。")
        return
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            key = getpass.getpass("输入要保存到当前虚拟环境的 API Key（不回显）: ").strip()
        except getpass.GetPassWarning:
            raise ValueError("当前终端不能隐藏输入，未读取或保存 Key") from None
    path = save_credential(settings.api_key_env, key)
    typer.echo(f"Key 已保存：{path}\n文件权限：600；下次启动自动读取，环境变量优先。")


@app.command()
def doctor(config: Path = typer.Option(ASSETS / "configs/deepseek.toml", help="TOML 配置"),
           online: bool = typer.Option(False, help="发送一次最多 32 输出 Token 的在线检查，可能产生少量费用")):
    """检查解释器、凭证是否存在及 Docker；默认不发付费请求。"""
    settings = load_config(config)
    sandbox = DockerSandbox(settings.docker_image)
    available, detail = sandbox.check()
    backend = create_model(settings) if settings.provider != "mock" else None
    ready = getattr(backend, "ready", False)
    credential_present = False
    credential_error = None
    if settings.provider != "mock":
        try:
            credential_present = bool(load_credential(settings.api_key_env))
        except (OSError, ValueError) as exc:
            credential_error = str(exc)
    info = {"python": sys.version, "executable": sys.executable, "platform": platform.platform(),
            "provider": settings.provider, "model": settings.model,
            "cloud_adapter": getattr(backend, "backend_kind", "offline replay only"),
            "credential_present": credential_present,
            "credential_error": credential_error,
            "docker_available": available, "docker": detail,
            "online_request_sent": False, "api_check": None}
    if online:
        if not ready:
            info["api_check"] = {"ok": False, "error": "当前 provider 未接入在线模型"}
        elif credential_error is not None:
            info["api_check"] = {"ok": False, "error": f"本地密钥文件异常：{credential_error}", "retryable": False}
        else:
            try:
                response = backend.complete([{"role": "user", "content": "Reply with OK."}], [],
                                            max_tokens=min(32, settings.max_output_tokens), timeout=min(20, settings.request_timeout))
                info["online_request_sent"] = True
                info["api_check"] = {"ok": response.finish_reason == "stop" and bool(response.content.strip()), **asdict(response),
                                     "estimated_cost_cny": estimate_cny(settings, response.input_tokens, response.output_tokens, response.cached_tokens)}
            except ModelError as exc:
                info["online_request_sent"] = exc.request_sent
                info["api_check"] = {"ok": False, "error": str(exc), "retryable": exc.retryable}
    typer.echo(json.dumps(info, ensure_ascii=False, indent=2))
    api_ok = settings.provider == "mock" or (ready and credential_present and credential_error is None)
    if online:
        api_ok = bool(info["api_check"]["ok"])
    if not available or not api_ok:
        raise typer.Exit(1)


@app.command()
def generate(task_file: Path = typer.Option(..., exists=True, dir_okay=False, help="UTF-8 自然语言需求"),
             config: Path = typer.Option(ASSETS / "configs/deepseek.toml"),
             runs_dir: Path = typer.Option(ROOT / "runs"),
             script: Path | None = typer.Option(None, help="仅 mock：离线模型响应 JSON"),
             mode: str = typer.Option("agent", help=MODE_HELP),
             entry_point: str = typer.Option("", help="可选入口函数名")):
    """从需求生成代码与开发测试。"""
    task = Task("generate/" + task_file.parent.name + "/" + uuid.uuid4().hex[:8], "generate",
                task_file.read_text(encoding="utf-8"), entry_point=entry_point)
    result, _ = run_task(task, config, runs_dir, script, mode)
    raise typer.Exit(task_exit_code(result))


@app.command()
def fix(project: Path = typer.Option(..., exists=True, file_okay=False),
        task_file: Path = typer.Option(..., exists=True, dir_okay=False),
        config: Path = typer.Option(ASSETS / "configs/deepseek.toml"),
        runs_dir: Path = typer.Option(ROOT / "runs"),
        error: str = typer.Option("", help="已有的错误信息"),
        script: Path | None = typer.Option(None),
        mode: str = typer.Option("agent", help=MODE_HELP),
        tdd: bool = typer.Option(False, "--tdd", help="先用新增测试复现，再修改实现并验证相同用例")):
    """复制输入项目后修复，保留原项目与修改补丁。"""
    requirement = task_file.read_text(encoding="utf-8")
    if error:
        requirement += "\n用户提供的错误信息：\n" + error
    task = Task("fix/" + project.name + "/" + uuid.uuid4().hex[:8], "fix", requirement,
                initial_files=project_files(project))
    result, _ = run_task(task, config, runs_dir, script, mode, tdd=tdd)
    raise typer.Exit(task_exit_code(result))


@app.command("prepare-data")
def prepare_data_command(manifest: Path | None = typer.Option(None, help="留空时按套件选择独立的清单路径"),
                         source_file: Path | None = typer.Option(None, help="可选：已下载的官方 HumanEval.jsonl.gz"),
                         suite: str = typer.Option("standard", help="standard（20+10）/ multifile（4 跨模块包）/ extended（全部 34 题）")):
    """固定种子准备评测清单；不运行题目代码。"""
    if suite not in MANIFEST_NAMES:
        raise ValueError("suite 必须为 standard、multifile 或 extended")
    manifest = manifest or ROOT / "data" / MANIFEST_NAMES[suite]
    data, created = prepare_data(manifest, source_file, suite=suite)
    typer.echo(f"{'已生成' if created else '已验证并保留现有'}清单：{manifest}\n套件：{data.get('suite', suite)}；任务数：{len(data['tasks'])}；seed={data['seed']}")
    typer.echo("参考实现及初始 Bug 的 Docker 验证尚需 validate-data；隐藏数据不进入 Agent 工作区。")


@app.command("validate-data")
def validate_data_command(manifest: Path = typer.Option(ROOT / "data/eval_manifest.json", exists=True),
                          config: Path = typer.Option(ASSETS / "configs/deepseek.toml")):
    """在 Docker 中确认参考实现通过、自定义初始 Bug 被检出。"""
    settings = load_config(config)
    outcome = validate_dataset(manifest, DockerSandbox(settings.docker_image), settings.test_timeout, progress)
    typer.echo(f"验证 {'通过' if outcome['valid'] else '失败'}：{manifest.with_suffix('.validation.json')}")
    raise typer.Exit(0 if outcome["valid"] else 1)


def _require_live(settings):
    if not getattr(create_model(settings), "ready", False):
        raise ValueError("云端接口尚未接入，未启动实验")
    key = load_credential(settings.api_key_env)
    if not key or any(c.isspace() for c in key):
        raise ValueError(f"请先配置有效的 {settings.api_key_env}，未启动批次")


@app.command()
def evaluate(manifest: Path = typer.Option(ROOT / "data/eval_manifest.json", exists=True),
             mode: str = typer.Option("agent", help=MODE_HELP),
             config: Path = typer.Option(ASSETS / "configs/deepseek.toml"),
             experiment_id: str = typer.Option("", help="同次对照使用相同编号，重复实验请更换编号"),
             tdd: bool = typer.Option(False, "--tdd", help="仅对修复任务启用测试驱动修复"),
             mutants: int = typer.Option(0, min=0, max=MAX_MUTANTS, help="每题变异体上限，0 表示关闭"),
             resume: str | None = typer.Option(None, help="续评已中断的批次，填写完整批次 ID"),
             runs_dir: Path = typer.Option(ROOT / "runs")):
    """串行批量评估；保留所有任务，独立验收不反馈给 Agent。"""
    select_arm(mode, tdd)
    settings = load_config(config)
    if settings.provider == "mock":
        raise ValueError("正式 evaluate 不接受 mock；请使用 demo 验证离线回放")
    data = load_manifest(manifest)
    typer.echo(f"预定任务：{len(data['tasks'])}；模型：{settings.provider}/{settings.model}；模式：{mode}")
    typer.echo(f"单任务最多 {settings.max_calls} 次请求；任务预算 USD：{settings.budget_usd if settings.budget_usd is not None else '未设置'}；实际费用估算：unknown（无真实 usage）")
    if settings.budget_cny is not None:
        typer.echo(f"单任务人民币预算：{settings.budget_cny:.2f} 元；整批上限：{settings.budget_cny * len(data['tasks']):.2f} 元。")
    _require_live(settings)
    directory = evaluate_batch(manifest, mode, settings, lambda: create_model(settings),
                               DockerSandbox(settings.docker_image), runs_dir, progress,
                               experiment_id=experiment_id, resume=resume, tdd=tdd, mutants=mutants)
    typer.echo(f"批次记录：{directory}")
    batch = json.loads((directory / "batch.json").read_text(encoding="utf-8"))
    if batch["status"] == "interrupted":
        typer.echo(f"批次已中断。使用相同参数并增加 --resume {batch['batch_id']} 继续。")
        raise typer.Exit(130)


@app.command()
def mutate(task_id: str = typer.Option(..., help="清单内的任务 ID"),
           workspace: Path = typer.Option(..., exists=True, file_okay=False, help="包含新增测试的运行工作区"),
           manifest: Path = typer.Option(ROOT / "data/eval_manifest.json", exists=True),
           config: Path = typer.Option(ASSETS / "configs/mock.toml", help="仅读取 Docker 镜像与超时"),
           limit: int = typer.Option(5, min=1, max=MAX_MUTANTS)):
    """用参考实现和隐藏测试筛选变异体，输出新增测试的检出结果，不调用模型。"""
    row = next((row for row in load_manifest(manifest)["tasks"] if row["id"] == task_id), None)
    if row is None:
        raise ValueError("清单中无此任务")
    settings = load_config(config)
    outcome = evaluate_mutations(manifest, row, workspace, DockerSandbox(settings.docker_image),
                                 limit, settings.test_timeout)
    typer.echo(json.dumps({"task_id": task_id, **outcome}, ensure_ascii=False, indent=2))
    if outcome["score"] is None:
        raise typer.Exit(1)


@app.command()
def ablate(manifest: Path = typer.Option(ROOT / "data/eval_manifest.json", exists=True),
           config: Path = typer.Option(ASSETS / "configs/mock.toml"),
           replay: Path | None = typer.Option(None, exists=True, dir_okay=False, help="按任务和模式组织的离线脚本"),
           online: bool = typer.Option(False, "--online", help="显式启用真实模型四组实验，可能产生费用"),
           mutants: int = typer.Option(0, min=0, max=MAX_MUTANTS, help="每题变异体上限，0 表示关闭"),
           runs_dir: Path = typer.Option(ROOT / "runs")):
    """按相同清单和配置执行四组消融实验，默认仅回放二分查找示例。"""
    settings = load_config(config)
    if settings.provider == "mock":
        if online:
            raise ValueError("--online 需要真实模型配置")
        replay = replay or ASSETS / "examples/buggy_search/ablation.json"
        typer.echo("离线模拟，结果不计入真实模型成绩。")
    else:
        if not online or replay is not None:
            raise ValueError("真实模型消融实验须显式指定 --online 且不能提供回放脚本")
        _require_live(settings)
        count = len(load_manifest(manifest)["tasks"]) * len(ARMS)
        typer.echo(f"四组共 {count} 次任务，每次最多 {settings.max_calls} 次模型调用。")
        if settings.budget_cny is not None:
            typer.echo(f"配置的整组预算上限 {settings.budget_cny * count:.2f} 元。")
    directory, plan = run_ablation(manifest, settings, DockerSandbox(settings.docker_image), runs_dir,
                                   replay=replay, mutants=mutants, progress=progress)
    typer.echo(f"实验记录 {directory / 'ablation.json'}\n对照报告 {directory / 'comparison.md'}")
    if plan["status"] == "interrupted":
        raise typer.Exit(130)


@app.command("run-dev")
def run_dev_command(tasks_file: Path = typer.Option(ASSETS / "data/development_tasks.json", exists=True, dir_okay=False, help="独立开发集 JSON"),
                    config: Path = typer.Option(ASSETS / "configs/deepseek.toml"),
                    runs_dir: Path = typer.Option(ROOT / "runs/dev"),
                    script: Path | None = typer.Option(None, help="仅 mock：离线响应 JSON"),
                    mode: str = typer.Option("agent", help=MODE_HELP),
                    limit: int = typer.Option(0, help="可选：仅运行前 N 道开发任务（0 表示全部）")):
    """运行独立开发集（development_tasks.json）用于调参与费用校准，不触碰正式评测清单。"""
    tasks = load_development_tasks(tasks_file)
    if limit < 0:
        raise ValueError("--limit 不能为负数")
    if limit > 0:
        tasks = tasks[:limit]
    completed = 0
    for task in tasks:
        result, _ = run_task(task, config, runs_dir, script, mode)
        if result.status == "interrupted":
            raise typer.Exit(130)
        completed += result.status == "completed"
    typer.echo(f"开发集运行结束：完成 {completed}/{len(tasks)}（记录目录：{runs_dir}）")
    raise typer.Exit(0 if completed == len(tasks) else 1)


@app.command()
def report(runs_dir: Path = typer.Option(ROOT / "runs"),
           output: Path = typer.Option(ROOT / "reports/evaluation.md"),
           batches_only: bool = typer.Option(True, "--batches-only/--include-standalone", help="默认仅汇总正式批次，后者包含单次运行"),
           batch_id: list[str] | None = typer.Option(None, "--batch-id", help="仅汇总指定 batch_id（可多次传入）")):
    """从既有 JSON 记录重算 Markdown、JSON、CSV；不调用模型。"""
    count, errors = build_report(runs_dir, output, batches_only=batches_only, batch_ids=batch_id)
    typer.echo(f"已汇总 {count} 条记录：{output}")
    if errors:
        typer.echo(f"有 {len(errors)} 条无法读取的记录，已在报告列出。", err=True)
        raise typer.Exit(1)


@app.command()
def view(runs_dir: Path = typer.Option(ROOT / "runs"),
         export: Path | None = typer.Option(None, "--export", help="导出独立单文件 HTML 轨迹面板并退出"),
         host: str = typer.Option("127.0.0.1", help="仅允许本机回环地址"),
         port: int = typer.Option(8765, help="本地 HTTP 端口"),
         batches_only: bool = typer.Option(False, "--batches-only", help="仅展示正式批次记录"),
         run_id: str | None = typer.Option(None, "--run-id", help="只显示或导出这一次运行，需完整 run_id"),
         batch_id: list[str] | None = typer.Option(None, "--batch-id", help="仅展示指定 batch_id")):
    """零依赖可视化实验与结构化反思轨迹（支持导出静态 HTML 或启动本机只读服务）。"""
    if export is not None:
        target = export_dashboard(runs_dir, export, batches_only=batches_only, batch_ids=batch_id, run_id=run_id)
        typer.echo(f"已导出轨迹可视化面板：{target}")
        return
    typer.echo(f"轨迹可视化服务已启动：http://{host}:{port} （按 Ctrl+C 停止）")
    try:
        serve_dashboard(runs_dir, host=host, port=port, batches_only=batches_only, batch_ids=batch_id, run_id=run_id)
    except KeyboardInterrupt:
        typer.echo("\n可视化服务已停止。")


@app.command()
def demo(case: str = typer.Option("average", help="generate / average / search / tdd"),
         runs_dir: Path = typer.Option(ROOT / "runs")):
    """离线响应演示（明确标记模拟），仍需 Docker 执行代码。"""
    task, settings, model = prepare_demo(ASSETS, case)
    typer.echo("离线响应回放：不会调用云端模型，不计入真实模型实验。测试仍只在 Docker 执行。")
    result, _ = _run_model(task, settings, model, runs_dir, "agent", tdd=case == "tdd")
    raise typer.Exit(task_exit_code(result))


def main():
    try:
        app()
    except (ValueError, OSError, TypeError, KeyError) as exc:
        typer.echo(f"错误：{exc}", err=True)
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()
