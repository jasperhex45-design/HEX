"""把 HEX_TRANSCRIPT 记下的 JSONL 转成可读的 Markdown（用户一侧是模拟的，会标出来）。
用法：python tools/render_records.py <transcript.jsonl> <标题> > out.md
"""
import json
import sys

rows = [json.loads(x) for x in open(sys.argv[1], encoding='utf-8')]
print(f'### {sys.argv[2]}\n')
for i, r in enumerate(rows, 1):
    argv, inp, out = r['argv'], r['input'] or {}, r['output'] or {}
    cmd = argv[0]
    via = ''
    if cmd == 'mcp':  # MCP 工具调用：按等价的命令展示
        via = '（经 MCP 工具 ' + argv[1] + '）'
        cmd = {'hex_start': 'start', 'hex_turn': 'turn'}.get(argv[1], argv[1])
        if cmd == 'turn':
            inp = inp.get('payload') or {}
    print(f'**调用 {i}**：`hexagent {cmd}`{via}（{r["at"]}）\n')
    if cmd == 'start':
        print(f'- 👤 用户（模拟）：{inp["brief"]}')
        caps = inp.get('caps')
        print(f'- 宿主声明能力：`{(",".join(caps) if isinstance(caps, list) else caps) or "无"}`')
    elif cmd in ('hex_taste', 'taste') and argv[0] == 'mcp':
        print(f'- 🤖 宿主经 MCP 调用 hex_taste：`{json.dumps(inp, ensure_ascii=False)}`')
    elif cmd == 'turn':
        if inp.get('user'):
            print(f'- 👤 用户（模拟）：{inp["user"]}')
        keys = [k for k in inp if k != 'user']
        if keys:
            print(f'- 🤖 宿主（本会话 Claude）提交：`{"、".join(keys)}`')
            print('<details><summary>宿主提交的 JSON</summary>\n\n```json\n' + json.dumps({k: inp[k] for k in keys}, ensure_ascii=False, indent=1) + '\n```\n</details>\n')
    elif cmd == 'taste':
        print(f'- 口味库操作：`{" ".join(argv)}`')
    if out.get('ok') is False:
        print('- ❌ HEX 拒收（本轮未写入）：')
        for e in out.get('errors', []):
            print(f'  - {e}')
    if out.get('user_reply_is'):
        print(f'- HEX 判定用户这句：`{out["user_reply_is"]}`')
    if out.get('user_text'):
        print('- 💬 发给用户的原文（HEX 渲染）：\n\n```text\n' + out['user_text'] + '\n```')
    if out.get('warnings'):
        print('- ⚠️ 提醒：' + '；'.join(out['warnings']))
    if out.get('pending_memory'):
        print('- ⏳ 待用户确认的长期口味：' + '；'.join(out['pending_memory']))
    if out.get('memory_dropped'):
        print('- 🚫 用户没有明确同意，未记：' + '；'.join(out['memory_dropped']))
    if out.get('forgotten'):
        print('- 🧹 撤回口味：' + '、'.join(out['forgotten']))
    if out.get('learned'):
        print('- 🧠 写入口味库：' + '；'.join(f"{x['action']} {x['id']}" + (f"（反驳 {x['contradicted']}）" if x.get('contradicted') else '') for x in out['learned']))
    if out.get('taste') and cmd == 'start':
        t = out['taste']
        if t['personal'] or t['craft']:
            print('- 🧠 本题相关口味提示：' + '；'.join(f"[{e['kind']} w={e['weight']}] {e['text']}" for e in t['personal'] + t['craft']))
        else:
            print('- 🧠 本题相关口味提示：无')
    if out.get('next'):
        print(f'- next：`{out["next"]["do"]}`')
    if out.get('generation'):
        print(f'- 出图：{out["generation"]}')
    print()
