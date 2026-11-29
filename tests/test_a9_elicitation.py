"""a9-dev5：选择卡——HEX 的 MCP 服务通过 elicitation 调用宿主自己的选择界面（按钮），不靠模型自觉。
用一个模拟的 MCP 客户端走完整的往返；真实宿主（Codex、VS Code Copilot…）怎么渲染没有实测。"""
import io
import json

import pytest

from hexagent import engine, mcp_server

ASK = {'ask': [{'aspect': '构图', 'q': '你想让和尚和壁画呈现什么样的画面关系？', 'why': '关系决定景别和机位',
                'options': ['A. 塔内远景', '贴近人物', '贴近壁画'], 'recommend': {'pick': 1, 'why': '能同时看清他在凝视'}}]}
RID = 'hex-el-1'


def _call(i, name, args):
    return {'jsonrpc': '2.0', 'id': i, 'method': 'tools/call', 'params': {'name': name, 'arguments': args}}


def _init(caps):
    return {'jsonrpc': '2.0', 'id': 0, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18', 'capabilities': caps,
                                                                           'clientInfo': {'name': 'sim', 'version': '0'}}}


def _answer(**result):
    return {'jsonrpc': '2.0', 'id': RID, 'result': result}


def _run(lines):
    src = io.StringIO(''.join(json.dumps(l, ensure_ascii=False) + '\n' for l in lines))
    out = io.StringIO()
    assert mcp_server.serve(src, out) == 0
    return [json.loads(x) for x in out.getvalue().splitlines() if x.strip()]


def _session(caps, ask=ASK, response=None, extra_between=(), after=()):
    lines = [_init(caps), _call(1, 'hex_start', {'brief': '一个和尚看这套壁画，在一个佛塔里', 'host': 'Codex'}), _call(2, 'hex_turn', {'payload': ask})]
    lines += list(extra_between)
    if response is not None:
        lines.append(response)
    lines += list(after)
    out = _run(lines)
    reqs = [m for m in out if m.get('method') == 'elicitation/create']
    turn = next(m for m in out if m.get('id') == 2)
    return out, reqs, turn['result']['structuredContent']


# ---------------------------------------------------------------- 1. 什么时候发选择卡
def test_no_elicitation_when_the_client_did_not_declare_it():
    out, reqs, res = _session({})
    assert reqs == [] and 'elicitation' not in res and res['ok'] and res['user_text']


@pytest.mark.parametrize('caps', [{'elicitation': {}}, {'elicitation': {'form': {}}}, {'elicitation': {'form': {}, 'url': {}}}])
def test_elicitation_is_requested_when_declared_form_mode(caps):
    out, reqs, res = _session(caps, response=_answer(action='accept', content={'choice1': '塔内远景'}))
    assert len(reqs) == 1 and res['elicitation']['status'] == 'answered'


def test_url_only_clients_do_not_get_a_form():
    out, reqs, res = _session({'elicitation': {'url': {}}})
    assert reqs == [] and 'elicitation' not in res


def test_operator_can_switch_it_off(monkeypatch):
    monkeypatch.setenv('HEX_MCP_ELICIT', '0')
    out, reqs, res = _session({'elicitation': {}})
    assert reqs == [] and 'elicitation' not in res


def test_not_requested_for_turns_without_an_ask_or_for_rejected_asks():
    out = _run([_init({'elicitation': {}}), _call(1, 'hex_start', {'brief': '做一张图'}),
                _call(2, 'hex_turn', {'payload': {'brief': {'set': [], 'unclear': ['风格']}}}),
                _call(3, 'hex_turn', {'payload': {'ask': [{'aspect': '构图', 'why': '关系决定景别和机位', 'options': ['塔内远景', '贴近人物'],
                                                            'q': '想要什么画面关系？我建议选 A：能看清他'}]}})])
    assert not [m for m in out if m.get('method') == 'elicitation/create']
    assert next(m for m in out if m.get('id') == 3)['result']['structuredContent']['ok'] is False


def test_free_text_only_questions_do_not_need_a_card():
    ask = {'ask': [{'aspect': '主体', 'q': '画面里主要拍什么？说得越具体越好。', 'why': '主体决定画面的核心和构图重心', 'options': []}]}
    out, reqs, res = _session({'elicitation': {}}, ask=ask)
    assert reqs == [] and 'elicitation' not in res


# ---------------------------------------------------------------- 2. 表单长什么样
def test_form_shows_clean_options_recommendation_as_text_and_preselects_nothing():
    out, reqs, res = _session({'elicitation': {}}, response=_answer(action='accept', content={'choice1': '贴近人物'}))
    p = reqs[0]['params']
    f = p['requestedSchema']['properties']
    assert reqs[0]['id'] == RID and p['requestedSchema']['type'] == 'object'
    assert f['choice1']['enum'] == ['塔内远景', '贴近人物', '贴近壁画']          # 宿主自带的「A.」已被去掉
    assert f['choice1']['title'].startswith('你想让和尚和壁画')
    assert '我倾向「塔内远景」' in f['choice1']['description'] and '你也可以选别的' in f['choice1']['description']
    assert 'default' not in f['choice1']                                         # 不预选：选择权在用户
    assert 'z_other' in f and set(p['requestedSchema']).isdisjoint({'required'})   # 没有必填项，用户可以只写自己的话
    assert all(v['type'] == 'string' for v in f.values())                   # elicitation 只允许基本类型


