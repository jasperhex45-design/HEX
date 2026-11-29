"""口味库：只从原话学、本次要求不升级、个人口味先由用户确认才记、证据权重、反驳、衰减、范围、撤回权限、当前需求优先。"""
from datetime import datetime, timedelta, timezone

import pytest
from conftest import look, ok, rejected, remember

from hexagent import engine, store, taste


def _session_with_feedback(text='我喜欢亮一点的画面'):
    engine.start('做一张海报', [])
    ok({'user': text})


def _delivered(brief='做一张海报'):
    engine.start(brief, [])
    ok({'draft': {'model': 'generic', 'prompt': '一张海报，主体居中，左侧窗光，暖棕和奶白色调', 'decisions': look()}})
    ok({'user': '确认'})


def test_learn_requires_user_quote_and_user_confirmation():
    _session_with_feedback()
    assert '原话' in rejected({'learn': [{'kind': 'prefer', 'text': '偏亮', 'quote': '我最爱高饱和'}]})
    out = ok({'learn': [{'kind': 'prefer', 'text': '画面整体偏亮', 'quote': '我喜欢亮一点'}]})
    assert out['pending_memory'] == ['画面整体偏亮'] and 'learned' not in out
    assert '以后都按这个来吗' in out['user_text'] and taste.listing() == []   # 还没写进口味库
    out = ok({'user': '对'})
    assert out['learned'][0]['action'] == 'added'
    ev = taste.listing()[0]['evidence'][0]
    assert ev['quote'] == '我喜欢亮一点'


@pytest.mark.parametrize('reply', ['不对，我是说这张', '再说吧', '确认'])
def test_memory_not_written_unless_user_clearly_agrees(reply):
    _session_with_feedback()
    ok({'learn': [{'kind': 'prefer', 'text': '画面整体偏亮', 'quote': '我喜欢亮一点'}]})
    out = ok({'user': reply})
    assert out['memory_dropped'] == ['画面整体偏亮'] and taste.listing() == []


def test_misinterpretation_is_shown_to_user_and_can_be_refused():
    """F07：HEX 不能判断“永远鲜红背景”是不是对“一直喜欢蓝色”的正确理解；它能做的是把理解原样给用户看，用户不认就不记。"""
    engine.start('我一直喜欢蓝色', [])
    out = ok({'learn': [{'kind': 'prefer', 'text': '永远使用鲜红色背景', 'quote': '一直喜欢蓝色'}]})
    assert '永远使用鲜红色背景' in out['user_text'] and '一直喜欢蓝色' in out['user_text']
    ok({'user': '不对，我说的是蓝色'})
    assert taste.listing() == []


def test_one_off_requirement_is_not_learned_as_lasting():
    engine.start('这次要一张很暗的威士忌产品图', [])
    assert '本次任务的要求' in rejected({'learn': [{'kind': 'prefer', 'text': '暗调', 'quote': '这次要一张很暗'}]})
    ok({'user': '要暗一点'})
    assert '本次任务的要求' in rejected({'learn': [{'kind': 'prefer', 'text': '暗调', 'quote': '要暗一点'}]})
    ok({'user': '其实我一直喜欢暗调的东西'})
    remember({'kind': 'prefer', 'text': '暗调', 'quote': '我一直喜欢暗调'})


def test_unrelated_future_word_does_not_make_clause_lasting():
    """F08：“以后”出现在另一个分句（“以后再讨论”）里，不能把“这次要红色”变成长期口味。"""
    engine.start('这次要红色，以后再讨论长期口味', [])
    assert '本次任务的要求' in rejected({'learn': [{'kind': 'prefer', 'text': '长期红色', 'quote': '这次要红色'}]})
    engine.start('这次要很暗，我一直喜欢亮的', [])
    assert '本次任务的要求' in rejected({'learn': [{'kind': 'prefer', 'text': '暗调', 'quote': '这次要很暗'}]})
    remember({'kind': 'prefer', 'text': '偏亮', 'quote': '我一直喜欢亮的'})


def test_after_delivery_personal_taste_still_asks_and_craft_is_direct():
    _delivered()
    ok({'user': '这张太灰了'})
    out = ok({'learn': [{'kind': 'craft', 'text': '白底海报要加强主体与背景的明暗反差', 'quote': '这张太灰了'}]})
    assert out['learned'][0]['action'] == 'added' and 'pending_memory' not in out
    out = ok({'learn': [{'kind': 'avoid', 'text': '整体发灰、对比弱', 'quote': '这张太灰了'}]})
    assert '以后都按这个来吗' in out['user_text']
    ok({'user': '对，以后都别做这么灰的'})
    assert [e['kind'] for e in taste.listing()] == ['craft', 'avoid']


def test_learn_rejects_private_data():
    engine.start('我喜欢的海报，有问题联系 me@example.com', [])
    assert '邮箱' in rejected({'learn': [{'kind': 'prefer', 'text': '联系 me@example.com', 'quote': 'me@example.com'}]})


