"""Zero-dependency HTML trajectory & benchmark viewer (loopback-only or static export)."""
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import html
import json

from .reporting import Recorder, selected_runs, now


def _load_run_details(runs_dir: Path, run_id: str) -> tuple[list[dict], str]:
    for result_path in runs_dir.rglob("result.json"):
        if result_path.parent.name == run_id:
            run_dir = result_path.parent
            events = []
            events_path = run_dir / "events.jsonl"
            if events_path.is_file():
                for line in events_path.read_text(encoding="utf-8", errors="replace").splitlines():
                    if not line.strip():
                        continue
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    if ev.get("event") in {"reflection", "stagnation_detected", "tool_call", "tool_result",
                                           "regression_check", "mutation_evaluation", "independent_evaluation", "finished"}:
                        if ev.get("event") == "tool_result":
                            ev = {k: (v[:800] + "..." if isinstance(v, str) and len(v) > 800 else v) for k, v in ev.items()}
                        events.append(ev)
            patch_path = run_dir / "changes.patch"
            patch_text = patch_path.read_text(encoding="utf-8", errors="replace")[:16000] if patch_path.is_file() else ""
            return events[:60], patch_text
    return [], ""


def render_dashboard_html(runs_dir: Path, *, batches_only: bool = False, batch_ids: list[str] | None = None) -> str:
    rows, batches, errors = selected_runs(runs_dir, batches_only, batch_ids)

    cleaner = Recorder(runs_dir)
    enriched = []
    for row in rows:
        events, patch = _load_run_details(runs_dir, row["run_id"])
        item = dict(row)
        item["_events"] = events
        item["_patch"] = patch
        enriched.append(cleaner.clean(item))

    real = [r for r in enriched if not r.get("simulated") and r.get("model_backend") != "reserved"]
    summary_cards = []
    for batch in batches:
        bid = batch.get("batch_id", "")
        simulated = bool(batch.get("simulated"))
        population = [r for r in enriched if r.get("simulated")] if simulated else real
        subset = [r for r in population if r.get("batch_id") == bid]
        planned = len(batch.get("task_ids") or [])
        solved = sum(r.get("resolved") is True for r in subset)
        rate = (solved / planned * 100.0) if planned and not batch.get("simulated") else 0.0
        costs = [r.get("estimated_cost_cny") for r in subset]
        reflections = sum(r.get("reflections", 0) for r in subset)
        summary_cards.append({
            "batch_id": bid[:12],
            "simulated": simulated,
            "mode": batch.get("mode", ""),
            "model": f"{batch.get('provider', '')}/{batch.get('model', '')}",
            "planned": planned,
            "solved": solved,
            "rate": round(rate, 1),
            "cost_cny": round(sum(costs), 4) if costs and None not in costs else None,
            "unknown_costs": costs.count(None),
            "reflections": reflections,
        })

    # Safe JSON embedding inside HTML script (escape </ to prevent script tag breakout).
    data_json = json.dumps({
        "generated_at": now(),
        "batches": summary_cards,
        "runs": enriched,
        "error_count": len(errors),
    }, ensure_ascii=False).replace("</", "<\\/")

    title = html.escape("AI 软件开发助手 · 实验与反思轨迹面板")
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
  :root {{ --bg:#f6f8fa; --card:#ffffff; --border:#d0d7de; --text:#1f2328; --muted:#59636e; --ok:#1a7f37; --fail:#cf222e; --accent:#0969da; --warn:#9a6700; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background: var(--bg); color: var(--text); margin: 0; padding: 20px 28px; }}
  h1 {{ font-size: 22px; margin: 0 0 6px; }}
  .meta {{ color: var(--muted); font-size: 13px; margin-bottom: 18px; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 14px; margin-bottom: 20px; }}
  .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 14px 16px; }}
  .bar-bg {{ height: 10px; background: #eaeef2; border-radius: 5px; overflow: hidden; margin-top: 8px; }}
  .bar-fill {{ height: 100%; background: var(--accent); }}
  .layout {{ display: grid; grid-template-columns: 440px 1fr; gap: 16px; align-items: start; }}
  @media (max-width: 960px) {{ .layout {{ grid-template-columns: 1fr; }} }}
  .run-list {{ max-height: 75vh; overflow-y: auto; }}
  .run-item {{ padding: 10px 12px; border-bottom: 1px solid var(--border); cursor: pointer; }}
  .run-item:hover, .run-item.active {{ background: #eef6ff; }}
  .badge {{ display: inline-block; padding: 2px 7px; border-radius: 10px; font-size: 12px; font-weight: 600; }}
  .b-ok {{ background: #dafbe1; color: var(--ok); }}
  .b-fail {{ background: #ffebe9; color: var(--fail); }}
  .b-warn {{ background: #fff8c5; color: var(--warn); }}
  pre {{ background: #0d1117; color: #e6edf3; padding: 12px; border-radius: 6px; overflow-x: auto; font-size: 12px; line-height: 1.45; }}
  .ev {{ border-left: 3px solid var(--border); padding: 6px 10px; margin: 8px 0; background: #f9fbfd; font-size: 13px; }}
  .ev-ref {{ border-left-color: var(--accent); background: #f0f7ff; }}
  .ev-stag {{ border-left-color: var(--warn); background: #fffbdd; }}
  .filter-bar {{ display: flex; gap: 8px; margin-bottom: 10px; }}
  select, input {{ padding: 5px 8px; border: 1px solid var(--border); border-radius: 6px; font-size: 13px; }}
</style>
</head>
<body>
  <h1>{title}</h1>
  <div class="meta" id="meta"></div>
  <div class="grid" id="batches"></div>
  <div class="layout">
    <div class="card">
      <div class="filter-bar">
        <select id="modeFilter"><option value="">全部模式</option><option>baseline</option><option>tools</option><option>feedback</option><option>agent</option></select>
        <input id="searchBox" placeholder="按任务 ID 筛选..." style="flex:1">
      </div>
      <div class="run-list" id="runList"></div>
    </div>
    <div class="card" id="detail">请选择左侧任一运行记录查看反思轨迹、工具调用与代码补丁。</div>
  </div>
<script id="payload" type="application/json">{data_json}</script>
<script>
const DATA = JSON.parse(document.getElementById("payload").textContent);
function esc(s) {{
  return String(s ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
}}
document.getElementById("meta").textContent =
  `生成时间(UTC): ${{DATA.generated_at}} | 运行记录: ${{DATA.runs.length}} 条 | 实验批次: ${{DATA.batches.length}} 个`;

const batchBox = document.getElementById("batches");
if (!DATA.batches.length) {{
  batchBox.innerHTML = '<div class="card">暂无批量评估批次记录（显示单次运行轨迹）。</div>';
}} else {{
  batchBox.innerHTML = DATA.batches.map(b => `
    <div class="card">
      <div style="display:flex;justify-content:space-between"><strong>${{esc(b.mode.toUpperCase())}}</strong><span style="color:#59636e;font-size:12px">${{esc(b.batch_id)}}</span></div>
      <div style="font-size:13px;color:#59636e;margin:4px 0">${{esc(b.model)}}</div>
      <div style="font-size:20px;font-weight:700;margin-top:4px">${{b.solved}} / ${{b.planned}} <span style="font-size:14px;color:#0969da">${{b.simulated ? "离线模拟，未计分" : "(" + b.rate + "%)"}}</span></div>
      <div class="bar-bg" ${{b.simulated ? "hidden" : ""}}><div class="bar-fill" style="width:${{Math.min(100, b.rate)}}%"></div></div>
      <div style="font-size:12px;color:#59636e;margin-top:8px">反思次数: ${{b.reflections}} | 估算费用: ${{b.cost_cny == null ? "unknown" : "¥" + b.cost_cny}}（未知 ${{b.unknown_costs}} 条）</div>
    </div>`).join("");
}}

let selectedId = null;
function renderList() {{
  const mode = document.getElementById("modeFilter").value;
  const q = document.getElementById("searchBox").value.trim().toLowerCase();
  const filtered = DATA.runs.filter(r => (!mode || r.mode === mode) && (!q || String(r.task_id).toLowerCase().includes(q)));
  const box = document.getElementById("runList");
  if (!filtered.length) {{ box.innerHTML = '<div style="color:#59636e;padding:10px">无匹配记录</div>'; return; }}
  box.innerHTML = filtered.map(r => {{
    const badge = r.resolved === true ? '<span class="badge b-ok">独立验收通过</span>'
                : r.resolved === false ? '<span class="badge b-fail">独立验收未过</span>'
                : `<span class="badge b-warn">${{esc(r.status)}}</span>`;
    const active = r.run_id === selectedId ? "active" : "";
    return `<div class="run-item ${{active}}" data-id="${{esc(r.run_id)}}">
      <div style="display:flex;justify-content:space-between;align-items:center"><strong>${{esc(r.task_id)}}</strong>${{badge}}</div>
      <div style="font-size:12px;color:#59636e;margin-top:4px">${{esc(r.mode)}} | ${{esc(r.provider)}}/${{esc(r.model)}} | 调用:${{r.calls}} 修复:${{r.repairs}} 反思:${{r.reflections ?? 0}}</div>
    </div>`;
  }}).join("");
  box.querySelectorAll(".run-item").forEach(el => el.onclick = () => selectRun(el.dataset.id));
  if (!selectedId && filtered.length) selectRun(filtered[0].run_id);
}}

function selectRun(id) {{
  selectedId = id;
  const r = DATA.runs.find(x => x.run_id === id);
  if (!r) return;
  renderList();
  const evHtml = (r._events || []).map(e => {{
    if (e.event === "reflection") {{
      return `<div class="ev ev-ref"><strong>[结构化反思 #${{e.count}}]</strong> (结构化=${{e.structured}})<br>` +
        (e.phenomenon ? `现象: ${{esc(e.phenomenon)}}<br>` : "") +
        (e.root_cause ? `根因: ${{esc(e.root_cause)}}<br>` : "") +
        (e.hypothesis ? `假设: ${{esc(e.hypothesis)}}<br>` : "") +
        (!e.structured ? `摘要: ${{esc(e.summary)}}` : "") + `</div>`;
    }}
    if (e.event === "stagnation_detected") {{
      return `<div class="ev ev-stag"><strong>[停滞检测 #${{e.count}}]</strong> 连续相同失败特征=${{e.streak}} | 文件未变=${{e.unchanged_files}}</div>`;
    }}
    if (e.event === "tool_call") {{
      return `<div class="ev"><strong>工具调用: ${{esc(e.name)}}</strong> <code>${{esc(JSON.stringify(e.arguments))}}</code></div>`;
    }}
    if (e.event === "tool_result") {{
      return `<div class="ev">结果 ok=${{e.ok}} ${{e.collected ? `收集=${{e.collected}} 通过=${{e.passed}}` : ""}} ${{e.error_kind ? `错误=${{esc(e.error_kind)}}` : ""}}</div>`;
    }}
    if (e.event === "regression_check") {{
      return `<div class="ev"><strong>回归测试 ${{esc(e.state)}}</strong> ${{esc(e.failed_ids.join(", "))}}</div>`;
    }}
    if (e.event === "mutation_evaluation") {{
      const score = e.score == null ? "无法计分" : (100 * e.score).toFixed(1) + "%";
      return `<div class="ev"><strong>变异测试 ${{score}}</strong> 检出 ${{esc(e.killed)}} / ${{esc(e.valid)}}，排除 ${{esc(e.excluded)}}（${{esc(e.status)}}）</div>`;
    }}
    if (e.event === "independent_evaluation") {{
      return `<div class="ev"><strong>独立隐藏验收: resolved=${{e.resolved}}</strong></div>`;
    }}
    return `<div class="ev">${{esc(e.event)}}: ${{esc(e.status || "")}} ${{esc(e.reason || "")}}</div>`;
  }}).join("") || '<div style="color:#59636e">无事件详情</div>';

  document.getElementById("detail").innerHTML = `
    <h2 style="margin:0 0 8px;font-size:18px">${{esc(r.task_id)}} <span style="font-size:13px;color:#59636e">(${{esc(r.run_id.slice(0,12))}})</span></h2>
    <div style="font-size:13px;color:#59636e;margin-bottom:12px">
      状态: <strong>${{esc(r.status)}}</strong> | 独立验收: <strong>${{String(r.resolved)}}</strong> |
      生成及开发测试: ${{Number(r.duration || 0).toFixed(2)}}s | 验收: ${{r.independent_duration == null ? "—" : Number(r.independent_duration).toFixed(2) + "s"}} |
      总耗时: ${{r.total_duration == null ? "—" : Number(r.total_duration).toFixed(2) + "s"}} |
      Token(入/出/缓): ${{r.input_tokens ?? "?"}}/${{r.output_tokens ?? "?"}}/${{r.cached_tokens ?? "?"}} |
      估算费用: ${{r.estimated_cost_cny != null ? "¥" + Number(r.estimated_cost_cny).toFixed(6) : "unknown"}}
    </div>
    <h3 style="font-size:15px;margin:14px 0 6px">执行与反思时间线</h3>
    <div>${{evHtml}}</div>
    <h3 style="font-size:15px;margin:14px 0 6px">代码变更补丁 (changes.patch)</h3>
    <pre>${{esc(r._patch || "(无文件变更补丁)")}}</pre>`;
}}
document.getElementById("modeFilter").onchange = renderList;
document.getElementById("searchBox").oninput = renderList;
renderList();
</script>
</body>
</html>
"""


def export_dashboard(runs_dir: Path, output: Path, *, batches_only: bool = False, batch_ids: list[str] | None = None) -> Path:
    html_text = render_dashboard_html(runs_dir, batches_only=batches_only, batch_ids=batch_ids)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html_text, encoding="utf-8")
    return output


def serve_dashboard(runs_dir: Path, *, host: str = "127.0.0.1", port: int = 8765,
                    batches_only: bool = False, batch_ids: list[str] | None = None):
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("可视化服务仅允许绑定本机回环地址（127.0.0.1 / localhost）")
    if not (1024 <= port <= 65535):
        raise ValueError("端口必须在 1024～65535 之间")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in {"/", "/index.html"}:
                self.send_response(404)
                self.end_headers()
                return
            body = render_dashboard_html(runs_dir, batches_only=batches_only, batch_ids=batch_ids).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    with HTTPServer((host, port), Handler) as server:
        server.serve_forever()
