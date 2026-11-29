# a9-dev11 改动说明

计划见 `/workspace/hex-v42check/CHANGE-PLAN-dev11.md`。按实施顺序一项一项做，每项单独留 diff 和 pytest 日志。

## 第 1 项：B1 用户可见文字里没有机器标记（v4.2 呈现红线）

**问题**（dev10 实测）：
- HEX 自己渲染的附件行写成 `- [r1] 网址：用途`；
- 宿主的 say、notes 原样显示，例如 `HEX_NO_GEN=1，原生 image_generation 已禁用`、`沿用 seq9 单张范围`、`按 order.step=ask_or_draft…`。

**改法**
- 新文件 `hexagent/visible.py`：
  - `machine_words()`：机器标记规则。先去掉网址，再查字段路径、字段名/阶段名、环境变量、内部序号、JSON、key=value、命令行参数、路径和报错原文。
  - `ref_words()`：把 r1 / r1–r4 显示成 参考1 / 参考1–4。
- `engine.py`：新函数 `_machine_err()` 把关这些宿主写的、会原样显示的文字：say、`draft.notes`、`draft.attachments[].use/limits`、`review.host_observation`、`revision.changes[].what/why`。有机器标记就拒收，errors 里点名是哪几个词。say 里的 r1 显示成“参考1”。
  - 核心改动理由：哪些文字能进 user_text，这道关在 engine，所有宿主共用。放进接入层的话，CLI 宿主会绕过。
- `render.py`：附件行改成 `- 参考1：网址：用途`；附件用途/局限、流程说明里的 r1–r4 显示成 参考1–4。
  - 核心改动理由：`[r1]` 是 HEX 自己渲染出来的。
- 提示词正文不查，也不改；草稿 hash 不变。

**没碰**：确认关卡、来源记账、HEX_NO_GEN、ask 校验、口味库。

**旧记录**
- 新环境变量 `HEX_VISIBLE_GATE=0`：只在重放 dev11 之前的旧记录时由 `tools/replay.py` 自动设置，和 HEX_LOOP、HEX_HARNESS 是同样的做法。旧的真实请求里本来就写着 seq9、HEX_NO_GEN，按当时的规则重放。
- 显示上的变化（`[r1]` → `参考1：`）登记在 `tools/replay_expectations.dev11-ref.json`，共 7 条，类型 B1-REF。
  - 由 `tools/derive_expectations_dev11.py` 用写死的逐字变换推出，变换不调用被测代码；`--check` 核对一致。
  - 注：dev10 原有的 `tools/derive_expectations.py --check` 在 dev10 上本来就过不了（它没设 HEX_LOOP、HEX_STRICT、HEX_HARNESS），这次没动它。

**改过的旧测试（有意的行为变化）**
- `tests/test_a7_round7.py`：
  - test_1：期望从 `r1–r4` / `[r1]` 改成 `参考1–4` / `参考1：`；
  - 新增 `test_1_real_note_now_rejected_with_words_named`：同一份真实请求在默认规则下被拒收，并点名是哪几个词；
  - test_5：附件行开头改成 `- 参考1：`。
- `tests/test_a8_round8.py`：`g` 夹具按旧规则重放（HEX_VISIBLE_GATE=0）；最新稿全文先套用 B1-REF 变换，再比较。
- `tests/conftest.py`：每个测试开始前清掉 HEX_VISIBLE_GATE，免得重放工具设的值漏到别的测试里。

**新测试**：`tests/test_dev11_b1_visible_markers.py`。改代码前在 dev10 上 6 条全失败。

## 第 5 项：B2 卡片模式下不再重复列选项（宿主接入）

**问题**（dev10 实测）：原生卡片模式（claude、自定义 native 档案）下，`ask_result.do` 让宿主调点选工具，`user_text` 里却把同样的问题和 A/B/C 又写了一遍。合同第 2 条要求“有 user_text 就原样发”，结果是重复。MCP 选择卡已经答完时，返回里也还留着 user_text。

