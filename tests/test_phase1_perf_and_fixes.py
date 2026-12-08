"""路线 B 阶段一。图片、会话与口味均为 synthetic。"""
import json
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
from PIL import Image

from hexagent import aesthetic, craft, dissect, engine, engine_advice, gate, performance, store, taste


@pytest.mark.parametrize('brief,medium', [
    ('纯排字海报', 'non_photo'), ('平面设计', 'non_photo'), ('水彩插画', 'non_photo'),
    ('人像摄影', 'photo'), ('汽车实拍', 'photo'),
])
def test_guide_uses_dissect_medium(brief, medium):
    result = craft.guide(brief, step='research')['visual_grammar']
    dis = dissect.dissect_brief({'brief': brief})
    assert dis['medium']['primary'] == medium
    assert ('focal_lengths' in result) == (medium == 'photo')
    assert result == craft.grammar(medium)
    if medium == 'non_photo':
        assert result == dis['visual_grammar']


def test_board_uses_filtered_ranked_hits(home, monkeypatch):
    folder = home / 'library' / 'poster'
    folder.mkdir(parents=True)
    for i in range(8):
        Image.new('RGB', (50, 80), (30 * i, 70, 20)).save(folder / f'poster{i}.png')
    scan = Mock(wraps=dissect.scan_library)
    render = Mock(wraps=dissect.visual.build_reference_board)
    monkeypatch.setattr(dissect, 'scan_library', scan)
    monkeypatch.setattr(dissect.visual, 'build_reference_board', render)
    s = {'brief': 'poster'}
    first = dissect.dissect_brief(s, exclude=['poster7'])
    assert scan.call_count == 1
    hits = first['local_library_hits']
    assert len(hits) == 6 and all(h['name'] != 'poster7.png' for h in hits)
    assert [x['path'] for x in render.call_args.args[0]] == [h['path'] for h in hits[:4]]
    path = Path(first['anchor_board'])
    original = path.read_bytes()
    assert dissect.dissect_brief(s, exclude=['poster7'])['anchor_board'] == str(path)
    assert render.call_count == 1
    second = dissect.dissect_brief(s, exclude=[hits[0]['name']])
    assert second['anchor_board'] != str(path) and path.read_bytes() == original
    assert [x['path'] for x in render.call_args.args[0]] == [h['path'] for h in second['local_library_hits'][:4]]


def test_status_reads_one_validated_snapshot(monkeypatch):
    sid = engine.start('synthetic 海报')['session']
    session = store.load_session(sid)
    ids = ['a', 'b', 'c', 'missing', None, [], 'a']
    session['learned'] = [{'id': x} for x in ids]
    store.save_session(session)
    active = {'id': 'a', 'kind': 'prefer', 'status': 'active', 'text': 'synthetic', 'evidence': []}
    data = {'entries': [active, dict(active, id='b', evidence=[{'how': 'picked', 'at': '', 'strength': 0.3}]),
                        dict(active, id='c', status='retracted'), dict(active, status='retracted')]}
    taste.save(data)
    expected = [taste.effective_status(entry) if (entry := taste.find(data, key)) else 'purged_or_missing' for key in ids]
    load = Mock(wraps=taste.load)
    monkeypatch.setattr(taste, 'load', load)
    assert [item['current_status'] for item in engine.status(sid)['learned']] == expected
    load.assert_called_once_with()
    taste.path().write_text('{broken', encoding='utf-8')
    with pytest.raises(engine.Reject, match='口味库'):
        engine.status(sid)


