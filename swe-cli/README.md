# AI 软件开发助手 · 桌面工作台与命令行

[课程报告](reports/SX2616069-朱玉杰-05-Software-Engineering.md) · [离线交互 Demo](reports/demo.html) · [截图与复核记录](reports/cases/README.md) · [历史评估](reports/evaluation.md) · [实施记录](reports/implementation.md)

## 从需求到独立验收

```mermaid
flowchart LR
    U[需求或项目副本] --> A[Agent 控制器]
    A <-->|请求与工具调用| M[DeepSeek / Qwen / 离线脚本]
    A --> F[受限文件工具]
    F --> W[独立工作区]
    W --> D[断网 Docker 开发测试]
    D -->|失败反馈与有限修复| A
    W -->|模型结束后仅提取实现| E[独立验收容器]
    H[隐藏测试] --> E
    E --> R[记录与实验工作台]
    D --> R
    W -->|新增测试| V[参考实现变异测试]
    V --> R
```

在支持反馈的修复组中，可启用 `--tdd`。新增用例必须在未修改的原实现中运行失败，再冻结测试并允许下一轮修改实现。独立验收结果和参考实现始终由评估器保管。

```mermaid
flowchart TD
    S[公开任务与文件索引] --> T[编写新增测试]
    T --> X{新增用例在原实现上失败}
    X -->|尚未复现| T
    X -->|记录失败 ID 与测试摘要| C[冻结测试]
    C --> P[修改实现]
    P --> G{相同用例和全套开发测试通过}
    G -->|预算内继续| P
    G -->|通过| B[交付补丁与日志]
    G -->|超出限制| L[停止并记录原因]
    B -->|批量评估| I[一次独立验收]
```

## 快速运行

