"""用 a3 安装包（不是 a4）生成一份“a3 格式”的合成状态，用于迁移测试。
- 第一轮（run2）的两条方向是合成重建的：方向 1 的光/色按测试报告里 t-8179ca 的文字反推；会话开场原话取自测试者的 repro 脚本。
- run3 两次请求、run4 请求的 payload 原样取自测试者提供的 exact-hex-turn-requests-run3-run4.json（真实 Codex 宿主发出的请求）。
- 这不是测试者保留的真实状态；只是同一份代码、同样输入下得到的同构状态。"""
import json, sys
from hexagent import engine
P = json.load(open(sys.argv[1], encoding='utf-8'))
log = []
def call(name, fn):
    try:
        out = fn(); log.append({'step': name, 'ok': True, 'out_keys': sorted(out)})
    except engine.Reject as e:
        log.append({'step': name, 'ok': False, 'errors': e.errors})
s = engine.start('我想做一张蔚来 EP9 汽车海报，有东方意境。', ['search', 'open'], 'SYNTHETIC a3 fixture generator')
sid = s['session']
DIRS = [{'name': '空山藏锋', 'picture': '车停在临水石台，远山位于背景。', 'light': '阴天柔光，车身只留一条清晰的轮廓高光。',
         'color': '墨灰、雾白，少量冷青。', 'composition': '车位于下方，天空保留留白。', 'fits': '呼应「东方意境」'},
        {'name': '岩隙天光', 'picture': '车停在两片石壁中间。', 'light': '顶部窄束硬光照亮车头。', 'color': '暖金高光与深褐岩壁。',
         'composition': '竖向石壁夹景，车头正对镜头。', 'fits': '呼应「东方意境」'}]
call('run2-directions(合成)', lambda: engine.turn({'directions': DIRS}, sid))
call('run3-req1(真实请求原样)', lambda: engine.turn(P['run3_req1'], sid))
call('run3-req2(真实请求原样)', lambda: engine.turn(P['run3_req2'], sid))
call('run4-req(真实请求原样)', lambda: engine.turn(P['run4_req'], sid))
print(json.dumps({'session': sid, 'log': log}, ensure_ascii=False, indent=1))
