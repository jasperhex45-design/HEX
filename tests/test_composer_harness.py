"""智能组合器与配方驱动 Harness 测试（dev24 + Codex 11 项只读审计反例全覆盖）。"""
from __future__ import annotations

import json
from pathlib import Path

from hexagent import asking, composer, craft, discovery, engine, engine_advice, harness, store, taste


def _tmp_home(monkeypatch, tmp_path: Path) -> Path:
    monkeypatch.setenv('HEX_HOME', str(tmp_path))
    return tmp_path


def test_compose_directions_orthogonal_diversity_and_auto_escape(monkeypatch, tmp_path):
    _tmp_home(monkeypatch, tmp_path)

    res = composer.compose_directions('帮我拍一组酷感都市时尚人像写真', category='film', max_options=4)
    recipes = res['recipes']
    q = res['question']

    assert not res['composition_locked']['locked']
    assert q['aspect'] == '构图'
    assert len(q['options']) == 4
    assert recipes[-1]['id'] == 'rcp-auto'
    assert recipes[-1]['ab_auto'] is True
    assert isinstance(recipes[-1].get('alt_recipe'), dict)
    assert recipes[-1]['alt_recipe']['angle_id'] != recipes[-1]['angle_id']
    assert recipes[-1]['alt_recipe']['light_id'] != recipes[-1]['light_id']
    non_auto = [r for r in recipes if r['id'] != 'rcp-auto']
    assert len({r['angle_id'] for r in non_auto}) == len(non_auto)
    assert len({r['light_id'] for r in non_auto}) == len(non_auto)
    assert asking.review_asks([q]) == []


def test_composition_smart_lock_switches_question_to_light_wardrobe(monkeypatch, tmp_path):
    _tmp_home(monkeypatch, tmp_path)

    res = composer.compose_directions('拍一组哥特修女俯拍特写时尚大片', category='film', max_options=4)
    lock = res['composition_locked']
    assert lock['locked'] is True
    assert lock['angle_locked'] is True
    assert lock['shot_locked'] is True
    assert lock['angle_id'] == 'high_angle'
    assert lock['shot_id'] == 'ECU'
    assert res['question']['aspect'] == '风格'
    assert '俯拍' in res['question']['q']
    non_auto = [r for r in res['recipes'] if r['id'] != 'rcp-auto']
    assert len({r['light_id'] for r in non_auto}) == len(non_auto)
    for r in non_auto:
        assert any('地面' in a for a in r['physical_anchors'])
        assert any('穹顶' in a or '天花板' in a for a in r['avoid_reversal'])


def test_negation_historical_and_independent_axis_locking(monkeypatch, tmp_path):
    """覆盖审计项 #2：否定排除、历史句覆盖、平视识别、只锁景别不补锁俯拍。"""
    _tmp_home(monkeypatch, tmp_path)

    # 1. “不要俯拍”绝不生成俯拍套餐
    neg_res = composer.compose_directions('不要俯拍，拍一组都市时尚人像写真', category='film', max_options=4)
    assert not neg_res['composition_locked']['angle_locked']
    assert 'high_angle' in neg_res['composition_locked']['excluded_angles']
    for r in neg_res['recipes']:
        assert r['angle_id'] not in ('high_angle', 'top_down_90')

    # 2. “原来是俯拍特写，现在改成低机位全身”必须锁低机位全身
    hist_lk = composer.detect_locked_composition('原来是俯拍特写，现在改成低机位全身')
    assert hist_lk['angle_id'] == 'worm_eye_low'
    assert hist_lk['shot_id'] == 'MFS_FS'

    # 3. “平视全身人像”必须识别 eye_level + MFS_FS，绝不补成俯拍
    eye_res = composer.compose_directions('平视全身人像写真', category='film', max_options=4)
    assert eye_res['composition_locked']['angle_id'] == 'eye_level'
    assert eye_res['composition_locked']['shot_id'] == 'MFS_FS'
    for r in eye_res['recipes']:
        assert r['angle_id'] == 'eye_level'
        assert r['shot_id'] == 'MFS_FS'

    # 4. 只说“全身人像”不指定机位时，锁 MFS_FS 但允许机位正交变化（绝不硬锁 high_angle）
    shot_only = composer.compose_directions('全身人像时尚写真', category='film', max_options=4)
    assert shot_only['composition_locked']['shot_locked'] is True
    assert shot_only['composition_locked']['angle_locked'] is False
    non_auto = [r for r in shot_only['recipes'] if r['id'] != 'rcp-auto']
    assert all(r['shot_id'] == 'MFS_FS' for r in non_auto)
    assert len({r['angle_id'] for r in non_auto}) >= 2


