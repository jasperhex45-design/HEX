"""dev17（用户 2026-11-13 02:32「晚上你就先修流程吧」）：
A 出图后、给用户看之前过 3 票关卡；票不齐 = 未验证；标杆必须同题；输了退回重做（次数有上限），用完就不给用户看。
B 「ok / 不错 / 你定 / 继续吧」不算确认这张图；确认要落在已经给用户看过的那张图上，并记下关卡结论。"""
import os

import pytest
from PIL import Image

from conftest import ok, rejected
from hexagent import aesthetic, store
from test_a9_dev6_loop import codex_home   # noqa: F401
from test_a9_dev9_harness import checks
from test_boxopt_aesthetic import CONCEPT, MAIN, PROMPT, VISION, _draft, on, start   # noqa: F401

def votes(win=True, n=3):
    """按这张图当前的拼图交票：…L 候选在左、…R 候选在右；win=False 两种顺序都输。"""
    ids = [p['id'] for p in aesthetic.gate_order(store.load_session())['pairs']]
    return {i: [('左' if i.endswith('L') == win else '右')] * n for i in ids}


def WIN():
    return votes(True)


def LOSE():
    return votes(False)


def img(path, color):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', (64, 96), color).save(path)
    return str(path)


@pytest.fixture
def bench(home):
    img(home / 'approved' / '人像' / 'face.png', 'blue')          # 别的题材：不拿来比
    img(home / 'approved' / 'zzz-root.png', 'green')               # 根目录没分题材：不再拿来比
    return img(home / 'approved' / '海报' / 'liked.png', 'red')


def generated(out, home, n=1):
    p = img(home / 'out' / f'v{n}.png', (10 * n, 20, 30))
    return ok({'outcome': {'ticket': out['generation']['ticket']['draft_id'], 'status': 'completed', 'evidence': 'host_observed',
                           'artifacts': [{'label': f'v{n}.png', 'path': p}]}})


def to_inspect(home):
    start(preview=True)
    ok({'vision': {**VISION, **CONCEPT}})
    ok({'refs': [MAIN]})
    return generated(ok({'draft': _draft()}), home)


def inspect(gate, verdict='show'):
    return ok({'inspect': {'checks': checks(), 'verdict': verdict, 'gate': gate}})


# ---------------------------------------------------------------- A
def test_gate_compares_only_with_same_subject_benchmarks(codex_home, home, bench, preview_enabled):
    o = to_inspect(home)['order']
    g = o['gate']
    assert o['step'] == 'inspect' and g['status'] == 'ready' and g['votes'] == 3 and [p['id'][-3:] for p in g['pairs']] == ['b1L', 'b1R']
    assert all(os.path.isfile(p['image']) for p in g['pairs'])
    assert inspect(WIN())['inspect']['gate']['against'] == ['liked.png']   # 只有「海报」那张：人像和根目录的图都没进来


def test_good_image_passes_the_gate_and_is_shown(codex_home, home, bench, preview_enabled):
    to_inspect(home)
    assert 'inspect.gate' in rejected({'inspect': {'checks': checks(), 'verdict': 'show'}})   # 不交票不收
    out = inspect(WIN())
    assert out['inspect']['show_image'] and out['inspect']['gate']['status'] == 'pass'
    assert '没输给参考' in out['user_text']
    ok({'user': '确认'})
    c = store.load_session()['confirmed']
    assert c['gate'] == 'pass' and c['image'] == store.load_session()['receipts'][-1]['id']


def test_missing_votes_are_unverified_not_passed_not_failed(codex_home, home, bench, preview_enabled):
    to_inspect(home)
    v = WIN()
    v[next(i for i in v if i.endswith('R'))] = ['右', '右']
    out = inspect(v)
    g = out['inspect']['gate']
    assert g['status'] == 'unverified' and 'b1R' in g['why'] and out['inspect']['show_image'] and out['inspect']['verdict'] == 'show'
    assert '没能和参考比完' in out['user_text'] and '没输给参考' not in out['user_text']


