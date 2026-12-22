# AI 软件开发助手评估汇总

生成时间（UTC）：2026-12-18T10:33:01.575499+00:00

发现 68 条运行，真实模型 68 条，离线模拟 0 条，预留接口未接入 0 条。
模拟响应不计入正式模型成绩；未验收不视为成功。费用未知保留 unknown。

## 批次与分母

|批次|模式|预定|已尝试|有效验收|独立成功|端到端成功率|
|---|---|---:|---:|---:|---:|---:|
|0bfdf6a99ea14e4d81fe98f24362276f|agent|4|4|4|4|100.0%|
|1a9a3299521a4abe84361d5a40eb4b10|agent|30|30|30|30|100.0%|
|3e4b76319e4a4395a392db0b8a30272f|baseline|30|30|26|26|86.7%|
|57833c13b9f14afab0e365f6e5449c9b|baseline|4|4|4|4|100.0%|

## 分组统计（真实运行，包含失败）

|模型|模式|来源|尝试|有效验收|成功|耗时均值/中位数|调用均值|修复均值|反思均值|
|---|---|---|---:|---:|---:|---|---:|---:|---:|
|deepseek/deepseek-flash|agent|HumanEval|20|20|20|5.35s / 4.79s|5.50|0.25|0.25|
|deepseek/deepseek-flash|agent|custom-bug-v1|10|10|10|4.63s / 4.49s|5.20|0.00|0.00|
|deepseek/deepseek-flash|agent|custom-multifile-v1|4|4|4|7.78s / 7.75s|6.00|0.00|0.00|
|deepseek/deepseek-flash|baseline|HumanEval|20|16|16|1.77s / 1.73s|1.00|0.00|0.00|
|deepseek/deepseek-flash|baseline|custom-bug-v1|10|10|10|1.72s / 1.69s|1.00|0.00|0.00|
|deepseek/deepseek-flash|baseline|custom-multifile-v1|4|4|4|2.67s / 2.68s|1.00|0.00|0.00|

## 用量（真实运行）

- input_tokens: 已知部分合计 378915；未知 0 条，未当作零。
- output_tokens: 已知部分合计 46891；未知 0 条，未当作零。
- cached_tokens: 已知部分合计 310400；未知 0 条，未当作零。
- estimated_cost_usd: 已知部分合计 unknown；未知 68 条，未当作零。
- estimated_cost_cny: 已知部分合计 0.524574；未知 0 条，未当作零。

## 配对比较

仅配对同模型、任务指纹、清单哈希及采样/预算配置一致的 baseline 与 agent。重复实验单独按批次比较，不自动挑选最好成绩。

配对 34 组；基线未成功→Agent 成功 4；反向退化 0；重复而未配对 0 组。

## 逐任务记录

