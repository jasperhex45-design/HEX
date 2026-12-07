# HEX 项目协作规则

- **唯一公开主仓库**：`https://github.com/jasperhex45-design/HEX`（PolyForm Noncommercial 1.0.0 非商用协议；旧库 `hex-agent-beta` 与 `hex-agent-download` 已删除，后续所有版本更新与发布统一维护在 `HEX` 上）。

当前行为与验证入口见 [当前契约](docs/current-contract.md)。`hexagent/SKILL.md` 是包内完整说明，根 `SKILL.md` 同步为相同字节，`hexagent/GUIDE.md` 是短说明。带版本的改动、复测与架构文档保留其历史适用范围。

- 修改授权、来源、检查或工单行为时，先保留最小失败输入与相近肯定反例，再核对 CLI、MCP、短长说明及旧会话读取。合成输入和脚本确认须标明 synthetic。
- 用户原话、来源会话和轮次可追溯。否定、条件、问句、过去提及与修改按对应动作判断，模型名、数量或肯定前缀本身不足以授权。
- inspect 保存全部 pass/fail/unknown 及观察证据，本轮最多修几项单独调度。宿主自报保留 host_declared 与 `verified_by_hex:false`。程序通过、真实宿主、图像质量和用户接受各按证据报告。
- 涉及发布身份或下载清单时，运行 `tools/release_identity.py` 核对显式 manifest、runtime source SHA、build workflow SHA、版本、归档 SHA256、固定提交 URL 和三个 dev8 旧包。该检查的验证范围见当前契约。
- 兼容机制的修改须覆盖环境开关、公开入口、旧持久数据和历史回放消费者。删除、合并和发布按用户当轮授权执行，现有依赖或原约束未知时保留 no-go。
- 性能记录具体分段、输入、环境和原始样本。派生图复用须验证内容身份、失效、原子性、并发和旧票拒绝。锁与存储改造、兼容退役的证据不足时保持 no-go。
- 核心逻辑或新模块改动（`hexagent/*.py`）交付前必须经独立只读审查（如 Codex `--sandbox read-only`）并跑通 `tools/preflight.py --check-installed`；同一规则变更须同步检索 `SKILL.md`、`knowledge/*.json`、`taste.json` 与导出提示词，消除新旧规则打架。
- 审美探索与参考扩充严守「先对齐本机锚板高张力基因 → 出小样板让用户挑方向 → 确认对味再深度拆解与双采实测」；拒绝构图规范但无视觉钩子的平淡白开水样片。
