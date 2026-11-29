"""dev11 N3：用户的每句纠正当轮进锁定清单；用户原话的锁不限条数（安全上限 30）、不截断；HEX/宿主自己替用户锁的仍是 5 条 × 60 字。
用户 00:32 的决定：Q3（上面这些）、Q6（记下锁时不对用户说）、Q7（宿主漏交已锁的项：自动补回并提醒宿主，不拒收）。
先写、在 dev11-snap-N1B4c 上跑一遍记下改前状态（标 control 的是对照）。只走公开入口（CLI）。"""
import re

import pytest

from test_dev11_n1b4_ask_first_model import BRIEF, PROMPT, SET, VISION, Cli, _draft

SIX = ['我家橘猫', '猫要趴着', '背景墙浅绿色', '不要出现人', '光从左边窗户进来', '标题位置留在上方三分之一']
BRIEF6 = '帮我做一张我家橘猫的小红书封面，猫要趴着，背景墙浅绿色，不要出现人，光从左边窗户进来，标题位置留在上方三分之一'
LONGQ = '猫一定要是我家那只左耳缺一小块、尾巴尖有一撮白毛、眼睛是琥珀色、右前爪是白色袜子的橘猫，这四个特征都不能画错，画错了就不是它了，我会一眼看出来'
CORR = '不对，猫要趴着，不要蜷成一团；背景墙改成浅绿色'
GO = '别问了，直接出稿'          # 跳过开头提问（N1），这里测的是锁
LOCK_TALK = re.compile(r'记下了|以后不动|锁定|锁住|这条不动')


def _start(cli, brief=BRIEF):
    cli.start(brief=brief)
    return cli.turn({'user': GO, 'brief': {'set': SET, 'unclear': []}})


def _user_locks(o):
    return [x for x in (o.get('vision') or {}).get('lock') or [] if x.get('by') == 'user']


# ------------------------------------------------------------------ Q3：用户原话的锁不限 5 条、不截断
def test_n3_six_user_quoted_locks_are_accepted(tmp_path):
    cli = Cli(tmp_path)
    _start(cli, BRIEF6)
    o = cli.turn({'vision': {**VISION, 'lock': [{'what': q, 'quote': q} for q in SIX]}})
    assert o['ok'], o.get('errors')
    assert [x['quote'] for x in _user_locks(o)] == SIX


def test_n3_long_user_lock_is_kept_whole(tmp_path):
    cli = Cli(tmp_path)
    _start(cli, '帮我做一张我家橘猫的小红书封面。' + LONGQ)
    o = cli.turn({'vision': {**VISION, 'lock': [{'what': LONGQ, 'quote': LONGQ}]}})
    assert o['ok'], o.get('errors')
    x = _user_locks(o)[0]
    assert x['quote'] == LONGQ and x['what'] == LONGQ, x


def test_n3_31st_user_lock_is_capped_with_a_host_warning(tmp_path):
    items = [f'第{i}处细节要保留原样' for i in range(1, 32)]
    cli = Cli(tmp_path)
    _start(cli, '帮我做一张我家橘猫的小红书封面。' + '，'.join(items))
    o = cli.turn({'vision': {**VISION, 'lock': [{'what': q, 'quote': q} for q in items]}})
    assert o['ok'], o.get('errors')
    assert [x['quote'] for x in _user_locks(o)] == items[:30]
    w = ' '.join(o.get('warnings') or [])
    assert '30' in w and items[30] in w, w
    assert items[30] not in (o.get('user_text') or ''), o.get('user_text')


def test_n3_control_hex_own_locks_still_capped_at_5(tmp_path):
    cli = Cli(tmp_path)
    _start(cli)
    o = cli.turn({'vision': {**VISION, 'lock': [{'what': f'第{i}项结构', 'why': '偏了代价很大，先锁住'} for i in range(6)]}})
    assert o.get('ok') is False and '最多 5 项' in ' '.join(o.get('errors') or []), o


