"""a6：Codex 真实 EP9 用例（G/H1）汇总的 C1–C11。

数据来源：
- REAL：fixtures/a5_synthetic_GH1/real_ticket_G2.json、real_feedback_output_H1.json（原样）；
- SYNTH：fixtures/a5_synthetic_GH1/state 是用 a5 源码生成的同构状态（不是测试者的真实 G 会话）；
- 回执（outcome）里的内容都是合成的：本沙盒没有执行过任何出图，也没有原生服务的执行记录。
按“类别”写，不只盯那一句话：每类都有真实原句 + 换一种说法 + 反例（必须仍然生效的画面要求）。
"""
import copy
import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest

from conftest import look, ok, rejected
from hexagent import cli, engine, store

FIX = Path(__file__).parent / 'fixtures' / 'a5_synthetic_GH1'
SID = (FIX / 'state' / 'current').read_text().strip()
H1 = json.loads((FIX / 'real_feedback_output_H1.json').read_text(encoding='utf-8'))
G2 = json.loads((FIX / 'real_ticket_G2.json').read_text(encoding='utf-8'))
VIS = '一只橘猫坐在窗台上，左侧窗光，暖棕和奶白色调，主体居中'


def tree_sha(d: Path) -> str:
    h = hashlib.sha256()
    for root, _, files in sorted(os.walk(d)):
        for f in sorted(files):
            p = Path(root) / f
            h.update(str(p.relative_to(d)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()


@pytest.fixture
def gh1(home):
    before = tree_sha(FIX / 'state')
    shutil.copytree(FIX / 'state', home)
    yield home
    assert tree_sha(FIX / 'state') == before


def _draft(prompt=VIS, **kw):
    return {'model': 'generic', 'prompt': prompt, 'decisions': look(), **kw}


def _issue_ticket(monkeypatch, brief='做一张猫的海报'):
    monkeypatch.setenv('HEX_ALLOW_GEN', '1')
    engine.start(brief, ['generate'])
    ok({'draft': _draft()})
    ok({'user': '确认'})
    return ok({'user': '出1张'})['generation']['ticket']


# ================================================================ C1 自动“不要…”候选：不截断、不越过引号、当场摆出来
@pytest.mark.parametrize('text,key', [
    (H1['understood']['排除:因为背景改好了就说全部通']['quote'] + '过', '排除:因为背景改好了就说全部通过'),   # 真实原句
    ('不要因为一处好看就把整张图判成合格', '排除:因为一处好看就把整张图判成合格'),                         # 换一种说法
    ('不要把这次的选择当成以后的默认做法', '排除:把这次的选择当成以后的默认做法'),
])
def test_C1_long_negations_kept_whole_and_surfaced(text, key):
    out = engine.start('做一张猫的海报。' + text + '。', [])
    a = store.load_session()['aspects']
    assert key in a and a[key]['domain'] == 'unclassified' and a[key]['origin'] == 'auto'
    assert [c['aspect'] for c in out['candidates']] == [key]


def test_C1_feedback_candidate_classified_in_same_turn_without_confirm(monkeypatch):
    _issue_ticket(monkeypatch)
    out = ok({'user': '车还是太大。不要因为背景改好了就说全部通过。'})
    assert out['next']['do'] == 'resolve' and out['candidates'][0]['aspect'] == '排除:因为背景改好了就说全部通过'
    out = ok({'brief': {'classify': [{'aspect': '排除:因为背景改好了就说全部通过', 'domain': 'workflow', 'kind': 'review',
                                      'why': '这是对怎么评价结果的要求，不是画面内容'}]}})
    assert out['reclassified'][0]['kind'] == 'review' and 'candidates' not in out


def test_C1_real_visual_negation_in_feedback_still_enforced(monkeypatch):
    _issue_ticket(monkeypatch)
    ok({'user': '下一张不要出现任何文字'})
    assert '硬要求「文字」' in rejected({'draft': _draft()})          # 画面要求不会被弱化
    ok({'draft': _draft(avoid=['文字'])})


def test_C1_quoted_negation_is_not_a_requirement():
    engine.start('做一张海报，标题写着「不要停下」', [])
    a = store.load_session()['aspects']
    assert '画面文字:不要停下' in a and not any(k.startswith('排除:') for k in a)


def test_C1_clause_stops_at_quote_boundary():
    engine.start('做一张猫的海报，不要大面积大面积的高饱和霓虹色块『赛博』那种', [])
    a = store.load_session()['aspects']
    ks = [k for k in a if k.startswith('排除:')]
    assert ks == ['排除:大面积大面积的高饱和霓虹色块'] and '『' not in a[ks[0]]['quote']


# ================================================================ C3 / C7 归属：只有用户原话才标“你说的”，补全分句不越过引号
def test_C3_host_workflow_not_rendered_as_user_words():
    engine.start('做一张猫的海报', [])
    out = ok({'brief': {'set': [{'aspect': '参考充分性', 'value': '两张参考已够用', 'source': 'hex', 'why': '宿主判断',
                                 'domain': 'workflow', 'kind': 'reference_usage'}]}, 'draft': _draft()})
    line = next(x for x in out['user_text'].splitlines() if '两张参考已够用' in x)
    assert '你说的' not in line and '我的说明' in line


def test_C3_reproduced_on_a5_state_then_fixed(gh1):
    old = json.loads((gh1 / 'sessions' / f'{SID}.json').read_text(encoding='utf-8'))
    shown = next(m['text'] for m in old['messages'] if m['role'] == 'hex' and '【提示词】' in m['text'])
    assert '「四张参考互补已足够推进本稿，隐藏尾翼连接仍未核实」（你说的）' in shown        # a5 的错误（同构复现）
    o = engine._outside(old, [], [], None)
    assert any(w.get('source') == 'hex' and '我的' not in json.dumps(w, ensure_ascii=False) for w in o['workflow'])
    from hexagent import render
    txt = '\n'.join(render.outside_lines(o))
    assert '四张参考互补已足够推进本稿，隐藏尾翼连接仍未核实（我的说明，不是你的原话）' in txt


def test_C7_full_clause_does_not_cross_closing_quote():
    engine.start('请把『不要把它记成长期口味』以及参考来源、先不生成这些说明移出提示词', [])
    out = ok({'brief': {'set': [{'aspect': '记忆', 'source': 'user', 'quote': '不要把它记成长期口味', 'domain': 'workflow', 'kind': 'memory'}]},
              'draft': _draft()})
    line = next(x for x in out['user_text'].splitlines() if '记忆范围' in x)
    assert '「不要把它记成长期口味」（你说的）' in line and '以及' not in line


# ================================================================ C6 来源：用户说过 / 用户采用的，不能标成“我替你定的”
def test_C6_hex_label_rejected_when_user_said_it_verbatim():
    engine.start('做一张猫的海报，侧后方柔光和前侧轻补', [])
    d = _draft(VIS + '，侧后方柔光和前侧轻补')
    d['decisions'] = [{'aspect': '光', 'what': '侧后方柔光和前侧轻补', 'source': 'hex', 'why': '宿主以为是自己定的'}] + look()[1:]
    out = engine.turn({'draft': d})   # dev14：来源标错只提醒，HEX 改记成 source=user
    assert any('已改记成 source=user' in w for w in out['warnings'])


def test_C6_adopted_source_rendered_as_user_choice():
    engine.start('做一张猫的海报', [])
    ok({'user': '就按你说的那种窗边侧光来'})
    d = _draft()
    d['decisions'] = [{'aspect': '光', 'what': '左侧窗光', 'source': 'adopted', 'quote': '就按你说的那种窗边侧光来'}] + look()[1:]
    out = ok({'draft': d})
    assert '左侧窗光（你采用了：「就按你说的那种窗边侧光来」）' in out['user_text']
    assert '左侧窗光' not in out['user_text'].split('【我替你定的】')[-1].split('【按你说的】')[0] or '【我替你定的】' not in out['user_text']


# ================================================================ C5 只限本次：不引导长期学习
def test_C5_once_scope_footer_and_next(monkeypatch):
    monkeypatch.setenv('HEX_ALLOW_GEN', '1')
    engine.start('做一张猫的海报，这次只针对本张，不记成长期口味', ['generate'])
    ok({'memory_scope': {'session_only': True, 'quote': '这次只针对本张，不记成长期口味'}, 'user': '这次只针对本张，不记成长期口味'})
    ok({'draft': _draft()})
    out = ok({'user': '确认'})
    assert '不会记成你的长期口味' in out['user_text'] and '下次更快更准' not in out['user_text']
    assert 'learn' not in out['next']['say'] or '不要引导' in out['next']['say']
    out = ok({'user': '出1张'})
    out = ok({'user': '车还是太大'})
    assert out['next']['do'] != 'learn'


def test_C5_default_footer_unchanged_without_scope():
    engine.start('做一张猫的海报', [])
    ok({'draft': _draft()})
    assert '下次更快更准' in ok({'user': '确认'})['user_text']


# ================================================================ C4 重复同一个 pick：幂等
D2 = [{'name': '暖窗', 'picture': '猫在窗台', 'light': '左侧窗光', 'color': '暖棕', 'composition': '居中', 'fits': '呼应「猫的海报」'},
      {'name': '冷夜', 'picture': '猫在夜里', 'light': '顶部冷光', 'color': '深蓝', 'composition': '偏左', 'fits': '呼应「猫的海报」'}]


def test_C4_repeated_same_pick_with_refinement_is_idempotent():
    engine.start('做一张猫的海报', [])
    ok({'directions': D2})
    ok({'user': '选第一个', 'pick': {'direction': 1, 'quote': '选第一个'}})
    ref = {**D2[0], 'name': '暖窗·细化', 'fits': '呼应「选第一个」'}
    out = ok({'user': '第一个整体保留，再细一点', 'pick': {'direction': 1, 'quote': '第一个整体保留'}, 'directions': [ref]})
    assert any('已经选过了' in w for w in out['warnings']) and store.load_session()['picked']['refinements']


def test_C4_different_pick_after_choice_explains():
    engine.start('做一张猫的海报', [])
    ok({'directions': D2})
    ok({'user': '选第一个', 'pick': {'direction': 1, 'quote': '选第一个'}})
    ok({'say': '好的'})
    assert '不要再写 pick' in rejected({'user': '换第二个', 'pick': {'direction': 2, 'quote': '换第二个'}})


# ================================================================ C8 generate 只能在开始时声明：早说明 + 诚实交接
def test_C8_capability_note_and_handoff(gh1):
    out = engine.start('做一张猫的海报', ['search'])
    assert 'generate' in out['capability_note']
    assert 'handoff' in rejected({'user': '出图吧', 'caps_update': {'add': ['generate'], 'why': '想出图'}})
    store.set_current(SID)
    hp = engine.handoff(SID)
    assert hp['read_only'] and hp['last_draft_proposal']['prompt'] == G2['prompt']['prompt'] and 'confirmed' not in json.dumps(hp['how_to_use'])
    new = engine.start('（新会话）按交接出一张', ['generate'], 'test', {'session': SID, 'draft_hash': hp['from_draft_hash']})
    s = store.load_session(new['session'])
    assert s['handoff_from']['session'] == SID and s['confirmed'] is None and s['generation'] is None and s['drafts'] == []
    with pytest.raises(engine.Reject):
        engine.start('x', [], '', {'session': SID, 'draft_hash': 'deadbeef'})


# ================================================================ C9 参考来源改了、why 没改：提醒
def test_C9_provenance_change_without_why_warns():
    engine.start('做一张猫的海报 https://example.com/cat.jpg', ['search'])
    up = {'id': 'r1', 'found_by': 'host_search', 'query': 'cat window', 'selected_by': 'host', 'attached_by': 'operator',
          'takeaways': ['左侧窗光'], 'provenance_why': '宿主搜到并选定，操作方附上'}
    out = ok({'user': '那张其实是你搜的', 'refs': [up]})
    assert any('why 还是旧文字' in w for w in out['warnings'])
    out = ok({'user': '再改一下', 'refs': [{'id': 'r1', 'attached_by': 'host', 'provenance_why': '宿主自己附上', 'keep_why': True}]})
    assert not any('why 还是旧文字' in w for w in out.get('warnings', []))


# ================================================================ C10 出图途径已知：不再问模型
def test_C10_backend_known_no_model_question():
    engine.start('做一张猫的海报，用 Codex 自带的生图能力', [])
    out = ok({'draft': _draft(backend={'name': 'Codex 自带的生图能力', 'quote': 'Codex 自带的生图能力'})})
    line = next(x for x in out['user_text'].splitlines() if x.startswith('【模型】'))
    assert '告诉我你用哪个模型' not in line and '不需要你再提供' in line


# ================================================================ C11 草稿阶段的说明，确认后标上阶段
def test_C11_stage_labels_after_confirm(monkeypatch):
    monkeypatch.setenv('HEX_ALLOW_GEN', '1')
    engine.start('做一张猫的海报，现在不生成', ['generate'])
    ok({'brief': {'set': [{'aspect': '当前流程', 'source': 'user', 'quote': '现在不生成', 'domain': 'workflow', 'kind': 'generation'}]},
        'draft': _draft(notes=[{'kind': 'generation', 'text': '本轮仅展示未确认草稿，不生成'}])})
    out = ok({'user': '确认'})
    assert '写于展示草稿时' in out['user_text'] and '已被第' in out['user_text']
    t = ok({'user': '出1张'})['generation']['ticket']
    assert all('stage' in w for w in t['workflow'] if '不生成' in json.dumps(w, ensure_ascii=False))
    assert '本轮仅展示未确认草稿，不生成' in json.dumps(t['workflow'], ensure_ascii=False)    # 原文不改


# ================================================================ C2 工单 → 回执 → 评价 → 定向修改（全部是合成回执）
def test_C2_no_ticket_no_receipt_but_untracked_review():
    engine.start('做一张猫的海报', [])
    ok({'draft': _draft()})
    ok({'user': '确认'})          # 没开出图：没有工单（相当于 F2 的 issued=false）
    assert '没有发出过出图工单' in rejected({'outcome': {'ticket': 'x', 'status': 'completed', 'evidence': 'operator_log',
                                                          'artifacts': [{'label': 'F2.png'}]}})
    out = ok({'user': '外面那张图背景太常规了', 'review': {'receipt': None, 'basis': 'untracked', 'verdict': 'fail',
                                                           'quote': '背景太常规了', 'reviewer': 'proxy'}})
    assert out['review']['basis'] == 'untracked' and '不是 HEX 工单出的' in out['user_text']


def test_C2_receipt_rules(monkeypatch):
    t = _issue_ticket(monkeypatch)
    assert 'evidence=none' in rejected({'outcome': {'ticket': t['hash'], 'status': 'completed', 'evidence': 'none', 'artifacts': [{'label': 'a'}]}})
    assert 'sha256' in rejected({'outcome': {'ticket': t['hash'], 'status': 'completed', 'evidence': 'operator_log',
                                             'artifacts': [{'label': 'a', 'sha256': 'XYZ'}]}})
    out = ok({'outcome': {'ticket': t['hash'], 'status': 'unknown', 'evidence': 'none'}})
    assert out['receipt']['verified_by_hex'] is False and out['receipt']['status'] == 'unknown'
    assert 'supersedes' in rejected({'outcome': {'ticket': t['hash'], 'status': 'completed', 'evidence': 'host_observed',
                                                 'artifacts': [{'label': 'G2.png'}]}})
    out = ok({'outcome': {'ticket': t['hash'], 'status': 'completed', 'evidence': 'host_observed', 'artifacts': [{'label': 'G2.png'}],
                          'backend': {'name': 'Codex 自带生图', 'model': 'unknown'}, 'supersedes': 'o1'}})
    s = store.load_session()
    assert [r['id'] for r in s['receipts']] == ['o1', 'o2'] and s['receipts'][0]['status'] == 'unknown'   # 旧回执不被改


def test_C2_review_partial_drives_revision(monkeypatch):
    monkeypatch.setenv('HEX_LOOP', '0')   # a6 的行为：评价后直接出新稿（a9-dev6 的循环见 test_a9_dev6_loop.py）
    t = _issue_ticket(monkeypatch)
    ok({'outcome': {'ticket': t['hash'], 'status': 'completed', 'evidence': 'operator_log', 'artifacts': [{'label': 'G2.png'}]}})
    assert '部分达标' in rejected({'user': '背景好了，车还是太大', 'review': {'receipt': 'o1', 'verdict': 'pass', 'quote': '背景好了',
                                                                         'fix': [{'what': '车更小', 'quote': '车还是太大'}]}})
    out = ok({'user': '背景好了，车还是太大', 'review': {'receipt': 'o1', 'verdict': 'partial', 'quote': '背景好了，车还是太大', 'reviewer': 'proxy',
                                                    'kept': [{'what': '背景', 'quote': '背景好了'}],
                                                    'fix': [{'what': '车占画宽更小', 'quote': '车还是太大'}],
                                                    'host_observation': '（合成）宿主看图：车约占画宽四分之三'}})
    assert out['next']['do'] == 'revise' and '受托的代理' in out['user_text'] and 'HEX 没有看图' in out['user_text']
    out = ok({'draft': _draft()})
    assert any('车占画宽更小' in w for w in out['warnings'])          # 新稿没写到：提醒（不拒收）
    assert store.load_session()['open_targets'][0]['addressed_in']['found_in_prompt'] is False


# ================================================================ 旧状态续用（a5 → a6）：只读检查、备份、补记评价
def test_preserved_a5_state_continuation(gh1, tmp_path):
    rep = engine.legacy_session_report(SID)
    row = next(r for r in rep['legacy_hard_items'] if r['aspect'] == '排除:因为背景改好了就说全部通')
    assert row['a5_extractor_would_produce_same'] is False              # 键名沿用 a5；值按当前（a6）规则：不再截断
    dest = tmp_path / 'backup-new'
    assert cli.main(['backup', str(dest)]) == 0 and (dest / 'sessions' / f'{SID}.json').exists()
    assert cli.main(['backup', str(dest)]) == 1                         # 已存在：拒绝，不覆盖
    st = engine.status(SID)
    assert st['next']['do'] in ('record_outcome', 'resolve', 'learn', 'review_or_revise')
    gen = store.load_session(SID)['generation']
    fb = next(m for m in store.load_session(SID)['messages'] if m['role'] == 'user' and '全部通过' in m['text'])
    out = engine.turn({'outcome': {'ticket': gen['hash'], 'status': 'completed', 'evidence': 'operator_log',
                                   'artifacts': [{'label': 'G2（合成回执，按测试者报告的文件名）'}],
                                   'backend': {'name': G2['backend']['name'], 'model': 'unknown'}, 'references_used': 'unknown',
                                   'note': 'SYNTHETIC fixture：不是原生服务的执行记录'},
                       'review': {'receipt': 'o1', 'from_seq': fb['seq'], 'verdict': 'partial', 'quote': '车还是偏大', 'reviewer': 'proxy',
                                  'kept': [{'what': '背景层次与横雾', 'quote': '背景比第一张更接近了'}],
                                  'fix': [{'what': '车更小、机位更高', 'quote': '低机位英雄视角还在'}]},
                       'brief': {'classify': [{'aspect': '排除:因为背景改好了就说全部通', 'domain': 'workflow', 'kind': 'review',
                                               'why': '是对怎么评价结果的要求，不是画面内容'}]}}, SID)
    s = store.load_session(SID)
    assert s['reviews'][0]['recorded_later'] and s['receipts'][0]['verified_by_hex'] is False
    assert s['aspects']['排除:因为背景改好了就说全部通']['domain'] == 'workflow' and out['next']['do'] != 'learn'
