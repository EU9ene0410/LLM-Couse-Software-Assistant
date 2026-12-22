from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
import csv
import json
import os
import re
import statistics

SECRET_NAME_TOKENS = {"KEY", "KEYS", "TOKEN", "SECRET", "SECRETS", "PASSWORD", "PASSWD"}
NON_SECRET_VALUES = {"disabled", "enabled", "true", "false", "unknown", "default", "none", "null"}


def now():
    return datetime.now(timezone.utc).isoformat()


class Recorder:
    def __init__(self, directory: Path, secret_envs: tuple[str, ...] = ()):
        self.directory = directory
        self.secret_envs = tuple(name for name in secret_envs if isinstance(name, str) and name)
        self._initial_secrets = self._collect_secrets()

    def _is_secret_env_name(self, key: str) -> bool:
        if key in self.secret_envs:
            return True
        tokens = set(re.split(r"[^A-Z0-9]+", key.upper()))
        return bool(tokens & SECRET_NAME_TOKENS)

    def _collect_secrets(self) -> set[str]:
        found = set()
        for key, value in os.environ.items():
            if not self._is_secret_env_name(key):
                continue
            if len(value) >= 6 and value.strip().lower() not in NON_SECRET_VALUES:
                found.add(value)
        return found

    def _active_secrets(self) -> list[str]:
        return sorted(self._initial_secrets | self._collect_secrets(), key=len, reverse=True)

    def clean(self, value, _secrets=None):
        secrets = self._active_secrets() if _secrets is None else _secrets
        if isinstance(value, str):
            for secret in secrets:
                value = value.replace(secret, "[REDACTED]")
            return value
        if isinstance(value, dict):
            return {k: self.clean(v, secrets) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.clean(v, secrets) for v in value]
        return value

    def event(self, event, **payload):
        row = self.clean({"time": now(), "event": event, **payload})
        with (self.directory / "events.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")

    def result(self, result):
        (self.directory / "result.json").write_text(
            json.dumps(self.clean(asdict(result)), indent=2, ensure_ascii=False), encoding="utf-8")


