"""Synthetic visual protocol and feedback tests. Solid colors carry no design judgment."""
from pathlib import Path

import pytest

from conftest import ok, rejected
from hexagent import engine, mcp_server, store
from test_a9_dev6_loop import codex_home  # noqa: F401
from test_boxopt_aesthetic import on  # noqa: F401
from test_dev17_gate import checks, img, to_inspect


def inspect_payload(**changes):
    return {'inspect': {'checks': checks(), 'verdict': 'show', **changes}}


def test_visual_review_binds_candidate_and_reference_through_mcp(home, codex_home, preview_enabled):
    order = to_inspect(home)['order']['visual_review']
    reference = order['references'][0]
    assert Path(order['image']).is_file()
    visual = {'image_sha': order['image_sha'], 'ref': reference['id'],
              'whole': 'synthetic whole observation',
              'detail': 'synthetic center detail',
              'decision': 'synthetic decision based on the reference'}
    assert 'inspect.visual_review' in rejected(inspect_payload(visual_review={**visual, 'image_sha': 'old'}))
    assert 'inspect.visual_review' in rejected(inspect_payload(visual_review={**visual, 'ref': 'absent'}))
    out = mcp_server.call('hex_turn', {'payload': inspect_payload(visual_review=visual)})
    assert out['inspect']['visual_review'] == {**visual, 'reference': reference['src'],
                                              'status': 'host_declared', 'verified_by_hex': False,
                                              'receipt': order['receipt']}
    assert not engine.status()['confirmed']
    assert ok({'user': '确认'})['delivery']


@pytest.mark.parametrize('remove', [False, True])
def test_existing_inspect_cannot_confirm_replaced_or_deleted_image(home, codex_home, remove, preview_enabled):
    order = to_inspect(home)['order']['visual_review']
    assert ok(inspect_payload())['inspect']['visual_review'] == {'status': 'unreviewed'}
    image = Path(order['image'])
    if remove:
        image.unlink()
    else:
        img(image, 'white')
    assert engine.status()['next']['do'] == 'record_outcome'
    out = ok({'user': '确认'})
    assert not out.get('delivery') and not engine.status()['confirmed']
    assert '新 outcome' in rejected(inspect_payload())

    s = store.load_session()
    replacement = img(image, 'gray')
    out = ok({'outcome': {'ticket': s['generation']['draft_id'], 'supersedes': order['receipt'],
                          'status': 'completed', 'evidence': 'host_observed',
                          'artifacts': [{'label': 'synthetic replacement', 'path': replacement}]}})
    assert out['order']['step'] == 'inspect'
    ok(inspect_payload())
    assert ok({'user': '确认'})['delivery']


@pytest.mark.parametrize('inspected', [False, True])
def test_owner_rejection_of_current_ticket_requires_revision(home, codex_home, inspected, preview_enabled):
    order = to_inspect(home)['order']['visual_review']
    if inspected:
        ok(inspect_payload())
    quote = '这张图不够大胆'  # Synthetic paraphrase of TASK.md, not a transcript.
    reply = ok({'user': quote, 'intent': {'reply': 'confirm', 'quote': quote},
                'review': {'receipt': order['receipt'], 'reviewer': 'owner', 'verdict': 'fail', 'quote': quote}})
    assert reply['user_reply_is'] == 'revise' and reply['order']['step'] == 'critique_research_plan'
    assert reply['order']['candidate']['artifacts'][0]['path'] == order['image']
    assert '承载面' in reply['order']['compare']
    assert ok({'user': '确认'})['user_reply_is'] == 'confirm_stale'
    status = engine.status()
    assert not status['confirmed'] and status['reviews'][-1]['quote'] == quote


OWNER_QUOTE = '哎，不好看啊。你的整体的hex优化更新好了吗？'  # Parent conversation t1288u.


@pytest.mark.parametrize('inspected', [False, True])
@pytest.mark.parametrize('host_confirm', [False, True])
def test_literal_owner_rejection_survives_followup_confirmation(home, codex_home, inspected, host_confirm, preview_enabled):
    to_inspect(home)
    if inspected:
        ok(inspect_payload())
    payload = {'user': OWNER_QUOTE}
    if host_confirm:
        payload['intent'] = {'reply': 'confirm', 'quote': OWNER_QUOTE}
    reply = ok(payload)
    assert reply['user_reply_is'] == 'revise'
    assert reply['next']['do'] == 'critique_research_plan'
    assert ok({'user': '确认'})['user_reply_is'] == 'confirm_stale'
    state = store.load_session()
    assert not state['confirmed']
    assert any(m['role'] == 'user' and m['text'] == OWNER_QUOTE for m in state['messages'])


def test_question_about_quality_does_not_invalidate_draft(home, codex_home, preview_enabled):
    to_inspect(home)
    ok(inspect_payload())
    assert ok({'user': '不好看吗？'})['user_reply_is'] == 'question'
    assert ok({'user': '确认'})['delivery']


def test_rejected_reference_is_not_required_or_accepted_for_visual_review(home, codex_home, preview_enabled):
    order = to_inspect(home)['order']['visual_review']
    ref = order['references'][0]
    ok({'refs': [{'id': ref['id'], 'status': 'rejected'}]})
    assert engine.status()['order']['visual_review']['references'] == []
    visual = {'image_sha': order['image_sha'], 'whole': 'synthetic whole',
              'detail': 'synthetic detail', 'decision': 'synthetic decision'}
    assert 'inspect.visual_review' in rejected(inspect_payload(visual_review={**visual, 'ref': ref['id']}))
    assert ok(inspect_payload(visual_review=visual))['inspect']['visual_review']['status'] == 'host_declared'


def test_rejecting_cited_reference_downgrades_active_visual_review_without_rewriting_history(home, codex_home, preview_enabled):
    order = to_inspect(home)['order']['visual_review']
    ref = order['references'][0]
    visual = {'image_sha': order['image_sha'], 'ref': ref['id'], 'whole': 'synthetic whole',
              'detail': 'synthetic detail', 'decision': 'synthetic decision'}
    ok(inspect_payload(visual_review=visual))
    ok({'refs': [{'id': ref['id'], 'status': 'rejected'}]})
    assert engine.status()['order']['visual_review'] == {'status': 'unreviewed'}
    assert store.load_session()['inspects'][-1]['visual_review']['ref'] == ref['id']
    assert ok({'user': '确认'})['delivery']
    assert store.load_session()['confirmed']['visual_review'] == {'status': 'unreviewed'}
