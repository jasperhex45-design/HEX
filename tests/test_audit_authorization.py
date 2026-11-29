"""Synthetic regressions for the 2026-11-16 authorization audit."""
import copy
import json

import pytest

from hexagent import backends, engine, models, phrases, store, taste
from conftest import EARBUDS, earbud_draft


@pytest.mark.parametrize('reply', ['好，但不要保存', '好，先别存', '如果以后需要再保存', '可以先不保存吗'])
@pytest.mark.parametrize('current', [False, True])
def test_memory_qualified_reply_never_writes(home, monkeypatch, reply, current):
    if current:
        monkeypatch.setenv('HEX_HARNESS', '1')
        monkeypatch.setenv('HEX_AESTHETIC', '1')
    monkeypatch.setenv('HEX_NO_GEN', '1')
    engine.start('我一直喜欢柔和光线，做一张耳机静物图')
    engine.turn({'learn': [{'kind': 'prefer', 'text': '柔和光线', 'quote': '我一直喜欢柔和光线'}]})
    result = engine.turn({'user': reply, 'intent': {'consent': 'yes', 'quote': reply}})
    assert not result.get('learned')
    assert not taste.load()['entries']


@pytest.mark.parametrize('reply', ['好', '对', '可以', '没错', '就按这个来'])
def test_memory_plain_agreement_still_works(reply):
    engine.start('我一直喜欢柔和光线，做一张耳机静物图')
    engine.turn({'learn': [{'kind': 'prefer', 'text': '柔和光线', 'quote': '我一直喜欢柔和光线'}]})
    payload = {'user': reply}
    if reply == '就按这个来':
        payload['intent'] = {'consent': 'yes', 'quote': reply}
    assert engine.turn(payload)['learned']


@pytest.mark.parametrize('text', ['不要用ComfyUI，先讨论海报', '之前用ComfyUI，这次只讨论',
                                 '如果可以就用ComfyUI', '可以用ComfyUI吗', '不用ComfyUI，先做写真'])
def test_backend_mentions_do_not_select(home, text):
    home.mkdir(parents=True)
    (home / 'backends.json').write_text(json.dumps([{'id': 'comfy', 'label': 'ComfyUI', 'kind': 'comfyui'}]), encoding='utf-8')
    engine.start(text, ['generate'])
    assert (store.load_session().get('route') or {}).get('kind') != 'comfyui'


@pytest.mark.parametrize('text', ['用ComfyUI', 'ComfyUI', '不要用旧工具，这次用ComfyUI'])
def test_backend_affirmative_selection(text):
    found = [{'id': 'comfy', 'label': 'ComfyUI', 'keys': ['comfyui'], 'kind': 'comfyui'}]
    assert backends.match(text, found)['id'] == 'comfy'


def confirmed(monkeypatch):
    monkeypatch.setenv('HEX_LOOP', '0')
    monkeypatch.setenv('HEX_ALLOW_GEN', '1')
    engine.start(EARBUDS, ['generate'])
    engine.turn({'draft': earbud_draft()})
    engine.turn({'user': '确认'})


@pytest.mark.parametrize('text', ['先不要生成1张', '不要出1张', '能生成1张吗', '如果满意就生成1张',
                                 '生成1张可以吗', '明天出1张', '改成16:9，出1张'])
def test_qualified_generation_never_issues(monkeypatch, text):
    confirmed(monkeypatch)
    result = engine.turn({'user': text})
    assert not (result.get('generation') or {}).get('issued')


def test_change_invalidates_confirmed_draft(monkeypatch):
    confirmed(monkeypatch)
    engine.turn({'user': '改成16:9，出1张'})
    session = store.load_session()
    assert session['aspects']['画幅']['value'] == '16:9'
    assert session['confirmed'] is None
    assert session['drafts'][-1]['stale']
    assert engine.turn({'user': '确认'})['user_reply_is'] == 'confirm_stale'


def test_delegated_modification_keeps_revision_intent():
    assert phrases.classify_after_draft('你定吧，改成红色背景') == 'revise'
    assert phrases.classify_after_draft('不错') == 'ambiguous'


def test_plain_generation_and_kill_switch(monkeypatch):
    confirmed(monkeypatch)
    assert engine.turn({'user': '生成1张'})['generation']['issued']
    monkeypatch.setenv('HEX_NO_GEN', '1')
    assert engine.turn({'user': '生成1张'})['generation']['reason'] == 'HEX_NO_GEN'


def test_handoff_preserves_verifiable_quotes(monkeypatch):
    monkeypatch.setenv('HEX_NO_GEN', '1')
    engine.start(EARBUDS)
    engine.turn({'draft': earbud_draft()})
    source = store.load_session()
    engine.start('接着做这版耳机图', handoff_from={'session': source['id']})
    result = engine.turn({'draft': earbud_draft()})
    assert result['ok']
    session = store.load_session()
    assert session['confirmed'] is None
    assert session['generation'] is None
    assert all(d['source'] == 'user' for d in session['drafts'][-1]['decisions'][:4])


