"""主流程：理解 → 追问/方向 → 草稿 → 确认 → 交付。"""
from conftest import EARBUDS, earbud_draft, ok, rejected

from hexagent import engine, store


def test_start_reads_explicit_facts():
    out = engine.start(EARBUDS, [])
    u = out['understood']
    assert u['模型']['value'] == 'midjourney' and u['模型']['source'] == 'user'
    assert u['画幅']['value'] == '4:5' and u['画幅']['hard']
    assert any(k.startswith('排除:') for k in u)
    assert out['next']['do'] == 'understand'
    assert out['rules'] and 'user_text' not in out


def test_clear_brief_one_turn_to_draft_then_confirm(home):
    engine.start(EARBUDS, [])
    out = ok({'brief': {'set': [{'aspect': '主体', 'value': '白色无线耳机', 'source': 'user', 'quote': '白色无线耳机'},
                                 {'aspect': '用途', 'value': '产品图', 'source': 'user', 'quote': '产品静物'},
                                 {'aspect': '风格', 'value': '棚拍产品静物', 'source': 'user', 'quote': '产品静物'}],
                         'unclear': []},
              'draft': earbud_draft()})
    assert '--ar 4:5 --no text, logo' in out['user_text']
    assert '【我替你定的】' in out['user_text'] and '没问题请单独回「确认」' in out['user_text']
    out = ok({'user': '确认'})
    assert out['user_reply_is'] == 'confirm'
    assert out['user_text'].startswith('已确认')
    assert (home / 'deliveries').exists()
    s = store.load_session()
    assert s['confirmed']['seq'] > s['drafts'][-1]['shown_seq']


def test_revision_then_confirm_binds_new_draft():
    engine.start(EARBUDS, [])
    ok({'brief': {'set': [], 'unclear': []}, 'draft': earbud_draft()})
    out = ok({'user': '行，但背景换成浅暖灰'})
    assert out['user_reply_is'] == 'revise' and 'user_text' not in out
    d2 = earbud_draft(prompt=earbud_draft()['prompt'].replace('pure white seamless', 'pale warm grey seamless'))
    d2['decisions'][1] = {'aspect': '背景色', 'what': '浅暖灰无缝背景', 'source': 'user', 'quote': '背景换成浅暖灰', 'at': 'pale warm grey seamless'}
    ok({'draft': d2})
    out = ok({'user': '确认'})
    s = store.load_session()
    assert s['confirmed']['draft'] == 1 and 'warm grey' in out['user_text']


def test_ask_rejects_already_answered_aspect():
    engine.start('帮我做张小红书封面，秋天咖啡店', [])
    ok({'brief': {'set': [{'aspect': '用途', 'value': '小红书封面', 'source': 'user', 'quote': '小红书封面'}], 'unclear': ['风格']}})
    err = rejected({'ask': [{'q': '这张图用在哪里？', 'aspect': '用途'}]})
    assert '不要再问' in err
    out = ok({'ask': [{'q': '想要什么感觉？', 'aspect': '风格', 'options': ['胶片写实照片', '日系清新插画', '暖色 3D 小场景']},
                      {'q': '用哪个模型出图？', 'aspect': '模型', 'options': ['Seedream', 'Midjourney', '只要提示词']}]})
    assert 'A. 胶片写实照片' in out['user_text']


def test_conflict_question_allowed():
    engine.start('竖版海报，要很多元素但又要极简', [])
    ok({'brief': {'set': [{'aspect': '画幅', 'value': '竖版', 'source': 'user', 'quote': '竖版'}]}})
    ok({'ask': [{'q': '你说要竖版，后面又提到横幅，以哪个为准？', 'aspect': '画幅', 'conflict': True}]})


def test_ask_turn_limit_and_delegation():
    engine.start('做张图', [])
    for i in range(3):
        ok({'user': f'回答{i}', 'ask': [{'q': '你想要什么风格？', 'aspect': f'风格{i}'}]})
    assert '别再问' in rejected({'ask': [{'q': '还有一个问题？', 'aspect': '光'}]})
    engine.start('随便来一张好看的风景，你定吧', [])
    assert engine.advise(store.load_session())['do'] == 'draft'
    assert '不再追问' in rejected({'ask': [{'q': '你想要什么风景？', 'aspect': '主体'}]})


def test_brief_user_source_needs_real_quote():
    engine.start('帮我做一张海报', [])
    out = engine.turn({'brief': {'set': [{'aspect': '主体', 'value': '猫', 'source': 'user', 'quote': '一只橘猫'}]}})
    assert any('不是用户原话' in w for w in out['warnings'])   # dev14：只提醒，按宿主的判断记
    assert engine.status()['understood']['主体']['source'] == 'hex'
    err = rejected({'brief': {'set': [{'aspect': '主体', 'value': '猫', 'source': 'hex'}]}})
    assert 'why' in err


def test_hex_cannot_override_user_aspect():
    engine.start('做一张横版的城市夜景', [])
    ok({'brief': {'set': [{'aspect': '画幅', 'value': '横版', 'source': 'user', 'quote': '横版'}]}})
    assert '不能用自己的判断覆盖' in rejected({'brief': {'set': [{'aspect': '画幅', 'value': '9:16', 'source': 'hex', 'why': '手机屏常用竖版'}]}})


def test_rejection_writes_nothing():
    engine.start('做一张海报', [])
    before = store.load_session()
    rejected({'user': '要红色的', 'brief': {'set': [{'aspect': '主体', 'value': 'x', 'source': 'hex'}]}})
    assert store.load_session() == before


def test_one_outward_message_per_turn():
    engine.start('做一张海报', [])
    assert '只能选一个' in rejected({'ask': [{'q': '用在哪里呢？', 'aspect': '用途'}], 'draft': earbud_draft()})


def test_say_cannot_leak_or_promise():
    engine.start('做一张海报', [])
    assert 'say' in rejected({'say': '我保证好看'})
    assert 'say' in rejected({'say': '文件在 sessions/hx.json'})


def test_video_brief_gets_one_line_then_keyframe():
    out = engine.start('帮我做一个 15 秒的产品宣传视频', [])
    assert out['user_text'].startswith('目前只做图片提示词')
    assert out['next']['do'] == 'wait'
    assert '视频需求' in rejected({'draft': earbud_draft(model='generic')})
    ok({'user': '好，先写关键帧', 'brief': {'set': [{'aspect': '媒介', 'value': '关键帧', 'source': 'user', 'quote': '先写关键帧'}]}})


def test_video_cover_is_not_video():
    out = engine.start('做一张视频封面，标题写着「周末探店」', [])
    assert 'user_text' not in out
    assert out['understood']['画面文字:周末探店']['hard']


def test_scoped_delegation_does_not_stop_questions():
    engine.start('做一张海报', [])
    ok({'user': '温暖一点的日系插画，模型你定吧'})
    assert not store.load_session()['delegated']
    ok({'ask': [{'q': '画面主角放什么？', 'aspect': '主体'}]})


def test_internal_ids_hidden_from_user_text():
    from hexagent.render import strip_ids
    assert strip_ids('你说「银翼杀手」（r1、r2）') == '你说「银翼杀手」'


def test_three_contrasting_briefs_get_no_canned_questions():
    """「电影感图 / 海报 / 汽车KV」：代码不预置按题材的问题，追问内容完全由宿主现想（这里只能验证“没有预置”）。"""
    outs = [engine.start(b, []) for b in ('做一个电影感的图', '我要做海报', '我要做一个汽车KV')]
    assert all('user_text' not in o for o in outs)
    assert len({o['next']['do'] for o in outs}) == 1
