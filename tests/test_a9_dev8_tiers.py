"""a9-dev8：门槛分两级。

始终拒收（保护用户）：原话真伪、用户的硬要求要落进最终提示词、确认、长期口味、出图张数、出过图后要先给修改方案。
默认只提醒（HEX_STRICT=1 时才拒收）：光/色/构图三项齐不齐、每条决定在提示词里对不对得上、修改方案有没有引用这一轮的新参考。

来源：用户 2026-11-09 的话「每次都要我确认，不够智能」，以及宿主为了过校验反复重发、最后绕过 HEX 自己出图的记录。
"""
from conftest import look, ok, rejected
from hexagent import engine, store
from test_a9_dev6_loop import _draft, _to_first_image, VIS, codex_home   # noqa: F401（codex_home 是 fixture）

CAT = '一只猫坐在木桌上，左侧窗户柔光，暖棕与奶白配色，猫位于画面右下，左侧留白。'


def soft(out) -> list[str]:
    return [w for w in out.get('warnings', []) if w.startswith(engine.SOFT_TAG)]


def test_missing_color_and_composition_only_warns():
    engine.start('做一张海报', [])
    out = ok({'draft': {'model': 'generic', 'prompt': '一张海报，主体居中，左侧窗光，暖棕色调',
                        'decisions': [{'aspect': '光', 'what': '左侧窗光', 'source': 'hex', 'why': '让画面温暖一些'}]}})
    w = '\n'.join(soft(out))
    assert '缺少「色」' in w and '缺少「构图」' in w and '缺少「光」' not in w
    assert out['draft_id'] and '【提示词】' in out['user_text']


def test_merged_label_and_filler_only_warn():
    engine.start('帮我画一只猫', [])
    out = ok({'draft': {'model': 'generic', 'prompt': '一只猫在桌子上，桌子在房间里，旁边有一把椅子。',
                        'decisions': [{'aspect': '光色构图', 'what': '随便做做', 'source': 'hex', 'why': '测试任意理由'}]}})
    assert '每条决定只管一件事' in '\n'.join(soft(out))
    engine.start('帮我画一只猫', [])
    d = {'model': 'generic', 'prompt': CAT, 'decisions': look('左侧窗户柔光', '默认', '猫位于画面右下')}
    assert '不是具体的决定' in '\n'.join(soft(ok({'draft': d})))


def test_decision_not_found_in_prompt_warns_and_is_recorded():
    engine.start('帮我画一只猫', [])
    d = {'model': 'generic', 'prompt': CAT, 'decisions': look('顶部硬光', '暖棕与奶白', '猫位于画面右下')}
    out = ok({'draft': d})
    assert '「顶部硬光」在最终提示词里找不到' in '\n'.join(soft(out))
    saved = store.load_session()['drafts'][-1]['decisions']
    assert saved[0]['landed'] is False and 'landed' not in saved[1]


def test_clean_draft_has_no_soft_warnings():
    engine.start('帮我画一只猫', [])
    out = ok({'draft': {'model': 'generic', 'prompt': CAT, 'decisions': look('左侧窗户柔光', '暖棕与奶白', '猫位于画面右下')}})
    assert not soft(out)


# ---------------------------------------------------------------- 保护用户的门槛没有变
def test_hard_requirement_still_rejected():
    engine.start('猫咪，背景红色', [])
    ok({'brief': {'set': [{'aspect': '背景色', 'value': '红色', 'source': 'user', 'quote': '背景红色', 'hard': True}]}})
    d = {'model': 'generic', 'prompt': '一只猫坐在蓝色背景前，左侧窗户柔光，暖棕与奶白配色，猫位于画面右下，左侧留白。',
         'decisions': look('左侧窗户柔光', '暖棕与奶白', '猫位于画面右下')}
    assert '硬要求「红色」' in rejected({'draft': d})


def test_fabricated_user_quote_recorded_as_host_decision():
    engine.start('帮我画一只猫', [])
    d = {'model': 'generic', 'prompt': CAT,
         'decisions': look('左侧窗户柔光', '暖棕与奶白', '猫位于画面右下')
         + [{'aspect': '主体', 'what': '木桌', 'source': 'user', 'quote': '我要一张木桌'}]}
    out = engine.turn({'draft': d})   # dev14：编出来的原话不当成用户的话，按宿主的决定记，只提醒
    assert any('不是用户原话' in w for w in out['warnings'])
    assert store.load_session()['drafts'][-1]['decisions'][-1]['source'] == 'hex'


def test_empty_words_in_prompt_still_rejected():
    engine.start('帮我画一只猫', [])
    d = {'model': 'generic', 'prompt': CAT + '整体很有高级感。', 'decisions': look('左侧窗户柔光', '暖棕与奶白', '猫位于画面右下')}
    assert '空词' in rejected({'draft': d})


# ---------------------------------------------------------------- 出图之后的循环
def test_revision_without_fresh_ref_only_warns(codex_home, preview_enabled):
    _to_first_image(codex_home)
    ok({'user': '不够好看'})
    assert '修改方案' in rejected({'draft': _draft(VIS + '，人物放大')})   # 修改方案本身仍然必须先给用户看
    out = ok({'revision': {'problems': [{'what': '人物太小，天空占比过大'}],
                           'changes': [{'what': '人物放大到腰部以上', 'why': '海报需要一眼认出主体'}]}})
    assert '找参考' in '\n'.join(soft(out)) and '修改方案' in out['user_text']
    out = ok({'draft': _draft(VIS + '，人物放大到腰部以上')})
    assert out['generation']['issued']


def test_revision_with_unknown_ref_still_rejected(codex_home, preview_enabled):
    _to_first_image(codex_home)
    ok({'user': '不够好看'})
    err = rejected({'revision': {'problems': [{'what': '人物太小，天空占比过大'}],
                                 'changes': [{'what': '人物放大到腰部以上', 'why': '海报需要一眼认出主体', 'ref': 'r9'}]}})
    assert '没有这些参考' in err
