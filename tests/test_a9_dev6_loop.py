"""a9-dev6：出图路线（本机扫描）→ 样图 → 看图诊断 + 找参考 + 修改方案 → 用户点头 → 新稿 → 再出样图。

来源：用户 2026-11-09 用 HEX + Codex 做明日香海报的整段记录——
「为啥还给我提示词」「那你出图呀」「你要给我修改方案 其次你没去找素材」「设计思路每一回都要参考 优化 迭代」，
以及同一版被出图服务连续拦了 4 次仍原样重试。
"""
import os

import pytest

from conftest import look, ok, rejected
from hexagent import backends, engine, mcp_server, store

VIS = '中景，人物位于画面右侧，海边黄昏，低位暖光，深海军蓝与灰红色调，左侧留出竖向标题区'


@pytest.fixture
def codex_home(tmp_path, monkeypatch):
    ch = tmp_path / 'codexhome'
    (ch / 'skills' / '.system' / 'imagegen').mkdir(parents=True)
    (ch / 'config.toml').write_text(
        "[mcp_servers.node_repl]\ncommand = 'x'\n\n[mcp_servers.comfy-local]\ncommand = 'y'\n\n[mcp_servers.comfy-local.env]\n"
        "COMFYUI_URL = 'http://127.0.0.1:8188'\n\n[mcp_servers.hex]\ncommand = 'z'\n", encoding='utf-8')
    monkeypatch.setenv('CODEX_HOME', str(ch))
    monkeypatch.setenv('HEX_BACKENDS_SCAN', '1')
    monkeypatch.setattr(backends, 'CLI_NAMES', [])
    for env, _, _ in backends.API_ENV:
        monkeypatch.delenv(env, raising=False)
    return ch


def _draft(prompt=VIS, **kw):
    return {'model': 'gpt-image', 'prompt': prompt, 'decisions': look('低位暖光', '深海军蓝与灰红', '人物位于画面右侧'), **kw}


def _to_first_image(codex_home):
    out = engine.start('做一张明日香的海报', ['search', 'generate'], host='codex')
    assert [b['label'] for b in out['backends']['found']] == ['Codex 自带生图', 'ComfyUI（本机）']
    ok({'user': 'Codex 自带生图'})
    out = ok({'draft': _draft()})
    t = out['generation']['ticket']
    ok({'outcome': {'ticket': t['draft_id'], 'status': 'completed', 'evidence': 'host_observed', 'artifacts': [{'label': 'v1.png'}]}})
    return t


# ---------------------------------------------------------------- 本机扫描
def test_detect_reads_names_only_and_skips_hex(codex_home, monkeypatch):
    monkeypatch.setenv('ARK_API_KEY', 'secret-value-should-never-appear')
    found = backends.detect('codex')
    ids = [b['id'] for b in found]
    assert ids[:2] == ['host:codex-imagegen', 'mcp:comfy-local']
    assert 'mcp:hex' not in ids and 'mcp:node_repl' not in ids
    assert any(b['kind'] == 'api' and b['model'] == 'seedream' for b in found)
    assert 'secret-value' not in repr(found)


def test_scan_off_and_user_declared(home, monkeypatch):
    monkeypatch.setenv('HEX_BACKENDS_SCAN', '0')
    (home).mkdir(parents=True, exist_ok=True)
    (home / 'backends.json').write_text('[{"label": "小云雀", "model": "seedream", "how": "用小云雀 CLI"}]', encoding='utf-8')
    found = backends.detect('codex')
    assert [b['label'] for b in found] == ['小云雀']
    assert backends.options(found) == ['小云雀', backends.PROMPT_ONLY['label']]


def test_route_question_comes_early_with_detected_options(codex_home, monkeypatch):
    # a9-dev8：宿主自己能出图时不再问（见 test_a9_dev8_vision.py）；这里测“宿主没有自带生图、但本机有别的途径”时仍然早问
    monkeypatch.setattr(backends, '_host_builtin', lambda host_key: [])
    out = engine.start('一个和尚看这套壁画 在一个佛塔里', ['search'], host='codex')
    ok({'brief': {'set': [{'aspect': '主体', 'source': 'user', 'quote': '一个和尚看这套壁画'}]}})
    sa = engine.status()['next'].get('suggested_ask') or []
    route_q = [q for q in sa if q['aspect'] == '模型']
    assert route_q and route_q[0]['options'][0] == 'ComfyUI（本机）'
    assert backends.PROMPT_ONLY['label'] in route_q[0]['options']