def test_gate_renders_once_and_rechecks_both_content_identities(tmp_path, monkeypatch):
    paths = [str(tmp_path / f'{i}.png') for i in range(4)]
    colors = ['red', 'blue', 'green', 'yellow']
    for p, color in zip(paths, colors):
        Image.new('RGB', (20, 30), color).save(p)
    monkeypatch.setattr(aesthetic, 'against', lambda s: paths[1:])
    monkeypatch.setattr(aesthetic, 'current_image', lambda s: paths[0])
    session = {'id': 'synthetic'}
    with performance.capture() as spans:
        order = aesthetic.gate_order(session)
    assert sum(r['span'] == 'gate.normalize' for r in spans) == 4
    assert sum(r['span'] == 'gate.write' for r in spans) == 6
    pairs = order['_pairs']
    assert [p['id'][-3:] for p in pairs] == ['b1L', 'b1R', 'b2L', 'b2R', 'b3L', 'b3R']
    for p in pairs:
        with Image.open(p['image']) as board:
            left = board.getpixel((gate.GAP + 8, gate.TOP + 8))
            right = board.getpixel((board.width - gate.GAP - 8, gate.TOP + 8))
            assert (left[0] > 240 and left[1] < 10) == (p['cand_side'] == '左')
            assert (right[0] > 240 and right[1] < 10) == (p['cand_side'] == '右')
    monkeypatch.setattr(gate, '_compose', lambda *a: pytest.fail('收票时重写拼图'))
    picks = {p['id']: [p['cand_side']] * gate.VOTES for p in pairs}
    errs, result = aesthetic.check_gate(picks, session)
    assert not errs and (result['status'], result['votes']) == ('pass', '6/6')
    for i in (0, 2):
        Image.new('RGB', (20, 30), 'white').save(paths[i])
        assert aesthetic.check_gate(picks, session)[0]
        Image.new('RGB', (20, 30), colors[i]).save(paths[i])
    Path(paths[0]).write_bytes(b'synthetic unreadable image')
    assert aesthetic.check_gate({}, session)[1]['status'] == 'unverified'
    monkeypatch.setitem(sys.modules, 'PIL', None)
    assert 'PIL' in aesthetic.check_gate({}, session)[1]['why']


@pytest.mark.parametrize('query,expected', [
    ('俯拍特写 台阶坐姿', [['high-angle', 'bird-eye-view', 'top-down-rear', 'close-up'], [2, 3, 13], ['P001', 'P002', 'P003', 'P004']]),
    ('LOW—ANGLE worm eye', [['low-angle', 'worm-eye-view', 'rear-low-angle', 'rear-low-tracking'], [], []]),
    ('top down 仰拍', [['bird-eye-view', 'top-down-rear', 'low-angle', 'high-angle'], [13, 14, 5], []]),
    ('数据库迁移字段索引', [[], [], []]),
])
def test_pose_query_preserves_baseline_ranking(query, expected):
    for _ in range(2):
        result = craft.lookup_pose_angles(query)
        assert [[r['id'] for r in result[k]] for k in ('angles', 'recipes', 'poses')] == expected


def test_lean_opening_matches_full_projection(monkeypatch):
    monkeypatch.setenv('HEX_LOOP', '1')
    monkeypatch.setenv('HEX_HARNESS', '1')
    monkeypatch.setenv('HEX_LEAN', '0')
    sid = engine.start('有张力的时尚人像摄影')['session']
    session = store.load_session(sid)
    session['host_read'] = True
    expected = engine_advice._compact_report(engine_advice._report(session))
    assert expected['order']['step'] == 'ask_first'
    monkeypatch.setenv('HEX_LEAN', '1')
    monkeypatch.setattr(craft, 'guide', lambda *a, **kw: pytest.fail('开场构造了会被裁掉的 craft'))
    report = engine_advice._report(session)
    assert report == expected
    assert len(json.dumps(report, ensure_ascii=False)) <= 3450


def test_intent_ignores_explanations_but_checks_authority():
    quote = {'text': '就这样'}
    core = {'reply': 'confirm', 'quote': '就这样'}
    assert engine._parse_intent(dict(core, why='synthetic', reason='', note=''), quote) == (core, [])
    for invalid in ({'why': '确认'}, dict(core, quote='确认'), dict(core, reply='ok'), dict(core, execute=True)):
        assert engine._parse_intent(invalid, quote)[1]


def test_old_replay_accepts_only_the_known_additive_message():
    from tools import replay

    live = engine.start('synthetic 海报')
    note = live['next']['aesthetic_baseline']
    original = {'next': {'do': 'understand'}}
    newer = {'next': dict(original['next'], aesthetic_baseline=note)}
    for version, output, recorded, equal in (
        (8, newer, original, True),
        (9, newer, original, False),
        (8, {'next': dict(newer['next'], aesthetic_baseline='changed')}, original, False),
        (8, {'next': dict(newer['next'], do='generate')}, original, False),
        (8, original, newer, False),
    ):
        actual, expected = replay.comparison_views(output, recorded, version)
        assert (actual == expected) is equal
