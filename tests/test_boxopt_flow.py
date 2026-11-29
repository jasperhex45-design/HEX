"""box-opt 开头流程：一轮约 3 个关键问题（按影响×不确定度）、一句“接下来我做什么”、问完 HEX 自己找参考再出稿、感觉词→手法（只作建议）。"""
import json
from test_dev11_n1b4_ask_first_model import Cli, ASKISH, _round
import pytest

from hexagent import craft, opening

TENSION = '两个武士在竹林里对决，要有张力'


def _start_brief(cli, brief, set_=(), unclear=()):
    cli.start(brief=brief, caps='search,open')
    return cli.turn({'brief': {'set': list(set_), 'unclear': list(unclear)}})


def test_tension_opening_asks_at_most_three_and_feeds_parameters(tmp_path):
    cli = Cli(tmp_path)
    o = _start_brief(cli, TENSION, [{'aspect': '主体', 'value': '两个武士在竹林里对决', 'source': 'user', 'quote': '两个武士在竹林里对决'}], ['用途'])
    sa = o['next']['suggested_ask']
    asp = [q['aspect'] for q in sa]
    assert len(sa) <= 3, asp
    assert all(q.get('feeds') for q in sa), sa                     # 每个问题都写了它喂给哪个参数
    assert '用途' in asp or '构图' in asp, asp                      # b1 基线漏问的那类
    assert o['next'].get('ask_rule')


def test_plan_line_is_shown_with_first_ask(tmp_path):
    cli = Cli(tmp_path)
    _start_brief(cli, TENSION, [], ['主体', '用途'])
    o = cli.turn({'ask': [{'aspect': '用途', 'q': '这张图用在哪里？', 'options': ['手机壁纸', '海报'], 'why': '决定画幅'}]})
    vis = json.dumps(o, ensure_ascii=False)
    assert opening.PLAN_LINE in vis


def test_after_one_round_hex_researches_then_drafts_without_asking_again(tmp_path):
    """R40：风格在第一轮已经定了（主体/模型也知道）→ 不进第二轮，直接自己找参考。"""
    cli = Cli(tmp_path)
    _start_brief(cli, TENSION + '，用通用写法', [{'aspect': '主体', 'value': '两个武士在竹林里对决', 'source': 'user', 'quote': '两个武士在竹林里对决'},
                                          {'aspect': '模型', 'value': 'generic', 'source': 'user', 'quote': '用通用写法'}], ['用途'])
    o = _round(cli, '风格', '要哪种张力？', ['仰拍压迫', '静中将发'], '静中将发')
    assert o['order']['step'] not in ASKISH, o['order']['step']
    assert o['order']['step'] == 'research' and 'technique' in o['order']['how']
    ref = {'src': '黑泽明 椿三十郎 结尾对决', 'found_by': 'host_search', 'query': '武士 对决 低机位', 'seen': 'none',
           'why': '对上张力', 'takeaways': ['低机位'], 'technique': '低机位+长焦压缩+出刀前一瞬', 'role': '构图', 'use': 'inspiration',
           'not_take': '不借具体人物'}
    o = cli.turn({'refs': [ref]})
    assert any('3–4 张' in w for w in o.get('warnings') or []), o.get('warnings')      # 少于 3 张只提醒，不拦
    assert o['order']['step'] == 'draft', o['order']['step']                            # 只找一次，不卡住


def test_craft_guide_translates_feeling_words_advisory():
    g = craft.guide(TENSION, 'generic', 'draft', figure=True)
    names = [f['word'] if 'word' in f else f.get('name') for f in g['feelings']]
    assert any('张力' in str(n) for n in names), g['feelings']
    txt = json.dumps(g, ensure_ascii=False)
    assert '低机位' in txt or '低角度' in txt
    assert g.get('anatomy')                                                            # 有人物：比例自检项


def test_unrelated_brief_gets_no_craft_noise():
    assert not craft.feelings_in('帮我把这张图的背景换成白色')


