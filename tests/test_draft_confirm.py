"""草稿把关与确认口径。"""
import pytest
from conftest import EARBUDS, earbud_draft, look, ok, rejected

from hexagent import engine, phrases, store


@pytest.fixture
def earbuds():
    engine.start(EARBUDS, [])
    ok({'brief': {'set': [], 'unclear': []}})


def test_empty_words_rejected_in_prompt(earbuds):
    d = earbud_draft(prompt=earbud_draft()['prompt'] + ', cinematic, masterpiece')
    assert '空词' in rejected({'draft': d})


def test_quoted_on_image_text_is_not_empty_word():
    from hexagent.text import empty_words
    assert empty_words('a poster with the title "Epic Sale" in bold') == []


def test_named_model_cannot_be_swapped(earbuds):
    assert '用户当前选的是 Midjourney' in rejected({'draft': earbud_draft(model='seedream', prompt='白色无线耳机产品静物，纯白背景，上方留白，左上柔光箱')})


def test_mj_negatives_must_go_to_no_flag(earbuds):
    d = earbud_draft(prompt=earbud_draft()['prompt'] + ', no text')
    assert '--no' in rejected({'draft': d})


def test_language_follows_card(earbuds):
    d = earbud_draft(prompt='白色无线耳机和打开的充电盒，纯白无缝背景，上方三分之一留空，左上方大柔光箱')
    assert '英文' in rejected({'draft': d})


def test_hard_requirement_must_land(earbuds):
    d = earbud_draft(avoid=[])
    d['decisions'] = [x for x in d['decisions'] if x['aspect'] != '排除']
    assert '硬要求' in rejected({'draft': d})


def test_model_why_needed_and_not_local():
    engine.start('做一张小红书秋天咖啡店封面，标题写着「秋日限定」', [])
    base = {'model': 'seedream', 'aspect_ratio': '3:4',
            'prompt': '秋天午后的街角咖啡店，窗边一杯拿铁，暖橙和奶白为主，午后斜射窗光，主体在下半部，上方留白写着「秋日限定」',
            'decisions': [{'aspect': '画面文字', 'what': '标题「秋日限定」', 'source': 'user', 'quote': '秋日限定', 'at': '写着「秋日限定」'},
                          *look('午后斜射窗光', '暖橙和奶白', '主体在下半部，上方留白')]}
    assert 'model_why' in rejected({'draft': base})
    assert '本地' in rejected({'draft': {**base, 'model_why': '本地有这个模型很方便'}})
    out = ok({'draft': {**base, 'model_why': '要在画面里写中文标题「秋日限定」'}})
    assert '第三方转述' in out['user_text'] and '画幅 3:4（平台有画幅' in out['user_text']


def test_user_changed_mind_draft_must_follow_latest():
    engine.start('做一张竖版 3:4 的咖啡海报', [])
    ok({'user': '还是改成 16:9 吧'})
    s = store.load_session()
    assert s['changes'] and s['changes'][-1]['to'] == '16:9'
    d = {'model': 'generic', 'aspect_ratio': '3:4', 'prompt': '一杯拿铁放在木桌上，左侧窗光，暖棕和奶白色调，主体居中',
         'decisions': look()}
    assert '改成了' in rejected({'draft': d})
    ok({'draft': {**d, 'aspect_ratio': '16:9'}})


@pytest.mark.parametrize('text,expected', [
    ('确认', 'confirm'), (' 确认。', 'confirm'), ('确认，就这版', 'confirm'), ('就用这个', 'confirm'), ('没问题', 'confirm'),
    ('确认，出2张', 'confirm'),
    ('你定吧', 'delegate'), ('都行', 'delegate'), ('随便', 'delegate'),
    ('嗯', 'ambiguous'), ('还行吧', 'ambiguous'), ('可以', 'ambiguous'), ('行', 'ambiguous'), ('OK', 'ambiguous'),
    ('行，但背景换成浅暖灰', 'revise'), ('确认但改背景', 'revise'), ('不确认', 'revise'), ('行，出吧', 'revise'),
    ('能不能再亮一点？', 'question'),
])
def test_confirm_phrase_matrix(text, expected):
    assert phrases.classify_after_draft(text) == expected


def test_confirm_only_after_shown(earbuds):
    out = ok({'user': '确认'})  # 还没有草稿：只是普通一句话
    assert 'user_reply_is' not in out and not store.load_session()['confirmed']


def test_delegate_after_draft_auto_reply_no_confirm(earbuds):
    ok({'draft': earbud_draft()})
    out = ok({'user': '都行，你定吧'})
    assert '不当作确认' in out['user_text'] and not store.load_session()['confirmed']
    out = ok({'user': '嗯'})
    assert '请单独回一句「确认」' in out['user_text']
    ok({'user': '确认'})
    assert store.load_session()['confirmed']


def test_say_after_draft_keeps_it_pending(earbuds):
    ok({'draft': earbud_draft()})
    ok({'user': '这个能用在淘宝主图吗？', 'say': '可以，4:5 在淘宝详情页也常用；主图一般是 1:1，需要我出一版 1:1 吗？'})
    ok({'user': '确认'})
    assert store.load_session()['confirmed']


def test_no_redraft_in_confirm_turn(earbuds):
    ok({'draft': earbud_draft()})
    assert '先交付' in rejected({'user': '确认', 'draft': earbud_draft()})


def test_generation_off_by_default(earbuds, monkeypatch):
    ok({'draft': earbud_draft()})
    out = ok({'user': '确认，出2张'})  # 确认和出图要分开说
    assert out['generation']['issued'] is False and '单独说' in out['user_text']
    out = ok({'user': '出2张'})
    assert out['generation']['issued'] is False and 'ticket' not in out['generation']
    assert '没有开启出图' in out['user_text']


def test_generation_ticket_only_when_allowed(monkeypatch):
    monkeypatch.setenv('HEX_ALLOW_GEN', '1')
    engine.start(EARBUDS, ['generate'])
    ok({'draft': earbud_draft()})
    out = ok({'user': '确认'})
    assert 'generation' not in out  # 确认 ≠ 出图授权
    out = ok({'user': '出1张看看'})
    assert out['generation']['issued'] and out['generation']['ticket']['count'] == 1


def test_never_generate_before_confirm(monkeypatch):
    monkeypatch.setenv('HEX_ALLOW_GEN', '1')
    engine.start(EARBUDS, ['generate'])
    out = ok({'user': '直接出2张'})
    assert 'generation' not in out


def test_redraft_after_delivery_resets_confirm(earbuds):
    ok({'draft': earbud_draft()})
    ok({'user': '确认'})
    d2 = earbud_draft(prompt=earbud_draft()['prompt'].replace('pure white', 'light grey'))
    d2['decisions'][1] = {'aspect': '背景色', 'what': '浅灰无缝背景', 'source': 'user', 'quote': '换成浅灰背景', 'at': 'light grey seamless'}
    ok({'user': '其实想换成浅灰背景', 'draft': d2})
    assert store.load_session()['confirmed'] is None
    ok({'user': '确认'})
    assert store.load_session()['confirmed']['draft'] == 1
