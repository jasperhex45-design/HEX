"""a5：区分“画面内容”和“流程/记忆/授权/来源说明”（真实 Codex Step E 的两次拒收）。

数据来源：
- REAL：fixtures/a4_synthetic_E/real_E_calls.json 里 Step E 的真实请求与真实输出、real_E_rejected_clean_candidate.txt、real_D_rendered.txt；
- SYNTH：fixtures/a4_synthetic_E/state 是用 a4 源码生成的同构状态（不是测试者的真实 working-state）；
- 其余是这里手写的合成用例。
"""
import copy
import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest

from conftest import look, ok, rejected
from hexagent import cli, engine, mcp_server, store

FIX = Path(__file__).parent / 'fixtures' / 'a4_synthetic_E'
CALLS = json.loads((FIX / 'real_E_calls.json').read_text(encoding='utf-8'))
E1, E2 = [c for c in CALLS if c['tool'] == 'hex_turn']
E_USER = E1['arguments']['payload']['user']
CLEAN = (FIX / 'real_E_rejected_clean_candidate.txt').read_text(encoding='utf-8').strip()
SID = (FIX / 'state' / 'current').read_text().strip()
MOVE_OUT = '请把『参考使用说明』、来源核验、这次不记长期口味、以及『本轮仍先不生成』这类流程说明移到提示词复制区之外；它们不是画面内容。'


