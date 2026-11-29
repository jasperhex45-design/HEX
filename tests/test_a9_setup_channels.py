"""a9-dev5：开工前按宿主配置好（setup）+ 每次提问回到同一个入口（ask_result）+ Codex 用自己的点选工具 + MCP 自动识别宿主。
真实宿主里这些通道怎么表现没有实测（尤其 Codex 的 request_user_input 参数、默认模式下是否可用）。"""
import io
import json

import pytest
from conftest import ok

from hexagent import engine, hosts, mcp_server

QS = [{'aspect': '构图', 'q': '你想让和尚和壁画呈现什么样的画面关系？', 'why': '关系决定景别和机位',
       'options': ['塔内远景', '贴近人物', '贴近壁画'], 'recommend': {'pick': 1, 'why': '能同时看清他在凝视'}}]


# ---------------------------------------------------------------- 1. 只有原生点选工具的宿主才有 fallback_text；Codex 走文字 + 选择卡（没有 Codex 专属代码路径）
def test_codex_is_a_plain_text_host_with_no_codex_specific_ask_code():
    k, p = hosts.resolve('Codex')
    assert k == 'codex' and p['mode'] == 'text' and p['verified'] is False and 'native' not in p
    assert 'elicitation' in p['note'] and 'request_user_input' in p['note'] and 'HEX 不依赖它' in p['note']
    pack = hosts.ask_pack('Codex', QS, text='T')
    assert pack['mode'] == 'text' and pack['text'] == 'T' and 'tool' not in pack and 'fallback_text' not in pack


def test_no_host_specific_ask_hint_machinery_remains():
    import inspect
    assert 'first' not in inspect.signature(hosts.ask_pack).parameters
    assert not any('fallback_hint' in p for p in hosts.PROFILES.values())


def test_native_hosts_carry_the_text_fallback():
    assert hosts.ask_pack('Claude Code', QS, text='T')['fallback_text'] == 'T'


def test_text_hosts_do_not_get_native_fields():
    pack = hosts.ask_pack('豆包', QS, text='T')
    assert pack['mode'] == 'text' and 'tool' not in pack and 'fallback_text' not in pack


# ---------------------------------------------------------------- 2. 每次提问回到同一个入口
@pytest.mark.parametrize('host,channel,status', [('Claude Code', 'native_tool', 'host_action'), ('Codex', 'text', 'wait_user'),
                                                  ('豆包', 'text', 'wait_user'), ('某个没听过的宿主', 'text', 'wait_user')])
def test_ask_result_is_the_single_instruction_for_every_host(host, channel, status):
    engine.start('一个和尚看这套壁画，在一个佛塔里', [], host=host)
    out = ok({'ask': [dict(QS[0])]})
    r = out['ask_result']
    assert r['channel'] == channel and r['status'] == status and r['do'] and '下一次 hex_turn 的 user' in r['then']
    if channel == 'native_tool':
        assert 'fallback_text' in r['do']          # 工具不可用时怎么办，写在同一条指示里
    else:
        assert '原样发给用户' in r['do']


# ---------------------------------------------------------------- 3. 开工前配置好
def test_start_returns_a_ready_setup_for_the_host():
    s = engine.start('做一张图', [], host='Codex')['setup']
    assert s['host'] == 'codex' and [c['channel'] for c in s['ask_channels']] == ['text']
    assert s['verified'] is False and 'ask_result.do' in s['rule'] and s['summary'].endswith('文字')
    s = engine.start('做一张图', [], host='Claude Code')['setup']
    assert s['verified'] == 'schema' and s['ask_channels'][0]['tool'] == 'AskUserQuestion'
    s = engine.start('做一张图', [], host='某个没听过的宿主')['setup']
    assert s['host'] == 'generic' and [c['channel'] for c in s['ask_channels']] == ['text']


def test_channel_plan_puts_the_card_first_when_the_client_supports_it():
    assert [c['channel'] for c in hosts.channel_plan('Codex', True)] == ['elicitation', 'text']
    assert [c['channel'] for c in hosts.channel_plan('Claude Code', True)] == ['elicitation', 'native_tool', 'text']
    assert [c['channel'] for c in hosts.channel_plan('豆包', True)] == ['elicitation', 'text']
    assert [c['channel'] for c in hosts.channel_plan('豆包', False)] == ['text']


# ---------------------------------------------------------------- 4. MCP：自动识别宿主、选择卡与统一入口
def _call(i, name, args):
    return {'jsonrpc': '2.0', 'id': i, 'method': 'tools/call', 'params': {'name': name, 'arguments': args}}


def _init(caps, client='codex-mcp-client'):
    return {'jsonrpc': '2.0', 'id': 0, 'method': 'initialize',
            'params': {'protocolVersion': '2025-06-18', 'capabilities': caps, 'clientInfo': {'name': client, 'version': '0'}}}


def _run(lines):
    src = io.StringIO(''.join(json.dumps(l, ensure_ascii=False) + '\n' for l in lines))
    out = io.StringIO()
    assert mcp_server.serve(src, out) == 0
    return [json.loads(x) for x in out.getvalue().splitlines() if x.strip()]


