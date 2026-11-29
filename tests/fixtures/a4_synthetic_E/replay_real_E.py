"""把真实 Step E 的两次 hex_turn 请求原样（只把 session 换成合成会话编号）提交给某个版本的 HEX，并与真实输出逐字比较。"""
import json, sys
from hexagent import engine, __version__
REQ = json.load(open(sys.argv[1], encoding='utf-8')); OUT = json.load(open(sys.argv[2], encoding='utf-8')); sid = sys.argv[3]
turns = [(r, o) for r, o in zip(REQ, OUT) if r['params']['name'] == 'hex_turn']
res = []
for r, o in turns:
    real = o['result']['structuredContent']
    try:
        got = engine.turn(r['params']['arguments']['payload'], sid)
    except engine.Reject as e:
        got = engine.reject_body(e)
    res.append({'id': r['id'], 'version': __version__, 'got_ok': got['ok'], 'got_errors': got.get('errors'), 'got_retry': got.get('retry'),
                'real_errors': real.get('errors'), 'errors_identical_to_real': got.get('errors') == real.get('errors'),
                'retry_identical_to_real': got.get('retry') == real.get('retry')})
print(json.dumps(res, ensure_ascii=False, indent=1))
