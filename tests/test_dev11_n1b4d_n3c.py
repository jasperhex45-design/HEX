"""dev11 N1B4d + N3c：2 号审 N1B4c/N3 退回的三处（探针见 /workspace/hex-review/N3/probes）。先写、在 dev11-snap-N3b 上跑一遍记下改前状态。
N1B4d：「用 X 出」只在「出图/出片」时算强证据；「用C4D出来那种塑料感」这类风格参照是弱备注（草稿里可见、可纠正）。
N3c-1：句子里带「不用保留/别锁」但还有别的纠正时照常入锁；只有整句都在解锁才跳过。
N3c-2：unlock 按包含/共同两字词匹配（和 vision 之前的解锁同一个判断）；一条都对不上就拒收并列出现有用户锁的原话；刚解锁的不再被当成“漏交”补回。
只走公开入口（CLI）。"""
import pytest

from test_dev11_n1b4_ask_first_model import VISION, Cli, _draft, _round
from test_dev11_n1b4b_rework import _asked_style_and_model
from test_dev11_n3_locks import CORR, _start, _user_locks


def _draft_after(cli):
    o = _round(cli, '情绪', '看到这张图时想让人有什么感觉？', ['安静放松', '俏皮热闹'], '安静放松')
    d = _draft(cli, o)
    assert d['ok'], d.get('errors')
    return d['user_text']


# ------------------------------------------------------------------ N1B4d
@pytest.mark.parametrize('answer,name', [('用C4D出来那种塑料感', 'C4D'), ('想要用Cinema4D出的那种质感', 'Cinema4D')])
def test_n1b4d_use_x_chu_style_reference_is_weak(tmp_path, answer, name):
    cli = Cli(tmp_path)
    o = _asked_style_and_model(cli, answer)
    assert (o.get('model_note') or {}).get('weak') is True, o.get('model_note')
    t = _draft_after(cli)
    assert '不需要你再提供' not in t and f'你提到的「{name}」我当作画面参照；出图模型还没定' in t, t


@pytest.mark.parametrize('answer', ['我想用 SD 跑', '用 foo 出图就行', '用 FooGen 生成', '用 Bar 出片'])
def test_n1b4d_control_use_x_to_run_stays_strong(tmp_path, answer):
    cli = Cli(tmp_path)
    o = _asked_style_and_model(cli, answer)
    mn = o.get('model_note') or {}
    assert mn.get('quote') == answer and not mn.get('weak'), mn


# ------------------------------------------------------------------ N3c-1
def _after(tmp_path, reply):
    cli = Cli(tmp_path)
    o = _start(cli)
    assert _draft(cli, o)['ok']
    return cli, cli.turn({'user': reply, 'intent': {'reply': 'revise', 'quote': reply}})


@pytest.mark.parametrize('reply', ['人物太小了，背景不用保留', '原来的构图不用保留，改成竖版'])
def test_n3c_correction_with_an_unlock_word_is_still_locked(tmp_path, reply):
    _, o = _after(tmp_path, reply)
    assert any(x.get('quote') == reply for x in _user_locks(o)), o.get('vision')


@pytest.mark.parametrize('reply', ['趴着那条不用锁了，蜷着也行', '那条不用保留了'])
def test_n3c_control_pure_unlock_is_not_locked(tmp_path, reply):
    _, o = _after(tmp_path, reply)
    assert not any(x.get('quote') == reply for x in _user_locks(o)), o.get('vision')


# ------------------------------------------------------------------ N3c-2
UNL = '趴着那条不用锁了，蜷着也行'


def _locked_then_user_unlocks(tmp_path):
    cli, o = _after(tmp_path, CORR)
    assert any(x.get('quote') == CORR for x in _user_locks(o))
    cli.turn({'user': UNL, 'intent': {'reply': 'revise', 'quote': UNL}})
    return cli


@pytest.mark.parametrize('what', ['猫要趴着', '趴着那条', CORR])
def test_n3c_unlock_matches_by_containment_and_is_not_restored(tmp_path, what):
    cli = _locked_then_user_unlocks(tmp_path)
    o = cli.turn({'vision': {**VISION, 'unlock': [{'what': what, 'quote': '趴着那条不用锁了'}]}})
    assert o['ok'], o.get('errors')
    assert not any(x.get('quote') == CORR for x in _user_locks(o)), o.get('vision')
    assert '漏了' not in ' '.join(o.get('warnings') or []), o.get('warnings')
    assert not any('趴着' in r['check'] for r in o['order'].get('rubric') or [] if r['id'].startswith('k'))
    o = cli.turn({'vision': VISION})                                        # 之后再交 vision：也不会补回
    assert not any(x.get('quote') == CORR for x in _user_locks(o)), o.get('vision')


def test_n3c_unlock_that_matches_nothing_is_rejected_with_the_current_locks(tmp_path):
    cli = _locked_then_user_unlocks(tmp_path)
    o = cli.turn({'vision': {**VISION, 'unlock': [{'what': '天空的颜色', 'quote': '趴着那条不用锁了'}]}})
    assert o.get('ok') is False, o
    e = ' '.join(o.get('errors') or [])
    assert 'unlock' in e and CORR in e and '我家橘猫' in e, e


def test_n3c_control_unlock_does_not_touch_other_user_locks(tmp_path):
    cli = _locked_then_user_unlocks(tmp_path)
    o = cli.turn({'vision': {**VISION, 'unlock': [{'what': '猫要趴着', 'quote': '趴着那条不用锁了'}]}})
    assert any(x.get('quote') == '我家橘猫' for x in _user_locks(o)), o.get('vision')
