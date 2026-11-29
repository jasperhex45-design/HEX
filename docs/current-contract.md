# HEX 当前契约

适用于本分支的 `hexagent` CLI、MCP 与宿主说明。运行逻辑在 `engine.py`，单步工单在 `harness.py`，图像关卡在 `aesthetic.py` / `gate.py`。本轮修复以 `30a9cfa2b6f8591ba9992acc8b9bcb5f509cf6f2` 为源码基线，版本为 `1.0.0a9.dev18`（dev18 新增 WorkBuddy 原生选择卡宿主档案）。隔离修复的提交与测试以交付回执为准。

| 行为 | 当前契约 | 检查入口 |
|---|---|---|
| 开场 | `start` 保存原话与能力，宿主按 `order` 执行。`ask_first` 先问模型和关键决定，每轮最多 3 问，派工默认最多两轮，已知答案复用、委托可用合理默认。旧 ask 校验仍有 `max_ask_turns=3` 的兼容上限 | `engine._ask_first`、CLI/MCP 对话冒烟 |
| 路线 | `route.default` 表示代选的当前路线。路线存在不能跳过 `ask_first`。否定、过去提及、条件与问句中的后端名称不足以成为当前肯定选择 | `backends.match`、授权回归 |
| 样图工单 | 草稿通过，路线支持出图，并且具备 `caps.generate`、`HEX_ALLOW_GEN=1` 与用户授权时可派一张 `generation.preview=true` 样图。用户主动选择出图途径可作为样图授权。默认路线另需明确出图请求。暂停后需明确恢复，能力询问保留原授权状态。`HEX_NO_GEN` 对两条路径均优先 | `engine._preview`、默认流程测试 |
| 正式工单 | 当前草稿展示后本人明确确认，随后另一句肯定出图请求指定张数，并满足 `caps.generate`、`HEX_ALLOW_GEN=1` 和总开关。支持的 `merged_consent` 默认关闭 | `engine._generation`、兼容流程测试 |
| 需求变化 | 修改要求使对应旧稿确认失效。新要求须进入新稿并重新展示确认，工单继续绑定具体草稿 | 授权与修改回归 |
| 记忆 | learn、风格保存、撤回等按待确认动作读取原话。普通明确肯定可以完成相应动作，拒绝、明确延期、未满足条件和问句不新增持久授权。记忆答复与流程记账保留已确认画面，修改画面时重新确认 | memory/style/forget 回归 |
| 来源 | source=user 引用可查原话，交接用内部 inherited_user_messages 保留来源 session/seq/text。handoff 重新确认，旧确认失效历史保留在 confirmation_history | 来源与旧会话回归 |
| 图像观察 | `inspect.checks[].observed_status` 为 pass/fail/unknown，逐项 `note` 说明看到了什么。`fix_selected` 仅选择本轮最多 3 项，未选失败仍是 fail。旧 `ok` 与 `status` 输入继续读取。返回 overall observation 与 host_declared 来源级别 | 自检真值回归 |
| 显示与重试 | 结构 unknown 在仍有重做预算时阻止 show，预算耗尽可披露后展示并继续阻止确认。所有 fail/unknown 保留记录，修复选择独立计数。旧 ok/status 可读，缺证据保持原样。fail/unknown 不学习为已修复 | inspect / show / lessons 回归 |
| 三票关卡 | 候选和标杆内容绑定，左右各摆一次、每次三票。已有确定结论保持原判，图像改变后交新 outcome。缺标杆为 none，缺票或依赖为 unverified。换边后仍选同一张图的配对才参与判定，至少有一对稳定且候选稳定胜场不少于稳定负场才过关。投票和看图是 host_declared，HEX 记录 `verified_by_hex:false` | `tests/test_dev17_gate.py`、合成关卡冒烟 |
| 状态查询 | session 状态读取保留原义。有关卡图像时，status 的工单投影会准备本机派生拼图，性能统计须包含该工作 | 分段测量与重复 prepare 基准 |

`HEX_LOOP=0`、`HEX_HARNESS=0`、`HEX_AESTHETIC=0`、`HEX_STRICT` 与 `HEX_VISIBLE_GATE` 仍有兼容消费者。已有测试的自动 fixture 会关闭部分新关卡，完整 pytest 通过须和默认流程专项测试一起阅读。

授权解析围绕已复现的行为族处理分句与动作，来源检查和普通肯定反例继续保留。它是有边界的解析，复杂或两可的意图仍由宿主结合原话判断。

