"""回归：第七轮（a7）脚本化记录可按原样重放（SYNTHETIC）。s1 = 把真实 a6 复测主路径的两次 hex_turn 原样提交到
合成的 a5 格式 G 状态副本（不是测试者的 G-copy）；s2 = 新会话，用户为模拟。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import replay  # noqa: E402

V7 = ROOT / 'records/v7/round7-safe-20261109-115145-59ae88'


def test_v7_records_replay_identically(capsys):
    seed = ROOT / 'tests' / 'fixtures' / 'a5_synthetic_G_v2' / 'state'
    assert replay.replay([str(V7 / 's1.jsonl')], str(seed)) == 0, capsys.readouterr().out
    assert replay.replay([str(V7 / 's2.jsonl')]) == 0, capsys.readouterr().out
