"""dev11 第 5 项（v4.2 B2）：卡片模式下，交给宿主照发的文字不再重复列卡片里的选项。先写、在 dev11（B1 之后）上必须失败。
来源：proposed-tests/test_v42_four_items.py 的 item 2 部分（原样复制，ROOT 改为本仓库），另加几条边界用例。
They only use public entry points: the `python3 -m hexagent` CLI and the `hexagent mcp` stdio server.
Run:  cd <hex-agent> && HEX_NO_GEN=1 HEX_NO_ADAPTER=1 /usr/bin/python3 -m pytest -q -p no:cacheprovider <this dir>
HEX_AGENT_ROOT overrides which hex-agent tree is exercised (default: the box scratch copy run/src-dev10/hex-agent)."""
import json, os, re, subprocess, sys
from pathlib import Path
import pytest

ROOT = Path(os.environ.get('HEX_AGENT_ROOT', str(Path(__file__).resolve().parents[1])))
PY = sys.executable

BRIEF = '帮我做一张我家橘猫的小红书封面'
SET = [{'aspect': '用途', 'value': '小红书封面', 'source': 'user', 'quote': '小红书封面'},
       {'aspect': '主体', 'value': '我家橘猫', 'source': 'user', 'quote': '我家橘猫'}]
OPTS = ['清晨窗光：暖、软、安静', '午后逆光：毛发透亮', '夜晚台灯：暗调、只亮一处']
ASK = [{'aspect': '光', 'q': '这张封面想要哪种光？', 'options': OPTS, 'why': '光决定整张图的情绪和明暗'}]
MODEL_Q = {'aspect': '模型', 'q': '你手上有什么出图模型或工具？这次用哪个？',
           'options': ['FLUX', 'GPT 图像（ChatGPT 出图）', 'Midjourney', '你定吧'], 'why': '不同出图工具吃的提示词写法不一样，要按它来写'}
PROMPT = ('an orange tabby cat curled on a sunlit windowsill, soft morning side light from the left, '
          'large calm empty wall above for a title, warm cream and orange palette, 3:4 vertical')
VISION = {'feeling': '早上醒来那种慢慢的、软软的安心', 'line': '清晨侧光里蜷在窗台上的橘猫，上方大片安静的墙',
          'lock': [{'what': '我家橘猫', 'quote': '我家橘猫'}], 'vary': [{'what': '画幅', 'range': '3:4'}],
          'explore': [{'what': '窗外的天色'}], 'carrier': '物件'}
DECISIONS = [
    {'aspect': '光', 'what': '左侧清晨柔光', 'source': 'hex', 'why': '柔和的侧光让毛发有层次，也最像早上醒来的安心感', 'at': 'soft morning side light from the left'},
    {'aspect': '色', 'what': '奶油色加橘色', 'source': 'hex', 'why': '一主一辅的暖色让缩略图里橘猫最先被看到', 'at': 'warm cream and orange palette'},
    {'aspect': '构图', 'what': '上方大面积留白', 'source': 'hex', 'why': '小红书封面要给标题留一块干净区域', 'at': 'large calm empty wall above for a title'}]

# 呈现红线：用户可见文字里机器标记 = 0（围栏、令牌、字段名、阶段名、路径、JSON、报错原文）+ 内部编号
MARKER = re.compile(r'```|HEX_[A-Z_]+|HEX-|\[r\d+\]|(?<![A-Za-z0-9])r\d+(?:[–-]r\d+)?(?![A-Za-z0-9])|\bseq\d+\b|'
                    r'\b(?:order|brief|draft|retry|next)\.[a-z_]+\b|\b(?:hex_turn|user_text|ask_pack|references_used|image_generation)\b|'
                    r'\b(?:ask_or_draft|one_direction|ask_range)\b|\{\s*"|"ok"\s*:')
BTN_NOTICE = re.compile(r'(按钮|选择卡|卡片|点选|弹窗|弹出).{0,12}(不可用|用不了|没弹|没有弹|没出来|出不来|不支持|失败|没法|无法|没能)|'
                        r'(不可用|用不了|不支持|无法|没法).{0,8}(按钮|选择卡|卡片|点选)')
HOW_REPLY = re.compile(r'回复|回答|直接说|用自己的话|打字')


def _env(home):
    e = {k: v for k, v in os.environ.items() if not k.startswith('HEX_')}
    e.update({'HEX_AESTHETIC': '0',   # R42：这些旧用例测锁/提问，按 R41 以前的流程跑；审美关卡见 test_boxopt_aesthetic.py
              'HEX_NO_GEN': '1', 'HEX_NO_ADAPTER': '1', 'HEX_HOME': str(home), 'HOME': str(home), 'USERPROFILE': str(home),
              'CODEX_HOME': str(home / '.codex-none'), 'PYTHONIOENCODING': 'utf-8'})
    return e


class Cli:
    def __init__(self, home):
        self.home = home

    def __call__(self, *argv):
        p = subprocess.run([PY, '-m', 'hexagent', *argv], cwd=ROOT, env=_env(self.home), capture_output=True, text=True, encoding='utf-8')
        return json.loads(p.stdout)

    def start(self, brief=BRIEF, host='codex', caps=''):
        return self('start', '--brief', brief, '--host', host, '--caps', caps)

    def turn(self, payload):
        return self('turn', '--json', json.dumps(payload, ensure_ascii=False))


def _selfcheck(rubric):
    out = [{'id': x['id'], 'at': 'orange tabby cat curled on a sunlit windowsill', 'why': '缩略图里轮廓清楚，重点只有这一处，所以这样做'} for x in rubric or []]
    out += [{'id': 'v', 'at': 'orange tabby cat curled on a sunlit windowsill', 'why': '这一句直接落实视觉定位'}, {'id': 'k1', 'at': 'orange tabby cat'}]
    return out


