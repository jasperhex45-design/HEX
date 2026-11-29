"""a9-dev10 第二阶段：需求拆解。

出第一版之前，宿主先把对需求的理解写成 vision：情绪目标、一句话定位、锁定/可变/自由三档；
海报和主视觉先定由什么承担核心概念，要电影感先定一个故事瞬间。HEX 把理解复述给用户，并把它接进自检和看图。
风格没说时，不先摆一排方向让用户挑。
a9-dev11（N1）：dev10 的“直接定一个最强方向出稿”改成“第一版之前先问（模型 + 关键决定），最多两轮，问满两轮再出稿”。
"""
import pytest

from conftest import ok, rejected
from hexagent import engine, harness, store

W = '测试用：说明为什么这样做'
CAT = '一只橘猫蜷在窗台上，清晨侧光从左边照进来，暖橘和奶白配色，猫在画面下三分之一，上方留出安静的空墙'
CAT_SC = [{'id': 'u1', 'at': '暖橘和奶白配色', 'why': W}, {'id': 'u2', 'at': '上方留出安静的空墙', 'why': W},
          {'id': 'u3', 'at': '猫在画面下三分之一', 'why': W}, {'id': 'v', 'at': '清晨侧光从左边照进来', 'why': W}]
CAT_VISION = {'feeling': '早上醒来那种慢慢的、软软的安心', 'line': '清晨侧光里蜷在窗台上的橘猫，上方大片安静的墙',
              'lock': [{'what': '橘猫', 'quote': '橘猫'}], 'explore': [{'what': '窗外的天色'}]}


@pytest.fixture(autouse=True)
def harness_on(home, monkeypatch):
    monkeypatch.setenv('HEX_HARNESS', '1')


def wallpaper(caps=('search', 'see')):
    out = engine.start('帮我做一张手机壁纸，一只橘猫', list(caps))
    ok({'brief': {'set': [{'aspect': '用途', 'value': '手机壁纸', 'source': 'user', 'quote': '手机壁纸'},
                          {'aspect': '主体', 'value': '橘猫', 'source': 'user', 'quote': '一只橘猫'}]}})
    return out


ASK_STYLE_MODEL = [{'aspect': '风格', 'q': '这几种画面里，哪一种最接近你想要的？', 'options': ['清晨窗光的安静摄影', '奶油色日系插画'],
                    'why': '风格决定光的软硬、色彩的数量和构图的松紧'},
                   {'aspect': '模型', 'q': '用哪个出图工具？', 'options': ['通用写法就行', 'Midjourney'],
                    'why': '不同出图工具吃的提示词写法不一样，要按它来写'}]


def asked_style_and_model():
    """dev11 N1：按 ask_first 工单问一轮（风格 + 模型），用户答完——之后工单才是出稿。"""
    ok({'ask': ASK_STYLE_MODEL})
    ok({'user': '清晨窗光的安静摄影，模型我没有固定的，通用写法就行',
        'brief': {'set': [{'aspect': '风格', 'value': '清晨窗光的安静摄影', 'source': 'user', 'quote': '清晨窗光的安静摄影'}]}})


def cat_draft(**kw):
    return {'model': 'generic', 'prompt': CAT,
            'decisions': [{'aspect': '光', 'what': '清晨侧光从左边照进来', 'source': 'hex', 'why': W},
                          {'aspect': '色调', 'what': '暖橘和奶白', 'source': 'hex', 'why': W},
                          {'aspect': '构图', 'what': '猫在画面下三分之一', 'source': 'hex', 'why': W}], **kw}


SC_LOCK = CAT_SC + [{'id': 'k1', 'at': '橘猫'}]