def test_n3_control_hex_own_lock_text_still_cut_to_60(tmp_path):
    cli = Cli(tmp_path)
    _start(cli)
    long_what = '产品的结构比例' * 12
    o = cli.turn({'vision': {**VISION, 'lock': [{'what': long_what, 'why': '偏了代价很大，先锁住' * 10}]}})
    assert o['ok'], o.get('errors')
    x = [x for x in o['vision']['lock'] if x['by'] == 'hex'][0]
    assert x['what'] == long_what[:60] and len(x['why']) == 80, x


# ------------------------------------------------------------------ Q3 + Q6：纠正当轮进锁定清单，不对用户说
def _after_correction(tmp_path, reply=CORR, intent='revise'):
    cli = Cli(tmp_path)
    o = _start(cli)
    d = _draft(cli, o)
    assert d['ok'], d.get('errors')
    return cli, d, cli.turn({'user': reply, 'intent': {'reply': intent, 'quote': reply}})


def test_n3_user_correction_is_locked_in_the_same_turn(tmp_path):
    _, _, o = _after_correction(tmp_path)
    assert o['ok'], o.get('errors')
    assert any(x.get('quote') == CORR for x in _user_locks(o)), o.get('vision')
    assert any(r['id'].startswith('k') and '趴着' in r['check'] for r in o['order'].get('rubric') or []), o['order'].get('rubric')


def test_n3_lock_is_not_announced_to_the_user(tmp_path):
    _, _, o = _after_correction(tmp_path)
    t = o.get('user_text') or ''
    assert not LOCK_TALK.search(t) and CORR not in t, t


def test_n3_control_confirm_or_question_is_not_locked(tmp_path):
    _, _, o = _after_correction(tmp_path, '确认', 'confirm')
    assert not any(x.get('quote') == '确认' for x in _user_locks(o)), o.get('vision')
    q = '这个光为什么从左边来？'
    _, _, o = _after_correction(tmp_path / 'q', q, 'question')
    assert not any(x.get('quote') == q for x in _user_locks(o)), o.get('vision')


# ------------------------------------------------------------------ Q7：宿主漏交已锁的项，自动补回并提醒宿主（不拒收）
def test_n3_host_dropped_lock_is_restored_with_a_host_warning(tmp_path):
    cli, _, _ = _after_correction(tmp_path)
    o = cli.turn({'vision': VISION})          # 宿主重交 vision，没带上用户刚说的纠正
    assert o['ok'], o.get('errors')
    assert any(x.get('quote') == CORR for x in _user_locks(o)), o.get('vision')
    w = ' '.join(o.get('warnings') or [])
    assert '补回' in w and '趴着' in w, w
    t = o.get('user_text') or ''
    assert CORR not in t and not LOCK_TALK.search(t), t


def test_n3_host_dropped_lock_is_restored_on_the_next_draft_too(tmp_path):
    cli, _, _ = _after_correction(tmp_path)
    o = cli.turn({'vision': VISION})          # 宿主重交 vision 漏了纠正
    rub = o['order'].get('rubric') or []
    assert any(r['id'].startswith('k') and '趴着' in r['check'] for r in rub), rub   # 下一版自检仍要守住这条


def test_n3_control_user_can_unlock_with_own_words(tmp_path):
    cli, _, _ = _after_correction(tmp_path)
    cli.turn({'user': '趴着那条不用锁了，蜷着也行', 'intent': {'reply': 'revise', 'quote': '趴着那条不用锁了'}})
    o = cli.turn({'vision': {**VISION, 'unlock': [{'what': CORR, 'quote': '趴着那条不用锁了'}]}})
    assert o['ok'], o.get('errors')
    assert not any(x.get('quote') == CORR for x in _user_locks(o)), o.get('vision')
    assert not any('不用锁了' in x.get('quote', '') for x in _user_locks(o)), o.get('vision')   # 解锁这句话本身不进锁