1. 直接打开 [reports/demo.html](reports/demo.html) 的本地副本。内置 68 条历史记录，查看与筛选不需要 Python、Docker 或 API 密钥。
2. 在代码仓库根目录 `LLM_software/` 准备运行环境。现有虚拟环境如果还没有 PyWebView，请跳过创建环境的步骤并安装更新后的依赖。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r swe-cli/requirements.lock
.venv/bin/python -m pip install --no-build-isolation --no-deps -e ./swe-cli
.venv/bin/python swe_cli.py --help
.venv/bin/python -m pytest swe-cli/tests -q -ra -m "not api and not docker"
```

`pyproject.toml` 声明 Python 3.11–3.14。锁文件在 macOS arm64、Python 3.14.10 环境验证。`swe_cli.py` 直接使用本地源码，安装后也可通过 `swe-assistant` 运行。安装依赖及首次构建镜像可能需要网络。

依赖就绪后直接运行根目录的 `swe_cli.py`，无参数时即进入桌面工作台。使用命令行复现时，可以启动 Docker 后执行以下步骤。已有本地镜像时可跳过构建。

```bash
docker build -t swe-assistant-sandbox:local -f swe-cli/docker/Dockerfile swe-cli
.venv/bin/python -m pytest swe-cli/tests -q -ra -m "not api"
.venv/bin/python swe_cli.py demo --case tdd
.venv/bin/python swe_cli.py view --runs-dir swe-cli/runs --export swe-cli/runs/local-view.html
```

`demo --case tdd` 使用固定脚本在项目副本上执行新增回归测试、修复和重测。预期最终状态为 `completed`、回归状态为 `verified`。普通的 `demo` 不做独立验收。使用 Colima 时，先确认 `docker context show` 指向正在运行的实例，或在当前终端设置 `export DOCKER_CONTEXT=colima`。

## macOS 应用版

在 Finder 中双击 `swe-cli/dist/AI 软件开发助手.app`。本机构建适用于 Apple Silicon 和 macOS 26.0 及以上，已包含 Python、PyWebView、界面、模型配置、离线示例和沙箱构建文件。可移动整个应用包。启动时直接显示工作台，不需要终端或项目虚拟环境。

1. 在「环境管理」查看 Docker 状态。运行任务需要本机已有 Docker CLI 和 Colima 或 Docker Desktop。需要时点击「启动 Docker」或「构建镜像」。
2. 在「离线示例」选择二分查找测试驱动修复，点击「运行离线示例」。不需要密钥。示例在本机 Docker 中先复现错误，修复后再次测试。
3. 在「历史记录」打开结果。退出应用后再次启动可继续查看。应用版与源码版独立保存数据，不会自动导入已有密钥、偏好、任务或评测数据。

应用数据位于 `~/Library/Application Support/SWEAssistant/`，可在 Finder 中按 ⇧⌘G 前往。运行目录是其中的 `runs/`，沙箱临时目录为 `sandbox/`，偏好和凭证保存在 `.swe-assistant/`。应用包仅做本地临时签名，未使用 Apple Developer ID 签名或公证。

### 重新构建

构建产物由 Git 忽略。已按上文准备好源码环境后，在 macOS 上从项目根目录执行以下命令。打包工具仅供构建使用。

```bash
cd swe-cli
../.venv/bin/python -m pip install -r requirements-macos-build.txt
../.venv/bin/python -m PyInstaller scripts/macos.spec
codesign --verify --deep --strict "dist/AI 软件开发助手.app"
../.venv/bin/python -m pytest tests/test_macos_app.py -q
```

若同名应用已存在，构建会停止以保留原文件。可在 PyInstaller 命令中加入 `--distpath dist/new` 指向新的输出目录，并相应调整签名检查路径。自动化测试默认检查 `dist/` 下的应用。目标架构和系统版本取决于构建时的 Python 及其依赖。

## 桌面工作台

在 PyCharm 中选择仓库的 `.venv/bin/python` 解释器，点击运行 [swe_cli.py](../swe_cli.py)，无需参数。安装后也可以直接运行 `swe-assistant`。独立窗口在本地加载界面，通过 PyWebView 与 Python 交互，不启动 HTTP 服务。可用 `desktop --runs-dir <目录>` 指定运行记录位置。

### 环境管理

窗口加载后异步检查 Docker 和测试镜像。未就绪时仍能编辑任务、查看记录和调整设置。

* 已安装 Colima 时，桌面端使用默认实例和 `colima` 上下文，不改变终端选中的 Docker 上下文。点击「启动 Docker」后会自动检测就绪状态。其他环境使用 Docker Desktop 的管理命令。
* 镜像缺失时点击「构建镜像」，确认后才执行。构建上下文仅包含 `docker/Dockerfile` 与 `docker/requirements.txt`，首次构建可能需要联网下载依赖。
* 结束当前任务后才能停止 Docker。停止前请确认同一实例上的其他容器可以被中断。关闭工作台会保留 Docker 当前状态。

### 模型设置

选择 DeepSeek 或 Qwen。环境变量优先，已保存的 Key 不会回显。源码版将 `.swe-assistant/credentials.json` 放在虚拟环境中，应用版放在上述应用数据目录中。在 macOS 上文件以 600 权限保存明文，目录权限为 700。可替换或删除当前提供商的本地 Key。若使用环境变量，请在启动前配置。

「保存限额并设为默认模型」会按提供商记录预算、最大调用次数和最大修复次数。偏好位于同一目录的 `desktop-settings.json`，仅用于桌面任务，不改动项目 TOML 或批量实验参数。点击「在线测试连接」并确认后才发送一次最多 16 个输出 Token 的请求，可能计费。密钥的「已保存」状态只表示本地已配置。

### 创建与查看任务

|选择|输入和操作|
|---|---|
|生成代码|输入多行需求，可选填入口函数名，再选择 DeepSeek 或 Qwen|
|修复项目|输入需求和错误信息，选取文件或整个项目文件夹，核对清单。可勾选测试驱动修复|
|离线示例|从四个固定示例中选择。推荐用二分查找测试驱动修复体验先失败再通过的过程，不需要密钥|

启动、查看记录和检测 Docker 均不请求模型。云端运行需要配置密钥，并逐次勾选发送与计费确认。工作台会在执行前检查沙箱，检查失败时不调用模型。页面显示任务预算，最终费用以提供商账单为准。离线示例使用固定脚本，不能回答自定义需求。所有任务的开发测试都需要 Docker。

修复任务在副本中执行。导入支持 UTF-8 的 `.py`、`.md`、`.txt`、`.json`，至少一个 Python 文件，最多 100 个文件，单个 128 KB、合计 2 MB。选择文件夹可保留子目录。请先检查所选文件和报错中是否有密钥、隐私或其他敏感数据。

### 查看 Agent 执行过程

每次只运行一个任务。右侧按顺序显示模型请求、文件操作、开发测试、失败原因和修复轮次。有结构化诊断时会列出现象、根因和修复假设。任务结束后可在「执行过程」回看。点击「停止任务」会等待当前请求或测试结束，保留已有日志和产物。

模型返回后更新累计输入和输出 Token、估算费用。用量缺失时显示「—」或「未知」，离线回放免费。停止前已发出的云端请求仍可能计费。「测试记录」显示各轮开发测试通过率和回归验证状态，无用例时不计算通过率。这些结果与正式批次的独立验收分开。

### 管理结果与历史任务

- 「文件预览」支持多级目录和 Python 高亮，可复制或下载当前文件。「代码变更」按文件左右对比原始快照和最终项目，红色标记移除的行，绿色标记新增的行。大文件会并排显示全文。点击「展开查看」可加宽结果区。
- 「统一补丁」可查看或下载补丁。超过 64,000 个字符时仅预览，请在本机运行目录取完整的 `changes.patch`。
- 「导出 ZIP」仅打包 `workspace/` 中的项目文件，保留子目录和开发测试，排除运行日志、初始快照及评估数据。桌面端会提示选择新文件名。「打开目录」可在系统文件管理器查看 `swe-cli/runs/<run_id>/`，其中还有 `initial.json`、`result.json` 和 `events.jsonl`。
- 「复用需求」把需求和可用的原始输入载入可编辑草稿，不会提交。即使复用离线示例，编辑后的自定义任务也需要选择云端模型并确认费用。
- 「重新运行」为内置示例启动相同的免费回放。云端 Agent 任务使用原提供商和当前限额，每次都要重新确认。修复从原始项目副本开始，快照缺失或不可用时需重新选择文件。新运行有独立编号，保留旧结果。

「最近的单次任务」列出最近 12 个单次运行。「历史记录」可搜索本目录下的全部单次任务。「查看完整轨迹」打开该任务的详情，「实验分析」按批次或单次运行筛选。

## 浏览器模式

保留 `.venv/bin/python swe_cli.py web`，仅监听 `127.0.0.1`，优先使用 8766 端口。刷新网页会显示当前任务，关闭页面不会自动停止任务。在启动终端按 Ctrl+C 可停止服务。网页仅提供环境检测，密钥修改和容器启停仅在桌面窗口中提供。以下命令固定端口并关闭自动打开浏览器的功能。

```bash
.venv/bin/python swe_cli.py web --no-open --port 8877 --runs-dir swe-cli/runs
```

## 终端交互式输入

需要保留原来的数字菜单时，使用显式子命令 `interactive`。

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

## 模型配置与切换

[模型适配器](src/swe_assistant/providers.py) 支持两个提供商。下表的预算与单价来自项目配置快照。费用按返回的 usage 估算，未知用量保留未知，账单以服务商为准。

|配置|模型|凭证环境变量|单任务预算|验证范围|
|---|---|---|---:|---|
|[deepseek.toml](configs/deepseek.toml)|deepseek-flash|DEEPSEEK_API_KEY|0.20 元|历史云端 68 条批次记录|
|[qwen-coder.toml](configs/qwen-coder.toml)|qwen3-coder-plus|DASHSCOPE_API_KEY|0.50 元|已接入适配器并有离线测试，缺正式成绩|
|[mock.toml](configs/mock.toml)|固定响应回放|无|无|离线流程演示|

以下命令在仓库根目录运行。`doctor` 检查适配器、凭证存在性和 Docker。显式传入 `doctor --online`、提交交互需求或运行云端生成、修复和评估时才可能产生服务费用。

```bash
.venv/bin/python swe_cli.py doctor
.venv/bin/python swe_cli.py configure-key
.venv/bin/python swe_cli.py configure-key --config swe-cli/configs/qwen-coder.toml
.venv/bin/python swe_cli.py doctor --config swe-cli/configs/qwen-coder.toml
.venv/bin/python swe_cli.py interactive --config swe-cli/configs/qwen-coder.toml
```

环境变量优先。`configure-key` 隐藏输入，将明文密钥保存到解释器 `sys.prefix` 下的 `.swe-assistant/credentials.json`，目录和文件权限分别为 700、600。用相同配置再次执行可更新，附加 `--delete` 可删除该提供商保存的密钥。程序不会自动加载 `.env`。更换环境后需重新配置。发送真实项目之前应移除敏感信息，分享补丁及导出面板前应核对其中的任务文本和代码。

## Docker 验证范围

[Dockerfile](docker/Dockerfile) 使用 `python:3.14-slim`，依赖在 [docker/requirements.txt](docker/requirements.txt)。默认标签会滚动更新，构建时可用 `--build-arg PYTHON_IMAGE=...` 固定基底。2026 年 12 月的本地镜像为 arm64，容器内 Python 3.14.11、pytest 9.2.0。镜像 ID 见[复核记录](reports/cases/verification.json)。

每次测试使用只读挂载、独立临时目录、非 root 用户、无网络、1 核 CPU、256 MiB 内存和 64 个进程的限制。只运行本地镜像，沙箱不可用时记录错误。独立验收仅复制 Python 实现，隐藏测试单独只读挂载。禁用额外 pytest 插件与配置。零测试、全部跳过和超时均不算通过。这些限制适用于小型课程任务，无法排除刻意干扰评分器的行为。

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
../.venv/bin/swe-assistant demo --case tdd
```