def test_old_handoff_reads_source_without_rewriting(monkeypatch):
    monkeypatch.setenv('HEX_NO_GEN', '1')
    engine.start(EARBUDS)
    source = store.load_session()
    engine.start('接着做这版耳机图', handoff_from={'session': source['id']})
    old = store.load_session()
    old.pop('inherited_user_messages', None)
    store.save_session(old)
    before = store.session_path(source['id']).read_bytes()
    assert EARBUDS in engine.user_words(engine._load(None))
    assert store.session_path(source['id']).read_bytes() == before


def test_structured_change_precedes_generation(monkeypatch):
    confirmed(monkeypatch)
    engine.turn({'user': '背景用白色'})
    result = engine.turn({'user': '出1张', 'brief': {'set': [
        {'aspect': '背景', 'value': '白色', 'source': 'user', 'quote': '白色'}]}})
    assert not result.get('generation', {}).get('issued')
    assert store.load_session()['confirmed'] is None


def test_route_cannot_reuse_old_affirmative_quote(home):
    home.mkdir(parents=True)
    (home / 'backends.json').write_text(json.dumps([{'id': 'comfy', 'label': 'ComfyUI', 'kind': 'comfyui'}]), encoding='utf-8')
    engine.start('用ComfyUI')
    engine.turn({'user': '不要用ComfyUI，先讨论海报'})
    with pytest.raises(engine.Reject):
        engine.turn({'route': {'backend': 'user:comfy', 'quote': '用ComfyUI'}})


@pytest.mark.parametrize('tool, phrase', [
    ('合成排版甲', '本次已批准使用本地免费的{tool}制作内部样本'),
    ('Synthetic Render Beta', '这次请选用本地 {tool} 绘制样本'),
])
@pytest.mark.parametrize('suffix, accepted', [
    ('，不调用图像生成模型', True),
    ('，不要用Midjourney', True),
    ('，但不要用{tool}', False),
    ('，但不调用{tool}', False),
    ('，只讨论', False),
    ('，先不出图', False),
    ('，如果可以再用', False),
    ('，可以吗？', False),
])
def test_synthetic_local_tool_selection_preserves_qualifiers(tool, phrase, suffix, accepted):
    text = (phrase + suffix).format(tool=tool)
    backend = {'id': 'synthetic', 'label': tool}
    assert bool(backends.match(text, [backend])) is accepted
    assert not backends.match(text, [{'id': 'paid', 'label': 'Midjourney'}])
    assert not backends.match(f'本地免费的{tool}可用', [backend])


@pytest.mark.parametrize('text, accepted', [
    ('不引用真实聊天。请使用本地免费的SVG/Python制作样本。', True),
    ('标题是《引用》。请使用SVG/Python。', True),
    ('他说：\n使用SVG/Python', False),
    ('例如，使用SVG/Python', False),
    ('他说：“先做练习。使用SVG/Python”', False),
    ('标题写《请使用SVG/Python》', False),
    ('如果批准再用SVG/Python', False),
    ('可以用SVG/Python吗？', False),
    ('之前使用SVG/Python', False),
    ('不引用真实聊天。请使用SVG/Python，但不要用SVG/Python', False),
])
def test_synthetic_route_report_scope(text, accepted):
    backend = {'id': 'synthetic', 'label': 'SVG/Python'}
    assert bool(backends.match(text, [backend])) is accepted


def test_unverifiable_handoff_quote_stays_rejected(monkeypatch):
    monkeypatch.setenv('HEX_STRICT', '1')
    engine.start(EARBUDS)
    draft = copy.deepcopy(earbud_draft())
    draft['decisions'][0]['quote'] = '用户从未说过这句'
    with pytest.raises(engine.Reject):
        engine.turn({'draft': draft})


@pytest.mark.parametrize('reply', ['先不要生成1张', '先不生成', '如果满意再出图', '能生成1张吗',
                                 '不要用ComfyUI，先讨论海报'])
def test_default_preview_respects_explicit_generation_hold(home, monkeypatch, reply, preview_enabled):
    monkeypatch.setenv('HEX_HARNESS', '1')
    monkeypatch.setenv('HEX_AESTHETIC', '1')
    engine.start('合成海报任务', ['generate'])
    engine.turn({'user': reply})
    session = store.load_session()
    session['route'] = {'id': 'synthetic', 'label': '合成宿主', 'kind': 'host_builtin', 'model': 'generic', 'quote': '', 'how': '', 'default': True}
    session['drafts'] = [{'hash': 'synthetic', 'model': 'generic', 'rendered': {'prompt': 'synthetic'}}]
    assert not engine._preview(session)['issued']


@pytest.mark.parametrize('reply', ['好，晚点再保存', '好，之后再记', '以后再保存'])
def test_deferred_memory_is_not_immediate_consent(reply):
    engine.start('我一直喜欢柔和光线，做一张耳机静物图')
    engine.turn({'learn': [{'kind': 'prefer', 'text': '柔和光线', 'quote': '我一直喜欢柔和光线'}]})
    result = engine.turn({'user': reply, 'intent': {'consent': 'yes', 'quote': reply}})
    assert not result.get('learned')
    assert not taste.load()['entries']


