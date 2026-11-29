"""dev11 N3e：2 号审 N3d 的两处必修 + 两条建议（探针 /workspace/hex-review/N3d/probes）。先写、在 dev11-snap-N3d 上跑一遍记下改前状态。
1) 短锁被解锁话整个包住时直接满分，解错了锁：「我家橘猫趴着那条」解开主体「我家橘猫」；「人物红色外套那条」解开「红色」。
   改成：解锁话落在锁里 = 1；锁的原话落在解锁话里 = 锁长 ÷ 解锁话长。
2) 分句以「你定/也行」结尾就整句当放开，里面的新要求丢了：「背景不用保留，人物要大你定吧」「背景不用保留，换成海边也行」要入锁。
   「蜷着也行」「颜色你定」「标题随便」「红色你看着办」「其他照旧」仍算放开。
(a) vision 之前的解锁话一条都没对上：提醒宿主。(b) 宿主交的两条锁原话相同：只留一条。只走公开入口（CLI）。"""
import json

import pytest

from test_dev11_n1b4_ask_first_model import VISION, Cli, _draft
from test_dev11_n3_locks import BRIEF6, SIX, _start, _user_locks

V6 = {**VISION, 'lock': [{'what': q, 'quote': q} for q in SIX]}


def rv(cli, t):
    return cli.turn({'user': t, 'intent': {'reply': 'revise', 'quote': t}})


def _quotes(o):
    return [x['quote'] for x in _user_locks(o)]


def _pre_vision(cli, tmp_path):
    sid = cli.start(brief=BRIEF6)['session']
    cli.turn({'user': '别问了，直接出稿', 'brief': {'set': [], 'unclear': []}})
    return lambda: json.loads((tmp_path / 'sessions' / f'{sid}.json').read_text(encoding='utf-8'))


# ------------------------------------------------------------------ 1) 短锁被包住不再满分
def test_n3e_short_subject_lock_inside_unlock_text_is_not_unlocked(tmp_path):
    cli = Cli(tmp_path)
    _start(cli, BRIEF6)
    assert cli.turn({'vision': V6})['ok']
    rv(cli, '猫要趴着那条不用锁了')
    o = cli.turn({'vision': {**V6, 'unlock': [{'what': '我家橘猫趴着那条', 'quote': '猫要趴着那条不用锁了'}]}})
    assert o.get('ok') is False and '对不上' in ' '.join(o.get('errors') or []), o   # 不猜：拒收，宿主改写
    o = cli.turn({'vision': V6})
    assert '我家橘猫' in _quotes(o) and '猫要趴着' in _quotes(o), _quotes(o)


def test_n3e_short_color_lock_inside_unlock_text_loses_to_the_real_one(tmp_path):
    cli = Cli(tmp_path)
    _start(cli, BRIEF6)
    assert cli.turn({'vision': V6})['ok']
    rv(cli, '红色')
    rv(cli, '人物要穿红色外套')
    rv(cli, '红色外套那条不用锁了')
    o = cli.turn({'vision': {**V6, 'unlock': [{'what': '人物红色外套那条', 'quote': '红色外套那条不用锁了'}]}})
    assert o['ok'], o.get('errors')
    assert '红色' in _quotes(o) and '人物要穿红色外套' not in _quotes(o), _quotes(o)


# ------------------------------------------------------------------ 2) 放开词前面带新要求，照常入锁
@pytest.mark.parametrize('reply', ['背景不用保留，人物要大你定吧', '背景不用保留，换成海边也行'])
def test_n3e_permit_clause_with_new_requirement_is_locked(tmp_path, reply):
    cli = Cli(tmp_path)
    _start(cli, BRIEF6)
    assert cli.turn({'vision': V6})['ok']
    o = rv(cli, reply)
    assert reply in _quotes(o), _quotes(o)


@pytest.mark.parametrize('reply', ['趴着那条不用锁了，蜷着也行', '背景不用保留，颜色你定', '背景不用保留，标题随便',
                                   '背景不用保留，红色你看着办', '背景不用保留，其他照旧'])
def test_n3e_control_short_permit_clause_still_not_locked(tmp_path, reply):
    cli = Cli(tmp_path)
    o = _start(cli)
    assert _draft(cli, o)['ok']
    o = rv(cli, reply)
    assert reply not in _quotes(o), _quotes(o)


# ------------------------------------------------------------------ (a) vision 之前没对上：提醒宿主
def test_n3e_pre_vision_unlock_matching_nothing_warns_host(tmp_path):
    cli = Cli(tmp_path)
    sess = _pre_vision(cli, tmp_path)
    rv(cli, '背景再亮一点')
    o = rv(cli, '那个不用锁了')
    assert [x['quote'] for x in sess().get('pending_locks') or []] == ['背景再亮一点']
    w = ' '.join(o.get('warnings') or [])
    assert '「那个不用锁了」' in w and '没对上' in w, o.get('warnings')
    assert '没对上' not in (o.get('user_text') or '')


# ------------------------------------------------------------------ (b) 原话相同的锁只留一条
def test_n3e_host_locks_with_identical_quote_are_kept_once(tmp_path):
    cli = Cli(tmp_path)
    _start(cli, BRIEF6)
    o = cli.turn({'vision': {**VISION, 'lock': [{'what': '背景墙浅绿色', 'quote': '背景墙浅绿色'},
                                                {'what': '墙要浅绿', 'quote': '背景墙浅绿色'}]}})
    assert o['ok'], o.get('errors')
    assert _quotes(o).count('背景墙浅绿色') == 1, _quotes(o)