def test_snapshot_binding_ordinal_switch_and_no_hybrid_recipe(monkeypatch, tmp_path):
    """覆盖审计项 #1：快照落盘、选“第二个”精确还原、改选第二项不拼混合体。"""
    _tmp_home(monkeypatch, tmp_path)
    monkeypatch.setenv('HEX_HARNESS', '1')

    st = engine.start('帮我拍一组酷感人像写真', ['search', 'see', 'generate'])
    assert st['ok']
    sid = st['session']
    s_disk = store.load_session(sid)
    # 触发 opening 建议提问并验证快照持久化落盘
    t1 = engine.turn({
        'user': '帮我拍一组酷感人像写真',
        'brief': {
            'set': [
                {'aspect': '主体', 'value': '酷感人像', 'source': 'user', 'quote': '酷感人像'},
                {'aspect': '用途', 'value': '写真', 'source': 'user', 'quote': '写真'},
            ],
            'unclear': ['模型', '风格'],
        },
    }, sid)
    assert t1['ok']
    s_after = store.load_session(sid)
    assert s_after.get('recipe_snapshots')
    offered = s_after['recipe_snapshots'][-1]['recipes']
    assert len(offered) >= 3
    r1, r2 = offered[0], offered[1]

    # 回答“第二个”必须精准还原 r2（id / angle / shot / light / color 全一致）
    s_pick2 = dict(s_after)
    s_pick2['messages'] = list(s_after['messages']) + [{'role': 'user', 'text': '第二个'}]
    rec2 = composer.resolve_active_recipe(s_pick2)
    assert rec2['id'] == r2['id']
    assert rec2['angle_id'] == r2['angle_id']
    assert rec2['shot_id'] == r2['shot_id']
    assert rec2['light_id'] == r2['light_id']

    # 将第二项完整文案写入 aspects['构图'] 也必须保留原 shot_id（不退化为 CU_MCU）
    s_asp = dict(s_after)
    s_asp['aspects'] = {**s_after['aspects'], '构图': {'value': r2['option'], 'source': 'user'}}
    rec_asp = composer.resolve_active_recipe(s_asp)
    assert rec_asp['id'] == r2['id']
    assert rec_asp['shot_id'] == r2['shot_id']

    # 先选第一项再明确改选第二项，必须完全切换为 r2，绝不拼出 r1.id + r2.angle + r1.light
    s_switch = dict(s_after)
    s_switch['messages'] = list(s_after['messages']) + [
        {'role': 'user', 'text': f"选第一个，{r1['option']}"},
        {'role': 'user', 'text': '还是改选第二个吧'},
    ]
    rec_sw = composer.resolve_active_recipe(s_switch)
    assert rec_sw['id'] == r2['id']
    assert rec_sw['angle_id'] == r2['angle_id']
    assert rec_sw['light_id'] == r2['light_id']


def test_mutex_rules_explore_compatibility_and_post_override_reconcile(monkeypatch, tmp_path):
    """覆盖审计项 #6 & #7：互斥覆盖探索槽与改轴后配方、兼容探索卡保留 mechanism 与 discovery_card_id。"""
    _tmp_home(monkeypatch, tmp_path)

    assert composer.is_mutually_exclusive('top_down_90', 'ECU', 'short_lighting', '', figure=True, summary_text='', avoids=[])
    assert composer.is_mutually_exclusive('top_down_90', 'MFS_FS', 'contre_jour_rim_fill', '', figure=True, summary_text='', avoids=[])
    assert composer.is_mutually_exclusive('inverted_tilted_closeup', 'EWS_WS', 'short_lighting', '', figure=True, summary_text='', avoids=[])
    assert composer.is_mutually_exclusive('low_travel_vast', 'EWS_WS', 'butterfly_paramount', '', figure=True, summary_text='', avoids=[])

    # 1. 含“超广角仰拍”机制的探索卡绝不能塞进已锁定“俯拍特写”的配方
    card_up = discovery.add_card({
        'title': '走廊金属扶手螺旋透视框景',
        'category': 'film',
        'mechanism': '贴近旋转楼梯不锈钢扶手用超广角仰拍，金属反光切出前景框架',
        'tags': ['人像', '时尚', '张力'],
    })['card']
    locked_high = composer.compose_directions('拍模特的哥特修女俯拍特写时尚大片', category='film', max_options=4)
    for r in locked_high['recipes']:
        assert r.get('discovery_card_id') != card_up['id']

    # 2. 兼容未锁构图的探索卡入选后，选中它必须保留 mechanism / discovery_card_id / origin / pose_key / wardrobe_pillar
    open_comp = composer.compose_directions('拍一组都市时尚张力人像大片', category='film', max_options=4)
    exp_rec = next((r for r in open_comp['recipes'] if r.get('origin') == 'discovery_explore'), None)
    assert exp_rec is not None
    s_exp = {
        'id': 'hx-exp',
        'brief': '拍一组都市时尚张力人像大片',
        'aspects': {},
        'messages': [
            {'role': 'user', 'text': '拍一组都市时尚张力人像大片'},
            {'role': 'user', 'text': exp_rec['id']},
        ],
        'recipe_snapshots': [{'category': 'film', 'recipes': open_comp['recipes']}],
    }
    restored_exp = composer.resolve_active_recipe(s_exp)
    assert restored_exp['origin'] == 'discovery_explore'
    assert restored_exp['discovery_card_id'] == card_up['id']
    assert '螺旋' in restored_exp['mechanism'] or '扶手' in restored_exp['mechanism']
    assert restored_exp.get('pose_key')
    assert restored_exp.get('wardrobe_pillar')

    # 3. 选倒置特写后再改“大远景”，必须经统一互斥出口协调，绝不能输出 inverted_tilted_closeup + EWS_WS
    inv_rec = next((r for r in open_comp['recipes'] if r['angle_id'] == 'inverted_tilted_closeup'), None)
    if inv_rec is None:
        inv_rec = {
            'id': 'rcp-inv001', 'origin': 'composed', 'option': '倾斜倒置贴脸逼近特写 + 电影感短边立体暗面光',
            'angle_id': 'inverted_tilted_closeup', 'shot_id': 'ECU', 'light_id': 'short_lighting',
            'pose_key': 'hands_micro_action', 'color_engine': 'fate_tension',
        }
    s_mut = {
        'id': 'hx-mut',
        'brief': '拍一组时尚大片',
        'aspects': {},
        'messages': [
            {'role': 'user', 'text': '拍一组时尚大片'},
            {'role': 'user', 'text': inv_rec['id']},
            {'role': 'user', 'text': '把景别改成大远景'},
        ],
        'recipe_snapshots': [{'category': 'film', 'recipes': [inv_rec]}],
    }
    rec_mut = composer.resolve_active_recipe(s_mut)
    assert rec_mut['shot_id'] == 'EWS_WS'
    assert rec_mut['angle_id'] != 'inverted_tilted_closeup'
    assert composer.is_mutually_exclusive(
        rec_mut['angle_id'], rec_mut['shot_id'], rec_mut['light_id'], rec_mut.get('pose_key', ''),
        figure=True, summary_text='', avoids=[],
    ) is None

    # 4. avoid 红线过滤 + 绝不污染 taste.json
    td = taste.load()
    taste.learn(td, {'kind': 'avoid', 'text': '严禁先锋直打硬闪与贴身黑影', 'quote': '不要直打硬闪'}, 's-avoid', how='said')
    taste.save(td)
    before_entries = len(taste.load()['entries'])
    res_av = composer.compose_directions('拍一组先锋酷感街头时尚大片', category='film', max_options=4)
    for r in res_av['recipes']:
        assert r['light_id'] != 'direct_hard_flash'
    assert len(taste.load()['entries']) == before_entries