前三个示例读取 `examples/*/responses.json`，`tdd` 复用 `examples/buggy_search/ablation.json` 中的 Agent 轨迹，是预先编写的固定回放，**不具备通用生成能力，不计入正式评估**。文件工具执行和 Docker 测试是真实操作，不伪造测试结果。缺少 Docker 时演示停在 `sandbox_error` 并保留已有产物，不会假装修复成功。

也可通过 `--config configs/mock.toml --script 路径.json` 运行自己的离线响应脚本。脚本中的工具调用使用 `{"id":"唯一ID","name":"工具名","arguments":{...}}`；可用工具为 `list_files`、`read_file`、`write_file`、`apply_patch`、`search_files`、`check_syntax`、`run_tests`，格式见 [tools.py](src/swe_assistant/tools.py)。`apply_patch` 使用精确的 `path/old/new`，要求 old 唯一匹配。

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

以下命令从 `swe-cli/` 运行。标准集有 20 道 HumanEval 和 10 道单文件修复题，多文件集有 4 道跨模块修复题。`extended` 将两套数据合并成同一份 34 题清单，统计时请勿再与另外两套重复累加。

```bash
../.venv/bin/swe-assistant prepare-data --suite standard
../.venv/bin/swe-assistant prepare-data --suite multifile
../.venv/bin/swe-assistant prepare-data --suite extended
../.venv/bin/swe-assistant validate-data --manifest data/eval_manifest.json
../.venv/bin/swe-assistant validate-data --manifest data/multifile_manifest.json
../.venv/bin/swe-assistant validate-data --manifest data/extended_manifest.json
```