待执行样图遇到需求变更、暂停生成或 `HEX_NO_GEN` 后，turn/status 的派工继续核对当前授权，保留旧回执与历史工单。普通工具问句保留此前选路，独立的流程记账保留画面确认。待出图或出图失败时，用户可明确改选「只要提示词」。HEX 展示提示词，等用户单独确认；未展示的样图继续拒绝确认。选路和出图许可不代替付费授权。

unknown 可在补看原图或局部后追加观察，note 写新增证据，旧记录保留并用 supplements 指向前次检查。已有普通 pass/fail 与图像关卡结论保持原判，沿用原关卡记录和票。关卡 fail 继续阻止展示和确认。

## 发布身份检查

`tools/release_identity.py` 只读本机 Git 对象和归档。输入 `hex.release-identity.v1` manifest，分别声明 `source_repository`、`download_repository`、历史下载快照 `retained_from_sha`、三个 dev8 的 `retained_assets` 基线哈希，以及每个平台的 `assets`。每项记录 `path`、`platform`、`version`、`runtime_source_sha`、`build_workflow_sha`、`workflow_path`、`sha256`、`url`、`required_members`。

工具核对仓库 origin、两处源码版本、build workflow 固定的 runtime checkout、最终归档字节、许可和运行资料成员、不可变 URL 的本地 Git blob、旧包保留。runtime source SHA 与 build workflow SHA 分别核对，main merge SHA 只作谱系。补许可产生新归档时重新计算最终 SHA256 和 URL 对应字节。

```powershell
python tools/release_identity.py --manifest manifest.json --source-repo <source> --download-repo <download> --report identity-report.json
python -m pytest -q tests/test_release_identity.py tests/test_current_host_contract.py
```

离线 fixture 在 `tests/test_release_identity.py`，动态创建合成 ZIP、tar.gz 和 Git 对象，覆盖元数据版本漂移、构建源不符、可变 URL、归档字节变化和 dev8 删除。报告的 `compiled_runtime_provenance` 保留 declared_not_independently_attested，工具不能从编译二进制独立证明来源。安装、真实宿主和图像质量另验。

本轮只添加可手动运行的检查，CI 和公开构建流程的启用需对应发布授权。R7 的锁/存储重写及 R8 的兼容退役仍缺数据一致性、存量与外部消费者证据，保持 no-go。

## 性能测量

`hexagent.performance.capture()` 在当前进程临时开启固定分段的 `span`、`elapsed_ms`、`ok` 记录，默认关闭，退出上下文恢复。不记录路径、用户原话或异常文本，不持久化，也不改变 CLI/MCP 输出。`tools/benchmark_gate.py` 使用显式全新合成目录，对同图 status 保留 prepare/pair 计数、预热和原始样本，`--capture` 可开启对照。它测量本机局部路径，宿主与模型等待另验。

## 历史资料

`docs/架构说明.md` 是 a3 架构快照。`docs/a9-dev*-改动说明.md`、各轮复测和 `records/` 保留当时行为、输入与测试条件。宿主接入指南的历史部分保存 a3–a9 的配置和迁移依据，当前使用先读本契约及指南开头的现行接入段。

## 视觉审阅与结果反馈

`order.visual_review` 指向当前回执的本机整图及其内容 SHA-256，并列出登记的参考来源。宿主打开整图、关键局部、参考之后，可填 `inspect.visual_review`（`image_sha`、`whole`、`detail`、`decision`，实际用到参考时附 `ref`）。省略为 `unreviewed`，提交为 `host_declared` 和 `verified_by_hex:false`。HEX 仅核对内容身份和字段，实际打开、细节描述、参考机制及取舍由宿主负责。海报可以披露未审阅后给用户看作反馈样图。进入交付仍须明确用户确认。

已有 SHA 的检查在原图字节变动或文件丢失后失效，需新回执。更正已确认的样图回执会撤销当前确认并保留历史，用户看过当前样图后须重新确认。新写入的默认审美海报检查如果只有产出标签，需要补整图回执才可确认。旧无哈希检查及关闭审美关卡时的标签行为兼容读取。当前工单已出图后，引用原话的业主 fail/partial 使当前稿过期，保留评价原引用和历史确认。修订工单给宿主候选和参考位置的核对要求。

视觉审阅只接受当前可用的正向参考。被拒绝的参考和反例保留在参考板，省略 ref 仍可提交整图观察。已引用的参考后来被拒绝或更换来源时，历史声明仍保留，当前视觉审阅回到未审阅。独立陈述的图像拒绝与随后另问一件事可以同轮记录为修改。旧稿不会因后续裸确认重新启用。
