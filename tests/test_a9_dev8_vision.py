"""a9-dev8：用户定的四条方向（2026-11-10）。

1. 智能地帮用户理清深层需求（按用途的需求画像、需求透镜；意图由宿主判断，关键词只兜底）；
2. 有审美地找参考（判断标准）；
3. 提示词分模型写（每张模型卡的写法经验，在出稿那一步递给宿主）；
4. 宿主自己能出图就首选直接出图；用户点名要用别的工具才给提示词。
"""
import json

import pytest

from conftest import look, ok, rejected, remember   # noqa: F401
from hexagent import backends, engine, models, store, uses
from test_a9_dev6_loop import _draft, VIS, codex_home   # noqa: F401

CAT = '一只猫坐在木桌上，左侧窗户柔光，暖棕与奶白配色，猫位于画面右下，左侧留白。'


def cat_draft(**kw):
    return {'model': 'generic', 'prompt': CAT, 'decisions': look('左侧窗户柔光', '暖棕与奶白', '猫位于画面右下'), **kw}


@pytest.fixture
def bare_machine(tmp_path, monkeypatch):
    """一台什么出图途径都没有的机器（扫描打开，但找不到任何东西）。"""
    monkeypatch.setenv('HEX_BACKENDS_SCAN', '1')
    for k in ('USERPROFILE', 'HOME', 'CODEX_HOME'):
        monkeypatch.setenv(k, str(tmp_path / 'nohome'))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(backends, 'CLI_NAMES', [])
    for env, _, _ in backends.API_ENV:
        monkeypatch.delenv(env, raising=False)


# ---------------------------------------------------------------- 4. 宿主能出图就直接出
def test_host_builtin_is_the_default_route_and_nobody_is_asked(codex_home, preview_enabled):
    out = engine.start('做一张明日香的海报', ['search', 'generate'], host='codex')
    assert out['route']['id'] == 'host:codex-imagegen' and out['route']['default'] is True and 'route_note' in out
    assert out['understood']['模型']['value'] == 'gpt-image' and out['understood']['模型']['source'] == 'hex'
    assert not [q for q in out['next'].get('suggested_ask') or [] if q['aspect'] == '模型']
    ok({'user': '现在请出图'})
    out = ok({'draft': _draft()})                       # 不用写 model_why，也不用用户先选
    assert out['generation']['issued'] and out['next']['do'] == 'generate_preview'
    assert '想用别的出图工具' in out['user_text'] and '【提示词】' not in out['user_text']
    t = out['generation']['ticket']
    ok({'outcome': {'ticket': t['draft_id'], 'status': 'completed', 'evidence': 'host_observed', 'artifacts': [{'label': 'v1.png'}]}})
    ok({'user': '不够好看，别问了直接改'})
    out = ok({'draft': _draft(VIS + '，人物放大', research_skip={'quote': '别问了直接改'})})
    assert '想用别的出图工具' not in out['user_text']    # 只说一次


def test_host_that_declares_generate_counts_as_builtin(bare_machine, preview_enabled):
    out = engine.start('帮我画一只猫', ['generate'], host='某个新宿主')
    assert out['route']['id'] == 'host:declared' and out['route']['default'] is True
    ok({'user': '现在请出图'})
    out = ok({'draft': cat_draft()})
    assert out['generation']['issued'] and out['generation']['ticket']['backend']['kind'] == 'host_builtin'


def test_no_generation_ability_means_prompt_flow(bare_machine):
    out = engine.start('帮我画一只猫', ['search'], host='某个新宿主')
    assert 'route' not in out
    out = ok({'draft': cat_draft()})
    assert 'generation' not in out and '【提示词】' in out['user_text']


def test_brief_naming_another_tool_gets_a_prompt_in_that_tools_style(codex_home):
    out = engine.start('我用 Midjourney，帮我画一只猫', ['search'], host='codex')
    assert out['route']['id'] == 'prompt_only' and 'default' not in out['route']
    assert out['understood']['模型']['value'] == 'midjourney' and out['understood']['模型']['source'] == 'user'


def test_user_can_switch_away_from_the_default_mid_session(codex_home):
    engine.start('帮我画一只猫', ['search'], host='codex')
    out = ok({'user': '我还是用 Midjourney 吧'})
    assert out['route']['id'] == 'prompt_only'
    out = ok({'draft': {'model': 'midjourney', 'prompt': 'a cat sitting on a wooden table, soft window light from the left, '
                                                         'warm brown and cream palette, cat in the lower right',
                        'decisions': [{'aspect': '光', 'what': '左侧窗光', 'source': 'hex', 'why': '让毛发有层次', 'at': 'soft window light from the left'},
                                      {'aspect': '色调', 'what': '暖棕与奶白', 'source': 'hex', 'why': '安静温暖', 'at': 'warm brown and cream palette'},
                                      {'aspect': '构图', 'what': '猫在右下', 'source': 'hex', 'why': '左侧留白', 'at': 'cat in the lower right'}]}})
    assert 'generation' not in out and '【提示词】' in out['user_text'] and 'Midjourney' in out['user_text']