def test_remix_negation_chronological_full_revision_and_auto_redo(monkeypatch, tmp_path):
    """覆盖审计项 #4 & #5：否定保留、后句覆盖、超两轴转完整修订、auto_redo 按 problems/keep 派生。"""
    _tmp_home(monkeypatch, tmp_path)
    base_rcp = {'id': 'rcp-test01', 'angle_id': 'high_angle', 'shot_id': 'ECU', 'light_id': 'overhead_pool_light'}

    # 1. “不喜欢这个光影，换成柔光”不能返回 None
    p1 = composer.single_axis_remix_plan(base_rcp, '不喜欢这个光影，换成柔光')
    assert p1 is not None and p1['mode'] == 'single_axis_remix'
    assert p1['change_axes'] == ['光影']
    assert '构图/机位' in p1['keep_locked_axes']

    # 2. “光影保持，但是光影改成逆光”后句覆盖前句
    p2 = composer.single_axis_remix_plan(base_rcp, '光影保持，但是光影改成逆光')
    assert p2 is not None and p2['change_axes'] == ['光影']

    # 3. 超过两轴时明确转 full_revision，零丢轴
    p3 = composer.single_axis_remix_plan(base_rcp, '光影服装色彩姿势都改一下')
    assert p3 is not None and p3['mode'] == 'full_revision'
    assert set(p3['change_axes']) == {'光影', '服装', '色彩', '姿势/神态'}
    assert p3['keep_locked_axes'] == ['构图/机位']

    # 4. auto_redo 绝不读旧开场原话“俯拍特写写真”，而是按 problems/keep 生成修改光影、锁构图
    fake_s = {
        'id': 'hx-redo',
        'brief': '俯拍特写写真',
        'aspects': {'主体': {'value': '女生'}, '用途': {'value': '写真'}},
        'messages': [{'role': 'user', 'text': '俯拍特写写真'}],
        'refs': [],
        'drafts': [],
        'confirmed': None,
        'harness': True,
    }
    o_redo = harness.order(fake_s, {
        'do': 'auto_redo',
        'say': '自动返工',
        'problems': ['修正主光方向，消除面部过曝'],
        'keep': ['俯拍构图与发顶视角'],
    })
    assert o_redo.get('remix_lock')
    assert o_redo['remix_lock']['source'] == 'auto_redo'
    assert '光影' in o_redo['remix_lock']['change_axes']
    assert '构图/机位' in o_redo['remix_lock']['keep_locked_axes']


def test_host_max_options_3_vehicle_non_figure_and_corrupt_knowledge(monkeypatch, tmp_path):
    """覆盖审计项 #8、#9、#10：三选项宿主保留自主安排与双配方、model 3 非人物、空/坏知识优雅降级。"""
    _tmp_home(monkeypatch, tmp_path)

    # 1. max_options=3 时必须保留第 3 项 rcp-auto 且自带正交 alt_recipe
    res3 = composer.compose_directions('拍一组酷感人像写真', category='film', max_options=3)
    assert len(res3['question']['options']) == 3
    assert res3['recipes'][-1]['id'] == 'rcp-auto'
    assert res3['recipes'][-1]['ab_auto'] is True
    assert res3['recipes'][-1]['alt_recipe']['angle_id'] != res3['recipes'][-1]['angle_id']
    # 选中 rcp-auto 后完整保留 ab_auto 与 alt_recipe
    s_auto = {
        'id': 'hx-auto',
        'brief': '拍一组酷感人像写真',
        'aspects': {},
        'messages': [{'role': 'user', 'text': '拍一组酷感人像写真'}, {'role': 'user', 'text': '交给 HEX 自主安排'}],
        'recipe_snapshots': [{'category': 'film', 'recipes': res3['recipes']}],
    }
    rec_auto = composer.resolve_active_recipe(s_auto)
    assert rec_auto['id'] == 'rcp-auto'
    assert rec_auto['ab_auto'] is True
    assert isinstance(rec_auto.get('alt_recipe'), dict) and rec_auto.get('ab_plan')

    # 2. “拍个 model 3 汽车广告”绝不被当成人物
    assert composer.is_figure_brief('拍个 model 3 汽车广告', 'automotive') is False
    car_res = composer.compose_directions('拍个 model 3 汽车广告', max_options=4)
    for r in car_res['recipes']:
        assert r.get('pose_key') == ''
        assert r.get('pose_move') == ''
        assert r.get('wardrobe_pillar') == ''
        assert r.get('wardrobe_detail') == ''

    # 3. 知识文件损坏或为空时不抛异常、明确标 knowledge_unavailable 且配方可恢复
    bad_file = tmp_path / 'bad_grammar.json'
    bad_file.write_text('{corrupt json', encoding='utf-8')
    monkeypatch.setattr(craft, 'GRAMMAR_PATH', bad_file)
    craft.grammar_data.cache_clear()
    try:
        assert craft.grammar_data() == {}
        deg = composer.compose_directions('拍一组人像写真', category='film', max_options=3)
        assert deg.get('knowledge_unavailable') is True
        assert len(deg['question']['options']) >= 2
        s_deg = {'id': 'hx-deg', 'brief': '拍一组人像写真', 'aspects': {}, 'messages': [{'role': 'user', 'text': '拍一组人像写真'}]}
        assert composer.resolve_active_recipe(s_deg) is not None
    finally:
        craft.grammar_data.cache_clear()