def test_soft_second_round_only_for_critical_model(tmp_path):
    """模型没答到（且不是内置默认路线）：补问一次；control 见上一条——模型已知时只问一轮。"""
    cli = Cli(tmp_path)
    _start_brief(cli, TENSION, [{'aspect': '主体', 'value': '两个武士在竹林里对决', 'source': 'user', 'quote': '两个武士在竹林里对决'}], ['用途'])
    o = _round(cli, '用途', '这张图用在哪里？', ['手机壁纸', '海报'], '手机壁纸')
    assert o['order']['step'] == 'ask_first' and '模型' in o['order']['how']


# ---------------------------------------------------------------- 比例自检（harness.check_inspect，核心改动待用户批准）
from hexagent import harness

P_ITEMS = [{'id': 'p-hand', 'check': '比例：手'}, {'id': 'i-flaw', 'check': '没有明显瑕疵'}]


def _ins(note_hand, ok_hand=True, verdict='show', flaw_note=None):
    return {'checks': [{'id': 'p-hand', 'ok': ok_hand, 'note': note_hand, 'effect': '手看起来像小孩的手，人物不可信', 'fix': '把手写大到和脸差不多'},
                       {'id': 'i-flaw', 'ok': True, **({'note': flaw_note} if flaw_note else {})}], 'verdict': verdict}


def test_proportion_check_needs_a_concrete_comparison_even_when_ok():
    errs, _ = harness.check_inspect(_ins('手没问题'), P_ITEMS)
    assert errs and '比较' in errs[0]
    errs, _ = harness.check_inspect(_ins('手掌长度约等于下巴到发际线，≈1 个脸长'), P_ITEMS)
    assert not errs, errs


def test_hedged_note_is_rejected():
    errs, _ = harness.check_inspect(_ins('手的比例未确定'), P_ITEMS)
    assert errs and '未确定' in errs[0]


def test_proportion_fail_must_redo_when_a_redo_is_left():
    bad = _ins('手掌只有脸的三分之一长', ok_hand=False, verdict='show')
    errs, _ = harness.check_inspect(bad, P_ITEMS, can_redo=True)
    assert errs and 'redo' in errs[0]
    errs, _ = harness.check_inspect(bad, P_ITEMS, can_redo=False)      # 次数用完：照实告诉用户，不拦
    assert not errs, errs


def test_copy_pasted_notes_are_rejected():
    errs, _ = harness.check_inspect(_ins('手掌长度约等于下巴到发际线，≈1 个脸长', flaw_note='手掌长度约等于下巴到发际线，≈1 个脸长'), P_ITEMS)
    assert errs and '同一句' in errs[0]


def test_figure_sessions_get_p_items_and_others_do_not():
    s = {'vision': {'carrier': '人物'}, 'messages': [], 'brief': '', 'aspects': {}}
    assert harness.figure(s)
    assert not harness.figure({'vision': {'carrier': '物件'}, 'messages': [], 'brief': '一杯咖啡', 'aspects': {}})
    assert [x['id'] for x in harness.p_checks()] == list(harness.P_CHECKS)


@pytest.mark.parametrize('brief, line, carrier, expected', [
    ('不引用个人截图。', '纸色封面，回字抽离内口。', '字形', False),
    ('不需要让人兴奋。', '暖白横卡上等距排列三行文字。', '文字', False),
    ('做提醒卡。', '右侧一个女孩站在纸箱旁。', '文字', True),
    ('做一张海报。', '纯色纸面。', '人物', True),
])
def test_synthetic_figure_rubric_uses_vision_line(brief, line, carrier, expected):
    s = {'vision': {'carrier': carrier, 'line': line},
         'messages': [{'role': 'user', 'text': brief}], 'brief': brief, 'aspects': {}}
    ids = {item['id'] for item in harness.image_rubric(s, {'lessons': []})}
    assert set(harness.P_CHECKS) & ids == (set(harness.P_CHECKS) if expected else set())