def _draft(cli, prev, model='generic', **extra):
    d = {'model': model, 'prompt': PROMPT, 'aspect_ratio': '3:4', 'decisions': DECISIONS, 'selfcheck': _selfcheck((prev.get('order') or {}).get('rubric'))}
    d.update(extra)
    return cli.turn({'vision': VISION, 'draft': d})


def _mcp(home, elicit_reply, ask=None):
    """Real `hexagent mcp` stdio server; client declares elicitation and answers the card with `elicit_reply` (None = JSON-RPC error)."""
    p = subprocess.Popen([PY, '-m', 'hexagent', 'mcp'], cwd=ROOT, env=_env(home), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, encoding='utf-8', bufsize=1)
    n = [0]

    def send(m):
        p.stdin.write(json.dumps(m, ensure_ascii=False) + '\n'); p.stdin.flush()

    def req(method, params):
        n[0] += 1
        send({'jsonrpc': '2.0', 'id': n[0], 'method': method, 'params': params})
        while True:
            m = json.loads(p.stdout.readline())
            if m.get('method') == 'elicitation/create':
                send({'jsonrpc': '2.0', 'id': m['id'], 'error': {'code': -32601, 'message': 'not supported'}} if elicit_reply is None
                     else {'jsonrpc': '2.0', 'id': m['id'], 'result': elicit_reply})
                continue
            if m.get('id') == n[0]:
                return m['result'].get('structuredContent', m['result'])
    req('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {'elicitation': {}}, 'clientInfo': {'name': 'codex-mcp-client', 'version': 't'}})
    req('tools/call', {'name': 'hex_start', 'arguments': {'brief': BRIEF, 'host': 'codex'}})
    out = req('tools/call', {'name': 'hex_turn', 'arguments': {'payload': {'brief': {'set': SET, 'unclear': []}, 'ask': ask or ASK}}})
    p.stdin.close(); p.wait(timeout=10)
    return out


# ------------------------------------------------------------------ item 2 · 卡片模式下文字不重复列选项
@pytest.mark.parametrize('host,hosts_json', [
    ('claude', None),
    ('codex plan', {'hosts': {'codex-plan': {'label': 'Codex Plan', 'aliases': ['codex plan'], 'mode': 'native',
                                             'native': {'tool': 'request_user_input', 'max_questions': 3, 'min_options': 2, 'max_options': 3}}}}),
])
def test_item2_native_card_turn_does_not_also_hand_out_option_text(tmp_path, host, hosts_json):
    if hosts_json:
        (tmp_path / 'hosts.json').write_text(json.dumps(hosts_json, ensure_ascii=False), encoding='utf-8')
    cli = Cli(tmp_path)
    cli.start(host=host)
    o = cli.turn({'brief': {'set': SET, 'unclear': []}, 'ask': ASK})
    assert o['ask_pack']['mode'] == 'native'
    # 合同第 2 条：“返回里有 user_text 就原样发给用户”。卡片已经承载选项时，交给宿主照发的文字里不能再列一遍选项。
    to_send = o.get('user_text') or ''
    assert not any(opt in to_send for opt in OPTS), to_send


FREE_Q = {'aspect': '画面文字', 'q': '封面上要写什么标题？', 'options': [], 'why': '标题长短决定上方要留多大的空'}


def test_b2_native_text_keeps_say_and_free_questions_and_fallback_keeps_everything(tmp_path):
    """卡片之外的东西照样给用户：say、没有选项的自由回答题；工具不可用时退回的文字仍是完整的（含全部选项）。"""
    cli = Cli(tmp_path)
    cli.start(host='claude')
    o = cli.turn({'brief': {'set': SET, 'unclear': []}, 'ask': ASK + [FREE_Q], 'say': '先定两件事。'})
    p = o['ask_pack']
    assert p['mode'] == 'native' and p['plain_questions'] == ['封面上要写什么标题？']
    t = o['user_text']
    assert '先定两件事。' in t and '封面上要写什么标题？' in t and not any(x in t for x in OPTS), t
    assert all(x in p['fallback_text'] for x in OPTS) and '这张封面想要哪种光？' not in t   # 卡片里的问题本身也不在聊天里再问一遍
    assert '选项' in o['ask_result']['do'] and 'fallback_text' in o['ask_result']['do']


def test_b2_text_host_still_lists_options(tmp_path):
    """对照：只能发文字的宿主（codex 默认档案），选项照常写在 user_text 里。"""
    cli = Cli(tmp_path)
    cli.start(host='codex')
    o = cli.turn({'brief': {'set': SET, 'unclear': []}, 'ask': ASK})
    assert o['ask_pack']['mode'] == 'text' and all(x in o['user_text'] for x in OPTS)


def test_b2_native_host_with_no_card_question_falls_back_to_full_text(tmp_path):
    """对照：一个够做卡片的问题都没有时整轮走文字，user_text 不变。"""
    cli = Cli(tmp_path)
    cli.start(host='claude')
    o = cli.turn({'brief': {'set': SET, 'unclear': []}, 'ask': [FREE_Q]})
    assert o['ask_pack']['mode'] == 'text' and '封面上要写什么标题？' in o['user_text']


def test_b2_elicitation_answered_hands_out_no_text_to_send(tmp_path):
    """MCP 选择卡已经答完：返回里不再有要照发的 user_text（合同说有就发，会把问题和选项再发一遍）。"""
    out = _mcp(tmp_path, {'action': 'accept', 'content': {'choice1': OPTS[0]}})
    assert out['elicitation']['status'] == 'answered' and out['ask_result']['status'] == 'answered'
    assert not any(x in (out.get('user_text') or '') for x in OPTS), out.get('user_text')