**改法**
- `hosts.py`：新函数 `card_side_text()`；`ask_pack` 在 native 模式下多给两个字段：
  - `visible_text`：只有 say、没有选项的自由回答题，加一句怎么答；
  - `visible_text_verified: False`：各宿主怎么把聊天文字和卡片并排显示没核实。
  - `fallback_text` 仍是完整文字。
  - `NATIVE_RULES` 和 `ask_result.do` 写明“聊天里不要自己再列选项；工具不可用时改发 fallback_text”。
- `mcp_server.py`：选择卡已答完时，`user_text` 挪到 `elicitation.not_sent_text`，返回里不再有要照发的文字。
- `engine.py` 一行：`text = out['ask_pack'].get('visible_text', text)`。
  - 理由：user_text 是 engine 拼出来的，CLI 宿主直接拿它；接入层只能通过这个字段告诉 engine 用哪段文字。这一行不看宿主名，没有 visible_text 时行为不变。
- 文字模式的宿主（codex 默认档案等）完全不变。整轮没有一个问题能做成卡片时（mode 退回 text），也不变。

**旧记录**：v3 里 claude 宿主的 6 次提问，显示变化登记在 `tools/replay_expectations.dev11-card.json`（B2-CARD，6 条），由 `tools/derive_expectations_dev11.py` 用写死的逐字变换推出并核对。

**新测试**：`tests/test_dev11_b2_card_no_repeat.py`。改代码前 4 条失败；另有 2 条对照用例，改前改后都通过。

## B1b：评审退回的 B1 修正
1. 宿主写「参考 r1–r4」时，原来会显示成「参考 参考1–4」。
   - 现在前面已经有“参考”（可以带一个空格）时只换编号，显示「参考 1–4」或「参考1–4」。
   - 改在 `visible.REF` 和 `_ref`；旧记录的逐字变换（tools/derive_expectations_dev11.py）同步改。
2. 用户自己说过的词，宿主照着复述时不再被当成机器标记。
   - 例：「用 qwen_image」「minimax_h3」「high_key」。
   - “用户说过”指：这次会话里用户的原话（`user_words`），加上已记下的 source=user/picked 引用。只读这些记录，不改记账。
   - 和用户无关的字段名（如 ask_or_draft）照样拒收、照样点名。
   - 改在 `visible.machine_words(text, users_words)` 和 `engine._machine_err(s, …)`。
3. `_machine_err` 原来在每个检查点调用两次，现在只调用一次（用 `me :=` 接住结果）。
- 新测试：`tests/test_dev11_b1b_visible_fixes.py`。改前 5 条失败（日志 dev11-logs/B1b-tests-before-fix.log）。

## B2b：2 号评审退回 B2 / B1b 的三处问题
1. **（真 bug）没有卡片问题时被换成了卡片模式的文字。**
   - 原生宿主这一轮如果没有一个问题能做成卡片，`ask_pack` 会退回 mode=text，但 `visible_text` 还留着。engine 用它换掉了 user_text，用户看到「另外 0 个问题在选项卡里」。
   - 修法：退回文字时把 `visible_text` 和 `visible_text_verified` 一起去掉（`hosts.ask_pack`）。engine 那一行不用改，最终 user_text 就是完整文字。
2. **卡片放不下的问题，选项丢了。**
   - 超出 max_questions 的问题、选项不够做卡片的问题，以前在聊天文字里只剩问题句，还说「直接打字回答」。
   - 修法：这些问题连同选项一起列出（A. B. …），结尾改成「上面的回选项字母或选项文字，或者用自己的话说；另外 N 个问题在选项卡里，点选就行。」
   - `card_side_text(say, rest, n)` 的 `rest` 改成 (问题, 选项) 列表；`plain_questions` 字段不变。
   - 旧记录的逐字变换（B2-CARD）同步改成同一规则；--check 仍是 6 条，与登记一致。
3. **“用户说过的词”改成整词比对。**
   - 用户原话按 `[A-Za-z0-9_]` 以外的字符切成词，机器标记要和其中某个词完全相同（不分大小写）才放行。
   - 例：用户贴了 HEX_NO_GEN，宿主复述可以；用户说 my_qwen_image_v2，宿主单写 qwen_image 仍拒收。
   - 改在 `visible.TOKEN_SPLIT` 和 `machine_words`。
