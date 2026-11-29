import sys
"""a7：a6 独立真实宿主复测（报告 REPORT-a6）证据支持的剩余缺口。

数据来源：
- REAL：fixtures/a5_synthetic_G_v2/real_H1_exact_calls.json（复测主路径的真实请求与真实输出）、real_new_draft_fulltext.txt；
- SYNTH：fixtures/a5_synthetic_G_v2/state，用 a5 源码生成的同构状态（不是测试者的 G-copy）。
"""
import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest

from conftest import look, ok, rejected
from hexagent import engine, render, store

FIX = Path(__file__).parent / 'fixtures' / 'a5_synthetic_G_v2'
SID = (FIX / 'state' / 'current').read_text().strip()
CALLS = {c['call']: c for c in json.loads((FIX / 'real_H1_exact_calls.json').read_text(encoding='utf-8'))}
REAL_DRAFT = (FIX / 'real_new_draft_fulltext.txt').read_text(encoding='utf-8').rstrip('\n')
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
def g(home, monkeypatch):
    # a9-dev11：这里重放的是 a6 复测的真实请求，那一版宿主说明里写着 HEX_NO_GEN、seq9、r1–r4（dev11 起会被拒收，
    # 见 test_dev11_b1_visible_markers.py 和下面的 test_1_real_note_now_rejected_with_words_named）；按当时的规则重放
    monkeypatch.setenv('HEX_VISIBLE_GATE', '0')
    before = tree_sha(FIX / 'state')
    shutil.copytree(FIX / 'state', home)
    yield home
    assert tree_sha(FIX / 'state') == before


def _real(call):
    return CALLS[call]['arguments']['payload']


# ================================================================ 1. 说明里的参考编号被删掉
def test_1_real_note_keeps_reference_ids_and_visual_prompt_unchanged(g):
    engine.turn(_real(5), SID)
    out = engine.turn(_real(6), SID)
    txt = out['user_text']
    # a9-dev11（B1）：编号还在、两边还对得上，但写成用户看得懂的“参考1–4 / 参考1：”，不再显示内部编号 r1、[r1]
    assert '沿用会话 参考1–4 的参考用途' in txt and '沿用会话 – 的' not in txt and 'r1–r4' not in txt
    assert '- 参考1：https://cdn-udp-public.eu.nio.com/' in txt and '- 参考4：https://thumb.wikimedia.org/' in txt and '[r1]' not in txt
    d = store.load_session(SID)['drafts'][-1]
    assert d['hash'] == 'e22d1c952190635f'                                   # 可复制的画面提示词与真实复测完全相同
    prompt = d['rendered']['prompt']
    assert prompt in REAL_DRAFT and 'r1' not in prompt
    # 除了附件行和那条说明，其余文字与真实复测逐字相同
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
    from derive_expectations_boxopt import flow_head   # box-opt：说明标题换成普通话（只是展示文字）
    changed = [(a, b) for a, b in zip(flow_head(REAL_DRAFT).split('\n'), txt.split('\n')) if a != b]
    # a8：“你说的”引用改为显示用户原文（真实复测里全角逗号被显示成了半角），这两行只差标点规范化
    assert all('【参考附件】' in a or a.startswith('- https://') or '沿用会话' in a
               or ('（你说的）' in a and a.replace(',', '，') == b) for a, b in changed)


def test_1_real_note_now_rejected_with_words_named(home):
    """a9-dev11（B1）：同一份真实请求，按现在的规则（不关闸）会被拒收，并点名是哪几个词；拒收不进 user_text。"""
    shutil.copytree(FIX / 'state', home)
    engine.turn(_real(5), SID)
    with pytest.raises(engine.Reject) as e:
        engine.turn(_real(6), SID)
    msg = '\n'.join(e.value.errors)
    assert 'draft.notes' in msg and 'HEX_NO_GEN' in msg and 'seq9' in msg and 'image_generation' in msg


def test_1_id_stripping_no_longer_eats_english_words():
    assert render.strip_ids('deep red rim light, read carefully') == 'deep red rim light, read carefully'
    assert render.strip_ids('参考（r1、r2）很好') == '参考很好' and render.strip_ids('按 t-8179ca 来').replace(' ', '') == '按来'


