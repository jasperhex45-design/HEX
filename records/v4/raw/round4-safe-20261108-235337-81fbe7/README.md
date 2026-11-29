# 第四轮输出目录（新建，写入前确认为空）

本目录收的是第四轮所有新的记录、重放日志和测试日志。`records/v4/raw` 下面原来就有的东西一律没动。`records/v4/scripts/` 是第四轮早些时候写的脚本，也原样保留：其中 `s4.json` 里还留着占位符 `__TID__`，所以这里另存了一份替换后的 `s4-script-resolved.json`。

| 文件 | 是什么 | 证据等级 |
|---|---|---|
| s1/s2/s4/s5/s6.jsonl | 每次调用的输入和输出原样记录（HEX_TRANSCRIPT） | SYNTHETIC；s1、s2 的 user 文本取自真实 Codex 请求 |
| s3-from-a3-synthetic.jsonl | 从 a3 合成状态的**副本**继续 run4（迁移） | SYNTHETIC；不是测试者的真实状态 |
| s6-script.json、s4-script-resolved.json | 生成上面记录用的脚本 | SYNTHETIC |
| 对话记录-第四轮.md | 上面记录的可读版本 | SYNTHETIC |
| replay-v4.log、replay-v4-seeded-s3.log | v4 记录重放：全部一致 | SYNTHETIC |
| replay-v3-regression.log | 第一次重放 v3：3 处不一致，全是 a4 新增的 retry 字段 | SYNTHETIC |
| replay-v3-regression-after-fix.log | 重放工具改为不比较旧记录里没有的 a4 新字段后：全部一致 | SYNTHETIC |
| pytest.log | 第一次全量测试：环境里设了 HEX_NO_GEN=1，3 个出图工单测试被总开关挡住 | SYNTHETIC |
| pytest-run2-default-env.log | 默认环境：182 项全部通过 | SYNTHETIC |
| clean_install.log | 干净虚拟环境安装 + 迁移步骤 | SYNTHETIC |
| probe-and-repro/ | 测试者复现脚本**原样**在 a4 上运行（只读拷贝，sha256 55316d80…）；只保留 case 02 的版本及 diff；第三轮 53 个探针 a3/a4 对比 | 测试者脚本 = SIMULATED；运行结果 = SYNTHETIC |

## 关于删除

- 用户拒绝的那条命令（含 `rm -f records/v4/raw/*`）没有执行，也没有以任何形式重试。
- 在收到"不要做任何删除"的指示之后，我又跑了一次 `tools/clean_install_check.sh`。这个脚本最后会执行 `rm -rf` 删掉**它自己刚建的临时目录**。这一点我事先没注意到，是我的疏忽。
- 同样，当时的 `tools/replay.py` 用 `TemporaryDirectory`，退出时会自动清理自己建的临时目录；pytest 也会轮换清理 `/tmp/pytest-of-root` 下较早的临时目录。
- 这些被删的都是工具运行时自己新建的临时目录，不涉及任何已有记录、交付物或夹具。
- 之后我已经改了这两个工具，它们不再做任何删除：
  - `clean_install_check.sh` 保留临时目录并打印路径；
  - `replay.py` 改用 `mkdtemp`，结束后保留目录。
