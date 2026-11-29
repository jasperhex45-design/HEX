"""回归：第三轮的对话记录（records/v3/raw）全部可以按原样重放，输出逐项一致。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import replay  # noqa: E402

ORDER = ['s1', 's2', 's3', 's4', 's5', 's6', 's7', 's8', 's9', 's10-mcp']


def test_v3_records_replay_identically(monkeypatch, capsys):
    paths = [str(ROOT / 'records' / 'v3' / 'raw' / f'{n}.jsonl') for n in ORDER]
    assert replay.replay(paths) == 0, capsys.readouterr().out
