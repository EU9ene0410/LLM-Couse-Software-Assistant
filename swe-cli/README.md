# AI 软件开发助手 · Python CLI

根据课程大纲实现的串行开发 Agent，支持自然语言生成、项目副本修复、受限文件工具、开发测试、有限迭代、独立验收、固定数据准备和实验报告。**DeepSeek 官方 `deepseek-flash` 已接入，并通过真实调用及工具往返验证**；Qwen 接口仍预留。正式模型评估尚未运行。

项目实现没有写入 `Main.py`。工作区根目录新增的 `swe_cli.py` 是便捷入口；主体代码在 `src/swe_assistant/`。

## 当前验证范围

- 使用原有 `.venv/bin/python`，实际版本 **Python 3.14.10 / macOS arm64**，未降级解释器。
- Typer CLI 和 pytest 已在该环境安装并验证。精确依赖记录在 `requirements.lock`。
- 官方 HumanEval 固定提交数据已下载，清单为 20 道 HumanEval + 10 道自定义 Bug；另有 5 个开发任务。
- DeepSeek 已真实返回响应、处理工具调用并生成代码与开发测试，详见 [接入记录](reports/deepseek-integration.json)。Qwen 仍待接入。
- 集成测试和离线实验均使用本地 Docker 镜像。沙箱不可用时停止执行候选代码。
- 控制循环单元测试使用明确的模型和沙箱替身。模拟响应和替身测试均不构成真实模型成绩。

具体覆盖和剩余项见 [实施记录](reports/implementation.md)；实际运行记录汇总见 [evaluation.md](reports/evaluation.md)。

## 快速运行

从用户当前目录 `LLM_software/` 执行：

```bash
# 直接启动交互模式：不依赖 Main.py
.venv/bin/python swe_cli.py
```

程序会显示生成/修复/退出菜单。输入 `0` 退出后，可以继续在系统终端运行其他子命令：

```bash
.venv/bin/python swe_cli.py --help
.venv/bin/python swe_cli.py doctor

# 项目自身的测试：生成的未知代码不会在本机执行
.venv/bin/python -m pytest swe-cli/tests -q -ra

# 也可使用已安装入口
.venv/bin/swe-assistant --help
```

`doctor` 默认只检查本地配置、凭证是否存在和 Docker，不发送付费请求。加 `--online` 显式发送一次最多 32 输出 Token 的真实检查；返回 JSON 中 `api_check.ok` 是 API 检查结果。缺少 Docker 时总体退出码仍为 1，即使 API 已通过；两个检查结果分别显示。