def test_lean_response_preserves_core_shot_recipe_across_five_stages_within_budget(monkeypatch, tmp_path):
    """覆盖审计项 #3：lean_response 五阶段全保核心轴与物理锚点，含 8 项普通要素时仍 ≤3450 字符。"""
    _tmp_home(monkeypatch, tmp_path)
    monkeypatch.setenv('HEX_LEAN', '1')
    monkeypatch.setenv('HEX_HARNESS', '1')
    monkeypatch.setenv('HEX_AESTHETIC', '1')

    card = discovery.add_card({
        'title': '金属框景纵深',
        'category': 'film',
        'mechanism': '利用前景深色金属门框与石柱切割出高反差前景框架，光线斜掠人物眉骨并在半侧脸部留下清晰锋利的建筑几何阴影层次，强化孤寂压迫与电影空间纵深张力',
        'tags': ['人像', '时尚', '哥特'],
    })['card']

    eight_aspects = {
        '主体': {'value': '模特哥特修女高定人像', 'source': 'user', 'quote': '模特哥特修女'},
        '用途': {'value': '时尚杂志竖版大片', 'source': 'user', 'quote': '时尚大片'},
        '画幅': {'value': '3:4 竖图', 'source': 'user', 'quote': '3:4'},
        '模型': {'value': 'nano-banana', 'source': 'user', 'quote': 'Nano Banana 2.1'},
        '场景': {'value': '石砌老教堂走廊台阶地面', 'source': 'user', 'quote': '教堂走廊'},
        '服装': {'value': '重磅黑毛呢雕塑立领叠透光黑蕾丝头纱', 'source': 'user', 'quote': '高定修女服'},
        '色调': {'value': '冷青暗调配熔金高光', 'source': 'user', 'quote': '冷青暗调'},
        '质感': {'value': '自然肌理配细腻胶片颗粒', 'source': 'user', 'quote': '胶片质感'},
    }
    comp = composer.compose_directions('帮我拍模特的哥特修女俯拍特写时尚大片', category='film', aspects=eight_aspects, max_options=4)
    exp_sample = dict(comp['recipes'][0])
    exp_sample.update({'origin': 'discovery_explore', 'mechanism': card['mechanism'], 'discovery_card_id': card['id']})

    for step in ('research', 'draft', 'revise', 'auto_redo', 'inspect'):
        s = {
            'id': 'hx-20261127-180000-abcd',
            'brief': '帮我拍模特的哥特修女俯拍特写时尚大片',
            'topic': ['人像', '时尚'],
            'aspects': eight_aspects,
            'messages': [
                {'role': 'user', 'text': '帮我拍模特的哥特修女俯拍特写时尚大片'},
                {'role': 'user', 'text': exp_sample['id']},
                {'role': 'user', 'text': '构图很棒，把光影换柔一点'},
            ],
            'refs': [],
            'drafts': [],
            'direction_batches': [],
            'learned': [],
            'picked': None,
            'confirmed': None,
            'delegated': True,
            'ask_turns': 1,
            'caps': ['search', 'see', 'generate'],
            'host': 'codex',
            'loop': True,
            'harness': True,
            'recipe_snapshots': [{'category': 'film', 'recipes': [exp_sample]}],
        }
        nxt = {'do': step, 'say': '执行当前步骤'}
        if step == 'auto_redo':
            nxt['problems'] = ['修正主光方向']
            nxt['keep'] = ['俯拍构图']
        rep = {
            'understood': {k: dict(v) for k, v in eight_aspects.items()},
            'classification': {k: {'domain': 'visual', 'origin': 'user'} for k in eight_aspects},
            'next': nxt,
            'order': harness.order(s, nxt),
            'version': '1.0.0a9.dev22',
        }
        lean = engine_advice._compact_report(rep)
        raw = json.dumps(lean, ensure_ascii=False)
        assert len(raw) <= 3450, f'{step} 超过 3450 字符预算：{len(raw)}'
        sr = (lean.get('order') or {}).get('shot_recipe') or {}
        for req_k in ('id', 'origin', 'angle_id', 'shot_id', 'light_id', 'light_detail', 'pose_move', 'color_engine', 'physical_anchors', 'avoid_reversal', 'mechanism', 'discovery_card_id'):
            assert sr.get(req_k), f'{step} 精简模式丢失核心配方字段 {req_k}: {sr}'
        # 84 字机制与完整物理锚点必须不被提前截断
        assert sr['mechanism'] == exp_sample['mechanism'], f'{step} 机制被截断: {sr["mechanism"]}'
        assert sr['physical_anchors'][0] == exp_sample['physical_anchors'][0], f'{step} 物理锚点被截断'


