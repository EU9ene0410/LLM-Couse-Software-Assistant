# 实施与验收记录

## 迭代 7 · 2026-12-24

[课程报告](SX2616069-朱玉杰-05-Software-Engineering.md) · [交互 Demo](demo.html) · [案例截图和复核协议](cases/README.md)

|里程碑|当前证据|
|---|---|
|迭代 3 至 4|Docker 镜像及两套数据已验证。DeepSeek-Flash 的 4 个历史批次有 [68 条正式记录](evaluation.json)。Qwen3-Coder 已实现适配，暂无正式成绩。|
|迭代 5 至 6|加入初始测试保护、实现变更核验、续评与上下文管理，再引入测试驱动修复、变异测试和四组消融。历史模型成绩未据此重算。|
|迭代 7|工作台支持运行索引、组合筛选、成本和失败图表、文件差异与案例导出。新增无需密钥的 `demo --case tdd`。|

本轮使用 macOS arm64、Python 3.14.10、pytest 9.2.0 与本地 Docker 镜像。从 `swe-cli/` 执行 `../.venv/bin/python -m pytest -q -ra -m "not api"`，186 项通过，排除 1 项真实 API 测试。离线 TDD 演示在原实现上通过 1/3，修复后通过 3/3，新增失败用例通过验证。

在独立临时目录构建 wheel 并从解包版本运行 `view`，确认模板与回放资源已打包。在 Chrome 中检查桌面和 390 像素移动布局、筛选与清空、文件切换、案例跳转和单例下载。对三个历史案例在容器内复测，详见[原始复核数据](cases/verification.json)。本次没有调用云端模型。

## 早期验收归档 · 2026-11-11

以下内容保留初版开发条件和当时的限制。涉及 Docker、Qwen 与正式评估的旧状态仅描述该日期。

日期：2026-11-11（Asia/Shanghai）。范围：按任务大纲实现本地项目；后续根据用户授权接入 DeepSeek 官方 `deepseek-flash`。本地实现及小规模真实接入验证已完成，正式基准实验和课程最终交付尚未完成。

### 环境

- 使用仓库内已有的 `.venv/bin/python`。
- 实际版本：Python 3.14.10，macOS arm64；该环境由 Homebrew Python 3.14.10 创建，没有降级。
- 系统 `/usr/bin/python3` 为 3.9.6，项目未用它安装、运行或测试。
- 没有读取到 VS Code 的解释器配置，不能独立确认编辑器当前选择；建议在编辑器中选择上述 `.venv/bin/python`。
- Typer 0.29.1、pytest 9.2.0 等实际安装依赖已固定在 `requirements.lock`；`pip check` 未发现依赖冲突。
- Docker 未安装。镜像标签、架构和容器版本尚未实测；无宿主机执行未知生成代码的回退路径。
- 新建入口：根目录 `swe_cli.py`。本项目没有向用户原有 `Main.py` 写入实现。

### 需求对应

