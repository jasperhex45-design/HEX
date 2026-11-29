"""a4：真实 Codex 宿主 run3/run4 暴露的 B01–B05。

数据来源（三类，别混淆）：
- REAL：tests/fixtures/a3_synthetic/real_payloads.json 里是测试者提供的真实 Codex 宿主请求 payload，原样使用；
- SYNTH：fixtures 的 a3 状态是用 a3 安装包 + 同样输入在沙盒里生成的同构状态（不是测试者保留的真实状态）；
- 其余是这里手写的合成用例。
"""
import copy
import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest

from conftest import ok, rejected
from hexagent import engine, mcp_server, store, taste

FIX = Path(__file__).parent / 'fixtures' / 'a3_synthetic'
REAL = json.loads((FIX / 'real_payloads.json').read_text(encoding='utf-8'))
SYNTH_SID = 'hx-20261108-144115-e4a0'
SCOPE_Q = '我选这次的方向不代表以后都喜欢这种风格，不要把它记成长期口味。'
DIRS = [{'name': '空山藏锋', 'picture': '车停在临水石台，远山位于背景。', 'light': '阴天柔光，车身只留一条清晰的轮廓高光。',
         'color': '墨灰、雾白，少量冷青。', 'composition': '车位于下方，天空保留留白。', 'fits': '呼应「东方意境」'},
        {'name': '岩隙天光', 'picture': '车停在两片石壁中间。', 'light': '顶部窄束硬光照亮车头。', 'color': '暖金高光与深褐岩壁。',
         'composition': '竖向石壁夹景，车头正对镜头。', 'fits': '呼应「东方意境」'}]


