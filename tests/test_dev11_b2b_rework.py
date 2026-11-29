"""dev11 B2b：2 号评审退回 B2 / B1b 的三处问题。先写、在 dev11-snap-B1b（= dev11-snap-B2 + B1b）上必须失败。
1) 原生宿主这一轮没有一个问题能做成卡片 → 整轮退回文字，最终 user_text 必须是完整文字（不能被卡片模式的可见文字换掉，不能出现“另外 0 个”）；
2) 卡片放不下的问题（超出 max_questions，或选项不够做卡片）如果带选项，聊天文字里要列出选项并说怎么答；
3) “用户自己说过的词”按整词比对（不分大小写），不是子串。"""
import json

import pytest

from conftest import ok, rejected
from hexagent import engine, hosts

SET = [{'aspect': '用途', 'value': '小红书封面', 'source': 'user', 'quote': '小红书封面'},
       {'aspect': '主体', 'value': '我家橘猫', 'source': 'user', 'quote': '我家橘猫'}]
ASK = [{'aspect': '光', 'q': '这张封面想要哪种光？', 'options': ['清晨窗光', '午后逆光', '夜晚台灯'], 'why': '光决定整张图的情绪和明暗'}]
FREE = {'aspect': '感觉', 'q': '你想要什么感觉？', 'options': [], 'why': '感觉决定整张图的光和色'}


# ---------------------------------------------------------------- 1) 没有卡片问题 → 完整文字
def test_b2b_pack_without_card_questions_has_no_card_side_text():
    p = hosts.ask_pack('claude', [{'q': '你想要什么感觉？'}], '', 'FULL')
    assert p['mode'] == 'text' and p['text'] == 'FULL'
    assert 'visible_text' not in p and 'visible_text_verified' not in p


def test_b2b_engine_user_text_is_full_text_when_no_card_question():
    engine.start('帮我做一张我家橘猫的小红书封面', [], 'claude')
    out = ok({'brief': {'set': SET, 'unclear': []}, 'ask': [FREE], 'say': '先问一个。'})
    assert out['ask_pack']['mode'] == 'text'
    t = out['user_text']
    assert '另外 0 个' not in t and '选项卡' not in t
    assert t == out['ask_pack']['text'] and '你想要什么感觉？' in t and '先问一个。' in t


# ---------------------------------------------------------------- 2) 卡片外带选项的问题，选项不丢
def test_b2b_overflow_questions_keep_their_options_in_chat_text():
    qs = [{'q': f'问题{i}', 'options': ['甲', '乙'], 'aspect': f'a{i}'} for i in range(1, 7)]
    t = hosts.ask_pack('claude', qs, '', 'FULL')['visible_text']
    for i in (5, 6):
        k = t.index(f'问题{i}')
        assert '甲' in t[k:] and '乙' in t[k:]
    assert '问题1' not in t and '问题4' not in t          # 卡片里的仍不重复
    assert '直接打字回答' not in t and '选' in t.split('\n')[-1]   # 怎么答：可以回选项


def test_b2b_engine_overflow_with_small_card_limit_keeps_options(home):
    (home).mkdir(parents=True, exist_ok=True)
    (home / 'hosts.json').write_text(json.dumps({'hosts': {'one-card': {
        'label': 'One Card', 'aliases': ['one card'], 'mode': 'native',
        'native': {'tool': 'ask_one', 'max_questions': 1, 'min_options': 2, 'max_options': 3}}}}, ensure_ascii=False), encoding='utf-8')
    engine.start('帮我做一张我家橘猫的小红书封面', [], 'one card')
    q2 = {'aspect': '色', 'q': '主色想要哪一种？', 'options': ['奶油暖色', '冷灰蓝'], 'why': '主色决定缩略图里第一眼的感觉'}
    out = ok({'brief': {'set': SET, 'unclear': []}, 'ask': ASK + [q2]})
    assert out['ask_pack']['mode'] == 'native'
    t = out['user_text']
    assert '主色想要哪一种？' in t and '奶油暖色' in t and '冷灰蓝' in t
    assert '清晨窗光' not in t   # 卡片里的那题不重复


def test_b2b_question_with_too_few_options_keeps_its_option():
    qs = ASK + [{'q': '要不要加标题？', 'options': ['加「早安」'], 'aspect': '标题'}]
    t = hosts.ask_pack('claude', qs, '', 'FULL')['visible_text']
    assert '要不要加标题？' in t and '加「早安」' in t and '清晨窗光' not in t


# ---------------------------------------------------------------- 3) 整词比对
def test_b2b_user_pasted_exact_token_is_allowed():
    engine.start('帮我做一张我家橘猫的小红书封面。我这边设了 HEX_NO_GEN，先别出图', [], 'codex')
    out = ok({'brief': {'set': SET, 'unclear': []}, 'ask': ASK, 'say': '你设了 HEX_NO_GEN，这轮只给提示词。先定光：'})
    assert 'HEX_NO_GEN' in out['user_text']


def test_b2b_word_only_inside_a_longer_user_token_is_still_rejected():
    engine.start('帮我做一张我家橘猫的小红书封面，用 my_qwen_image_v2 出图', [], 'codex')
    msg = rejected({'brief': {'set': SET, 'unclear': []}, 'ask': ASK, 'say': '按 qwen_image 的写法来。先定光：'})
    assert 'qwen_image' in msg.split('机器标记（', 1)[1].split('）', 1)[0]


def test_b2b_whole_token_match_ignores_case():
    engine.start('帮我做一张我家橘猫的小红书封面，用 Qwen_Image 出图', [], 'codex')
    out = ok({'brief': {'set': SET, 'unclear': []}, 'ask': ASK, 'say': '按 qwen_image 的写法来。先定光：'})
    assert 'qwen_image' in out['user_text']
