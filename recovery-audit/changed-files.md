# 视觉恢复复核与交付

本次范围是隔离运行时的证据和反馈路径。初次诊断、既有改动与日志保留在上级目录。本目录提供更新版。复核输入见 [审核意见](../../reviewer-followup.md)、[独立实物观察](../../coordinator-independent-observations.md) 和 [视觉哨兵](../../real-visual-sentinels.json)。

## 精确基线

相对开工时的复制树，代码、说明和测试净补丁共 **10 文件，+282/−28**。基线由 e797d94 加上当时继承的五个文件改动和未跟踪委托测试重建。补丁排除三项知识文件改动、两份 SKILL 的继承中段、继承测试和单独的审计工件。重建基线的正向应用检查及当前树的反向应用检查均通过。 [完整补丁](visual-recovery.patch) [逐文件统计](copied-baseline-numstat.txt)

| 文件 | 变更 |
| --- | --- |
| [engine.py](../hexagent/engine.py) | 当前完工图的独立否定句优先于后续问句，原话保留。新视觉审阅可省略参考，引用须有效。已绑定结果的同路径字节变化、观察缺失和结构化拒绝沿用初修的证据区分。 |
| [refs.py](../hexagent/refs.py) 与 [harness.py](../hexagent/harness.py) | 排除拒绝项和反例。已引用来源变更后，当前投影回到 unreviewed，历史声明原样保留。工单清单和提交沿用同一可用来源规则。 |
| [aesthetic.py](../hexagent/aesthetic.py) | 保留既有检查的哈希新鲜度校验，以分块哈希限制峰值内存。运行时减少同一处派工的重复查验，并避免非确认回复额外读取确认图。 |
| [两份 Skill](../SKILL.md)、[短指南](../hexagent/GUIDE.md)、[当前契约](../docs/current-contract.md) | 同步审阅的可选性、引用与拒绝语义。两份 Skill 字节一致。 |
| [视觉回归](../tests/test_visual_recovery.py) 与 [既有无标杆测试](../tests/test_boxopt_aesthetic.py) | 覆盖真实逐字拒绝在已检与未检、宿主误判和未传 intent 的差异。保留接近的质量问句与明确确认对照。参考状态改变及无标杆展示采用合成工件。 |

## 实际 CLI 输出

| 探针 | 原始复制基线 | 第一次修补 | 复核后 |
| --- | --- | --- | --- |
| t1288u 原话，无宿主意图 | question → confirm / deliver | question → confirm / deliver | revise → confirm_stale / critique_research_plan |
| t1288u 原话，宿主误报 confirm | ambiguous → confirm / deliver | ambiguous → confirm / deliver | revise → confirm_stale / critique_research_plan |
| 独立明确确认的合成对照 | confirm / deliver | confirm / deliver | confirm / deliver |

从隔离仓库运行 `python3 recovery-audit/probe-owner-quote.py`。图像是 V15 原预览的只读副本，负向输入是 t1288u 逐字原话。会话、检查表、裸确认及明示肯定对照是 synthetic。此前的「这张图不够大胆」也是 synthetic。 [原始复制树](owner-quote-baseline.jsonl) [初修](owner-quote-before-followup.jsonl) [复核后](owner-quote-after.jsonl) [第一次审计的其他 CLI 对照](../../treatment-cli.jsonl)

## 操作负担与剩余风险

- 宿主只在实际复看参考时填写 ref。无参考可用时仍能提交整图和局部声明。已有技术检查、投票和用户确认保持各自的证据级别。当前审阅可以因参考来源失效而降级，读取历史记录无需迁移。
- 图像保留本机字节验证，因此大文件仍产生读盘，分块读取没有缓存旧哈希。仅标签的默认海报仍需补整图。带哈希文件换字节或丢失时须新回执。未做性能基准。
- 裸确认及直接重述确认不复活已过期稿件。这里没有专门的用户反悔恢复协议，也没有跨全部工单的图像拒绝黑名单。真实反悔须走新稿展示和明确确认。窄匹配只覆盖已核验的独立否定句式，其他复杂意图仍依赖宿主及结构化评审。
- 参考状态和候选字节由程序核对，具体看图与取舍为 host_declared，verified_by_hex:false。用户可在明确披露未审阅时选择接受可用样图。没有真实新宿主回合、专业审美验收或新 Claude 复审。没有生成新海报或外部操作。

专项 120 项、全套 937 项通过。 [专项日志](focused-tests.log) · [全套日志](full-tests.log)