def test_brief_naming_the_builtin_sets_route(codex_home):
    engine.start('用codex自己的生图模型出一张明日香海报', ['search'], host='codex')
    s = engine.status()
    assert s['understood']['模型']['value'] == 'gpt-image' and s['understood']['模型']['source'] == 'picked'


# ---------------------------------------------------------------- 样图：选了途径就直接出，不先甩提示词
def test_draft_with_route_issues_preview_without_dumping_prompt(codex_home, preview_enabled):
    out = engine.start('做一张明日香的海报', ['search', 'generate'], host='codex')
    assert out['route']['id'] == 'host:codex-imagegen'   # a9-dev8：宿主自己能出图，开工就定了
    ok({'user': 'Codex 自带生图'})
    out = ok({'draft': _draft()})
    g = out['generation']
    assert g['issued'] and g['preview'] and g['ticket']['count'] == 1
    assert g['ticket']['prompt']['prompt'].startswith('中景')
    assert '样图' in out['user_text'] and VIS not in out['user_text'] and '【提示词】' not in out['user_text']
    assert out['next']['do'] == 'generate_preview'


def test_prompt_only_route_keeps_confirm_flow(codex_home):
    engine.start('做一张明日香的海报', ['search'], host='codex')
    ok({'user': '只要提示词，我自己去出图'})
    out = ok({'draft': _draft(model='generic')})
    assert 'generation' not in out and '【提示词】' in out['user_text']


def test_kill_switch_still_wins(codex_home, monkeypatch, preview_enabled):
    monkeypatch.setenv('HEX_NO_GEN', '1')
    engine.start('做一张明日香的海报', ['search', 'generate'], host='codex')
    ok({'user': 'Codex 自带生图'})
    out = ok({'draft': _draft()})
    assert out['generation']['issued'] is False and '【提示词】' in out['user_text']


# ---------------------------------------------------------------- 每一轮：诊断 → 参考 → 修改方案 → 点头 → 新稿
def test_feedback_requires_research_and_plan_before_next_draft(codex_home, monkeypatch, preview_enabled):
    monkeypatch.setenv('HEX_STRICT', '1')   # a9-dev8：这道门槛默认只提醒；严格模式下仍拒收
    _to_first_image(codex_home)
    out = ok({'user': '不够好看'})
    assert out['next']['do'] == 'critique_research_plan'
    assert '修改方案' in rejected({'draft': _draft(VIS + '，人物放大')})
    # 方案没有这一轮找来的参考：不收
    err = rejected({'revision': {'problems': [{'what': '人物太小，天空占比过大'}],
                                 'changes': [{'what': '人物放大到腰部以上', 'why': '海报需要一眼认出主体'}]}})
    assert '找参考' in err
    out = ok({'refs': [{'src': 'Studio Khara 官方明日香人物海报', 'found_by': 'host_search', 'query': '明日香 官方 海报', 'seen': 'none',
                        'why': '看官方海报怎样组织人物与留白', 'takeaways': ['人物占画面三分之二', '发丝形成斜向动势']}],
              'revision': {'problems': [{'what': '人物太小，天空占比过大'}],
                           'changes': [{'what': '人物放大到腰部以上，置于右侧', 'why': '海报需要一眼认出主体', 'ref': 'r1'}]}})
    assert '修改方案' in out['user_text'] and 'Studio Khara' in out['user_text']
    # a9-dev7：选了能出图的途径，方案发出去就直接出下一版，不等用户点头
    assert out['next']['do'] == 'draft' and out['user_text'].endswith('修订方案已记录。')
    out = ok({'draft': _draft(VIS + '，人物放大到腰部以上')})
    assert out['generation']['issued'] and out['next']['do'] == 'generate_preview'


def test_user_can_waive_the_plan(codex_home, preview_enabled):
    _to_first_image(codex_home)
    ok({'user': '不够好看，别问了直接改'})
    assert rejected({'draft': _draft(VIS + '，人物放大')})
    out = ok({'draft': _draft(VIS + '，人物放大', research_skip={'quote': '别问了直接改'})})
    assert out['generation']['issued']


def test_loop_off_keeps_old_behaviour(codex_home, monkeypatch):
    monkeypatch.setenv('HEX_LOOP', '0')
    engine.start('做一张明日香的海报', ['search'], host='codex')
    out = ok({'user': 'Codex 自带生图'})
    assert 'route' not in out
    assert '【提示词】' in ok({'draft': _draft(model='generic')})['user_text']


