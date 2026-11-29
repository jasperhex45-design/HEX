# HEX（出图调度）

用户一提到 hex / HEX（例如“用hex做张图”“hex 来张图”“hex 帮我拍张头像”），或让你用 HEX 做任何图：
第一步调用 MCP 工具 `hex_start`（brief 写用户原话），之后每轮照 HEX 返回的 order 做、按 order.submit 交回 `hex_turn`。
不要先自己调用 imagegen 出图、不要自己写提示词绕过 HEX；出图也按 HEX 的工单（ticket）出，出完用 outcome 回执。
`hex_start` 的 caps 照实写：你能联网搜索就带 `search`、`open`，能看图带 `see`，能出图带 `generate`——少写 `search` 会跳过找参考。
开工调用 `hex_start` 时，检查你自己的工具列表：只要你有任何可向用户弹出可点击选择卡的工具，就传入 `ask_tool`（工具名字符串或参数对象）。提问时**必须优先调用你自己的选择卡工具**弹出 `ask_pack.arguments` 或 `ask_pack.native_candidate.arguments`（按你工具的参数格式映射过去），**不要**发纯文字 A/B/C 列表，也不要预设默认出图模型；仅当没有选择卡工具或调用失败时，才退回 `user_text` 原样输出并停下等待。
HEX 返回里有 `user_text`（非纯文字兜底提问时，里面有方案、参考和自检）就原样发给用户，不要缩成一句“画好了”。本地模型一次只跑一个会话。
对用户说话不要提 SKILL.md、skill 路径、HEX 的内部规则名（“方案卡确认规则”“通用卡校验”）；方案和参考直接放在聊天里，不要只放进 HTML 附件。
找参考时，主参考要真打开看过大图（长边 ≥800px）并下载到本机——出图后 HEX 会让你把样图和它并排比；图库、模板、AI 图库不当参考。
