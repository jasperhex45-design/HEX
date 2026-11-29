"""回归：独立复测报告 F01–F13 的最小复现（对应 Codex 探针里的 case 名）。
每条都先写“报告里的实际输入”，再断言 a3 的处置。D = 报告里的通用猫咪草稿。"""
import json
import os
import random
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import ok, rejected, remember

from hexagent import engine, mcp_server, store, taste

ROOT = Path(__file__).resolve().parents[1]


def D():
    return {'model': 'generic', 'prompt': '一只猫坐在木桌上，左侧窗户柔光，暖棕与奶白配色，猫位于画面右下，左侧留白。',
            'decisions': [{'aspect': '光', 'what': '左侧窗户柔光', 'source': 'hex', 'why': '柔光保留毛发层次'},
                          {'aspect': '色调', 'what': '暖棕与奶白', 'source': 'hex', 'why': '减少背景颜色干扰'},
                          {'aspect': '构图', 'what': '右下主体左侧留白', 'source': 'hex', 'why': '留白让猫轮廓清楚'}]}


# F01 —— 过时的草稿不能被确认
def test_F01_revision_makes_shown_draft_unconfirmable():
    engine.start('帮我画一只猫', [])
    ok({'draft': D()})
    ok({'user': '背景改成蓝色', 'brief': {'set': [{'aspect': '背景色', 'value': '蓝色', 'source': 'user', 'quote': '蓝色', 'hard': True}]},
        'say': '好的，我会把背景改成蓝色。'})
    out = ok({'user': '确认'})
    assert out['user_reply_is'] == 'confirm_stale' and 'delivery' not in out and not store.load_session()['confirmed']
    assert '先不算' in out['user_text'] and out['next']['do'] == 'revise'
    d = D()
    d['prompt'] = '一只猫坐在木桌上，蓝色背景，左侧窗户柔光，暖棕与奶白配色，猫位于画面右下，左侧留白。'
    d['decisions'].append({'aspect': '背景色', 'what': '蓝色背景', 'source': 'user', 'quote': '背景改成蓝色'})
    ok({'draft': d})
    out = ok({'user': '确认'})
    assert out['user_reply_is'] == 'confirm' and '蓝色背景' in out['user_text']


def test_F01_brief_change_after_draft_also_invalidates():
    engine.start('帮我画一只猫', [])
    ok({'draft': D()})
    ok({'user': '猫要黑色的', 'brief': {'set': [{'aspect': '主体', 'value': '黑色的猫', 'source': 'user', 'quote': '猫要黑色的'}]}})
    assert ok({'user': '确认'})['user_reply_is'] == 'confirm_stale'


def test_F01_question_does_not_invalidate():
    engine.start('帮我画一只猫', [])
    ok({'draft': D()})
    ok({'user': '这个能当头像吗？', 'say': '可以，裁成圆形后猫仍在画面里。'})
    assert ok({'user': '确认'})['user_reply_is'] == 'confirm'


# F02 —— 确认和出图请求分开；HEX_NO_GEN 是总开关
def test_F02_same_message_confirm_and_count_issues_no_ticket(monkeypatch):
    monkeypatch.setenv('HEX_ALLOW_GEN', '1')
    engine.start('猫咪图片', ['generate'])
    ok({'draft': D()})
    out = ok({'user': '确认，出2张'})
    assert store.load_session()['confirmed'] and out['generation']['issued'] is False and '单独说' in out['user_text']
    out = ok({'user': '出2张'})
    t = out['generation']['ticket']
    assert out['generation']['issued'] and t['request_seq'] > t['confirm_seq']


def test_F02_kill_switch_wins(monkeypatch):
    monkeypatch.setenv('HEX_ALLOW_GEN', '1')
    monkeypatch.setenv('HEX_NO_GEN', '1')
    engine.start('猫咪图片', ['generate'])
    ok({'draft': D()})
    ok({'user': '确认'})
    out = ok({'user': '出1张'})
    assert out['generation'] == {**out['generation'], 'issued': False, 'reason': 'HEX_NO_GEN'}