# ---------------------------------------------------------------- 被拦：最多原样重试一次，之后必须改写或换途径
def test_blocked_twice_forces_rework(codex_home, preview_enabled):
    engine.start('做一张明日香的海报', ['search', 'generate'], host='codex')
    ok({'user': 'Codex 自带生图'})
    t = ok({'draft': _draft()})['generation']['ticket']
    blk = {'ticket': t['draft_id'], 'status': 'blocked', 'evidence': 'host_observed'}
    out = ok({'outcome': blk})
    assert out['next']['do'] == 'retry_once_or_rework' and out['next']['alternatives'] == ['ComfyUI（本机）']
    out = ok({'outcome': blk})
    assert out['next']['do'] == 'rework_blocked' and any('原创角色' in h for h in out['next']['help'])
    out = ok({'draft': _draft()})   # 同一版原样再交：不发样图工单
    assert out['generation']['issued'] is False and out['generation']['reason'] == 'blocked_repeat'


# ---------------------------------------------------------------- 选择卡：选项在前，自由输入框在后
def test_elicitation_field_order_survives_alphabetical_sorting():
    form, fields = mcp_server.build_form([{'q': '画面更侧重什么？', 'aspect': '构图', 'options': ['塔内远景', '人物近景', '壁画特写']},
                                          {'q': '用哪个出图？', 'aspect': '模型', 'options': ['Codex 自带生图', '只要提示词，我自己去出图']}])
    keys = list(form['requestedSchema']['properties'])
    assert keys[-1] == 'z_other' and sorted(keys) == keys


# ---------------------------------------------------------------- a9-dev7：明日香记录 hex-4 里的三处卡点
def test_anime_look_is_not_a_video_request():
    from hexagent import phrases
    for t in ('保留动画角色的二维绘制感', '二维动画风格的海报', '动画里的人物', 'animation style poster'):
        assert not phrases.is_video(t), t
    for t in ('做一段动画', '做个30秒视频', '帮我出个短片'):
        assert phrases.is_video(t), t


def test_saying_static_poster_clears_video_without_keyframe_detour(codex_home):
    engine.start('明日香', ['search'], host='codex')
    out = ok({'user': '想做成一段动画'})
    assert engine.status()['next']['do'] == 'wait'
    out = ok({'user': '这是静态海报'})
    assert out.get('video_cleared') == '这是静态海报'
    assert engine.status()['next']['do'] != 'wait' or '视频' not in engine.status()['next'].get('say', '')


def test_ok_after_preview_is_not_approval_but_confirm_is(codex_home, preview_enabled):
    _to_first_image(codex_home)   # dev17：交付的是图，「ok / 不错 / 你定」都不算点头，只有用户自己说「确认 / 就这版」才算
    for t in ('ok', '不错', '你定'):
        assert ok({'user': t})['user_reply_is'] in ('ambiguous', 'delegate') and not store.load_session()['confirmed'], t
    ok({'user': '确认'})
    c = store.load_session()['confirmed']
    assert c['image'] == store.load_session()['receipts'][-1]['id'] and c['gate'] == 'unverified'   # 宿主不能看图：关卡没跑


def test_ok_without_image_route_still_asks_to_confirm(codex_home):
    engine.start('做一张明日香的海报', ['search'], host='codex')
    ok({'user': '只要提示词，我自己去出图'})
    ok({'draft': _draft(model='generic')})
    out = ok({'user': 'ok'})
    assert out['user_reply_is'] == 'ambiguous'


def test_handoff_keeps_route_and_decided_aspects(codex_home, preview_enabled):
    out = engine.start('做一张明日香的海报', ['search', 'generate'], host='codex')
    ok({'user': 'Codex 自带生图', 'brief': {'set': [{'aspect': '主体', 'source': 'user', 'quote': '明日香'}]}})
    new = engine.start('这是静态海报', ['search', 'generate'], host='codex', handoff_from={'session': out['session']})
    assert {'route', 'aspects'} <= set(new['handoff_from']['inherits'])
    s = engine.status()
    assert s['understood']['主体']['value'] and s['understood']['模型']['value'] == 'gpt-image'
    out = ok({'draft': _draft()})
    assert out['generation']['issued'] and out['generation']['preview']
