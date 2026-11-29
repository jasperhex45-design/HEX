"""Synthetic public-turn regressions for switching from a preview to a prompt."""
import pytest

from conftest import EARBUDS, earbud_draft
from hexagent import engine, store
from test_a9_dev6_loop import codex_home  # noqa: F401

PROMPT_EXIT = '不用出图了，只要提示词'


@pytest.fixture
def preview(codex_home, preview_enabled):
    engine.start(EARBUDS.split('，', 1)[1], ['generate'], host='codex')
    engine.turn({'user': '现在请出图'})
    draft = earbud_draft(model_why='要把产品主体和画面留白写成独立描述，并明确排除文字和标志')
    result = engine.turn({'draft': draft})
    assert result['generation']['issued']
    return result['generation']['ticket']['draft_id']


@pytest.mark.parametrize('text,extra', [
    (PROMPT_EXIT + '，改背景', {}),
    ('只要提示词，改背景', {}),
    ('只要提示词，脸太黑', {}),
    ('不用出图了改背景，只要提示词', {}),
    ('只要提示词，改背景', {'route': {'backend': 'prompt_only', 'quote': '只要提示词'}}),
    (PROMPT_EXIT, {'intent': {'reply': 'revise', 'quote': PROMPT_EXIT}}),
    (PROMPT_EXIT, {'brief': {'set': [{'aspect': '光线', 'source': 'hex',
                                  'value': '淡蓝的边光', 'why': '为主体留出清楚轮廓'}]}}),
])
def test_mixed_prompt_exit_needs_a_new_draft(preview, text, extra):
    result = engine.turn({'user': text, **extra})
    assert result['route']['id'] == 'prompt_only'
    assert store.load_session()['drafts'][-1].get('stale')
    assert '【提示词】' not in result.get('user_text', '')
    assert '单独回「确认」' not in result.get('user_text', '')
    assert not result.get('delivery')
    assert result['next']['do'] == 'revise'
    assert engine.turn({'user': '确认'})['user_reply_is'] == 'confirm_stale'
    assert not engine.status()['confirmed']


@pytest.mark.parametrize('status', [None, 'failed', 'completed'])
def test_pure_prompt_exit_redisplays_draft_and_needs_separate_confirmation(preview, status):
    if status:
        receipt = {'ticket': preview, 'status': status, 'evidence': 'host_observed'}
        if status == 'completed':
            receipt['artifacts'] = [{'label': 'synthetic preview'}]
        engine.turn({'outcome': receipt})
    result = engine.turn({'user': PROMPT_EXIT})
    assert result['route']['id'] == 'prompt_only'
    assert '【提示词】' in result['user_text']
    assert not result.get('delivery')
    assert not store.load_session()['drafts'][-1].get('stale')
    assert engine.turn({'user': '确认'})['delivery']
    assert not store.load_session()['confirmed'].get('image')
