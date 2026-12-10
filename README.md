# AI 软件开发助手

项目主体与运行说明位于 [swe-cli/README.md](swe-cli/README.md)。实现没有写入 `Main.py`，新增入口为 `swe_cli.py`。

```bash
.venv/bin/python swe_cli.py
```

启动后可选择 `1` 生成代码、`2` 修复项目，也可直接输入开发需求。多行需求用单独一行 `/end` 提交；`/cancel` 返回菜单；`0`、`exit`、`quit` 或 Ctrl+D 退出，Ctrl+C 中断并退出。任务结束后会继续等待下一项输入。

查看帮助、检查环境或运行测试：

```bash
.venv/bin/python swe_cli.py --help
.venv/bin/python swe_cli.py doctor
.venv/bin/python -m pytest swe-cli/tests -q -ra
```

DeepSeek 官方 `deepseek-flash` 已接入并通过真实调用、工具往返及代码/测试文件生成验证。Key 可保存在当前虚拟环境的 `.venv/.swe-assistant/credentials.json`（目录权限 700、文件权限 600），下次自动读取；`DEEPSEEK_API_KEY` 环境变量优先。默认每任务预算 0.20 元。Qwen 仍预留；当前缺少 Docker，生成代码会在测试阶段明确停止并记录原因。

更新或删除虚拟环境中保存的 Key：

```bash
.venv/bin/python swe_cli.py configure-key
.venv/bin/python swe_cli.py configure-key --delete
```

配置命令使用隐藏输入。重建或更换虚拟环境后需重新配置 Key。