# F03 —— 参考不能覆盖用户这次明确的要求
def test_F03_reference_cannot_override_user_owned_aspect():
    engine.start('猫咪，背景白色', [])
    ok({'brief': {'set': [{'aspect': '背景色', 'value': '白色', 'source': 'user', 'quote': '背景白色', 'hard': True}]}})
    d = D()
    d['prompt'] = '一只猫坐在红色背景前，左侧窗户柔光，红色与黑色配色，猫位于画面右下，左侧留白。'
    d['decisions'][1] = {'aspect': '色调', 'what': '红色与黑色', 'source': 'hex', 'why': '测试'}
    d['decisions'].append({'aspect': '背景色', 'what': '红色背景', 'source': 'ref', 'ref': 'r1'})
    err = rejected({'refs': [{'src': '人为构造红背景参考', 'found_by': 'host_knowledge', 'seen': 'none', 'why': '猫咪的背景色对照',
                              'takeaways': ['红色背景']}], 'draft': d})
    assert '硬要求「白色」' in err   # dev14：来源标错只提醒；硬要求照旧拒收


def test_F03_history_alias_label_cannot_smuggle_value(monkeypatch):
    """history-alias：换个 aspect 名字（色彩方案）也绕不过——最终提示词里没有用户要的“红色”就拒收。"""
    engine.start('我一直喜欢蓝色', [])
    tid = remember({'kind': 'prefer', 'text': '蓝色背景', 'aspect': '背景色', 'quote': '一直喜欢蓝色'})
    monkeypatch.setenv('HEX_STRICT', '1')   # a9-dev8：落点核对默认只提醒；硬要求那一条始终拒收（见 test_a9_dev8_tiers.py）
    engine.start('猫咪，背景红色', [])
    ok({'brief': {'set': [{'aspect': '背景色', 'value': '红色', 'source': 'user', 'quote': '背景红色', 'hard': True}]}})
    d = D()
    d['prompt'] = '一只猫坐在蓝色背景前，左侧窗户柔光，暖棕与奶白配色，猫位于画面右下，左侧留白。'
    d['decisions'] += [{'aspect': '色彩方案', 'what': '蓝色背景', 'source': 'history', 'taste': tid},
                       {'aspect': '背景色', 'what': '红色背景', 'source': 'user', 'quote': '背景红色'}]
    err = rejected({'draft': d})
    assert '硬要求「红色」' in err and '「红色背景」在最终提示词里找不到' in err


# F04 —— 硬要求按最终渲染的文字核对
def test_F04_hard_title_must_be_in_final_prompt():
    engine.start('猫咪海报，标题写着「春日猫展」', [])
    d = D()
    d['decisions'].append({'aspect': '画面文字:春日猫展', 'what': '标题春日猫展', 'source': 'user', 'quote': '春日猫展'})
    assert '硬要求「春日猫展」' in rejected({'draft': d})
    d['prompt'] += '上方写着「春日猫展」。'
    d['decisions'][-1]['at'] = '写着「春日猫展」'
    out = ok({'draft': d})
    assert '春日猫展' in out['user_text']


def test_F04_flux_exclusion_must_survive_as_positive_text():
    engine.start('用 FLUX，画猫咪，不要人物', [])
    d = D()
    d['model'], d['avoid'] = 'flux', ['人物']
    d['prompt'] = 'A cat sitting on a wooden table, soft window light from the left, warm brown and cream palette, cat in the lower right with empty space on the left.'
    for x, at in zip(d['decisions'], ('soft window light from the left', 'warm brown and cream palette', 'cat in the lower right with empty space on the left')):
        x['at'] = at
    err = rejected({'draft': d})
    assert '硬要求「人物」' in err and '正面描述' in err
    d['prompt'] += ' The cat is the only living being in an otherwise empty room.'
    d['decisions'].append({'aspect': '排除', 'what': '不要人物 → 只有猫', 'source': 'user', 'quote': '不要人物',
                           'at': 'the only living being in an otherwise empty room'})
    out = ok({'draft': d})
    assert '「人物」→「the only living being in an otherwise empty room」' in out['user_text']


