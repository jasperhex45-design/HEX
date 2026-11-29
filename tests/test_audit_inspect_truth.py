"""Synthetic audit regressions for observation truth and the per-round repair budget."""
import copy

import pytest

from conftest import ok, rejected
from hexagent import engine, harness, lessons, store
from test_a9_dev6_loop import _draft, codex_home  # noqa: F401
from test_a9_dev9_harness import SC, checks, image_done, poster


ITEMS = [{'id': f'i-{i}', 'check': f'结构检查{i}'} for i in range(5)]


def observations():
    checks = [
        {'id': f'i-{i}', 'observed_status': 'fail', 'note': f'第{i}处边缘出现重复结构',
         'effect': f'第{i}处轮廓无法辨认', 'fix': f'移除第{i}处重复边缘', 'fix_selected': i < 3}
        for i in range(4)
    ]
    checks.append({'id': 'i-4', 'observed_status': 'unknown', 'note': '右手被前景物体完全挡住，无法判断握法',
                   'fix_selected': False})
    return {'checks': checks, 'verdict': 'redo'}


def test_all_failures_and_unknown_survive_three_selected_repairs():
    payload = observations()
    before = copy.deepcopy(payload)
    errs, result = harness.check_inspect(payload, ITEMS, can_redo=True)
    assert not errs, errs
    assert result['failed'] == ['i-0', 'i-1', 'i-2', 'i-3']
    assert result['unknown'] == ['i-4']
    assert result['selected_fixes'] == ['i-0', 'i-1', 'i-2']
    assert result['deferred'] == ['i-3', 'i-4']
    assert len(result['problems']) == 4
    assert len(result['repair_problems']) == 3
    assert result['checks'][-1]['ok'] is None
    assert payload == before


def test_old_ok_input_preserves_all_failures_and_selects_three_by_default():
    payload = observations()
    payload['checks'] = [dict(id=c['id'], ok=False, note=c['note'], effect=c['effect'], fix=c['fix'])
                         for c in payload['checks'][:4]]
    errs, result = harness.check_inspect(payload, ITEMS[:4], can_redo=True)
    assert not errs, errs
    assert result['failed'] == ['i-0', 'i-1', 'i-2', 'i-3']
    assert result['selected_fixes'] == ['i-0', 'i-1', 'i-2']
    assert all(c['observed_status'] == 'fail' and c['ok'] is False for c in result['checks'])


def test_repair_budget_rejects_selection_without_rewriting_observations():
    payload = observations()
    payload['checks'][3]['fix_selected'] = True
    errs, _ = harness.check_inspect(payload, ITEMS, can_redo=True)
    assert errs and any('fix_selected' in e and '3' in e for e in errs)


def test_structural_unknown_is_recorded_and_blocks_show_while_redo_is_available():
    item = [{'id': 'p-hand', 'check': '手部比例'}]
    payload = {'checks': [{'id': 'p-hand', 'status': 'cannot_judge', 'note': '手被袖口完全挡住，无法比较手掌和脸'}],
               'verdict': 'show'}
    errs, _ = harness.check_inspect(payload, item, can_redo=True)
    assert errs and any('verdict' in e for e in errs)
    errs, result = harness.check_inspect(payload, item, can_redo=False)
    assert not errs, errs
    assert result['unknown'] == ['p-hand'] and not result['failed']
    assert result['checks'][0]['observed_status'] == 'unknown'
    assert result['blocking_unknown'] == ['p-hand']
    assert not result['kept']


@pytest.mark.parametrize('row', [
    {'id': 'i-0', 'observed_status': 'pass', 'ok': False, 'note': '边缘连续，没有重复结构'},
    {'id': 'i-0', 'observed_status': 'unknown', 'status': 'pass', 'note': '主体被遮挡，无法判断'},
])
def test_conflicting_truth_fields_are_rejected(row):
    errs, _ = harness.check_inspect({'checks': [row], 'verdict': 'show'}, ITEMS[:1])
    assert errs and any('冲突' in e for e in errs)


def test_new_pass_requires_observation_evidence():
    errs, _ = harness.check_inspect({'checks': [{'id': 'i-0', 'observed_status': 'pass'}], 'verdict': 'show'}, ITEMS[:1])
    assert errs and any('note' in e for e in errs)


def test_legacy_pass_is_readable_without_inventing_evidence():
    errs, result = harness.check_inspect({'checks': [{'id': 'i-0', 'ok': True}], 'verdict': 'show'}, ITEMS[:1])
    assert not errs
    assert result['checks'][0]['observed_status'] == 'pass'
    assert 'note' not in result['checks'][0]


