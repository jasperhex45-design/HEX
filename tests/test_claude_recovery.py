"""Synthetic Claude audit regressions. Protocol tests only, with no model calls."""
from contextlib import contextmanager
from tempfile import mkdtemp

import pytest

from conftest import EARBUDS, earbud_draft
from hexagent import backends, engine, gate, mcp_server, phrases, store
from test_a9_dev6_loop import codex_home  # noqa: F401

START_FREE = EARBUDS.split('，', 1)[1]


@pytest.fixture
def isolated(tmp_path, monkeypatch, codex_home):
    @contextmanager
    def session(harness='0', *, codex_imagegen=False, allow_gen=None, no_gen=None):
        with monkeypatch.context() as env:
            env.setenv('HEX_HOME', mkdtemp(dir=tmp_path))
            env.setenv('HEX_HARNESS', harness)
            env.setenv('HEX_BACKENDS_SCAN', '1' if codex_imagegen else '0')
            for key, value in [('HEX_ALLOW_GEN', allow_gen), ('HEX_NO_GEN', no_gen)]:
                if value is None:
                    env.delenv(key, raising=False)
                else:
                    env.setenv(key, value)
            yield
    return session


def draft_payload(harness=False):
    payload = {'draft': earbud_draft(
        model_why='产品静物需要明确留白的位置，并用模型参数排除文字和标志'
    )}
    if harness:
        payload['vision'] = {
            'feeling': '干净利落的产品第一眼',
            'line': '纯白背景上，白色耳机落在画面下半，顶上留出标题位置',
            'explore': [{'what': '高光的位置'}],
            'carrier': '物件',
        }
        payload['draft']['selfcheck'] = [
            {'id': 'u1', 'at': 'white true wireless earbuds', 'why': '把可识别的产品特征写进提示词'},
            {'id': 'u2', 'at': 'glossy white plastic', 'why': '用高光交代白色塑料的材质'},
            {'id': 'u3', 'at': 'lower half', 'why': '主体在下半，顶部给标题让位'},
            {'id': 'u4', 'at': 'pure white seamless', 'why': '用无缝纯白背景保持干净'},
            {'id': 'v', 'at': 'clean empty space across the top third', 'why': '顶部留空给标题'},
        ]
    return payload


def preview(harness='0', *, caps=('generate',), allow='1', user='现在请出图'):
    engine.start(START_FREE, list(caps), host='codex')
    if user:
        engine.turn({'user': user})
    return engine.turn(draft_payload(harness == '1'))


@pytest.mark.parametrize('caps,allow,user', [
    ((), None, ''), ((), '1', '现在请出图'),
    (('generate',), None, '现在请出图'), (('generate',), '1', ''),
    (('generate',), '1', '你能出图吗？'),
])
def test_f1_no_unauthorized_ticket(caps, allow, user, isolated):
    with isolated(codex_imagegen=True, allow_gen=allow):
        out = preview(caps=caps, allow=allow, user=user)
        assert not out['generation']['issued']
        assert not store.load_session()['generation']


@pytest.mark.parametrize('harness', ['0', '1'])
@pytest.mark.parametrize('reply,kind', [
    ('确认,不错', 'confirm'), ('确认,没问题', 'confirm'),
    ('我确认了,没问题', 'confirm'), ('确认,不用改了', 'confirm'),
    ('确认,没什么要改的', 'confirm'), ('确认,但改成暖色', 'revise'),
    ('确认,还没想好', 'revise'), ('确认,没问题吗？', 'question'),
])
def test_f4_confirmation(harness, reply, kind, isolated):
    with isolated(harness=harness):
        engine.start(EARBUDS, [])
        engine.turn(draft_payload(harness == '1'))
        assert engine.turn({'user': reply})['user_reply_is'] == kind
        session = store.load_session()
        assert bool(session['confirmed']) == (kind == 'confirm')
        assert bool(session['drafts'][-1].get('stale')) == (kind == 'revise')


