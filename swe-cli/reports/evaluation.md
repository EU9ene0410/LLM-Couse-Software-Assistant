# AI 软件开发助手评估汇总

生成时间（UTC）：2026-11-11T12:24:37.776880+00:00

发现 5 条运行，真实模型 1 条，离线模拟 1 条，预留接口未接入 3 条。
模拟响应不计入正式模型成绩；未验收不视为成功。费用未知保留 unknown。

## 批次与分母

|批次|模式|预定|已尝试|有效验收|独立成功|端到端成功率|
|---|---|---:|---:|---:|---:|---:|
|尚无正式批次|—|0|0|0|0|N/A|

## 分组统计（真实运行，包含失败）

|模型|模式|来源|尝试|有效验收|成功|耗时均值/中位数|调用均值|修复均值|
|---|---|---|---:|---:|---:|---|---:|---:|
|deepseek/deepseek-flash|agent|api-integration-smoke|1|0|0|3.59s / 3.59s|2.00|0.00|

## 用量（真实运行）

- input_tokens: 已知部分合计 1981；未知 0 条，未当作零。
- output_tokens: 已知部分合计 338；未知 0 条，未当作零。
- cached_tokens: 已知部分合计 1024；未知 0 条，未当作零。
- estimated_cost_usd: 已知部分合计 unknown；未知 1 条，未当作零。
- estimated_cost_cny: 已知部分合计 0.00465896；未知 0 条，未当作零。

## 配对比较

仅配对同模型、任务指纹、清单哈希及采样/预算配置一致的 baseline 与 agent。重复实验单独按批次比较，不自动挑选最好成绩。

配对 0 组；基线未成功→Agent 成功 0；反向退化 0；重复而未配对 0 组。

## 逐任务记录

|任务|模式|状态|独立验收|调用/重试/修复|费用 USD|费用 CNY|模拟|
|---|---|---|---|---|---|---|---|
|api-integration/average|agent|sandbox_error|未验证|2/0/0|unknown|0.00465896|False|
|demo/average|agent|sandbox_error|未验证|1/0/0|unknown|unknown|True|
|generate/average/cabc6897|agent|api_error|未验证|1/0/0|unknown|unknown|False|
|interactive/generate/63580862788d|agent|api_error|未验证|1/0/0|unknown|unknown|False|
|interactive/fix/81802a1a4844|agent|api_error|未验证|1/0/0|unknown|unknown|False|

## 失败分类

- sandbox_error: 1

## 局限

小样本、每任务单次运行、模型随机性、公开基准可能污染、云端滚动模型版本影响可复现性。
生成代码虽在 Docker 内运行，独立验收仍不防范刻意对抗评分器的程序；不作为安全认证。
实际 API 账单尚需人工核对；有 unknown 用量时不能把已知费用之和解释为总费用。