def test_unselected_failure_remains_visible_to_stuck_detection():
    _, result = harness.check_inspect(observations(), ITEMS, can_redo=True)
    previous = {'hash': 'old-image', **result}
    assert harness.stuck({'inspects': [previous]}, ['i-3'], 'new-image') == ['i-3']


def test_unknown_record_round_trips_without_becoming_false():
    errs, result = harness.check_inspect(observations(), ITEMS, can_redo=True)
    assert not errs
    errs, second = harness.check_inspect({'checks': result['checks'], 'verdict': 'redo'}, ITEMS, can_redo=True)
    assert not errs, errs
    assert second['unknown'] == ['i-4'] and second['checks'][-1]['ok'] is None


def test_repeated_structural_unknown_remains_visible_to_stuck_detection():
    assert harness.stuck({'inspects': [{'hash': 'old', 'failed': [], 'blocking_unknown': ['p-hand']}]}, ['p-hand'], 'new') == ['p-hand']


def test_legacy_observation_projection_preserves_false_and_unknown():
    old = {'checks': [{'id': 'i-flaw', 'ok': False, 'check': '结构', 'note': '轮廓重复'}],
           'unsure': [{'id': 'p-hand', 'check': '手部比例', 'note': '手掌遮挡'}]}
    before = copy.deepcopy(old)
    assert harness.inspect_observation(old) == {'observation': 'fail', 'blocking_unknown': ['p-hand']}
    assert old == before


def ready_image(monkeypatch):
    monkeypatch.setenv('HEX_HARNESS', '1')
    monkeypatch.setenv('HEX_ALLOW_GEN', '1')
    poster(preview=True)
    image_done(ok({'draft': _draft(selfcheck=SC)}))


def set_id(rows, cid, **payload):
    for i, row in enumerate(rows):
        if row['id'] == cid:
            rows[i] = {'id': cid, **payload}
            return rows
    raise AssertionError(cid)


def image_observations():
    rows = checks()
    fails = {
        'i-req': '右侧用户要求的标记缺失',
        'i-flaw': '左侧结构出现重复边缘',
        'i-text': '空白区出现虚构日期',
        'p-head': '全身约3头身，头和肩宽不协调',
    }
    for row in rows:
        if row['id'] in fails:
            row.update(ok=False, note=fails[row['id']], effect='主体信息无法准确辨认', fix='按参考重建该处结构',
                       fix_selected=row['id'] != 'p-head')
    set_id(rows, 'p-hand', observed_status='unknown', note='右手被前景完全挡住，无法比较手掌与脸', fix_selected=False)
    return rows


def test_engine_persists_full_truth_and_schedules_selected_repairs(codex_home, monkeypatch):
    ready_image(monkeypatch)
    out = ok({'inspect': {'checks': image_observations(), 'verdict': 'redo'}})
    result = store.load_session()['inspects'][-1]
    assert result['failed'] == ['i-req', 'i-flaw', 'i-text', 'p-head']
    assert result['unknown'] == ['p-hand']
    assert result['selected_fixes'] == ['i-req', 'i-flaw', 'i-text']
    assert len(out['order']['problems']) == 3
    assert len(out['inspect']['problems']) == 4
    assert result['declared_by'] == 'host' and result['verified_by_hex'] is False
    assert out['inspect']['observation'] == 'fail'
    assert engine.status()['order']['problems'] == out['order']['problems']


def test_structural_unknown_can_be_shown_after_budget_but_cannot_confirm_or_teach(codex_home, monkeypatch):
    ready_image(monkeypatch)
    monkeypatch.setattr(store, 'limit', lambda key, default=None: 0 if key == 'max_auto_redo' else default)
    rows = checks()
    set_id(rows, 'p-hand', observed_status='unknown', note='袖口完全遮挡手掌，无法比较手与脸')
    out = ok({'inspect': {'checks': rows, 'verdict': 'show'}})
    assert out['inspect']['show_image'] and out['inspect']['observation'] == 'unknown'
    assert '手' in out['user_text'] and ('判' in out['user_text'] or '拿不准' in out['user_text'])
    out = ok({'user': '确认'})
    assert not store.load_session()['confirmed'] and not out.get('delivery')
    assert lessons.load()['runs'] == {}