使用干净环境复现时，从 **swe-cli/** 执行，`/path/to/python3.14` 换成已选定的 Python 3.14 解释器：

```bash
/path/to/python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip install --no-build-isolation --no-deps -e .
.venv/bin/swe-assistant --help
.venv/bin/python -m pytest -q -ra
```

当前只声明 Python 3.14 支持。依赖锁在 Python 3.14.10 / macOS arm64 实测，其他平台尚未验证；Docker 内只使用 `docker/requirements.txt` 的 pytest 依赖。

## 交互式输入

直接运行入口或使用显式子命令均可进入交互模式：

```bash
.venv/bin/python swe_cli.py interactive
```

操作流程：

1. 选择 `1`，然后输入自然语言生成需求；也可以在菜单提示处直接输入需求第一行。
2. 需求可输入多行，用**单独一行 `/end`** 提交。输入空需求会提示重新输入。
3. 选择 `2` 时，先输入待修复的项目目录（支持空格、成对引号及 `~`），再输入修复需求和可选报错。源项目保留，任务在副本上执行。
4. 执行时显示动作、测试摘要、最终状态和产物/补丁/日志路径。任务完成或失败后返回菜单，可继续提交下一项任务；每次任务有独立工作区和记录。

|输入/按键|行为|
|---|---|
|`help`、`?`、`/help`|在菜单查看操作说明|
|`/end`|提交正在输入的多行需求|
|`/cancel`|取消当前输入并返回菜单|
|`0`|在菜单退出；在需求正文中仍可作为普通文本|
|`exit`、`quit`、`/exit`|在任意输入提示处退出|
|Ctrl+D|结束输入并退出，未提交的需求不会自动执行|
|Ctrl+C|中断并退出，已开始的任务保留运行记录|

默认 DeepSeek 接入已启用。凭证读取顺序是 `DEEPSEEK_API_KEY` 环境变量、当前虚拟环境的私有密钥文件、真实终端的隐藏输入提示。已保存 Key 时无需再次输入。临时隐藏输入只用于当前会话；直接回车可暂不设置。非终端输入不读取 Key，需要使用已保存的文件或环境变量。未设置凭证时任务记录清晰的 `api_error`；Docker 不可用时记录 `sandbox_error`，两者均可返回菜单继续操作。输入的数字和自然语言不会当作 shell 命令执行。

显式 `interactive` 还支持 `--config`、`--runs-dir`、`--mode`，以及仅限 mock 的 `--script`。例如从工作区根目录自定义记录位置：

```bash
.venv/bin/python swe_cli.py interactive --runs-dir swe-cli/runs/my-session
```

原有 `generate`、`fix`、`doctor` 等子命令继续单次执行。交互会话正常退出码为 0（任务失败信息保存在各自记录中），中断退出码为 130。

## DeepSeek API 配置

默认 `configs/deepseek.toml` 使用官方 `https://api.deepseek.com`、`deepseek-flash`、`thinking = "disabled"`。标准库 HTTPS 适配器位于 [`providers.py`](src/swe_assistant/providers.py)，无需新增 SDK 依赖。认证失败/余额不足/无效参数不重试，限流和临时网络失败由 Agent 有限退避。拒绝跳转，避免 Authorization 被转发到其他地址，不关闭 TLS 验证。

保存一次即可在当前虚拟环境中自动读取。从工作区根目录执行：

```bash
.venv/bin/python swe_cli.py configure-key
```

命令隐藏读取 Key，保存在解释器 `sys.prefix` 下的 `.swe-assistant/credentials.json`。当前工作区对应 `.venv/.swe-assistant/credentials.json`，目录权限 700、文件权限 600。该文件是本地明文凭证文件，依靠用户文件权限保护；虚拟环境和私有目录已加入忽略规则，不写入源码、TOML、运行日志或安装包，不复制到任务目录或 Docker。程序拒绝符号链接和不安全权限的密钥文件。

更新 Key 使用同一命令；删除已保存的 Key：

```bash
.venv/bin/python swe_cli.py configure-key --delete
```

重建/更换虚拟环境后需重新配置。显式环境变量优先于保存的文件，可用于临时覆盖；例如在 zsh 中隐藏输入：

```zsh
read -s "DEEPSEEK_API_KEY?请输入 DeepSeek API Key: "
export DEEPSEEK_API_KEY
.venv/bin/python swe_cli.py
```

环境变量或交互隐藏输入只对当前进程/终端会话有效；`configure-key` 保存的文件跨会话保留。程序不自动加载 `.env`。命令式 `generate`、`fix`、`doctor --online` 也会自动读取虚拟环境的文件；全部缺失时提示如何配置，不另外读取 Key。

```bash
.venv/bin/python swe_cli.py doctor --online
```

当前适配器仅启用非思考模式，工具调用 ID/参数往返、Token/缓存 usage 和响应模型名均有真实验证。思考模式需要另外实现 `reasoning_content` 历史管理，当前配置为 enabled 时会明确拒绝。滚动别名不能完全固定服务端版本；实际响应模型字段保存在运行记录中。

单任务默认人民币预算 **0.20 元**。配置使用 2026-11-11 官方高峰价格：每百万 Token 输入 2 元、缓存输入 0.04 元、输出 8 元。按 usage 和缓存计算费用，未知缓存按未缓存价格保守估算，空闲时段账单可能更低。这是请求前的应用预算，不是整账户或所有会话累计硬限额。美元费用保持未知，不通过猜测汇率换算。价格及分时规则见 [官方价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)，快照见 [pricing-snapshot.json](reports/pricing-snapshot.json)。

本次真实验证共 5 次请求：一次简短在线检查、两次工具往返和两次 Agent 请求，费用高峰价估算约 0.00616208 元，未核对服务商最终账单。Agent 生成了平均值函数和测试，因缺少 Docker 未执行验收，状态为 `sandbox_error`。

`models.py` 定义统一协议；Qwen 适配位置仍为 `ReservedCloudModel`，使用 `configs/qwen-coder.toml`。代码专用模型要求仍待实际运行或教师豁免。参考：[DeepSeek 接入](https://api-docs.deepseek.com/zh-cn/)、[工具调用](https://api-docs.deepseek.com/zh-cn/guides/tool_calls/)、[Qwen-Coder](https://help.aliyun.com/zh/model-studio/qwen-coder)。

## 沙箱准备

安装并启动 Docker 后，在 **swe-cli/** 执行：

```bash
docker build --pull -t swe-assistant-sandbox:local -f docker/Dockerfile .
docker image inspect swe-assistant-sandbox:local
../.venv/bin/python -m pytest tests/test_docker_integration.py -m docker -q -ra
```

默认基底是 `python:3.14-slim`，本机没有构建验证该标签、架构或实际补丁版本。可使用 `--build-arg PYTHON_IMAGE=python:具体版本-slim@sha256:具体摘要` 固定基底；先确认镜像存在且支持本机架构。运行结果记录构建镜像 ID、架构，以及容器实际 Python/pytest 版本。构建时需要下载 pytest；运行任务时关闭网络。

每次测试新建容器：非 root、无网络、只读根目录、只读任务挂载、CPU 1 核、内存 256 MiB、进程数 64、受限临时目录、移除 capabilities、禁止提升权限、超时强制清理。不挂载主目录、凭证或 Docker socket。输出并发读取并截断，避免无界日志占用。`.dockerignore` 只允许必要的 Docker 文件进入构建上下文。

独立验收只复制 Python 代码产物，忽略模型测试；隐藏测试从单独目录只读挂载。禁止 pytest 配置、conftest、启动文件及 `pytest_plugins` 声明。可信 runner 预先导入 pytest，再导入候选模块；禁用自动插件与 conftest。零测试、全部跳过或超时均不算通过。

这些限制适用于课程中的函数/小项目任务。Docker 不是绝对安全边界，Python 验收器也不抵御候选程序刻意篡改评分进程；未做对抗性安全认证。

## 生成与修复

以下从 **swe-cli/** 执行；先在当前终端设置 `DEEPSEEK_API_KEY`。每次云端任务可能产生 API 费用：

```bash
../.venv/bin/swe-assistant generate --task-file examples/average/task.md --config configs/deepseek.toml
../.venv/bin/swe-assistant fix --project examples/buggy_average/project --task-file examples/buggy_average/task.md --config configs/deepseek.toml
../.venv/bin/swe-assistant fix --project examples/buggy_search/project --task-file examples/buggy_search/task.md --error '单元素查找返回了 -1' --config configs/deepseek.toml
```

`fix` 复制普通 `.py/.md/.txt/.json` 文件到新任务目录，不覆盖源项目；跳过隐藏文件、`.env`、版本库、虚拟环境等，遇到不安全链接/配置会拒绝。单文件最多 128000 字节，最多 100 个文件，任务工作区总计 2 MB。第一版适用于标准库函数及小型 Python 包，不允许模型安装第三方依赖。

输出 `runs/<唯一ID>/workspace/`、`initial.json`、`changes.patch`、`events.jsonl`、`result.json`。模型无法读取同级日志、隐藏测试和参考答案。修改在上一次测试之后发生时，控制程序会重新测试，不能沿用旧的通过结果。

默认最多 10 次请求（包含重试）、3 次失败反馈后的修复、80 次工具调用，单次测试 30 秒，任务 600 秒。初次写入不计修复。Token 用量未知时按请求输出上限保守预留，不填 0。人民币/美元预算须提供对应价格与日期，请求前预留最坏费用；超时/错误请求标为可能有未知费用。输出被截断时保留 usage 并停止，不执行不完整工具调用。这些控制不等于服务商账单硬限额。

`completed` 只表示当前产物和开发测试通过，独立评估的 `resolved` 单独记录。其他状态包括 `failed_tests`、`limit_reached`、`api_error`、`sandbox_error`、`invalid_task`、`interrupted`。成功退出码 0，未完成 1，参数/配置错误 2，用户中断 130。

## 无 API 的离线演示

```bash
../.venv/bin/swe-assistant demo --case generate
../.venv/bin/swe-assistant demo --case average
../.venv/bin/swe-assistant demo --case search
```

响应脚本在 `examples/*/responses.json`，是预先编写的固定回放，**不具备通用生成能力，不计入正式评估**。文件工具执行和 Docker 测试是真实操作，不伪造测试结果。缺少 Docker 时演示停在 `sandbox_error` 并保留已有产物，不会假装修复成功。

也可通过 `--config configs/mock.toml --script 路径.json` 运行自己的离线响应脚本。脚本中的工具调用使用 `{"id":"唯一ID","name":"工具名","arguments":{...}}`；可用工具为 `list_files`、`read_file`、`write_file`、`apply_patch`、`run_tests`，格式见 `tools.py`。`apply_patch` 使用精确的 `path/old/new`，要求 old 唯一匹配。

## 测试驱动修复、变异测试与消融实验

从 `swe-cli/` 运行。以下示例使用本地 Docker 镜像和离线回放，需要已有的标准清单以及同一镜像下通过的 `validate-data` 记录。

```bash
../.venv/bin/swe-assistant ablate --manifest data/eval_manifest.json --mutants 3
```

默认使用 [二分查找回放](examples/buggy_search/ablation.json)，只运行脚本覆盖的任务。`--replay` 可指定同格式的 JSON，每个任务 ID 下须包含四组响应数组。组间使用相同的任务顺序、模型配置和沙箱镜像，每次运行使用独立工作区。

|模式|交付方式|模型可见测试反馈|结构化反思提示|
|---|---|---|---|
|`baseline`|单次生成完整 JSON|无|无|
|`tools`|多轮工具操作，提交后由控制器测试|无|无|
|`feedback`|多轮工具操作和有限修复|有|无|
|`agent`|多轮工具操作和有限修复|有|有|

- `fix --tdd` 和 `evaluate --tdd` 仅在 `feedback`、`agent` 下启用，生成任务不受影响。新增测试必须在原始实现上实际运行并失败。控制器随后冻结测试，下一轮才允许修改实现。修复后必须在同一组测试中通过原失败用例，且不能跳过用例。`result.json` 中的 `tdd` 保存用例 ID、测试摘要和状态。离线试用 `fix --tdd` 时，可将上方回放里 `bug/binary_search` 的 `agent` 数组单独保存为响应脚本，配合 `--config configs/mock.toml --script <脚本>` 使用。
- `evaluate` 和 `ablate` 的 `--mutants N` 默认为 0，最多每题 20 个。也可对已交付工作区运行 `mutate --manifest data/eval_manifest.json --task-id bug/binary_search --workspace <工作区> --limit 3`。该命令不调用模型。新增的 `test_*.py` 或 `*_test.py` 必须在参考实现上全部通过。评估器对参考实现做单处 AST 修改，分别在独立容器内运行隐藏测试和新增测试。检出率为检出数除以检出与存活数之和。隐藏测试未检出、超时、收集异常、跳过及沙箱错误均排除，无有效样本时记为 `null`。
- 四组实验固定关闭 `--tdd`，避免不同组采用不同修复要求。记录和报告位于 `runs/ablation-<实验编号>/`，包括 `ablation.json` 和 `comparison.md/.json/.csv`。模拟记录只用于验证流程。真实模型消融需显式提供云端配置和 `--online`，会产生 API 费用。原有 `fix` 和 `evaluate` 仍默认使用云端配置。

## 固定数据与正式评估

```bash
../.venv/bin/swe-assistant prepare-data --manifest data/eval_manifest.json
../.venv/bin/swe-assistant validate-data --manifest data/eval_manifest.json
../.venv/bin/swe-assistant evaluate --manifest data/eval_manifest.json --mode baseline --config configs/deepseek.toml
../.venv/bin/swe-assistant evaluate --manifest data/eval_manifest.json --mode agent --config configs/deepseek.toml
../.venv/bin/swe-assistant report --runs-dir runs --output reports/evaluation.md
```

HumanEval 来源于 [OpenAI 官方仓库](https://github.com/openai/human-eval)，固定提交 `b9453e8f1865df0a0057a1383767caa400acfbcf`，MIT 许可；原始 gzip 的 SHA-256 是 `b796127e635a67f93fb35c04f4cb03cf06f38c8072ee7cee8833d7bee06979ef`。下载或本地导入均验证该哈希。固定种子 `20261111`，在按数字 ID 排序的 164 题中抽样 20 题。抽样清单与文件哈希保存在 `data/eval_manifest.plan.json`；准备命令会重新生成实际数据。该成绩只能称为 HumanEval 子集成绩。

离线准备可用 `prepare-data --source-file /path/to/HumanEval.jsonl.gz`。重复准备会验证并保留既有清单，不重新抽题；任务数据或哈希改变会拒绝复用。完整标准答案和隐藏测试写在 `data/private/`，模型只看 `data/tasks/` 中的公开字段。原始数据、私有验收文件默认不加入版本库。

HumanEval 适配器保存完整 prompt，要求模型生成完整 `solution.py`，独立 pytest wrapper 调用官方 `check(entry_point)`。10 个自定义 Bug 覆盖空输入、偶数中位数、0 阶乘、分块尾部、二分边界、稳定去重、参数校验、计数更新、闭区间相接、空白处理。正式任务与 `data/development_tasks.json` 的 5 个开发任务分离。

正式运行前必须 `validate-data`：在同一镜像中验证参考实现通过，自定义初始 Bug 被验收检出，保存验证清单与镜像 ID。缺少验证、数据改变或镜像改变时阻止正式实验。目前本机只能验证仓库自行编写的自定义参考/断言，官方参考的 Docker 验收仍未执行。

baseline 只做一次推理，要求 JSON `{"files":{"solution.py":"...","tests/test_solution.py":"..."}}`，控制程序保存后测试，不将失败结果反馈模型；agent 使用相同公开任务和采样配置，允许工具反馈与有限修复。两种格式和调用预算的差异必须在报告中说明。

每批次先保存预定全部任务及配置、清单哈希，单任务使用新 ID，不覆盖旧结果。独立验收在 Agent 结束后仅做一次，不再反馈。`report` 输出 Markdown/JSON/CSV，保留 API/环境/超时失败及未尝试任务的预定分母，排除模拟成绩，费用未知保持 `unknown`。配对比较要求同模型、任务指纹、数据清单和基础配置；重复实验不会自动选最好结果。

## 课程交付

当前完成范围和剩余事项见 [implementation.md](reports/implementation.md)。[课程报告模板](reports/课程报告模板.md) 和 [PR 草稿](reports/PR草稿.md) 已预备；尚无真实模型成绩、完整真实案例截图或外部提交。学号、姓名、公开仓库归属和课程仓库 URL 待用户提供后填写。

真实截图应在 API/Docker 接入后拍摄终端运行。项目不会生成伪造终端图片，也不会将模拟日志当作真实模型案例。没有创建公开仓库、发 PR 或向他人发送消息。

实现时核对的工具文档：[Typer 安装包](https://typer.tiangolo.com/tutorial/package/)、[pytest 插件控制](https://pytest.org/en/latest/how-to/plugins.html)、[Docker 运行约束](https://docs.docker.com/engine/containers/run/)。