- 新测试：`tests/test_dev11_b2b_rework.py`。改前 6 条失败、2 条通过（日志 dev11-logs/B2b-tests-before-fix.log）。

## N1 + B4：第一版之前先问；答过的模型不再被清掉、不再追问
按用户 00:32 的决定做：Q1 两轮是软上限（ask 校验的 3 轮上限不动）；Q2 不给 ask 校验加任何规则，B4 在核心里从根上修。

**N1：先问，不再默认直接出“最强方向”**
1. 开了工单（harness）、还没出过稿/方向时，HEX 的第一步是 `ask_first`：问清模型（用什么出图）和一两个最影响画面的决定；一轮最多 3 问。
   - 改在 `engine._ask_first`（替换 dev10 的 `_one_direction`）、`harness.STEPS['ask_first']`（去掉 `one_direction`）、GUIDE.md 第 42 行、两份 SKILL.md。
   - `ask_first` 工单时，骨架问题放不下 4 问，模型优先，风格让到下一轮（`hosts.suggested_ask(model_first=True)`；没开工单时的骨架不变）。
2. 问完第一轮，模型或风格还没定：再派一轮 `ask_first`。
3. 问满两轮（`limits.ask_rounds`，默认 2）：HEX 不再派提问工单。风格还没定又能搜：先找参考（同 dev10）；其余派 `draft`，剩下的用合理默认写进 decisions。宿主硬要问第 3 轮，ask 校验照旧放行（上限仍是 3）。
4. 用户说“你定/别问了”照旧不问。
- 有意改动的旧测试：`test_a9_dev10_vision.py` 里 `test_unknown_style_goes_to_research_then_one_direction`（→ `test_unknown_style_is_asked_first_then_research_then_draft`）、`test_without_search_it_goes_straight_to_one_direction`（→ `test_without_search_it_asks_first_and_never_one_direction`）、`test_missing_subject_is_still_asked`（不再要求“风格不用问”）、`test_first_draft_needs_a_vision_and_it_is_told_to_the_user`（先问一轮再出稿）。`test_dev11_b1_visible_markers.py` 里两条直接出稿的测试，改成用户先说“别问了，直接出稿”。

**B4：用户答过的模型，不被后面一句长话清掉，也不再追问**
1. 上一轮问了模型题，用户的回答没有唯一点出一个 HEX 认识的模型（列了一串、说了 HEX 不认识的名字、或让 HEX 挑）：
   - 原话整句记成 `model_note`（turn 返回顶层有 `model_note`），这道题算答过。
   - 模型不再算缺口，HEX 不再建议追问模型；和模型有关的“要问清”也去掉。
   - 草稿里不再写「告诉我你用哪个模型」，改成「你说的「…」我记下了…，不需要你再提供；想按其中某一个的写法改，直接说」。
   - 用户只说“你定吧”不算模型备注。
2. 用户已经答过/选过的模型，后来一句话里只说“以前用/之前是 它”、没选新的：不再清掉，记一条“要问清这次还用不用它”。明确否定（不要用/别用/换掉…）照旧清掉。
   - 改在 `models.selection`（多一个 `past`：只被“以前用”这类词提到的模型）和 `engine._auto_understand_inner`。
3. 没碰 ask 校验（`_apply_ask`）：“问了哪些项”在提问被收下之后、在 turn 里记一下（`asked_aspects`，下一句用户回答读完就丢）。
- 和评审提的测试的差别：评审测试在 `understood` 里找模型信息；这里放在顶层 `model_note`，不往 `understood`（已记下的需求项）里塞，避免动记账规则。评审测试“同一道模型题再问应被拦下”要改 ask 校验，Q2 不批，所以它按设计仍失败；这里改成软的：HEX 不再建议追问。
- 新测试：`tests/test_dev11_n1b4_ask_first_model.py`。改前 12 条失败、6 条通过（日志 dev11-logs/N1B4-tests-before-fix.log）；实现时又补了 1 条对照（“你定吧”不算模型备注）。
- 真实宿主里没试过。

