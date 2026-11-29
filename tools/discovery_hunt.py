"""HEX 主动自学与盲区猎图工具（供定时任务或手动运行）。

用法：
  # 1. 运行盲区自检 + 隐式假设提炼，输出本次自学简报与外网猎图任务清单
  python tools/discovery_hunt.py plan

  # 2. 批量导入宿主/脚本从外网拆解出的候选技法卡（JSON 数组或 {"cards": [...]}）
  python tools/discovery_hunt.py import --file candidates.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hexagent import discovery


def cmd_plan() -> dict:
    bs = discovery.audit_blindspots()
    hyp = discovery.synthesize_hypotheses()
    ib = discovery.inbox(include_all=False)
    return {
        'ok': True,
        'summary': {
            'library_counts': bs['library_counts'],
            'discovery_cards_active': len(ib['cards']),
            'open_hypotheses': len(ib['hypotheses']),
            'blindspots_found': len(bs['blindspots']),
        },
        'blindspots': bs['blindspots'],
        'hunt_missions': bs['hunt_missions'],
        'open_hypotheses': hyp.get('open', []),
    }


def cmd_import(file_path: str) -> dict:
    raw = json.loads(Path(file_path).read_text(encoding='utf-8-sig'))
    items = raw.get('cards') if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return {'ok': False, 'errors': ['导入文件必须是 JSON 数组或 {"cards": [...]}']}
    added, merged, failed = [], [], []
    for i, item in enumerate(items):
        res = discovery.add_card(item)
        if res.get('ok'):
            (added if res.get('action') == 'added' else merged).append(res['card']['id'])
        else:
            failed.append({'index': i, 'errors': res.get('errors')})
    return {'ok': not failed, 'added': added, 'merged': merged, 'failed': failed}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='HEX 主动自学与盲区猎图工具')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('plan', help='跑盲区自检 + 隐式假设提炼，输出猎图自学任务清单')
    imp = sub.add_parser('import', help='批量导入候选技法卡 JSON 到灵感池')
    imp.add_argument('--file', required=True, help='候选卡 JSON 文件路径')
    args = ap.parse_args(argv)
    out = cmd_plan() if args.cmd == 'plan' else cmd_import(args.file)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out.get('ok') else 1


if __name__ == '__main__':
    raise SystemExit(main())
