"""SYNTHETIC：用 a4 源码（未改动）生成一份“a4 格式、与真实会话同构”的状态，用来复现 Step E 的两次真实拒收。
- 真实材料：开场原话（来自真实 hex_status 的 brief）、run3/run4 请求（测试者提供）、D 阶段 HEX 渲染稿（反推出 body/avoid，hash 必须等于 08fbce1e619b824e）、
  r7–r9 的字段（取自真实 hex_status 输出）、用户原话片段（取自真实 hex_status 的 understood.quote）。
- 合成部分：run2 的两个方向；把上述用户原话片段拼成的 D 阶段用户消息；消息顺序。
- 这不是测试者保留的真实状态；会话编号也不同。"""
import copy, json, sys
from hexagent import engine
P = json.load(open(sys.argv[1], encoding='utf-8'))          # real_payloads.json
C = json.load(open(sys.argv[2], encoding='utf-8'))          # run4_canonical_a4.json
STATUS = json.load(open(sys.argv[3], encoding='utf-8'))[1]['result']['structuredContent']   # 真实 hex_status 输出
D_TXT = open(sys.argv[4], encoding='utf-8').read().split('\n')
log = []
def call(name, fn):
    try:
        out = fn(); log.append({'step': name, 'ok': True, 'user_text_head': (out.get('user_text') or '')[:60]}); return out
    except engine.Reject as e:
        log.append({'step': name, 'ok': False, 'errors': e.errors}); return None
s = engine.start(STATUS['brief'], ['search', 'open'], 'SYNTHETIC a4-format generator (round5)')
sid = s['session']
DIRS = [{'name': '空山藏锋', 'picture': '车停在临水石台，远山位于背景。', 'light': '阴天柔光，车身只留一条清晰的轮廓高光。',
         'color': '墨灰、雾白，少量冷青。', 'composition': '车位于下方，天空保留留白。', 'fits': '呼应「东方意境」'},
        {'name': '岩隙天光', 'picture': '车停在两片石壁中间。', 'light': '顶部窄束硬光照亮车头。', 'color': '暖金高光与深褐岩壁。',
         'composition': '竖向石壁夹景，车头正对镜头。', 'fits': '呼应「东方意境」'}]
call('run2-directions(合成)', lambda: engine.turn({'directions': DIRS}, sid))
call('run3-req1(真实请求原样)', lambda: engine.turn(P['run3_req1'], sid))
run4 = copy.deepcopy(C); run4.pop('forget')   # 新会话里没有 t-8179ca
call('run4(a4 契约改写版，去掉 forget)', lambda: engine.turn(run4, sid))
refs = {r['id']: r for r in STATUS['refs']}
r7, r8, r9 = (dict((k, v) for k, v in refs[i].items() if k not in ('id', 'seen_note')) for i in ('r7', 'r8', 'r9'))
U_D = ('官方渲染图也可以用，但标清来源，不冒充实拍。参考可以用多张不同角度互相补充，不要求一张照片把所有细节都拍全。'
       '重点是能帮助这张海报保持 EP9 的识别特征，不用为找一张完美参考无限拖延。本轮仍先不生成。')
ref2 = STATUS['refinements'][1]
ref2 = {k: ref2[k] for k in ('name', 'picture', 'light', 'color', 'composition', 'fits')}
call('D-1 用户消息(合成拼接真实原话片段)+r7–r9+细化', lambda: engine.turn({'user': U_D, 'refs': [r7, r8, r9], 'directions': [ref2]}, sid))
p3, p4 = D_TXT[2], D_TXT[3]
i = p4.index('画面中不出现：')
body = p3 + '\n' + p4[:i]
avoid = p4[i + len('画面中不出现：'):].rstrip('。').split('、')
dec = [{'aspect': '光', 'what': '侧后方云隙大面积柔光，前侧轻补', 'source': 'hex', 'why': '兼顾安静气氛和车身体积'},
       {'aspect': '色', 'what': '低饱和冷蓝灰车漆、中性深灰石台、冷青灰水面', 'source': 'hex', 'why': '以冷暖中性差异和明度层次避免灰平'},
       {'aspect': '构图', 'what': '完整车身置于下半部略偏右，占画面宽度68–72%', 'source': 'hex', 'why': '保留留白而保证EP9辨识度'}]
say = D_TXT[0]
out = call('D-2 草稿(由真实 D 渲染稿反推)', lambda: engine.turn({'draft': {'model': 'generic', 'prompt': body, 'aspect_ratio': '4:5',
                                                                     'prompt_lang': 'zh', 'avoid': avoid, 'decisions': dec}, 'say': say}, sid))
st = engine.status(sid)
from hexagent import store
ss = store.load_session(sid)
print(json.dumps({'session': sid, 'log': log, 'draft_hash': ss['drafts'][-1]['hash'] if ss['drafts'] else None,
                  'shown_seq': ss['drafts'][-1]['shown_seq'] if ss['drafts'] else None,
                  'rendered_equals_real_D': (out or {}).get('user_text') == '\n'.join(D_TXT).rstrip('\n'),
                  'hard_exclusions': {k: v['quote'] for k, v in ss['aspects'].items() if k.startswith('排除:')},
                  'r8_r9_found_by': [r['found_by'] for r in ss['refs'] if r['id'] in ('r8', 'r9')]}, ensure_ascii=False, indent=1))
