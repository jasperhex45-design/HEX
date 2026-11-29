# Step E（a4 真实宿主续测）问题的调查与修复（1.0.0a5，2026-11-09）

## 证据等级与界限

| 等级 | 内容 |
|---|---|
| **REAL**（测试者提供，Claude 没有亲眼见到） | REPORT-a4.md；Step E 两次 hex_turn 的原始请求和输出；D 阶段 HEX 渲染稿；被拒的干净候选稿；真实 hex_status 输出（在 raw-hex-outputs 的 id 3 里） |
| **SYNTHETIC**（Claude 沙盒） | 用未改动的 a4 源码生成的同构 a4 状态（`tests/fixtures/a4_synthetic_E`）、a5 的全部测试、v5 脚本记录、安装和重放日志 |

- Claude 没有读过、也没有改过测试者的 working-state，没有调用 Codex，没有生成图片，也没有看到 owner proxy 那次诊断渲染。
- **a5 没有被独立 Codex 复测过**，下文没有任何结果代表真实宿主验收或审美验收。

## 先确认复现是同构的（SYNTHETIC，但用的是真实材料）

- **D 稿**：用 a4 源码、从真实 D 渲染稿反推出 body/avoid，渲染出的草稿 hash = **08fbce1e619b824e**，user_text 与真实 D 稿逐字相同（`gen-log.json`）。
- **自动抽出的四条“排除”硬要求**与真实 hex_status 一致，包括「把它记成长期口味」和「求一张照片把所有细节都拍」。
- **E 的两次真实请求**原样提交给 a4（只把 session 换成合成编号）：errors 和 retry **与真实输出逐字相同**（`records/v5/round5-safe-20261109-004405-ebb8df/logs/real-E-on-a4-synthetic.json`）。

## 逐项处置

### E-1（BLOCKER）流程说明被当成画面硬要求，强制写进可复制提示词：**已修复（实现 + 契约 + 迁移路径）**

**根因**（a4 代码，按调用顺序）：
1. `_auto_understand` 用一条正则 `AVOID_RX` 把用户原话里**任何**“不要X”都记成 `排除:X`，source=user、**hard=True**。它不区分“不要出现文字”（画面）和“不要把它记成长期口味”（记忆范围）。
2. 同一条正则把“不要求一张照片…”切成“不要 + 求一张照片…”，再截到 12 个字，得到「求一张照片把所有细节都拍」，丢了“全”。
3. `_set_aspect` 让 hard 标志一旦为真就一直为真；数据模型里没有“类别”字段，也没有改类别的 API。
4. `_apply_draft` 要求所有 hard 项都出现在最终提示词里。
5. 草稿没有放“非画面说明”的结构化位置。D 阶段宿主把流程话写进了 prompt，所以 D 能通过，但用户拿到的是被污染的可复制提示词。E 想把流程话拿出来，就撞上第 4 步。

**a5 的修复**：
- **数据模型**：需求项多了 `domain`（visual / workflow / unclassified）、`kind`（memory / generation / confirmation / reference_usage / provenance / host_workflow / other）和 `origin`（auto / host / legacy）。
  - 旧状态读的时候不改写：没有类别的硬要求当作“未分类、来源 legacy”，照旧要求进提示词。
- **抽取**：
  - 自动抽出的否定先算“未分类”（落进提示词就算画面要求）；
  - “不要求 / 不要紧”是“不 + 要求/要紧”这样的词，不再切成“不要 + X”；
  - 引号里的话按引用处理，不当作否定要求；
  - 完整分句另存在 `clause`。这些是字面规则，**不证明语义**。
- **API**：
  - `brief.set` 可以写 `domain/kind`；
  - 新增 `brief.classify` 改类别，并把记录写进 `reclassifications`（包括 before / after 快照、why、by、confirmed_by、enforced_by）；
  - 草稿新增 `notes`、`attachments`、`backend`；
  - MCP `hex_status` 新增 `legacy_report`。
- **同意规则**：
  - 本轮新抽出、还没在展示过的草稿里生效的项，宿主可以归类；归类结果会显示在草稿的【流程与说明】里，用户确认草稿前能看到。
  - 旧版本留下的项，以及已经在展示过的草稿里当画面要求生效过的项，要 `confirm_quote`（用户这一轮的原话）。没有的话 HEX 先问用户（`pending_reclassify`），用户回“对”才移，回别的就保持原样。
- **执行**：
  - 归为 workflow 的话如果出现在 prompt 里，会被拒（防止再次污染）。
  - `memory` 类：没有 memory_scope 时由它建立；`generation` / `confirmation` 类由现有的确认门槛和出图门槛执行；其余类显示在提示词之外。
