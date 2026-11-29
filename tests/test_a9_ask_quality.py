"""a9-dev2：提问质量——问题是给画面定方向的，每个问题都必须有效。只提醒、不拒收。"""
from pathlib import Path

import pytest
from conftest import ok

from hexagent import asking, engine, hosts, store

GOOD = {'aspect': '光', 'q': '雨夜里的光从哪来？', 'options': ['远处路灯的暖光', '近处店招的冷霓虹'],
        'why': '光源方向和冷暖决定整张图的明暗与色调'}


def _w(*qs):
    return asking.review_asks(list(qs))


# ---------------------------------------------------------------- 1. 字面核对
def test_good_question_gets_no_warning():
    assert _w(GOOD) == []


def test_missing_why_is_flagged():
    q = {k: v for k, v in GOOD.items() if k != 'why'}
    w = _w(q)
    assert len(w) == 1 and w[0].startswith('提问：') and 'why' in w[0]


def test_short_why_is_flagged():
    assert any('why' in x for x in _w({**GOOD, 'why': '想知道'}))


@pytest.mark.parametrize('text', ['采样步数想用多少？', 'CFG 和 seed 要不要固定？', '要不要换个 LoRA？'])
def test_technical_parameters_are_not_for_the_user(text):
    w = _w({**GOOD, 'q': text})
    assert any('技术参数' in x for x in w)


def test_technical_words_in_options_are_flagged_too():
    assert any('技术参数' in x for x in _w({**GOOD, 'options': ['步数 30', '步数 50']}))


@pytest.mark.parametrize('text', ['还有什么要补充的吗？', '你觉得怎么样？', '还有别的想法吗？'])
def test_filler_questions_are_flagged(text):
    assert any('泛问' in x for x in _w({**GOOD, 'q': text}))


def test_single_option_is_not_a_choice():
    assert any('只有 1 个选项' in x for x in _w({**GOOD, 'options': ['远处路灯的暖光']}))


def test_duplicate_options_are_flagged():
    assert any('重复' in x for x in _w({**GOOD, 'options': ['暖光', '暖 光']}))


def test_open_visual_question_without_options_is_flagged():
    w = _w({'aspect': '风格', 'q': '想要什么样的风格？', 'options': [], 'why': '风格决定光色构图的整体走向'})
    assert any('没给选项' in x for x in w)


def test_open_question_about_subject_is_fine():
    assert _w({'aspect': '主体', 'q': '画面里主要拍什么？', 'options': [], 'why': '主体决定构图重心'}) == []


def test_each_question_is_tagged_with_its_position():
    w = _w(GOOD, {**GOOD, 'q': '还有什么要补充的吗？'})
    assert w and all('第 2 个问题' in x for x in w)


# ---------------------------------------------------------------- 2. 引擎接入：提醒但不拒收
def test_engine_warns_but_still_accepts_a_weak_question():
    engine.start('帮我做一张图', [])
    out = ok({'ask': [{'aspect': '风格', 'q': '想要什么样的风格？', 'options': []}]})
    assert out['ask_pack'] and out['user_text']
    assert any(w.startswith('提问：') for w in out['warnings'])


def test_engine_gives_no_question_warning_for_a_good_ask():
    engine.start('帮我做一张雨夜的街头照片', [])
    out = ok({'ask': [GOOD]})
    assert not any(w.startswith('提问：') for w in out.get('warnings', []))


# ---------------------------------------------------------------- 3. 现成追问骨架：贴题 + 带 why + 自己不被提醒
def _skeleton(brief, host='Codex'):
    engine.start(brief, [], host=host)
    ok({'brief': {'set': [], 'unclear': ['风格']}})
    return engine.advise(store.load_session())['suggested_ask']


def test_skeleton_questions_all_carry_a_reason():
    sa = _skeleton('帮我做一张图')
    assert sa and all(isinstance(q.get('why'), str) and len(q['why']) >= 4 for q in sa)


def test_skeleton_passes_its_own_quality_check():
    """骨架是给“不爱问”的宿主原样提交的：它自己不能触发提问提醒。"""
    sa = _skeleton('帮我做一张图')
    assert asking.review_asks(sa) == []
    out = ok({'ask': sa})
    assert not any(w.startswith('提问：') for w in out.get('warnings', []))


