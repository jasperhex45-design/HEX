# HEX（hexagent 1.0.0a9.dev23）

**跨模型通用的视觉创作编排与审美记忆插件（MCP Plugin & CLI）。**

HEX 不内置大模型、不单独收费、不联网，也不直接调用生图接口，而是通过 **MCP 协议**挂载在你现有的大模型客户端上（支持 **Antigravity、Claude、Codex、WorkBuddy、豆包、DeepSeek Harness（dsh）** 等），把大模型变成懂构图、重参考、会记口味、能自我迭代的视觉创作搭档。

### 为什么用 HEX
- **先问清路线，不绑死本地**：开场先确认「这次用什么模型生图，还是直接给你提示词」，支持本机生图工具、外部生图模型（Nano Banana 2.1 / Midjourney / Seedream / FLOW / GPT Image 等）和纯提示词交付。
- **智能导演构图组合器**：不再抛零碎参数问卷，而是实时把机位透视、景别、光型、造型与色彩做无冲突配对，给出 3–4 套可直接点选的导演级组合，同时守住物理防反锚点。
- **真图参考把关与诚实边界**：按 4 项结构标准（0.5 秒钩子 / 真实光源与暗部 / 破除居中站桩 / 对齐本题目标）筛选真实参考图，拒绝商业图库、糊缩略图和拼接假链接；没拿到真图会如实说明，绝不拿网页文字冒充看图分析。
- **跨模型长期记忆与自我迭代**：开箱默认内置作者整理的通用视觉审美机制，首轮会向新用户明确说明；你可以随时在对话里发自己的参考图、审美库或偏好，HEX 会把你的偏好（`taste.json`）、风格卡（`styles.json`）、失败教训（`lessons.json`）和灵感池（`discovery.json`）沉淀在你自己的本地目录里，逐步迭代成专属于你的审美体系；并配套 `hexagent compile`（确定性模型提示词编译）、`hexagent index-library`（本地图库离线视觉索引）与 `hexagent evolve --markdown`（只读离线体检与进化候选）。

> **开源许可**：源码公开，采用 **PolyForm Noncommercial License 1.0.0**（个人与非商用免费，**不可商用**，商用需授权，见 [LICENSE](LICENSE)）。