@pytest.mark.parametrize('harness', ['0', '1'])
def test_f5_capability_question_preserves_permission(harness, isolated):
    with isolated(harness=harness, codex_imagegen=True, allow_gen='1'):
        assert preview(harness)['generation']['issued']
        assert engine.turn({'user': '你能出图吗？'})['next']['do'] == 'generate_preview'
        assert engine.turn({'user': '先不要出图'})['next']['do'] != 'generate_preview'
        assert engine.turn({'user': '你能出图吗？'})['next']['do'] != 'generate_preview'


@pytest.mark.parametrize('failed', [False, True])
def test_f2_f3_prompt_exit(failed, isolated):
    with isolated(codex_imagegen=True, allow_gen='1'):
        issued = preview()['generation']
        assert issued['issued']
        assert engine.turn({'user': '确认'})['user_reply_is'] == 'ambiguous'
        if failed:
            out = engine.turn({'outcome': {'ticket': issued['ticket']['draft_id'],
                                           'status': 'failed', 'evidence': 'host_observed'}})
            assert engine.turn({'user': '确认'})['user_reply_is'] == 'ambiguous'
            assert '只要提示词' in str(out['next'])
        out = engine.turn({'user': '不用出图了，只要提示词'})
        assert (out.get('route') or {}).get('id') == 'prompt_only'
        assert '【提示词】' in out['user_text']
        assert not store.load_session()['confirmed']
        assert engine.turn({'user': '确认'})['delivery']
        assert not (store.load_session()['confirmed'] or {}).get('image')


@pytest.mark.parametrize('reply,selected', [
    ('不用出图了，只要提示词', True), ('只要提示词，不用你出图', True),
    ('先给我提示词，别出图了', True),
    ('不要只给提示词', False), ('以前只要提示词', False),
    ('如果只要提示词', False), ('只要提示词吗？', False),
])
def test_f3_scoped_selection(reply, selected):
    assert bool(backends.match(reply, [])) == selected


@pytest.mark.parametrize('results,expected', [
    ([(True, False)] * 3, False), ([(False, True)] * 3, False),
    ([(True, True)] * 3, True), ([(False, False)] * 3, False),
    ([(True, True), (False, False), (True, False)], True),
    ([(False, False), (True, False), (False, True)], False),
])
def test_f6_counterbalanced_pairs(results, expected):
    assert gate.verdict(dict(enumerate(results)))['deliver'] is expected


def test_f7_replacement_needs_confirmation(isolated):
    with isolated(codex_imagegen=True, allow_gen='1'):
        ticket = preview()['generation']['ticket']['draft_id']
        outcome = dict(ticket=ticket, status='completed', evidence='host_observed')
        engine.turn({'outcome': {**outcome, 'artifacts': [{'label': 'synthetic first'}]}})
        engine.turn({'user': '确认'})
        assert store.load_session()['confirmed']['image'] == 'o1'
        corrected = {**outcome, 'supersedes': 'o1', 'artifacts': [{'label': 'synthetic replacement'}]}
        with pytest.raises(engine.Reject):
            engine.turn({'outcome': {**corrected, 'supersedes': 'o9'}})
        assert store.load_session()['confirmed']['image'] == 'o1'
        engine.turn({'outcome': corrected})
        assert not store.load_session()['confirmed']
        assert engine.status()['next']['do'] != 'deliver'
        with pytest.raises(engine.Reject):
            engine.turn({'outcome': corrected})
        engine.turn({'user': '确认'})
        assert store.load_session()['confirmed']['image'] == 'o2'


@pytest.mark.parametrize('value,asks', [
    ('见面会；2026年12月19日；深圳市南山区科苑南路2666号；敬请期待', False),
    ('见面会；2026年12月19日；地址待定', True),
    ('海报上要有字', True),
])
def test_n1_asks_only_for_missing_copy(value, asks, isolated):
    with isolated(harness='1', no_gen='1'):
        engine.start('做带人的海报', ['open', 'see'])
        out = engine.turn({'brief': {'set': [
            {'aspect': '主体', 'source': 'user', 'quote': '带人'},
            {'aspect': '用途', 'source': 'user', 'quote': '海报'},
            {'aspect': '活动文案', 'source': 'hex', 'value': value, 'why': 'synthetic 项目任务书'},
        ]}})
        assert any(a['aspect'] == '画面文字' for a in out['next']['suggested_ask']) == asks