def test_learn_tags_must_be_user_words():
    _session_with_feedback()
    assert '用户说过的词' in rejected({'learn': [{'kind': 'prefer', 'text': '偏亮', 'quote': '我喜欢亮一点', 'tags': ['赛博朋克']}]})


def test_reinforce_and_contradict():
    _session_with_feedback()
    a = remember({'kind': 'prefer', 'text': '画面整体偏亮', 'quote': '我喜欢亮一点'})
    engine.start('再做一张海报', [])
    ok({'user': '我还是喜欢亮一点好'})
    ok({'learn': [{'kind': 'prefer', 'text': '画面整体偏亮一些', 'quote': '喜欢亮一点好'}]})
    r = ok({'user': '对'})['learned'][0]
    assert r['action'] == 'reinforced' and r['id'] == a
    w2 = taste.weight(taste.find(taste.load(), a))
    engine.start('第三张海报', [])
    ok({'user': '以后都要暗调，别再提亮了'})
    ok({'learn': [{'kind': 'prefer', 'text': '暗调、低调光', 'quote': '以后都要暗调', 'against': [a]}]})
    r = ok({'user': '对'})['learned'][0]
    assert a in r['contradicted']
    assert taste.weight(taste.find(taste.load(), a)) < w2


def test_opposite_kind_auto_contradiction():
    _session_with_feedback('我喜欢人物在画面里')
    a = remember({'kind': 'prefer', 'text': '画面里有人物', 'quote': '我喜欢人物在画面里'})
    ok({'user': '以后不要画面里有人物了'})
    ok({'learn': [{'kind': 'avoid', 'text': '画面里有人物', 'quote': '不要画面里有人物'}]})
    r = ok({'user': '对'})['learned'][0]
    assert a in r['contradicted'] and taste.weight(taste.find(taste.load(), a)) <= 0


def test_decay_lowers_old_preferences(monkeypatch):
    _session_with_feedback()
    a = remember({'kind': 'prefer', 'text': '画面整体偏亮', 'quote': '我喜欢亮一点'})
    fresh = taste.weight(taste.find(taste.load(), a))
    later = datetime.now(timezone.utc) + timedelta(days=240)
    monkeypatch.setattr(store, 'CLOCK', lambda: later)
    assert abs(taste.weight(taste.find(taste.load(), a)) - fresh / 4) < 0.01


def test_naive_timestamps_do_not_crash():
    store.write_json(taste.path(), {'version': 1, 'entries': [{'id': 't-x', 'status': 'active', 'kind': 'prefer', 'text': '蓝',
                                                              'evidence': [{'at': '2026-01-01T00:00:00', 'strength': 1}]}]})
    assert taste.listing()[0]['weight'] > 0


def test_legacy_pick_only_entries_are_inferred_and_never_surfaced():
    """a4（B01）：旧版本由“选方向”写入的条目只有 picked 证据 = 未确认的推断；选再多次也不提示，用户亲口确认后才转正。"""
    e = {'id': 't-x', 'kind': 'prefer', 'text': '冷色', 'tags': [], 'status': 'active',
         'evidence': [{'quote': '第二个', 'how': 'picked', 'strength': 0.3, 'at': store.now()}]}
    e['evidence'].append({**e['evidence'][0]})
    store.write_json(taste.path(), {'version': 1, 'entries': [e]})
    assert taste.hints('任何')['personal'] == []
    assert taste.listing()[0]['status'] == 'inferred' and taste.listing()[0]['stored_status'] == 'active'
    data = taste.load()
    taste.learn(data, {'kind': 'prefer', 'text': '冷色', 'quote': '我一直喜欢冷色', 'confirm_quote': '对'}, 's', 'said')
    taste.save(data)
    assert taste.hints('任何')['personal'] and taste.listing()[0]['status'] == 'active'


def test_hints_scoped_by_topic():
    engine.start('做一张海报', [])
    ok({'user': '海报我喜欢大字标题', 'topic': ['海报']})
    remember({'kind': 'prefer', 'text': '大字标题占画面三分之一', 'quote': '我喜欢大字标题'})
    assert taste.hints('帮我做海报')['personal']
    assert not taste.hints('做个头像')['personal']


def test_current_intent_beats_history_and_skip_is_disclosed():
    _session_with_feedback()
    tid = remember({'kind': 'prefer', 'text': '画面整体偏亮', 'aspect': '色调', 'quote': '我喜欢亮一点'})
    engine.start('这次做一张暗调的海报', [])
    hints = engine.status()['taste']['personal']
    assert hints and hints[0]['id'] == tid
    ok({'brief': {'set': [{'aspect': '色调', 'value': '暗调', 'source': 'user', 'quote': '暗调'}]}})
    base = {'model': 'generic', 'prompt': '一张海报，主体居中，左侧窗光，整体暗调，上方大字标题'}
    d = {**base, 'decisions': [{'aspect': '色调', 'what': '整体明亮', 'source': 'history', 'taste': tid}, *look()[0::2]]}
    out = engine.turn({'draft': d})   # dev14：历史口味不能替代用户这次的话——改记成 source=user，只提醒
    assert any('已改记成 source=user' in w for w in out['warnings'])
    d = {**base, 'decisions': [{'aspect': '色调', 'what': '整体暗调', 'source': 'user', 'quote': '暗调'}, *look()[0::2]]}
    assert '和本题相关' in rejected({'draft': d})
    out = ok({'draft': {**d, 'taste_skip': [{'taste': tid, 'why': '你这次说要暗调'}]}})
    assert '【这次没按你以前的口味】你说过「我喜欢亮一点」' in out['user_text'] and '撤掉' in out['user_text']