@pytest.mark.parametrize('brief,marker', [
    ('我想做一张耳机的电商图', '干净棚拍'),
    ('帮我画一张人像写真', '自然光写实'),
    ('我想要一张夜景跑车', '胶片街拍'),
    ('做一个小红书封面', '留白版式'),
])
def test_style_options_follow_the_subject(brief, marker):
    style = next(q for q in _skeleton(brief) if q['aspect'] == '风格')
    assert any(marker in o for o in style['options'])
    assert 2 <= len(style['options']) <= 4


def test_unknown_subject_falls_back_to_generic_styles():
    style = next(q for q in _skeleton('帮我做一张图') if q['aspect'] == '风格')
    assert style['options'] == hosts.STYLE_OPTIONS


def test_domain_options_do_not_use_empty_words():
    from hexagent.text import empty_words
    for _, opts in hosts.STYLE_BY_DOMAIN:
        for o in opts:
            assert empty_words(o) == [], o


# ---------------------------------------------------------------- 4. 人格层：SKILL.md 与宿主规则里确实写了
def test_skill_opens_with_the_expert_persona_before_the_protocol():
    text = (Path(__file__).parent.parent / 'SKILL.md').read_text(encoding='utf-8')
    assert text.index('你是谁') < text.index('HEX（宿主使用说明）')
    intro = text[:text.index('HEX（宿主使用说明）')]
    for must in ('把用户的认知负担降到最低', '少问先出', '风格服从需求',
                 '制片与毒舌审片分权', '说人话'):
        assert must in intro


def test_host_rules_include_the_question_standard():
    assert any('问题是给画面定方向的' in r and 'why' in r for r in engine.HOST_RULES)


# ---------------------------------------------------------------- 5. Codex 独立测试发现的问题（a9-dev2 复测）
def test_car_avatar_gets_car_styles_not_portrait_styles():
    """「做一张头像，拍一辆车」：头像是用途，车才是主体——不能因为出现“头像”就给人像选项。"""
    engine.start('做一张头像，拍一辆车', [], host='Codex')
    ok({'brief': {'set': [{'aspect': '主体', 'value': '一辆车', 'source': 'user', 'quote': '一辆车'},
                          {'aspect': '用途', 'value': '头像', 'source': 'user', 'quote': '头像'}], 'unclear': ['风格']}})
    style = next(q for q in engine.advise(store.load_session())['suggested_ask'] if q['aspect'] == '风格')
    assert any('胶片街拍' in o for o in style['options'])
    assert not any('真实肤色' in o or '剧照人物' in o for o in style['options'])


def test_subject_outweighs_the_rest_of_the_sentence():
    assert any('胶片街拍' in o for o in hosts._style_options('做一张头像，拍一辆车', '一辆车', '头像'))
    assert any('胶片街拍' in o for o in hosts._style_options('做一张头像，拍一辆车'))   # 没登记主体：整句里车的命中数不输头像
    # 只说头像、没有别的线索：头像是用途词，不能决定题材——走通用选项，不能假设是人
    assert hosts._style_options('做一张头像') == hosts.STYLE_OPTIONS


MODELS7 = ['FLUX', 'GPT 图像', 'Midjourney', 'Gemini 图像', 'Qwen-Image', '只要提示词（通用写法）', '你定吧']


def test_model_question_always_keeps_prompt_only_and_delegate():
    for cap in (4, 5):
        opts = hosts._model_options(MODELS7, cap)
        assert len(opts) == cap
        assert '只要提示词（通用写法）' in opts and '你定吧' in opts
        assert opts[:cap - 2] == MODELS7[:cap - 2]          # 其余按已有的相关度顺序，不是乱截


def test_model_question_without_prompt_only_still_has_delegate():
    opts = hosts._model_options(['FLUX', 'Midjourney'], 4)
    assert opts == ['FLUX', 'Midjourney', '你定吧']


def test_model_skeleton_fits_the_hosts_option_limit_and_passes_ask_validation():
    for host, cap in (('Codex', 5), ('Claude Code', 4)):
        engine.start('做一张图', [], host=host)
        ok({'brief': {'set': [], 'unclear': ['风格']}})
        qs = engine.advise(store.load_session()).get('suggested_ask') or []
        mq = [q for q in qs if q['aspect'] == '模型']
        for q in mq:                                          # 骨架最多 3 问，模型问题不一定排得进
            assert len(q['options']) <= cap and '只要提示词（通用写法）' in q['options']
        if qs:
            ok({'ask': qs})