@pytest.mark.parametrize('entry', ['cli', 'mcp'])
def test_public_entry_preview_gate_and_prompt_confirmation(entry, capsys, isolated):
    import json
    from hexagent import cli, mcp_server

    def call(method, **args):
        if entry == 'mcp':
            out = mcp_server.call(f'hex_{method}', args)
        else:
            argv = [method]
            if method == 'start':
                argv.extend(['--brief', args['brief'], '--host', args['host']])
            elif method == 'turn':
                argv.extend(['--json', json.dumps(args['payload'], ensure_ascii=False)])
            assert cli.main(argv) == 0
            out = json.loads(capsys.readouterr().out)
        assert out['ok'], out
        return out

    with isolated(codex_imagegen=True):
        call('start', brief=START_FREE, host='codex')
        out = call('turn', payload=draft_payload())
        assert not out['generation']['issued']
        out = call('turn', payload={'user': '不出图了，只要提示词'})
        assert out['route']['id'] == 'prompt_only'
        assert '【提示词】' in out['user_text']
        assert call('turn', payload={'user': '确认，没问题'})['delivery']


@pytest.mark.parametrize('user,allowed', [
    ('现在请出图', True), ('出图吧', True),
    ('如果免费就出1张', False), ('收费就别出图', False),
    ('我以前请别人出图', False), ('先讨论方案', False),
    ('帮我做一张产品海报', False),
])
def test_f1_explicit_preview_authorization(user, allowed, isolated):
    with isolated(codex_imagegen=True, allow_gen='1'):
        out = preview(user=user)
        assert out['generation']['issued'] is allowed
        if allowed:
            assert out['generation']['ticket']['quote'] == user


def test_f1_no_gen_and_named_model(isolated):
    with isolated(codex_imagegen=True, allow_gen='1', no_gen='1'):
        out = preview()
        assert not out['generation']['issued']
        assert out['generation']['reason'] == 'HEX_NO_GEN'
    with isolated(codex_imagegen=True, allow_gen='1'):
        assert engine.start(EARBUDS, ['generate'], host='codex')['route']['id'] == 'prompt_only'
        assert not engine.turn(draft_payload()).get('generation')


def test_f6_tally_requires_stable_pairs_and_complete_ballots():
    pairs = [{'id': f'{i}{side}', 'bench': f'synthetic-{i}', 'cand_side': side}
             for i in range(3) for side in ('左', '右')]
    left = {p['id']: ['左'] * gate.VOTES for p in pairs}
    right = {p['id']: ['右'] * gate.VOTES for p in pairs}
    assert gate.tally(pairs, left)['status'] == 'fail'
    assert gate.tally(pairs, right)['status'] == 'fail'
    winners = {p['id']: [p['cand_side']] * gate.VOTES for p in pairs}
    assert gate.tally(pairs, winners)['status'] == 'pass'
    missing = pairs[-1]['id']
    winners.pop(missing)
    assert gate.tally(pairs, winners) == {'status': 'unverified', 'missing': [missing]}


def test_f7_rejects_bogus_supersedes_without_a_prior_receipt(isolated):
    with isolated(codex_imagegen=True, allow_gen='1'):
        ticket = preview()['generation']['ticket']['draft_id']
        before = store.load_session()
        with pytest.raises(engine.Reject):
            engine.turn({'outcome': dict(ticket=ticket, status='failed', evidence='host_observed', supersedes='o9')})
        assert store.load_session() == before


def test_f7_legacy_status_invalidates_replaced_confirmation_without_writing(isolated):
    with isolated(codex_imagegen=True, allow_gen='1'):
        ticket = preview()['generation']['ticket']['draft_id']
        outcome = dict(ticket=ticket, status='completed', evidence='host_observed')
        engine.turn({'outcome': {**outcome, 'artifacts': [{'label': 'synthetic original'}]}})
        engine.turn({'user': '确认'})
        before = store.load_session()
        before['receipts'].append({**before['receipts'][-1], 'id': 'o2', 'supersedes': 'o1',
                                   'artifacts': [{'label': 'synthetic replacement'}]})
        store.save_session(before)
        assert not engine.status()['confirmed']
        assert engine.status()['next']['do'] != 'deliver'
        assert store.load_session() == before