# ---------------------------------------------------------------- vision 是出第一版的前提
def test_first_draft_needs_a_vision_and_it_is_told_to_the_user():
    wallpaper()
    asked_style_and_model()                                             # dev11 N1：先问一轮
    o = engine.status()['order']
    assert o['submit'].startswith('vision + ') and o['vision']['shape']
    assert 'vision' in rejected({'draft': cat_draft(selfcheck=SC_LOCK)})
    out = ok({'vision': CAT_VISION, 'draft': cat_draft(selfcheck=SC_LOCK)})
    t = out['user_text']
    assert t.startswith('我理解的是：清晨侧光里蜷在窗台上的橘猫') and '早上醒来' in t and '这些照你说的：' in t and '橘猫' in t and '这些我来发挥：窗外的天色' in t   # box-opt 有意改动（P1-3 文案）
    assert '【提示词】' in t                                             # 复述在前，草稿照常在后


def test_a_vision_on_its_own_does_not_stop_the_flow():
    wallpaper()
    out = ok({'vision': CAT_VISION})
    assert out['user_text'].startswith('我理解的是') and out['order']['wait'] is False
    assert 'vision' not in out['order']                                # 已经有了，不再要
    assert store.load_session()['messages'][-1]['kind'] == 'vision'


def test_vision_is_checked():
    wallpaper()
    assert '空词' in rejected({'vision': {**CAT_VISION, 'feeling': '要有高级感和氛围感'}})
    out = ok({'vision': {**CAT_VISION, 'lock': [{'what': '白猫', 'quote': '要白猫'}]}})   # dev14：引错原话只提醒，按替用户锁的记
    assert any('lock[0].quote' in w for w in out['warnings']) and store.load_session()['vision']['lock'][0]['by'] == 'hex'
    assert 'lock[0]' in rejected({'vision': {**CAT_VISION, 'lock': [{'what': '橘色的毛'}]}})
    many = [{'what': x} for x in ('天色', '窗框', '毛的质感')]
    assert '最多放开 2 项' in rejected({'vision': {**CAT_VISION, 'explore': many}})
    ok({'vision': {**CAT_VISION, 'lock': [{'what': '猫的花色', 'why': '用户说的是橘猫，花色变了就不是他的猫'}]}})


def test_poster_vision_names_what_carries_the_concept():
    engine.start('做一张音乐节海报', [])
    v = {'feeling': '夏夜人挤人、心跳跟着鼓点走', 'line': '巨大的鼓面占满画面，人群剪影在鼓面上跳'}
    assert 'vision.carrier' in rejected({'vision': v})
    assert 'vision.carrier' in rejected({'vision': {**v, 'carrier': '鼓'}})
    assert ok({'vision': {**v, 'carrier': '物件'}})['vision']['carrier'] == '物件'


def test_cinematic_vision_starts_from_a_story_moment():
    engine.start('帮我画一张电影感的雨夜车站', [])
    v = {'feeling': '错过了什么、又不甘心走', 'line': '雨夜站台上一个人望着刚开走的末班车尾灯'}
    assert 'vision.moment' in rejected({'vision': v})
    out = ok({'vision': {**v, 'moment': '刚跑到站台 → 看着车尾灯远去，手还提着湿透的伞 → 下一秒转身走进雨里'}})
    assert out['vision']['moment']


def test_a_plain_request_does_not_need_carrier_or_moment():
    wallpaper()
    out = ok({'vision': CAT_VISION})
    assert 'carrier' not in out['vision'] and 'moment' not in out['vision']


# ---------------------------------------------------------------- vision 接进自检和看图
def test_locks_and_the_line_join_the_self_check():
    wallpaper()
    ok({'vision': CAT_VISION})
    rb = harness.rubric(store.load_session())
    assert [x['id'] for x in rb][-2:] == ['v', 'k1'] and '守住：橘猫' in rb[-1]['check']
    assert '少了 k1' in rejected({'draft': cat_draft(selfcheck=CAT_SC)})
    assert 'k1' in rejected({'draft': cat_draft(prompt=CAT.replace('橘猫', '小猫'), selfcheck=SC_LOCK)})
    ok({'draft': cat_draft(selfcheck=SC_LOCK)})                     # 锁定项只要指出在哪，不用写理由


def test_image_check_no_longer_restates_the_prompt():
    wallpaper()
    ok({'vision': CAT_VISION})
    ids = [x['id'] for x in harness.image_rubric(store.load_session())]   # dev14：感觉交给和认可图的并排比
    assert ids[:2] == ['i-req', 'i-flaw'] and not {'i-feel', 'v', 'k1', 'u1'} & set(ids)


