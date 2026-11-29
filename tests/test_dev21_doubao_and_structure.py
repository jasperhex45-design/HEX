"""dev21：豆包全端适配（极简提示词 + Streamable HTTP MCP 桥接）、审美源合一、engine 拆分与 preflight 门禁。"""
import json
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

from hexagent import aesthetic, cli, dissect, engine, export_prompt, hosts, mcp_server

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import mcp_http_bridge, preflight  # noqa: E402


# ---------------------------------------------------------------- 1. 豆包/字节端口解析与极简提示词导出
def test_doubao_trae_coze_resolution_and_prompt_export(home):
    for name in ('豆包', 'doubao-desktop', 'Coze', '扣子', 'Trae'):
        k, _ = hosts.resolve(name)
        assert k == 'doubao', name

    prompt = export_prompt.render_chat_prompt('doubao')
    assert len(prompt) <= 2500
    assert 'Seedream' in prompt and '停下' in prompt
    assert 'Seedream 5.5' not in prompt
    for token in ('用 hex', '切 hex', 'hex 上岗', '画什么', '严禁编造作品名', '四宫格', '中文引号', '最终提示词'):
        assert token in prompt, token

    # 用户替换/合并 aesthetic.json 后，导出内容动态反映自定义审美准绳
    dissect.save_user_aesthetic({'global_anti_ai': ['绝不用高饱和霓虹紫配青']})
    custom_prompt = export_prompt.render_chat_prompt('doubao', category='poster')
    assert '绝不用高饱和霓虹紫配青' in custom_prompt
    assert 'graphic_art' not in custom_prompt


# ---------------------------------------------------------------- 2. MCP hex_style & CLI export-prompt
def test_mcp_and_cli_export_prompt(home, tmp_path):
    res = mcp_server.call('hex_style', {'action': 'export_prompt', 'host': 'doubao'})
    assert res['ok'] and res['chars'] <= 2500 and 'Seedream' in res['prompt']

    out_file = tmp_path / 'exports' / 'doubao.md'
    p = subprocess.run(
        [sys.executable, '-m', 'hexagent', 'export-prompt', '--host', 'doubao', '--out', str(out_file)],
        cwd=ROOT, env={**__import__('os').environ, 'HEX_HOME': str(home), 'PYTHONIOENCODING': 'utf-8'},
        capture_output=True, text=True, encoding='utf-8',
    )
    assert p.returncode == 0
    data = json.loads(p.stdout)
    assert data['ok'] and out_file.is_file() and 'Seedream' in out_file.read_text(encoding='utf-8')


# ---------------------------------------------------------------- 3. Streamable HTTP MCP 桥接服务（/health, /mcp, --token）
def _http_req(url: str, body: dict | None = None, token: str = ''):
    headers = {}
    raw = None
    if body is not None:
        raw = json.dumps(body, ensure_ascii=False).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    if token:
        headers['Authorization'] = f'Bearer {token}'
    req = urllib.request.Request(url, data=raw, headers=headers, method='POST' if body is not None else 'GET')
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode('utf-8'))


def test_http_mcp_bridge_roundtrip_and_token_auth(home):
    srv = mcp_http_bridge.create_server('127.0.0.1', 0, token='secret-hex')
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f'http://127.0.0.1:{port}'
        st, health = _http_req(f'{base}/health')
        assert st == 200 and health['ok'] and health['transport'] == 'streamable-http'

        # 缺 token 返回 401
        st_unauth, _ = _http_req(f'{base}/mcp', {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list', 'params': {}})
        assert st_unauth == 401

        # 正确 token 走通 initialize -> tools/list -> hex_start
        st1, init_rep = _http_req(f'{base}/mcp', {
            'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
            'params': {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'Doubao Desktop', 'version': '1.0'}},
        }, token='secret-hex')
        assert st1 == 200 and 'result' in init_rep

        st2, list_rep = _http_req(f'{base}/mcp', {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list', 'params': {}}, token='secret-hex')
        assert st2 == 200 and {x['name'] for x in list_rep['result']['tools']} == {
            'hex_start', 'hex_turn', 'hex_status', 'hex_taste', 'hex_style', 'hex_guide'
        }

        st3, start_rep = _http_req(f'{base}/mcp', {
            'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
            'params': {'name': 'hex_start', 'arguments': {'brief': '帮我做张海报'}},
        }, token='secret-hex')
        assert st3 == 200 and start_rep['result']['structuredContent']['ok']
        assert start_rep['result']['structuredContent']['host_profile']['key'] == 'doubao'
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(timeout=2)


# ---------------------------------------------------------------- 4. 审美知识源合一：aesthetic.json 覆盖 playbook
def test_unified_aesthetic_overrides_playbook_live(home):
    orig = aesthetic.technique('P1')
    assert orig['name'] == '巨字裁切'

    dissect.save_user_aesthetic({
        'playbook_overrides': {
            'techniques': {
                'P1': {'name': '巨字裁切（定制版）', 'colour': '只用黑白两色'},
            }
        }
    })
    updated = aesthetic.technique('P1')
    assert updated['name'] == '巨字裁切（定制版）'
    assert aesthetic.card('P1')['colour'] == '只用黑白两色'

    dissect.reset_user_aesthetic()
    assert aesthetic.technique('P1')['name'] == '巨字裁切'


# ---------------------------------------------------------------- 5 & 6. engine 拆分体量与 preflight 门禁
def test_engine_split_size_and_preflight_passes():
    eng_lines = len((ROOT / 'hexagent' / 'engine.py').read_text(encoding='utf-8').splitlines())
    assert eng_lines <= 2200
    for sym in ('start', 'turn', 'status', 'handoff', 'advise', 'legacy_session_report',
                '_load', '_outside', '_preview', 'assume_line', 'size_note', 'draft_id_of',
                'user_words', 'Reject', 'reject_body', 'PAYLOAD_KEYS', 'HOST_RULES',
                'AUTO_REDO_LINE', 'INSPECT_SHOW_LINE', 'SOFT_TAG'):
        assert hasattr(engine, sym), sym

    rep = preflight.run_checks(check_installed=False)
    assert rep['ok'] is True, rep['errors']


def test_mcp_tools_include_non_destructive_annotations():
    rep = mcp_server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list', 'params': {}})
    tools = {t['name']: t for t in rep['result']['tools']}
    assert set(tools) == {'hex_start', 'hex_turn', 'hex_status', 'hex_taste', 'hex_style', 'hex_guide'}
    for name, tool in tools.items():
        ann = tool.get('annotations') or {}
        assert ann.get('destructiveHint') is False, name
        assert ann.get('openWorldHint') is False, name
        if name in ('hex_status', 'hex_taste', 'hex_guide'):
            assert ann.get('readOnlyHint') is True, name
