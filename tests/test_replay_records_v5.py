"""回归：第五轮（a5）脚本化记录可按原样重放（SYNTHETIC：Claude 沙盒里按脚本跑出；s1/s2 里的 Step E 请求是真实 Codex 请求原样，
s1/s2/s4 从合成的 a4 格式状态副本继续——不是测试者的真实 working-state）。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import replay  # noqa: E402

V5 = ROOT / 'records/v5/round5-safe-20261109-004405-ebb8df'
SEED = ROOT / 'tests' / 'fixtures' / 'a4_synthetic_E' / 'state'


def test_v5_seeded_records_replay_identically(capsys):
    for n in ('s1', 's2', 's4'):
        # a7：有意的变化改由 tools/replay_expectations.json 逐条精确登记（不再用子串例外）
        assert replay.replay([str(V5 / f'{n}.jsonl')], str(SEED)) == 0, capsys.readouterr().out


def test_v5_fresh_record_replays_identically(capsys):
    assert replay.replay([str(V5 / 's3.jsonl')]) == 0, capsys.readouterr().out