def test_user_can_pick_another_local_backend_over_the_default(codex_home):
    engine.start('帮我画一只猫', ['search'], host='codex')
    out = ok({'user': '用 ComfyUI（本机）'})
    assert out['route']['id'] == 'mcp:comfy-local' and 'default' not in out['route']


def test_kill_switch_beats_the_default_route(codex_home, monkeypatch):
    monkeypatch.setenv('HEX_NO_GEN', '1')
    engine.start('做一张明日香的海报', ['search'], host='codex')
    out = ok({'draft': _draft()})
    assert out['generation']['issued'] is False and '【提示词】' in out['user_text']


# ---------------------------------------------------------------- 1. 意图由宿主判断，关键词只在危险方向兜底
def test_host_can_say_a_free_form_reply_is_a_confirmation():
    engine.start('帮我画一只猫', [])
    ok({'draft': cat_draft()})
    out = ok({'user': '挺满意的，发我吧', 'intent': {'reply': 'confirm', 'quote': '挺满意的，发我吧'}})
    assert out['user_reply_is'] == 'confirm' and out['intent_by'] == 'host' and out['delivery']


def test_keywords_veto_a_confirmation_that_asks_for_a_change():
    engine.start('帮我画一只猫', [])
    ok({'draft': cat_draft()})
    out = ok({'user': '可以，但背景再暗一点', 'intent': {'reply': 'confirm', 'quote': '可以'}})
    assert out['user_reply_is'] == 'ambiguous' and out['intent_by'] == 'host_vetoed'
    assert any(w.startswith('intent：') for w in out['warnings']) and 'delivery' not in out
    assert store.load_session()['confirmed'] is None


def test_host_can_say_it_is_not_a_confirmation():
    engine.start('帮我画一只猫', [])
    ok({'draft': cat_draft()})
    out = ok({'user': '就这样', 'intent': {'reply': 'revise', 'quote': '就这样'}})   # 关键词会当成确认；宿主从上下文知道不是
    assert out['user_reply_is'] == 'revise' and store.load_session()['confirmed'] is None


def test_intent_must_quote_this_turn():
    engine.start('帮我画一只猫', [])
    ok({'draft': cat_draft()})
    assert 'intent.quote' in rejected({'user': '嗯', 'intent': {'reply': 'confirm', 'quote': '确认'}})
    assert 'intent：' in rejected({'intent': {'reply': 'confirm', 'quote': '确认'}})
    assert 'intent：' in rejected({'user': '嗯', 'intent': {'reply': 'maybe', 'quote': '嗯'}})


def test_host_can_clear_a_false_video_reading():
    out = engine.start('想要那种短片里常见的逆光镜头感，画一只猫', [])
    assert store.load_session()['video'] is True          # 关键词把“短片”当成了视频需求
    out = ok({'user': '我要的是能当头像的那种', 'intent': {'media': 'still', 'quote': '能当头像的那种'}})
    assert out['video_cleared'] and store.load_session()['video'] is False


def test_consent_follows_the_host_unless_the_user_said_no():
    engine.start('帮我画一只猫，我一直喜欢偏亮的画面', [])
    ok({'learn': [{'kind': 'prefer', 'text': '画面整体偏亮', 'quote': '一直喜欢偏亮的画面'}]})
    out = ok({'user': '就按这个来', 'intent': {'consent': 'yes', 'quote': '就按这个来'}})   # 关键词认不出这句是同意
    assert out['learned']
    engine.start('帮我画一只狗，我一直喜欢偏暗的画面', [])
    ok({'learn': [{'kind': 'prefer', 'text': '画面整体偏暗', 'quote': '一直喜欢偏暗的画面'}]})
    out = ok({'user': '不用记', 'intent': {'consent': 'yes', 'quote': '不用记'}})
    assert 'learned' not in out and out['memory_dropped']


# ---------------------------------------------------------------- 1/2. 需求画像与找参考的判断标准
def test_use_profile_arrives_with_the_use(codex_home):
    out = engine.start('做一张小红书封面，主体是一杯手冲咖啡', ['search'], host='codex')
    up = out['use_profile']
    assert up['use'] == '社交平台封面 / 配图' and any('缩略图' in m for m in up['must'])
    assert any('手冲咖啡' in q or '主体' in q for q in up['search'])


def test_need_lens_while_the_need_is_still_unclear(codex_home):
    out = engine.start('帮我做张好看的图', ['search'], host='codex')
    assert out['next']['do'] in ('understand', 'ask_range', 'ask_or_draft') and len(out['need_lens']['think']) >= 3


