"""a9-dev10 第三阶段：设计能力。

参考分工（负责哪一层、灵感还是执行、不借什么、反例）；去标签检查（无来源的雾、浅景深、相机型号）；
看图证据链（看到什么 → 造成什么 → 最小改法，一次最多 3 处）；修改方案“只改 / 必须保留”；连着两版没改好就停。
"""
import json

import pytest

from conftest import ok, rejected
from hexagent import engine, store
from test_a9_dev6_loop import codex_home   # noqa: F401
from test_a9_dev9_harness import SC, SC_FIX, VIS, VIS2, _draft, checks, image_done, poster


@pytest.fixture(autouse=True)
def harness_on(home, monkeypatch):
    monkeypatch.setenv('HEX_HARNESS', '1')


REF = {'src': '黄昏海边人像摄影', 'found_by': 'host_search', 'query': '黄昏 海边 低位暖光 人像', 'seen': 'none',
       'why': '对上「安静里带一点倔强的孤独感」', 'takeaways': ['低位暖光从侧后方来', '人物只占画面一侧']}


def fix_round(codex_home, keep=None, changes=None):
    poster(preview=True)
    image_done(ok({'draft': _draft(selfcheck=SC)}))
    ok({'inspect': {'checks': checks(), 'verdict': 'show'}})
    ok({'user': '人物太小了'})
    rv = {'problems': [{'what': '人物只占画面四分之一，第一眼看不到'}],
          'changes': changes or [{'what': '人物放大到占画面三分之二', 'why': '海报远看先看大形状'}]}
    if keep is not None:
        rv['keep'] = keep
    return rv


# ---------------------------------------------------------------- 参考分工
def test_new_refs_say_which_layer_they_own(codex_home):
    poster()
    err = rejected({'refs': [REF]})
    assert 'refs[0].role' in err and 'refs[0].use' in err and 'refs[0].not_take' in err
    out = ok({'refs': [{**REF, 'role': '色光', 'use': 'inspiration', 'not_take': '不借照片里的人物和服装'},
                       {'src': '满屏霓虹的赛博海报', 'found_by': 'host_knowledge', 'why': '反例：太吵，和安静的孤独感相反',
                        'takeaways': ['高饱和霓虹铺满'], 'anti': True}]})
    assert out['ok'] and not any('都负责' in w for w in out.get('warnings', []))


def test_two_refs_owning_the_same_layer_get_a_note(codex_home):
    poster()
    r = {**REF, 'role': '构图', 'use': 'execution', 'not_take': '不借人物'}
    out = ok({'refs': [r, {**r, 'src': '另一张海边人像'}]})
    assert any('都负责「构图」' in w for w in out['warnings'])


def test_ref_role_travels_with_the_attachment_into_the_ticket(codex_home, preview_enabled):
    poster(preview=True)
    ok({'refs': [{**REF, 'role': '色光', 'use': 'execution', 'not_take': '不借人物和服装'}]})
    out = ok({'draft': _draft(selfcheck=SC, attachments=[{'ref': 'r1', 'use': '单独附上，借它的黄昏色光'}])})
    a = out['generation']['ticket']['attachments'][0]
    assert a['role'] == '色光' and a['not_take'] == '不借人物和服装'


# ---------------------------------------------------------------- 去标签检查
def test_effects_without_a_source_get_a_soft_note(codex_home):
    poster()
    out = ok({'draft': _draft(VIS + '，浅景深，85mm', selfcheck=SC)})
    w = [x for x in out.get('warnings', []) if '没有来源' in x]
    assert w and '浅景深/焦外虚化' in w[0] and '相机/胶片型号' in w[0] and w[0].startswith(engine.SOFT_TAG)


def test_effects_with_a_reason_are_fine(codex_home):
    poster()
    d = _draft(VIS + '，浅景深', selfcheck=SC)
    d['decisions'] = d['decisions'] + [{'aspect': '景深', 'what': '浅景深', 'source': 'hex', 'why': '把海面虚掉，让人物先被看见'}]
    out = ok({'draft': d})
    assert not [x for x in out.get('warnings', []) if '没有来源' in x]


def test_strict_mode_rejects_unsourced_effects(codex_home, monkeypatch):
    monkeypatch.setenv('HEX_STRICT', '1')
    poster()
    assert '没有来源' in rejected({'draft': _draft(VIS + '，体积光穿过薄雾', selfcheck=SC)})


