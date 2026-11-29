"""R41（aesthetic-gap，用户 2026-11-11 11:30 批准）：手法库按专业作品重写「温暖」「张力」，加俗套清单，参考来源分级。"""
import json

from hexagent import craft, research, uses


def _f(word):
    return [f for f in craft.data()['feelings'] if f['word'] == word][0]


def test_warm_is_a_small_warm_event_in_a_cool_field():
    w = _f('温暖')
    t = json.dumps(w, ensure_ascii=False)
    assert '15%–30%' in t and '至少 3 个' not in t and '大面积深蓝' not in w['avoid']


def test_tension_brings_back_silhouette_and_negative_space():
    t = json.dumps(_f('张力'), ensure_ascii=False)
    assert '剪影' in t and '逆光' in t and '雨帘' in t and '大留白对峙' in t
    assert any('剪影' in o for o in craft.ask_for('武士雨夜拔刀，要有张力')[0]['options'])


def test_anti_cliche_list_reaches_draft_and_inspect():
    ids = {x['id'] for x in craft.data()['anti_cliche']['items']}
    assert {'eye-level-center', 'warm-yellow', 'ecommerce-cup', 'xmas-card', 'fake-watercolor', 'influencer-face'} <= ids
    for step in ('draft', 'inspect'):
        assert craft.guide('暖暖的小镇', '', step)['anti_cliche']['items']
    assert 'anti_cliche' not in (craft.guide('暖暖的小镇', '', 'ask_first') or {})


def test_reference_sources_are_tiered_and_pinterest_note_is_current():
    rf = craft.data()['reference_flow']
    ok, blocked = ' '.join(rf['sources_ok']), ' '.join(rf['sources_blocked'])
    assert 'FilmGrab' in ok and 'D&AD' in ok and '站酷编辑推荐' in ok and 'widgets.pinterest.com' in ok
    assert 'design006' in blocked and 'stockcake' in blocked and '已过时' in blocked
    assert rf['extract'] and rf['pro_check']


def test_restraint_rule_is_gone_everywhere():
    from pathlib import Path
    root = Path(craft.__file__).resolve().parent
    for p in (root / 'knowledge' / 'aesthetics.md', root / 'SKILL.md', root.parent / 'SKILL.md'):
        t = p.read_text(encoding='utf-8')
        assert '挑克制' not in t and '最克制' not in t, p
    assert not any('克制' in r for r in uses.JUDGE_RULES)
    assert any('专业作品' in r for r in uses.JUDGE_RULES)