def test_codex_round2_redteam_blockers_all_closed(monkeypatch, tmp_path):
    """全覆盖 Codex 第二轮红队 7 项高/中危阻塞反例。"""
    _tmp_home(monkeypatch, tmp_path)

    comp = composer.compose_directions('帮我拍一组酷感人像写真', category='film', max_options=4)
    recipes = comp['recipes']
    r1, r2 = recipes[0], recipes[1]
    base_snap = {'user_msg_count': 1, 'category': 'film', 'recipes': recipes}

    # 1. 普通答案（Nano Banana 2.1 / 画幅3:4）与否定/疑问（不要第二个 / 第二个吗？）绝不误切配方
    s_model = {
        'id': 'hx-r2-1', 'brief': '帮我拍一组酷感人像写真', 'aspects': {},
        'messages': [
            {'role': 'user', 'text': '帮我拍一组酷感人像写真'},
            {'role': 'user', 'text': '选第二个'},
            {'role': 'user', 'text': '用 Nano Banana 2.1，画幅3:4'},
        ],
        'recipe_snapshots': [base_snap],
    }
    rec_m = composer.resolve_active_recipe(s_model)
    assert rec_m['id'] == r2['id']

    s_neg_q = {
        'id': 'hx-r2-2', 'brief': '帮我拍一组酷感人像写真', 'aspects': {},
        'messages': [
            {'role': 'user', 'text': '帮我拍一组酷感人像写真'},
            {'role': 'user', 'text': '不要第二个'},
            {'role': 'user', 'text': '第二个吗？'},
        ],
        'recipe_snapshots': [base_snap],
    }
    rec_nq = composer.resolve_active_recipe(s_neg_q)
    assert rec_nq['id'] == r1['id']  # 未激活第二项，保持默认首项

    # 2. 选俯拍后说“不要俯拍”，绝不放行非法 high_angle
    high_r = next(r for r in recipes if r['angle_id'] == 'high_angle')
    s_excl = {
        'id': 'hx-r2-3', 'brief': '帮我拍一组酷感人像写真', 'aspects': {},
        'messages': [
            {'role': 'user', 'text': '帮我拍一组酷感人像写真'},
            {'role': 'user', 'text': high_r['id']},
            {'role': 'user', 'text': '不要俯拍'},
        ],
        'recipe_snapshots': [base_snap],
    }
    rec_ex = composer.resolve_active_recipe(s_excl)
    assert rec_ex is not None and rec_ex['angle_id'] not in ('high_angle', 'top_down_90')

    # 3. 自主安排后说“不要仰拍”，真实 draft 工单的主配方和 B 配方 alt_recipe 的机位与 option 描述都不得残留仰拍
    s_ab = {
        'id': 'hx-r2-4', 'brief': '帮我拍一组酷感人像写真', 'aspects': {},
        'messages': [
            {'role': 'user', 'text': '帮我拍一组酷感人像写真'},
            {'role': 'user', 'text': '交给 HEX 自主安排'},
            {'role': 'user', 'text': '不要仰拍'},
        ],
        'refs': [], 'drafts': [], 'confirmed': None, 'harness': True,
        'recipe_snapshots': [base_snap],
    }
    o_draft_ab = harness.order(s_ab, {'do': 'draft', 'say': '出稿'})
    rec_ab = o_draft_ab['shot_recipe']
    assert rec_ab['angle_id'] not in ('worm_eye_low', 'ultra_wide_foreshortening')
    if rec_ab.get('alt_recipe'):
        assert rec_ab['alt_recipe']['angle_id'] not in ('worm_eye_low', 'ultra_wide_foreshortening')
        assert '仰拍' not in str(rec_ab['alt_recipe'].get('option', ''))

    # 4. 探索项含“超广角仰拍”机制，后续改成“俯拍特写”后，完整工单的 mechanism 与 option 均不得残留旧仰拍/探索头衔
    exp_rec = {
        'id': 'rcp-exp-d1', 'origin': 'discovery_explore', 'option': '探索破圈：螺旋透视超广角仰拍 + 短边光',
        'angle_id': 'ultra_wide_foreshortening', 'shot_id': 'MFS_FS', 'light_id': 'short_lighting',
        'mechanism': '贴近旋转楼梯扶手用超广角仰拍，金属反光切出前景框架并在脸部留下锋利斜影以强化空间纵深压迫感与情绪张力',
        'discovery_card_id': 'd1',
    }
    s_exp_ov = {
        'id': 'hx-r2-5', 'brief': '拍时尚大片', 'aspects': {},
        'messages': [
            {'role': 'user', 'text': '拍时尚大片'},
            {'role': 'user', 'text': 'rcp-exp-d1'},
            {'role': 'user', 'text': '改成俯拍特写'},
        ],
        'refs': [], 'drafts': [], 'confirmed': None, 'harness': True,
        'recipe_snapshots': [{'user_msg_count': 1, 'category': 'film', 'recipes': [exp_rec]}],
    }
    o_draft_eo = harness.order(s_exp_ov, {'do': 'draft', 'say': '出稿'})
    rec_eo = o_draft_eo['shot_recipe']
    assert rec_eo['angle_id'] == 'high_angle' and rec_eo['shot_id'] == 'ECU'
    assert '超广角仰拍' not in str(rec_eo.get('mechanism', ''))
    assert '仰拍' not in str(rec_eo.get('option', ''))
    assert not str(rec_eo.get('option', '')).startswith('探索破圈：')

    # 5. 新快照绝不套用旧快照的“第二个”，也绝不让旧快照的 active_recipe 借同名 rcp-auto 穿透新快照；同句改轴当轮生效
    from hexagent import opening
    s_cross = {
        'id': 'hx-r3-snap', 'brief': '帮我拍一组酷感人像写真', 'aspects': {},
        'messages': [
            {'role': 'user', 'text': '帮我拍一组酷感人像写真'},
        ],
        'refs': [], 'drafts': [], 'confirmed': None, 'picked': None, 'harness': True,
    }
    opening.plan(s_cross, ['风格'], [], False, 1, max_options=4)
    s_cross['messages'].append({'role': 'user', 'text': '交给 HEX 自主安排'})
    first_auto = composer.resolve_active_recipe(s_cross)
    assert first_auto['id'] == 'rcp-auto' and first_auto['angle_id'] == 'high_angle'
    # 随后用户改需求到明媚海边旅拍，opening.plan 产出新快照（游标 3，游标后尚未有新选择）
    s_cross['messages'].append({'role': 'user', 'text': '换个方向，拍一组明媚海边旅拍人像'})
    opening.plan(s_cross, ['风格'], [], False, 1, max_options=4)
    assert len(s_cross['recipe_snapshots']) >= 2
    after_new_snap = composer.resolve_active_recipe(s_cross)
    expected_first_new = s_cross['recipe_snapshots'][-1]['recipes'][0]
    assert after_new_snap['angle_id'] == expected_first_new['angle_id']
    assert after_new_snap['color_engine'] == expected_first_new['color_engine']
    assert after_new_snap['snapshot_id'] == s_cross['recipe_snapshots'][-1]['snapshot_id']
    assert after_new_snap['angle_id'] != 'high_angle'

    comp_new = composer.compose_directions('拍一组暗调哥特修女写真', category='film', max_options=4)
    s_new_snap = {
        'id': 'hx-r2-6', 'brief': '拍一组暗调哥特修女写真', 'aspects': {},
        'messages': [
            {'role': 'user', 'text': '拍一组酷感人像'},
            {'role': 'user', 'text': '第二个'},
            {'role': 'user', 'text': '换题：拍一组暗调哥特修女写真'},
        ],
        'recipe_snapshots': [
            {'user_msg_count': 1, 'category': 'film', 'recipes': recipes},
            {'user_msg_count': 3, 'category': 'film', 'recipes': comp_new['recipes']},
        ],
    }
    rec_ns = composer.resolve_active_recipe(s_new_snap)
    assert rec_ns['id'] == comp_new['recipes'][0]['id']

    s_same_turn = {
        'id': 'hx-r2-7', 'brief': '拍一组时尚大片', 'aspects': {},
        'messages': [
            {'role': 'user', 'text': '拍一组时尚大片'},
            {'role': 'user', 'text': '第一个，把景别改成大远景'},
        ],
        'recipe_snapshots': [base_snap],
    }
    rec_st = composer.resolve_active_recipe(s_same_turn)
    assert rec_st['shot_id'] == 'EWS_WS'

    # 6. “不要改光影，只改服装”与 auto_redo “保持服装与俯拍构图，把主光改成柔光”
    p_no_chg = composer.single_axis_remix_plan(r1, '不要改光影，只改服装')
    assert p_no_chg['mode'] == 'single_axis_remix'
    assert p_no_chg['change_axes'] == ['服装']
    assert '光影' in p_no_chg['keep_locked_axes']

    p_auto = composer.auto_redo_remix_plan(r1, ['保持服装与俯拍构图，把主光改成柔光'], ['服装', '俯拍构图'])
    assert p_auto['mode'] == 'single_axis_remix'
    assert p_auto['change_axes'] == ['光影']
    assert '服装' in p_auto['keep_locked_axes'] and '构图/机位' in p_auto['keep_locked_axes']

    # 7. “model 3 汽车广告，不要人物”为非人物；合法 JSON 坏子结构不抛 AttributeError
    assert composer.is_figure_brief('model 3 汽车广告，不要人物', 'automotive') is False
    assert craft.has_figure('model 3 汽车广告，不要人物') is False
    car_no_p = composer.compose_directions('model 3 汽车广告，不要人物', max_options=4)
    for r in car_no_p['recipes']:
        assert r.get('pose_key') == '' and r.get('wardrobe_pillar') == ''

    for bad_payload in ('{"lighting_craft": [1]}', '{"wardrobe_craft": [1], "candid_pose_bank": "bad"}'):
        bad_f = tmp_path / 'bad_sub.json'
        bad_f.write_text(bad_payload, encoding='utf-8')
        monkeypatch.setattr(craft, 'GRAMMAR_PATH', bad_f)
        craft.grammar_data.cache_clear()
        try:
            assert craft.recommend_lighting('人像') == []
            assert isinstance(craft.grammar('photo', 'film'), dict)
            deg_sub = composer.compose_directions('拍一组人像写真', category='film', max_options=3)
            assert deg_sub.get('knowledge_unavailable') is True
            assert len(deg_sub['recipes']) >= 2
        finally:
            craft.grammar_data.cache_clear()