def _res(out, i):
    return next(m for m in out if m.get('id') == i)['result']['structuredContent']


def test_mcp_detects_the_host_from_the_client_name_when_the_model_does_not_say():
    out = _run([_init({}, 'codex-mcp-client'), _call(1, 'hex_start', {'brief': '做一张图'})])
    s = _res(out, 1)['setup']
    assert s['host'] == 'codex' and s['host_source'] == 'mcp_client'
    out = _run([_init({}, 'Visual Studio Code'), _call(1, 'hex_start', {'brief': '做一张图'})])
    assert _res(out, 1)['setup']['host'] == 'copilot'
    out = _run([_init({}, 'claude-code'), _call(1, 'hex_start', {'brief': '做一张图'})])
    assert _res(out, 1)['setup']['host'] == 'claude'


def test_an_explicit_host_from_the_model_wins_over_the_client_name():
    out = _run([_init({}, 'codex-mcp-client'), _call(1, 'hex_start', {'brief': '做一张图', 'host': 'Claude Code'})])
    s = _res(out, 1)['setup']
    assert s['host'] == 'claude' and s['host_source'] == 'argument'


def test_unknown_client_name_falls_back_to_text_and_says_so():
    out = _run([_init({}, 'some-new-client'), _call(1, 'hex_start', {'brief': '做一张图'})])
    s = _res(out, 1)['setup']
    assert s['host'] == 'generic' and [c['channel'] for c in s['ask_channels']] == ['text']


def test_setup_lists_the_card_first_only_when_the_client_declared_it():
    out = _run([_init({'elicitation': {}}), _call(1, 'hex_start', {'brief': '做一张图'})])
    assert [c['channel'] for c in _res(out, 1)['setup']['ask_channels']] == ['elicitation', 'text']
    out = _run([_init({}), _call(1, 'hex_start', {'brief': '做一张图'})])
    assert [c['channel'] for c in _res(out, 1)['setup']['ask_channels']] == ['text']


def _ask_flow(caps, response):
    lines = [_init(caps), _call(1, 'hex_start', {'brief': '一个和尚看这套壁画，在一个佛塔里'}),
             _call(2, 'hex_turn', {'payload': {'ask': [dict(QS[0])]}})]
    if response is not None:
        lines.append(response)
    return _res(_run(lines), 2)


def test_card_answer_turns_ask_result_into_answered_and_still_converges_on_user():
    r = _ask_flow({'elicitation': {}}, {'jsonrpc': '2.0', 'id': 'hex-el-1', 'result': {'action': 'accept', 'content': {'choice1': '贴近人物'}}})
    a = r['ask_result']
    assert a['channel'] == 'elicitation' and a['status'] == 'answered' and a['user_reply'] == '贴近人物'
    assert '不要再发 user_text' in a['do'] and '下一次 hex_turn 的 user' in a['then']


def _ask_flow_as(client, caps, response):
    lines = [_init(caps, client), _call(1, 'hex_start', {'brief': '一个和尚看这套壁画，在一个佛塔里'}),
             _call(2, 'hex_turn', {'payload': {'ask': [dict(QS[0])]}})]
    if response is not None:
        lines.append(response)
    return _res(_run(lines), 2)


def test_failed_card_falls_back_to_the_hosts_own_next_channel():
    """选择卡没点选（取消/不支持）：回到这个宿主原本的下一条通道——Claude 是自己的点选工具，Codex 是文字——而不是卡死。"""
    cancel = {'jsonrpc': '2.0', 'id': 'hex-el-1', 'result': {'action': 'cancel'}}
    a = _ask_flow_as('claude-code', {'elicitation': {}}, cancel)['ask_result']
    assert a['channel'] == 'native_tool' and a['elicitation'] == 'cancel' and 'fallback_text' in a['do']
    a = _ask_flow_as('codex-mcp-client', {'elicitation': {}}, cancel)['ask_result']
    assert a['channel'] == 'text' and a['elicitation'] == 'cancel' and '原样发给用户' in a['do']
    a = _ask_flow_as('codex-mcp-client', {'elicitation': {}}, None)['ask_result']      # 客户端没回答，流结束
    assert a['channel'] == 'text' and a['elicitation'] == 'unavailable'


def test_without_card_support_codex_asks_in_text_and_claude_uses_its_tool():
    a = _ask_flow_as('codex-mcp-client', {}, None)['ask_result']
    assert a['channel'] == 'text' and 'elicitation' not in a
    a = _ask_flow_as('claude-code', {}, None)['ask_result']
    assert a['channel'] == 'native_tool' and 'elicitation' not in a


def test_ask_result_and_setup_are_not_in_replayable_comparison():
    """重放只比较老的固定字段；新增的 setup / ask_result 有自己的测试，不让旧记录失败。"""
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location('replay_tool', Path(__file__).parent.parent / 'tools' / 'replay.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert 'setup' not in mod.KEYS and 'ask_result' not in mod.KEYS and 'ask_pack' not in mod.KEYS
