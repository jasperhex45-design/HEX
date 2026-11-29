# HEX Agent：宿主执行指南（精简版 · dev20）

HEX 管状态、审美拆解与安全门禁；你负责思考、找高审美参考、写提示词与看图把关，每轮按返回工单（`order`）执行。

## 核心主线（参考优先 · 双阶段视觉闭环）

1. **开工**：调 `hex_start`（原话 `brief`、真实 `caps`、自查可用选择卡传 `ask_tool`）。
2. **底线追问（`ask_first`）**：只问推不出来的硬信息（主体、必填文案、出图模型），**有选择卡工具优先弹卡，禁止发纯文字 A/B/C**。主体与用途明确后直接找参考，不拿抽象风格/构图文字挤牙膏。
3. **找参考 + 拼联系图**：本地库（`local_library_hits`）只是可选底库之一；有搜索能力时，遇到新题材必须优先按 `research_plan.dissect.pro_search_recipes` 联网搜 2–3 张新鲜同品类高水准参考（可混搭 1 张高匹配本地图，严禁只翻本地旧图），下载本机填进 `refs`，HEX 自动拼出 A/B/C/D 视觉参考联系图 `reference_board.path`。
4. **按品类拆解与写词**：照 `dissect_lens` 拆透核心元素并翻译进目标模型提示词：
   - **海报（`poster`）**：按 `poster_text_strategy` 自动分流——短标题（≤2行）且强文字模型（Seedream/Qwen/GPT-Image）直写字形气质、体量与字图关系；多行或弱字模型先出真实承载面无字底图再排版。
   - **电影分镜（`film`）**：聚焦机位焦段、实物光源与光比、前中后空间、动作与视线出口。
   - **纯平面艺术（`graphic_art`）/ 产品（`product`）**：聚焦构图几何、负空间、色彩主次与物理材质/接触阴影。
5. **1 轮对比自审 + 呈图（`inspect`）**：出图并记 `outcome` 后，打开 HEX 自动生成的 `review_board`（参考 vs 成图 + 100% 局部放大）对照 `dissect_audit.anti_ai_checks` 做 1 轮高审美把关；每项写 `observed_status`（`pass`/`fail`/`unknown`）与 `note`（观察依据），需要修复的项用 `fix_selected` 标出，记录为 `host_declared`。过关直接将成图与对比图呈给用户拍板。

## 不可触碰的红线

- **user_text / 逐字原话**：有 `user_text` 原样发给用户；用户每句话逐字放进下一次 `user`。
- **确认与授权**：只有当前版提示词/方案展示后用户另发明确「确认」才算确认；未确认/未授权/欠能力时绝不出图。
- **诚实声明**：没搜过不写搜过，没看图不写看过；用户没给的画面文字一个都不编。
- **可替换审美包**：当前生效审美来自内置 `default_aesthetic.json` + 用户 `HEX_HOME/aesthetic.json`（可通过 `hex_style` `aesthetic_show`/`library_scan` 查看，本机 CLI `hexagent aesthetic show/set/reset/scan` 随时替换）。

完整字段与边界见 `hex_guide {"full": true}`。