## N1B4b：2 号评审退回 N1+B4 的三处
1. **（真 bug）只答了风格，被当成了模型备注。**
   - 同一轮问了风格和模型，用户只答「暗调、暖一点」，原来整句被记成 `model_note`，模型不再是缺口，草稿还说「你说的「暗调、暖一点」我记下了…不需要你再提供」。
   - 修法：只有这句话确实在说模型才记模型备注——提到了 HEX 认识的模型（含被否定、说成以前用的）；或有“模型/工具/平台/出图用/用什么生成/生成器/软件/显卡/会员/本地跑/插件/网页版/客户端/API”这类词；或有一个像产品名的英文词（中间有大写如 MossDiffusion、ComfyUI，字母带数字如 v7，或三个以上大写字母如 SDXL；HDR、RGB、LOGO 这类常见缩写不算）。
   - 不在说模型：模型仍是缺口，两轮内 `ask_first` 会再问；草稿照常写「告诉我你用哪个模型」。
   - 改在 `models.about_model`（新）和 `engine._auto_understand_inner` 记模型备注的条件。
2. **「我以前用过 flux 但不喜欢，这次 qwen」原来算“同时提到两个”。**
   - “用过”加进否定词和“以前用”词；“这次、这回、现在要、还是用”加进选定词。现在选 qwen，flux 记为以前用过。明确否定（不要用 flux）照旧。
   - 改在 `models.NEG_BEFORE / PAST_BEFORE / POS_BEFORE`。
3. **全链路测试**：先按工单问完两轮，再出稿，附件行写成「- 参考1：…」，没有 [r1] / r1。这条在改前就通过（B1 已经修好，这里只是补上走完提问再出稿的路径）。
- 新测试：`tests/test_dev11_n1b4b_rework.py`。改前 8 条失败、7 条通过（日志 dev11-logs/N1B4b-tests-before-fix.log）。
- 真实宿主里没试过。

## N1B4c：只靠“像产品名的词”认出的模型备注改成弱的
- 问题：「要像 Cinema4D 渲染那种质感」「像 IKEA 广告」是风格参照，原来也被记成模型备注，草稿还说「不需要你再提供」。认错的方向更危险。
- 修法：
  - 新增 `models.model_evidence`：提到 HEX 认识的模型、或有模型类的词 → 强；唯一的证据是一个像产品名的英文词 → 弱（带上这个词）。`about_model` 改成调它。
  - 弱的照样记 `model_note`，多 `weak: true` 和 `name`；草稿不说「不需要你再提供」，改成「你说的「Cinema4D」我当成你用来出图的工具记下了，不对的话告诉我你用哪个」。
  - 「用 X 跑/出/生成」（X 是英文名，如「我想用 SD 跑」）算模型类的词，是强证据。
- 改在 `models.MODEL_TALK`、`models.model_evidence`、`engine._auto_understand_inner`、`engine` 草稿的模型说明。
- 新测试：`tests/test_dev11_n1b4c_weak_model_note.py`。改前 4 条失败、3 条通过（日志 dev11-logs/N1B4c-tests-before-fix.log）。
- 已知边界：弱备注时模型不再算缺口（HEX 不再派提问），靠草稿里那句请用户核对；「用暖色出一版」这类中文 X 不算（只认英文名）。

## N3：用户的每句纠正当轮进锁定清单；放宽 5 条 × 60 字
按用户 00:32 的决定：Q3（用户原话的锁不限条数，安全上限 30，不截断；HEX/宿主替用户锁的仍是 5 条 × 60 字）、Q6（记下锁时不对用户说）、Q7（宿主漏交已锁的项：自动补回并提醒宿主，不拒收）、Q4（harness.py、phrases.py 按核心文件对待）。
1. **用户原话的锁**（vision.lock 带 quote、核对过是原话）：不再算进 5 条上限，what 和 quote 都不截断；超过 30 条只留前 30，多出的写进 warnings 告诉宿主（不拒收，不对用户说）。
   宿主自己写 why 的锁：仍最多 5 条，what 60 字、why 80 字。
