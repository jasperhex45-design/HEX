"""box-opt：一开口就「你定吧，别问了」——不问，但参考照样自己找；第一版开头一句交代关键假设。"""
from conftest import ok
from test_a9_dev9_harness import SC, _draft, codex_home, harness_on, poster  # noqa: F401

from hexagent import engine


def test_delegate_at_open_researches_then_states_assumptions(codex_home):
    poster()
    out = ok({'user': '你定吧，别问了'})
    assert out['next']['do'] == 'research' and 'suggested_ask' not in out['next']
    d = ok({'draft': _draft(selfcheck=SC)})
    first = d['user_text'].split('\n')[0]
    assert first.startswith('你说不用问，那我先按') and first.endswith('来，不对随时说。'), d['user_text']


def test_assume_line_only_uses_my_decisions():
    d = {'decisions': [{'source': 'user', 'what': '橘猫'}, {'source': 'hex', 'what': '左侧清晨柔光'},
                       {'source': 'ref', 'what': '上方大面积留白给标题'}, {'source': 'hex', 'what': '奶油色加橘色'}, {'source': 'hex', 'what': '第四条'}]}
    assert engine.assume_line(d) == '你说不用问，那我先按左侧清晨柔光、上方大面积留白给标题、奶油色加橘色来，不对随时说。'
    assert engine.assume_line({'decisions': [{'source': 'user', 'what': '橘猫'}]}) == ''


def test_progress_note_after_research_does_not_stall(codex_home):
    """f1 复测：找完参考交了 refs + vision + say（没交 draft），HEX 不能停下等用户——下一步是出稿。"""
    poster()
    ok({'user': '你定吧，别问了'})
    out = ok({'refs': [{'id': 'r1', 'src': '新世纪福音战士 官方海报', 'found_by': 'host_knowledge', 'seen': 'none', 'main': True,
                        'technique': '大面积红色+人物居中压迫', 'why': '同角色官方海报', 'takeaways': ['红色主调'],
                        'role': '色光', 'use': 'inspiration', 'not_take': '不借文字'}],
              'say': '参考找好了，接着出第一版。'})
    assert out['next']['do'] != 'wait' and out['order']['wait'] is False, out['next']