@pytest.mark.parametrize('harness', ['0', '1'])
def test_f5_refusal_after_a_separate_capability_question(harness, isolated):
    with isolated(harness=harness, codex_imagegen=True, allow_gen='1'):
        assert preview(harness)['generation']['issued']
        result = engine.turn({'user': '你能出图吗？先别出图。'})
        assert result['next']['do'] != 'generate_preview'


def test_f7_same_turn_confirmation_and_replacement_are_atomic(isolated):
    with isolated(codex_imagegen=True, allow_gen='1'):
        ticket = preview()['generation']['ticket']['draft_id']
        receipt = dict(ticket=ticket, status='completed', evidence='host_observed',
                       artifacts=[{'label': 'synthetic original'}])
        engine.turn({'outcome': receipt})
        before = store.load_session()
        corrected = {**receipt, 'supersedes': 'o1', 'artifacts': [{'label': 'synthetic new version'}]}
        with pytest.raises(engine.Reject):
            engine.turn({'user': '确认', 'outcome': corrected})
        assert store.load_session() == before
        engine.turn({'outcome': corrected})
        assert not store.load_session()['confirmed']
        assert engine.turn({'user': '确认'})['delivery']
        assert store.load_session()['confirmed']['image'] == 'o2'


@pytest.mark.parametrize('text,expected', [
    ('他说可以出图。我现在不用出图', False),
    ('他说可以出图. 我现在不用出图', False),
    ('他说，开始出图', None),
    ('他说，不用出图', None),
    ('你能出图吗？', None),
    ('你能出图吗？先不要出图', False),
])
def test_f5_report_scope(text, expected):
    assert phrases.generation_permission(text) is expected


@pytest.mark.parametrize('harness', ['0', '1'])
def test_f5_mcp_paused_session_cannot_issue_fresh_draft(harness, isolated):
    def turn(payload):
        response = mcp_server.call('hex_turn', {'payload': payload})
        assert response['ok'], response
        return response

    with isolated(harness=harness, codex_imagegen=True, allow_gen='1'):
        assert preview(harness)['generation']['issued']
        previous = store.load_session()['generation']
        turn({'user': '他说可以出图。我现在不用出图'})
        revised = draft_payload(harness == '1')
        revised['draft']['prompt'] += ', a very subtle rim highlight'
        if harness == '1':
            revised['draft']['selfcheck'].append({'id': 'k1', 'skip': '暂停出图是流程约束，提示词只写画面'})
        out = turn(revised)
        assert out.get('draft_id') != previous['draft_id']
        assert not out['generation']['issued']
        assert out['generation']['reason'] == 'user_not_authorized'
        assert store.load_session()['generation'] == previous


@pytest.mark.parametrize('value,asks', [
    ('见面会；2026/12/19；上海市静安区愚园路68号；敬请期待', False),
    ('见面会；2026年12月19日；上海市静安区愚园路68号；敬请期待', False),
    ('见面会；2026/12/19；地址待定；敬请期待', True),
    (None, True),
])
def test_n1_alternate_date_format_and_missing_copy(value, asks, isolated):
    with isolated(harness='1', no_gen='1'):
        engine.start('做带人的海报', ['open', 'see'])
        fields = [
            {'aspect': '主体', 'source': 'user', 'quote': '带人'},
            {'aspect': '用途', 'source': 'user', 'quote': '海报'},
        ]
        if value:
            fields.append({'aspect': '活动文案', 'source': 'hex', 'value': value, 'why': 'synthetic 活动项目任务书'})
        out = engine.turn({'brief': {'set': fields}})
        assert any(q['aspect'] == '画面文字' for q in out['next']['suggested_ask']) is asks


@pytest.mark.parametrize('first_pair,passes,raw', [
    ((True, True), True, '4/6'),
    ((False, False), False, '2/6'),
])
def test_f6_mixed_pairs_retain_original_majority(first_pair, passes, raw):
    assert gate.verdict({'stable': first_pair, 'flip-a': (True, False), 'flip-b': (False, True)}) == {
        'deliver': passes, 'votes': raw, 'flips': 2,
    }
