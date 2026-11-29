"""用 MCP（stdio）跑一段完整会话：说明支持 MCP 的宿主可以不拼命令行、直接把 HEX 当工具调用。
宿主一侧的判断由这个脚本写死（不是模型实时生成）；用户一侧是模拟的。
流程里包含：改需求后旧版作废、旧版上的「确认」不算、出新版后确认、长期口味先问再记、模型直接改口味库被拒。
用法：HEX_HOME=… HEX_TRANSCRIPT=… python tools/mcp_session_demo.py
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEC = [{'aspect': '画面文字', 'what': '标题「周末市集」', 'source': 'user', 'quote': '周末市集', 'at': '写着「周末市集」'},
       {'aspect': '光', 'what': '午后阳光从左上斜照', 'source': 'hex', 'why': '午后侧光让帆布和水果有立体感', 'at': '午后阳光从左上方斜照'},
       {'aspect': '色调', 'what': '暖黄、浅绿，阴影偏淡', 'source': 'hex', 'why': '周末出门的轻松感', 'at': '暖黄和浅绿为主，阴影偏淡'},
       {'aspect': '构图', 'what': '摊位斜线从左下到右上，上方四分之一留天空放标题', 'source': 'hex', 'why': '斜线带出纵深，标题区干净',
        'at': '摊位排成一条斜线从左下延伸到右上'}]
BODY = ('一张周末市集的竖版海报：午后阳光从左上方斜照进一排白色帆布摊位，摊位上摆着水果、鲜花和手作陶器，'
        '前景是一筐橙子，远处有三两个逛市集的人。暖黄和浅绿为主，阴影偏淡。摊位排成一条斜线从左下延伸到右上，'
        '上方四分之一是干净的浅蓝天空，写着「周末市集」，粗圆体，{color}')
DRAFT = {'model': 'gpt-image', 'model_why': '标题「周末市集」要直接画进图里，这类模型写字相对稳', 'aspect_ratio': '2:3',
         'prompt': BODY.format(color='深绿色'), 'decisions': DEC}
DRAFT2 = {**DRAFT, 'prompt': BODY.format(color='白色字带一圈细的深绿描边'),
          'decisions': DEC + [{'aspect': '标题颜色', 'what': '白色字带细深绿描边', 'source': 'user', 'quote': '标题改成白色的字',
                               'at': '白色字带一圈细的深绿描边'}]}
T = lambda payload: ('tools/call', {'name': 'hex_turn', 'arguments': {'payload': payload}})
STEPS = [
    ('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'mcp_session_demo', 'version': '2'}}),
    ('tools/call', {'name': 'hex_start', 'arguments': {'brief': '帮我做一张周末市集的海报，标题写着「周末市集」', 'host': 'MCP 演示脚本（宿主判断为预先写好）'}}),
    T({'user': '竖版，模型你帮我选', 'brief': {'set': [{'aspect': '画幅', 'value': '竖版', 'source': 'user', 'quote': '竖版', 'hard': True}], 'unclear': []},
       'draft': DRAFT}),
    T({'user': '标题改成白色的字'}),
    T({'user': '确认'}),                       # 旧版已作废：这句不算
    T({'draft': DRAFT2}),
    T({'user': '确认'}),
    T({'user': '不错，我一直喜欢这种暖黄的午后光', 'learn': [{'kind': 'prefer', 'aspect': '光', 'text': '暖黄的午后侧光',
                                                       'quote': '我一直喜欢这种暖黄的午后光', 'tags': []}]}),
    T({'user': '对'}),
    ('tools/call', {'name': 'hex_taste', 'arguments': {'action': 'edit', 'id': 'PLACEHOLDER', 'text': '冷白顶光'}}),  # 模型不能直接改口味库
]
import hashlib  # noqa: E402
sys.path.insert(0, str(ROOT))
from hexagent.text import compact  # noqa: E402
tid = 't-' + hashlib.sha1(('prefer|' + compact('暖黄的午后侧光')).encode('utf-8')).hexdigest()[:6]
STEPS[-1][1]['arguments']['id'] = tid
lines = [json.dumps({'jsonrpc': '2.0', 'id': i, 'method': m, 'params': p}, ensure_ascii=False) for i, (m, p) in enumerate(STEPS, 1)]
p = subprocess.run([sys.executable, '-m', 'hexagent', 'mcp'], cwd=ROOT, input='\n'.join(lines) + '\n',
                   capture_output=True, text=True, encoding='utf-8')
for line in p.stdout.splitlines():
    r = json.loads(line)
    res = r.get('result', {})
    sc = res.get('structuredContent')
    print(f"[{r['id']}]", 'serverInfo=' + json.dumps(res['serverInfo'], ensure_ascii=False) if 'serverInfo' in res else
          json.dumps({k: sc.get(k) for k in ('ok', 'user_reply_is', 'errors', 'pending_memory', 'learned') if k in sc}, ensure_ascii=False))
    if sc and sc.get('user_text'):
        print(sc['user_text'])