def test_synthetic_figure_without_vision_line_uses_legacy_subject():
    s = {'brief': '女孩站在门边', 'aspects': {}}
    assert harness.figure(s)
    s['vision'] = {'carrier': '物件'}
    assert harness.figure(s)


def test_preview_lists_main_technique_and_alternatives():
    from hexagent import render
    refs = {'r1': {'id': 'r1', 'src': '椿三十郎 结尾对决', 'technique': '长焦压缩+出刀前一瞬', 'main': True},
            'r2': {'id': 'r2', 'src': '英雄 竹林', 'technique': '高处俯拍+绿色主调', 'alt': True},
            'r3': {'id': 'r3', 'src': '卧虎藏龙 竹梢', 'technique': '仰拍+逆光剪影', 'alt': True},
            'r4': {'id': 'r4', 'src': '被否掉的', 'technique': 'x', 'alt': True, 'status': 'rejected'}}
    t = render.preview([], '内置出图', refs)
    assert '长焦压缩' in t and '1）高处俯拍' in t and '2）仰拍' in t and '被否掉' not in t and '换第 N 种' in t
    assert '换第' not in render.preview([], '内置出图', {})


def test_research_plan_has_technique_facet_before_first_draft_and_alt_refs_are_not_idle():
    from hexagent import research
    s = {'aspects': {'主体': {'value': '武士对决'}}, 'harness': True, 'drafts': [], 'brief': '', 'loop': False,
         'refs': [{'id': 'r1', 'src': 'a', 'takeaways': ['低机位'], 'technique': '低机位', 'main': True},
                  {'id': 'r2', 'src': 'b', 'takeaways': ['俯拍'], 'technique': '俯拍', 'alt': True}]}
    p = research.research_plan(s, True)
    assert p['facets'][0]['facet'] == '手法对比' and 'main: true' in p['facets'][0]['how']
    _, warns = research.fusion_report(s, [{'source': 'ref', 'ref': 'r1', 'what': '低机位', 'aspect': '构图'}], 'low angle', lambda *a: True)
    assert not any('r2' in w for w in warns), warns


def test_ask_first_order_says_ask_all_suggested_at_once(tmp_path):
    cli = Cli(tmp_path)
    o = _start_brief(cli, TENSION, [{'aspect': '主体', 'value': '两个武士在竹林里对决', 'source': 'user', 'quote': '两个武士在竹林里对决'}], ['用途'])
    n = len(o['next']['suggested_ask'])
    assert f'一共 {n} 问' in json.dumps(o['order'], ensure_ascii=False) and '一次问完' in json.dumps(o['order'], ensure_ascii=False)


def test_untitled_url_refs_show_site_name_not_raw_link():
    from hexagent import render
    t = render.preview([{'aspect': '构图', 'what': '左右相对', 'source': 'ref', 'ref': 'r1'}], '内置出图',
                       {'r1': {'id': 'r1', 'src': 'https://www.bjiff.com/da/x/201909/t1.html', 'technique': '双人相对', 'main': True}})
    assert 'bjiff.com 上的一张参考图' in t and 'https://' not in t


def test_text_check_only_for_text_bearing_uses():
    base = {'vision': None, 'messages': [], 'drafts': []}
    s = {**base, 'brief': '做个淘宝主图', 'aspects': {'用途': {'value': '淘宝主图'}}}
    ids = lambda s: [x['id'] for x in harness.image_rubric(s, {'lessons': []})]
    assert 'i-text' in ids(s)
    assert 'i-text' not in ids({**base, 'brief': '手机壁纸', 'aspects': {'用途': {'value': '手机壁纸'}}})


