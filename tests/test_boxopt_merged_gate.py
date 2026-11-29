"""box-opt 合并门（审核二号 E 修正后）：默认关；打开时（limits.merged_consent=true，待用户批准）只认明确的点头 + 出图说法。
默认关的路径由原来的测试锁着（test_findings_a3::F02、test_draft_confirm 的「行，出吧」=revise、generation_off_by_default），这里只测打开后的行为。"""
import json

import pytest
from conftest import ok
from test_findings_a3 import D

from hexagent import engine, phrases, render, store


def _gate_on(monkeypatch):
    monkeypatch.setenv('HEX_ALLOW_GEN', '1')
    store.home().mkdir(parents=True, exist_ok=True)
    (store.home() / 'config.json').write_text(json.dumps({'limits': {'merged_consent': True}}), encoding='utf-8')


def _say(text):
    engine.start('猫咪图片', ['generate'])
    d = ok({'draft': D()})
    return d, ok({'user': text})


def test_default_is_off(monkeypatch):
    monkeypatch.setenv('HEX_ALLOW_GEN', '1')
    d, out = _say('确认，出2张')
    assert out['generation']['issued'] is False and '单独说' in out['user_text']
    assert d['user_text'].rstrip().endswith(render.FOOTER_DRAFT)
    assert phrases.classify_after_draft('行，出吧') == 'revise'


@pytest.mark.parametrize('text,count', [('确认，出2张', 2), ('确认，出吧。', 1), ('确认，出吧', 1), ('好，出吧', 1), ('行，出1张！', 1),
                                        ('ok，出吧', 1), ('就这样，出两张', 2)])
def test_gate_on_merges_explicit_nod_plus_generate(monkeypatch, text, count):
    _gate_on(monkeypatch)
    d, out = _say(text)
    assert render.FOOTER_DRAFT_MERGED in d['user_text']
    t = out['generation']['ticket']
    assert store.load_session()['confirmed'] and out['generation']['issued'] and t['count'] == count and t['request_seq'] == t['confirm_seq']


@pytest.mark.parametrize('text', ['确认，明天出', '确认，等老板看完出', '确认，回头出2张', '确认，晚点出吧', '确认，下次再出'])
def test_gate_on_deferral_is_not_consent(monkeypatch, text):
    _gate_on(monkeypatch)
    _, out = _say(text)
    assert not (out.get('generation') or {}).get('issued'), out.get('generation')


@pytest.mark.parametrize('text', ['还行吧，出吧', '嗯，出吧', '凑合，出吧', '差不多，出2张', '确认一下，出吧', '出吧'])
def test_gate_on_vague_nod_is_not_merged(monkeypatch, text):
    _gate_on(monkeypatch)
    _, out = _say(text)
    assert not (out.get('generation') or {}).get('issued'), out.get('generation')