def test_same_receipt_observation_cannot_be_replaced_with_pass(codex_home, monkeypatch):
    ready_image(monkeypatch)
    ok({'inspect': {'checks': checks('i-flaw', '左侧出现重复的轮廓'), 'verdict': 'redo'}})
    before = store.load_session()['inspects']
    assert '结论不改' in rejected({'inspect': {'checks': checks(), 'verdict': 'show'}})
    assert store.load_session()['inspects'] == before


def test_legacy_inspect_is_read_without_rewriting_the_session(codex_home, monkeypatch):
    ready_image(monkeypatch)
    ok({'inspect': {'checks': checks(), 'verdict': 'show'}})
    session = store.load_session()
    row = session['inspects'][-1]
    for field in ('unknown', 'selected_fixes', 'deferred', 'blocking_unknown', 'repair_problems', 'observation'):
        row.pop(field, None)
    for check in row['checks']:
        for field in ('observed_status', 'fix_selected'):
            check.pop(field, None)
    store.save_session(session)
    path = store.home() / 'sessions' / f"{session['id']}.json"
    before = path.read_bytes()
    assert engine.status()['ok']
    assert path.read_bytes() == before
    assert ok({'user': '确认'})['delivery']


def test_same_image_supersedes_preserves_failure_and_changed_bytes_get_new_observation(codex_home, home, monkeypatch):
    from PIL import Image

    ready_image(monkeypatch)
    image = home / 'synthetic.png'
    Image.new('RGB', (16, 24), 'red').save(image)

    def replacement():
        session = store.load_session()
        return ok({'outcome': {'ticket': session['generation']['draft_id'], 'status': 'completed',
                               'evidence': 'operator_log', 'supersedes': session['receipts'][-1]['id'],
                               'artifacts': [{'label': 'synthetic color block', 'path': str(image)}]}})

    replacement()
    ok({'inspect': {'checks': checks('i-flaw', '左侧轮廓出现重复边缘'), 'verdict': 'redo'}})
    first = copy.deepcopy(store.load_session()['inspects'][-1])
    replacement()
    assert '结论不改' in rejected({'inspect': {'checks': checks(), 'verdict': 'show'}})
    assert store.load_session()['inspects'] == [first]
    Image.new('RGB', (16, 24), 'blue').save(image)
    replacement()
    out = ok({'inspect': {'checks': checks(), 'verdict': 'show'}})
    assert out['inspect']['observation'] == 'pass'
    inspects = store.load_session()['inspects']
    assert inspects[0] == first and inspects[0]['image_sha'] != inspects[1]['image_sha']


def test_interrupted_inspect_save_can_retry_without_partial_observations(codex_home, monkeypatch):
    ready_image(monkeypatch)
    session = store.load_session()
    path = store.home() / 'sessions' / f"{session['id']}.json"
    before = path.read_bytes()
    payload = {'inspect': {'checks': image_observations(), 'verdict': 'redo'}}

    def interrupted(_session):
        raise OSError('synthetic interruption before session replacement')

    with monkeypatch.context() as context:
        context.setattr(store, 'save_session', interrupted)
        with pytest.raises(OSError, match='synthetic interruption'):
            engine.turn(payload)
    assert path.read_bytes() == before
    assert not (store.home() / '.lock').exists()
    assert ok(payload)['inspect']['failed'] == ['i-req', 'i-flaw', 'i-text', 'p-head']
    assert len(store.load_session()['inspects']) == 1


def test_user_acceptance_of_known_failure_does_not_teach_success(codex_home, monkeypatch):
    ready_image(monkeypatch)
    monkeypatch.setattr(store, 'limit', lambda key, default=None: 0 if key == 'max_auto_redo' else default)
    ok({'inspect': {'checks': checks('i-flaw', '左侧出现重复的轮廓'), 'verdict': 'show'}})
    assert ok({'user': '确认'})['delivery']
    assert store.load_session()['confirmed']['observation'] == 'fail'
    assert store.load_session()['inspects'][-1]['failed'] == ['i-flaw']
    assert lessons.load()['runs'] == {} and lessons.load()['lessons'] == []


def test_unknown_can_receive_append_only_observation_without_changing_image(codex_home, monkeypatch):
    ready_image(monkeypatch)
    rows = checks()
    set_id(rows, 'p-hand', observed_status='unknown', note='袖口遮挡了手掌，暂时无法比较手和脸')
    ok({'inspect': {'checks': rows, 'verdict': 'redo'}})
    previous = copy.deepcopy(store.load_session()['inspects'][-1])
    assert '新增观察' in rejected({'inspect': {'checks': rows, 'verdict': 'redo'}})
    set_id(rows, 'p-hand', observed_status='pass', note='放大原图后看清手掌约0.9脸长，五指沿袖边分开')
    out = ok({'inspect': {'checks': rows, 'verdict': 'show'}})
    inspects = store.load_session()['inspects']
    assert len(inspects) == 2 and inspects[0] == previous
    assert inspects[1]['supplements'] == 0 and out['inspect']['supplements'] == 0
    assert out['inspect']['observation'] == 'pass' and out['inspect']['show_image']
    assert ok({'user': '确认'})['delivery']