def test_use_is_asked_even_if_host_did_not_list_it_unclear(tmp_path):
    cli = Cli(tmp_path)
    o = _start_brief(cli, TENSION + '，用通用写法', [{'aspect': '主体', 'value': '两个武士在竹林里对决', 'source': 'user', 'quote': '两个武士在竹林里对决'},
                                          {'aspect': '模型', 'value': 'generic', 'source': 'user', 'quote': '用通用写法'}], [])
    asp = [q['aspect'] for q in o['next'].get('suggested_ask') or []]
    assert '用途' in asp and len(asp) <= 3, asp


def test_preview_main_ref_follows_this_drafts_decisions():
    from hexagent import render
    refs = {'r1': {'id': 'r1', 'src': '旧主参考', 'technique': '对称交叉', 'main': True},
            'r3': {'id': 'r3', 'src': '十三刺客', 'technique': '高位斜劈对低位招架'},
            'r2': {'id': 'r2', 'src': '竹林', 'technique': '竖竹节奏', 'alt': True}}
    t = render.preview([{'aspect': '构图', 'what': '斜劈对招架', 'source': 'ref', 'ref': 'r3'}], '内置出图', refs)
    assert '「十三刺客」的做法' in t and '旧主参考」的做法' not in t


# ---------------------------------------------------------------- FIX-SPEC P0-4：三档自检 + 比例写数字 + 动作可读
TRI = [{'id': 'p-hand', 'check': '比例：手'}, {'id': 'i-feel', 'check': '第一眼的感觉对得上「暖」'}, {'id': 'i-action', 'check': harness.ACTION_CHECK}]


def _tri(hand, feel, action, verdict='show'):
    return {'checks': [{'id': 'p-hand', **hand}, {'id': 'i-feel', **feel}, {'id': 'i-action', **action}], 'verdict': verdict}


OKF = {'status': 'pass', 'note': '窗里三处暖光照亮了半条街'}
OKA = {'status': 'pass', 'note': '她低头看着书页，右手翻页'}
OKH = {'status': 'pass', 'note': '拳宽≈0.5 头宽，手掌≈0.9 脸长'}


def test_inspect_tristate_preserves_subjective_and_occluded_unknowns():
    errs, res = harness.check_inspect(_tri(OKH, {'status': 'cannot_judge', 'note': '暖不暖要看他的口味'}, OKA), TRI)
    assert not errs and res['unsure'] and not res['problems'], (errs, res)
    errs, res = harness.check_inspect(_tri({'status': 'cannot_judge', 'note': '手被挡住一半'}, OKF, OKA), TRI)
    assert not errs and res['unknown'] == ['p-hand'] and res['blocking_unknown'] == ['p-hand']
    assert res['checks'][0]['observed_status'] == 'unknown' and res['checks'][0]['ok'] is None


def test_proportion_check_requires_numbers():
    errs, _ = harness.check_inspect(_tri({'status': 'pass', 'note': '手和脸相比大小正常'}, OKF, OKA), TRI)
    assert errs and '数字' in errs[0]


def test_samurai_v2_fist_twice_head_cannot_pass_as_perspective():
    note = '拳≈1 头宽，前臂≈2 头长，可能与透视有关'
    errs, _ = harness.check_inspect(_tri({'status': 'pass', 'note': note}, OKF, OKA), TRI)
    assert errs and ('透视' in errs[0] or '常识' in errs[0]), errs
    errs, _ = harness.check_inspect(_tri({'status': 'pass', 'note': '拳≈1 头宽，前臂≈2 头长，手离镜头更近，近大远小'}, OKF, OKA), TRI)
    assert errs and '常识' in errs[0], errs


def test_action_readability_sleeping_vs_reading():
    errs, _ = harness.check_inspect(_tri(OKH, OKF, {'status': 'pass', 'note': '她眼睛闭合，手放在书上'}), TRI)
    assert errs and '自相矛盾' in errs[0]


def test_pending_user_items_not_listed_as_flaws():
    errs, res = harness.check_inspect(_tri(OKH, {'status': 'cannot_judge', 'note': '暖意够不够要看他的感受'}, OKA), TRI)
    assert not errs and not res['problems'] and not res['failed']


