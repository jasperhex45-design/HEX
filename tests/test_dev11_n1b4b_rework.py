"""dev11 N1B4b：2 号评审退回 N1+B4 的三处。先写、在 dev11-snap-N1B4 上跑一遍记下改前状态（标 control 的是对照）。
1) 上一轮同时问了模型和风格，用户只答了风格（「暗调、暖一点」）：不能把这句记成模型备注；模型仍是缺口，两轮内会再问；草稿照常请他报模型。
   只有这句话确实在说模型（提到 HEX 认识的模型、有“模型/工具/平台/出图用/生成器…”这类词、或一个 HEX 不认识的英文产品名）才记模型备注。
2) models.selection('我以前用过 flux 但不喜欢，这次 qwen') → 选 qwen，flux 记为“以前用过”。
3) 全链路：先按工单问完，再出稿，附件行里没有 [r1] / r1 这类内部编号。
只走公开入口（`python3 -m hexagent` CLI）。HEX_AGENT_ROOT 指定被测的 hex-agent 目录。"""
import json, re, subprocess

import pytest

from test_dev11_n1b4_ask_first_model import (BRIEF, MARKER, MODEL_Q, PY, ROOT, SET, Cli, _draft, _env, _round)

STYLE_Q = {'aspect': '风格', 'q': '这几种画面里，哪一种最接近你想要的？',
           'options': ['暗调：只亮一处、四周压暗', '明亮：大面积浅色、对比弱', '奶油色：低饱和暖白'], 'why': '风格决定光的软硬、色彩的数量和构图的松紧'}
REF = {'found_by': 'host_search', 'query': '橘猫 窗台 晨光', 'seen': 'page_text', 'why': '对上清晨窗光的安静感',
       'takeaways': ['侧窗光从左边来'], 'role': '色光', 'use': 'inspiration', 'not_take': '不借猫和家具'}


def _asked_style_and_model(cli, answer, caps='', refs=None):
    cli.start(caps=caps)
    first = {'brief': {'set': SET, 'unclear': []}}
    if refs:
        first['refs'] = refs
    cli.turn(first)
    o = cli.turn({'ask': [STYLE_Q, MODEL_Q]})
    assert o['ok'], o.get('errors')
    return cli.turn({'user': answer, 'intent': {'reply': 'question', 'quote': answer}})


def _asp(o):
    return [q['aspect'] for q in (o.get('next') or {}).get('suggested_ask') or []]


# ------------------------------------------------------------------ 1) 只答了风格，不是模型备注
STYLE_ONLY = ['暗调、暖一点', '要清新一点的，别太花', '像 Wes Anderson 那种对称的画面']


@pytest.mark.parametrize('answer', STYLE_ONLY)
def test_b4b_style_only_answer_is_not_a_model_note_and_model_is_asked_again(tmp_path, answer):
    cli = Cli(tmp_path)
    o = _asked_style_and_model(cli, answer)
    assert o['ok'], o.get('errors')
    assert 'model_note' not in o, o.get('model_note')
    assert '模型' in (o['next'].get('gaps') or []), o['next'].get('gaps')
    assert o['order']['step'] == 'ask_first' and '模型' in _asp(o), (o['order']['step'], _asp(o))


@pytest.mark.parametrize('answer', STYLE_ONLY[:1])
def test_b4b_style_only_answer_draft_still_offers_model_rewrite(tmp_path, answer):
    cli = Cli(tmp_path)
    _asked_style_and_model(cli, answer)
    o = _round(cli, '情绪', '看到这张图时想让人有什么感觉？', ['安静放松', '俏皮热闹'], '安静放松')   # 第二轮（宿主没再问模型）
    assert o['order']['step'] == 'draft', o['order']
    d = _draft(cli, o)
    assert d['ok'], d.get('errors')
    assert '不需要你再提供' not in d['user_text'] and answer not in d['user_text'].split('【提示词】')[0], d['user_text']
    assert '告诉我你用哪个模型' in d['user_text'], d['user_text']