# ================================================================ 3. legacy_report 的通用说明与逐行同意规则一致
def test_3_legacy_report_guidance_matches_rows(g):
    rep = engine.legacy_session_report(SID)
    rows = {r['aspect']: r for r in rep['legacy_hard_items']}
    assert rows['排除:因为背景改好了就说全部通']['needs_user_confirm_to_move_out'] is False
    assert rep['rows_by_consent']['host_may_classify'] == ['排除:因为背景改好了就说全部通']
    assert '画幅' in rep['rows_by_consent']['needs_user_confirm']
    assert '不需要 confirm_quote' in rep['how_to_fix'] and '用户同意后带 confirm_quote' in rep['how_to_fix']


# ================================================================ 4. 评审说法：可靠的路径、明确的局限
def test_4_bie_ba_review_sentence_is_not_auto_extracted_documented_limit():
    """局限（如实记录）：“别把…当成…”不在自动抽取的句式里；HEX 不声称能读懂评审意图。"""
    engine.start('做一张猫的海报。车漆可以保留，别把这次局部改善当成整张海报已经全部达标；画面不要出现路人。', [])
    a = store.load_session()['aspects']
    assert '排除:路人' in a and not any('局部改善' in k for k in a)


def test_4_reliable_path_user_quote_workflow_review():
    engine.start('做一张猫的海报。别把这次局部改善当成整张海报已经全部达标；画面不要出现路人。', [])
    out = ok({'brief': {'set': [{'aspect': '评审范围', 'source': 'user', 'quote': '别把这次局部改善当成整张海报已经全部达标',
                                 'domain': 'workflow', 'kind': 'review'}],
                        'classify': [{'aspect': '排除:路人', 'domain': 'visual', 'why': '画面排除要求'}]},
              'draft': {'model': 'generic', 'prompt': VIS + '，画面里没有路人', 'avoid': ['路人'], 'decisions': look()}})
    head, tail = out['user_text'].split('【模型】', 1)
    assert '局部改善' not in head
    assert '评审/验收的说法：「别把这次局部改善当成整张海报已经全部达标」（你说的）' in tail


def test_4_host_cannot_relabel_user_words_as_own_note():
    engine.start('做一张猫的海报。别把这次局部改善当成整张海报已经全部达标。', [])
    out = engine.turn({'brief': {'set': [{'aspect': '评审范围', 'source': 'hex', 'value': '别把这次局部改善当成整张海报已经全部达标',
                                          'why': '宿主记录', 'domain': 'workflow', 'kind': 'review'}]}})
    assert any('已改记成 source=user' in w for w in out['warnings'])   # dev14：只提醒，HEX 改记成用户的话
    assert engine.status()['understood']['评审范围']['source'] == 'user'


def test_4_visual_negation_still_enforced_and_quoted_title_is_visual_new_item():
    engine.start('做一张海报，标题写着「不要停」，不要在右下角放水印', [])
    cls = engine.status()['classification']
    assert cls['画面文字:不要停'] == {'domain': 'visual', 'origin': 'auto'}          # a6 里被误标成 legacy
    assert '水印' in rejected({'draft': {'model': 'generic', 'prompt': VIS + '，标题文字「不要停」', 'decisions': look()}})


# ================================================================ 5. 参考用途的证据边界
def test_5_attachment_limits_rendered_and_use_text_untouched():
    engine.start('做一张车的海报 https://example.com/side.jpg', ['search'])
    out = ok({'draft': {'model': 'generic', 'prompt': VIS, 'decisions': look(),
                        'attachments': [{'ref': 'r1', 'use': '核对侧面轮廓、座舱、轮距与侧通道。',
                                         'limits': '侧视图看不出轮距（左右轮间距），只能核对轴距和侧面比例'}]}})
    line = next(x for x in out['user_text'].splitlines() if x.startswith('- 参考1：'))   # a9-dev11：原来是“- [r1] ”
    assert '核对侧面轮廓、座舱、轮距与侧通道。' in line and '（局限：侧视图看不出轮距' in line
    assert '用途是宿主写的说明，HEX 不核实' in out['user_text']
