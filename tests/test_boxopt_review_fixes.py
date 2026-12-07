"""box-opt：二号独立审核 dev11 N3c 的需修项 (a)、建议 (b)/PERMIT，以及上一轮 N3-3 / N3-4 建议。只走公开入口（CLI）。
/workspace/hex-review/N3c/REVIEW.md、/workspace/hex-review/N3/REVIEW.md。"""
import pytest

from test_dev11_n1b4_ask_first_model import VISION, Cli, _draft
from test_dev11_n3_locks import BRIEF6, CORR, SIX, _start, _user_locks

V6 = {**VISION, 'lock': [{'what': q, 'quote': q} for q in SIX]}


def rv(cli, t):
    return cli.turn({'user': t, 'intent': {'reply': 'revise', 'quote': t}})


def _six(tmp_path):
    cli = Cli(tmp_path)
    _start(cli, BRIEF6)
    o = cli.turn({'vision': V6})
    assert o['ok'], o.get('errors')
    return cli


def _quotes(o):
    return [x['quote'] for x in _user_locks(o)]


# (a) lock_hits 只取最高分、共同词过半
def test_unlock_cat_paw_does_not_unlock_no_people(tmp_path):
    cli = _six(tmp_path)
    rv(cli, '不要出现猫爪')
    rv(cli, '猫爪那条不用锁了')
    o = cli.turn({'vision': {**V6, 'unlock': [{'what': '不要出现猫爪', 'quote': '猫爪那条不用锁了'}]}})
    assert o['ok'], o.get('errors')
    q = _quotes(o)
    assert '不要出现人' in q and '不要出现猫爪' not in q, q
    assert any('已解开用户锁' in w and '不要出现猫爪' in w for w in o.get('warnings') or []), o.get('warnings')


def test_exact_unlock_does_not_drag_background_wall(tmp_path):
    cli = _six(tmp_path)
    rv(cli, '背景再亮一点')
    rv(cli, '亮一点那条不用锁了')
    o = cli.turn({'vision': {**V6, 'unlock': [{'what': '背景再亮一点', 'quote': '亮一点那条不用锁了'}]}})
    assert o['ok'], o.get('errors')
    q = _quotes(o)
    assert '背景墙浅绿色' in q and '背景再亮一点' not in q, q


def test_pending_unlock_removes_only_the_matching_one(tmp_path):
    cli = Cli(tmp_path)
    _start(cli, BRIEF6)
    rv(cli, '背景再亮一点')
    rv(cli, '人物再大一点')
    rv(cli, '亮一点那条不用锁了')
    o = cli.turn({'vision': V6})
    q = _quotes(o)
    assert '人物再大一点' in q and '背景再亮一点' not in q, q


def test_tie_is_rejected_with_candidates(tmp_path):
    cli = _six(tmp_path)
    rv(cli, '背景再亮一点')
    rv(cli, '背景那块不用锁了')
    o = cli.turn({'vision': {**V6, 'unlock': [{'what': '背景', 'quote': '背景那块不用锁了'}]}})
    assert o.get('ok') is False
    e = ' '.join(o.get('errors') or [])
    assert '同时对上了' in e and '背景墙浅绿色' in e and '背景再亮一点' in e, e


# (b) 弱备注措辞
def test_weak_note_says_reference_not_tool(tmp_path):
    from test_dev11_n1b4c_weak_model_note import _draft_after
    from test_dev11_n1b4b_rework import _asked_style_and_model
    cli = Cli(tmp_path)
    _asked_style_and_model(cli, '用 iPhone 拍出来那种感觉')
    t = _draft_after(cli)
    assert '你提到的「iPhone」我当作画面参照；出图模型还没定' in t, t
    assert '当成你用来出图的工具' not in t


# PERMIT：放开的话不当纠正
@pytest.mark.parametrize('reply', ['背景不用保留，你看着办', '颜色不用守，随便', '趴着那条随便吧', '那条可以放开了'])
def test_release_sentences_make_no_new_lock(tmp_path, reply):
    cli = Cli(tmp_path)
    o = _start(cli)
    d = _draft(cli, o)
    assert d['ok'], d.get('errors')
    o1 = rv(cli, CORR)
    n = len(_user_locks(o1))
    o2 = rv(cli, reply)
    assert len(_user_locks(o2)) == n, _quotes(o2)


# N3-3：同一处方向相反的新纠正替换旧的；无关的两条都留
def test_contradicting_correction_supersedes(tmp_path):
    cli = _six(tmp_path)
    rv(cli, '背景再亮一点')
    o = rv(cli, '背景太亮了，暗一点')
    q = _quotes(o)
    assert '背景太亮了，暗一点' in q and '背景再亮一点' not in q, q
    assert any('替换' in w for w in o.get('warnings') or [])
    assert '替换' not in (o.get('user_text') or '')


