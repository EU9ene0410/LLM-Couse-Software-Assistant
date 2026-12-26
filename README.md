# AI 软件开发助手

输入需求生成 Python 实现和 pytest 测试，或在项目副本中复现缺陷、修复并验证。文件工具、测试反馈和三段式反思由同一控制循环调度。生成代码只在断网 Docker 容器内运行。

[使用与复现指南](swe-cli/README.md) · [课程报告](swe-cli/reports/SX2616069-朱玉杰-05-Software-Engineering.md) · [三个真实案例](swe-cli/reports/cases/README.md) · [离线交互 Demo](swe-cli/reports/demo.html)

## 启动任务工作台

**macOS 应用版**　在 Finder 中打开 `swe-cli/dist/`，双击 `AI 软件开发助手.app`。本机构建适用于 Apple Silicon、macOS 26.0 及以上，已包含 Python 和 PyWebView，运行任务仍需 Docker。应用版的历史记录、密钥和偏好与源码版分开保存。仓库不跟踪构建产物，重新打包请看[应用版使用与构建说明](swe-cli/README.md#macos-应用版)。

**源码版**

在 PyCharm 中打开 [swe_cli.py](swe_cli.py)，选择项目的 `.venv` 解释器，直接点击运行。默认打开独立的 PyWebView 桌面窗口。即使 Docker 尚未启动，也可以编辑需求、配置模型和查看历史。首次安装依赖请看下方的「本地启动」。

也可以从仓库根目录启动同一窗口。

```bash
.venv/bin/python swe_cli.py
```

### 第一次使用

1. 打开「环境管理」。若 Docker 未启动，点击「启动 Docker」。镜像缺失时，可确认后点击「构建镜像」。需要本机已安装 Docker CLI 和 Colima 或 Docker Desktop。
2. 想免费体验完整流程时，选择「离线示例」中的二分查找测试驱动修复，点击「运行离线示例」。在右侧「测试记录」查看失败用例如何通过。
3. 想提交自己的任务时，在「模型设置」选择模型，配置 API Key、预算和调用上限。已有环境变量或已保存密钥时无需重复输入。
4. 点击「生成代码」输入需求，或点击「修复项目」选择文件或文件夹并描述问题。核对内容和费用提示后运行。修复操作只改副本。
5. 运行时可看模型请求、读写文件、失败用例和修复进度。任务结束后，点击「代码变更」左右对比修改，点击「测试记录」查看各轮通过率。点击「展开查看」可放大结果区。
6. 用「导出 ZIP」保存完整项目，或用「打开目录」查看运行记录。「历史记录」支持复用需求和重新运行，云端重跑需要再次确认费用。「实验分析」保留批次对照和运行轨迹。

启动、查看记录和检测环境均不调用模型。只有确认提交的云端任务和「在线测试连接」可能产生模型费用。关闭窗口不会自动关闭 Docker。若要停止本机实例，可在「环境管理」中点击「停止 Docker」，这也会中断同一实例上的其他容器。

浏览器版保留为 `.venv/bin/python swe_cli.py web`，终端菜单保留为 `.venv/bin/python swe_cli.py interactive`。

## 先看一次真实修复

下载仓库后，在浏览器中打开 `swe-cli/reports/demo.html`。不需要密钥、网络或 Docker。搜索 `HumanEval/88`，选择 Agent 组并点击「查看案例」，可以看到一次错误测试如何从 5/6 变为 6/6，以及独立验收的结论。切到 `bug/binary_search` 查看实现边界修复。单击「导出此案例」可保存独立 HTML。

![历史独立验收、模型调用与费用对照](swe-cli/reports/cases/overview.png)

2026 年 12 月 18 日的 DeepSeek-Flash 历史评测覆盖 20 道 HumanEval、10 道单文件修复及 4 道跨模块修复，每题每组一次。Baseline 独立通过 **30/34**，Agent **34/34**。四个差额全部来自旧版 Baseline 拒绝输出格式，两组 14 道修复任务均通过。迭代 5 至 7 的改动尚未在真实模型上重跑。

## 本地启动

Python 3.11–3.14。以下命令在仓库根目录执行，已有 `.venv` 时可跳过创建步骤。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r swe-cli/requirements.lock
.venv/bin/python swe_cli.py --help
.venv/bin/python -m pytest swe-cli/tests -q -m "not api and not docker"
```

准备 Docker 镜像后，可让内置脚本在本机演示新增测试失败、代码修复和相同用例通过。模型响应使用离线回放，测试由 Docker 实际执行。

```bash
docker build -t swe-assistant-sandbox:local -f swe-cli/docker/Dockerfile swe-cli
.venv/bin/python swe_cli.py demo --case tdd
.venv/bin/python swe_cli.py view --export swe-cli/runs/local-view.html
```

## 云端交互

默认 `deepseek-flash`，可在「云端模型」下拉框中切换到 `qwen3-coder-plus`。两者均有适配器，现有正式成绩仅覆盖 DeepSeek。提交云端任务会发送任务内容和必要的文件片段，可能产生费用。默认单任务预算分别为 0.20 和 0.50 元，按配置中的价格快照估算。

```bash
.venv/bin/python swe_cli.py configure-key
.venv/bin/python swe_cli.py
.venv/bin/python swe_cli.py interactive --config swe-cli/configs/qwen-coder.toml
```

需要终端菜单时使用 `.venv/bin/python swe_cli.py interactive`，也可以像上面的最后一条命令那样指定配置。选择 `1` 生成代码、`2` 修复项目，多行输入用单独一行 `/end` 提交，`0` 退出。

密钥可通过 `DEEPSEEK_API_KEY` 或 `DASHSCOPE_API_KEY` 设置，也可用 `configure-key` 在当前虚拟环境内隐藏输入并保存。环境变量优先。删除已保存的密钥使用 `configure-key --delete`，Qwen 需附对应 `--config`。详见[运行说明](swe-cli/README.md)。