def test_a_changed_vision_is_kept_in_history_and_told_again():
    wallpaper()
    ok({'vision': CAT_VISION})
    assert 'user_text' not in ok({'vision': CAT_VISION})                # 没变就不再复述
    out = ok({'vision': {**CAT_VISION, 'line': '傍晚窗台上的橘猫，背后是一整面暖色的墙'}})
    assert out['user_text'].startswith('我理解的是：傍晚窗台')
    s = store.load_session()
    assert len(s['vision_history']) == 1 and s['vision']['line'].startswith('傍晚')


# ---------------------------------------------------------------- dev11 N1：先问（最多两轮），不再默认直接给一个最强方向
def test_unknown_style_is_asked_first_then_research_then_draft():
    """dev11 有意改动（替换 dev10 的 test_unknown_style_goes_to_research_then_one_direction）。"""
    wallpaper()
    o = engine.status()['order']
    assert o['step'] == 'ask_first' and '模型' in o['how'] and o['submit'] == 'ask'
    ok({'ask': ASK_STYLE_MODEL})
    ok({'user': '模型用通用写法就行，风格我还没想好'})
    o = engine.status()['order']
    assert o['step'] == 'ask_first'                                     # 风格还没定：第二轮
    ok({'ask': ASK_STYLE_MODEL[:1]})
    ok({'user': '你看着来吧'})
    o = engine.status()['order']                                        # 问满两轮：不再派提问，风格去调研
    assert o['step'] == 'research' and '不是摆给用户挑' in o['how'] and 'vision.feeling' in ' '.join(o['pass_when'])
    ok({'vision': CAT_VISION,
        'refs': [{'src': '清晨窗台猫咪摄影', 'found_by': 'host_search', 'query': '清晨 窗台 猫 侧光 摄影', 'seen': 'none',
                  'why': '对上「早上醒来的安心」', 'takeaways': ['低角度侧光', '大面积浅色墙面'],
                  'role': '色光', 'use': 'inspiration', 'not_take': '不借照片里的猫和家具'}]})
    o = engine.status()['order']
    assert o['step'] == 'draft' and o['rubric'] and 'directions' not in o['submit']


def test_without_search_it_asks_first_and_never_one_direction():
    """dev11 有意改动（替换 test_without_search_it_goes_straight_to_one_direction）。"""
    wallpaper(caps=())
    assert engine.status()['order']['step'] == 'ask_first'
    assert 'one_direction' not in harness.STEPS


def test_missing_subject_is_still_asked():
    """dev11 有意改动：第一步是 ask_first，风格也可以问（不再写“风格不用问”）。"""
    engine.start('帮我做张图', [])
    ok({'brief': {'set': [], 'unclear': ['画什么']}})
    o = engine.status()['order']
    assert o['step'] == 'ask_first' and '主体' in o['how'] and '风格不用问' not in o['how']


def test_directions_are_still_accepted_when_the_user_wants_to_choose():
    wallpaper(caps=())
    out = ok({'user': '给我几个方向挑挑',
              'directions': [{'name': '清晨', 'picture': '窗台上的橘猫', 'light': '清晨侧光', 'color': '暖橘奶白',
                              'composition': '猫在下三分之一', 'fits': '你说「一只橘猫」'},
                             {'name': '夜里', 'picture': '台灯下的橘猫', 'light': '台灯暖光', 'color': '深蓝和橘',
                              'composition': '猫在画面中央', 'fits': '你说「一只橘猫」'}]})
    assert out['ok'] and out['order']['wait'] is True


def test_old_mode_still_offers_a_range(monkeypatch):
    monkeypatch.setenv('HEX_HARNESS', '0')
    engine.start('帮我做一张手机壁纸，一只橘猫', ['search'])
    ok({'brief': {'set': [{'aspect': '用途', 'value': '手机壁纸', 'source': 'user', 'quote': '手机壁纸'}]}})
    assert engine.status()['next']['do'] == 'ask_range'