# ---------------------------------------------------------------- FIX-SPEC P0-2：感觉词翻译不能翻反
def test_feel_word_warm_rejects_all_over_warm_not_deep_blue():
    # R41（aesthetic-gap，用户 11:30 批准）：暖 = 冷/中性环境里 15–30% 的暖；深蓝夜和低调不再算错，全图暖黄才算俗套
    assert not craft.against('冬天晚上的小镇，有氛围、暖暖的那种感觉', 'winter town at night, low-key, muted colors, deep blue sky, one lit window')
    w = craft.against('冬天晚上的小镇，暖暖的', 'all-over warm golden filter, every window glowing')
    assert w and '温暖' in w[0] and 'all-over warm' in w[0]


def test_warm_and_appetite_levers_are_concrete():
    g = craft.guide('暖暖的小镇', 'generic', 'draft')
    t = json.dumps(g, ensure_ascii=False)
    assert '15%–30%' in t and '3 个' not in t and '中高调' not in t
    g = craft.guide('奶茶看着不太有食欲', 'generic', 'critique_research_plan')
    t = json.dumps(g, ensure_ascii=False)
    assert '冷凝水珠' in t and '逆光' in t and '冰块' in t


# ---------------------------------------------------------------- FIX-SPEC P1-1：4 个实测 brief 的第一轮题位
S1 = '用 HEX 帮我画张图：一个武士在雨夜里准备拔刀，要有张力，帅一点。'
S2 = '用 HEX 帮我出张图，想要冬天晚上的小镇，有氛围、暖暖的那种感觉，拿来当电脑壁纸。'
S3 = '用 HEX 帮我做张海报，我家奶茶店出新品了，叫「桂花乌龙」，海报上要有字。'
S4 = '用 HEX 帮我画个女孩在咖啡馆窗边看书，插画那种感觉。'


def _first_round(tmp_path, brief, set_=()):
    cli = Cli(tmp_path)
    o = _start_brief(cli, brief + '，用通用写法', list(set_) + [{'aspect': '模型', 'value': 'generic', 'source': 'user', 'quote': '用通用写法'}], [])
    return [q['aspect'] for q in o['next'].get('suggested_ask') or []], o['next'].get('suggested_ask') or []


def test_fidelity_question_only_when_named_work_or_product(tmp_path):
    for i, b in enumerate((S1, S4)):
        asp, _ = _first_round(tmp_path / f'case{i}', b)   # Windows 会去掉目录名末尾的空格（S1[:6] 是「用 HEX 」），用安全的名字
        assert '身份' not in asp and '模型' not in asp, (b, asp)


def test_illustration_triggers_style_pick(tmp_path):
    asp, qs = _first_round(tmp_path, S4)
    q = [x for x in qs if x['aspect'] == '风格'][0]
    assert '插画画风' in q['q'] and any('水彩' in o for o in q['options'])


def test_food_poster_asks_packaging_and_shop_name_option(tmp_path):
    asp, qs = _first_round(tmp_path, S3, [{'aspect': '用途', 'value': '海报', 'source': 'user', 'quote': '海报'},
                                         {'aspect': '主体', 'value': '桂花乌龙', 'source': 'user', 'quote': '桂花乌龙'}])
    assert '包装' in asp and '画面文字' in asp, asp
    t = [x for x in qs if x['aspect'] == '画面文字'][0]
    assert any('店名' in o for o in t['options'])


def test_opening_line_comes_first(tmp_path):
    cli = Cli(tmp_path)
    _start_brief(cli, TENSION, [], ['主体', '用途'])
    o = cli.turn({'ask': [{'aspect': '用途', 'q': '这张图用在哪里？', 'options': ['手机壁纸', '海报'], 'why': '决定画幅'}]})
    assert (o.get('user_text') or '').startswith('我先问你几个'), o.get('user_text')