def test_unknown_supplement_preserves_existing_fail_and_pass(codex_home, monkeypatch):
    ready_image(monkeypatch)
    rows = checks('i-flaw', '左侧出现重复的轮廓')
    set_id(rows, 'p-hand', observed_status='unknown', note='袖口遮挡手掌，无法比较手与脸')
    ok({'inspect': {'checks': rows, 'verdict': 'redo'}})
    set_id(rows, 'p-hand', observed_status='pass', note='放大后看到手掌约0.9脸长，五指可分别辨认')
    changed_failure = copy.deepcopy(rows)
    changed_failure[1] = {'id': 'i-flaw', 'ok': True, 'note': '边缘完整，没有重复结构'}
    assert '已有' in rejected({'inspect': {'checks': changed_failure, 'verdict': 'show'}})
    changed_pass = copy.deepcopy(rows)
    changed_pass[0] = {'id': 'i-req', 'observed_status': 'unknown', 'note': '现在觉得用户要求仍无法判断'}
    assert '已有' in rejected({'inspect': {'checks': changed_pass, 'verdict': 'redo'}})
    out = ok({'inspect': {'checks': rows, 'verdict': 'redo'}})
    assert out['inspect']['failed'] == ['i-flaw'] and out['inspect']['unknown'] == []


def test_legacy_unsure_record_accepts_new_observation_without_reset():
    previous = {'checks': [{'id': 'i-req', 'ok': True}],
                'unsure': [{'id': 'p-hand', 'check': '手部比例', 'note': '手掌被袖口遮挡'}]}
    before = copy.deepcopy(previous)
    result = {'checks': [{'id': 'i-req', 'observed_status': 'pass'},
                         {'id': 'p-hand', 'observed_status': 'pass', 'note': '放大后手掌约0.9脸长，五指可辨'}]}
    assert not harness.check_inspect_supplement([previous], result)
    assert previous == before


@pytest.mark.parametrize('won', [True, False])
def test_unknown_supplement_preserves_decided_gate_without_recount(codex_home, home, monkeypatch, won):
    from PIL import Image

    ready_image(monkeypatch)
    image = home / 'synthetic.png'
    Image.new('RGB', (16, 24), 'blue').save(image)
    folder = home / 'approved' / '海报'
    folder.mkdir(parents=True)
    Image.new('RGB', (16, 24), 'red').save(folder / 'synthetic-benchmark.png')
    monkeypatch.setenv('HEX_AESTHETIC', '1')
    session = store.load_session()
    out = ok({'outcome': {'ticket': session['generation']['draft_id'], 'status': 'completed', 'evidence': 'operator_log',
                          'supersedes': session['receipts'][-1]['id'], 'artifacts': [{'label': 'synthetic', 'path': str(image)}]}})
    votes = {pair['id']: ['左' if pair['id'].endswith('L') == won else '右'] * 3 for pair in out['order']['gate']['pairs']}
    rows = checks()
    set_id(rows, 'p-hand', observed_status='unknown', note='袖口遮挡了手掌，无法比较手与脸')
    expected = 'pass' if won else 'fail'
    assert ok({'inspect': {'checks': rows, 'verdict': 'redo', 'gate': votes}})['inspect']['gate']['status'] == expected
    before = store.load_session()['inspects']
    set_id(rows, 'p-hand', observed_status='pass', note='放大后手掌约0.9脸长，五指沿袖边可辨')
    def recounted(*_args):
        raise AssertionError('Supplement must reuse the original gate without recounting')

    from hexagent import aesthetic
    monkeypatch.setattr(aesthetic, 'check_gate', recounted)
    out = ok({'inspect': {'checks': rows, 'verdict': 'show', 'gate': {'invented-new-votes': ['左'] * 3}}})
    after = store.load_session()['inspects']
    assert after[0] == before[0] and after[1]['gate'] == before[0]['gate']
    assert out['inspect']['gate']['status'] == expected
    assert out['inspect']['show_image'] is won
    assert bool(ok({'user': '确认'}).get('delivery')) is won