|大纲要求|实现位置|当前状态|
|---|---|---|
|可安装 CLI、配置、doctor|`pyproject.toml`、`cli.py`、`config.py`|已实现；原环境及干净 wheel 安装验证|
|持续交互输入、默认菜单与退出|`interactive.py`、`cli.py`|已实现；支持多行、连续任务、路径重输、取消及中断退出|
|虚拟环境内保存及自动读取 Key|`credentials.py`、`configure-key`|按后续用户要求实现；文件 600、目录 700，环境变量优先，凭证不进入任务或安装包|
|DeepSeek / Qwen 统一接口|`models.py`、`providers.py`、`configs/`|DeepSeek 已接入并真实验证；Qwen 保留接口|
|生成、修复与原项目副本|`agent.py`、`tools.py`、`cli.py`|已实现；离线替身覆盖|
|文件读写、列表、精确补丁|`tools.py`|路径边界、符号链接、配额、非法参数测试通过|
|测试反馈、有限修复、终止|`agent.py`|完整离线序列及调用/工具/修复/Token/预算/时间限制覆盖|
|中断与 API 异常|`agent.py`、`models.py`|可控错误、有限重试及中断保留记录覆盖；真实网络错误待接入验证|
|Docker 测试、超时、资源隔离|`sandbox.py`、`docker/`|实现及命令契约测试通过；真实 Docker 集成未执行|
|固定 20+10 任务及 5 个开发任务|`datasets.py`、`bug_tasks.py`、`data/`|真实官方数据已准备，固定 seed、提交及原始/逐文件哈希|
|参考通过、初始 Bug 被检测|`validate-data`|10 组仓库自编参考/断言可信测试通过；全量 Docker 验证待执行|
|HumanEval check(candidate) 适配|`datasets.py`、`evaluator.py`|已实现；官方参考的容器兼容性待验证|
|隐藏验收、答案隔离|`evaluator.py`、`datasets.py`|独立工作区、只读挂载、无模型反馈；隔离边界单元测试通过|
|一次生成 vs Agent 批量评估|`evaluator.py`、`cli.py`|已实现；模拟批次验证不丢任务、不复用旧运行；正式评估锁定为待接入|
|JSONL、结果、差异、CSV/JSON/Markdown 汇总|`reporting.py`|已实现；保留基础设施失败、未知用量、计划分母，模拟成绩不计正式成绩|
|至少三个真实案例与截图|`examples/`、`reports/cases/`|三个输入与离线脚本已准备；真实模型案例和截图未完成|
|课程报告、公开仓库及 PR|`课程报告模板.md`、`PR草稿.md`|模板已准备；个人信息、正式成绩、截图、发布提交待补|

### 实际验证

项目自身的完整离线检查（补齐凭证持久化后）：**107 项通过，5 项明确跳过**。最新输出见 [credential-tests.txt](credential-tests.txt)，此前 API、交互和首版历史验证分别见 [api-verification.txt](api-verification.txt)、[interactive-verification.txt](interactive-verification.txt)、[verification.txt](verification.txt)。

通过项包括：读取→初次修改→测试失败→诊断修复→通过的模拟序列、工具 ID 对应、未知工具/非法参数/越界路径、补丁歧义、符号链接、插件注入、文件与输出限制、陈旧测试失效、调用与修复次数、预算前置预留、重试、任务截止时间、中断日志、隐藏数据不进入模型消息、基线仅一次推理、批次保留失败、唯一运行 ID、清单哈希及抽样一致性、报告分母及模拟剔除。

Docker 命令契约检查使用进程替身，检查网络/用户/资源/只读挂载、隐藏验收仅复制代码、输出上限和清理命令；这不等于真实容器通过。

跳过项：

1. Docker 内通过样例。
2. Docker 内失败样例。
3. Docker 内超时样例。
4. Docker 内零测试样例。
5. pytest 中的真实 API 检查（需显式启用以避免普通测试产生费用；本次已另行执行真实在线及工具往返验证）。

已创建独立的全新 Python 3.14.10 虚拟环境，安装锁定依赖及构建的 wheel，在项目目录外验证帮助、随包配置/示例及缺少 Docker 时的明确失败。记录见 [packaging-verification.json](packaging-verification.json)。

实际执行 `demo --case average`：固定响应成功调用列表/读取工具，触发测试时因 Docker 缺失返回 `sandbox_error`，没有宣称修复成功。记录为 `runs/d10ac3155eab441a982e83a9cdf02f98/`，该目录默认被版本控制忽略。汇总见 [evaluation.md](evaluation.md)，仅有离线模拟，不含正式模型成绩。

原始 HumanEval 来源为官方仓库固定提交；20 题清单为：10、18、28、29、36、40、46、64、68、69、73、80、88、92、113、117、121、122、149、156。使用固定种子 20261111，未按运行结果筛题。完整来源及哈希见 [清单](../data/eval_manifest.plan.json)，MIT 许可见 [许可证](../data/HumanEval-MIT.txt)。

### 后续真实验收与交付

1. DeepSeek 适配器已启用 `ready=True`、`backend_kind="live"`；真实对话、工具历史、usage 和缓存已验证。服务端权重版本无法固定，最终账单尚未核对，Qwen 待接入。
2. 安装/启动 Docker，构建镜像，运行 4 项容器集成检查，确认实际 Python/架构并记录镜像摘要。
3. `validate-data` 全量验证参考实现和初始 Bug；通过后才能进行正式 `evaluate`。
4. 在独立开发任务上测量费用并冻结配置，再运行 DeepSeek baseline/agent；如教师未豁免，补做代码专用模型同组实验。
5. 记录真实截图、案例、用量和账单核对，补全学号、姓名、仓库链接及报告命名。
6. 在后续用户授权范围内发布独立仓库和提交课程 PR。本次未执行外部发布或向他人发送消息。