def load_results(runs_dir: Path):
    rows = []
    errors = []
    for path in sorted(runs_dir.rglob("result.json")):
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
            for key in ("task_id", "run_id", "mode", "status", "simulated", "provider", "model", "source", "calls", "retries", "repairs", "duration"):
                if key not in row:
                    raise ValueError(f"缺少 {key}")
            rows.append(row)
        except (OSError, ValueError, TypeError) as exc:
            errors.append(f"{path}: {exc}")
    ids = [r["run_id"] for r in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("发现重复 run_id，请移除重复复制的记录，避免重复统计")
    return rows, errors


def build_report(runs_dir: Path, output: Path, *, batches_only: bool = False, batch_ids: list[str] | None = None):
    rows, errors = load_results(runs_dir)
    batches = []
    for path in sorted(runs_dir.rglob("batch.json")):
        try:
            batches.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            errors.append(f"{path}: {exc}")
    wanted = {b.strip() for b in (batch_ids or []) if b and b.strip()}
    if wanted:
        known = {b.get("batch_id") for b in batches}
        missing = sorted(wanted - known)
        if missing:
            raise ValueError(f"未找到指定批次 ID: {', '.join(missing)}")
        batches = [b for b in batches if b.get("batch_id") in wanted]
        rows = [r for r in rows if r.get("batch_id") in wanted]
    elif batches_only:
        known = {b.get("batch_id") for b in batches if b.get("batch_id")}
        rows = [r for r in rows if r.get("batch_id") in known]
    real = [r for r in rows if not r["simulated"] and r.get("model_backend") != "reserved"]
    simulated = sum(r["simulated"] for r in rows)
    reserved = sum(r.get("model_backend") == "reserved" for r in rows)
    lines = ["# AI 软件开发助手评估汇总", "", f"生成时间（UTC）：{now()}", "",
             f"发现 {len(rows)} 条运行，真实模型 {len(real)} 条，离线模拟 {simulated} 条，预留接口未接入 {reserved} 条。",
             "模拟响应不计入正式模型成绩；未验收不视为成功。费用未知保留 unknown。", "",
             "## 批次与分母", "", "|批次|模式|预定|已尝试|有效验收|独立成功|端到端成功率|", "|---|---|---:|---:|---:|---:|---:|"]
    for batch in batches:
        subset = [r for r in real if r.get("batch_id") == batch["batch_id"]]
        planned = len(batch["task_ids"])
        valid = sum(r.get("resolved") is not None and (r.get("independent_tests") or {}).get("collected", 0) > 0 for r in subset)
        success = sum(r.get("resolved") is True for r in subset)
        label = "模拟，未计分" if batch.get("simulated") else f"{success / planned:.1%}" if planned else "N/A"
        lines.append(f"|{batch['batch_id']}|{batch['mode']}|{planned}|{len(subset)}|{valid}|{success}|{label}|")
    if not batches:
        lines.append("|尚无正式批次|—|0|0|0|0|N/A|")
    lines += ["", "## 分组统计（真实运行，包含失败）", "", "|模型|模式|来源|尝试|有效验收|成功|耗时均值/中位数|调用均值|修复均值|反思均值|", "|---|---|---|---:|---:|---:|---|---:|---:|---:|"]
    groups = sorted({(r["provider"] + "/" + r["model"], r["mode"], r["source"]) for r in real})
    for model, mode, source in groups:
        subset = [r for r in real if r["provider"] + "/" + r["model"] == model and r["mode"] == mode and r["source"] == source]
        durations = [r["duration"] for r in subset]
        lines.append(f"|{model}|{mode}|{source}|{len(subset)}|{sum(r.get('resolved') is not None and (r.get('independent_tests') or {}).get('collected', 0) > 0 for r in subset)}|"
                     f"{sum(r.get('resolved') is True for r in subset)}|{statistics.mean(durations):.2f}s / {statistics.median(durations):.2f}s|"
                     f"{statistics.mean(r['calls'] for r in subset):.2f}|{statistics.mean(r['repairs'] for r in subset):.2f}|"
                     f"{statistics.mean(r.get('reflections', 0) for r in subset):.2f}|")
    lines += ["", "## 用量（真实运行）", ""]
    for field in ("input_tokens", "output_tokens", "cached_tokens", "estimated_cost_usd", "estimated_cost_cny"):
        known = [r[field] for r in real if r.get(field) is not None]
        unknown = sum(r.get(field) is None for r in real)
        lines.append(f"- {field}: 已知部分合计 {sum(known) if known else 'unknown'}；未知 {unknown} 条，未当作零。")
    lines += ["", "## 配对比较", "", "仅配对同模型、任务指纹、清单哈希及采样/预算配置一致的 baseline 与 agent。重复实验单独按批次比较，不自动挑选最好成绩。", ""]
    pairs = {}
    for r in real:
        config = dict(r.get("config", {}))
        key = (r["provider"], r["model"], r.get("task_fingerprint"), json.dumps(config, sort_keys=True),
               next((b.get("manifest_sha256") for b in batches if b["batch_id"] == r.get("batch_id")), None))
        pairs.setdefault(key, {}).setdefault(r["mode"], []).append(r)
    improved = regressed = matched = ambiguous = 0
    for pair in pairs.values():
        if "baseline" in pair and "agent" in pair:
            if len(pair["baseline"]) != 1 or len(pair["agent"]) != 1:
                ambiguous += 1
                continue
            baseline, agent = pair["baseline"][0], pair["agent"][0]
            matched += 1
            improved += baseline.get("resolved") is not True and agent.get("resolved") is True
            regressed += baseline.get("resolved") is True and agent.get("resolved") is not True
    lines.append(f"配对 {matched} 组；基线未成功→Agent 成功 {improved}；反向退化 {regressed}；重复而未配对 {ambiguous} 组。")
    lines += ["", "## 逐任务记录", "", "|任务|模式|状态|独立验收|调用/重试/修复|费用 USD|费用 CNY|模拟|", "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        resolved = "通过" if r.get("resolved") is True else "未通过" if r.get("resolved") is False else "未验证"
        lines.append(f"|{r['task_id']}|{r['mode']}|{r['status']}|{resolved}|{r['calls']}/{r['retries']}/{r['repairs']}|"
                     f"{r.get('estimated_cost_usd') if r.get('estimated_cost_usd') is not None else 'unknown'}|"
                     f"{r.get('estimated_cost_cny') if r.get('estimated_cost_cny') is not None else 'unknown'}|{r['simulated']}|")
    lines += ["", "## 失败分类", ""]
    for status in sorted({r["status"] for r in real}):
        lines.append(f"- {status}: {sum(r['status'] == status for r in real)}")
    independent_failures = [(r.get("independent_tests") or {}).get("error_kind", "failed_tests")
                            for r in real if r.get("resolved") is False]
    for category in sorted(set(independent_failures)):
        lines.append(f"- independent/{category}: {independent_failures.count(category)}")
    lines += ["", "## 局限", "", "小样本、每任务单次运行、模型随机性、公开基准可能污染、云端滚动模型版本影响可复现性。",
              "生成代码虽在 Docker 内运行，独立验收仍不防范刻意对抗评分器的程序；不作为安全认证。",
              "实际 API 账单尚需人工核对；有 unknown 用量时不能把已知费用之和解释为总费用。"]
    if errors:
        lines += ["", "## 损坏或无法读取的记录（未静默丢弃）", "", *[f"- {e}" for e in errors]]
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    output.with_suffix(".json").write_text(json.dumps({"runs": rows, "batches": batches, "errors": errors}, ensure_ascii=False, indent=2), encoding="utf-8")
    columns = ["task_id", "run_id", "batch_id", "provider", "model", "response_model", "mode", "source", "status", "resolved", "calls", "retries", "repairs", "reflections", "stagnations", "duration", "input_tokens", "output_tokens", "cached_tokens", "estimated_cost_usd", "estimated_cost_cny", "simulated"]
    with output.with_suffix(".csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: "unknown" if row.get(k) is None else row.get(k) for k in columns})
    return len(rows), errors