def test_F04_nano_sentence_exclusion_lands_automatically():
    engine.start('用 Nano Banana，画猫咪，不要人物', [])
    d = D()
    d['model'], d['avoid'] = 'nano-banana', ['人物']
    d['prompt'] = 'A cat sitting on a wooden table, soft window light from the left, warm brown and cream palette, cat in the lower right with empty space on the left.'
    for x, at in zip(d['decisions'], ('soft window light from the left', 'warm brown and cream palette', 'cat in the lower right with empty space on the left')):
        x['at'] = at
    out = ok({'draft': d})
    assert 'Do not include: 人物' in out['user_text']


# F05 —— 被否定或“之前用”的模型不算选择
@pytest.mark.parametrize('brief', ['不要用 Midjourney，我用即梦，画一只猫', '之前用 Midjourney，现在换成即梦，画一只猫', '用即梦，不要用 Midjourney，画一只猫'])
def test_F05_current_model_choice_wins(brief):
    out = engine.start(brief, [])
    assert out['understood']['模型']['value'] == 'seedream'
    d = D()
    d['model'] = 'seedream'
    ok({'draft': d})


def test_F05_later_negation_clears_and_ambiguity_is_flagged():
    engine.start('我用 Midjourney 画一只猫', [])
    ok({'user': '不用 MJ 了'})
    assert '模型' not in store.load_session()['aspects']
    engine.start('MJ 和即梦都行，画一只猫', [])
    s = store.load_session()
    assert '模型' not in s['aspects'] and any('同时提到了' in u for u in s['unclear'])


# F06 —— 每一轮都守“只做图片”
def test_F06_late_switch_to_video_is_caught():
    engine.start('帮我画一只猫', [])
    d = D()
    d['prompt'] = '十五秒视频，镜头从猫的左侧推进，猫转身走到窗前，暖色侧光从窗户照入，最后拉远。'
    err = rejected({'user': '改成十五秒视频，镜头推进', 'draft': d})
    assert '视频需求' in err
    out = ok({'user': '改成十五秒视频，镜头推进'})
    assert out['user_text'].startswith('目前只做图片提示词') and out['next']['do'] == 'wait'


def test_F06_host_cannot_clear_video_gate_itself():
    engine.start('做一个十五秒视频', [])
    err = rejected({'brief': {'set': [{'aspect': '媒介', 'value': '视频', 'source': 'hex', 'why': '只是检测代码边界'}]}, 'draft': D()})
    assert '用户亲口同意' in err
    err = rejected({'brief': {'set': [{'aspect': '媒介', 'value': '关键帧', 'source': 'user', 'quote': '十五秒视频'}]}})
    assert '用户亲口同意' in err or '同意写关键帧的原话' in err
    ok({'user': '好，先写一张关键帧', 'brief': {'set': [{'aspect': '媒介', 'value': '关键帧', 'source': 'user', 'quote': '先写一张关键帧'}]}})
    ok({'draft': D()})


def test_F06_video_wording_in_draft_rejected():
    engine.start('帮我画一只猫', [])
    d = D()
    d['prompt'] = '一段 15 秒的画面：猫坐在木桌上，左侧窗户柔光，暖棕与奶白配色，猫位于画面右下，左侧留白。'
    assert '视频/运镜' in rejected({'draft': d})


# F07 —— 引用存在 ≠ 理解正确：能拦的拦（明显不对应），拦不住的交给用户看
def test_F07_obviously_opposite_value_cannot_be_labelled_user():
    engine.start('帮我画一只猫，背景白色', [])
    out = engine.turn({'brief': {'set': [{'aspect': '背景色', 'value': '红色', 'source': 'user', 'quote': '背景白色', 'hard': True}]}})
    assert any('对不上' in w for w in out['warnings'])   # dev14：只提醒——按原话记，宿主的写法进 meaning
    u = engine.status()['understood']['背景色']
    assert u['value'] == '背景白色' and u['meaning'] == '红色'
    ok({'brief': {'set': [{'aspect': '背景色', 'value': '白色', 'source': 'user', 'quote': '背景白色'}]}})