def test_s3_vague_text_aspect_still_asks_for_shop_name(tmp_path):
    """s3 复测：宿主把「海报上要有字」也记成一条画面文字，不能因此跳过“还要哪些字”。"""
    asp, _ = _first_round(tmp_path, S3, [{'aspect': '用途', 'value': '海报', 'source': 'user', 'quote': '海报'},
                                        {'aspect': '主体', 'value': '桂花乌龙', 'source': 'user', 'quote': '桂花乌龙'},
                                        {'aspect': '画面文字', 'value': '海报上要有字', 'source': 'user', 'quote': '海报上要有字'}])
    assert '画面文字' in asp and '包装' in asp, asp


def test_s4_style_set_to_bare_illustration_still_asks_paint_style(tmp_path):
    """s4 复测：宿主把「插画那种感觉」记成 风格=插画，画风问题仍要问。"""
    asp, qs = _first_round(tmp_path, S4, [{'aspect': '主体', 'value': '女孩在咖啡馆窗边看书', 'source': 'user', 'quote': '女孩在咖啡馆窗边看书'},
                                        {'aspect': '风格', 'value': '插画', 'source': 'user', 'quote': '插画那种感觉'}])
    assert any('画风' in q['q'] for q in qs), qs


def test_delegate_after_first_round_still_researches_once(tmp_path):
    """s1 复测：第一轮问完，用户回「你看着办」——不再问，但参考照样自己找一次（不能直接跳到出稿、没有参考）。"""
    cli = Cli(tmp_path)
    _start_brief(cli, S1, [{'aspect': '主体', 'value': '武士', 'source': 'user', 'quote': '一个武士'}], ['用途'])
    cli.turn({'ask': [{'aspect': '用途', 'q': '这张图用在哪里？', 'options': ['手机壁纸', '海报'], 'why': '决定画幅'}]})
    o = cli.turn({'user': '你看着办', 'intent': {'reply': 'delegate', 'quote': '你看着办'}})
    assert o['next']['do'] == 'research', o['next']


def test_prompt_only_draft_also_lists_alternative_refs():
    from hexagent import render
    refs = {'r1': {'id': 'r1', 'src': 'https://a.example/x?i=1', 'technique': '近景聚焦眼神与刀刃', 'main': True},
            'r2': {'id': 'r2', 'src': 'https://b.example/y', 'technique': '低重心蹲姿，衣摆斜线', 'alt': True}}
    t = render.draft({'id': 'generic', 'label': '通用'}, {'prompt': 'p'}, 'm', [{'what': '冷蓝', 'source': 'ref', 'ref': 'r1'}], refs, {})
    assert '【参考】' in t and '换第 N 种' in t and 'https://' not in t


# ---------------------------------------------------------------- i-gear：道具朝向与挂法（s1 复测：刀佩反了）
def _gear_s(brief, vision_line=''):
    return {'messages': [{'role': 'user', 'text': brief}], 'brief': brief, 'aspects': {}, 'vision': {'carrier': '人物', 'line': vision_line, 'feeling': '紧张', 'lock': [], 'explore': []}}


def _gear_ins(note, ok=True, verdict='show'):
    return {'checks': [{'id': 'i-gear', 'ok': ok, 'note': note, 'effect': '懂刀的人一眼看出佩反了，帅感打折', 'fix': '刀佩左腰、右手横过身体握柄'}],
            'verdict': verdict}


def test_figure_with_sword_gets_gear_check_and_lefty_is_respected():
    items = harness.gear_items(_gear_s(S1))
    assert items and items[0]['id'] == 'i-gear' and items[0]['sword'] is True
    assert harness.gear_items(_gear_s('画一个左撇子剑客，右腰佩刀'))[0]['sword'] is False
    assert harness.gear_items(_gear_s('画一个女孩在海边散步')) == []
    assert 'i-gear' in [x['id'] for x in harness.image_rubric({**_gear_s(S1), 'drafts': [], 'refs': [], 'id': 'x'})]


