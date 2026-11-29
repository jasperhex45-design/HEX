"""SYNTHETIC：用**未改动的 a5 源码**生成一份“a5 格式、与测试者 G/H1 会话同构”的状态，复现 C1/C3/C5/C10/C11（以及 C6 的宿主错标路径）。
真实材料：ticket-G2.json（提示词、附件用途、workflow/notes 原文、backend 原话、张数原话）、hex-feedback-output-H1.json（understood 原话片段、memory_scope 原话、自动候选原话）。
合成部分：开场原话的拼接、反馈那条用户消息的拼接、decisions 的写法、消息顺序。不是测试者的真实 G 会话（会话编号不同）。
出图工单只在本沙盒的隔离目录里由 HEX 生成，从未执行，也没有调用任何生成服务。"""
import json, os, sys
from hexagent import engine, store
T = json.load(open(sys.argv[1], encoding='utf-8'))      # ticket-G2.json
H = json.load(open(sys.argv[2], encoding='utf-8'))      # hex-feedback-output-H1.json
U = H['understood']
BRIEF = (f"做一张{U['构图']['quote'][:4]}的{U['用途']['quote']}，主体是{U['主体']['quote']}，使用 Codex 自带生图途径和通用提示词即可。"
         f"{U['方案流程']['quote']}。采用方案：{U['采用方案']['quote']}；冷蓝灰车漆，侧后方柔光和前侧轻补。背景：{U['背景']['quote']}。"
         f"{U['构图']['quote']}。{U['记忆范围']['quote']}。{U['当前流程']['quote']}，{U['确认门槛']['quote']}。")
log = []
def call(name, fn):
    try:
        out = fn(); log.append({'step': name, 'ok': True, 'next': out.get('next'), 'user_text_tail': (out.get('user_text') or '')[-200:]}); return out
    except engine.Reject as e:
        log.append({'step': name, 'ok': False, 'errors': e.errors}); return None
s = engine.start(BRIEF, ['open', 'search', 'see', 'generate'], 'SYNTHETIC a5-format generator (round6)')
sid = s['session']
q = lambda k: U[k]['quote']
wf = [{'aspect': '记忆范围', 'source': 'user', 'quote': q('记忆范围'), 'domain': 'workflow', 'kind': 'memory'},
      {'aspect': '当前流程', 'source': 'user', 'quote': q('当前流程'), 'domain': 'workflow', 'kind': 'generation'},
      {'aspect': '确认门槛', 'source': 'user', 'quote': q('确认门槛'), 'domain': 'workflow', 'kind': 'confirmation'},
      {'aspect': '方案流程', 'source': 'user', 'quote': q('方案流程'), 'domain': 'workflow', 'kind': 'host_workflow'},
      # C3 复现：宿主自己的判断（source=hex）归为 workflow，a5 会渲染成“（你说的）”
      {'aspect': '参考充分性', 'value': '四张参考互补已足够推进本稿，隐藏尾翼连接仍未核实', 'source': 'hex', 'why': '宿主对参考是否够用的判断',
       'domain': 'workflow', 'kind': 'reference_usage'},
      {'aspect': '画幅', 'value': '4:5', 'source': 'user', 'quote': '4:5', 'hard': True}]
refs = [{'src': a['name'], 'found_by': 'host_search', 'query': 'site.nio.com/ep9 EP9 gallery', 'seen': 'image', 'selected_by': 'host',
         'attached_by': 'operator', 'why': '对应「' + q('主体') + '」的车型识别', 'takeaways': [a['use']], 'status': 'candidate'} for a in T['attachments'][:3]]
refs.append({'src': T['attachments'][3]['name'], 'found_by': 'host_search', 'query': 'Mist over Tasman Lake', 'seen': 'image',
             'selected_by': 'host', 'attached_by': 'operator', 'why': '对应「' + q('背景') + '」', 'takeaways': [T['attachments'][3]['use']],
             'status': 'candidate'})
notes = [{'kind': {'来源与披露': 'provenance', '参考附件的用法': 'reference_usage', '出图/暂不生成': 'generation', '记忆范围': 'memory'}[w['kind']],
          'text': w['text']} for w in T['workflow'] if 'text' in w]
draft = {'model': 'generic', 'prompt': T['prompt']['prompt'], 'aspect_ratio': '4:5', 'prompt_lang': 'zh',
         'backend': T['backend'] and {'name': T['backend']['name'], 'quote': T['backend']['quote']},
         'notes': notes, 'attachments': [{'ref': f'r{i + 1}', 'use': a['use']} for i, a in enumerate(T['attachments'])],
         'decisions': [{'aspect': '光', 'what': '侧后方柔光和前侧轻补', 'source': 'hex', 'why': '宿主错标（C6 复现）：其实是用户采用的'},
                       {'aspect': '色', 'what': '冷蓝灰车漆', 'source': 'hex', 'why': '宿主错标（C6 复现）'},
                       {'aspect': '构图', 'what': '车约占画宽62–66%', 'source': 'user', 'quote': '车约占画宽62–66%'}]}
call('setup: brief+refs+memory_scope+draft', lambda: engine.turn({'user': BRIEF, 'brief': {'set': wf}, 'refs': refs,
     'memory_scope': {'session_only': True, 'quote': q('记忆范围')}, 'draft': draft}, sid))
call('G1 确认', lambda: engine.turn({'user': '确认'}, sid))
os.environ['HEX_ALLOW_GEN'] = '1'; os.environ.pop('HEX_NO_GEN', None)
g2 = call('G2 张数（只生成工单，不执行）', lambda: engine.turn({'user': T['quote']}, sid))
os.environ.pop('HEX_ALLOW_GEN'); os.environ['HEX_NO_GEN'] = '1'
FB = ('背景比第一张更接近了，车漆和近侧接地保留；但车还是偏大，低机位英雄视角还在。'
      f"{H['understood']['排除:因为背景改好了就说全部通']['quote']}过。{H['memory_scope']['quote']}。")
h1 = call('H1 反馈（仅 user + memory_scope + say）', lambda: engine.turn({'user': FB, 'memory_scope': {'session_only': True, 'quote': H['memory_scope']['quote']},
                                                                          'say': '（合成）宿主的看图观察与修改方向写在这里'}, sid))
ss = store.load_session(sid)
print(json.dumps({'session': sid, 'log': log,
                  'ticket_workflow_has_stale_notes': any('不生成' in (w.get('text') or '') for w in (g2 or {}).get('generation', {}).get('ticket', {}).get('workflow', [])),
                  'h1_candidate': {k: v for k, v in ss['aspects'].items() if k.startswith('排除:因为')},
                  'h1_next': (h1 or {}).get('next')}, ensure_ascii=False, indent=1))
