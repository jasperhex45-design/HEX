"""N3d 审核两处（/workspace/hex-review/N3d/REVIEW.md §3），各两条复现。"""
from hexagent import harness


def L(*qs):
    return [{'what': q, 'quote': q, 'by': 'user'} for q in qs]


def test_n3d1_long_unlock_containing_short_lock_does_not_unlock_subject():
    hit = harness.lock_hits('我家橘猫趴着那条', L('我家橘猫', '猫要趴着'))
    assert not any(x['quote'] == '我家橘猫' for x in hit), hit


def test_n3d1_red_coat_hits_the_coat_lock_not_red():
    locks = L('红色', '人物要穿红色外套')
    assert [x['quote'] for x in harness.lock_hits('人物红色外套那条', locks)] == ['人物要穿红色外套']
    assert [x['quote'] for x in harness.lock_hits('我家橘猫不用锁了', L('我家橘猫', '猫要趴着'))] == ['我家橘猫']   # control


def test_n3d2_permit_clause_with_new_request_still_locks():
    assert not harness.is_pure_unlock('背景不用保留，人物要大你定吧')
    assert not harness.is_pure_unlock('背景不用保留，换成海边也行')


def test_n3d2_short_permit_stays_pure_unlock():
    for t in ('背景不用保留，蜷着也行', '背景不用保留，颜色你定', '背景不用保留，其他照旧'):
        assert harness.is_pure_unlock(t), t
    assert not harness.is_pure_unlock('颜色你定，但人物一定要大')


def test_n3e_todo1_hand_over_permit_has_no_length_limit():
    assert harness.is_pure_unlock('背景不用保留，标题字体你定')
    assert not harness.is_pure_unlock('背景不用保留，换成海边也行')


def test_n3e_todo7_unlock_after_vision_warns_host():
    s = {'vision': {'lock': [{'what': '猫要趴着', 'quote': '猫要趴着', 'by': 'user'}, {'what': '我家橘猫', 'quote': '我家橘猫', 'by': 'user'}]}}
    w = harness._unlock_pending(s, '猫要趴着那条不用锁了')
    assert w and '像是要解开' in w[0] and '猫要趴着' in w[0]
    assert len(s['vision']['lock']) == 2          # 不替宿主解，只提醒
