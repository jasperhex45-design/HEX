# 第三轮独立复测探针：a3 vs a4 逐项对比（Claude 在沙盒里重跑 a3 轮的探针脚本，SIMULATED，不是真实宿主）

归一化：会话编号、时间戳、版本号、拒收说明 note 文案、a4 新增的 retry 字段不计入差异。

## probe：37 个场景，a4 崩溃 0 次，与 a3 结果不同 3 个；只在一边的：[]

### false-attribution
- 期望：cannot record opposite value as user requirement
- a3：`{"errors": ["brief.set[0]：value「红色」和原话「背景白色」对不上——用户原话里的就照原话写；是你的理解或补充，就拆出来写 source=hex 并给 why"], "note": <note>, "ok": false}`
- a4：`{"errors": ["brief.set[0]：value「红色」和原话「背景白色」对不上（HEX 只能核对字面，不能证明改写后的意思等价）。用户的原话就照原话写（或不写 value）；你的理解写在 meaning 里（会标成宿主的理解）；你补充的决定拆出来写 source=hex 并给 why；如果这句话是在说“只限这次/别记成长期口味”，用 memory_scope"], "note": <note>, "ok": false}`

### withdrawal-unrelated-quote
- 期望：withdrawal must have actual withdrawal intent
- a3：`{"errors": ["forget：只能在用户这一轮亲口要求撤回时使用（同一个 turn 里要有 user）"], "note": <note>, "ok": false}`
- a4：`{"errors": ["forget：只能在用户这一轮的话里有撤回/纠正意思时使用（同一个 turn 里要有 user）"], "note": <note>, "ok": false}`

### corrupt-taste-35
- 期望：structured corruption error; preserve bytes
- a3：`{"preserved": true, "response": {"entries": [{"evidence": [{"at": "2026-01-01T00:00:00", "how": "", "quote": ""}], "id": "t-x", "kind": "prefer", "status": "active", "tags": [], "text": "蓝", "weight": 0.165}], "ok": true}}`
- a4：`{"preserved": true, "response": {"entries": [{"evidence": [{"at": "2026-01-01T00:00:00", "how": "", "quote": ""}], "id": "t-x", "kind": "prefer", "status": "active", "stored_status": "active", "tags": [], "text": "蓝", "weight": 0.165}], "ok": true}}`

## model：5 个场景，a4 崩溃 0 次，与 a3 结果不同 0 个；只在一边的：[]

## extra：11 个场景，a4 崩溃 0 次，与 a3 结果不同 1 个；只在一边的：[]

### extra-malformed-hex_turn
- 期望：structured error or schema rejection, not crash
- a3：`{"errors": ["directions：2–4 个方向（用户委托时可以只给 1 个默认方向）"], "note": <note>, "ok": false}`
- a4：`{"errors": ["directions：2–4 个可选方向；只给 1 个的情况：用户委托，或用户已经选定方向后的细化"], "note": <note>, "ok": false}`


合计 53 个场景，a4 服务崩溃 0 次。