def tree_sha(d: Path) -> str:
    h = hashlib.sha256()
    for root, _, files in sorted(os.walk(d)):
        for f in sorted(files):
            p = Path(root) / f
            h.update(str(p.relative_to(d)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()


@pytest.fixture
def e_state(home):
    before = tree_sha(FIX / 'state')
    shutil.copytree(FIX / 'state', home)
    yield home
    assert tree_sha(FIX / 'state') == before          # 合成原件不被改动


def real_payload(call):
    return copy.deepcopy(call['arguments']['payload'])


def canonical_e():
    """宿主按 a5 契约改写的 Step E：user、brief.set、draft.prompt / avoid / decisions 原样，
    只把流程说明从提示词里拿出来放到结构化字段，并按用户这一轮的话更正两条旧的误分类。"""
    p = real_payload(E2)
    p['brief']['classify'] = [
        {'aspect': '排除:把它记成长期口味', 'domain': 'workflow', 'kind': 'memory',
         'why': '原话“不要把它记成长期口味”说的是记忆范围，不是画面内容', 'confirm_quote': MOVE_OUT},
        {'aspect': '排除:求一张照片把所有细节都拍', 'domain': 'workflow', 'kind': 'reference_usage',
         'why': '原话“不要求一张照片把所有细节都拍全”是参考用法说明，旧版本把“不要求”误切成“不要+求”', 'confirm_quote': MOVE_OUT},
        # 真实会话里还有宿主记过的「出图状态」「参考来源标注」等非硬性项，也可以这样归类；合成状态里没有这两项
    ]
    d = p['draft']
    d['model'] = 'generic'
    d['backend'] = {'name': 'Codex 自带的生图能力', 'quote': 'Codex 自带的生图能力'}
    d['notes'] = [{'kind': 'provenance', 'text': 'EP9 参考来自 NIO 官方页面的图库 JPG，拍摄方式未验证，不冒充实拍'},
                  {'kind': 'generation', 'text': '这一版只是待确认稿，本轮不生成'}]
    d['attachments'] = [{'ref': 'r5', 'use': '核对侧面比例'}, {'ref': 'r8', 'use': '核对车头、座舱和轮拱'},
                        {'ref': 'r9', 'use': '补充尾翼轮廓'}, {'ref': 'r6', 'use': '只看局部材质'},
                        {'ref': 'r7', 'use': '只借山水的空间组织'}]
    p['refs'] = [{'id': rid, 'found_by': 'host_search', 'query': 'site.nio.com/ep9 EP9 gallery front spoiler',
                  'selected_by': 'host', 'attached_by': 'operator',
                  'provenance_why': '报告所述：宿主搜索并选定官方图库图片，操作方只下载并附上；不是用户发现的'} for rid in ('r8', 'r9')]
    p['say'] = '按你说的，把流程说明移到了提示词外面；提示词里只剩画面内容。'
    return p


# ---------------------------------------------------------------- 真实复现
def test_real_E_requests_still_rejected_but_with_actionable_errors(e_state):
    with pytest.raises(engine.Reject) as e1:
        engine.turn(real_payload(E1), SID)
    assert any('draft.backend' in x for x in e1.value.errors)       # 出图途径不是模型卡：指向 backend，不猜模型
    with pytest.raises(engine.Reject) as e2:
        engine.turn(real_payload(E2), SID)
    errs = '\n'.join(e2.value.errors)
    assert '把它记成长期口味' in errs and 'brief.classify' in errs and 'confirm_quote' in errs and '不要删掉它或伪造 at' in errs
    assert 'model_why' in errs
    assert 'turn' not in e2.value.retry['fix'] and e2.value.retry['fix'] == ['draft']   # a4 把硬要求错误归到了 turn


def test_canonical_E_accepted_clean_prompt_and_process_outside(e_state):
    old = store.load_session(SID)
    out = engine.turn(canonical_e(), SID)
    s = store.load_session(SID)
    assert len(s['drafts']) == 2 and s['drafts'][0]['hash'] == '08fbce1e619b824e' == old['drafts'][0]['hash']   # 旧稿原样保留
    new = s['drafts'][1]
    assert new['hash'] != '08fbce1e619b824e' and not s['confirmed'] and s['generation'] is None
    prompt = new['rendered']['prompt']
    assert prompt.startswith(CLEAN.rstrip('。'))
    for bad in ('长期口味', '本轮', '参考使用说明', '拍摄方式未验证', 'http'):
        assert bad not in prompt
    text = out['user_text']
    head, tail = text.split('【模型】', 1)
    assert prompt in head and '【给你的说明】' in tail and '【参考附件】' in tail and '【出图方式】你说的「Codex 自带的生图能力」' in tail
    assert '不要把它记成长期口味' in tail and '不要求一张照片把所有细节都拍' in tail
    rec = {r['aspect']: r for r in s['reclassifications']}
    assert rec['排除:把它记成长期口味']['before']['hard'] is True and rec['排除:把它记成长期口味']['confirmed_by'] == MOVE_OUT
    assert rec['排除:求一张照片把所有细节都拍']['after']['domain'] == 'workflow'
    assert s['memory_scope']['quote'] == old['memory_scope']['quote']           # 原有记忆范围不变
    r8 = next(r for r in s['refs'] if r['id'] == 'r8')
    assert r8['found_by'] == 'host_search' and r8['attached_by'] == 'operator' and r8['provenance_history'][0]['before']['found_by'] == 'user'
    assert out['provenance_corrected'] == ['r8', 'r9']


def test_classify_without_user_confirmation_asks_first(e_state):
    p = canonical_e()
    for c in p['brief']['classify']:
        c.pop('confirm_quote', None)
    msg = '\n'.join(pytest.raises(engine.Reject, engine.turn, p, SID).value.errors)
    assert '把它记成长期口味' in msg                                           # 还没同意：仍按画面要求核对，草稿过不了
    p.pop('draft')
    out = engine.turn(p, SID)
    assert set(out['pending_reclassify']) == {'排除:把它记成长期口味', '排除:求一张照片把所有细节都拍'}
    assert '【这些要移到提示词外面吗】' in out['user_text']
    out = engine.turn({'user': '对'}, SID)
    assert {r['aspect'] for r in out['reclassified']} >= {'排除:把它记成长期口味'}
    assert store.load_session(SID)['aspects']['排除:把它记成长期口味']['domain'] == 'workflow'


def test_declined_reclassification_keeps_constraint(e_state):
    p = canonical_e()
    for c in p['brief']['classify']:
        c.pop('confirm_quote', None)
    p.pop('draft')
    engine.turn(p, SID)
    out = engine.turn({'user': '不对，那句也要留在提示词里'}, SID)
    assert '排除:把它记成长期口味' in out['reclassify_dropped']
    a = store.load_session(SID)['aspects']['排除:把它记成长期口味']
    assert a['hard'] is True and 'domain' not in a


def test_workflow_text_cannot_be_put_back_into_prompt(e_state):
    p = canonical_e()
    p['draft']['prompt'] = CLEAN + '这次不要把它记成长期口味。'
    msg = '\n'.join(pytest.raises(engine.Reject, engine.turn, p, SID).value.errors)
    assert '是流程说明' in msg and 'draft.notes' in msg


# ---------------------------------------------------------------- 否定、引用、元指令
@pytest.mark.parametrize('text,present,absent', [
    ('做一张海报，不要出现任何文字和logo', ['排除:文字和logo'], []),
    ('做一张海报，别放水印', ['排除:水印'], []),
    ('参考可以多张互补，不要求一张照片把所有细节都拍全', [], ['排除:求一张照片把所有细节都拍']),
    ('不要紧，慢慢来，做一张猫的海报', [], ['排除:紧']),
    ('做一张海报，标题写着「不要停」', ['画面文字:不要停'], ['排除:停']),
    ('他说过“不要走”这句话，做一张告别主题海报', [], ['排除:走']),
    ('做一张海报，不要把它记成长期口味', ['排除:把它记成长期口味'], []),
])
def test_negation_extraction(text, present, absent):
    engine.start(text, [])
    a = store.load_session()['aspects']
    for k in present:
        assert k in a and a[k]['hard']
    for k in absent:
        assert k not in a
    for k in present:
        if k.startswith('排除:'):
            assert a[k]['domain'] == 'unclassified' and a[k]['origin'] == 'auto'


def _draft(prompt, **kw):
    return {'model': 'generic', 'prompt': prompt, 'decisions': look(), **kw}


VIS = '一只橘猫坐在窗台上，左侧窗光，暖棕和奶白色调，主体居中'


def test_real_visual_negation_still_enforced():
    engine.start('做一张猫的海报，不要出现任何文字', [])
    assert '硬要求「文字」' in rejected({'draft': _draft(VIS)})
    ok({'draft': _draft(VIS, avoid=['文字'])})


def test_fresh_process_negation_host_classifies_and_user_sees_it():
    engine.start('做一张猫的海报，不要把它记成长期口味', [])
    msg = rejected({'draft': _draft(VIS)})
    assert 'brief.classify' in msg and 'confirm_quote' not in msg     # 新抽出、没展示过：宿主可以先归类
    out = ok({'brief': {'classify': [{'aspect': '排除:把它记成长期口味', 'domain': 'workflow', 'kind': 'memory',
                                      'why': '这是记忆范围，不是画面内容'}]}, 'draft': _draft(VIS)})
    assert '【给你的说明】' in out['user_text'] and '不要把它记成长期口味' in out['user_text'].split('【模型】')[1]
    assert store.load_session()['memory_scope']['via'] == 'brief.classify'


def test_shown_visual_constraint_cannot_be_silently_moved_out():
    engine.start('做一张猫的海报，不要出现任何文字', [])
    ok({'draft': _draft(VIS, avoid=['文字'])})
    out = ok({'user': '光再暖一点', 'brief': {'classify': [{'aspect': '排除:文字', 'domain': 'workflow', 'kind': 'other',
                                                             'why': '宿主想移出'}]}})
    assert out['pending_reclassify'] == ['排除:文字']                 # 不会直接移出，先问用户
    assert store.load_session()['aspects']['排除:文字']['hard'] is True


def test_brief_set_workflow_item_rules():
    engine.start('做一张猫的海报，本轮先不生成', [])
    assert 'hard' in rejected({'brief': {'set': [{'aspect': '出图状态', 'source': 'user', 'quote': '本轮先不生成', 'domain': 'workflow',
                                                    'kind': 'generation', 'hard': True}]}})
    assert 'kind' in rejected({'brief': {'set': [{'aspect': '出图状态', 'source': 'user', 'quote': '本轮先不生成', 'domain': 'workflow'}]}})
    ok({'brief': {'set': [{'aspect': '出图状态', 'source': 'user', 'quote': '本轮先不生成', 'domain': 'workflow', 'kind': 'generation'}]}})
    assert 'brief.classify' in rejected({'brief': {'set': [{'aspect': '出图状态', 'source': 'user', 'quote': '本轮先不生成',
                                                              'domain': 'visual'}]}})
    out = ok({'draft': _draft(VIS)})
    assert '出图/暂不生成：「本轮先不生成」' in out['user_text']


def test_backend_notes_attachments_and_process_hint_warning():
    engine.start('做一张猫的海报，用 Codex 自带的生图能力出', ['search'])
    assert 'draft.backend' in rejected({'draft': _draft(VIS, backend={'name': 'Codex 自带的生图能力', 'quote': '我编的原话'})})
    assert 'draft.attachments' in rejected({'draft': _draft(VIS, attachments=[{'ref': 'r99', 'use': '核对'}])})
    out = ok({'draft': _draft(VIS + '。本轮仍先不生成', backend={'name': 'Codex 自带的生图能力', 'quote': 'Codex 自带的生图能力'},
                              notes=[{'kind': 'generation', 'text': '先看稿，不生成'}])})
    assert any('像流程/来源说明' in w for w in out['warnings'])
    assert '【出图方式】' in out['user_text'] and '出图/暂不生成：先看稿，不生成' in out['user_text']
    s = store.load_session()
    assert s['drafts'][-1]['backend']['verified_by_hex'] is False


def test_ticket_keeps_prompt_visual_only(monkeypatch):
    monkeypatch.setenv('HEX_ALLOW_GEN', '1')
    monkeypatch.delenv('HEX_NO_GEN', raising=False)
    engine.start('做一张猫的海报，不要把它记成长期口味', ['generate'])
    ok({'brief': {'classify': [{'aspect': '排除:把它记成长期口味', 'domain': 'workflow', 'kind': 'memory', 'why': '记忆范围'}]},
        'draft': _draft(VIS, notes=[{'kind': 'other', 'text': '附件另发'}])})
    ok({'user': '确认'})
    out = ok({'user': '出1张'})
    t = out['generation']['ticket']                       # 只在隔离目录发工单，测试里不执行
    assert '长期口味' not in json.dumps(t['prompt'], ensure_ascii=False)
    assert any('长期口味' in json.dumps(w, ensure_ascii=False) for w in t['workflow'])


# ---------------------------------------------------------------- 参考来源更正
def test_ref_provenance_correction_rules(e_state):
    base = {'user': '补一下参考来源', 'refs': [{'id': 'r8', 'found_by': 'host_search', 'query': 'site.nio.com/ep9'}]}
    assert 'provenance_why' in '\n'.join(pytest.raises(engine.Reject, engine.turn, base, SID).value.errors)
    bad = copy.deepcopy(base)
    bad['refs'][0].update({'provenance_why': '宿主搜索并选定', 'attached_by': 'robot'})
    assert 'attached_by' in '\n'.join(pytest.raises(engine.Reject, engine.turn, bad, SID).value.errors)
    newref = {'user': '补一下参考来源', 'refs': [{'src': '《某片》', 'found_by': 'host_knowledge', 'why': '对应用户说的东方意境',
                                               'takeaways': ['远山逐层变浅'], 'provenance_why': '多余'}]}
    assert 'provenance_why' in '\n'.join(pytest.raises(engine.Reject, engine.turn, newref, SID).value.errors)


# ---------------------------------------------------------------- 旧会话的只读检查
def test_legacy_session_report_read_only(e_state):
    p = e_state / 'sessions' / f'{SID}.json'
    h0 = hashlib.sha256(p.read_bytes()).hexdigest()
    rep = engine.legacy_session_report(SID)
    assert hashlib.sha256(p.read_bytes()).hexdigest() == h0
    rows = {r['aspect']: r for r in rep['legacy_hard_items']}
    assert rows['排除:求一张照片把所有细节都拍']['a5_extractor_would_produce_same'] is False
    assert rows['排除:把它记成长期口味']['a5_extractor_would_produce_same'] is True
    assert all(r['needs_user_confirm_to_move_out'] for r in rows.values())
    out = mcp_server.call('hex_status', {'session': SID, 'legacy_report': True})
    assert out['read_only'] and len(out['legacy_hard_items']) == len(rows)
    assert cli.main(['migrate', '--session', SID, '--apply']) == 1
    assert hashlib.sha256(p.read_bytes()).hexdigest() == h0
