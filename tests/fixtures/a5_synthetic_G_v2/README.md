# a5 格式的合成状态 v2（与测试者 G 会话同构，供真实 a6 复测的 H1 调用原样重放）

> **SYNTHETIC**：Claude 用**未改动的 a5 源码**生成，**不是**测试者的 G 会话或 G-copy（会话编号不同）。工单只是在隔离目录里写出的记录，从未执行，没有任何图片。

## 用到的真实材料（原样）

| 文件 | 内容 |
|---|---|
| `real_H1_exact_calls.json` | a6 独立复测主路径的全部非 guide 调用；只保留 arguments 和 structuredContent |
| `real_new_draft_fulltext.txt` | 复测得到的新草稿全文 |
| ticket-G2.json | 来自 `../a5_synthetic_GH1/real_ticket_G2.json` |

## 合成的部分

宿主各轮 payload 的组织方式和 say。

## 同构性证据

- 消息数 10、草稿 shown_seq 4、工单 hash `066c7f14c0af44d4`、残句候选的键，都与真实 G 一致（`gen-log-v2.json`）。
- 把真实复测的 call 5、call 6 原样提交给 **a6**：新草稿 hash = `e22d1c952190635f`，user_text 与 `real_new_draft_fulltext.txt` **逐字相同**——包括“沿用会话 – 的参考用途”这个缺陷。

## 局限

不能替代在测试者真实 G-copy 上的续测。

## a8 增补
- `real_latest_draft_fulltext_a7.txt`：REAL，a7 独立复测附件 `latest-draft-fulltext.txt` 的逐字副本（sha256 见本轮 evidence-SHA256SUMS）。
  a8 用它反推“第二版草稿”的 payload（只改 r1 的 use/limits 和两条 notes），在本目录的 SYNTH 状态副本上复现“两版不同草稿共用 hash e22d1c952190635f”。