def test_F07_user_decisions_show_the_quote_to_the_user():
    engine.start('帮我画一只猫，背景白色', [])
    d = D()
    d['prompt'] = '一只猫坐在白色背景前，左侧窗户柔光，暖棕与奶白配色，猫位于画面右下，左侧留白。'
    d['decisions'].append({'aspect': '背景色', 'what': '白色背景', 'source': 'user', 'quote': '背景白色'})
    assert '白色背景（你说：「背景白色」）' in ok({'draft': d})['user_text']


# F08、F09 见 test_taste.py（分句口径、撤回权限）；这里补 MCP 管理面
def test_F09_mcp_taste_mutations_are_admin_only(monkeypatch):
    engine.start('我一直喜欢蓝色', [])
    tid = remember({'kind': 'prefer', 'text': '蓝色背景', 'quote': '一直喜欢蓝色'})
    for act in ('edit', 'forget', 'purge'):
        out = mcp_server.call('hex_taste', {'action': act, 'id': tid, **({'text': '鲜红色背景'} if act == 'edit' else {})})
        assert out['ok'] is False and '不开放给模型' in out['errors'][0]
    assert taste.listing()[0]['text'] == '蓝色背景'
    monkeypatch.setenv('HEX_MCP_ADMIN', '1')
    assert mcp_server.call('hex_taste', {'action': 'forget', 'id': tid})['ok']


# F10 —— 畸形请求、损坏状态：结构化错误，服务不退出
def _mcp(lines, home):
    env = {**os.environ, 'HEX_HOME': str(home)}
    p = subprocess.run([sys.executable, '-m', 'hexagent', 'mcp'], cwd=ROOT, env=env, capture_output=True, timeout=30,
                       input=''.join((x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)) + '\n' for x in lines),
                       text=True, encoding='utf-8')
    return p.returncode, [json.loads(x) for x in p.stdout.splitlines() if x.strip()]


def test_F10_malformed_tool_calls_keep_server_alive(tmp_path):
    bad_calls = [('hex_start', {'brief': 17}), ('hex_start', {'brief': '猫咪', 'caps': [17]}), ('hex_turn', {'payload': {'say': 17}}),
                 ('hex_turn', {'payload': {'refs': [{'src': '测试参考', 'found_by': 'host_knowledge', 'why': '猫咪的视觉参考', 'takeaways': 17}]}}),
                 ('hex_turn', {'payload': {'brief': {'set': [{'aspect': '主体', 'value': '猫', 'source': []}]}}}),
                 ('hex_turn', {'payload': []}), ('hex_status', {'session': []}), ('hex_taste', {'action': 'list', 'all': []}),
                 ('hex_guide', []), ('hex_turn', {'payload': {'directions': 17}}), ('nope', {})]
    lines = [{'jsonrpc': '2.0', 'id': 0, 'method': 'tools/call', 'params': {'name': 'hex_start', 'arguments': {'brief': '帮我画一只猫'}}}]
    lines += [{'jsonrpc': '2.0', 'id': i, 'method': 'tools/call', 'params': {'name': n, 'arguments': a}} for i, (n, a) in enumerate(bad_calls, 1)]
    lines += [{'jsonrpc': '2.0', 'id': 90, 'method': 'tools/call', 'params': [1]},
              {'jsonrpc': '2.0', 'id': 91, 'method': 'initialize', 'params': []},
              '{broken', {'jsonrpc': '2.0', 'id': 99, 'method': 'ping'}]
    code, rs = _mcp(lines, tmp_path / 'h')
    byid = {r.get('id'): r for r in rs}
    assert code == 0 and byid[99]['result'] == {}
    for i in range(1, len(bad_calls) + 1):
        assert byid[i]['result']['isError'] is True and not byid[i]['result']['structuredContent'].get('internal'), byid[i]
    assert byid[90]['error']['code'] == -32602 and byid[91]['error']['code'] == -32602


