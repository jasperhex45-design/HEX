"""错误路径与接入：MCP、坏文件、奇怪输入、时间被当成比例、Python 3.10 语法。"""
import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import earbud_draft, ok, rejected

from hexagent import engine, mcp_server, models, store, taste

ROOT = Path(__file__).resolve().parents[1]


def test_time_is_not_an_aspect_ratio():
    out = engine.start('明天10:30发的海报，竖版 3:4', [])
    assert out['understood']['画幅']['value'] == '3:4'
    out = engine.start('今晚8:15前要一张图', [])
    assert '画幅' not in out['understood']


def test_sd_card_is_not_sdxl():
    assert models.named('帮我拍一张SD卡的产品图') is None
    assert models.named('我用 Stable Diffusion XL')[0] == 'sdxl'


def test_corrupt_session_reports_instead_of_silently_starting_over(home):
    engine.start('做一张海报', [])
    sid = store.current_id()
    store.session_path(sid).write_text('{oops', encoding='utf-8')
    assert '损坏' in rejected({'user': '你好'})
    assert store.session_path(sid).read_text(encoding='utf-8') == '{oops'


def test_bad_payload_shapes():
    engine.start('做一张海报', [])
    with pytest.raises(engine.Reject):
        engine.turn(['not', 'a', 'dict'])
    assert '列表' in rejected({'brief': {'set': 'oops'}})
    assert 'learn' in rejected({'learn': 'oops'})
    assert 'refs' in rejected({'refs': {'a': 1}})
    assert 'user' in rejected({'user': '   '})
    assert '1–3 个问题' in rejected({'ask': []})


def test_turn_without_session():
    assert '先 start' in rejected({'user': 'hi'})


def test_draft_must_decide_light_color_composition(monkeypatch):
    monkeypatch.setenv('HEX_STRICT', '1')   # a9-dev8：这道门槛默认只提醒；严格模式下仍拒收
    engine.start('做一张海报', [])
    d = {'model': 'generic', 'prompt': '一张海报，主体居中，左侧窗光，暖棕色调',
         'decisions': [{'aspect': '光', 'what': '左侧窗光', 'source': 'hex', 'why': '温暖'}]}
    err = rejected({'draft': d})
    assert '缺少「色」' in err and '缺少「构图」' in err and '缺少「光」' not in err


def test_craft_lesson_must_be_applied_or_declined():
    engine.start('做一张白耳机产品图', [])
    ok({'draft': {'model': 'generic', 'prompt': '白色耳机放在白底上，左上柔光，纯白，居中',
                  'decisions': [{'aspect': '光', 'what': '左上柔光', 'source': 'hex', 'why': '产品需要柔和的光'},
                                {'aspect': '色调', 'what': '纯白', 'source': 'hex', 'why': '产品图要干净'},
                                {'aspect': '构图', 'what': '居中', 'source': 'hex', 'why': '产品图常用居中'}]}})
    ok({'user': '确认'})
    ok({'user': '白耳机和背景糊在一起了'})
    cid = ok({'learn': [{'kind': 'craft', 'text': '白色产品放白底要加接触阴影和边缘高光', 'quote': '白耳机和背景糊在一起了'}]})['learned'][0]['id']
    engine.start('再做一张白色杯子的产品图', [])
    base = {'model': 'generic', 'prompt': '白色陶瓷杯放在白底上，左上柔光，纯白，居中',
            'decisions': [{'aspect': '光', 'what': '左上柔光', 'source': 'hex', 'why': '产品需要柔和的光'},
                          {'aspect': '色调', 'what': '纯白', 'source': 'hex', 'why': '产品图要干净'},
                          {'aspect': '构图', 'what': '居中', 'source': 'hex', 'why': '产品图常用居中'}]}
    assert '你的审美经验' in rejected({'draft': base})
    base['prompt'] += '，杯底加接触阴影和杯沿高光'
    base['decisions'].append({'aspect': '光', 'what': '加接触阴影和杯沿高光', 'source': 'history', 'taste': cid})
    ok({'draft': base})


def test_cli_reports_corrupt_taste(tmp_path):
    h = tmp_path / 'h'
    h.mkdir()
    (h / 'taste.json').write_text('[]', encoding='utf-8')
    env = {**os.environ, 'HEX_HOME': str(h)}
    p = subprocess.run([sys.executable, '-m', 'hexagent', 'start', '--brief', '做一张海报'], cwd=ROOT, env=env,
                       capture_output=True, text=True, encoding='utf-8')
    out = json.loads(p.stdout)
    assert p.returncode == 1 and '损坏' in out['errors'][0]
    assert (h / 'taste.json').read_text(encoding='utf-8') == '[]'


def test_cli_invalid_json_and_missing_file(tmp_path):
    env = {**os.environ, 'HEX_HOME': str(tmp_path / 'h')}
    for args in (['turn', '--json', '{nope'], ['turn', '--file', str(tmp_path / 'missing.json')]):
        p = subprocess.run([sys.executable, '-m', 'hexagent', *args], cwd=ROOT, env=env, capture_output=True, text=True, encoding='utf-8')
        assert p.returncode == 1 and json.loads(p.stdout)['ok'] is False


def _mcp(lines, home):
    env = {**os.environ, 'HEX_HOME': str(home)}
    p = subprocess.run([sys.executable, '-m', 'hexagent', 'mcp'], cwd=ROOT, env=env, capture_output=True,
                       input='\n'.join(json.dumps(x, ensure_ascii=False) for x in lines) + '\n', text=True, encoding='utf-8')
    return [json.loads(x) for x in p.stdout.splitlines() if x.strip()]


def test_mcp_stdio_end_to_end(tmp_path):
    msgs = [
        {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 't', 'version': '0'}}},
        {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
        {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
        {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'hex_start', 'arguments': {'brief': '我用 Midjourney 做一张 1:1 的猫咪头像'}}},
        {'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call', 'params': {'name': 'hex_turn', 'arguments': {'payload': {'user': '你定吧'}}}},
        {'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call', 'params': {'name': 'hex_turn', 'arguments': {'payload': {'bogus': 1}}}},
        {'jsonrpc': '2.0', 'id': 6, 'method': 'nope'},
        {'jsonrpc': '2.0', 'id': 7, 'method': 'tools/call', 'params': {'name': 'hex_taste', 'arguments': {'action': 'list'}}},
    ]
    r = {x.get('id'): x for x in _mcp(msgs, tmp_path / 'h')}
    assert r[1]['result']['serverInfo']['name'] == 'hexagent'
    assert {t['name'] for t in r[2]['result']['tools']} == {'hex_start', 'hex_turn', 'hex_status', 'hex_taste', 'hex_style', 'hex_guide'}
    assert r[3]['result']['structuredContent']['understood']['模型']['value'] == 'midjourney'
    assert r[4]['result']['isError'] is False
    assert r[5]['result']['isError'] is True
    assert r[6]['error']['code'] == -32601
    assert r[7]['result']['structuredContent']['entries'] == []
    assert len(r) == 7  # 通知不回复


def test_mcp_parse_error():
    assert mcp_server.handle('x')['error']['code'] == -32600


@pytest.mark.parametrize('path', sorted((ROOT / 'hexagent').glob('*.py')) + sorted((ROOT / 'tools').glob('*.py')), ids=lambda p: p.name)
def test_python310_syntax(path):
    ast.parse(path.read_text(encoding='utf-8'), feature_version=(3, 10))


def test_package_skill_copy_matches_root():
    assert (ROOT / 'SKILL.md').read_text(encoding='utf-8') == (ROOT / 'hexagent' / 'SKILL.md').read_text(encoding='utf-8')