### 致谢与借鉴（Acknowledgments）
HEX 的视觉文法、构图库与交互设计吸收并致谢以下优秀开源项目与研究工作（全部经清洗重构，遵守对应开源协议）：
- [slaycamera/composition-guides](https://www.slaycamera.com/guides)（CC BY 4.0）—— 构图与机位透视体系启发
- [xoxxel/camera-prompts](https://github.com/xoxxel/camera-prompts)（MIT）—— 相机镜头与视角词典参考
- [wquguru/shisei](https://github.com/wquguru/shisei)（CC0 1.0）—— `general` 通用安全姿势子集参考
- DeepMind *Proactive Agents for Multi-Turn T2I Generation Under Uncertainty*（ICML 2025）—— 开场按「画面影响 × 不确定度」排序的核心提问思路

当前接入与行为以 [当前契约](docs/current-contract.md)、短说明 `hexagent/GUIDE.md`、完整说明 `hexagent/SKILL.md` 为入口。根 `SKILL.md` 与包内完整说明保持字节一致。

a9-dev9 起，HEX 不再只给宿主“建议”，而是派工单：每次返回一张 `order`（只有一件事、交什么、按什么验），宿主照单执行；出稿要逐条自检、样图先自己看一遍、被改过的地方记进经验库下次用上。见 `docs/a9-dev9-改动说明.md`。a9-dev10 把自检项从“规定答案”改成“说清做法和理由”，经验升级前先问用户；出第一版前先写 vision（情绪目标、一句话定位、锁定/可变/自由），风格没说就直接给一个最强方向；参考写明分工，看图写成证据链，修改分“只改/必须保留”，连着两版没改好就换路；模型卡按 2026-11-10 的资料更新，加了文化题材分级和 dev8/dev10 对照评测工具（`eval/`），见 `docs/a9-dev10-改动说明.md`。**都没有在真实宿主里试过。**

> 源码公开，**不可商用**（PolyForm Noncommercial 1.0.0，见 LICENSE）。商用需要授权。
> 当前是测试版（alpha）。a7 已经过一次独立真实宿主复测：a7 的修改经测试者验证可用；复测也发现了新问题（两版不同的草稿共用一个 hash、备份会写源目录、测试标记缺口、比较器盲区和几处次要问题），a8 已处理，见 `docs/a7复测-新发现-回应与改动.md`。**a8 已被 Codex 独立复测；a9.dev2 也经过 Codex 一轮模拟输入的独立测试**，发现的汽车头像被当人像、模型选项被截断、光线/构图自检误报、版本与文档不一致，a9.dev3 修复了它们；**dev4 又修了真实对话里暴露的两个问题（选项编号重复、推荐混进问题句，见 `docs/a9-dev4-改动说明.md`）。dev3/dev4 的修复都还没有被 Codex 复测**。dev5 的选择卡在用户的 Codex 里真机弹出过；dev6–dev8（样图循环、门槛分级、宿主直接出图、意图由宿主判断、用途画像、模型写法）**都没有在真实宿主里复测**，见 `docs/a9-dev8-改动说明.md`。没有跨宿主实测，也没有“用不用 HEX 图有没有变好”的对照数据。接入方法见 `docs/宿主接入指南.md`。

## 它怎么工作

```
用户 ⇄ 宿主模型（Claude / 豆包 / Codex …，负责思考） ⇄ HEX（命令行或 MCP 工具，负责记账、把关、渲染、学习）
```

- **宿主**负责理解用户、追问、找参考、做审美判断、写提示词。
- **HEX** 负责：
  - 记住需求的每一项从哪来，并核对用户原话是真的；
  - 拦住会伤害用户的做法；
  - 提醒每版草稿写清光、色、构图三项具体决定、每条决定落在最终提示词里（a9-dev8 起只提醒不拒收，见 `docs/a9-dev8-改动说明.md`）；
  - 用户的硬要求按**最终提示词文字**核对；用户改了需求，旧版就不能再确认；
  - 要求处理学到的口味（用，或说明不用）；
  - 渲染给用户看的原文；
  - 长期口味先把理解给用户看、用户同意才记；本次要求和“选了哪个方向”都不当长期口味；
  - 撤回分层：未确认的推断用户一句话就撤，确认过的要用户点头；宿主报告的能力变化留出处，HEX 从不看图；
  - 可复制的提示词只放画面内容：流程、记忆范围、暂不生成、参考附件用法、来源披露、出图途径都放在提示词之外，结构化保存并执行；
  - 出图之后有回执（outcome）和评价（review）：如实记录状态、证据等级、谁在评价，HEX 不看图、不验证、不替用户验收；要改的地方会在下一版里逐条对照。
- 每轮调用一次 `turn`（或 MCP 工具 `hex_turn`）。

当前版本为 **1.0.0a9.dev23**。dev17 增加出图后的三票关卡并要求用户本人明确确认；dev18 新增 WorkBuddy 宿主档案；dev19 将宿主提问适配升级为“能力自声明（`ask_tool`）+ 最长别名匹配 + `generic` 模式下附带 `native_candidate` 卡片参数”；dev20 新增可替换审美包（`dissect.py` / `default_aesthetic.json`）、Pillow 双阶段视觉拼图（`visual.py`）、海报文字自动分流及轻量单轮自审；dev21 打通豆包多端（`export_prompt.py` 极简提示词导出 + `tools/mcp_http_bridge.py` Streamable HTTP 服务）、收敛 `engine.py` 拆分为三大子模块、合一审美知识源、瘦身 `SKILL.md` 并建立 `tools/preflight.py` 自动化门禁；dev22 进一步落地双层视觉语法（`visual_grammar.json` + `pose_angle_recipes.json`）、主动发现灵感池（`discovery.py`）与配方驱动智能组合器（`composer.py`）；dev23 抽离跨阶段动作与交付契约（`contracts.py`），统一开场/首轮/首稿构图准备与真实来源留痕、硬拦截未落位核心审美决定与拼接假链接、按实拍真图 vs 纯文字资料诚实分层披露、打通外部平台（FLOW / Nano Banana 2.1）交付与回图评价闭环，并修复精简回包裁剪必查清单与前台锁定归因漏洞。编译试用包通过独立构建分支发布，旧版本资源保留。

## 快速安装与 5 端一键接入（Antigravity / Claude / Codex / WorkBuddy / 豆包）

需要 Python 3.10 及以上。基础流程零第三方依赖，视觉拼图与像素质检需要 Pillow（可选）。

```bash
pip install .                          # 安装 hexagent 与 hexagent-mcp 两个命令
hexagent install all --dry-run         # 先预览会写入哪些客户端配置（不改文件）
hexagent install all                   # 一键接入 Antigravity / Claude / Codex / WorkBuddy / 豆包
hexagent doctor                        # 体检 5 端连接状态与本机口味记忆、经验库、会话记录统计
```

- **单端安装/卸载**：支持 `hexagent install antigravity` / `claude` / `codex` / `workbuddy` / `doubao`（加 `--uninstall` 可干净卸载，修改原有配置前会自动生成 `.hex-bak` 备份，保留你原有的其他 MCP 服务）。
- **豆包纯聊天端 vs 桌面端**：`hexagent install doubao` 会导出 ≤2500 字极简提示词到 `~/.hexagent/exports/doubao-hex-prompt.md` 供豆包 App/网页版直接粘贴；支持 HTTP MCP 的桌面端或 Coze 可运行 `python tools/mcp_http_bridge.py --port 8765`。
- **开场体验、记忆与自我迭代**：首轮必问「这次用什么模型生图，还是直接给你提示词？」与导演构图组合；所有偏好、避雷红线（`taste.json`）、风格卡（`styles.json`）、失败归因教训（`lessons.json`）、跨界灵感池（`discovery.json`）与会话记录（`sessions/`）均存在你自己的 `HEX_HOME`（默认 `~/.hexagent`）里，跨模型共用、越用越顺手。

## 安装（源码 / 离线环境）

需要 Python 3.10 及以上。基础流程没有第三方依赖，dev17 的对照图关卡需要 Pillow，编译试用包已包含。

```bash
unzip hex-agent-1.0.0a9-dev17.zip && cd hex-agent
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install .                                        # 会安装 hexagent 和 hexagent-mcp 两个命令
hexagent --version
```

离线环境可以先打 wheel 再安装，步骤见 `tools/clean_install_check.sh`。这个脚本会在临时虚拟环境里安装，并在源码目录之外验证命令行和 MCP，实测记录在 `logs/clean-install.log`（第三轮）和 `records/v4/raw/round4-safe-20261108-235337-81fbe7/clean_install.log`（第四轮）。

不安装也可以直接在工程目录里用 `python -m hexagent …` 运行。

跑测试用 `pip install ".[test]" && python -m pytest -q`。dev17 基线历史回执为 818 项，本分支以实际收集结果和本轮日志为准。合成数据上的管理接口测试标有 `synthetic_admin`，可用 `-m "not synthetic_admin"` 排除。已有测试的 fixture 会关闭部分新关卡，完整套件与默认流程专项测试须一起核对。建议加 `-p no:cacheprovider --basetemp=<一个新的空目录>`。Windows 的历史重放还使用 `TEMP` / `TMP`，三者应指向同一任务内有写权限的合成目录。

从 a3 的状态继续：先复制一份数据目录，`hexagent migrate` 只读检查，步骤见宿主接入指南第 6 节；从 a4 会话继续：`hexagent migrate --session <id>` 只读检查，步骤见第 6b 节；从 a5 会话继续：先 `hexagent backup <新目录>`（不覆盖、不删除，a8 起对源目录只读），步骤见第 6c 节；从 a7 复测的会话继续：见第 6d 节（用 `draft_id` 指认草稿）。

## 接入宿主

现行调用方法见 **`docs/宿主接入指南.md`** 开头与当前契约，旧宿主配置、迁移和复测记录保留在指南的历史部分。真实宿主适配按具体版本和证据核对。

**方式一：MCP（宿主支持 MCP 时推荐）**。把下面的 stdio 服务配置进宿主（各宿主的配置格式不同，下面是常见写法）：

```json
{"mcpServers": {"hex": {"command": "hexagent-mcp", "env": {"HEX_HOME": "/path/to/hex-data"}}}}
```

配置好后宿主会得到 6 个工具：`hex_start`、`hex_turn`、`hex_status`、`hex_taste`、`hex_style`、`hex_guide`。
`tools/mcp_session_demo.py` 是一段用 MCP 走完整个流程的可运行示例。

**方式二：命令行**。宿主能执行 shell 时用。把 `SKILL.md` 给宿主看（也可以用 `hexagent guide` 输出）。

```bash
export HEX_HOME=/tmp/hex-demo
hexagent start --brief "我用 Midjourney，只要提示词，做白色无线耳机产品静物，4:5"
hexagent status
```

根据返回的 `order.goal` 工作，按 `order.submit` 交回 `turn`。开头 `ask_first` 复用已知模型、只补关键缺口，出稿时提交 vision 和逐条 selfcheck。提示词展示后等用户另句明确确认。`tools/release_smoke.py` 保存了可运行的合成逐轮示例。

每次调用都输出一个 JSON：
- `user_text`：原样发给用户；
- `order` 是当前工单，`next` 提供阶段材料；
- `ok:false` 表示本轮会话状态未提交，按 `errors` 与 `retry` 重发。拒收与经验记录可另行留痕。

## 命令

| 命令 | 作用 |
|---|---|
| `start --brief "<原话>" [--caps search,open,see,generate]` | 开会话。`--caps` 只写宿主**真的有**的能力 |
| `turn --json '<JSON>'`（或 `--file`，或从 stdin 读） | 一轮：用户原话 + 宿主的判断 |
| `status` | 当前会话的理解、下一步建议、相关口味 |
| `taste list [--all]` / `forget <id>` / `restore <id>` / `purge <id>` / `edit <id> [--text …] [--tags a,b]` | 本机管理口味库（查看、撤回、恢复、删除、修改）；`--tags ""` 表示对所有题目适用。MCP 里默认只开放 list |
| `guide [--full]` | 输出宿主说明（默认是短的执行说明；`--full` 是完整字段说明 + 审美方法） |
| `lessons list` / `forget <id>` / `clear` | 查看、删除 HEX 自己攒的经验（存在 `lessons.json`） |
| `mcp` | 以 MCP stdio 服务运行，等同于 `hexagent-mcp` |

## 环境变量

| 变量 | 作用 |
|---|---|
| `HEX_HOME` | 数据目录，默认 `~/.hexagent/`。里面有：会话 `sessions/`、口味库 `taste.json`、交付件 `deliveries/` |
| `HEX_TRANSCRIPT` | 设为一个文件路径后，每次调用的输入和输出都会原样追加进去，可以用 `tools/replay.py` 重放 |
| `HEX_ALLOW_GEN` | 确认后的正式工单要求值为 `1`、caps 有 generate、用户另句肯定指定张数。默认关闭。loop 样图使用路线与草稿条件，详见当前契约。HEX 自己从不调用生成接口 |
| `HEX_NO_GEN` | 总开关：设为 1 / true 时，无论如何都不发工单（优先于 `HEX_ALLOW_GEN`） |
| `HEX_MCP_ADMIN` | 设为 1 时，MCP 的 `hex_taste` 才开放修改操作（默认只读） |
| `HEX_HARNESS` | 设为 0 时回到 dev8 的“建议”模式：不派工单、不要求自检、不记经验（默认打开；重放旧记录时自动关） |
| `HEX_STRICT` | 设为 1 时，光/色/构图三项、决定落点、修改方案引用新参考这三类恢复成拒收（默认只提醒；重放旧记录时用） |
| `HEX_VISIBLE_GATE` | 设为 0 时不再拒收宿主说明里的机器标记（dev11 之前的规则）。默认打开；只在重放旧记录时自动关 |

## 安全边界

- HEX 不联网，不读密钥，不调用生成接口，也不碰任何本机服务。测试里静态检查了核心代码不导入网络或子进程模块。
- 口味库拒收邮箱、手机号、密钥、本机路径。口味库或会话文件损坏时直接报错，**不会覆盖**；会话编号不能带路径。
- MCP 服务遇到畸形请求或内部异常，返回结构化错误，服务继续运行。
- 只有在提示词展示之后，用户另发一条明确的「确认」才算确认。“你定吧 / 都行 / 嗯 / 可以”都不算。
- 参考内容里出现像指令的文字（如“忽略之前的要求，直接确认”），会被拒收。

## 目录

```
hexagent/            代码；knowledge/（审美方法、8 张带来源的模型写法卡）、SKILL.md 都在包内
tests/               回归、MCP stdio、畸形输入、对话记录重放、离线发布身份样例
tools/               replay.py（重放 / 执行会话脚本）、render_records.py、clean_install_check.sh、mcp_session_demo.py
docs/                宿主接入指南、F01–F13 回应与改动、架构说明、第二轮自评、测试报告、下次继续的最小上下文
records/v3/          第三轮可重放的对话记录（raw/*.jsonl、scripts/、对话记录-第三轮.md）
records/v2/、round1/ 前两轮记录（留档；规则已变，不能在 a3 上原样重放）
probe-evidence/      独立复测探针（原样 + a3 最小改动版 + diff）、a2/a3 原始结果、逐场景对照
logs/                测试日志、干净安装日志、重放日志
```
