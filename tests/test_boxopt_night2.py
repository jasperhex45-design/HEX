"""审核二号 night2 的探针，逐条固定成测试（R24 i-gear 误拒、R29 否定画风、R37 宿主猜的用途）。"""
import pytest
from hexagent import harness



def _s(said, subject):
    return {'messages': [{'role': 'user', 'text': said}], 'aspects': {'主体': {'value': subject}},
            'vision': {'carrier': '人物', 'line': '', 'moment': ''}, 'brief': said}


def _gear_errs(said, subject, note):
    items = harness.gear_items(_s(said, subject))
    assert items, 'i-gear 应该出现'
    e, _ = harness.check_inspect({'checks': [{'id': 'i-gear', 'ok': True, 'note': note, 'effect': 'xxxx', 'fix': 'xxxx'}],
                                  'verdict': 'show'}, items)
    return e


GEAR_CASES = [
    ('画一个武士拔刀', '武士', '刀佩左腰、刃朝上、右手横过身体握柄', False),
    ('画一个武士拔刀', '武士', '刀佩右腰，右手握柄', True),
    ('画一个武士拔刀', '武士', '刀挂在右腰', True),
    ('画一个武士拔刀', '武士', '刀佩左腰，左手握住刀柄', True),
    ('画一个武士拔刀', '武士', '刀佩左腰（不是佩在右腰），右手握柄', False),
    ('画一个武士拔刀', '武士', '刀没有挂在右腰，佩在左腰，右手握柄', False),
    ('画一个左撇子武士拔刀', '武士', '刀佩右腰，左手握柄', False),
    ('画一个女孩看书', '女孩', '左手拿书，右手翻页', False),
    ('画一个女孩看书', '女孩', '左手握住书脊', False),
    ('女孩捧着一杯奶茶', '女孩', '双手捧杯，杯口朝上', False),
    ('女孩撑伞', '女孩', '左手握伞柄，伞面在头顶', False),
    ('武士撑伞，腰间佩刀', '武士', '左手握伞柄，刀佩左腰', False),
    ('武士撑伞，腰间佩刀', '武士', '刀佩左腰，左手握柄撑伞', False),
    ('武士撑伞，腰间佩刀', '武士', '刀佩左腰，左手握柄，右手撑伞', True),
    ('a samurai with katana', 'samurai', 'katana on left hip, right hand on grip', False),
    ('a samurai with katana', 'samurai', 'katana on right hip, right hand on grip', True),
    ('a samurai with katana', 'samurai', 'katana on left hip, not on the right hip; right hand on grip', False),
]


@pytest.mark.parametrize('said,subject,note,reject', GEAR_CASES)
def test_gear_probe(said, subject, note, reject):
    e = _gear_errs(said, subject, note)
    assert bool(e) == reject, (note, e)


def _ratio_errs(said, style=None, note='拳宽≈1.2 头宽'):
    s = {'messages': [{'role': 'user', 'text': said}], 'aspects': ({'风格': {'value': style}} if style else {}), 'brief': said}
    it = [x for x in harness.p_checks() if x['id'] == 'p-hand'][0]
    e, _ = harness.check_inspect({'checks': [{'id': 'p-hand', 'ok': True, 'note': note}], 'verdict': 'show'},
                                 [{**it, 'stylized': harness.stylized(s)}])
    return harness.stylized(s), e


@pytest.mark.parametrize('said,style,stylized', [
    ('写实风格的武士', '写实', False),
    ('画个Q版武士', None, True),
    ('写实武士，不要卡通', None, False),
    ('写实武士，动作别太夸张', None, False),
    ('证件大头照风格的写实人像', None, False),
    ('写实武士，不要搞笑', None, False),
    ('武士', '卡通', True),
    ('夸张比例的武士', None, True),
    ('武士，画风夸张一点', None, True),
    ('Q版武士，不要太夸张', None, True),
    ('写实武士，表情夸张一点', None, False),
])
def test_stylized_probe(said, style, stylized):
    st, e = _ratio_errs(said, style)
    assert st is stylized, said
    assert bool(e) is (not stylized), (said, e)   # 写实时 拳≈1.2头宽 要判错；风格化时放过
