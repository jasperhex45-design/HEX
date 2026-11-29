# 第八轮记录与日志（新建目录，写入前确认为空）

全部是 **SYNTHETIC**（Claude 沙盒），没有出图，没有确认任何草稿。旧记录（records/v3–v7）一个字没改。

| 文件 | 内容 |
|---|---|
| s1-script.json / s1.jsonl | 在 `tests/fixtures/a5_synthetic_G_v2/state` 的副本上：真实 a6 复测 call 5、call 6 原样（第 1 版，shown_seq 12）→ 由真实 a7 最新稿全文反推的第 2 版（shown_seq 13，hash 同为 e22d1c952190635f）→ status（draft_list）→ 只给 hash 交接（被拒，列出 draft_id）→ 给 draft_id 交接（接受，不继承确认） |
| s2-script.json / s2.jsonl | 新会话（用户为模拟）：整句评审话用 brief.set 记下后，同一句里的自动候选一并归类；host_knowledge 带链接被拒 → 按 found_by=operator 如实记；通顺的中文提示词不再触发“关键词堆砌”提醒；草稿未确认 |
| 对话记录-第八轮.md | 可读版本 |
| logs/pytest-default-env.log、pytest-HEX_NO_GEN=1.log | 全量测试 |
| logs/pytest-not-synthetic_admin.log | 被排除的 9 个测试的完整清单和其余测试的结果 |
| logs/pytest-comparator-and-a8.log | 比较器变异测试 + a8 回归测试 |
| logs/derive-expectations-check.log | a8 的两类有意变化（A8-KW、A8-QUOTE）各自登记的条目，正好解释全部差异 |
| logs/replay-all-generations.log | v3–v8 全部 27 份记录的重放 |
| logs/same-hash-repro-a7.json / same-hash-repro-a8.json | 同一合成状态 + 同样的请求：a7 下两版草稿只有同一个 hash、没有 draft_id；a8 下 draft_id 不同（d1-…、d2-…） |

脚本 `run_script.py`、`make_logs.sh` 在 ZIP 外的本轮工作目录里（gen/），每次运行都用新建的临时目录，不做任何删除。