def test_grill_confirmed_policies_freeze_ab_routing_and_repeated_taste_offer(monkeypatch, tmp_path):
    """覆盖 2026-11-27 用户 Grill 拍板的 4 项最终产品规则。"""
    _tmp_home(monkeypatch, tmp_path)

    # 1. Q1：自主安排按路由分轨——外部提示词给 A+B，本机 ComfyUI 默认先出 A 可补 B
    comp = composer.compose_directions('帮我拍一组酷感人像写真', category='film', max_options=4)
    snap = {'user_msg_count': 1, 'category': 'film', 'recipes': comp['recipes']}
    s_ext = {
        'id': 'hx-20261127-194500-0001', 'brief': '帮我拍一组酷感人像写真', 'aspects': {},
        'messages': [{'role': 'user', 'text': '帮我拍一组酷感人像写真'}, {'role': 'user', 'text': '交给 HEX 自主安排'}],
        'route': {'kind': 'external', 'model': 'nano-banana'},
        'recipe_snapshots': [snap],
    }
    rec_ext = composer.resolve_active_recipe(s_ext)
    assert 'A 主配方 + B 备选' in rec_ext['ab_plan']

    s_loc = {
        'id': 'hx-20261127-194500-0002', 'brief': '帮我拍一组酷感人像写真', 'aspects': {},
        'messages': [{'role': 'user', 'text': '帮我拍一组酷感人像写真'}, {'role': 'user', 'text': '交给 HEX 自主安排'}],
        'route': {'kind': 'comfyui', 'model': 'moss-krea2'},
        'recipe_snapshots': [snap],
    }
    rec_loc = composer.resolve_active_recipe(s_loc)
    assert '先按主配方出 A' in rec_loc['ab_plan'] and '补出 B' in rec_loc['ab_plan']

    # 2. Q4：会话内永久冻结选中快照，即使经历“选 A → 改低机位 → 更新知识库 → 再次解析”，未改动的光型描述也不漂移；新会话才吃新词条
    orig_grammar = json.loads(craft.GRAMMAR_PATH.read_text(encoding='utf-8'))
    s_frozen = {
        'id': 'hx-20261127-194500-0003', 'brief': '帮我拍一组酷感人像写真', 'aspects': {},
        'messages': [
            {'role': 'user', 'text': '帮我拍一组酷感人像写真'},
            {'role': 'user', 'text': '选第一个'},
            {'role': 'user', 'text': '把机位改成低机位仰拍'},
        ],
        'recipe_snapshots': [snap],
    }
    before_frozen = composer.resolve_active_recipe(s_frozen)
    assert before_frozen['angle_id'] == 'worm_eye_low'
    # 改低机位后物理锚点必须刷新为仰拍锚点，绝不残留俯拍的“发顶/地面”锚点
    assert any('仰拍' in a or '前景' in a or '汇聚' in a for a in before_frozen['physical_anchors'])
    assert not any('发顶' in a or '地面' in a for a in before_frozen['physical_anchors'])
    orig_light_detail = before_frozen['light_detail']
    mutated_grammar = json.loads(json.dumps(orig_grammar, ensure_ascii=False))
    mutated_grammar['lighting_craft']['portrait_sculpting_patterns'][before_frozen['light_id']] = '【新版知识库改写光型】仅应作用于新开会话'
    new_g_file = tmp_path / 'upgraded_grammar.json'
    new_g_file.write_text(json.dumps(mutated_grammar, ensure_ascii=False), encoding='utf-8')
    monkeypatch.setattr(craft, 'GRAMMAR_PATH', new_g_file)
    craft.grammar_data.cache_clear()
    try:
        # 2a. 再次解析同一会话（含历史改轴消息），光型描述绝不随知识库改变
        after_frozen = composer.resolve_active_recipe(s_frozen)
        assert after_frozen['light_detail'] == orig_light_detail
        # 2b. 再新增一句改景别，未改动的光型描述依旧冻结不漂移
        s_frozen['messages'].append({'role': 'user', 'text': '把景别改成全身'})
        after_frozen2 = composer.resolve_active_recipe(s_frozen)
        assert after_frozen2['shot_id'] == 'MFS_FS'
        assert after_frozen2['light_detail'] == orig_light_detail
        # 2c. 新开会话吃新版知识库
        fresh_comp = composer.compose_directions('帮我拍一组酷感人像写真', category='film', max_options=4)
        fresh_hit = next(r for r in fresh_comp['recipes'] if r['light_id'] == before_frozen['light_id'])
        assert '新版知识库改写光型' in fresh_hit['light_detail']
    finally:
        craft.grammar_data.cache_clear()

    # 3. Q3：必须为“连续确认成片”（带已出图回执），纯草稿确认或 A→B→A 间隔均不触发，连续 2 次成片才提议且绝不自动写 taste.json
    import os, time
    before_taste_n = len(taste.load()['entries'])
    rec_a = dict(comp['recipes'][0])
    rec_b = dict(comp['recipes'][1])
    render_receipt = [{'id': 'o1', 'status': 'completed', 'artifacts': [{'path': 'a.png'}]}]

    # 3a. 纯草稿确认（无成图回执）及“旧草稿 0 回执 + 新草稿 1 确认”均绝不声称“确认成片”
    s_draft_only = {
        'id': 'hx-20261127-194501-aaaa', 'brief': '写真1', 'messages': [], 'aspects': {},
        'drafts': [{'hash': 'h-old', 'draft_id': 'd1'}, {'hash': 'h-new', 'draft_id': 'd2'}],
        'refs': [], 'caps': [], 'topic': [], 'direction_batches': [], 'learned': [],
        'receipts': [{'id': 'o0', 'status': 'completed', 'draft_index': 0, 'draft_hash': 'h-old', 'artifacts': [{'path': 'old.png'}]}],
        'confirmed': {'draft': 1, 'at': '2026-11-27T11:00:00+00:00'}, 'active_recipe': rec_a,
    }
    store.save_session(s_draft_only)
    s_draft_only2 = {**s_draft_only, 'id': 'hx-20261127-194502-bbbb', 'confirmed': {'draft': 1, 'at': '2026-11-27T11:05:00+00:00'}}
    assert composer.repeated_preference_offer(s_draft_only2) is None

    # 3b. 历史 A(成片 11:10) → B(成片 11:20)，即便旧 A 重存导致 mtime 更新，当前 A(成片 11:30) 仍因逻辑顺序非连续而不触发
    render_drafts = [{'hash': 'h-cur', 'draft_id': 'd1'}]
    render_receipt = [{'id': 'o1', 'status': 'completed', 'draft_index': 0, 'draft_hash': 'h-cur', 'artifacts': [{'path': 'a.png'}]}]
    s_a_old = {**s_draft_only, 'id': 'hx-20261127-194503-cccc', 'drafts': render_drafts, 'receipts': render_receipt,
               'confirmed': {'draft': 0, 'at': '2026-11-27T11:10:00+00:00'}, 'active_recipe': rec_a}
    s_b_mid = {**s_draft_only, 'id': 'hx-20261127-194504-dddd', 'drafts': render_drafts, 'receipts': render_receipt,
               'confirmed': {'draft': 0, 'at': '2026-11-27T11:20:00+00:00'}, 'active_recipe': rec_b}
    store.save_session(s_b_mid)
    store.save_session(s_a_old)
    p_a_old = store.session_path(s_a_old['id'])
    p_b_mid = store.session_path(s_b_mid['id'])
    t_now = time.time()
    # 故意把旧 A 的文件 mtime 改成比 B 更新，验证排序按逻辑时间而非文件 mtime
    os.utime(p_b_mid, (t_now - 30, t_now - 30))
    os.utime(p_a_old, (t_now - 5, t_now - 5))
    s_a_cur = {**s_draft_only, 'id': 'hx-20261127-194505-eeee', 'drafts': render_drafts, 'receipts': render_receipt,
               'confirmed': {'draft': 0, 'at': '2026-11-27T11:30:00+00:00'}, 'active_recipe': rec_a}
    assert composer.repeated_preference_offer(s_a_cur) is None

    # 3c. 再来一轮 B(成片 11:35) 紧接 B(成片 11:20)：连续 2 次确认成片触发提议；session_only 不触发；taste.json 零写入
    s_b_cur = {**s_draft_only, 'id': 'hx-20261127-194506-ffff', 'drafts': render_drafts, 'receipts': render_receipt,
               'confirmed': {'draft': 0, 'at': '2026-11-27T11:35:00+00:00'}, 'active_recipe': rec_b}
    offer = composer.repeated_preference_offer(s_b_cur)
    assert offer is not None and offer['count'] == 2 and 'learn' in offer['say']
    assert composer.repeated_preference_offer({**s_b_cur, 'memory_scope': {'session_only': True}}) is None
    assert len(taste.load()['entries']) == before_taste_n

    # 4. P1 #3：session_only 即使触发 Reject（_note_reject）也绝不写 lessons.json；被 Reject 复合轮也不提前落盘
    from hexagent import engine_inspect, lessons
    monkeypatch.setenv('HEX_HARNESS', '1')
    lessons_before = json.dumps(lessons.load(), ensure_ascii=False)
    st_so = engine.start('拍写真，这次的选择只限这次，别记成长期口味', ['search', 'see'])
    s_so_disk = store.load_session(st_so['session'])
    s_so_disk['memory_scope'] = {'session_only': True, 'quote': '这次的选择只限这次'}
    store.save_session(s_so_disk)
    try:
        engine.turn({'ask': []}, st_so['session'])
    except engine.Reject:
        pass
    assert json.dumps(lessons.load(), ensure_ascii=False) == lessons_before

    s_so = {
        'id': 'hx-20261127-194507-1111', 'brief': '拍写真', 'aspects': {'用途': {'value': '写真'}, '模型': {'value': 'nano-banana'}},
        'messages': [{'role': 'user', 'text': '只限这次'}], 'memory_scope': {'session_only': True},
        'drafts': [{'model': 'nano-banana', 'rendered': {'prompt': 'p'}, 'hash': 'h1'}],
        'inspects': [], 'reviews': [], 'refs': [], 'confirmed': None, 'harness': True,
    }
    engine_inspect.record_review_learning(s_so, {'cause': 'prompt_drop'}, {'kept': [], 'fix': [{'what': '修光影', 'quote': '光'}]})
    engine_inspect.flush_pending_lessons(s_so)
    assert json.dumps(lessons.load(), ensure_ascii=False) == lessons_before

    # 被 Reject 的复合轮（未调用 flush_pending_lessons）绝不落盘 lessons.json
    s_rej = {**s_so, 'id': 'hx-20261127-194508-2222', 'memory_scope': {}}
    engine_inspect.record_review_learning(s_rej, {'cause': 'prompt_drop'}, {'kept': [], 'fix': [{'what': '不应落盘的失败项', 'quote': '错'}]})
    assert s_rej.get('_pending_lessons')
    assert json.dumps(lessons.load(), ensure_ascii=False) == lessons_before
    # 校验通过后 flush 才真正落盘
    engine_inspect.flush_pending_lessons(s_rej)
    assert '不应落盘的失败项' in json.dumps(lessons.load(), ensure_ascii=False)

    # 5. P2：预算充足时 alt_recipe 保留 light_detail；超长 10 要素 + taste_offer 在 _compact_report 后仍严守 ≤3450 字符
    rep_ab = {
        'understood': {}, 'next': {'do': 'draft'},
        'order': {'step': 'draft', 'shot_recipe': rec_ext},
        'version': '1.0.0a9.dev22',
    }
    lean_ab = engine_advice._compact_report(rep_ab)
    assert lean_ab['order']['shot_recipe']['alt_recipe'].get('light_detail')

    long_u = {f'要素{i}': {'value': '较长具体画面要求细节描述' * 12, 'source': 'user', 'quote': '原话引用' * 10} for i in range(12)}
    rep_to = {
        'understood': long_u,
        'classification': {k: {'domain': 'visual', 'origin': 'user'} for k in long_u},
        'next': {'do': 'wait', 'style_offer': '风格卡提议说明' * 18, 'taste_offer': offer},
        'order': {'step': 'wait', 'wait': True, 'goal': '交付成片'},
        'version': '1.0.0a9.dev22',
    }
    lean_to = engine_advice._compact_report(rep_to)
    assert len(json.dumps(lean_to, ensure_ascii=False)) <= 3450
