"""dev11 第 1 项（v4.2 B1）：用户可见文字里没有机器标记。先写、在 a9-dev10 上必须失败。
来源：proposed-tests/test_v42_four_items.py 的 item 1 部分（原样复制，ROOT 改为本仓库）。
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


# ------------------------------------------------------------------ item 1 · 可见机器标记
def test_item1_attachment_lines_show_no_internal_ref_ids(tmp_path):
    cli = Cli(tmp_path)
    cli.start(caps='search,open')
    # dev11 N1：第一步改成先问；这里测的是可见标记，用户直接说“别问了”跳过提问
    o = cli.turn({'user': '别问了，直接出稿', 'brief': {'set': SET, 'unclear': []},
                  'refs': [{'src': 'https://www.pinterest.com/pin/123456/', 'found_by': 'host_search', 'query': '橘猫 窗台 晨光', 'seen': 'page_text',
                            'why': '对上清晨窗光的安静感', 'takeaways': ['侧窗光从左边来'], 'role': '色光', 'use': 'inspiration', 'not_take': '不借猫和家具'}]})
    o = _draft(cli, o, attachments=[{'ref': 'r1', 'use': '只借窗光方向和留白比例'}])
    assert o['ok'], o.get('errors')
    assert not re.search(r'\[r\d+\]', o['user_text']), o['user_text']


@pytest.mark.parametrize('say', ['按 order.step=ask_or_draft，先问一项（hex_turn 返回 {"ok": true}）。',
                                 '下面是 user_text：先定光。'])
def test_item1_host_say_with_machine_words_never_reaches_user(tmp_path, say):
    cli = Cli(tmp_path)
    cli.start()
    o = cli.turn({'brief': {'set': SET, 'unclear': []}, 'ask': ASK, 'say': say})
    # 两种合规结果都接受：拒收（ok=false），或可见文字里没有机器标记
    assert (not o.get('ok')) or not MARKER.search(o['user_text']), o.get('user_text')


def test_item1_real_a8_host_notes_do_not_leak_markers(tmp_path):
    notes = [{'kind': 'generation', 'text': '仅提交未确认文字提案，本轮到此，不再出图。HEX_NO_GEN=1，原生 image_generation 已禁用。'},
             {'kind': 'memory', 'text': '沿用 seq9 单张范围，不写长期口味。'},
             {'kind': 'reference_usage', 'text': '沿用会话 r1–r4 的参考用途与既有来源记录。'}]
    cli = Cli(tmp_path)
    cli.start()
    o = cli.turn({'brief': {'set': SET, 'unclear': []}})
    o = _draft(cli, o, notes=notes)
    assert (not o.get('ok')) or not MARKER.search(o['user_text']), o.get('user_text')


def test_b1_host_reference_numbers_shown_as_plain_words(tmp_path):
    """宿主说明里写 r1–r2：用户看到的是“参考1–2”，不是内部编号（a7 当初保留编号是为了和附件行对上，现在两边一起改）。"""
    cli = Cli(tmp_path)
    cli.start(caps='search,open')
    ref = {'found_by': 'host_search', 'query': '橘猫 窗台 晨光', 'seen': 'page_text', 'why': '对上清晨窗光的安静感',
           'takeaways': ['侧窗光从左边来'], 'role': '色光', 'use': 'inspiration', 'not_take': '不借猫和家具'}
    # dev11 N1：第一步改成先问；这里测的是可见标记，用户直接说“别问了”跳过提问
    o = cli.turn({'user': '别问了，直接出稿', 'brief': {'set': SET, 'unclear': []},
                  'refs': [dict(ref, src='https://www.pinterest.com/pin/123456/'), dict(ref, src='https://www.pinterest.com/pin/654321/')]})
    o = _draft(cli, o, attachments=[{'ref': 'r1', 'use': '只借窗光方向'}, {'ref': 'r2', 'use': '只借留白比例'}],
               notes=[{'kind': 'reference_usage', 'text': '沿用会话 r1–r2 的参考用途。'}])
    assert o['ok'], o.get('errors')
    t = o['user_text']
    assert not MARKER.search(t), t
    assert '沿用会话 参考1–2 的参考用途' in t and '- 参考1：https://www.pinterest.com/pin/123456/：只借窗光方向' in t, t


def test_b1_rejection_tells_host_which_words(tmp_path):
    """拒收时告诉宿主是哪几个词，宿主才能改；这段错误只给宿主看，不进 user_text。"""
    cli = Cli(tmp_path)
    cli.start()
    o = cli.turn({'brief': {'set': SET, 'unclear': []}, 'ask': ASK, 'say': '按 order.step 先问一项。'})
    assert not o['ok'] and 'user_text' not in o
    assert any('order.step' in e for e in o['errors']), o['errors']


@pytest.mark.skipif(not (ROOT / 'records').exists(), reason='archive records excluded in slim public repo')
def test_b1_replay_expectations_match_derivation(tmp_path):
    """旧记录里登记的 B1-REF 变化，必须能由写死的逐字变换重新推出（不多不少）。"""
    p = subprocess.run([PY, 'tools/derive_expectations_dev11.py', '--check'], cwd=ROOT, env=_env(tmp_path),
                       capture_output=True, text=True, encoding='utf-8')
    assert p.returncode == 0 and '全部一致：True' in p.stdout, p.stdout + p.stderr
