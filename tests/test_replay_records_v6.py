"""回归：第六轮（a6）脚本化记录可按原样重放（SYNTHETIC：Claude 沙盒里按脚本跑出；s1 从合成的 a5 格式 G/H1 状态副本继续，
其中的回执内容是合成的；s2b 是新会话，用户为模拟）。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import replay  # noqa: E402

V6 = ROOT / 'records/v6/round6-safe-20261109-112902-6bb644'


def test_v6_records_replay_identically(capsys):
    seed = ROOT / 'tests' / 'fixtures' / 'a5_synthetic_GH1' / 'state'
    assert replay.replay([str(V6 / 's1.jsonl')], str(seed)) == 0, capsys.readouterr().out
    assert replay.replay([str(V6 / 's2b.jsonl')]) == 0, capsys.readouterr().out
    # a8：复测指出作者测试没重放 s2.jsonl（脚本写错、被 HEX 正确拒收的未完成运行），这里补上
    assert replay.replay([str(V6 / 's2.jsonl')]) == 0, capsys.readouterr().out