def test_question_does_not_revoke_selected_backend(home):
    home.mkdir(parents=True)
    (home / 'backends.json').write_text(json.dumps([{'id': 'comfy', 'label': 'ComfyUI', 'kind': 'comfyui'}]), encoding='utf-8')
    engine.start('用ComfyUI做海报')
    before = store.load_session()['route']
    engine.turn({'user': 'ComfyUI的提示词需要什么格式'})
    assert store.load_session()['route'] == before


def test_workflow_note_does_not_change_confirmed_visual_draft(monkeypatch):
    confirmed(monkeypatch)
    result = engine.turn({'user': '出1张', 'brief': {'set': [
        {'aspect': '出图请求', 'source': 'user', 'quote': '出1张', 'domain': 'workflow', 'kind': 'generation'}]}})
    assert result['generation']['issued']
    assert store.load_session()['confirmed']


def test_memory_refusal_does_not_make_visual_draft_stale(monkeypatch):
    confirmed(monkeypatch)
    engine.turn({'user': '我一直喜欢柔和光线', 'learn': [
        {'kind': 'prefer', 'text': '柔和光线', 'quote': '我一直喜欢柔和光线'}]})
    engine.turn({'user': '好，但不要保存'})
    session = store.load_session()
    assert session['confirmed']
    assert not session['drafts'][-1].get('stale')


@pytest.mark.parametrize('text', ['可以用Midjourney吗', '如果可用就用Qwen', '比如用Midjourney'])
def test_qualified_model_name_is_not_current_selection(text):
    assert models.selection(text)['selected'] is None


def test_unrelated_refusal_does_not_cancel_affirmative_generation(monkeypatch):
    confirmed(monkeypatch)
    result = engine.turn({'user': '不要再追问，生成1张'})
    assert result['generation']['issued']


@pytest.mark.parametrize('followup', ['改成16:9，出1张', '先不要生成1张', 'kill-switch'])
def test_pending_preview_order_cannot_dispatch_revoked_or_stale_ticket(home, monkeypatch, followup, preview_enabled):
    home.mkdir(parents=True)
    (home / 'backends.json').write_text(json.dumps([
        {'id': 'mj', 'label': 'Midjourney', 'kind': 'user', 'model': 'midjourney'}]), encoding='utf-8')
    engine.start(EARBUDS, ['generate'])
    assert engine.turn({'draft': earbud_draft()})['generation']['issued']
    if followup == 'kill-switch':
        monkeypatch.setenv('HEX_NO_GEN', '1')
        result = engine.status()
    else:
        result = engine.turn({'user': followup})
    assert result['next']['do'] not in ('generate_preview', 'retry_once_or_rework')
    assert engine.status()['next']['do'] not in ('generate_preview', 'retry_once_or_rework')


@pytest.mark.parametrize('name, reason', [
    ('本地 SVG/Python', 'route_conflict'),
    ('合成宿主', None),
])
def test_preview_respects_synthetic_draft_backend_without_selecting_it(name, reason, preview_enabled):
    engine.start('合成样图任务，现在请出图', ['generate'])
    session = store.load_session()
    session['route'] = {'id': 'synthetic', 'label': '合成宿主', 'kind': 'host_builtin',
                        'model': 'generic', 'quote': '', 'how': '', 'default': True}
    session['drafts'] = [{'hash': 'synthetic', 'model': 'generic',
                          'rendered': {'prompt': 'synthetic'}, 'backend': {'name': name, 'quote': name}}]

    result = engine._preview(session)

    assert result.get('reason') == reason
    store.save_session(session)
    if reason:
        assert not result['issued'] and not session['generation']
        assert engine.status()['next']['do'] == 'wait'
        guidance = engine.status()['next']['route']
        assert '已有用户明确选用的原话，就用现有 route' in guidance
        assert '没有这类原话时，才等待用户实际选择' in guidance
        assert result['user_note'] == guidance
        # Loading an old mismatched ticket with a blocked receipt cannot offer retry.
        session['generation'] = {'hash': 'synthetic', 'preview': True, 'draft_index': 0}
        session['receipts'] = [{'id': 'o1', 'ticket_hash': 'synthetic', 'status': 'blocked'}]
        store.save_session(session)
        assert engine.status()['next']['do'] == 'wait'
    else:
        assert result['issued'] and result['ticket']['route'] == 'synthetic'


def test_status_can_read_synthetic_preview_receipt_without_draft_snapshot():
    engine.start('合成关卡状态夹具')
    session = store.load_session()
    session['generation'] = {'preview': True, 'hash': 'synthetic', 'draft_index': -1}
    session['receipts'] = [{'id': 'synthetic', 'ticket_hash': 'synthetic', 'status': 'completed', 'seq': 999}]
    store.save_session(session)
    assert engine.status()['ok']