@pytest.mark.parametrize('content', ['{bad', '[]', '{}'])
def test_F10_corrupt_session_is_reported_and_preserved(content):
    engine.start('帮我画一只猫', [])
    p = store.session_path(store.current_id())
    p.write_text(content, encoding='utf-8')
    for call in (lambda: engine.status(), lambda: engine.turn({'user': 'hi'})):
        with pytest.raises(engine.Reject) as e:
            call()
        assert '损坏' in str(e.value) or '结构不对' in str(e.value)
    assert p.read_text(encoding='utf-8') == content
    out = mcp_server.call('hex_status', {})
    assert out['ok'] is False and not out.get('internal')


def test_F10_fuzz_turn_never_raises_unstructured():
    """随机畸形 payload：只能得到 Reject（结构化错误），不能是其他异常。固定种子，可复现。"""
    rnd = random.Random(20261108)
    junk = [None, 17, 1.5, True, '', 'x', [], [1], {}, {'a': 1}, [{}], [None], {'set': 3}, [{'aspect': 1}]]
    keys = sorted(engine.PAYLOAD_KEYS)
    engine.start('帮我画一只猫，背景白色', [])
    for _ in range(600):
        payload = {k: rnd.choice(junk) for k in rnd.sample(keys, rnd.randint(1, 4))}
        try:
            engine.turn(payload)
        except engine.Reject:
            pass


# F11 —— 会话编号不能带路径
@pytest.mark.parametrize('sid', ['../fixture', '../../etc/passwd', 'hx-20261108-000000-zzzz', 'sessions/../x', ''])
def test_F11_session_id_is_validated(sid, home):
    engine.start('帮我画一只猫', [])
    (home / 'fixture.json').write_text(json.dumps(store.load_session()), encoding='utf-8')
    out = mcp_server.call('hex_status', {'session': sid}) if sid else mcp_server.call('hex_status', {'session': '..'})
    assert out['ok'] is False and ('格式不对' in out['errors'][0] or '没有' in out['errors'][0])


def test_F11_current_pointer_is_validated(home):
    engine.start('帮我画一只猫', [])
    (home / 'current').write_text('../fixture', encoding='utf-8')
    assert '合法的会话编号' in rejected({'user': 'hi'})


# F12 —— 审美决定不能只靠一个标签
def test_F12_one_label_cannot_satisfy_three_decisions(monkeypatch):
    monkeypatch.setenv('HEX_STRICT', '1')   # a9-dev8：这道门槛默认只提醒；严格模式下仍拒收
    engine.start('帮我画一只猫', [])
    d = {'model': 'generic', 'prompt': '一只猫在桌子上，桌子在房间里，旁边有一把椅子。',
         'decisions': [{'aspect': '光色构图', 'what': '随便做做', 'source': 'hex', 'why': '测试任意理由'}]}
    err = rejected({'draft': d})
    assert '每条决定只管一件事' in err and '缺少「光」' in err


def test_F12_decision_must_land_in_prompt_and_be_concrete(monkeypatch):
    monkeypatch.setenv('HEX_STRICT', '1')   # a9-dev8：这道门槛默认只提醒；严格模式下仍拒收
    engine.start('帮我画一只猫', [])
    d = D()
    d['decisions'][0] = {'aspect': '光', 'what': '顶部硬光', 'source': 'hex', 'why': '戏剧感'}   # 提示词里写的是左侧窗户柔光
    assert '在最终提示词里找不到' in rejected({'draft': d})
    d = D()
    d['decisions'][1] = {'aspect': '色调', 'what': '默认', 'source': 'hex', 'why': '随便'}
    assert '不是具体的决定' in rejected({'draft': d})


# F13 —— 版本协商
def test_F13_unknown_protocol_version_gets_supported_one():
    r = mcp_server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '9999-99-99'}})
    assert r['result']['protocolVersion'] == mcp_server.PROTOCOL
    r = mcp_server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'initialize', 'params': {'protocolVersion': '2024-11-05'}})
    assert r['result']['protocolVersion'] == '2024-11-05'


def test_lock_serializes_and_recovers_stale(home):
    home.mkdir(parents=True, exist_ok=True)
    lk = home / '.lock'
    lk.write_text('999999 0', encoding='utf-8')
    os.utime(lk, (0, 0))   # 很旧的锁：视为崩溃残留
    engine.start('帮我画一只猫', [])
    assert not lk.exists()