# ------------------------------------------------------------------ 1) 对照：确实在说模型的回答仍记成模型备注
MODEL_TALK = ['模型的话我本地有一个，朋友帮我配的，叫不上名字',
              '我一般在一个网页版的平台上出图，具体叫什么忘了',
              '我用 FooGen 出图',
              '我本地有个叫 MossDiffusion 的，先用它吧',
              '我电脑上有 ComfyUI，装了 Flux dev 和 SDXL，还有个 Qwen-Image，显卡是 4090']


@pytest.mark.parametrize('answer', MODEL_TALK)
def test_b4b_control_model_talk_is_still_a_model_note(tmp_path, answer):
    cli = Cli(tmp_path)
    o = _asked_style_and_model(cli, answer)
    assert (o.get('model_note') or {}).get('quote') == answer, o.get('model_note')
    assert '模型' not in (o['next'].get('gaps') or []) and '模型' not in _asp(o)


# ------------------------------------------------------------------ 2) “以前用过 X，这次 Y”
def _selection(text):
    code = 'import json,sys\nfrom hexagent import models\nprint(json.dumps(models.selection(sys.argv[1])))'
    p = subprocess.run([PY, '-c', code, text], cwd=ROOT, env=_env(ROOT), capture_output=True, text=True, encoding='utf-8')
    return json.loads(p.stdout)


@pytest.mark.parametrize('text,picked,past', [
    ('我以前用过 flux 但不喜欢，这次 qwen', 'qwen-image', 'flux'),
    ('之前用过 Midjourney，这回用 flux', 'flux', 'midjourney'),
    ('用过 midjourney，现在要 qwen', 'qwen-image', 'midjourney'),
])
def test_b4b_used_before_then_this_time(text, picked, past):
    sel = _selection(text)
    assert sel['selected'] and sel['selected'][0] == picked, sel
    assert past in sel.get('past', []) and not sel['ambiguous'], sel


def test_b4b_engine_used_before_then_this_time_picks_the_new_model(tmp_path):
    cli = Cli(tmp_path)
    o = _asked_style_and_model(cli, '我以前用过 flux 但不喜欢，这次 qwen')
    assert (o['understood'].get('模型') or {}).get('value') == 'qwen-image', o['understood']
    assert 'model_note' not in o


def test_b4b_control_explicit_veto_with_used_before_still_not_selected():
    """对照：明确否定照旧（「不要用 flux」不会因为加了“用过”而被当成选择）。"""
    sel = _selection('不要用 flux')
    assert sel['selected'] is None and 'flux' in sel['negated'] and 'flux' not in sel.get('past', []), sel


# ------------------------------------------------------------------ 3) 全链路：先问完再出稿，附件行没有内部参考编号
def test_b4b_full_chain_ask_rounds_then_draft_attachments_have_no_ref_ids(tmp_path):
    cli = Cli(tmp_path)
    refs = [dict(REF, src='https://www.pinterest.com/pin/123456/'), dict(REF, src='https://www.pinterest.com/pin/654321/')]
    o = _asked_style_and_model(cli, '暖一点的清晨窗光，模型用通用写法就行', caps='search,open', refs=refs)
    assert o['ok'], o.get('errors')
    if o['order']['step'] != 'draft':                                   # 工单还要问：再答一轮
        o = _round(cli, '情绪', '看到这张图时想让人有什么感觉？', ['安静放松', '俏皮热闹'], '安静放松')
    assert o['order']['step'] == 'draft' and o['order'].get('rubric'), o['order']
    d = _draft(cli, o, attachments=[{'ref': 'r1', 'use': '只借窗光方向'}, {'ref': 'r2', 'use': '只借留白比例'}])
    assert d['ok'], d.get('errors')
    t = d['user_text']
    assert not re.search(r'\[r\d+\]', t) and not MARKER.search(t), t
    lines = [x for x in t.splitlines() if x.startswith('- 参考')]
    assert len(lines) == 2 and not any(re.search(r'(?<![A-Za-z0-9])r\d', x) for x in lines), lines
