"""SYNTHETIC（round7）：用**未改动的 a5 源码**重建一份与测试者 G 会话更接近的 a5 格式状态，使真实 a6 复测的 hex_turn（H1 call 5/6）
能原样提交。真实材料：真实 hex_status 输出（H1 exact-calls 的 call 4：brief、refs r1–r5、understood 原话）、ticket-G2.json、H1 原话（call 5 review.quote）。
合成部分：宿主各轮的 payload 写法（decisions/notes 的组织）与 say；不是测试者的 G 会话本身。工单只在隔离目录里由 HEX 写出，从未执行。"""
import json, os, sys
from hexagent import engine, store
L = lambda x: json.loads(x) if isinstance(x, str) else x
calls = json.load(open(sys.argv[1], encoding='utf-8'))
T = json.load(open(sys.argv[2], encoding='utf-8'))
st = L(calls[3]['response'])['result']['structuredContent']          # call 4：真实 hex_status（续测前）
h1 = L(calls[4]['request'])['params']['arguments']['payload']['review']['quote']
U = st['understood']
log = []
def call(name, fn):
    try:
        o = fn(); log.append({'step': name, 'ok': True}); return o
    except engine.Reject as e:
        log.append({'step': name, 'ok': False, 'errors': e.errors}); return None
s = engine.start(st['brief'], ['generate', 'open', 'search', 'see'], 'SYNTHETIC a5-format G-like generator (round7)')
sid = s['session']
q = lambda k: U[k]['quote']
setitems = [{'aspect': k, 'source': 'user', 'quote': q(k)} for k in ('用途', '主体', '构图', '背景', '采用方案')]
setitems += [{'aspect': k, 'source': 'user', 'quote': q(k), 'domain': 'workflow', 'kind': kd}
             for k, kd in (('记忆范围', 'memory'), ('当前流程', 'generation'), ('确认门槛', 'confirmation'), ('方案流程', 'host_workflow'))]
refs = [{k: v for k, v in r.items() if k not in ('id', 'seen_note', 'status')} | {'status': 'candidate'} for r in st['refs']]
call('A: 重复的 brief（真实会话里也是这样）+ 需求项 + 参考 + 只限本张', lambda: engine.turn(
    {'user': st['brief'], 'brief': {'set': setitems}, 'refs': refs,
     'memory_scope': {'session_only': True, 'quote': q('记忆范围')}, 'say': '（合成）收到，下一条给出草稿。'}, sid))
notes = [{'kind': {'来源与披露': 'provenance', '参考附件的用法': 'reference_usage', '出图/暂不生成': 'generation', '记忆范围': 'memory'}[w['kind']],
          'text': w['text']} for w in T['workflow'] if 'text' in w]
draft = {'model': 'generic', 'prompt': T['prompt']['prompt'], 'prompt_lang': 'zh',
         'backend': {'name': T['backend']['name'], 'quote': T['backend']['quote']}, 'notes': notes,
         'attachments': [{'ref': f'r{i + 1}', 'use': a['use']} for i, a in enumerate(T['attachments'])],
         'decisions': [{'aspect': '光', 'what': '侧后方柔光和前侧轻补', 'source': 'user', 'quote': '侧后方柔光和前侧轻补'},
                       {'aspect': '色', 'what': '冷蓝灰车漆', 'source': 'user', 'quote': '冷蓝灰车漆'},
                       {'aspect': '构图', 'what': '车约占画宽62–66%', 'source': 'user', 'quote': '车约占画宽62–66%'}]}
call('B: 草稿（提示词 = 真实 G2 工单提示词）', lambda: engine.turn({'draft': draft}, sid))
call('G1 确认', lambda: engine.turn({'user': '确认'}, sid))
os.environ['HEX_ALLOW_GEN'] = '1'; os.environ.pop('HEX_NO_GEN', None)
call('G2 张数（只写工单，不执行）', lambda: engine.turn({'user': T['quote']}, sid))
os.environ.pop('HEX_ALLOW_GEN'); os.environ['HEX_NO_GEN'] = '1'
call('H1 真实原话 + 只限本张', lambda: engine.turn({'user': h1, 'memory_scope': {'session_only': True, 'quote': '这只针对本张，不记成长期口味'},
                                                 'say': '（合成）宿主看图后的观察写在这里'}, sid))
ss = store.load_session(sid)
print(json.dumps({'session': sid, 'log': log, 'turns': len(ss['messages']), 'shown_seq': ss['drafts'][0]['shown_seq'],
                  'ticket_hash': (ss['generation'] or {}).get('hash'), 'ticket_hash_equals_real': (ss['generation'] or {}).get('hash') == T['hash'],
                  'candidate_keys': [k for k, a in ss['aspects'].items() if a.get('origin') == 'auto'],
                  'candidate_equals_real': '排除:因为背景改好了就说全部通' in ss['aspects']}, ensure_ascii=False, indent=1))