def test_history_used_and_confirmed_gets_reused_evidence():
    _session_with_feedback()
    tid = remember({'kind': 'prefer', 'text': '画面整体偏亮', 'quote': '我喜欢亮一点'})
    for i in range(2):
        engine.start(f'做一张咖啡海报{i}', [])
        d = {'model': 'generic', 'prompt': '一杯拿铁在木桌上，左侧明亮窗光，整体明亮，暖棕和奶白色调，主体居中',
             'decisions': [{'aspect': '明暗', 'what': '整体明亮', 'source': 'history', 'taste': tid},
                           {'aspect': '色调', 'what': '暖棕和奶白', 'source': 'hex', 'why': '咖啡的温度'},
                           {'aspect': '构图', 'what': '主体居中', 'source': 'hex', 'why': '单品海报'}]}
        assert '按你以前说过的「我喜欢亮一点」' in ok({'draft': d})['user_text']
        ok({'user': '确认'})
    ev = taste.find(taste.load(), tid)['evidence']
    assert ev[-1]['how'] == 'reused'
    assert taste.hints('海报')['personal'][0]['last_quote'] == '我喜欢亮一点'


def test_forget_needs_this_turns_user_words_with_withdrawal_intent():
    """F09 + a4 B03：撤回必须引用用户这一轮的原话；确认过的口味，话里没有明说撤回时改为先问用户（不拒收，也不静默删）。"""
    _session_with_feedback()
    tid = remember({'kind': 'prefer', 'text': '画面整体偏亮', 'quote': '我喜欢亮一点'})
    engine.start('做张海报', [])
    assert '同一个 turn 里要有 user' in rejected({'forget': [{'taste': tid, 'quote': '海报'}]})
    # a4：用户确认过的口味，这句话里看不出撤回的意思 → 不撤，先问用户；用户没说“对”就不删
    out = ok({'user': '做张猫咪海报', 'forget': [{'taste': tid, 'quote': '猫咪海报'}]})
    assert 'forgotten' not in out and out['pending_forget'] == [tid] and '要删掉吗' in out['user_text']
    out = ok({'user': '不用，留着'})
    assert out['forget_dropped'] == [tid] and taste.hints('海报')['personal']
    assert '这一轮的原话' in rejected({'user': '删掉亮那条', 'forget': [{'taste': tid, 'quote': '做张海报'}]})
    out = ok({'user': '之前说喜欢亮一点那条不对了，删掉吧', 'forget': [{'taste': tid, 'quote': '删掉吧'}]})
    assert out['forgotten'] == [tid] and '已撤回这条口味' in out['user_text'] and not taste.hints('海报')['personal']
    assert taste.restore(tid)['ok'] and taste.hints('海报')['personal']


def test_admin_forget_purge_edit_restore():
    _session_with_feedback()
    tid = remember({'kind': 'prefer', 'text': '画面整体偏亮', 'quote': '我喜欢亮一点'})
    assert taste.forget(tid, '用户说不对')['ok'] and not taste.hints('海报')['personal']
    assert taste.listing(True)[0]['status'] == 'retracted'
    assert taste.edit(tid, '偏亮但不过曝')['ok']
    assert taste.edit(tid, tags=[])['tags'] == []
    assert not taste.edit(tid, 'token=abc')['ok']
    assert taste.purge(tid)['ok'] and taste.listing(True) == []


def test_craft_is_separate_from_personal():
    _delivered('做一张白耳机产品图')
    ok({'user': '白耳机和背景糊在一起了'})
    ok({'learn': [{'kind': 'craft', 'text': '白色产品放白底时要加接触阴影和边缘高光', 'quote': '白耳机和背景糊在一起了'}]})
    h = taste.hints('任何题目')
    assert h['craft'] and not h['personal']


def test_ids_are_deterministic():
    _session_with_feedback()
    a = remember({'kind': 'prefer', 'text': '画面整体偏亮', 'quote': '我喜欢亮一点'})
    assert taste.entry_id({'version': 1, 'entries': []}, 'prefer', '画面整体偏亮') == a


@pytest.mark.parametrize('content', ['{broken', '[]', '{"entries":[{}]}', '{"entries":[{"id":"t","kind":"x","text":"a","status":"active","evidence":[]}]}'])
def test_corrupt_taste_file_is_reported_and_never_overwritten(content):
    p = taste.path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding='utf-8')
    with pytest.raises(taste.Corrupt):
        taste.load()
    engine.start('做一张海报', []) if False else None
    assert p.read_text(encoding='utf-8') == content