@pytest.mark.parametrize('prompt', ['暖阳斜照店面，店面位于画面中央，木质招牌，暖黄色调，街角实拍风格，真实质感，细节清晰自然，竖版构图'])
def test_critique_recognizes_common_chinese_light_and_composition(prompt):
    from hexagent import critique
    notes = critique.check(prompt)
    assert not any('光的描述' in n for n in notes) and not any('构图或景别' in n for n in notes)


def test_critique_still_flags_a_prompt_with_no_light_or_composition():
    from hexagent import critique
    notes = critique.check('一只猫，毛茸茸，蓝色的眼睛，很可爱，坐着，看着镜头，毛发细节清晰可见，写实风格')
    assert any('光的描述' in n for n in notes)


def test_version_is_consistent_across_package_and_docs():
    import re
    from hexagent import __version__
    root = Path(__file__).parent.parent
    pyproject = re.search(r'^version\s*=\s*"([^"]+)"', (root / 'pyproject.toml').read_text(encoding='utf-8'), re.M).group(1)
    assert pyproject == __version__
    readme = (root / 'README.md').read_text(encoding='utf-8')
    assert __version__.replace('.dev', '-dev') in readme or __version__ in readme
    assert 'hex-agent-1.0.0a8' not in readme
    for tool in ('hex_start', 'hex_turn', 'hex_status', 'hex_taste', 'hex_style', 'hex_guide'):
        assert tool in readme


# ---------------------------------------------------------------- 6. 真实对话截图暴露的问题：重复编号 + 推荐混进问题句
def test_strip_labels_removes_letter_and_number_prefixes_but_not_real_content():
    opts = ['A. 塔内远景', 'B. B. 贴近人物', 'C、贴近壁画', '(D) 逆光', '1. 暖光', '2）冷光', '2.39:1 宽幅', '3D 渲染', 'A']
    q = {'q': '想要什么画面关系？', 'aspect': '构图', 'options': list(opts)}
    notes = asking.strip_labels([q])
    assert q['options'] == ['塔内远景', '贴近人物', '贴近壁画', '逆光', '暖光', '冷光', '2.39:1 宽幅', '3D 渲染', 'A']
    assert len(notes) == 1 and notes[0].startswith('提问：') and '编号' in notes[0]


def test_strip_labels_is_a_noop_on_clean_options():
    q = {'q': '想要什么画面关系？', 'aspect': '构图', 'options': ['塔内远景', '贴近人物']}
    assert asking.strip_labels([q]) == [] and q['options'] == ['塔内远景', '贴近人物']


def test_user_never_sees_doubled_labels():
    """截图里的情形：宿主把选项写成「A. 塔内远景」，HEX 又加一次 A.，用户看到「A. A. 塔内远景」。"""
    engine.start('一个和尚看这套壁画，在一个佛塔里', [])
    out = ok({'ask': [{'aspect': '构图', 'q': '你想让和尚和壁画呈现什么样的画面关系？', 'why': '关系决定景别和机位',
                       'options': ['A. 塔内远景：和尚背对镜头站在壁画前', 'B. 贴近人物：从侧后方看过去', 'C. 贴近壁画：细节占满画面']}]})
    assert 'A. A.' not in out['user_text'] and 'B. B.' not in out['user_text'] and 'C. C.' not in out['user_text']
    assert out['user_text'].count('A. 塔内远景') == 1
    assert any('编号' in w for w in out['warnings'])


def test_recommendation_is_rendered_after_the_options_and_marked_optional():
    engine.start('一个和尚看这套壁画，在一个佛塔里', [])
    out = ok({'ask': [{'aspect': '构图', 'q': '你想让和尚和壁画呈现什么样的画面关系？', 'why': '关系决定景别和机位',
                       'options': ['塔内远景', '贴近人物', '贴近壁画'],
                       'recommend': {'pick': 1, 'why': '能同时看清他在凝视，也感受到壁画的压迫尺度'}}]})
    text = out['user_text']
    assert text.index('C. 贴近壁画') < text.index('我倾向 A：') and '你也可以选别的' in text
    assert '我建议' not in text.split('A. 塔内远景')[0]          # 问题句里没有推荐
    assert not any(w.startswith('提问：') for w in out.get('warnings', []))


@pytest.mark.parametrize('rec', [{'pick': 0, 'why': '理由足够长'}, {'pick': 4, 'why': '理由足够长'}, {'pick': 1, 'why': '短'},
                                  {'pick': '1', 'why': '理由足够长'}, {'pick': True, 'why': '理由足够长'}, 'A'])