HumanEval 来源于 [OpenAI 官方仓库](https://github.com/openai/human-eval)，固定提交 `b9453e8f1865df0a0057a1383767caa400acfbcf`，MIT 许可；原始 gzip 的 SHA-256 是 `b796127e635a67f93fb35c04f4cb03cf06f38c8072ee7cee8833d7bee06979ef`。下载或本地导入均验证该哈希。固定种子 `20261111`，在按数字 ID 排序的 164 题中抽样 20 题。抽样清单与文件哈希保存在 `data/eval_manifest.plan.json`；准备命令会重新生成实际数据。该成绩只能称为 HumanEval 子集成绩。

离线准备可用 `prepare-data --source-file /path/to/HumanEval.jsonl.gz`。重复准备会验证并保留既有清单，不重新抽题；任务数据或哈希改变会拒绝复用。完整标准答案和隐藏测试写在 `data/private/`，模型只看 `data/tasks/` 中的公开字段。原始数据、私有验收文件默认不加入版本库。

HumanEval 适配器保存完整 prompt，要求模型生成完整 `solution.py`，独立 pytest wrapper 调用官方 `check(entry_point)`。10 个自定义 Bug 覆盖空输入、偶数中位数、0 阶乘、分块尾部、二分边界、稳定去重、参数校验、计数更新、闭区间相接、空白处理。正式任务与 `data/development_tasks.json` 的 5 个开发任务分离。

`validate-data` 会写入该清单旁的验证记录。每次验证要求参考实现通过，自定义初始缺陷被隐藏测试检出。相同内容和镜像 ID 的有效验证记录可以复用。变更清单、模型或提示词后应新建实验编号，避免混用历史批次。

下面是**会产生模型费用**的正式实验示例。开始前先用开发集校准预算。为每次重复实验设置新的 `--experiment-id`，同一对照内使用相同编号和模型配置。

```bash
../.venv/bin/swe-assistant run-dev --config configs/qwen-coder.toml --limit 1
../.venv/bin/swe-assistant evaluate --manifest data/extended_manifest.json --config configs/qwen-coder.toml --mode baseline --experiment-id qwen-r1
../.venv/bin/swe-assistant evaluate --manifest data/extended_manifest.json --config configs/qwen-coder.toml --mode agent --experiment-id qwen-r1
```

可用 `--mode tools` 或 `--mode feedback` 单独运行中间组。四组统一运行用 `ablate --online --config configs/qwen-coder.toml --manifest data/extended_manifest.json`。单批 `evaluate` 在中断后可用原参数附加 `--resume <完整批次ID>` 继续。请保留未验收产物及其指纹。

## 工作台与实验报告

```bash
../.venv/bin/swe-assistant view --runs-dir runs --batches-only
../.venv/bin/swe-assistant view --runs-dir runs --batches-only --export runs/overview.html
../.venv/bin/swe-assistant report --runs-dir runs --output runs/summary.md
```

只读 `view` 服务默认使用 `127.0.0.1:8765`。按模型、批次、任务类型、模式和关键字筛选，查看开发测试失败与反思过程，点击文件名切换并排差异。点击「查看案例」打开详情，「导出此案例」下载只含该运行的 HTML。命令行等价方式为 `view --run-id <完整运行编号> --export runs/one.html`。`--batch-id` 可多次指定。报告另存同名 JSON 和 CSV。

- 未按任务类型或关键字筛选时，批次通过率采用预定任务数作分母。按任务筛选后仅统计匹配到的运行。模拟回放单独展示，不计入真实模型成绩。
- [课程报告](reports/SX2616069-朱玉杰-05-Software-Engineering.md) 使用 [2026-12-18 历史评测](reports/evaluation.md)。34 个配对任务中，旧版 Baseline 独立验收通过 30 个，Agent 通过 34 个，四个差额均为格式拒绝。两组在自定义修复题上均通过 14 个。迭代 5 至 7 尚未重跑等规模云端实验。
- Git 忽略原始 `runs/`。新克隆可直接打开 [demo.html](reports/demo.html) 查看历史结果或使用 `demo --case tdd` 产生自己的本地记录。`reports/dashboard.html` 为旧版快照。[案例索引](reports/cases/README.md) 列出了截图、批次和本地复测证据。