def test_losing_image_is_redone_once_then_blocked(codex_home, home, bench, preview_enabled):
    to_inspect(home)
    out = inspect(LOSE())
    assert out['inspect']['auto_redo'] and not out['inspect']['show_image'] and out['order']['step'] == 'auto_redo'
    assert 'user_text' not in out and any('并排比输了' in p for p in out['order']['problems'])
    old = votes(True)
    out = generated(ok({'draft': _draft(PROMPT + '人物占画面三分之二。')}), home, 2)
    assert out['order']['step'] == 'inspect' and out['order']['gate']['status'] == 'ready'
    assert 'inspect.gate' in rejected({'inspect': {'checks': checks(), 'verdict': 'show', 'gate': old}})   # 上一张图的票交不到这张上
    out = inspect(LOSE())
    assert out['inspect']['auto_redo'] is False and out['inspect']['show_image'] is False   # 重做上限到了：不再重抽，也不给看
    assert '不拿给你看' in out['user_text']
    out = ok({'user': '确认'})
    assert out['user_reply_is'] == 'ambiguous' and not store.load_session()['confirmed'] and '还没给你看过' in out['user_text']


def test_a_gate_verdict_cannot_be_washed_by_inspecting_again(codex_home, home, bench, monkeypatch, preview_enabled):
    monkeypatch.setattr(store, 'limit', lambda k, d=None: 0 if k == 'max_auto_redo' else d)   # 没有重做额度：输了直接拦
    to_inspect(home)
    assert inspect(LOSE())['inspect']['show_image'] is False
    assert '结论不改' in rejected({'inspect': {'checks': checks(), 'verdict': 'show', 'gate': {}}})
    assert ok({'user': '确认'})['user_reply_is'] == 'ambiguous' and not store.load_session()['confirmed']
    s = store.load_session()   # 同一张图换个回执重交（supersedes）也洗不掉
    ok({'outcome': {'ticket': s['generation']['draft_id'], 'status': 'completed', 'evidence': 'host_observed', 'supersedes': s['receipts'][-1]['id'],
                    'artifacts': [{'label': 'v1.png', 'path': s['receipts'][-1]['artifacts'][0]['path']}]}})
    assert '结论不改' in rejected({'inspect': {'checks': checks(), 'verdict': 'show', 'gate': WIN()}})


def test_votes_are_tied_to_the_benchmark_content(codex_home, home, bench, preview_enabled):
    to_inspect(home)
    old = WIN()
    img(home / 'approved' / '海报' / 'liked.png', 'yellow')   # 标杆换了内容：旧票作废
    assert 'inspect.gate' in rejected({'inspect': {'checks': checks(), 'verdict': 'show', 'gate': old}})


def test_technique_common_mistakes_still_only_warn(codex_home, home, bench, preview_enabled):
    to_inspect(home)
    out = ok({'inspect': {'checks': checks(), 'verdict': 'show', 'gate': WIN(), 'fails_seen': ['字压脸']}})
    assert out['inspect']['show_image'] and any('字压脸' in w for w in out['warnings'])


def test_no_benchmark_no_gate_claim(codex_home, home, preview_enabled):
    out = to_inspect(home)
    assert 'gate' not in out['order']
    out = ok({'inspect': {'checks': checks(), 'verdict': 'show'}})
    assert out['inspect']['show_image'] and '参考' not in out['user_text']


# ---------------------------------------------------------------- B
@pytest.mark.parametrize('said', ['继续吧', 'ok', '不错', '你定'])
def test_vague_replies_do_not_approve_even_if_host_says_confirm(codex_home, home, bench, said, preview_enabled):
    to_inspect(home)
    inspect(WIN())
    out = ok({'user': said, 'intent': {'reply': 'confirm', 'quote': said}})
    assert out['user_reply_is'] != 'confirm' and not store.load_session()['confirmed'] and not out.get('delivery')


def test_confirm_before_the_image_is_shown_does_not_approve(codex_home, home, bench, preview_enabled):
    to_inspect(home)   # 图出了，还没过关卡、没给用户看
    out = ok({'user': '确认'})
    assert out['user_reply_is'] == 'ambiguous' and not store.load_session()['confirmed']