# ---------------------------------------------------------------- 看图证据链
def test_a_failed_check_needs_the_whole_judgement(codex_home, preview_enabled):
    poster(preview=True)
    image_done(ok({'draft': _draft(selfcheck=SC)}))
    half = [{**c, 'effect': '', 'fix': ''} if c['id'] == 'i-req' else c for c in checks('i-req')]
    assert 'effect（造成什么' in rejected({'inspect': {'checks': half, 'verdict': 'redo'}})
    many = [{**c, 'ok': False, 'note': '人物太小（' + c['id'] + '）', 'effect': '远看不成立', 'fix': '放大人物'} if c['id'] in ('i-req', 'i-flaw', 'i-text', 'i-action') else c
            for c in checks()]
    out = ok({'inspect': {'checks': many, 'verdict': 'redo'}})
    assert out['inspect']['failed'] == ['i-req', 'i-flaw', 'i-text', 'i-action']
    assert out['inspect']['selected_fixes'] == ['i-req', 'i-flaw', 'i-text']
    assert len(out['order']['problems']) == 3


def test_auto_redo_knows_what_already_works(codex_home, preview_enabled):
    poster(preview=True)
    image_done(ok({'draft': _draft(selfcheck=SC)}))
    out = ok({'inspect': {'checks': checks('i-req'), 'verdict': 'redo'}})
    o = out['order']
    assert o['step'] == 'auto_redo' and '人物放大到画面一半以上' in o['problems'][0]
    assert '没有明显瑕疵' in o['keep'] and '用户明说的要求，图里都做到了' not in o['keep'] and o['keep_note']


def test_same_problem_twice_stops_the_redraws(codex_home, home, preview_enabled):
    home.mkdir(parents=True, exist_ok=True)
    (home / 'config.json').write_text(json.dumps({'limits': {'max_auto_redo': 3}}), encoding='utf-8')
    poster(preview=True)
    image_done(ok({'draft': _draft(selfcheck=SC)}))
    assert ok({'inspect': {'checks': checks('i-req'), 'verdict': 'redo'}})['inspect']['auto_redo'] is True
    image_done(ok({'draft': _draft(VIS2, selfcheck=SC)}))
    out = ok({'inspect': {'checks': checks('i-req', '人物还是偏小'), 'verdict': 'redo'}})
    assert out['inspect']['auto_redo'] is False and out['inspect']['stuck'] == ['i-req']
    assert '连着两版都没改好' in out['user_text'] and '换个做法' in out['user_text']
    assert out['order']['wait'] is True
    out = ok({'revision': {
        'problems': [{'what': '人物还是偏小'}],
        'changes': [{'what': '换构图让人物靠近前景', 'why': '让面部在封面尺寸下可辨'}],
    }})
    assert out['order']['step'] == 'wait' and out['order']['image'] == 'o2'
    assert 'generation' not in out
    assert out['user_text'].endswith('修订方案已记录。')


# ---------------------------------------------------------------- 修改方案：只改 / 必须保留
def test_revision_says_what_stays_and_the_next_draft_keeps_it(codex_home, preview_enabled):
    rv = fix_round(codex_home, keep=[{'what': '海边黄昏的低位暖光', 'at': '低位暖光'}])
    out = ok({'revision': rv})
    assert '不动：海边黄昏的低位暖光' in out['user_text']
    err = rejected({'draft': _draft(VIS2.replace('低位暖光', '顶光'), selfcheck=SC_FIX)})   # dev11 N3：纠正进了锁，自检多 k1
    assert '要保留「海边黄昏的低位暖光」' in err
    ok({'draft': _draft(VIS2, selfcheck=SC_FIX)})
    assert store.load_session()['revisions'][-1]['applied']


def test_keep_must_point_at_the_current_prompt(codex_home, preview_enabled):
    rv = fix_round(codex_home, keep=[{'what': '冷蓝月光', 'at': '冷蓝月光'}])
    assert 'revision.keep[0].at' in rejected({'revision': rv})


def test_at_most_three_changes_per_round(codex_home, preview_enabled):
    ch = [{'what': f'改法{i}，具体做法', 'why': '解决看到的问题'} for i in range(4)]
    rv = fix_round(codex_home, changes=ch)
    assert '一次最多改 3 处' in rejected({'revision': rv})

