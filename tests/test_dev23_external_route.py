"""Synthetic external destinations: quoted selections never imply local generation."""
import pytest

from hexagent import backends, engine, engine_route, store


HOST = {'id': 'host:declared', 'label': '合成宿主自带生图', 'kind': 'host_builtin',
        'model': 'generic', 'how': 'synthetic host tool', 'keys': ['自带生图']}


@pytest.mark.parametrize('payload', [
    {'backend': 'prompt_only', 'quote': 'A1: FLOW'},
    {'backend': 'prompt_only', 'label': 'FLOW', 'quote': 'A1: FLOW'},
    {'backend': 'user:flow', 'label': 'FLOW', 'quote': 'A1: FLOW'},
])
def test_numbered_external_route_replaces_default_without_guessing_model(monkeypatch, payload):
    monkeypatch.setattr(backends, 'detect', lambda *args, **kwargs: [HOST.copy()])
    engine.start('合成人像测试', ['generate'])
    assert store.load_session()['route']['default'] is True

    result = engine.turn({'user': 'A1: FLOW', 'route': payload})

    route = store.load_session()['route']
    assert route == result['route']
    assert route['id'] == 'external:flow'
    assert route['kind'] == 'none'
    assert route['external_platform'] == 'FLOW'
    assert route['model'] == 'generic'
    assert route['default'] is False
    assert not engine_route._gen_route(store.load_session())


@pytest.mark.parametrize('name, text', [
    ('FLOW', 'FLOW'),
    ('Google Flow', '我用 Google Flow'),
    ('可灵网页版', 'A1: 可灵网页版'),
    ('FLOW', 'A1: FLOW；A2: 不要文字'),
    ('External Studio', 'A1: External Studio'),
])
def test_affirmative_external_destinations(name, text):
    selected = backends.external_selection(name, text, text, [HOST])
    assert selected and selected['external_platform'] == name
    assert selected['kind'] == 'none'
    assert selected['model'] == 'generic'


@pytest.mark.parametrize('text, quote', [
    ('不用FLOW', '不用FLOW'),
    ('先别用FLOW', '先别用FLOW'),
    ('A1: FLOW，但不用FLOW', 'A1: FLOW'),
    ('如果可以就用FLOW', '用FLOW'),
    ('可以用FLOW吗？', '用FLOW'),
    ('之前用过FLOW', 'FLOW'),
    ('以前 A1: FLOW', 'A1: FLOW'),
    ('他说 A1: FLOW', 'A1: FLOW'),
    ('“A1: FLOW”', 'A1: FLOW'),
    ('晚点再用FLOW', '用FLOW'),
    ('A1: FLOW', 'A1: 不同平台'),
    ('A1: FLOW', 'A1:'),
])
def test_external_route_preserves_selection_qualifiers(text, quote):
    assert backends.external_selection('FLOW', quote, text, [HOST]) is None


@pytest.mark.parametrize('text', [
    'A1: FLOW，但不用FLOW', '如果可以就用FLOW', '可以用FLOW吗？', '以前 A1: FLOW',
])
def test_invalid_external_route_cannot_replace_default(monkeypatch, text):
    monkeypatch.setattr(backends, 'detect', lambda *args, **kwargs: [HOST.copy()])
    engine.start('合成外部路线测试', ['generate'])
    before = store.load_session()['route']
    with pytest.raises(engine.Reject):
        engine.turn({'user': text, 'route': {'backend': 'user:flow', 'label': 'FLOW', 'quote': text}})
    assert store.load_session()['route'] == before


def test_local_backend_is_never_reclassified_as_external():
    local = {'id': 'user:flow', 'label': 'FLOW', 'kind': 'user', 'model': 'generic'}
    assert backends.external_selection('FLOW', 'FLOW', 'FLOW', [local]) is None
    assert backends.match('用FLOW', [local]) is local


def test_arbitrary_option_prose_is_not_an_external_platform():
    assert backends.external_name('A1: close-up portrait') == ''
    assert backends.external_name('A1: warm colors') == ''


def test_explicit_local_route_still_rejects_conflicting_draft():
    session = {'route': {**HOST, 'default': False}, 'backends': [HOST]}
    conflict = engine_route._preview_route_conflict(session, {'backend': {'name': 'FLOW', 'quote': 'A1: FLOW'}})
    assert conflict and '不一致' in conflict


def test_prompt_only_without_external_name_keeps_legacy_identity(monkeypatch):
    monkeypatch.setattr(backends, 'detect', lambda *args, **kwargs: [HOST.copy()])
    engine.start('合成提示词测试', ['generate'])
    result = engine.turn({'user': '只要提示词', 'route': {'backend': 'prompt_only', 'quote': '只要提示词'}})
    assert result['route']['id'] == 'prompt_only'
    assert 'external_platform' not in result['route']
    assert 'default' not in result['route']