def test_control_unrelated_corrections_both_stay(tmp_path):
    cli = _six(tmp_path)
    rv(cli, '背景再亮一点')
    o = rv(cli, '猫再大一点')
    q = _quotes(o)
    assert '背景再亮一点' in q and '猫再大一点' in q, q


# N3-4：部分原话重交不重复；复述最多 5 条
def test_partial_quote_resubmit_does_not_duplicate(tmp_path):
    cli = Cli(tmp_path)
    o = _start(cli)
    d = _draft(cli, o)
    assert d['ok'], d.get('errors')
    rv(cli, CORR)
    o = cli.turn({'vision': {**VISION, 'lock': VISION['lock'] + [{'what': '猫要趴着，不要蜷成一团', 'quote': '猫要趴着，不要蜷成一团'}]}})
    assert o['ok'], o.get('errors')
    # 审核二号 A（Q7）：宿主只引了前半句——整句纠正照样补回（后半句「背景墙改成浅绿色」不能静默丢掉），并提醒宿主
    qs = _quotes(o)
    assert any('背景墙改成浅绿色' in q for q in qs), qs
    assert any('漏了用户的锁' in w and '背景墙改成浅绿色' in w for w in o.get('warnings', [])), o.get('warnings')


def test_resubmit_containing_the_whole_old_quote_is_not_duplicated(tmp_path):
    """N3-4 的本意：宿主交的那条整段包含旧锁原话时，算同一条，不重复补。"""
    cli = Cli(tmp_path)
    o = _start(cli)
    assert _draft(cli, o)['ok']
    rv(cli, CORR)
    o = cli.turn({'vision': {**VISION, 'lock': VISION['lock'] + [{'what': '猫的姿势和背景墙', 'quote': CORR}]}})
    assert o['ok'], o.get('errors')
    assert sum('趴着' in x for x in _quotes(o)) == 1, _quotes(o)


def test_recap_lists_at_most_five():
    from hexagent import harness
    t = harness.vision_text({'line': '一句话', 'feeling': '安心', 'explore': [], 'lock': [{'what': f'第{i}条'} for i in range(8)]})
    assert '第4条' in t and '第5条' not in t and '等 8 条' in t, t


def test_owner_review_in_loop_not_echoed_to_user(monkeypatch):
    """box-opt P1-3：生图循环里用户本人的评价，不再对他复述“记下了…HEX 没有看图…”，只回给宿主。"""
    from test_a6_round6 import _issue_ticket
    from conftest import ok
    t = _issue_ticket(monkeypatch)
    ok({'outcome': {'ticket': t['hash'], 'status': 'completed', 'evidence': 'operator_log', 'artifacts': [{'label': 'G2.png'}]}})
    out = ok({'user': '背景好了，猫还是太大', 'review': {'receipt': 'o1', 'verdict': 'partial', 'quote': '背景好了，猫还是太大', 'reviewer': 'owner',
                                                    'kept': [{'what': '背景', 'quote': '背景好了'}],
                                                    'fix': [{'what': '猫更小', 'quote': '猫还是太大'}]}})
    assert 'HEX 没有看图' not in out.get('user_text', '') and '记下了这次的评价' not in out.get('user_text', '')
    assert 'HEX 没有看图' in out['review_note']


def test_wallpaper_draft_states_minimum_size():
    """s2 复测：电脑壁纸只写了画幅 16:9，没写尺寸（客户实测出了 1280×720）。"""
    from hexagent import engine
    s = {'aspects': {'用途': {'value': '电脑壁纸'}}, 'brief': '冬天晚上的小镇，拿来当电脑壁纸'}
    assert '1920×1080' in engine.size_note(s, '16:9') and '1080×1920' in engine.size_note(s, '9:16')
    assert engine.size_note({'aspects': {}, 'brief': '做张海报'}, '3:4') == ''


def test_flow_head_replay_expectations_match_derivation():
    """box-opt：旧记录里登记的“说明标题换成普通话”变化，必须能由写死的逐字变换重新推出（不多不少）。"""
    import subprocess, sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    if not (root / 'records').exists():
        pytest.skip('archive records excluded in slim public repo')
    p = subprocess.run([sys.executable, 'tools/derive_expectations_boxopt.py', '--check'], cwd=root, capture_output=True, text=True, encoding='utf-8')
    assert p.returncode == 0 and '全部一致：True' in p.stdout, p.stdout + p.stderr
    from hexagent import render
    assert render.FLOW_HEAD == '【给你的说明】下面这几条不是画面内容，不用复制到出图工具里：' and '流程' not in render.FLOW_HEAD