def test_deep_question_for_a_known_use(codex_home):
    engine.start('做一张海报', ['search'], host='codex')
    ok({'brief': {'set': [{'aspect': '用途', 'value': '海报', 'source': 'user', 'quote': '海报'}]}})
    sa = engine.status()['next'].get('suggested_ask') or []
    assert any(q['aspect'] == '信息' and q['why'] for q in sa)


def test_research_plan_carries_judgement_rules(codex_home):
    engine.start('做一张明日香的海报', ['search'], host='codex')
    s = store.load_session()
    from hexagent import research
    plan = research.research_plan(s, True)
    assert len(plan['judge']) >= 5 and any('海报' in j for j in plan['judge'])


def test_old_flow_sessions_get_no_new_fields(monkeypatch):
    monkeypatch.setenv('HEX_LOOP', '0')
    out = engine.start('做一张小红书封面', ['search'])
    assert 'use_profile' not in out and 'need_lens' not in out and 'model_card' not in out


# ---------------------------------------------------------------- 3. 模型写法
def test_every_model_card_says_how_to_write_for_it():
    for cid, c in models.cards().items():
        k = c['craft']
        assert k['structure'] and k['skeleton'] and k['status'] in ('experience', 'official'), cid


def test_model_card_is_handed_over_when_it_is_time_to_write(codex_home):
    engine.start('做一张明日香的海报，主体是明日香', ['search'], host='codex')
    ok({'brief': {'set': [{'aspect': '用途', 'value': '海报', 'source': 'user', 'quote': '海报'},
                          {'aspect': '主体', 'value': '明日香', 'source': 'user', 'quote': '明日香'},
                          {'aspect': '风格', 'value': '手绘', 'source': 'hex', 'why': '角色出自手绘动画'}]}})
    st = engine.status()
    mc = st.get('model_card')
    assert mc and mc['model'] == 'gpt-image' and mc['craft']['skeleton'], st['next']['do']


def test_every_knowledge_file_is_shipped_in_the_package():
    """干净安装时发现过：新加的 knowledge/uses.json 没被打进安装包。"""
    import fnmatch
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    pats = re.findall(r'"([^"]+)"', re.search(r'^hexagent = \[(.*)\]$', (root / 'pyproject.toml').read_text(encoding='utf-8'), re.M).group(1))
    for p in (root / 'hexagent' / 'knowledge').rglob('*'):
        if p.is_file() and '__pycache__' not in p.parts:
            rel = p.relative_to(root / 'hexagent').as_posix()
            assert any(fnmatch.fnmatch(rel, pat) for pat in pats), rel


def test_uses_match_prefers_what_the_user_called_the_use():
    assert uses.match('头像', '做一张海报')['id'] == 'avatar'
    assert uses.match('', '汽车头像')['id'] == 'avatar'
    assert uses.match('', '随便画点什么') is None


# ---------------------------------------------------------------- dev14：本机 ComfyUI 可用时，人物/写实默认走它
def test_local_comfy_is_the_default_for_people_but_not_for_products_or_type(codex_home, home):
    home.mkdir(parents=True, exist_ok=True)
    (home / 'backends.json').write_text('[{"id": "comfy", "label": "本机 ComfyUI（Krea2 + 认可的 LoRA）", "kind": "comfyui", "model": "krea2"}]',
                                        encoding='utf-8')
    out = engine.start('拍一个二十出头的女生，日常的样子，要有电影感', ['search'], host='codex')
    assert out['route']['id'] == 'user:comfy' and out['route']['default'] is True and out['understood']['模型']['value'] == 'krea2'
    for brief in ('帮我做一张蔚来EP9的KV主视觉，要真实', '做一张海报，主题是先想清楚再出图'):   # 没有真字体时排字仍走 Codex
        assert engine.start(brief, ['search'], host='codex')['route']['id'] == 'host:codex-imagegen', brief
    # dev15：东方意境走本机；有 K4 字体清单时海报字由程序排，底图也走本机；具体产品仍走 Codex
    assert engine.start('做一张东方意境的平面画，里面有一只猫', ['search'], host='codex')['route']['id'] == 'user:comfy'
    (home / 'f.ttf').write_bytes(b'x')
    (home / 'fonts_manifest.json').write_text(json.dumps({'fonts': [{'name': '得意黑', 'path': str(home / 'f.ttf')}]}, ensure_ascii=False), encoding='utf-8')
    assert engine.start('做一张海报，主题是先想清楚再出图', ['search'], host='codex')['route']['id'] == 'user:comfy'
    assert engine.start('帮我做一张蔚来EP9的KV主视觉，要真实', ['search'], host='codex')['route']['id'] == 'host:codex-imagegen'
    engine.start('照这两张图的质感做一张白衣汉服', ['search'], host='codex')
    assert ok({'user': '1 女生，你定'})['route']['id'] == 'user:comfy'   # 补充的话让题材变成人物：换到本机