以上缺项均有明确外部前提，未用模拟成绩、假日志或假截图替代。

### 交互模式补充验收

无参数启动、显式 `interactive`、已安装命令及 `python -m swe_assistant` 均支持持续输入。数字菜单选择生成/修复，也支持在菜单直接输入需求；`/end` 提交多行需求，`/cancel` 返回菜单，`0`（仅菜单）/`exit`/`quit`/Ctrl+D 正常退出，Ctrl+C 中断并以 130 退出。

新增 23 项交互相关检查，覆盖连续任务、源项目副本、多行输入、非法选项与路径、空需求、取消、EOF 不自动提交、输入中断、任务中断保留记录、预留 API 和缺少 Docker 时的会话恢复，以及原单次子命令的退出码兼容性。

真实终端中连续提交了生成和修复两个任务，均明确记录为预留 API 的 `api_error`，返回菜单后输入 `0` 退出。日志位于 `runs/interactive-input-check/`，终端输出摘录见 [interactive-terminal.txt](interactive-terminal.txt)。另实际按 Ctrl+C 验证退出码 130。以上检查没有发送 API 请求，没有宣称真实生成/修复已成功。

### DeepSeek 接入补充验收

前一节是接入前的历史交互记录。本次使用用户授权的 Key 在进程内存中连接官方 `deepseek-flash`，Key 未写入源码、配置、日志或报告。环境变量缺失时，交互入口可隐藏输入，仅当前进程有效。

- 一次 `doctor --online` 成功返回 `OK`：输入 8 Token、输出 1 Token。记录见 [deepseek-online-check.json](deepseek-online-check.json)。API 成功与 Docker 缺失分别报告；总体健康退出码仍为 1。
- 两次真实请求验证 `assistant.tool_calls` 与 `tool.tool_call_id` 的往返匹配，无生成代码执行。
- 两次真实 Agent 请求创建 `solution.py` 和 `tests/test_solution.py` 并请求运行开发测试，因 Docker 未安装停止为 `sandbox_error`。产物在 `runs/api-integration/cbd481e8d3a24a84b6f456b9bf656627/workspace/`。
- 5 次请求按配置高峰价估算总计 **0.00616208 元**。预算控制是请求前保守预留，实际空闲时段费用可能更低，未核对最终账单。
- 默认任务预算 0.20 元；本次生成验证限 0.10 元、最多 4 次请求、不重试，实际使用 2 次。未执行正式批量评估，也未在宿主机执行生成代码。

工具往返、实际响应模型名、usage、配置和产物记录见 [deepseek-integration.json](deepseek-integration.json)；价格快照见 [pricing-snapshot.json](pricing-snapshot.json)。新增检查覆盖 HTTPS/重定向、状态码分类、响应/工具参数解析、缓存费用、人民币预留、截断输出和隐藏凭证输入。普通 pytest 默认禁止真实网络请求。

### 虚拟环境凭证持久化

根据用户后续明确要求，将已提供的 Key 保存到当前解释器的 `.venv/.swe-assistant/credentials.json`。这是权限受限的本地明文文件：文件 600、目录 700；不保存到源码、日志、报告或安装包。先前 API 验证时仅用内存的记录仍保留为历史事实。

读取顺序为环境变量、当前虚拟环境的密钥文件、交互隐藏输入。`configure-key` 可更新，`configure-key --delete` 可删除；重建/更换虚拟环境后需重新配置。符号链接、不安全权限、无效存储被拒绝；加载后加入进程环境，沿用日志脱敏。修复项目导入会跳过虚拟环境和私有密钥目录，禁止把它们直接作为输入项目。

已验证在没有显式 Key 环境变量的新进程中直接启动，无需再输入凭证；离线 doctor 确认 `credential_present=true`、`online_request_sent=false`。本次保存与检查未产生额外 API 请求。元信息见 [credential-verification.json](credential-verification.json)，不包含密钥值。