|任务|模式|状态|独立验收|调用/重试/修复|费用 USD|费用 CNY|模拟|
|---|---|---|---|---|---|---|---|
|pkg_bug/order_pricing|agent|completed|通过|6/0/0|unknown|0.02187624|False|
|pkg_bug/config_merger|agent|completed|通过|6/0/0|unknown|0.019538319999999998|False|
|pkg_bug/log_analytics|agent|completed|通过|6/0/0|unknown|0.022336160000000004|False|
|pkg_bug/task_scheduler|agent|completed|通过|6/0/0|unknown|0.02019824|False|
|HumanEval/88|agent|completed|通过|7/0/1|unknown|0.0139976|False|
|HumanEval/122|agent|completed|通过|5/0/0|unknown|0.007989360000000001|False|
|HumanEval/40|agent|completed|通过|7/0/1|unknown|0.0138292|False|
|bug/unique|agent|completed|通过|5/0/0|unknown|0.00881672|False|
|bug/merge_intervals|agent|completed|通过|5/0/0|unknown|0.010106559999999999|False|
|HumanEval/80|agent|completed|通过|7/0/1|unknown|0.013005040000000002|False|
|HumanEval/69|agent|completed|通过|5/0/0|unknown|0.008403840000000001|False|
|HumanEval/156|agent|completed|通过|5/0/0|unknown|0.01082744|False|
|HumanEval/149|agent|completed|通过|5/0/0|unknown|0.00670336|False|
|HumanEval/18|agent|completed|通过|5/0/0|unknown|0.007632|False|
|bug/reverse_words|agent|completed|通过|6/0/0|unknown|0.008641280000000001|False|
|HumanEval/117|agent|completed|通过|7/0/1|unknown|0.011739920000000001|False|
|bug/median|agent|completed|通过|5/0/0|unknown|0.0086712|False|
|bug/binary_search|agent|completed|通过|5/0/0|unknown|0.0093612|False|
|bug/chunks|agent|completed|通过|5/0/0|unknown|0.010077200000000001|False|
|HumanEval/68|agent|completed|通过|5/0/0|unknown|0.00930432|False|
|HumanEval/46|agent|completed|通过|5/0/0|unknown|0.008825840000000001|False|
|HumanEval/29|agent|completed|通过|5/0/0|unknown|0.007881359999999999|False|
|HumanEval/73|agent|completed|通过|7/0/1|unknown|0.011928000000000001|False|
|HumanEval/121|agent|completed|通过|5/0/0|unknown|0.007608|False|
|HumanEval/36|agent|completed|通过|5/0/0|unknown|0.007116000000000001|False|
|bug/count_items|agent|completed|通过|5/0/0|unknown|0.007889839999999999|False|
|bug/average|agent|completed|通过|5/0/0|unknown|0.007033360000000001|False|
|HumanEval/113|agent|completed|通过|5/0/0|unknown|0.009627199999999999|False|
|HumanEval/10|agent|completed|通过|5/0/0|unknown|0.008575840000000001|False|
|HumanEval/64|agent|completed|通过|5/0/0|unknown|0.00819136|False|
|bug/factorial|agent|completed|通过|5/0/0|unknown|0.00725736|False|
|HumanEval/28|agent|completed|通过|5/0/0|unknown|0.00607064|False|
|bug/clamp|agent|completed|通过|6/0/0|unknown|0.01031664|False|
|HumanEval/92|agent|completed|通过|5/0/0|unknown|0.00863336|False|
|HumanEval/40|baseline|completed|通过|1/0/0|unknown|0.005618|False|
|bug/average|baseline|completed|通过|1/0/0|unknown|0.002442|False|
|HumanEval/88|baseline|failed_tests|通过|1/0/0|unknown|0.00561|False|
|HumanEval/10|baseline|completed|通过|1/0/0|unknown|0.006|False|
|HumanEval/28|baseline|completed|通过|1/0/0|unknown|0.00262|False|
|HumanEval/117|baseline|failed_tests|通过|1/0/0|unknown|0.004552|False|
|HumanEval/80|baseline|completed|通过|1/0/0|unknown|0.003458|False|
|HumanEval/46|baseline|invalid_output|未通过|1/0/0|unknown|0.003936|False|
|HumanEval/73|baseline|completed|通过|1/0/0|unknown|0.004464|False|
|HumanEval/68|baseline|invalid_output|未通过|1/0/0|unknown|0.005652|False|
|bug/chunks|baseline|completed|通过|1/0/0|unknown|0.003432|False|
|bug/factorial|baseline|completed|通过|1/0/0|unknown|0.002608|False|
|bug/binary_search|baseline|completed|通过|1/0/0|unknown|0.004728|False|
|HumanEval/149|baseline|completed|通过|1/0/0|unknown|0.003748|False|
|HumanEval/92|baseline|completed|通过|1/0/0|unknown|0.004018|False|
|HumanEval/113|baseline|completed|通过|1/0/0|unknown|0.005128|False|
|bug/reverse_words|baseline|completed|通过|1/0/0|unknown|0.002418|False|
|bug/median|baseline|completed|通过|1/0/0|unknown|0.003142|False|
|bug/merge_intervals|baseline|completed|通过|1/0/0|unknown|0.004168|False|
|bug/clamp|baseline|completed|通过|1/0/0|unknown|0.003|False|
|bug/unique|baseline|completed|通过|1/0/0|unknown|0.003192|False|
|bug/count_items|baseline|completed|通过|1/0/0|unknown|0.00245|False|
|HumanEval/64|baseline|completed|通过|1/0/0|unknown|0.005034|False|
|HumanEval/29|baseline|completed|通过|1/0/0|unknown|0.003546|False|
|HumanEval/156|baseline|completed|通过|1/0/0|unknown|0.007594|False|
|HumanEval/122|baseline|completed|通过|1/0/0|unknown|0.004096|False|
|HumanEval/69|baseline|invalid_output|未通过|1/0/0|unknown|0.007508|False|
|HumanEval/18|baseline|completed|通过|1/0/0|unknown|0.0038|False|
|HumanEval/121|baseline|invalid_output|未通过|1/0/0|unknown|0.005862|False|
|HumanEval/36|baseline|completed|通过|1/0/0|unknown|0.004254|False|
|pkg_bug/config_merger|baseline|completed|通过|1/0/0|unknown|0.007948|False|
|pkg_bug/log_analytics|baseline|completed|通过|1/0/0|unknown|0.010342|False|
|pkg_bug/order_pricing|baseline|completed|通过|1/0/0|unknown|0.008876|False|
|pkg_bug/task_scheduler|baseline|completed|通过|1/0/0|unknown|0.00932|False|

## 失败分类

- completed: 62
- failed_tests: 2
- invalid_output: 4
- independent/missing_artifact: 4

## 局限

小样本、每任务单次运行、模型随机性、公开基准可能污染、云端滚动模型版本影响可复现性。
生成代码虽在 Docker 内运行，独立验收仍不防范刻意对抗评分器的程序；不作为安全认证。
实际 API 账单尚需人工核对；有 unknown 用量时不能把已知费用之和解释为总费用。