2. **纠正当轮进锁定清单**：开了工单时，草稿之后用户提修改（HEX 判成 revise，或宿主 intent.reply=revise），这句原话当轮追加进 `vision.lock`（by=user、from=correction、附原话），当轮返回 `vision`，下一版自检多一项 k「守住用户的纠正（原话）：…」。
   - 还没有 vision 时先放在 `pending_locks`，宿主交 vision 时并入。
   - 用户说「不用锁了 / 解锁 / 不用保留…」这类话不进锁（`phrases.UNLOCK`）。
   - 不对用户说“记下了”（Q6）：用户可见文字里没有这句；宿主交 vision 时 HEX 的复述只用宿主自己交的锁。
3. **宿主漏交已记下的用户锁**：重交 vision 时自动补回，warnings 里提醒宿主「这次漏了用户的锁「…」，HEX 已自动补回」；不拒收。
   用户自己说了不用锁，宿主在 `vision.unlock` 里写 `{"what": 那条锁, "quote": 用户原话}`（原话要核对得上）才去掉。
- 改在 `harness.check_vision`、`harness._cap_user_locks / lock_correction / keep_user_locks`（新）、`harness.rubric` 的 k 项文字、`phrases.UNLOCK`（新）、`engine.turn`（纠正入锁一段，放在确认分支之后、不改 verdict；交 vision 一段）。
- 没碰：确认关卡（verdict 的判定和各分支）、`_apply_ask`、needs_user_confirm、HEX_NO_GEN、来源记账（quote 仍要核对是原话）。
- 有意改动的旧测试：`test_a9_dev9_harness.py`（加 `SC_FIX`；两会话经验那条的第二版草稿和看图改成带 k1）、`test_a9_dev10_craft.py`（修改后的两版草稿带 k1）。原因：「人物太小了」现在当轮进锁，下一版要自检守住它。
- 新测试：`tests/test_dev11_n3_locks.py`。改前 6 条失败、5 条通过（日志 dev11-logs/N3-tests-before-fix.log）。
- 已知边界：
  - 纠正整句入锁，不拆分（「不对，猫要趴着…；背景墙改成浅绿色」是一条）。
  - 只在开了工单（harness）时入锁；关了工单的老流程不变。
  - 每句纠正都会多一项 k，多轮修改后自检项会变多（上限 30）。
  - 宿主在草稿里漏了自检某个 k 项，仍按原规则拒收（“少了 kN”），这是原有的自检规则，没改成自动补。
  - 真实宿主里没试过。

## N3b：还没有 vision 时的纠正（pending_locks）补直接测试，顺带修两处
- 新测试 `tests/test_dev11_n3b_pending_locks.py`（全走 CLI，会话状态只读）：纠正当轮进 pending_locks（原话、by=user、from=correction、用户看不到）；宿主交 vision 时并入 lock，下一版自检多一项 k（漏了被拒、带上就过）；之后宿主重交 vision 又漏掉，照样补回并提醒；vision 之前说「…不用锁了」去掉对应的那条；无关的解锁话不动它（对照）。改前 2 条失败、3 条通过。
- 修 1：vision 之前用户说某条不用锁了，原来只是“这句不进锁”，待并入的那条还在。现在去掉和它说的是同一件事的那条（`harness._unlock_pending`：去掉解锁词和“那条/这块”这类指代后有共同的两字词）。有 vision 之后仍走 `vision.unlock`。
- 修 2：待并入的纠正在宿主交 vision 时并进来，原来给宿主的提醒是「这次漏了用户的锁」，不对——宿主当时还不知道这条。现在单独说「用户在你交 vision 之前说的纠正「…」，HEX 已并入 lock」。
- 已知边界：同一轮交 vision + draft 时，并入的纠正对应的 k 项宿主事先看不到，草稿会因“少了 kN”被拒一次，按提示重交即可。

