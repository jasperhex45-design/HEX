"""审美学习防返工守护测试（dev23 复盘沉淀）。

锁死四类反复发生过的审美学习事故：
1. 只写进 JSON 但 craft.grammar() 没透传给运行时的“死知识”回归；
2. 本地实拍验真/自动路由回退到单模而非 MOSS + Krea 2 双采；
3. 视觉底座丢失 0.5 秒视觉钩子门禁与防平视盯镜头铁律；
4. 已被用户 dismiss 的不合胃口灵感卡再次被推荐给 B 稿探索。
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

from hexagent import craft, discovery


def test_grammar_exposes_all_active_aesthetic_blocks():
    g = craft.grammar('photo', 'film')
    for key in ('selection_protocol', 'camera_angles', 'focal_lengths', 'candid_pose_bank'):
        assert g.get(key), f'craft.grammar() 缺少 {key}，存在死知识回归风险'
    proto = g['selection_protocol']
    assert 'hook_gate_law' in proto
    assert 'anti_eye_level_stare_law' in proto
    assert '12_18mm' in g['focal_lengths']
    assert 'ultra_wide_foreshortening' in g['camera_angles']
    assert len(g['candid_pose_bank']) >= 5
    # 验证动态布光路由器针对不同场景能给出截然不同的光型组合，不再清一色一根缝光
    l_fashion = [x['id'] for x in craft.recommend_lighting('高奢时尚杂志特写', limit=3)]
    l_night = [x['id'] for x in craft.recommend_lighting('先锋夜拍街头大透视酷感', limit=3)]
    l_gothic = [x['id'] for x in craft.recommend_lighting('哥特教堂戏剧暗调雕塑感', limit=3)]
    assert 'soft_wrap_negative_fill' in l_fashion
    assert 'direct_hard_flash' in l_night
    assert 'overhead_pool_light' in l_gothic
    assert l_fashion != l_night and l_night != l_gothic


def test_auto_render_defaults_to_moss_krea2_dual_pass():
    render_py = Path(__file__).resolve().parents[1] / 'tools' / 'hex_render.py'
    spec = importlib.util.spec_from_file_location('hex_render_guard', render_py)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    assert mod.choose_auto_model('先锋潮流14mm超广角大透视人像大片') == 'moss_krea2'


def test_dismissed_discovery_cards_never_reappear(monkeypatch, tmp_path):
    monkeypatch.setenv('HEX_HOME', str(tmp_path))
    added = discovery.add_card({
        'title': '平淡低反差雪原散步示范',
        'category': 'film',
        'mechanism': '阴天漫射光下人物在雪地里低头平淡散步，无强反差与戏剧冲突',
        'tags': ['人像'],
    })
    assert added['ok']
    cid = added['card']['id']
    assert discovery.dismiss(cid, '用户反馈太平淡')['ok']

    exp = discovery.exploration_brief('拍一张时尚人像', 'film', '人像', limit=4)
    assert all(c['id'] != cid for c in exp['candidates'])