def tree_sha(d: Path) -> str:
    h = hashlib.sha256()
    for root, _, files in sorted(os.walk(d)):
        for f in sorted(files):
            p = Path(root) / f
            h.update(str(p.relative_to(d)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()


@pytest.fixture
def a3_copy(home):
    """把 a3 合成状态复制进临时 HEX_HOME（原件只读，测试结束校验没被改）。"""
    before = tree_sha(FIX / 'state')
    shutil.copytree(FIX / 'state', home)
    yield home
    assert tree_sha(FIX / 'state') == before


def run2_session():
    """a4 下重走 run2：开场原话 + 两个方向（SYNTH），之后直接送真实的 run3 请求。"""
    engine.start('我想做一张蔚来 EP9 汽车海报，有东方意境。', ['search', 'open'], 'test')
    ok({'directions': DIRS})


def canonical_run4():
    """宿主按 a4 契约改写后的 run4：user/refs/say/forget 原样，只改 B04/B05 需要的部分。"""
    p = copy.deepcopy(REAL['run4_req'])
    p['brief']['set'][3] = {'aspect': '偏好范围', 'source': 'user', 'quote': SCOPE_Q, 'meaning': '仅本次方向，不作为长期口味'}
    p['caps_update'] = {'add': ['see'], 'why': '用户这一轮发来两张图片附件，宿主能看到附件像素'}
    p['memory_scope'] = {'session_only': True, 'quote': SCOPE_Q}
    return p


# ---------------------------------------------------------------- B01
def test_b01_real_run3_pick_writes_no_long_term_taste():
    run2_session()
    out = ok(REAL['run3_req1'])
    s = store.load_session()
    assert s['picked']['index'] == 1 and s['selections'][0]['scope'] == 'session'
    assert taste.load()['entries'] == [] and 'learned' not in out and s['learned'] == []


def test_b01_pick_then_explicit_lasting_words_go_through_confirmation():
    run2_session()
    ok({'user': '第一个', 'pick': {'direction': 1, 'quote': '第一个'}})
    out = ok({'user': '以后做车的图都要这种冷青色', 'learn': [{'kind': 'prefer', 'text': '车类海报用冷青色调', 'quote': '以后做车的图都要这种冷青色'}]})
    assert '【要记住吗】' in out['user_text'] and taste.load()['entries'] == []
    out = ok({'user': '对'})
    assert taste.listing()[0]['status'] == 'active'


def test_b01_legacy_inferred_entry_not_hinted_nor_usable_as_history(a3_copy):
    e = taste.find(taste.load(), 't-8179ca')
    assert e['status'] == 'active' and taste.effective_status(e) == 'inferred'   # 文件没改，读的时候当推断
    assert taste.hints('EP9 汽车海报 海报')['personal'] == []
    rep = taste.migration_report()
    assert [x['id'] for x in rep['inferred_unconfirmed']] == ['t-8179ca']


# ---------------------------------------------------------------- B02
def test_b02_real_run3_req1_single_refinement_accepted():
    run2_session()
    out = ok(REAL['run3_req1'])
    s = store.load_session()
    ref = s['picked']['refinements'][0]
    assert ref['of'] == 1 and ref['name'].startswith('空山藏锋') and len(s['direction_batches']) == 1
    assert '【细化方案】' in out['user_text'] and s['aspects']['画幅']['quote'] == '做成竖版 4:5'
    assert {'画幅', '质感', '主体', '层次', '文字'} <= set(s['aspects'])


def test_b02_single_direction_without_pick_still_rejected():
    engine.start('做一张海报', [])
    assert '2–4' in rejected({'directions': DIRS[:1]})


def test_b02_refinement_still_checks_fields_and_grounding():
    run2_session()
    bad = {**REAL['run3_req1']['directions'][0], 'fits': '更有张力'}
    p = {**REAL['run3_req1'], 'directions': [bad]}
    assert 'fits' in rejected(p)


def test_b02_retry_must_keep_validated_brief_items():
    """原始复现：第一次被拒后，宿主重发时丢了 5 条已通过校验的需求项，只把方案写进 say。"""
    run2_session()
    first = copy.deepcopy(REAL['run3_req1'])
    first['refs'][0]['seen'] = 'image'          # 人为制造一个错误，让第一次被拒
    with pytest.raises(engine.Reject) as e:
        engine.turn(first)
    plan = engine.reject_body(e.value)['retry']
    assert 'brief' in plan['keep'] and plan['fix'] == ['refs'] and plan['brief_set_ok'] == [0, 1, 2, 3, 4]
    msg = rejected(REAL['run3_req2'])            # 真实的第二次请求：没有 brief、没有 directions
    assert '上次已经通过校验的需求项这次没带上' in msg and '画幅' in msg and '只写在 say 里不算记录' in msg
    drop = [{'aspect': a, 'why': '测试：宿主说明为什么放弃'} for a in ('画幅', '质感', '主体', '层次')]
    assert '文字' in rejected({**REAL['run3_req2'], 'retry_drop': drop})
    out = ok({**REAL['run3_req2'], 'brief': first['brief']})
    assert any('不会把它记成结构化的directions' in w for w in out['warnings'])
    rows = json.loads((store.home() / 'rejected' / f"{store.current_id()}.json").read_text(encoding='utf-8'))
    assert rows[0]['resolved']


def test_b02_retry_drop_outside_retry_rejected():
    engine.start('做一张海报', [])
    assert 'retry_drop' in rejected({'user': '好', 'retry_drop': [{'aspect': '画幅', 'why': '用户改口了'}]})


# ---------------------------------------------------------------- B03
def test_b03_exact_real_run4_forget_now_passes_only_b04_b05_remain(a3_copy):
    msg = rejected(REAL['run4_req'])
    assert 'forget' not in msg
    assert 'brief.set[3]' not in msg   # dev14：value 和原话对不上只提醒（按原话记、写法进 meaning）
    assert msg.count('caps_update') == 2


def test_b03_natural_correction_on_confirmed_entry_asks_then_retracts():
    engine.start('做一张海报', [])
    ok({'user': '我以后都喜欢冷一点的色调'})
    ok({'learn': [{'kind': 'prefer', 'text': '冷色调', 'quote': '我以后都喜欢冷一点的色调'}]})
    tid = ok({'user': '对'})['learned'][0]['id']
    out = ok({'user': '其实那个冷色调只是那阵子的想法', 'forget': [{'taste': tid, 'quote': '其实那个冷色调只是那阵子的想法'}]})
    assert out['pending_forget'] == [tid] and taste.listing()[0]['status'] == 'active'
    out = ok({'user': '对，删掉'})
    assert out['forgotten'] == [tid] and taste.listing(True)[0]['status'] == 'retracted'


def test_b03_memory_scope_blocks_learning_from_that_turn_until_user_says_otherwise():
    run2_session()
    ok({'user': '我喜欢这种墨灰冷青，选第一个；不过只是这次，不要记成长期口味', 'pick': {'direction': 1, 'quote': '选第一个'},
        'memory_scope': {'session_only': True, 'quote': '只是这次，不要记成长期口味'}})
    msg = rejected({'learn': [{'kind': 'prefer', 'text': '墨灰冷青', 'quote': '我喜欢这种墨灰冷青'}]})
    assert '只限本次' in msg
    out = ok({'user': '想了想，以后做车都用这种墨灰冷青吧',
              'learn': [{'kind': 'prefer', 'text': '车类海报用墨灰冷青', 'quote': '以后做车都用这种墨灰冷青吧'}]})
    assert out['pending_memory']                         # 用户之后的新话优先：可以进入确认流程


def test_b03_memory_scope_quote_must_be_verbatim_this_turn():
    run2_session()
    assert 'memory_scope.quote' in rejected({'user': '选第一个', 'memory_scope': {'session_only': True, 'quote': '别记'}})


# ---------------------------------------------------------------- B04
def test_b04_caps_update_allows_host_reported_image_seen(a3_copy):
    p = canonical_run4()
    out = ok(p)
    s = store.load_session()
    h = s['caps_history'][-1]
    assert 'see' in s['caps'] and h['declared_by'] == 'host' and h['verified_by_hex'] is False and h['add'] == ['see']
    seen = [r for r in s['refs'] if r['seen'] == 'image']
    assert len(seen) == 2 and all('HEX 只收到宿主写的文字描述' in r['seen_note'] for r in seen)
    assert 'ok' in out


@pytest.mark.parametrize('cu,frag', [
    ({'add': ['generate'], 'why': '想出图了'}, 'generate 不能中途加'),
    ({'add': ['search'], 'why': '没有变化'}, '要真的有变化'),
    ({'add': ['x-ray'], 'why': '乱写'}, '不认识'),
    ({'add': ['see']}, 'why'),
])
def test_b04_caps_update_validation(cu, frag):
    engine.start('做一张海报', ['search'])
    assert frag in rejected({'user': '看这张图', 'caps_update': cu})


# ---------------------------------------------------------------- B05
def test_b05_user_quote_kept_and_host_meaning_labelled(a3_copy):
    ok(canonical_run4())
    u = engine.status()['understood']['偏好范围']
    assert u['value'] == SCOPE_Q and u['quote'] == SCOPE_Q and u['source'] == 'user'
    assert u['meaning'] == '仅本次方向，不作为长期口味' and '未核实' in u['meaning_by']


def test_b05_paraphrase_as_user_kept_as_quote_with_warning():
    engine.start('我选这次的方向不代表以后都喜欢这种风格', [])
    out = ok({'brief': {'set': [{'aspect': '偏好范围', 'value': '仅本次', 'source': 'user', 'quote': '不代表以后都喜欢'}]}})
    u = engine.status()['understood']['偏好范围']
    assert u['value'] == '不代表以后都喜欢' and u['meaning'] == '仅本次' and any('对不上' in w for w in out['warnings'])


# ---------------------------------------------------------------- 迁移与继续
def test_migration_canonical_run4_continues_and_retracts_t8179ca(a3_copy):
    out = ok(canonical_run4())
    assert out['forgotten'] == ['t-8179ca'] and '不会记成你的长期口味' in out['user_text']
    e = taste.find(taste.load(), 't-8179ca')
    assert e['status'] == 'retracted' and e['retracted']['was'] == 'inferred' and e['retracted']['session'] == SYNTH_SID
    assert taste.restore('t-8179ca')['status'] == 'inferred'       # 撤错了能恢复，但恢复后仍是推断，不会转正


def test_migration_report_is_read_only_and_apply_backs_up(a3_copy):
    tp = a3_copy / 'taste.json'
    h0 = hashlib.sha256(tp.read_bytes()).hexdigest()
    taste.migration_report()
    assert hashlib.sha256(tp.read_bytes()).hexdigest() == h0
    res = taste.migrate_apply()
    assert res['changed'] == ['t-8179ca'] and (a3_copy / res['backup']).exists()
    assert hashlib.sha256((a3_copy / res['backup']).read_bytes()).hexdigest() == h0
    assert taste.find(taste.load(), 't-8179ca')['status'] == 'inferred'
    assert taste.migrate_apply()['changed'] == []                   # 可以重复执行


def test_mcp_reject_carries_retry_plan(a3_copy):
    out = mcp_server.call('hex_turn', {'payload': REAL['run4_req']})
    assert out['ok'] is False and out['retry']['brief_set_ok'] == [0, 1, 2, 3] and 'forget' in out['retry']['keep']