## N1B4d + N3c：2 号审 N1B4c / N3 退回的三处
1. **N1B4d（models.py `MODEL_TALK`）**：「用C4D出来那种塑料感」「想要用Cinema4D出的那种质感」原来被当成强证据，模型从缺口里拿掉，草稿还说「不需要你再提供」。
   现在「用 X …」只在「跑/跑图/出图/出片/生成」时算强证据，后面紧跟「的/来」不算；这两句落到原有的弱备注：草稿里可见「你说的「C4D」我当成你用来出图的工具记下了，不对的话告诉我你用哪个」。「我想用 SD 跑」「用 foo 出图」「用 FooGen 生成」「用 Bar 出片」仍是强证据。
2. **N3c-1（harness.py `lock_correction`、新 `is_pure_unlock`；phrases.py 新 `PERMIT`）**：原来整句里只要有「不用保留/别锁」等词，整句纠正就不入锁，混在一句里的纠正被悄悄丢掉。
   现在按分句看：每个分句要么带解锁词、要么只是「…也行/都可以」这类放开的话，整句才算解锁；否则照常整句入锁（「人物太小了，背景不用保留」「原来的构图不用保留，改成竖版」都入锁）。
3. **N3c-2（harness.py 新 `lock_hits`、`keep_user_locks`、`_unlock_pending`；engine.py 交 vision 一段）**：原来 `vision.unlock.what` 要和锁逐字相同，纠正锁存的是整句原话，宿主改写过的 what（如「猫要趴着」）静默失效，锁还被当成“漏交”补回。
   - 现在 vision 之前（用户的解锁话对 pending_locks）和之后（宿主的 unlock.what 对 vision 里的用户锁）用同一个判断 `lock_hits`：去掉解锁词后互相包含（至少 2 个字），或去掉“那条/这块”这类指代后有共同的两字词。
   - 一条都对不上：拒收这一轮（会话不变），错误里列出现有用户锁的原话。
   - 刚解锁的锁不会再被当成漏交补回；之后再交 vision 也不会回来。
- 新测试：`tests/test_dev11_n1b4d_n3c.py`。改前 7 条失败、8 条通过（日志 dev11-logs/N1B4d-N3c-tests-before-fix.log）。
- 已知边界：只要一个两字词重叠就算对上，「背景不用保留」会解开所有带“背景”的用户锁（这是有意的宽松）；「用 iPhone 拍出来那种感觉」仍落到弱备注，读起来别扭但可纠正。

## N3d：2 号审 N3b + N1B4d + N3c 的三处
1. **lock_hits 太宽（harness.py 223–244 `lock_hits`、246 `_quotes`、250–259 `_unlock_pending`、204 `lock_correction`、276–277 与 297–299 `keep_user_locks`）**：原来只要一个共同两字词就算对上。「不要出现猫爪」会连需求里的「不要出现人」一起解开，what 逐字写「背景再亮一点」也会带走「背景墙浅绿色」，vision 之前说「亮一点那条不用锁了」两条待并入的都删，「外套颜色」误中「颜色再暖一点」，而且都不提醒宿主。
   - 现在打分：去掉解锁词后互相包含（至少 2 个字）= 1；否则 = 共同两字词数 ÷ 解锁话的两字词数（不算“那条/这块”这类指代），要超过一半。只取最高分的那一组，同一原话只算一条（采用 2 号 scratch 里的写法，已自己验证）。
   - 最高分并列：宿主的 `vision.unlock` 拒收这一轮（会话不变），错误列出候选原话；vision 之前的解锁话一条都不删，提醒宿主交 vision 后用 unlock 写明是哪条。
   - 每次真的解开，都提醒宿主「已解开用户锁：「…」」（只给宿主看，用户看不到，Q6）。
