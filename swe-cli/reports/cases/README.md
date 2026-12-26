# 历史案例与本地复核

[课程报告](../SX2616069-朱玉杰-05-Software-Engineering.md) · [交互 Demo](../demo.html) · [复核记录](verification.json) · [实验总览截图](overview.png)

下列图片是本机 Chrome 对实验工作台的直接截图。页面展示 2026 年 12 月 18 日产生的真实 DeepSeek-Flash 运行记录。截图于 12 月 24 日采集，未在截图时向云端发起请求。`examples/` 中的固定响应未参与历史成绩统计。

|任务|运行编号|截图|
|---|---|---|
|HumanEval/88|`037cad75f95742d085ab0e82f7c65470`|[生成排序实现](sort-array-detail.png) · [诊断与修改失败测试](sort-array.png)|
|bug/binary_search|`7327ea3da8a84014954facb23573767d`|[修复闭区间边界](binary-search.png) · [新增回归测试](binary-search-detail.png)|
|pkg_bug/order_pricing|`331453d02afa4c50893c1e5b88028de4`|[修正计税顺序](order-pricing.png) · [修正优惠券处理](order-pricing-detail.png)|

## 查看案例

将 `reports/demo.html` 下载到本地并用浏览器打开。先筛选 Agent 组，再输入完整任务名或上表的运行编号。点击「查看案例」，在文件选项卡之间切换，或展开统一差异补丁。「导出此案例」生成仅含所选运行的 HTML。浏览器不需要连接模型服务。

有原始日志时，在 `swe-cli/` 中可按下面的方式重新导出。历史目录 `runs/` 不纳入 Git，新克隆可直接使用上面的离线 Demo。

```bash
../.venv/bin/swe-assistant view --runs-dir runs --batches-only --export runs/review.html
../.venv/bin/swe-assistant view --runs-dir runs --run-id 7327ea3da8a84014954facb23573767d --export runs/search-case.html
```

## 复核协议

1. 对照批次清单哈希、镜像 ID 和初始文件，读取原始工作区、补丁及 `events.jsonl`。前两例所属批次为 `1a9a3299521a4abe84361d5a40eb4b10`，订单结算所属批次为 `0bfdf6a99ea14e4d81fe98f24362276f`。
2. 对 HumanEval/88，从第一次 `run_tests` 之前成功的文件写入重建初版，确认实现与最终版一致。对两道修复题，向公开初始项目副本添加最终版的新增测试，并核对自带测试未变。
3. 将两版分别放入断网 Docker 容器运行，核对初版失败的用例在最终版中均通过。再单独运行隐藏验收。结果只写入本次复核记录，未修改历史评分或反馈给任何模型。
4. 对每例运行 `mutate`，上限为 3 个变异体，复核时单容器超时为 12 秒。下面以二分查找为例，命令使用配置中的默认超时。

```bash
../.venv/bin/swe-assistant mutate --manifest data/eval_manifest.json --task-id bug/binary_search --workspace runs/batch-1a9a3299521a4abe84361d5a40eb4b10/7327ea3da8a84014954facb23573767d/workspace --limit 3
```

`verification.json` 仅收录复核时间、摘要、失败用例编号、结果计数和变异判定。`undetected` 表示隐藏测试未检出变异，不能据此断言两份实现对所有输入等价。
