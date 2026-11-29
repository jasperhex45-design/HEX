# HEX 多端一键接入速查（Antigravity / Claude / Codex / WorkBuddy / 豆包）

安装好 Python 包（`pip install .`）后，直接运行一行命令即可自动配置全部 5 端（修改已有配置前会自动备份 `.hex-bak`，保留你原有的其他 MCP 服务）：

```bash
# 先预览会写入哪些路径（不修改文件）
hexagent install all --dry-run

# 一键安装全部 5 端（也可只装单端：antigravity / claude / codex / workbuddy / doubao）
hexagent install all

# 检查安装状态、本机口味记忆、经验库与会话记录统计
hexagent doctor
```

## 豆包接入补充
- **豆包 App / 网页版（纯聊天）**：运行 `hexagent install doubao` 后，将生成的 `~/.hexagent/exports/doubao-hex-prompt.md` 内容复制进系统提示词即可。
- **豆包桌面端 / Coze（HTTP MCP）**：运行 `python tools/mcp_http_bridge.py --port 8765` 启动本地 Streamable HTTP MCP 桥接服务后填入 `http://127.0.0.1:8765/mcp`。