def test_gear_note_must_name_side_and_hand():
    items = harness.gear_items(_gear_s(S1))
    errs, _ = harness.check_inspect(_gear_ins('刀的位置正常'), items)
    assert errs and '哪只手' in errs[0]
    errs, _ = harness.check_inspect(_gear_ins('刀佩左腰、刃朝上，右手横过身体握柄，左手扶鞘口'), items)
    assert not errs, errs


def test_sword_worn_on_right_hip_cannot_pass_and_must_redo():
    items = harness.gear_items(_gear_s(S1))
    errs, _ = harness.check_inspect(_gear_ins('刀佩在右腰，右手在右侧握柄向外拔'), items)
    assert errs and '左腰' in errs[0]
    errs, _ = harness.check_inspect(_gear_ins('刀佩在右腰，右手在右侧握柄向外拔', ok=False), items, can_redo=True)
    assert errs and 'redo' in errs[0]
    errs, _ = harness.check_inspect(_gear_ins('刀佩在右腰，右手在右侧握柄向外拔', ok=False, verdict='redo'), items, can_redo=True)
    assert not errs, errs
    lefty = harness.gear_items(_gear_s('画一个左撇子剑客，右腰佩刀'))
    assert not harness.check_inspect(_gear_ins('刀佩在右腰，左手握柄'), lefty)[0]


def test_stylized_figures_skip_realistic_ratio_limits():
    """审核二号 C-2：Q 版/夸张画风里拳头大、手大是有意的，不按写实上限判错。"""
    note = '拳宽≈1.2 头宽，故意夸张'
    real = [{'id': 'p-hand', 'check': '比例：手'}]
    assert harness.check_inspect({'checks': [{'id': 'p-hand', 'ok': True, 'note': note}], 'verdict': 'show'}, real)[0]
    assert not harness.check_inspect({'checks': [{'id': 'p-hand', 'ok': True, 'note': note}], 'verdict': 'show'}, [{**real[0], 'stylized': True}])[0]
    assert harness.stylized({'messages': [{'role': 'user', 'text': '画个Q版武士'}], 'aspects': {}})


def test_ref_options_say_honestly_when_the_image_was_not_seen():
    from hexagent import render
    refs = {'r1': {'id': 'r1', 'src': 'https://a.example/x', 'technique': '近景', 'main': True, 'seen': 'image'},
            'r2': {'id': 'r2', 'src': 'https://b.example/y', 'technique': '蹲姿', 'alt': True, 'seen': 'page_text', 'found_by': 'host_search'},
            'r3': {'id': 'r3', 'src': 'https://c.example/z', 'technique': '宽构图', 'alt': True, 'seen': 'none', 'found_by': 'host_search'}}
    t = '\n'.join(render.ref_options(refs))
    assert '只看了文字介绍' in t and '没打开看过' in t and '近景）' not in t, t


def test_revision_ref_without_technique_still_replaces_old_main():
    """f3 复测：改稿用了新参考（没写 technique），样图说明却还说“主要借的是”第一版的参考。"""
    from hexagent import render
    refs = {'r1': {'id': 'r1', 'src': 'https://a.com/x', 'main': True, 'status': 'adopted', 'technique': '黄底对比', 'seen': 'none', 'found_by': 'host_search'},
            'r2': {'id': 'r2', 'src': 'https://b.com/y', 'alt': True, 'status': 'candidate', 'technique': '分层', 'seen': 'page_text'},
            'r4': {'id': 'r4', 'src': 'https://deng.shop/z', 'status': 'adopted', 'technique': None, 'takeaways': ['深琥珀茶色'], 'seen': 'none', 'found_by': 'host_search'}}
    out = render.ref_options(refs, ['r4'])
    assert out[0].startswith('这版主要借的是「deng.shop 上的一张参考图」的做法：深琥珀茶色')
    assert 'a.com' not in out[0]


