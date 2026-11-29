"""dev11 N3b：还没有 vision 时用户的纠正（pending_locks）这条路径的直接测试。全走公开入口（CLI）；会话状态从 HEX_HOME/sessions 读（只读）。
先写、在 dev11-snap-N3 上跑一遍记下改前状态。"""
import json

from test_dev11_n1b4_ask_first_model import PROMPT, SET, VISION, DECISIONS, Cli, _selfcheck
from test_dev11_n3_locks import GO, LOCK_TALK, _user_locks

CORR = '不对，猫要趴着，背景墙改成浅绿色'
UNL = '趴着那条不用锁了'


def _session(tmp_path, sid):
    return json.loads((tmp_path / 'sessions' / f'{sid}.json').read_text(encoding='utf-8'))


def _pre_vision_correction(tmp_path, text=CORR):
    cli = Cli(tmp_path)
    sid = cli.start()['session']
    cli.turn({'user': GO, 'brief': {'set': SET, 'unclear': []}})
    o = cli.turn({'user': text, 'intent': {'reply': 'revise', 'quote': text}})
    return cli, sid, o


def test_n3b_correction_before_vision_goes_to_pending_same_turn(tmp_path):
    _, sid, o = _pre_vision_correction(tmp_path)
    assert o['ok'], o.get('errors')
    s = _session(tmp_path, sid)
    assert s.get('vision') is None
    assert [{k: x[k] for k in ('what', 'quote', 'by', 'from')} for x in s.get('pending_locks') or []] == \
        [{'what': CORR, 'quote': CORR, 'by': 'user', 'from': 'correction'}], s.get('pending_locks')
    t = o.get('user_text') or ''
    assert not LOCK_TALK.search(t) and CORR not in t, t


def test_n3b_pending_lock_is_merged_when_host_submits_vision_and_becomes_a_k_item(tmp_path):
    cli, sid, _ = _pre_vision_correction(tmp_path)
    o = cli.turn({'vision': VISION})                 # 宿主交 vision 时不知道这条纠正
    assert o['ok'], o.get('errors')
    assert any(x.get('quote') == CORR and x.get('from') == 'correction' for x in _user_locks(o)), o.get('vision')
    assert not _session(tmp_path, sid).get('pending_locks')
    w = ' '.join(o.get('warnings') or [])
    assert CORR in w and '并入' in w, w                # 告诉宿主：这是 vision 之前的纠正，HEX 并进来了（不是“你漏了”）
    t = o.get('user_text') or ''
    assert CORR not in t and not LOCK_TALK.search(t), t
    rub = o['order'].get('rubric') or []
    k = [r for r in rub if r['id'].startswith('k') and '趴着' in r['check']]
    assert k, rub
    bad = cli.turn({'draft': {'model': 'generic', 'prompt': PROMPT, 'aspect_ratio': '3:4', 'decisions': DECISIONS,
                              'selfcheck': [x for x in _selfcheck(rub) if x['id'] != k[0]['id']]}})
    assert bad.get('ok') is False and k[0]['id'] in ' '.join(bad.get('errors') or []), bad   # 下一版要自检这一项
    good = cli.turn({'draft': {'model': 'generic', 'prompt': PROMPT, 'aspect_ratio': '3:4', 'decisions': DECISIONS,
                               'selfcheck': _selfcheck(rub)}})
    assert good.get('ok'), good.get('errors')                                          # 带上这一项就通过


def test_n3b_host_dropped_merged_pending_lock_is_restored_with_warning(tmp_path):
    cli, _, _ = _pre_vision_correction(tmp_path)
    cli.turn({'vision': VISION})
    o = cli.turn({'vision': {**VISION, 'line': VISION['line'] + '，猫在画面下方'}})   # 宿主重交 vision，又没带上
    assert o['ok'], o.get('errors')
    assert any(x.get('quote') == CORR for x in _user_locks(o)), o.get('vision')
    w = ' '.join(o.get('warnings') or [])
    assert '补回' in w and CORR in w, w
    assert CORR not in (o.get('user_text') or '')


def test_n3b_unlock_phrase_before_vision_clears_the_pending_lock(tmp_path):
    cli, sid, _ = _pre_vision_correction(tmp_path)
    o = cli.turn({'user': UNL, 'intent': {'reply': 'revise', 'quote': UNL}})
    assert o['ok'], o.get('errors')
    s = _session(tmp_path, sid)
    assert not any(x.get('quote') == CORR for x in s.get('pending_locks') or []), s.get('pending_locks')
    assert not any(UNL in x.get('quote', '') for x in s.get('pending_locks') or [])     # 解锁这句本身也不进锁
    o = cli.turn({'vision': VISION})
    assert not any(x.get('quote') == CORR for x in _user_locks(o)), o.get('vision')


def test_n3b_control_unrelated_unlock_phrase_keeps_the_pending_lock(tmp_path):
    cli, sid, _ = _pre_vision_correction(tmp_path)
    cli.turn({'user': '标题那块不用保留', 'intent': {'reply': 'revise', 'quote': '标题那块不用保留'}})
    assert any(x.get('quote') == CORR for x in _session(tmp_path, sid).get('pending_locks') or [])
