"""Synthetic 离线诊断。home 由 conftest 基于 pytest tmp_path 提供。"""
import json

import pytest

from hexagent import __version__, cli, evolve


def put(home, name, data):
    path = home / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return path


def snapshot(root):
    return {p.relative_to(root): (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
            for p in [root, *root.rglob('*')]}


def test_empty_and_missing_home(home):
    for exists in (False, True):
        if exists:
            home.mkdir()
        report = evolve.analyze()
        assert report['ok'] and report['version'] == __version__
        assert report['hex_home'] == str(home)
        assert not any(report['scanned'].values())
        assert not any(report['workflow_health'].values())
        assert not any(report['memory_hygiene'].values())
        assert not any(report[k] for k in ('proposals', 'rejection_hotspots', 'model_diagnostics'))
        assert '本次扫描未发现' in evolve.render_markdown(report)
        assert home.exists() == exists
        if exists:
            assert list(home.iterdir()) == []


@pytest.fixture
def synthetic(home):
    flow = {'model': 'generic', 'intent_seq': 5, 'draft_id': 'd1',
            'taste_skip': [{'taste': 't1', 'why': '这次不用'}] * 2,
            'selfcheck': [], 'decisions': [{'landed': False}] * 2}
    put(home, 'sessions/01.json', {'id': 's1', 'harness': 1, 'drafts': [
        flow, {**flow, 'draft_id': 'd2', 'selfcheck': ['checked'], 'decisions': [], 'taste_ids': ['t2']}],
        'route': {'external_platform': 'FLOW', 'model': 'generic', 'seq': 2},
        'refs': [{'seen': 'page_text'}], 'confirmed': {'draft': 1},
        'reviews': [{'basis': 'untracked', 'seq': 7, 'verdict': 'partial'}],
        'revisions': [{'image_seq': 6.5, 'seq': 8}]})
    put(home, 'sessions/02.json', {'id': 's2', 'drafts': [{'model': 'flux', 'selfcheck': []}],
        'active_recipe': {'id': 'a'}, 'refs': [{'seen': 'page_text'}, {'seen': 'image'}],
        'inspects': [{'verdict': 'show'}], 'reviews': [{'verdict': 'pass'}]})
    put(home, 'sessions/03.json', {'drafts': [{'model': 'flux'}], 'recipe_snapshots': [{}],
        'composition_prep': {'status': 'host_skipped_composer'}})
    put(home, 'sessions/04.json', {'refs': [], 'composition_prep': {'status': 'host_skipped_composer'}})
    put(home, 'sessions/05.json', {}).write_bytes(b'{')
    put(home, 'rejected/01.json', [
        {'errors': ['brief.set[3].quote：需逐字引用', 'brief.set[2].quote：未找到']},
        {'errors': ['brief.set[1].quote: 引用不符', 'draft.body：为空']},
    ])
    put(home, 'rejected/02.json', []).write_bytes(b'\xff')
    put(home, 'taste.json', {'entries': [
        {'id': 't1', 'text': '硬光', 'status': 'active', 'tags': []},
        {'id': 't2', 'text': '侧光', 'status': 'active', 'tags': ['人像']},
        {'id': 't3', 'status': 'active', 'tags': [], 'evidence': [{'how': 'picked'}]},
        {'id': 't4', 'status': 'retracted', 'tags': []}]})
    put(home, 'lessons.json', {'lessons': [
        {'status': 'proven', 'models': ['generic'], 'cause': 'prompt_drop', 'sessions': ['s1']},
        {'status': 'active'}, {'status': 'declined'}],
        'slips': {'draft': {'n': 9, 'last': '遗漏'}, 'brief': {'n': 2, 'last': '引用'}},
        'gaps': [{'cause': 'retrieval_miss', 'sessions': ['s2']}]})
    put(home, 'discovery.json', {'cards': [{}]})
    put(home, 'styles.json', {'cards': [{}, {}]})
    return home


def test_synthetic_diagnostics_and_read_only(synthetic):
    before = snapshot(synthetic)
    r = evolve.analyze(hex_home=str(synthetic))
    assert snapshot(synthetic) == before
    assert r['scanned'] == dict(sessions=4, rejected_events=2, corrupt_files=2)
    assert r['workflow_health'] == dict(total_sessions=4, with_draft=3, confirmed=1, with_inspect=1,
        with_review=2, skipped_composer_sessions=2, skipped_composer_ratio=2/3,
        text_only_ref_sessions=1, unlanded_decision_drafts=1, empty_selfcheck_drafts=1)
    assert r['rejection_hotspots'] == [
        dict(section='brief', pattern='brief.set[].quote', count=2, example='brief.set[3].quote：需逐字引用'),
        dict(section='draft', pattern='draft.body', count=1, example='draft.body：为空')]
    assert r['model_diagnostics'] == {
        'flow': dict(drafts=2, confirmed=1, revisions=1, reviews_fail_or_partial=1,
                     top_causes=[dict(cause='prompt_drop', count=1)]),
        'flux': dict(drafts=2, confirmed=0, revisions=0, reviews_fail_or_partial=0,
                     top_causes=[dict(cause='retrieval_miss', count=1)])}
    assert r['memory_hygiene'] == dict(active_tastes=2, global_untagged_tastes=[dict(id='t1', text='硬光')],
        frequently_skipped_tastes=[dict(id='t1', text='硬光', count=2)], unused_tastes=1,
        lessons_total=3, lessons_active=2, lessons_proven=1,
        top_slips=[dict(section='draft', count=9, example='遗漏'), dict(section='brief', count=2, example='引用')],
        discovery_cards=1, styles_cards=2)
    assert [(p['priority'], p['area']) for p in r['proposals']] == [
        ('P0', 'storage'), ('P0', 'unlanded_decision_drafts'), ('P0', 'empty_selfcheck_drafts'),
        ('P1', 'skipped_composer_sessions'), ('P1', 'text_only_ref_sessions'), ('P1', 'rejections'), ('P2', 'taste')]
    assert all(p['title'] and p['action'] and p['evidence'] for p in r['proposals'])
    assert '66.7%' in evolve.render_markdown(r)


def test_recent_window_and_rank_limits(synthetic):
    put(synthetic, 'rejected/03.json', [{'errors': [f'draft.key{i}：细节']} for i in range(12)])
    put(synthetic, 'lessons.json', {'slips': {str(i): {'n': i} for i in range(9)}})
    r = evolve.analyze(recent=2)
    assert r['scanned'] == dict(sessions=1, rejected_events=14, corrupt_files=2)
    assert not r['workflow_health']['with_draft']
    assert len(r['rejection_hotspots']) == 8 and r['rejection_hotspots'][0]['count'] == 2
    assert [s['count'] for s in r['memory_hygiene']['top_slips']] == [8, 7, 6, 5, 4]
    assert evolve.analyze(recent=0)['scanned']['sessions'] == 0


@pytest.mark.parametrize('name', ['lessons', 'taste', 'discovery', 'styles'])
def test_corrupt_bank_is_counted_once(home, name):
    put(home, f'{name}.json', [])
    r = evolve.analyze()
    assert r['scanned']['corrupt_files'] == 1
    assert not any(r['memory_hygiene'].values())


def test_wrong_collection_shapes_do_not_hide_healthy_files(home):
    put(home, 'sessions/bad.json', {'route': 'FLOW'})
    put(home, 'sessions/good.json', {'id': 's'})
    put(home, 'lessons.json', {'slips': [1]})
    assert evolve.analyze()['scanned'] == dict(sessions=1, rejected_events=0, corrupt_files=2)


def test_confirm_and_review_bind_to_their_own_draft(home):
    put(home, 'sessions/mixed.json', {'id': 's', 'drafts': [
        {'model': 'flux', 'hash': 'hash1', 'intent_seq': 1},
        {'model': 'generic', 'backend': {'name': 'FLOW'}, 'draft_id': 'd2', 'intent_seq': 4}],
        'confirmed': {'draft_id': 'd2'}, 'receipts': [{'id': 'o1', 'ticket_hash': 'hash1',
                                                       'backend': {'name': 'ComfyUI', 'model': 'unknown'}}],
        'reviews': [{'seq': 5, 'verdict': 'fail', 'receipt': 'o1'}],
        'revisions': [{'seq': 6, 'image_seq': 2}]})
    stats = evolve.analyze()['model_diagnostics']
    assert stats['flux'] == dict(drafts=1, confirmed=0, revisions=1, reviews_fail_or_partial=1, top_causes=[])
    assert stats['flow'] == dict(drafts=1, confirmed=1, revisions=0, reviews_fail_or_partial=0, top_causes=[])


def test_untracked_review_cannot_inherit_future_route(home):
    put(home, 'sessions/01.json', {'route': {'external_platform': 'FLOW', 'seq': 7},
        'reviews': [{'seq': 2, 'verdict': 'fail', 'basis': 'untracked'}]})
    assert set(evolve.analyze()['model_diagnostics']) == {'unknown'}


def test_ambiguous_generic_lesson_has_no_attribution(home):
    put(home, 'sessions/01.json', {'id': 's', 'drafts': [
        {'model': 'generic', 'backend': {'name': name}} for name in ('FLOW', 'Other')]})
    put(home, 'lessons.json', {'lessons': [{'models': ['generic'], 'sessions': ['s'], 'cause': 'prompt_drop'}]})
    assert all(not stats['top_causes'] for stats in evolve.analyze()['model_diagnostics'].values())


@pytest.mark.parametrize('markdown', [True, False])
def test_cli_is_utf8_and_read_only(synthetic, tmp_path, monkeypatch, capsysbinary, markdown):
    monkeypatch.setenv('HEX_HOME', str(tmp_path / 'other'))
    monkeypatch.setenv('HEX_TRANSCRIPT', str(synthetic / 'transcript.jsonl'))
    before = snapshot(synthetic)
    args = ['evolve', '--hex-home', str(synthetic), '--recent', '2']
    assert cli.main(args + (['--markdown'] if markdown else [])) == 0
    raw = capsysbinary.readouterr().out.decode('utf-8')
    report = evolve.analyze(hex_home=str(synthetic), recent=2)
    if markdown:
        assert raw == evolve.render_markdown(report) + '\n'
    else:
        assert json.loads(raw) == report
    assert before == snapshot(synthetic)
