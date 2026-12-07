"""a8：a7 独立真实宿主复测（REPORT-a7）发现的新问题。

数据来源：
- REAL：fixtures/a5_synthetic_G_v2/real_H1_exact_calls.json（a6 复测的真实请求）、fixtures/a5_synthetic_G_v2/real_latest_draft_fulltext_a7.txt（a7 复测的最新稿全文）；
- SYNTH：fixtures/a5_synthetic_G_v2/state（用 a5 源码生成的同构状态，不是测试者的 G-copy）；第二版草稿的 payload 由真实最新稿全文反推。
"""
import copy
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from conftest import admin_record_stems, look, ok, rejected
from hexagent import cli, critique, engine, store

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).parent / 'fixtures' / 'a5_synthetic_G_v2'
SID = (FIX / 'state' / 'current').read_text().strip()
CALLS = {c['call']: c for c in json.loads((FIX / 'real_H1_exact_calls.json').read_text(encoding='utf-8'))}
LATEST = (FIX / 'real_latest_draft_fulltext_a7.txt').read_text(encoding='utf-8').rstrip('\n')
VIS = '一只橘猫坐在窗台上，左侧窗光，暖棕和奶白色调，主体居中'


def tree_state(d: Path) -> dict:
    """目录里每个文件的内容哈希 + 每个目录的 mtime（建过又删掉的临时文件会改目录 mtime）。"""
    out = {}
    for root, dirs, files in os.walk(d):
        out['dir:' + os.path.relpath(root, d)] = os.stat(root).st_mtime_ns
        for f in files:
            p = Path(root) / f
            out[str(p.relative_to(d))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


@pytest.fixture
def g(home, monkeypatch):
    # a9-dev11：这里重放的是 a6 复测的真实请求，那一版宿主说明里写着 HEX_NO_GEN、seq9、r1–r4（dev11 起会被拒收，
    # 见 test_dev11_b1_visible_markers.py 和下面的 test_1_real_note_now_rejected_with_words_named）；按当时的规则重放
    monkeypatch.setenv('HEX_VISIBLE_GATE', '0')
    before = tree_state(FIX / 'state')
    shutil.copytree(FIX / 'state', home)
    yield home
    assert tree_state(FIX / 'state') == before


def second_draft_payload():
    """由真实 a7 最新稿全文反推：只改 r1 的 use/limits 和两条 notes，其余与真实 call 6 相同。"""
    p = copy.deepcopy(CALLS[6]['arguments']['payload'])
    L = LATEST.split('\n')
    use, lim = L[5].split('：', 1)[1].split('（局限：', 1)
    p['draft']['attachments'][0].update({'use': use, 'limits': lim[:-1]})
    p['draft']['notes'][2]['text'] = L[17].split('：', 1)[1]
    p['draft']['notes'].append({'kind': 'other', 'text': L[21].split('：', 1)[1]})
    return p


# ================================================================ P2：两版不同的草稿共用一个 hash
def test_two_drafts_same_visual_hash_get_distinct_ids(g):
    engine.turn(CALLS[5]['arguments']['payload'], SID)
    o1 = engine.turn(CALLS[6]['arguments']['payload'], SID)
    o2 = engine.turn(second_draft_payload(), SID)
    # 与真实 a7 复测的最新稿逐字相同，只有两行“你说的”引用不同：a8 显示用户原文的全角逗号（a7 显示的是规范化后的半角逗号）
    # a9-dev11（B1）：先套上“参考编号写成参考1 / 参考2–4”的逐字变换（与登记旧记录用的是同一个，tools/derive_expectations_dev11.py），其余不变
    sys.path.insert(0, str(ROOT / 'tools'))
    from derive_expectations_dev11 import b1_ref
    from derive_expectations_boxopt import flow_head   # box-opt：说明标题换成普通话（同一个逐字变换）
    fixed = flow_head(b1_ref(LATEST))
    assert fixed != LATEST and '[r' not in o2['user_text']
    diff = [(a, b) for a, b in zip(fixed.split('\n'), o2['user_text'].split('\n')) if a != b]
    assert len(LATEST.split('\n')) == len(o2['user_text'].split('\n')) and len(diff) == 2
    assert all('（你说的）' in a and ',' in a and a.replace(',', '，') == b for a, b in diff)
    s = store.load_session(SID)
    d1, d2 = s['drafts'][1], s['drafts'][2]
    assert d1['hash'] == d2['hash'] == 'e22d1c952190635f'               # hash 的含义不变：只覆盖画面提示词 + 模型卡
    assert o1['draft_id'] != o2['draft_id'] and o2['draft_id'].startswith('d2-') and o2['draft_index'] == 2
    lst = engine.status(SID)['draft_list']
    assert [x['shown_seq'] for x in lst] == [4, 12, 13] and len({x['draft_id'] for x in lst}) == 3
    assert lst[0]['draft_id'] == engine.draft_id_of(s, 0)               # 旧版本存下的草稿：现算，不改写文件


def test_handoff_rejects_ambiguous_hash_and_accepts_draft_id(g):
    engine.turn(CALLS[5]['arguments']['payload'], SID)
    engine.turn(CALLS[6]['arguments']['payload'], SID)
    o2 = engine.turn(second_draft_payload(), SID)
    with pytest.raises(engine.Reject) as e:
        engine.start('新会话', ['generate'], 'test', {'session': SID, 'draft_hash': 'e22d1c952190635f'})
    assert '对应 2 版草稿' in e.value.errors[0] and o2['draft_id'] in e.value.errors[0]
    new = engine.start('新会话', ['generate'], 'test', {'session': SID, 'draft_id': o2['draft_id']})
    # a9-dev7：已定的需求接着用；确认和工单不带过来
    assert new['handoff_from']['draft_id'] == o2['draft_id'] and 'confirmed' not in new['handoff_from']['inherits']
    assert engine.handoff(SID)['from_draft_id'] == o2['draft_id']


def test_ticket_receipt_and_confirm_carry_draft_id(monkeypatch):
    monkeypatch.setenv('HEX_ALLOW_GEN', '1')
    engine.start('做一张猫的海报', ['generate'])
    did = ok({'draft': {'model': 'generic', 'prompt': VIS, 'decisions': look()}})['draft_id']
    ok({'user': '确认'})
    assert store.load_session()['confirmed']['draft_id'] == did
    t = ok({'user': '出1张'})['generation']['ticket']                   # 只在隔离目录写工单，从不执行
    assert t['draft_id'] == did and t['draft_index'] == 0
    r = ok({'outcome': {'ticket': did, 'status': 'unknown', 'evidence': 'none'}})['receipt']
    assert r['draft_id'] == did and r['ticket_hash'] == t['hash']


# ================================================================ backup 对源目录只读
def test_backup_and_read_only_commands_do_not_touch_source(g, tmp_path):
    before = tree_state(g)
    assert cli.main(['backup', str(tmp_path / 'bk-new')]) == 0
    assert cli.main(['status', '--session', SID]) == 0
    assert cli.main(['migrate', '--session', SID]) == 0
    assert cli.main(['handoff', '--session', SID]) == 0
    assert tree_state(g) == before                                      # 没有 .lock，没有任何新文件，目录 mtime 也没变
    assert not (g / '.lock').exists()


# ================================================================ 测试标记：重放含管理调用的记录也算
@pytest.mark.skipif(not (ROOT / 'records').exists(), reason='archive records excluded in slim public repo')
def test_admin_records_are_found_and_v4_migration_test_references_one():
    # 本测试只读文件、不调用管理接口：不在源码里写记录名，免得它自己也被标成 synthetic_admin
    stems = admin_record_stems()
    assert len(stems) >= 2 and any(st.startswith('s3-from-a3') for st in stems) and any(st.endswith('-mcp') for st in stems)
    src = (ROOT / 'tests' / 'test_replay_records_v4.py').read_text(encoding='utf-8')
    assert any(st + '.jsonl' in src for st in stems)


# ================================================================ 比较器：版本不可伪造、时间戳只去真正的时间戳、工单内容要比较
sys.path.insert(0, str(ROOT / 'tools'))
import replay  # noqa: E402


def _run(tmp_path, monkeypatch, rel, expected, actual, version=None):
    rec = tmp_path / rel
    rec.parent.mkdir(parents=True, exist_ok=True)
    rec.write_text(json.dumps({'argv': ['turn'], 'input': {}, 'output': expected}, ensure_ascii=False) + '\n', encoding='utf-8')
    monkeypatch.setattr(replay, 'run_row', lambda row: actual)
    monkeypatch.setattr(replay, 'EXPECTATIONS', tmp_path / 'none.json')
    monkeypatch.setattr(replay.tempfile, 'mkdtemp', lambda prefix='': str(tmp_path / 'rh'))
    return replay.replay([str(rec)], version=version)


def test_version_cannot_be_spoofed_by_path_or_flag(tmp_path, monkeypatch):
    e = {'ok': True, 'version': '1.0.0a8'}
    with pytest.raises(SystemExit):
        _run(tmp_path, monkeypatch, 'records/v3/x.jsonl', e, {'ok': True, 'version': '1.0.0a8', 'receipt': {}})
    with pytest.raises(SystemExit):
        _run(tmp_path, monkeypatch, 'plain/x.jsonl', e, e, version=1)


def test_at_key_only_dropped_when_it_is_a_timestamp(tmp_path, monkeypatch):
    e = {'ok': True, 'review': {'id': 'v1', 'verdict': 'partial', 'quote': 'q', 'basis': 'ticket', 'at': 'r1'}}
    a = {'ok': True, 'review': {'id': 'v1', 'verdict': 'partial', 'quote': 'q', 'basis': 'ticket', 'at': 'r2'}}
    assert _run(tmp_path, monkeypatch, 'p/x.jsonl', e, a, version=8) == 1


def test_ticket_contents_are_compared(tmp_path, monkeypatch):
    t = {'count': 1, 'hash': 'h', 'prompt': {'prompt': '猫'}, 'attachments': [], 'workflow': []}
    e = {'ok': True, 'generation': {'issued': True, 'reason': None, 'ticket': t}}
    a = {'ok': True, 'generation': {'issued': True, 'reason': None, 'ticket': {**t, 'prompt': {'prompt': '狗'}}}}
    assert _run(tmp_path, monkeypatch, 'p/x.jsonl', e, a, version=8) == 1


# ================================================================ 次要问题
def test_fluent_chinese_prompt_not_flagged_but_keyword_list_is():
    real_prompt = LATEST.split('\n')[1]
    assert not any('关键词堆砌' in n for n in critique.check(real_prompt))
    kw = '猫，可爱，橘色，窗台，阳光，高清，8k，大师作品，杰作，超细节，电影感，柔光，暖色，景深，虚化，构图，居中，胶片，颗粒，复古，治愈'
    assert any('关键词堆砌' in n for n in critique.check(kw))
    en = ('cat, cute, orange, window, sunlight, 8k, masterpiece, best quality, ultra detailed, cinematic, soft light, warm, '
          'bokeh, centered, film grain, vintage, cozy, afternoon, detailed fur, sharp focus, award winning')
    assert any('关键词堆砌' in n for n in critique.check(en))


def test_overlapping_auto_candidate_resolved_by_full_sentence_brief_set():
    s_ = '不要仅凭车身反光变柔和就判定整版验收通过，车头比例仍需单独复核。'
    engine.start('做一张车的海报。' + s_, [])
    assert store.load_session()['aspects'].get('排除:仅凭车身反光变柔和就判定整版验收通过', {}).get('domain') == 'unclassified'
    out = ok({'brief': {'set': [{'aspect': '验收方式', 'source': 'user', 'quote': s_, 'domain': 'workflow', 'kind': 'review'}]}})
    assert out['reclassified'][0]['aspect'] == '排除:仅凭车身反光变柔和就判定整版验收通过' and 'candidates' not in out
    rec = store.load_session()['reclassifications'][-1]
    assert rec['by'].startswith('brief.set') and rec['before']['hard'] is True


def test_overlap_does_not_move_shown_visual_constraint():
    engine.start('做一张猫的海报，不要出现任何文字', [])
    ok({'draft': {'model': 'generic', 'prompt': VIS, 'avoid': ['文字'], 'decisions': look()}})
    ok({'user': '不要出现任何文字这句是我说的规矩', 'brief': {'set': [{'aspect': '规矩', 'source': 'user', 'quote': '不要出现任何文字这句是我说的规矩',
                                                                     'domain': 'workflow', 'kind': 'other'}]}})
    assert store.load_session()['aspects']['排除:文字']['hard'] is True     # 已经在草稿里生效过：不会被顺带移出


def test_operator_supplied_url_recorded_honestly():
    engine.start('做一张车的海报', ['search'])
    msg = rejected({'refs': [{'src': 'https://example.com/ep9.jpg', 'found_by': 'host_knowledge', 'why': '对应「车的海报」',
                              'takeaways': ['侧面比例']}]})
    assert 'found_by=operator' in msg and '不要改成别人找到的' in msg
    out = ok({'refs': [{'src': 'https://example.com/ep9.jpg', 'found_by': 'operator', 'attached_by': 'operator',
                        'why': '对应「车的海报」', 'takeaways': ['侧面比例']}]})
    assert store.load_session()['refs'][0]['found_by'] == 'operator' and out['ok']


def test_cli_handoff_from_accepts_draft_id(g, capsys):
    engine.turn(CALLS[5]['arguments']['payload'], SID)
    engine.turn(CALLS[6]['arguments']['payload'], SID)
    o2 = engine.turn(second_draft_payload(), SID)
    capsys.readouterr()
    assert cli.main(['start', '--brief', '新会话', '--caps', 'generate', '--handoff-from', f"{SID}:e22d1c952190635f"]) != 0
    assert '对应 2 版草稿' in capsys.readouterr().out
    assert cli.main(['start', '--brief', '新会话', '--caps', 'generate', '--handoff-from', f"{SID}:{o2['draft_id']}"]) == 0
    assert json.loads(capsys.readouterr().out)['handoff_from']['draft_id'] == o2['draft_id']


def test_mcp_schema_lists_draft_id():
    from hexagent import mcp_server
    tools = {t['name']: t for t in mcp_server.TOOLS} if hasattr(mcp_server, 'TOOLS') else None
    src = (ROOT / 'hexagent' / 'mcp_server.py').read_text(encoding='utf-8')
    assert "'draft_id': {'type': 'string'}" in src and (tools is None or 'hex_start' in tools)


def test_user_quote_shown_with_original_punctuation_and_contained_quote_not_repeated():
    s_ = '不要仅凭车身反光变柔和就判定整版验收通过，车头比例仍需单独复核。'
    engine.start('做一张车的海报。' + s_, [])
    ok({'brief': {'set': [{'aspect': '验收方式', 'source': 'user', 'quote': s_, 'domain': 'workflow', 'kind': 'review'}]}})
    txt = ok({'draft': {'model': 'generic', 'prompt': '一辆深灰色旅行车停在雨后的街角，左侧冷色天光，深灰与冷蓝，车身居中', 'decisions':
                        look('左侧冷色天光', '深灰与冷蓝', '车身居中')}})['user_text']
    assert '「不要仅凭车身反光变柔和就判定整版验收通过，车头比例仍需单独复核。」（你说的）' in txt
    assert txt.count('不要仅凭车身反光变柔和就判定整版验收通过') == 1


def test_every_cli_and_mcp_output_carries_version(capsys):
    from hexagent import __version__, mcp_server
    assert cli.main(['turn', '--json', '{"draft": 1}']) != 0                       # 被拒的输出也带版本
    assert json.loads(capsys.readouterr().out)['version'] == __version__
    r = mcp_server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'hex_status', 'arguments': {'session': 'nope'}}})
    assert r['result']['structuredContent']['version'] == __version__
