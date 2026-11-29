"""dev11 B1b：评审退回的 B1 修正（先写、在 B2 之后的 dev11 上必须失败的部分见 dev11-logs/B1b-tests-before-fix.log）。
1) 宿主写「参考 r1–r4」时不要显示成「参考 参考1–4」；
2) 用户自己说过的词（这次会话里用户的原话、HEX 记下的 source=user 引用）宿主照着复述，不算机器标记；
   和用户无关的字段名照样拒收。"""
import pytest

from conftest import ok, rejected
from hexagent import engine, visible

SET = [{'aspect': '用途', 'value': '小红书封面', 'source': 'user', 'quote': '小红书封面'},
       {'aspect': '主体', 'value': '我家橘猫', 'source': 'user', 'quote': '我家橘猫'}]
ASK = [{'aspect': '光', 'q': '这张封面想要哪种光？', 'options': ['清晨窗光', '午后逆光', '夜晚台灯'], 'why': '光决定整张图的情绪和明暗'}]


@pytest.mark.parametrize('src,want', [
    ('沿用 参考 r1–r4 的用途', '沿用 参考 1–4 的用途'),
    ('沿用参考r2的用途', '沿用参考2的用途'),
    ('沿用 r1–r4 的用途', '沿用 参考1–4 的用途'),          # 前面没有“参考”：照旧补上
    ('见 https://x.com/r1 和 r3', '见 https://x.com/r1 和 参考3'),   # 网址里的不动
])
def test_b1b_ref_words_never_doubles_the_word(src, want):
    assert visible.ref_words(src) == want
    assert '参考 参考' not in visible.ref_words(src) and '参考参考' not in visible.ref_words(src)


def test_b1b_say_repeating_users_own_snake_case_word_is_accepted():
    engine.start('帮我做一张我家橘猫的小红书封面，用 qwen_image 出图', [], 'codex')
    out = ok({'brief': {'set': SET, 'unclear': []}, 'ask': ASK, 'say': '你说用 qwen_image 出图，我按它的写法来。先定光：'})
    assert 'qwen_image' in out['user_text']


def test_b1b_words_from_a_later_user_message_and_quotes_are_accepted():
    engine.start('帮我做一张我家橘猫的小红书封面', [], 'codex')
    ok({'brief': {'set': SET, 'unclear': []}, 'ask': ASK})
    out = ok({'user': '我想要 high_key 的感觉，模型用 minimax_h3', 'ask': ASK,
              'say': '记下了：high_key、minimax_h3。再确认一下光：'})
    assert 'high_key' in out['user_text'] and 'minimax_h3' in out['user_text']


def test_b1b_control_unrelated_machine_word_still_rejected_and_named():
    engine.start('帮我做一张我家橘猫的小红书封面，用 qwen_image 出图', [], 'codex')
    msg = rejected({'brief': {'set': SET, 'unclear': []}, 'ask': ASK, 'say': '用 qwen_image，按 ask_or_draft 先问一项。'})
    assert 'ask_or_draft' in msg and 'qwen_image' not in msg.split('机器标记（', 1)[1].split('）', 1)[0]