def test_bad_recommend_is_rejected(rec):
    from conftest import rejected
    engine.start('一个和尚看这套壁画，在一个佛塔里', [])
    msg = rejected({'ask': [{'aspect': '构图', 'q': '你想让和尚和壁画呈现什么样的画面关系？', 'why': '关系决定景别和机位',
                             'options': ['塔内远景', '贴近人物', '贴近壁画'], 'recommend': rec}]})
    assert 'recommend' in msg


def test_recommendation_inside_the_question_sentence_is_flagged():
    w = _w({**GOOD, 'q': '雨夜里的光从哪来？我建议选 A：路灯的暖光更自然'})
    assert any('夹带了推荐' in x and 'recommend' in x for x in w)


def test_native_option_card_carries_the_reason_on_the_recommended_option():
    engine.start('一个和尚看这套壁画，在一个佛塔里', [], host='Claude Code')
    out = ok({'ask': [{'aspect': '构图', 'q': '你想让和尚和壁画呈现什么样的画面关系？', 'why': '关系决定景别和机位',
                       'options': ['塔内远景', '贴近人物', '贴近壁画'], 'recommend': {'pick': 2, 'why': '神情最能打动人'}}]})
    opts = out['ask_pack']['arguments']['questions'][0]['options']
    assert [o['description'] for o in opts] == ['', '推荐：神情最能打动人', '']


def test_engine_blocks_a_recommendation_inside_the_question_before_the_user_sees_it():
    from conftest import rejected
    engine.start('一个和尚看这套壁画，在一个佛塔里', [])
    msg = rejected({'ask': [{'aspect': '构图', 'why': '关系决定景别和机位',
                             'q': '你想让和尚和壁画呈现什么样的画面关系？我建议选 A：能同时看清他在凝视',
                             'options': ['塔内远景', '贴近人物', '贴近壁画']}]})
    assert 'recommend' in msg and '以为你已经替他选了' in msg
    # 按提示改成 recommend 后可以通过，且没有消耗一轮追问机会（被拒时本轮什么都没写）
    out = ok({'ask': [{'aspect': '构图', 'why': '关系决定景别和机位', 'q': '你想让和尚和壁画呈现什么样的画面关系？',
                       'options': ['塔内远景', '贴近人物', '贴近壁画'], 'recommend': {'pick': 1, 'why': '能同时看清他在凝视'}}]})
    assert '我倾向 A' in out['user_text']


# ---------------------------------------------------------------- 7. Codex 复测 a9-dev3 的新发现
@pytest.mark.parametrize('subject,use,brief,marker,forbidden', [
    ('一只猫', '头像', '做一张猫头像', '毛发细节', '真实肤色'),
    ('一座建筑', '头像', '做一张建筑头像，主体是一座建筑', '真实材质', '人车接触'),
    ('一座佛塔', '', '佛塔里的和尚', '日光方向', '人车接触'),
    ('女孩', '头像', '女孩头像', '真实肤色', '毛发细节'),
])
def test_codex_dev3_style_cases(subject, use, brief, marker, forbidden):
    opts = hosts._style_options(brief, subject, use)
    assert any(marker in o for o in opts) and not any(forbidden in o for o in opts)


def test_no_style_option_assumes_a_person_unless_the_subject_is_one():
    for keys, opts in hosts.STYLE_BY_DOMAIN:
        if '人像' not in keys:
            assert not any('人车接触' in o for o in opts), keys


def test_critique_ignores_exclusion_phrases_and_bare_time_words():
    from hexagent import critique
    no_comp = critique.check('一只猫，毛茸茸，蓝色眼睛，画面中不出现文字，猫的毛发细节清晰可见，写实风格')
    assert any('构图或景别' in n for n in no_comp)           # 「画面中不出现文字」不是构图决定
    no_light = critique.check('夜市里的猫，毛茸茸，蓝色眼睛，主体居中，猫的毛发细节清晰可见，写实风格')
    assert any('光的描述' in n for n in no_light)            # 「夜市」只是场景，没有光源/光向/软硬
    assert not any('构图' in n for n in critique.check('猫在画面中央，占画面三分之一，暖阳斜照，暖黄色调，写实风格，细节清晰可见，毛发柔软'))


def test_readme_names_all_three_temp_settings_for_windows_replays():
    readme = (Path(__file__).parent.parent / 'README.md').read_text(encoding='utf-8')
    assert 'TEMP' in readme and 'TMP' in readme and '--basetemp' in readme
