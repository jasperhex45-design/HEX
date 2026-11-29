"""回归：第四轮（a4）脚本化记录可按原样重放。记录是 Claude 在沙盒里用脚本跑出来的（SIMULATED），
其中 s1–s3 的 user 文本取自真实 Codex run3/run4 请求；s3 从 a3 合成状态（不是测试者的真实状态）的副本继续。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import replay  # noqa: E402

V4 = ROOT / 'records/v4/raw/round4-safe-20261108-235337-81fbe7'


def test_v4_records_replay_identically(capsys):
    paths = [str(V4 / f'{n}.jsonl') for n in ('s1', 's2', 's4', 's5', 's6')]
    # a7：有意的变化改由 tools/replay_expectations.json 逐条精确登记（不再用子串例外）
    assert replay.replay(paths) == 0, capsys.readouterr().out


def test_v4_migration_record_replays_from_a3_synthetic_copy(capsys):
    seed = ROOT / 'tests' / 'fixtures' / 'a3_synthetic' / 'state'
    assert replay.replay([str(V4 / 's3-from-a3-synthetic.jsonl')], str(seed)) == 0, capsys.readouterr().out
