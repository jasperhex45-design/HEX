"""dev11 第 2 项：N1 开头先问（最多两轮，问清模型和关键决定）+ B4 长句回答模型不被清空、不再追问。先写、在 dev11-snap-B2b 上必须失败（标 control 的除外）。
来源：proposed-tests/test_dev11_items123.py 的 N1 部分、test_v42_four_items.py 的 item 4 部分。用户 00:32 的决定：
Q1 软上限（两轮后 HEX 不再派提问工单，ask 校验的 3 轮上限不动）；Q2 不批准（ask 校验不加规则）→ “不再追问”只体现在工单/缺口里，
宿主硬要原样再问，ask 仍然收（见 control）。模型备注放在返回的 model_note 里（不是 understood 的一项，不动记账规则）。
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


DRAFTISH = ('draft', 'one_direction', 'revise', 'directions_or_draft')
ASKISH = ('ask', 'ask_range', 'ask_or_draft', 'ask_first')


# ================================================================== N1：开头先问，最多两轮，问清模型和关键决定
@pytest.mark.parametrize('caps', ['', 'search,open'])
def test_n1_first_step_after_understanding_is_asking_not_strongest_direction(tmp_path, caps):
    cli = Cli(tmp_path)
    cli.start(caps=caps)
    o = cli.turn({'brief': {'set': SET, 'unclear': []}})
    step = o['order']['step']
    assert step != 'one_direction' and step != 'research', (step, o['order'].get('how'))
    assert step in ASKISH and 'ask' in o['order']['submit'], o['order']
    asp = [q['aspect'] for q in o['next'].get('suggested_ask') or []]
    assert '模型' in asp, asp


def test_n1_first_ask_covers_model_even_when_subject_and_use_are_missing(tmp_path):
    cli = Cli(tmp_path)
    cli.start(brief='帮我出一张图')
    o = cli.turn({'brief': {'set': [], 'unclear': ['主体', '用途']}})
    asp = [q['aspect'] for q in o['next'].get('suggested_ask') or []]
    assert '模型' in asp and len(asp) <= 3, asp
    assert '风格不用问' not in (o['order'].get('how') or ''), o['order'].get('how')


def _round(cli, aspect, q, opts, answer):
    cli.turn({'ask': [{'aspect': aspect, 'q': q, 'options': opts, 'why': '它决定画面的' + aspect}]})
    return cli.turn({'user': answer, 'intent': {'reply': 'question', 'quote': answer},
                     'brief': {'set': [{'aspect': aspect, 'value': answer, 'source': 'user', 'quote': answer}], 'unclear': []}})


def test_n1_after_first_round_with_model_unknown_hex_asks_again(tmp_path):
    cli = Cli(tmp_path)
    cli.start(brief='帮我出一张图')
    cli.turn({'brief': {'set': [], 'unclear': ['主体', '用途']}})
    o = _round(cli, '主体', '画面里主要拍什么？', [], '我家橘猫')
    assert o['order']['step'] in ASKISH, o['order']
    assert '能合理默认就直接出稿' not in o['order']['goal'], o['order']['goal']
    assert '模型' in [q['aspect'] for q in o['next'].get('suggested_ask') or []]


def test_n1_after_two_rounds_hex_stops_asking_and_drafts(tmp_path):
    cli = Cli(tmp_path)
    cli.start(brief='帮我出一张图')
    cli.turn({'brief': {'set': [], 'unclear': ['主体', '用途']}})
    _round(cli, '主体', '画面里主要拍什么？', [], '我家橘猫')
    o = _round(cli, '用途', '这张图用在哪里？', ['小红书封面', '头像', '壁纸'], '小红书封面')
    assert o['order']['step'] == 'draft', o['order']
    assert not o['next'].get('suggested_ask')


def test_n1_control_two_round_limit_is_soft_ask_validation_unchanged(tmp_path):
    """control（Q1）：两轮之后 HEX 不再派提问工单，但宿主真要问第三轮，ask 照样收（3 轮上限不动）。"""
    cli = Cli(tmp_path)
    cli.start(brief='帮我出一张图')
    cli.turn({'brief': {'set': [], 'unclear': ['主体', '用途']}})
    _round(cli, '主体', '画面里主要拍什么？', [], '我家橘猫')
    _round(cli, '用途', '这张图用在哪里？', ['小红书封面', '头像', '壁纸'], '小红书封面')
    o = cli.turn({'ask': [{'aspect': '光', 'q': '想要哪种光？', 'options': ['清晨窗光', '夜晚台灯'], 'why': '光决定情绪'}]})
    assert o['ok'], o.get('errors')


def test_n1_control_delegate_still_skips_questions(tmp_path):
    cli = Cli(tmp_path)
    cli.start(brief='帮我做一张我家橘猫的小红书封面，你定吧，别问了')
    o = cli.turn({'brief': {'set': SET, 'unclear': []}})
    assert o['order']['step'] not in ASKISH, o['order']


# ================================================================== B4：长句回答模型题
def _asked_model(cli, brief=BRIEF):
    cli.start(brief=brief)
    return cli.turn({'brief': {'set': SET, 'unclear': ['用哪个模型']}, 'ask': [MODEL_Q]})


LONG = ['我本地有个叫 MossDiffusion 的模型，是朋友帮我在 ComfyUI 里配的，显卡 4090 跑得动，先用它吧',
        '我电脑上有 ComfyUI，装了 Flux dev 和 SDXL，还有个 Qwen-Image，显卡是 4090',
        '手上有 Midjourney 会员，电脑里 ComfyUI 装了 SDXL 和 Flux，还有 Qwen-Image，你看这张图哪个合适就用哪个']


@pytest.mark.parametrize('answer', LONG)
def test_b4_long_answer_is_kept_and_draft_does_not_ask_model_again(tmp_path, answer):
    cli = Cli(tmp_path)
    _asked_model(cli)
    o = cli.turn({'user': answer, 'intent': {'reply': 'question', 'quote': answer}})
    assert (o.get('model_note') or {}).get('quote') == answer, o.get('model_note')
    # 第二轮按工单问风格（不再问模型），用户答完后工单是出稿
    o = _round(cli, '风格', '这张封面想要哪种画面？', ['清晨窗光的安静摄影', '奶油色日系插画'], '清晨窗光的安静摄影')
    assert o['order']['step'] == 'draft', o['order']
    assert (o.get('model_note') or {}).get('quote') == answer      # 后面几轮也还在
    d = _draft(cli, o)
    assert d['ok'], d.get('errors')
    assert '告诉我你用哪个模型' not in d['user_text'], d['user_text']
    assert '不需要你再提供' in d['user_text']


@pytest.mark.parametrize('answer', LONG)
def test_b4_hex_does_not_suggest_asking_model_again(tmp_path, answer):
    cli = Cli(tmp_path)
    _asked_model(cli)
    o = cli.turn({'user': answer, 'intent': {'reply': 'question', 'quote': answer}})
    assert '模型' not in o['next'].get('gaps', []), o['next']
    assert '模型' not in [q['aspect'] for q in o['next'].get('suggested_ask') or []]
    assert not any('模型' in u for u in o['next'].get('unclear') or []), o['next'].get('unclear')


def test_b4_control_ask_validation_unchanged(tmp_path):
    """control（Q2 不批准）：宿主硬要原样再问模型题，ask 校验不拦（只是 HEX 不再建议问）。"""
    cli = Cli(tmp_path)
    _asked_model(cli)
    cli.turn({'user': LONG[1], 'intent': {'reply': 'question', 'quote': LONG[1]}})
    assert cli.turn({'ask': [MODEL_Q]})['ok']


def test_b4_picked_model_not_cleared_by_later_long_sentence(tmp_path):
    """用户开头就点了 Midjourney；后来一句长话里说“以前用 Midjourney”、又列了别的——模型不清空，只记成要问清的矛盾。"""
    cli = Cli(tmp_path)
    cli.start(brief='帮我做一张我家橘猫的小红书封面，用 Midjourney 出图')
    cli.turn({'brief': {'set': SET, 'unclear': []}})
    s = '其实我以前用 Midjourney，现在电脑上装了 ComfyUI，里面有 Flux dev 和 SDXL，显卡 4090，被画面吸引点开就行'
    o = cli.turn({'user': s, 'intent': {'reply': 'question', 'quote': s}})
    assert (o['understood'].get('模型') or {}).get('value') == 'midjourney', o['understood'].get('模型')
    assert any('Midjourney' in u or 'midjourney' in u for u in o['next'].get('unclear') or []), o['next'].get('unclear')


def test_b4_answered_model_not_cleared_when_user_lists_other_models(tmp_path):
    cli = Cli(tmp_path)
    _asked_model(cli)
    cli.turn({'user': '用 Flux', 'intent': {'reply': 'question', 'quote': '用 Flux'}})
    s = '对了我电脑里还装了 SDXL 和 Qwen-Image，显卡是 4090，跑得动'
    o = cli.turn({'user': s, 'intent': {'reply': 'question', 'quote': s}})
    assert (o['understood'].get('模型') or {}).get('value') == 'flux', o['understood'].get('模型')


def test_b4_control_explicit_veto_still_clears(tmp_path):
    """control：用户明说“不要用 Midjourney 了”，照旧撤掉（这是用户的否定，不是长句误伤）。"""
    cli = Cli(tmp_path)
    cli.start(brief='帮我做一张我家橘猫的小红书封面，用 Midjourney 出图')
    cli.turn({'brief': {'set': SET, 'unclear': []}})
    o = cli.turn({'user': '不要用 Midjourney 了', 'intent': {'reply': 'question', 'quote': '不要用 Midjourney 了'}})
    assert '模型' not in o['understood']


def test_b4_control_exact_user_sentence_keeps_flux(tmp_path):
    cli = Cli(tmp_path)
    _asked_model(cli)
    s = '我电脑上有 ComfyUI，装了 Flux dev 和 SDXL，还有个 Qwen-Image，显卡是 4090，平时主要用 Flux'
    o = cli.turn({'user': s, 'intent': {'reply': 'question', 'quote': s}})
    assert (o['understood'].get('模型') or {}).get('value') == 'flux'
    assert '模型' not in o['next'].get('gaps', []) and not o.get('model_note')


def test_b4_control_delegate_answer_to_model_question_is_not_a_model_note(tmp_path):
    """对照（实现时补的守卫，修复后加的测试）：用户对模型题只说“你定吧”，不当成模型备注。"""
    cli = Cli(tmp_path)
    _asked_model(cli)
    o = cli.turn({'user': '你定吧'})
    assert o['ok'] and 'model_note' not in o, o.get('model_note')
