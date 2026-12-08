"""box-opt：为旧记录登记“【流程与说明】标题换成普通人看得懂的话”这一处有意变化（只是展示文字，不是护栏）。
- BOX-FLOWHEAD → tools/replay_expectations.boxopt-flowhead.json
只允许 user_text 这一个字段、只允许这一种逐字变换：旧标题行 → 新标题行；旧值经变换后必须与新输出完全相等才登记，否则报错退出。
变换在这里独立写死（不调用 hexagent.render），免得“用被测代码解释被测代码”。
已登记的更早的变化（EXPECTATIONS_CHAIN 里本文件之前的文件）先依次套用。
用法：python tools/derive_expectations_boxopt.py --check / --write
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT))
import replay  # noqa: E402

OLD_HEAD = '【流程与说明】不属于画面，不要复制进生图工具：'
NEW_HEAD = '【给你的说明】下面这几条不是画面内容，不用复制到出图工具里：'
FILE = Path(__file__).resolve().parent / 'replay_expectations.boxopt-flowhead.json'
REASON = '用户可见的说明标题改成普通人看得懂的话：「【流程与说明】不属于画面…」→「【给你的说明】下面这几条不是画面内容…」（box-opt，只是展示文字）'


def flow_head(old: str) -> str:
    return '\n'.join(NEW_HEAD if line == OLD_HEAD else line for line in old.split('\n'))


def unflow(new):
    """给更早的登记脚本用：把新标题还原成旧标题，再和它们当初登记的值比。"""
    return '\n'.join(OLD_HEAD if line == NEW_HEAD else line for line in new.split('\n')) if isinstance(new, str) else new


def derive() -> list[dict]:
    from derive_expectations_dev11 import GROUPS
    chain = replay.EXPECTATIONS_CHAIN
    base = []
    for f in chain[:chain.index(FILE)]:
        if f.exists():
            base += json.loads(f.read_text(encoding='utf-8'))
    entries, problems = [], []
    env = {'HEX_LOOP': '0', 'HEX_STRICT': '1', 'HEX_HARNESS': '0', 'HEX_VISIBLE_GATE': '0', 'HEX_BACKENDS_SCAN': '0'}
    for recs, seed in GROUPS:
        home = os.path.join(tempfile.mkdtemp(prefix='hex-derive-boxopt-'), 'home')
        if seed:
            shutil.copytree(ROOT / seed, home)
        os.environ.update(env, HEX_HOME=home)
        os.environ.pop('HEX_TRANSCRIPT', None)
        for rec in recs:
            rows = [json.loads(x) for x in (ROOT / rec).read_text(encoding='utf-8').splitlines() if x.strip()]
            ver = replay.record_version(str(ROOT / rec), rows)
            for i, row in enumerate(rows, 1):
                got, want = replay.comparison_views(replay.run_row(row), row['output'], ver)
                for e in base:
                    if (ROOT / e['record']).resolve() == (ROOT / rec).resolve() and e['call'] == i \
                            and replay._sha(want.get(e['field'])) == e['old_sha256']:
                        want[e['field']] = e['new']
                        if e['field'] == 'warnings' and not e['new']:
                            want.pop('warnings')
                for k in set(got) - set(want):
                    if replay.FIELD_SINCE.get(k, 0) > ver:
                        got.pop(k)
                for f in sorted(set(got) | set(want)):
                    if got.get(f) == want.get(f):
                        continue
                    if f == 'user_text' and isinstance(want.get(f), str) and isinstance(got.get(f), str) and flow_head(want[f]) == got[f]:
                        entries.append({'record': rec, 'call': i, 'field': f, 'old_sha256': replay._sha(want.get(f)), 'new': got.get(f),
                                        'change': 'BOX-FLOWHEAD', 'reason': REASON})
                    else:
                        problems.append(f'{rec} 第 {i} 次调用的 {f}：解释不了的差异')
    if problems:
        raise SystemExit('有解释不了的差异，不登记：\n' + '\n'.join(problems))
    return entries


if __name__ == '__main__':
    es = derive()
    key = lambda e: {k: e[k] for k in ('record', 'call', 'field', 'old_sha256', 'new')}
    if '--check' in sys.argv:
        reg = json.loads(FILE.read_text(encoding='utf-8')) if FILE.exists() else []
        ok_ = [key(e) for e in es] == [key(e) for e in reg]
        print(f'{FILE.name}：推出 {len(es)} 条，与已登记的 {len(reg)} 条一致：{ok_}')
        print(f'全部一致：{ok_}')
        raise SystemExit(0 if ok_ else 1)
    print(json.dumps([{k: e[k] for k in ('record', 'call', 'field', 'change')} for e in es], ensure_ascii=False, indent=1))
    if '--write' in sys.argv:
        if FILE.exists():
            print(f'{FILE.name} 已存在，不覆盖')
        else:
            with open(FILE, 'x', encoding='utf-8') as fh:
                json.dump(es, fh, ensure_ascii=False, indent=1)
            print(f'已写入 {len(es)} 条到 {FILE.name}')