2. **弱备注的说法（engine.py 1663）**：判断没改，只改那一行：「你提到的「X」我当作画面参照；出图模型还没定，提示词先按通用写法——你用哪个模型告诉我，我按它的写法改」。C4D、IKEA、iPhone 这类本来就是风格参照，原来的“当成你用来出图的工具”读起来像没听懂。旧测试里的这句话跟着改了（test_dev11_n1b4c_weak_model_note.py、test_dev11_n1b4d_n3c.py）。
3. **PERMIT 太窄（phrases.py 26）**：加了「随便、你看着办、你定、看着来、其他照旧、别的不变」（分句末尾，可带「吧/了/啦」）。「背景不用保留，你看着办」「颜色不用守，随便」「构图不用保留，其他照旧」现在整句算解锁，不再记成意思相反的纠正锁。
- GUIDE.md 38、两份 SKILL.md 49（逐字相同、CRLF）：unlock 的 what 写原句或那条独有的关键词；对不上、同时对上几条都会被拒收；解开后 warnings 会写「已解开用户锁」。
- 新测试：`tests/test_dev11_n3d.py`（10 条，全走 CLI）。在 dev11-snap-N3c 的代码上跑：10 条全部失败（日志 dev11-logs/N3d-tests-before-fix.log）。改完全部通过。
- 已知边界：只说「背景那条不用锁了」而背景相关的锁有好几条时，会走并列（拒收/提醒），要宿主指明是哪条；「趴着那条随便吧」里没有解锁词，仍按纠正入锁（放到 N2 待办里“UNLOCK 里没有的放开说法”一条）。

## N3e：2 号审 N3d 的两处必修 + 两条建议
1. **短锁被解锁话整个包住时直接满分（harness.py 244–247 `lock_hits`）**：what 写「我家橘猫趴着那条」会解开主体锁「我家橘猫」，真正要解的「猫要趴着」没解开；「人物红色外套那条」会解开「红色」。现在分两种情况打分：解锁话整段落在锁里仍算 1；锁的原话落在解锁话里，按「锁长 ÷ 解锁话长」算（采用 2 号 scratch 的写法，已自己验证）。
2. **放开的分句吞掉新要求（harness.py 219 `is_pure_unlock`、222–229 新 `_only_permit`）**：分句以「你定/也行」结尾就当放开，「背景不用保留，人物要大你定吧」「背景不用保留，换成海边也行」不入锁。现在只有「X + 放开词」里 X 最多 3 个字、而且不带「要/改/换/加/成/一定/必须/不要」时才算放开。「蜷着也行」「颜色你定」「标题随便」「红色你看着办」「其他照旧」仍算放开。phrases.py 没改。
3. **(a) vision 之前的解锁话一条都没对上（harness.py 266–271 `_unlock_pending`）**：以前什么都不说，现在提醒宿主「用户说「…」想解锁，但没对上待并入的纠正」，并列出现有的待并入纠正（用户看不到，Q6）。有 vision 之后仍走 vision.unlock。
4. **(b) 宿主交了两条原话相同的锁（harness.py 148–149 `check_vision`）**：只留第一条（按 compact 后的原话比较），rubric 不再多一项。
- 新测试：`tests/test_dev11_n3e.py`（11 条，全走 CLI）。在 dev11-snap-N3d 的代码上跑：6 条复现失败，5 条对照通过（日志 dev11-logs/N3e-tests-before-fix.log）。改完全部通过。
- 已知边界：
  - 「我家橘猫趴着那条」现在一条都对不上，宿主那一轮被拒收，要按列出的原话改写 what。
  - 原话相同的两条锁只留第一条的 what；之后 unlock 写第二条的 what（如「墙要浅绿」）会对不上，被拒收，改写原句即可。
  - 「趴着那条随便吧」仍按纠正入锁：没有解锁词（N2 待办）。

### N2 待办（2 号的建议，这次没做）
- 互相矛盾的纠正会叠成两条锁（「背景再亮一点」→「背景太亮了，暗一点」）：同一方面的新纠正至少提醒宿主判断是替换还是 unlock。
- UNLOCK 里没有的放开说法（「趴着那条随便吧」「那条可以放开了」「不用管颜色了」）会变成新的纠正锁，原来的锁还在。
- 宿主用部分原话重交（「猫要趴着，不要蜷成一团」）时，整句纠正锁仍按“漏交”补回，造成重复的锁和 k 项；去重/补回改用 lock_hits 这类包含判断。
- 复述给用户时锁最多列 5 条，其余写「等 N 条」（只改显示，存储仍按 Q3 不截断）。