# ---------------------------------------------------------------- 3. 用户的回答怎么回到会话里
def test_answered_gives_the_host_a_verbatim_reply_and_tells_it_not_to_resend():
    out, reqs, res = _session({'elicitation': {}}, response=_answer(action='accept', content={'choice1': '贴近人物'}))
    e = res['elicitation']
    assert e['status'] == 'answered' and e['user_reply'] == '贴近人物'
    assert e['answers'] == [{'q': '你想让和尚和壁画呈现什么样的画面关系？', 'aspect': '构图', 'answer': '贴近人物'}]
    assert '不要再把 user_text 发一遍' in e['instruction']
    # 这句话原样放进下一次 turn 的 user，HEX 正常接受（用户的回答永远逐字进 user）
    nxt = engine.turn({'user': e['user_reply'],
                       'brief': {'set': [{'aspect': '构图', 'value': '贴近人物', 'source': 'user', 'quote': '贴近人物'}], 'unclear': []}})
    assert nxt['ok']


def test_free_text_note_is_returned_and_combined_with_the_choice():
    _, _, only_note = _session({'elicitation': {}}, response=_answer(action='accept', content={'z_other': '想要更暗一点的'}))
    assert only_note['elicitation']['user_reply'] == '想要更暗一点的' and only_note['elicitation']['answers'] == []
    _, _, both = _session({'elicitation': {}}, response=_answer(action='accept', content={'choice1': '塔内远景', 'z_other': '再暗一点'}))
    assert both['elicitation']['user_reply'] == '塔内远景；再暗一点'


@pytest.mark.parametrize('result,status', [
    ({'action': 'decline'}, 'decline'), ({'action': 'cancel'}, 'cancel'),
    ({'action': 'accept', 'content': {}}, 'empty'),
    ({'action': 'accept', 'content': {'choice1': '一个根本不在选项里的值'}}, 'empty'),   # 伪造/过期的取值不认
])
def test_no_answer_falls_back_to_text(result, status):
    out, reqs, res = _session({'elicitation': {}}, response=_answer(**result))
    e = res['elicitation']
    assert e['status'] == status and '照常把 user_text 原样发给用户' in e['instruction'] and 'user_reply' not in e
    assert res['ok'] and res['user_text']                                    # 文字提问原样还在


def test_client_error_or_closed_stream_falls_back_to_text_and_server_survives():
    err = {'jsonrpc': '2.0', 'id': RID, 'error': {'code': -32601, 'message': 'Method not found'}}
    _, _, res = _session({'elicitation': {}}, response=err, after=[_call(3, 'hex_status', {})])
    assert res['elicitation']['status'] == 'unavailable'
    out, reqs, res = _session({'elicitation': {}}, response=None)         # 客户端没回答，流直接结束
    assert len(reqs) == 1 and res['elicitation']['status'] == 'unavailable'


def test_other_messages_arriving_while_waiting_are_still_served():
    ping = {'jsonrpc': '2.0', 'id': 77, 'method': 'ping'}
    out, reqs, res = _session({'elicitation': {}}, extra_between=[ping],
                              response=_answer(action='accept', content={'choice1': '塔内远景'}), after=[_call(3, 'hex_status', {})])
    assert next(m for m in out if m.get('id') == 77)['result'] == {}
    assert res['elicitation']['status'] == 'answered'
    assert next(m for m in out if m.get('id') == 3)['result']['structuredContent']['ok']


def test_the_card_result_is_not_written_into_replayable_records(monkeypatch, tmp_path):
    """选择卡的结果是这次连接才有的：可重放的记录里只有 HEX 自己的输出，重放才不依赖宿主。"""
    rec = tmp_path / 'rec.jsonl'
    monkeypatch.setenv('HEX_TRANSCRIPT', str(rec))
    _session({'elicitation': {}}, response=_answer(action='accept', content={'choice1': '塔内远景'}))
    text = rec.read_text(encoding='utf-8')
    assert rec.exists() and '"user_reply"' not in text and '"status": "answered"' not in text   # 宿主档案说明里有 elicitation 这个词是正常的


# ---------------------------------------------------------------- 4. 宿主档案与说明
def test_codex_and_copilot_profiles_point_to_the_card_route():
    from hexagent import hosts
    k, p = hosts.resolve('Codex')
    assert k == 'codex' and 'elicitation' in p['note'] and '真机弹出过' in p['note']      # 以真机为准；不再要求改审批开关
    k, p = hosts.resolve('GitHub Copilot')
    assert k == 'copilot' and p['verified'] is False and 'elicitation' in p['note']


def test_initialize_instructions_tell_the_host_what_to_do_with_a_card_answer():
    out = _run([_init({})])
    assert 'elicitation.user_reply' in out[0]['result']['instructions']
