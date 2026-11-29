# a9-dev18 改动说明

## 目的

用户反馈：在 WorkBuddy 里试用 HEX 时，模型选择问题只发了文字列表，没有自动弹出可点击的选择框。
原因是 `hex_start --host workbuddy` 没被 HEX 认出，落到 `generic` 档案，按纯文字提问。

## 改动

- `hexagent/hosts.py`：新增 `workbuddy` 宿主档案，`mode: native`，核对过的工具是 WorkBuddy 内置 `AskUserQuestion`。
  - 工具参数上限按当前工具定义：最多 4 问、每题 2–4 项、header ≤ 12 字、单选、自动提供“其他”自由输入。
  - 别名：`workbuddy` / `work buddy` / `work-buddy` / `wb`。
  - `verified: schema`（已看到工具参数定义；没有做多版本真机实测）。
  - 效果：提交 `ask` 后，`ask_pack.mode = native`，`ask_pack.arguments` 可直接交给 `AskUserQuestion`；模型问题只要带 2–4 个选项就会成为卡片。
- `pyproject.toml` / `README.md`：版本升到 `1.0.0a9.dev18`，便于本机同步脚本识别为最新。

## 验证

1. 从新源码目录运行 `python -m hexagent --version` 应为 `1.0.0a9.dev18`。
2. `hex_start --host workbuddy` 返回的 `host_profile.key` 应为 `workbuddy`、`ask_mode` 应为 `native`、`native_tool` 为 `AskUserQuestion`。
3. 提交含模型选项的 `ask` 后，`ask_pack.arguments.questions` 应包含“这次准备给哪个模型使用？”且选项为可点击卡的 `label/description` 结构。

## 边界

- 这次只做宿主档案与版本；没有改 HEX 的工单、确认门槛或出图规则。
- 宿主必须真的提供 `AskUserQuestion` 工具；调用失败时仍按 HEX 原有规则回退到 `fallback_text`。
