"""a7：重放比较器的“变异测试”（mutation tests）。

独立复测（logs/replay-independent-inspection.json）指出 a6 的比较器有盲区：
- C9 例外按子串忽略整条提醒（前后加无关文字也会被忽略）；
- receipt / review / candidates / open_targets 不在比较范围里（unknown→completed、partial→pass 也算一致）。
这里用伪造的输出（只替换比较器调用的执行函数，不碰任何会话状态）逐条验证：这些篡改现在都必须被发现。
全部是合成数据。
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import replay  # noqa: E402

C8_OLD = 'caps_update：generate 不能中途加；出图仍要用户确认后另发张数，并且运行环境允许'
C8_NEW = ('caps_update：generate 不能中途加（这是设计上的限制，不要绕过）。要出图就新开一个带 generate 的会话：'
          'hex_status {handoff:true} 拿到交接包，hex_start 时带 handoff_from；新会话要重新展示、重新确认、再说张数')
C9_W = '参考 r8 的来源改了，但 why 还是旧文字（「旧」）：如果它描述了旧来源，按 id 再提交一次新的 why；核对过不用改就写 keep_why: true'


def run(tmp_path, monkeypatch, expected: dict, actual: dict, version: int = 7, expectations=None) -> int:
    rec = tmp_path / 'rec.jsonl'
    rec.write_text(json.dumps({'argv': ['turn'], 'input': {}, 'output': expected}, ensure_ascii=False) + '\n', encoding='utf-8')
    monkeypatch.setattr(replay, 'run_row', lambda row: actual)
    exp_file = tmp_path / 'expectations.json'
    exp_file.write_text(json.dumps(expectations or [], ensure_ascii=False), encoding='utf-8')
    monkeypatch.setattr(replay, 'EXPECTATIONS', exp_file)
    monkeypatch.setattr(replay.tempfile, 'mkdtemp', lambda prefix='': str(tmp_path / 'replay-home-parent'))
    return replay.replay([str(rec)], version=version)


# ---------------------------------------------------------------- 独立复测里的几种情况
@pytest.mark.parametrize('expected,actual', [
    ({'ok': False, 'errors': [C8_OLD]}, {'ok': False, 'errors': [C8_NEW]}),                       # 已无全局例外：登记过的记录之外一律失败
    ({'ok': False, 'errors': [C8_OLD]}, {'ok': False, 'errors': [C8_NEW + ' EXTRA']}),
    ({'ok': True}, {'ok': True, 'warnings': ['UNRELATED PREFIX ' + C9_W + ' UNRELATED SUFFIX']}),   # a6 里会被静默忽略
    ({'ok': True}, {'ok': True, 'warnings': [C9_W]}),
    ({'ok': True}, {'ok': True, 'warnings': ['entirely unrelated warning']}),
    ({'ok': True, 'receipt': {'status': 'unknown'}}, {'ok': True, 'receipt': {'status': 'completed'}}),   # a6 里算一致
    ({'ok': True, 'review': {'verdict': 'partial'}}, {'ok': True, 'review': {'verdict': 'pass'}}),        # a6 里算一致
    ({'ok': True, 'candidates': [{'aspect': '排除:x'}]}, {'ok': True}),
    ({'ok': True, 'open_targets': [{'what': '收小主体', 'addressed_in': None}]},
     {'ok': True, 'open_targets': [{'what': '收小主体', 'addressed_in': {'found_in_prompt': True}}]}),
    ({'ok': True, 'capability_note': 'a'}, {'ok': True, 'capability_note': 'b'}),
])
def test_tampering_is_detected(tmp_path, monkeypatch, expected, actual):
    assert run(tmp_path, monkeypatch, expected, actual) == 1


def test_timestamps_inside_new_fields_are_not_compared(tmp_path, monkeypatch):
    e = {'ok': True, 'receipt': {'status': 'unknown', 'at': '2026-11-09T00:00:00+00:00'}}
    a = {'ok': True, 'receipt': {'status': 'unknown', 'at': '2026-11-10T00:00:00+00:00'}}
    assert run(tmp_path, monkeypatch, e, a) == 0


# ---------------------------------------------------------------- 版本感知：只有“记录产生时还不存在”的字段可以多出来
GOOD_RECEIPT = {'id': 'o1', 'ticket_hash': 'h', 'status': 'unknown', 'verified_by_hex': False, 'declared_by': 'host'}


def test_field_newer_than_record_may_appear(tmp_path, monkeypatch):
    assert run(tmp_path, monkeypatch, {'ok': True}, {'ok': True, 'receipt': GOOD_RECEIPT}, version=5) == 0


@pytest.mark.parametrize('bad', [
    {'status': 'unknown'},                                    # 缺字段
    {**GOOD_RECEIPT, 'verified_by_hex': True},                # a8：旧记录上多出来的回执也不能声称 HEX 验证过
    {**GOOD_RECEIPT, 'status': 'done'},
])
def test_a8_newer_field_extras_must_match_schema(tmp_path, monkeypatch, bad):
    assert run(tmp_path, monkeypatch, {'ok': True}, {'ok': True, 'receipt': bad}, version=5) == 1


def test_field_known_to_record_version_must_match(tmp_path, monkeypatch):
    assert run(tmp_path, monkeypatch, {'ok': True}, {'ok': True, 'receipt': {'status': 'unknown'}}, version=6) == 1
    assert run(tmp_path, monkeypatch, {'ok': True}, {'ok': True, 'reclassified': []}, version=5) == 1


def test_core_field_never_ignored_even_for_old_records(tmp_path, monkeypatch):
    assert run(tmp_path, monkeypatch, {'ok': True}, {'ok': True, 'warnings': ['新提醒']}, version=3) == 1


# ---------------------------------------------------------------- 登记的预期变化：精确到记录、调用、字段、旧值
def _exp(tmp_path, field, old, new):
    return [{'record': str(tmp_path / 'rec.jsonl'), 'call': 1, 'field': field, 'old_sha256': replay._sha(old), 'new': new,
             'change': 'TEST', 'reason': 'mutation test'}]


def test_registered_expectation_applies_exactly(tmp_path, monkeypatch):
    exp = _exp(tmp_path, 'errors', [C8_OLD], [C8_NEW])
    assert run(tmp_path, monkeypatch, {'ok': False, 'errors': [C8_OLD]}, {'ok': False, 'errors': [C8_NEW]}, expectations=exp) == 0


def test_registered_expectation_does_not_hide_extra_text(tmp_path, monkeypatch):
    exp = _exp(tmp_path, 'errors', [C8_OLD], [C8_NEW])
    assert run(tmp_path, monkeypatch, {'ok': False, 'errors': [C8_OLD]}, {'ok': False, 'errors': [C8_NEW + ' EXTRA']}, expectations=exp) == 1


def test_stale_expectation_fails(tmp_path, monkeypatch):
    exp = _exp(tmp_path, 'errors', ['别的旧文字'], [C8_NEW])
    assert run(tmp_path, monkeypatch, {'ok': False, 'errors': [C8_OLD]}, {'ok': False, 'errors': [C8_NEW]}, expectations=exp) == 1


def test_unused_expectation_fails(tmp_path, monkeypatch):
    exp = _exp(tmp_path, 'errors', [C8_OLD], [C8_NEW])
    exp[0]['call'] = 2
    assert run(tmp_path, monkeypatch, {'ok': True}, {'ok': True}, expectations=exp) == 1


@pytest.mark.skipif(not (ROOT / 'records').exists(), reason='archive records excluded in slim public repo')
def test_registered_expectations_file_is_exact_and_explained():
    """仓库里登记的每一条（a7、a8 两个文件依次套用）：都指向真实存在的记录文件，带变化编号和理由，
    并且旧值 sha256 与“记录里的值依次套用前面条目之后”的值对得上。"""
    es = replay.load_expectations()
    assert es and all(set(e) == {'record', 'call', 'field', 'old_sha256', 'new', 'change', 'reason'} for e in es)
    cur = {}
    for e in es:
        k = (e['record'], e['call'], e['field'])
        if k not in cur:
            rows = [json.loads(x) for x in (ROOT / e['record']).read_text(encoding='utf-8').splitlines() if x.strip()]
            cur[k] = replay.view(rows[e['call'] - 1]['output']).get(e['field'])
        assert replay._sha(cur[k]) == e['old_sha256'], e
        cur[k] = e['new']
