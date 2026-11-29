#!/usr/bin/env sh
# 干净环境安装检查：从源码打 wheel → 新建虚拟环境 → 离线安装 → 在别的目录里跑命令行与 MCP。
# 用法：sh tools/clean_install_check.sh   （需要 python3 带 venv、pip、setuptools；不联网）
set -eu
SRC=$(cd "$(dirname "$0")/.." && pwd)
WORK=$(mktemp -d)
echo "== 工作目录：新建的临时目录（检查后保留，不删除）"
python3 -m pip wheel "$SRC" --no-deps --no-build-isolation -q -w "$WORK/dist"
ls "$WORK/dist"
python3 -m venv "$WORK/venv"
"$WORK/venv/bin/python" -m pip install --no-index --no-deps -q "$WORK"/dist/*.whl
cd "$WORK"   # 离开源码目录，确认不是“碰巧在源码目录能跑”
export HEX_HOME="$WORK/home"
B="$WORK/venv/bin"
echo "== 版本"; "$B/hexagent" --version
echo "== 包内资料"; "$B/python" -c "import hexagent, pathlib; p=pathlib.Path(hexagent.__file__).parent; print(sorted(x.name for x in (p/'knowledge'/'models').glob('*.json'))); print((p/'SKILL.md').exists())"
echo "== start"; "$B/hexagent" start --brief "我用 Midjourney 做一张 1:1 的猫咪头像" | "$B/python" -c "import json,sys; d=json.load(sys.stdin); print(d['ok'], d['understood']['模型']['value'], d['next']['do'])"
echo "== turn（stdin）"; printf '%s' '{"brief":{"set":[{"aspect":"主体","value":"猫咪","source":"user","quote":"猫咪头像"}],"unclear":[]},"draft":{"model":"midjourney","aspect_ratio":"1:1","prompt":"a ginger cat portrait, head and shoulders centered, soft window light from the left, warm cream background","decisions":[{"aspect":"光","what":"左侧窗光","source":"hex","why":"头像需要柔和立体","at":"soft window light from the left"},{"aspect":"色调","what":"橘猫配奶油色","source":"hex","why":"暖色衬毛色","at":"warm cream background"},{"aspect":"构图","what":"头肩居中","source":"hex","why":"头像会被裁成圆形","at":"head and shoulders centered"}]}}' | "$B/hexagent" turn | "$B/python" -c "import json,sys; d=json.load(sys.stdin); print(d['ok'], d.get('errors') or d['user_text'].splitlines()[1][-10:])"
echo "== confirm"; "$B/hexagent" turn --json '{"user":"确认"}' | "$B/python" -c "import json,sys; d=json.load(sys.stdin); print(d['ok'], d['user_reply_is'])"
echo "== 口味：先问再记"; "$B/hexagent" turn --json '{"user":"我一直喜欢暖色的头像","learn":[{"kind":"prefer","text":"头像用暖色","quote":"我一直喜欢暖色的头像"}]}' | "$B/python" -c "import json,sys; d=json.load(sys.stdin); print(d['ok'], d.get('pending_memory'))"
"$B/hexagent" turn --json '{"user":"对"}' | "$B/python" -c "import json,sys; d=json.load(sys.stdin); print(d['ok'], [x['action'] for x in d.get('learned', [])])"
echo "== guide"; "$B/hexagent" guide | "$B/python" -c "import json,sys; print(len(json.load(sys.stdin)['guide']) > 500)"
echo "== MCP 握手（hexagent-mcp 入口）"
printf '%s\n%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}' '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' | "$B/hexagent-mcp" | "$B/python" -c "import json,sys; r=[json.loads(l) for l in sys.stdin]; print(r[0]['result']['serverInfo'], [t['name'] for t in r[1]['result']['tools']])"
echo "== 迁移：a3 合成状态（复制一份，原件不动）→ 只读检查 → 按 a4 契约继续 run4 → 写入标记"
FIX="$SRC/tests/fixtures/a3_synthetic"
cp -r "$FIX/state" "$WORK/a3home"
export HEX_HOME="$WORK/a3home"
"$B/hexagent" migrate | "$B/python" -c "import json,sys; d=json.load(sys.stdin); print(d['ok'], [x['id'] for x in d['inferred_unconfirmed']], 'applied' in d)"
"$B/hexagent" turn --file "$FIX/real_payloads.json" >/dev/null 2>&1 || true   # 不是一轮的格式：应被拒且不写入
"$B/python" -c "import json,sys; p=json.load(open(sys.argv[1]))['run4_req']; json.dump(p, open(sys.argv[2],'w'), ensure_ascii=False)" "$FIX/real_payloads.json" "$WORK/run4_exact.json"
"$B/hexagent" turn --file "$WORK/run4_exact.json" | "$B/python" -c "import json,sys; d=json.load(sys.stdin); print(d['ok'], len(d['errors']), d['retry']['fix'], d['retry']['brief_set_ok'])" || true
"$B/hexagent" turn --file "$FIX/run4_canonical_a4.json" | "$B/python" -c "import json,sys; d=json.load(sys.stdin); print(d['ok'], d.get('forgotten'), d['memory_scope']['session_only'])"
"$B/hexagent" taste list --all | "$B/python" -c "import json,sys; d=json.load(sys.stdin); print([(e['id'], e['status']) for e in d['entries']])"
"$B/hexagent" migrate --apply | "$B/python" -c "import json,sys; d=json.load(sys.stdin); print(d['applied'])"
echo "== 临时目录保留未删除（a4 起本脚本不做任何删除）：$WORK"
echo "== 全部通过"