- **渲染**：【提示词】段只有画面内容，下面依次是【出图方式】【参考附件】【流程与说明】，都标明“不要复制进生图工具”。交付文本、交付文件和出图工单同样分开：工单的 `prompt` 只有画面内容，`attachments`、`workflow`、`backend` 单列。
- **提醒**：prompt 里出现“本轮 / 不生成 / 长期口味 / 未验证 / URL”这类字样时给出**警告**（按字面，可能误报，不拦截）。

**验证**（SYNTHETIC）：
- 真实 E 的两次请求在 a5 上仍被拒（它们本身就有模型字段的问题），但错误会指向 `draft.backend` / `brief.classify` / `confirm_quote`，并明确说“不要删掉它或伪造 at”（`records/v5/round5-safe-20261109-004405-ebb8df/logs/real-E-on-a5-synthetic-run2.json`）。
- 按 a5 契约改写的 E 被接受：
  - user、brief.set、prompt 用的是真实的干净候选稿，avoid 和 decisions 原样；
  - 新草稿 hash 不是 08fbce1e619b824e；旧稿原样保留，未确认，未出图；
  - 两条旧的误分类经用户原话同意后移出，留有 before 快照。
- 正常的画面否定（“不要出现任何文字”）漏写时仍被拒。
- 已经展示过的画面要求，宿主不能静默移出：HEX 会先问用户。
- 不经同意、或用户拒绝时，硬要求保持不变。

### E-2 硬要求的错误被归到 `retry.fix: ["turn"]`：**已修复**
重发计划里的 fix 现在是 `draft`。

### E-3 “Codex 自带的生图能力”不是模型卡；`gpt-image` 是猜的，而且缺 model_why：**已改进契约，没有虚构模型**
- 未知模型的错误会说明：出图途径写 `draft.backend {name, quote}`，`model` 写 generic。
- HEX 显示“你说的「…」（HEX 不知道它底层用的是哪个模型）”，并记 `verified_by_hex: false`。
- 没有新增任何 Codex 模型卡，也没有调用任何后端。宿主自己猜模型时仍然必须写 model_why。

### E-4 r8/r9 的来源记错了：**提供了更正路径；真实更正尚未发生**
- **a4 已有的按 id 更新**：`refs.validate` 会用 known[id] 合并旧字段，`refs.merge` 按 id `update`。这和报告的静态审查一致。
- **a5 新增**：
  - `selected_by` / `attached_by`（user / host / operator）；
  - 改来源字段时必须写 `provenance_why`；
  - 自动记录 `provenance_history`（更正前后、哪一轮、宿主声明、`verified_by_hex: false`）。
- 指南 3d 节给出了三种情况的写法。
- 合成状态上已验证。**报告说 E 没有发 refs**，所以真实会话里的 r8/r9 仍是 user，要等下一次真实续测时更正。来源本身是什么，Claude 只按报告转述，不编造。

### E-5 status 里的 learned 仍把 t-8179ca 显示成“added”：**已改进显示**
每条 learned 都附上 `current_status`（例如 retracted），历史记录本身不改。

### E-6 在 HEX_NO_GEN=1 的环境里 3 项测试失败：**已修复（测试不再依赖外部环境）**
conftest 默认清掉 HEX_NO_GEN，需要它的测试自己设置。断言没有放宽。修复前后的日志都保留了：`pytest-HEX_NO_GEN=1.log`（3 项失败）和 `...-after-conftest-fix.log`（全部通过）。

### E-7 重放比较不覆盖旧记录里没有的新字段（测试者的提醒）：**属实，记录为局限**
- 旧记录的比较仍然只投影部分字段；
- v5 记录本身会比较 a5 新字段（`reclassified`、`pending_reclassify`、`provenance_corrected`、`legacy_hard_items` 等）；
- 完整状态没有做相等比较。

### 未处理（按报告留待之后）
重复 pick 的幂等性和体验问题：报告明确说它不是 B02 的缺陷。本轮没有改。

## 真实 a4 会话怎么安全地继续
见《宿主接入指南》6b 节：
1. 先复制一份状态；
2. 用 `migrate --session` 或 `legacy_report` 只读检查；
3. 请用户确认；
4. 按 3c 的示例重发 E；
5. 停在待确认。

`migrate --session --apply` 会被拒：会话里的更正只能经用户同意、通过 hex_turn 完成，并在会话里留痕。

## 没有测、也测不了的
- 真实 Codex 宿主是否会正确使用 classify / notes / attachments / backend / provenance 更正；
- 真实 working-state 上的结果；
- 字面规则在其他说法上的表现。“禁止 / 避免 / 无需 / 不想要”等不会被自动抽取，要宿主写进 brief。
- 任何图片生成，以及真实的审美质量；
- Windows 环境。
