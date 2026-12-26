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
    def __init__(self, directory: Path, secret_envs: tuple[str, ...] = (), *, on_event=None):
        self.directory = directory
        self.on_event = on_event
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
        if self.on_event is not None:
            self.on_event(row)

    def result(self, result):
        (self.directory / "result.json").write_text(
            json.dumps(self.clean(asdict(result)), indent=2, ensure_ascii=False), encoding="utf-8")


def load_results(runs_dir: Path, *, directories: dict[str, Path] | None = None):
    rows = []
    errors = []
    for path in sorted(runs_dir.rglob("result.json")):
        if "workspace" in path.relative_to(runs_dir).parts or path.is_symlink():
            continue
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
            for key in ("task_id", "run_id", "mode", "status", "simulated", "provider", "model", "source", "calls", "retries", "repairs", "duration"):
                if key not in row:
                    raise ValueError(f"缺少 {key}")
            outcome = row.get("independent_tests") or {}
            # Historical records only have the sandbox's measured test duration.
            if row.get("independent_duration") is None:
                row["independent_duration"] = outcome.get("duration")
                if outcome.get("error_kind") == "missing_artifact":
                    row["independent_duration"] = 0.0
            if row.get("total_duration") is None and row["independent_duration"] is not None:
                row["total_duration"] = row["duration"] + row["independent_duration"]
            if directories is not None:
                directories[row["run_id"]] = path.parent
            rows.append(row)
        except (OSError, ValueError, TypeError) as exc:
            errors.append(f"{path}: {exc}")
    ids = [r["run_id"] for r in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("发现重复 run_id，请移除重复复制的记录，避免重复统计")
    return rows, errors


def selected_runs(runs_dir: Path, batches_only: bool, batch_ids: list[str] | None,
                  *, directories: dict[str, Path] | None = None):
    rows, errors = load_results(runs_dir, directories=directories)
    batches = []
    for path in sorted(runs_dir.rglob("batch.json")):
        if "workspace" in path.relative_to(runs_dir).parts or path.is_symlink():
            continue
        try:
            batch = json.loads(path.read_text(encoding="utf-8"))
            if not batch.get("batch_id") or not batch.get("mode") or not isinstance(batch.get("task_ids"), list):
                raise ValueError("批次缺少 ID、模式或任务清单")
            batches.append(batch)
        except (OSError, ValueError, AttributeError) as exc:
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
    by_id = {b["batch_id"]: b for b in batches}
    if len(by_id) != len(batches):
        raise ValueError("批次 ID 重复")
    active = []
    seen = set()
    for row in rows:
        batch = by_id.get(row.get("batch_id"))
        if batch:
            if row["run_id"] in batch.get("interrupted_run_ids", []):
                continue
            key = (batch["batch_id"], row["task_id"])
            if (key in seen or row["task_id"] not in batch["task_ids"] or row["mode"] != batch["mode"]
                    or ("run_ids" in batch and row["run_id"] not in batch["run_ids"])):
                errors.append(f"重复或与批次计划不一致的记录，已排除: {row['run_id']}")
                continue
            seen.add(key)
            row["experiment_id"] = batch.get("experiment_id", "")
        active.append(row)
    return active, batches, errors


def _mean_seconds(rows, field):
    values = [r.get(field) for r in rows]
    return "unknown" if None in values else f"{statistics.mean(values):.2f}s"


def _quality(rows):
    summaries = []
    groups = {}
    for row in rows:
        if row.get("tdd") or row.get("mutation"):
            key = (row.get("batch_id"), row["provider"], row["model"], row["mode"], row["simulated"])
            groups.setdefault(key, []).append(row)
    for (batch, provider, model, mode, simulated), subset in groups.items():
        gates = [r["tdd"] for r in subset if r.get("tdd")]
        mutations = [r["mutation"] for r in subset if r.get("mutation")]
        killed = sum(m["killed"] for m in mutations)
        valid = sum(m["valid"] for m in mutations)
        summaries.append({
            "batch_id": batch, "provider": provider, "model": model, "mode": mode, "simulated": simulated,
            "tdd_attempted": len(gates), "reproduced": sum(bool(g["failed_ids"]) for g in gates),
            "verified": sum(g["state"] == "verified" for g in gates),
            "mutation_attempted": len(mutations), "unscored": sum(m["score"] is None for m in mutations),
            "killed": killed, "valid": valid, "excluded": sum(m["excluded"] for m in mutations),
            "score": killed / valid if valid else None,
        })
    return summaries


def _comparison(pairs, left, right):
    improved = regressed = matched = ambiguous = 0
    for pair in pairs.values():
        if left not in pair or right not in pair:
            continue
        if len(pair[left]) != 1 or len(pair[right]) != 1:
            ambiguous += 1
            continue
        before, after = pair[left][0].get("resolved"), pair[right][0].get("resolved")
        if before is None or after is None:
            continue
        matched += 1
        improved += not before and after
        regressed += before and not after
    return {"left": left, "right": right, "matched": matched, "improved": improved,
            "regressed": regressed, "ambiguous": ambiguous,
            "delta": (improved - regressed) / matched if matched else None}


def build_report(runs_dir: Path, output: Path, *, batches_only: bool = False, batch_ids: list[str] | None = None):
    rows, batches, errors = selected_runs(runs_dir, batches_only, batch_ids)
    real = [r for r in rows if not r["simulated"] and r.get("model_backend") != "reserved"]
    simulated = sum(r["simulated"] for r in rows)
    reserved = sum(r.get("model_backend") == "reserved" for r in rows)
    lines = ["# AI 软件开发助手评估汇总", "", f"生成时间（UTC）：{now()}", "",
             f"发现 {len(rows)} 条运行，真实模型 {len(real)} 条，离线模拟 {simulated} 条，预留接口未接入 {reserved} 条。",
             "模拟响应不计入正式模型成绩；未验收不视为成功。费用未知保留 unknown。", "",
             "## 批次与分母", "", "|批次|实验编号|模式|预定|已尝试|有效验收|独立成功|独立成功率|开发与独立均通过|",
             "|---|---|---|---:|---:|---:|---:|---:|---:|"]
    for batch in batches:
        population = [r for r in rows if r["simulated"]] if batch.get("simulated") else real
        subset = [r for r in population if r.get("batch_id") == batch["batch_id"]]
        planned = len(batch["task_ids"])
        valid = sum(r.get("resolved") is not None and (r.get("independent_tests") or {}).get("collected", 0) > 0 for r in subset)
        success = sum(r.get("resolved") is True for r in subset)
        both = sum(r["status"] == "completed" and r.get("resolved") is True for r in subset)
        label = "模拟，未计分" if batch.get("simulated") else f"{success / planned:.1%}" if planned else "N/A"
        lines.append(f"|{batch['batch_id']}|{batch.get('experiment_id') or '—'}|{batch['mode']}|{planned}|"
                     f"{len(subset)}|{valid}|{success}|{label}|{both}|")
    if not batches:
        lines.append("|尚无正式批次|—|—|0|0|0|0|N/A|0|")
    interrupted = sum(len(b.get("interrupted_run_ids", [])) for b in batches)
    if interrupted:
        lines += ["", f"续评前中断的 {interrupted} 条尝试保留在原始目录，未计入成绩与下列费用，可能有额外开销。"]
    lines += ["", "## 分组统计（真实运行，包含失败）", "",
              "|模型|模式|来源|尝试|有效验收|成功|生成及开发测试均值/中位数|验收均值|总耗时均值|调用均值|修复均值|反思均值|",
              "|---|---|---|---:|---:|---:|---|---:|---:|---:|---:|---:|"]
    groups = sorted({(r["provider"] + "/" + r["model"], r["mode"], r["source"]) for r in real})
    for model, mode, source in groups:
        subset = [r for r in real if r["provider"] + "/" + r["model"] == model and r["mode"] == mode and r["source"] == source]
        durations = [r["duration"] for r in subset]
        lines.append(f"|{model}|{mode}|{source}|{len(subset)}|{sum(r.get('resolved') is not None and (r.get('independent_tests') or {}).get('collected', 0) > 0 for r in subset)}|"
                     f"{sum(r.get('resolved') is True for r in subset)}|{statistics.mean(durations):.2f}s / {statistics.median(durations):.2f}s|"
                     f"{_mean_seconds(subset, 'independent_duration')}|{_mean_seconds(subset, 'total_duration')}|"
                     f"{statistics.mean(r['calls'] for r in subset):.2f}|{statistics.mean(r['repairs'] for r in subset):.2f}|"
                     f"{statistics.mean(r.get('reflections', 0) for r in subset):.2f}|")
    types = [kind for r in real for kind in r.get("repair_types", [])]
    unclassified = sum(r["repairs"] for r in real) - len(types)
    lines += ["", "## 失败反馈后的修复轮次", "",
              f"仅实现 {types.count('code')}，仅测试 {types.count('test')}，联合 {types.count('mixed')}，历史未分类 {unclassified}。",
              "", "## 用量（真实运行）", ""]
    for field in ("input_tokens", "output_tokens", "cached_tokens", "estimated_cost_usd", "estimated_cost_cny"):
        known = [r[field] for r in real if r.get(field) is not None]
        unknown = sum(r.get(field) is None for r in real)
        lines.append(f"- {field}: 已知部分合计 {sum(known) if known else 'unknown'}；未知 {unknown} 条，未当作零。")
    quality = _quality(rows)
    if quality:
        lines += ["", "## 测试驱动修复与变异测试", "",
                  "检出率按检出数除以有效变异体总数计算。无有效变异体时保留 N/A。模拟行仅供检查流程。", "",
                  "|批次|模式|类型|复现/验证/启用|检出/有效|排除|检出率|无分数任务/已评测|",
                  "|---|---|---|---:|---:|---:|---:|---:|"]
        for q in quality:
            rate = f"{q['score']:.1%}" if q["score"] is not None else "N/A"
            lines.append(f"|{q['batch_id'] or '单次运行'}|{q['mode']}|{'离线模拟' if q['simulated'] else '真实'}|"
                         f"{q['reproduced']}/{q['verified']}/{q['tdd_attempted']}|{q['killed']}/{q['valid']}|"
                         f"{q['excluded']}|{rate}|{q['unscored']}/{q['mutation_attempted']}|")
    lines += ["", "## 配对比较", "", "按实验编号、实际响应模型、镜像 ID、任务指纹、清单哈希与配置配对。只比较两侧均有验收结论的真实运行。", ""]
    by_id = {b["batch_id"]: b for b in batches}
    pairs = {}
    incomplete = 0
    for r in real:
        batch = by_id.get(r.get("batch_id"))
        if not batch:
            continue
        image = r.get("environment", {}).get("sandbox", {}).get("id")
        if (not all((image, r.get("response_model"), r.get("task_fingerprint"), r.get("config"),
                     batch.get("manifest_sha256"))) or batch.get("sandbox_id", image) != image):
            incomplete += 1
            continue
        key = (r["provider"], r["model"], r["response_model"], image, r["task_id"], r["task_fingerprint"],
               json.dumps(r["config"], sort_keys=True), batch["manifest_sha256"], r["experiment_id"],
               batch.get("tdd", False), batch.get("mutants", 0))
        pairs.setdefault(key, {}).setdefault(r["mode"], []).append(r)
    contrasts = [("baseline", "agent"), ("baseline", "tools"), ("tools", "feedback"), ("feedback", "agent")]
    comparisons = [_comparison(pairs, left, right) for left, right in contrasts]
    overall = comparisons[0]
    lines.append(f"基线与 Agent 配对 {overall['matched']} 组，其中基线未成功→Agent 成功 {overall['improved']} 组。"
                 f"缺少可核对信息或环境不一致 {incomplete} 条。")
    lines += ["", "|对照|配对|改善|退化|重复未配对|成功率变化|", "|---|---:|---:|---:|---:|---:|"]
    for item in comparisons:
        delta = f"{item['delta'] * 100:+.1f} 个百分点" if item["delta"] is not None else "N/A"
        lines.append(f"|{item['left']} → {item['right']}|{item['matched']}|{item['improved']}|"
                     f"{item['regressed']}|{item['ambiguous']}|{delta}|")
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
    data = {"runs": rows, "batches": batches, "errors": errors, "quality": quality, "comparisons": comparisons}
    output.with_suffix(".json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    columns = ["task_id", "run_id", "batch_id", "experiment_id", "provider", "model", "response_model", "mode",
               "source", "status", "resolved", "calls", "retries", "repairs", "repair_types", "changed_source_files",
               "reflections", "stagnations", "duration", "independent_duration", "total_duration", "input_tokens",
               "output_tokens", "cached_tokens", "estimated_cost_usd", "estimated_cost_cny", "simulated",
               "tdd_state", "mutation_status", "mutation_killed", "mutation_valid", "mutation_score", "mutation_duration"]
    with output.with_suffix(".csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            values = {k: "unknown" if row.get(k) is None else row[k] for k in columns}
            values["tdd_state"] = (row.get("tdd") or {}).get("state", "disabled")
            for key in ("status", "killed", "valid", "score", "duration"):
                value = (row.get("mutation") or {}).get(key)
                if value is not None:
                    values["mutation_" + key] = value
            for key in ("repair_types", "changed_source_files"):
                if isinstance(values[key], list):
                    values[key] = json.dumps(values[key], ensure_ascii=False)
            writer.writerow(values)
    return len(rows), errors
