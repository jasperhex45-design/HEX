"""回归：第八轮（a8）脚本化记录可按原样重放（SYNTHETIC）。s1 = 在合成的 G 状态副本上提交真实 a6 复测的 call 5、6，
再提交由真实 a7 最新稿全文反推的第二版草稿，然后用 hash / draft_id 交接；s2 = 新会话（用户为模拟）：整句评审话与自动候选重叠、
操作方给的链接、通顺的中文提示词。没有出图，没有确认任何草稿。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import replay  # noqa: E402

V8 = ROOT / 'records/v8/round8-safe-20261109-121928-65aab6'


def test_v8_records_replay_identically(capsys):
    seed = ROOT / 'tests' / 'fixtures' / 'a5_synthetic_G_v2' / 'state'
    assert replay.replay([str(V8 / 's1.jsonl')], str(seed)) == 0, capsys.readouterr().out
    assert replay.replay([str(V8 / 's2.jsonl')]) == 0, capsys.readouterr().out