def test_local_file_ref_is_not_shown_as_a_path():
    """f4 复测：改稿把上一版图当参考，聊天里冒出 /home/box/.codex/generated_images/... 整条路径。"""
    from hexagent import render
    assert render.ref_name({'src': '/home/box/.codex/generated_images/t/exec-1.png'}) == '上一版的图'
    assert render.ref_name({'src': 'C:\\\\Users\\\\1\\\\out.png'}) == '上一版的图'
    assert render.ref_name({'src': 'https://www.zcool.com.cn/work/x'}) == 'zcool.com.cn 上的一张参考图'


def test_s4_host_guessed_use_still_asks_use(tmp_path):
    """f4 复测：宿主自己把用途记成「欣赏用的场景插画」（source=hex），开头就只问了 2 题、没问用途——猜的不算知道。"""
    asp, _ = _first_round(tmp_path, S4, [{'aspect': '主体', 'value': '女孩在咖啡馆窗边看书', 'source': 'user', 'quote': '女孩在咖啡馆窗边看书'},
                                        {'aspect': '风格', 'value': '插画', 'source': 'user', 'quote': '插画那种感觉'},
                                        {'aspect': '用途', 'value': '欣赏用的场景插画', 'source': 'hex', 'why': '用户没指定用途'}])
    assert '用途' in asp and '风格' in asp, asp


def _known(cli):
    _start_brief(cli, TENSION + '，用通用写法', [{'aspect': '主体', 'value': '两个武士在竹林里对决', 'source': 'user', 'quote': '两个武士在竹林里对决'},
                                          {'aspect': '模型', 'value': 'generic', 'source': 'user', 'quote': '用通用写法'}], ['用途'])


def test_r40_soft_second_round_asks_only_style_when_still_open(tmp_path):
    """R40（用户 10:55：保留“最多两轮”软上限）：第一轮答完风格还没定 → 第二轮只补风格；第二轮后不再问。"""
    cli = Cli(tmp_path)
    _known(cli)
    o = _round(cli, '用途', '这张图用在哪里？', ['手机壁纸', '海报'], '手机壁纸')
    assert o['order']['step'] == 'ask_first' and '风格' in o['order']['how'] and '用途' not in o['order']['how'].split('只补问')[-1], o['order']
    o = _round(cli, '风格', '想要哪种张力？', ['仰拍压迫', '静中将发'], '静中将发')
    assert o['order']['step'] == 'research', o['order']['step']          # 最多两轮


def test_r40_no_second_round_after_delegation(tmp_path):
    cli = Cli(tmp_path)
    _known(cli)
    cli.turn({'ask': [{'aspect': '用途', 'q': '这张图用在哪里？', 'options': ['手机壁纸', '海报'], 'why': '决定画幅'}]})
    o = cli.turn({'user': '你看着办', 'intent': {'reply': 'delegate', 'quote': '你看着办'}})
    assert o['next']['do'] == 'research', o['next']


def test_r40_config_one_round_skips_style_second_round(tmp_path):
    cli = Cli(tmp_path)
    (tmp_path / 'config.json').write_text(json.dumps({'limits': {'ask_rounds': 1}}), encoding='utf-8')
    _known(cli)
    o = _round(cli, '用途', '这张图用在哪里？', ['手机壁纸', '海报'], '手机壁纸')
    assert o['order']['step'] == 'research', o['order']['step']


def test_r40_never_a_third_round_even_if_style_still_open(tmp_path):
    cli = Cli(tmp_path)
    _known(cli)
    _round(cli, '用途', '这张图用在哪里？', ['手机壁纸', '海报'], '手机壁纸')
    cli.turn({'ask': [{'aspect': '风格', 'q': '想要哪种张力？', 'options': ['仰拍压迫', '静中将发'], 'why': '决定机位和光'}]})
    o = cli.turn({'user': '还没想好', 'intent': {'reply': 'question', 'quote': '还没想好'}})
    assert o['order']['step'] == 'research', o['order']['step']
