"""dev11 N3d：2 号审 N3b+N1B4d+N3c 的三处（探针 /workspace/hex-review/N3c/probes）。先写、在 dev11-snap-N3c 上跑一遍记下改前状态。
1) lock_hits 太宽：只有一个共同两字词就算对上。改成打分（互相包含=1；否则共同两字词占解锁话的比例，要过半），只取最高分；
   最高分并列时：宿主 unlock 拒收并列出候选原话；vision 之前的解锁一条不删、提醒宿主交 vision 后用 unlock 指明。真正解开时提醒宿主「已解开用户锁：「…」」。
2) 弱备注那句改成「你提到的「X」我当作画面参照；出图模型还没定，提示词先按通用写法——你用哪个模型告诉我，我按它的写法改」。
3) PERMIT 加「随便/你看着办/你定/看着来/其他照旧/别的不变」。只走公开入口（CLI）。"""
import json

import pytest

from test_dev11_n1b4_ask_first_model import VISION, Cli, _draft, _round
from test_dev11_n1b4b_rework import _asked_style_and_model
from test_dev11_n3_locks import BRIEF6, SIX, _start, _user_locks


def rv(cli, t):
    return cli.turn({'user': t, 'intent': {'reply': 'revise', 'quote': t}})


def _session(tmp_path, sid):
    return json.loads((tmp_path / 'sessions' / f'{sid}.json').read_text(encoding='utf-8'))


def _six(cli):
    o = cli.turn({'vision': {**VISION, 'lock': [{'what': q, 'quote': q} for q in SIX]}})
    assert o['ok'], o.get('errors')


def _quotes(o):
    return [x['quote'] for x in _user_locks(o)]


# ------------------------------------------------------------------ 1) 只取最高分、要过半
def test_n3d_unlock_cat_paw_does_not_unlock_no_people(tmp_path):
    cli = Cli(tmp_path)
    _start(cli, BRIEF6)
    _six(cli)
    rv(cli, '不要出现猫爪')
    rv(cli, '猫爪那条不用锁了')
    o = cli.turn({'vision': {**VISION, 'lock': [{'what': q, 'quote': q} for q in SIX],
                             'unlock': [{'what': '不要出现猫爪', 'quote': '猫爪那条不用锁了'}]}})
    assert o['ok'], o.get('errors')
    assert '不要出现人' in _quotes(o) and '不要出现猫爪' not in _quotes(o), _quotes(o)
    assert '已解开用户锁：「不要出现猫爪」' in ' '.join(o.get('warnings') or []), o.get('warnings')


def test_n3d_exact_unlock_does_not_drag_other_locks(tmp_path):
    cli = Cli(tmp_path)
    _start(cli, BRIEF6)
    _six(cli)
    rv(cli, '背景再亮一点')
    rv(cli, '亮一点那条不用锁了')
    o = cli.turn({'vision': {**VISION, 'lock': [{'what': q, 'quote': q} for q in SIX],
                             'unlock': [{'what': '背景再亮一点', 'quote': '亮一点那条不用锁了'}]}})
    assert o['ok'], o.get('errors')
    assert '背景墙浅绿色' in _quotes(o) and '背景再亮一点' not in _quotes(o), _quotes(o)


def test_n3d_pending_unlock_only_removes_the_best_match(tmp_path):
    cli = Cli(tmp_path)
    sid = cli.start(brief=BRIEF6)['session']
    cli.turn({'user': '别问了，直接出稿', 'brief': {'set': [], 'unclear': []}})
    rv(cli, '背景再亮一点')
    rv(cli, '人物再大一点')
    o = rv(cli, '亮一点那条不用锁了')
    assert [x['quote'] for x in _session(tmp_path, sid).get('pending_locks') or []] == ['人物再大一点']
    assert '已解开用户锁：「背景再亮一点」' in ' '.join(o.get('warnings') or []), o.get('warnings')
    assert '已解开' not in (o.get('user_text') or '')


def test_n3d_unrelated_what_sharing_one_word_is_rejected(tmp_path):
    cli = Cli(tmp_path)
    _start(cli, BRIEF6)
    _six(cli)
    rv(cli, '颜色再暖一点')
    rv(cli, '外套那条不用锁了')
    o = cli.turn({'vision': {**VISION, 'lock': [{'what': q, 'quote': q} for q in SIX],
                             'unlock': [{'what': '外套颜色', 'quote': '外套那条不用锁了'}]}})
    assert o.get('ok') is False and '对不上' in ' '.join(o.get('errors') or []), o


# ------------------------------------------------------------------ 1) 最高分并列
def test_n3d_tie_on_vision_unlock_is_rejected_with_candidates(tmp_path):
    cli = Cli(tmp_path)
    _start(cli, BRIEF6)
    _six(cli)
    rv(cli, '背景再亮一点')
    rv(cli, '背景那条不用锁了')
    o = cli.turn({'vision': {**VISION, 'lock': [{'what': q, 'quote': q} for q in SIX],
                             'unlock': [{'what': '背景', 'quote': '背景那条不用锁了'}]}})
    assert o.get('ok') is False, o
    e = ' '.join(o.get('errors') or [])
    assert '同时对上' in e and '「背景墙浅绿色」' in e and '「背景再亮一点」' in e, e
    o = cli.turn({'vision': {**VISION, 'lock': [{'what': q, 'quote': q} for q in SIX]}})    # 被拒那轮没改会话
    assert '背景墙浅绿色' in _quotes(o) and '背景再亮一点' in _quotes(o), _quotes(o)


def test_n3d_tie_on_pending_unlock_deletes_none_and_tells_host(tmp_path):
    cli = Cli(tmp_path)
    sid = cli.start(brief=BRIEF6)['session']
    cli.turn({'user': '别问了，直接出稿', 'brief': {'set': [], 'unclear': []}})
    rv(cli, '背景再亮一点')
    rv(cli, '背景换成浅绿')
    o = rv(cli, '背景那条不用锁了')
    assert [x['quote'] for x in _session(tmp_path, sid).get('pending_locks') or []] == ['背景再亮一点', '背景换成浅绿']
    w = ' '.join(o.get('warnings') or [])
    assert '「背景再亮一点」' in w and '「背景换成浅绿」' in w and 'unlock' in w, w


# ------------------------------------------------------------------ 2) 弱备注的说法
def test_n3d_weak_note_line_says_reference_not_tool(tmp_path):
    cli = Cli(tmp_path)
    _asked_style_and_model(cli, '用 iPhone 拍出来那种感觉')
    o = _round(cli, '情绪', '看到这张图时想让人有什么感觉？', ['安静放松', '俏皮热闹'], '安静放松')
    d = _draft(cli, o)
    assert d['ok'], d.get('errors')
    t = d['user_text']
    assert '你提到的「iPhone」我当作画面参照；出图模型还没定，提示词先按通用写法——你用哪个模型告诉我，我按它的写法改' in t, t
    assert '当成你用来出图的工具' not in t and '不需要你再提供' not in t


# ------------------------------------------------------------------ 3) PERMIT
@pytest.mark.parametrize('reply', ['背景不用保留，你看着办', '颜色不用守，随便', '构图不用保留，其他照旧'])
def test_n3d_unlock_plus_permit_phrase_is_not_locked(tmp_path, reply):
    cli = Cli(tmp_path)
    o = _start(cli)
    assert _draft(cli, o)['ok']
    o = rv(cli, reply)
    assert reply not in _quotes(o), _quotes(o)
