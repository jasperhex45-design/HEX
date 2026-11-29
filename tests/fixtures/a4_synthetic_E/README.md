# a4 格式的合成状态（用来复现真实 Step E 的两次拒收）

> **SYNTHETIC**：这份状态是 Claude 在沙盒里用**未改动的 a4 源码**生成的，**不是**测试者保留的真实 working-state；会话编号是 `hx-20261108-153725-56d8`，与真实的 `hx-20261108-142129-5d37` 不同。

## 用到的真实材料（测试者提供，原样使用）

| 材料 | 文件 |
|---|---|
| 开场原话、r7–r9 的字段、用户原话片段、第二个细化方案 | 来自真实 hex_status 输出（`real_E_calls.json` 的 id 3） |
| run3 第一次请求 | `../a3_synthetic/real_payloads.json` |
| run4 请求（按 a4 契约改写，去掉 forget） | `../a3_synthetic/run4_canonical_a4.json` |
| D 阶段 HEX 渲染稿 | `real_D_rendered.txt`（从中反推出草稿的 body 和 avoid） |
| Step E 两次 hex_turn 的请求和真实输出 | `real_E_calls.json`（只保留 tool / arguments / structuredContent，去掉了 Codex 的 _meta） |
| Step E 被拒的干净候选稿 | `real_E_rejected_clean_candidate.txt` |

## 合成的部分

- run2 的两个方向；
- D 阶段那条用户消息：由真实原话片段拼成；
- 消息顺序：所以 shown_seq 是 9，真实会话里是 10。

## 同构性证据（`gen-log.json`）

- 草稿 hash 等于真实的 `08fbce1e619b824e`；渲染出的 user_text 与真实 D 稿逐字相同。
- 自动抽出的四条“排除”硬要求，与真实 hex_status 一致，包括被误切的「求一张照片把所有细节都拍」。
- r8 / r9 的 found_by 都是 user，与真实状态一致。
- 把真实 E 的两次请求原样提交给 a4（只把 session 换成合成编号）：errors 和 retry **与真实输出逐字相同**，见 round5 日志 `real-E-on-a4-synthetic.json`。

## 局限

这只说明“同样的代码 + 同构的状态 → 同样的拒收”。它**不能替代**在测试者真实 working copy 上的续测。
