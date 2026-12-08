"""a9-dev11：为旧记录登记 dev11 的有意变化。每类变化一个文件：
- B1-REF → tools/replay_expectations.dev11-ref.json
- B2-CARD → tools/replay_expectations.dev11-card.json

B1-REF：用户可见文字里不再出现内部参考编号。
- 附件行 `- [r1] 名称：用途` → `- 参考1：名称：用途`；
- 附件行和【流程与说明】行里，网址以外的 r1 / r1–r4 → 参考1 / 参考1–4。
只允许 user_text 这一个字段、只允许这一种逐字变换；旧值经变换后必须与新输出完全相等才登记，否则报错退出。
B2-CARD：原生卡片模式的宿主（旧记录里是 claude），交给宿主照发的 user_text 不再列卡片里的问题和选项：
- 前 4 个位置（claude 档案的上限）里有 ≥2 个选项的问题进卡片，从文字里拿掉；其余问题留下并重新编号，带选项的连同选项行一起留下（B2b）；
- 结尾那句换成“我在选项卡里问你 N 个问题…”/“上面的直接打字回答；另外 N 个问题在选项卡里…”。
变换在这里独立写死（不调用 hexagent.visible），免得“用被测代码解释被测代码”。

重放环境与 tools/replay.py 完全相同（HEX_LOOP=0、HEX_STRICT=1、HEX_HARNESS=0、HEX_VISIBLE_GATE=0、不扫本机）。
已登记的更早的变化（EXPECTATIONS_CHAIN 里 dev11 之前的文件）先依次套用。

用法：python tools/derive_expectations_dev11.py --check   # 核对已登记的文件正好解释全部差异
      python tools/derive_expectations_dev11.py --write   # 写登记文件（已存在不覆盖）
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT))
import replay  # noqa: E402

V3 = 'records/v3/raw'
V4 = 'records/v4/raw/round4-safe-20261108-235337-81fbe7'
V5 = 'records/v5/round5-safe-20261109-004405-ebb8df'
V6 = 'records/v6/round6-safe-20261109-112902-6bb644'
V7 = 'records/v7/round7-safe-20261109-115145-59ae88'
V8 = 'records/v8/round8-safe-20261109-121928-65aab6'
GROUPS = [   # 与 tests/test_replay_records*.py 的用法一一对应
    ([f'{V3}/{n}.jsonl' for n in ('s1', 's2', 's3', 's4', 's5', 's6', 's7', 's8', 's9', 's10-mcp')], None),
    ([f'{V4}/{n}.jsonl' for n in ('s1', 's2', 's4', 's5', 's6')], None),
    ([f'{V4}/s3-from-a3-synthetic.jsonl'], 'tests/fixtures/a3_synthetic/state'),
    *[([f'{V5}/{n}.jsonl'], 'tests/fixtures/a4_synthetic_E/state') for n in ('s1', 's2', 's4')],
    ([f'{V5}/s3.jsonl'], None),
    ([f'{V6}/s1.jsonl'], 'tests/fixtures/a5_synthetic_GH1/state'),
    ([f'{V6}/s2b.jsonl'], None),
    ([f'{V6}/s2.jsonl'], None),
    ([f'{V7}/s1.jsonl'], 'tests/fixtures/a5_synthetic_G_v2/state'),
    ([f'{V7}/s2.jsonl'], None),
    ([f'{V8}/s1.jsonl'], 'tests/fixtures/a5_synthetic_G_v2/state'),
    ([f'{V8}/s2.jsonl'], None),
]
_BY = {f.name: f for f in replay.EXPECTATIONS_CHAIN}   # box-opt：按文件名找，后面再登记别的变化也不错位
FILES = {'B1-REF': _BY['replay_expectations.dev11-ref.json'], 'B2-CARD': _BY['replay_expectations.dev11-card.json']}
LATER = replay.EXPECTATIONS_CHAIN[replay.EXPECTATIONS_CHAIN.index(FILES['B2-CARD']) + 1:]
assert [f.name for f in FILES.values()] == ['replay_expectations.dev11-ref.json', 'replay_expectations.dev11-card.json']
REASONS = {'B1-REF': '用户可见文字里不再出现内部参考编号：附件行写“参考1：”，说明里的 r1–r4 显示为“参考1–4”（dev11 B1）',
           'B2-CARD': '原生卡片模式下，照发的文字不再重复列卡片里的问题和选项（dev11 B2）'}
URL = re.compile(r'https?://\S+')
REF = re.compile(r'(参考\s?)?(?<![A-Za-z0-9])r(\d+)(?:\s*([–\-~～到至])\s*r(\d+))?(?![A-Za-z0-9])')   # B1b：前面已有“参考”就不再补


def _one(m) -> str:
    return (m.group(1) or '参考') + m.group(2) + (f"{m.group(3)}{m.group(4)}" if m.group(4) else '')
ATT_LINE = re.compile(r'- \[r(\d+)\] (.*)')


def _refs(t: str) -> str:
    out, last = [], 0
    for u in URL.finditer(t):
        out += [REF.sub(_one, t[last:u.start()]), u.group(0)]
        last = u.end()
    out.append(REF.sub(_one, t[last:]))
    return ''.join(out)


def b1_ref(old: str) -> str:
    """旧的用户可见文字 → 按 B1-REF 逐字变换后的文字。"""
    out, block = [], None
    for line in old.split('\n'):
        if line.startswith('【'):
            block = 'att' if line.startswith('【参考附件】') else 'flow' if line.startswith('【流程与说明】') else None
            out.append(line); continue
        if block and line.startswith('- '):
            m = ATT_LINE.fullmatch(line) if block == 'att' else None
            out.append(f"- 参考{m.group(1)}：{_refs(m.group(2))}" if m else _refs(line)); continue
        block = None if not line.startswith('- ') else block
        out.append(line)
    return '\n'.join(out)


Q_LINE = re.compile(r'(\d+)）(.*)')
OPT_LINE = re.compile(r'   [A-Z]\. .*')
FOOTER = '可以只回答想答的，用自己的话说也行；没想好的我来定，并告诉你我定了什么。'


def b2_card(old: str, max_cards: int = 4) -> str | None:
    """旧的提问文字 → 卡片模式下照发的文字；不是提问文字、或一个卡片问题都没有时返回 None。"""
    lines = old.split('\n')
    if not lines or lines[-1] != FOOTER:
        return None
    body = lines[:-1]
    i = next((k for k, x in enumerate(body) if Q_LINE.fullmatch(x)), None)
    if i is None:
        return None
    say, qs = body[:i], []
    for x in body[i:]:
        if Q_LINE.fullmatch(x):
            qs.append([Q_LINE.fullmatch(x).group(2), []])
        elif OPT_LINE.fullmatch(x):
            qs[-1][1].append(x)
        else:
            return None
    # 和宿主档案一致：前 max_cards 个位置里选项 ≥2 的进卡片；其余（B2b）连同选项行留在文字里，重新编号
    cards, rest = 0, []
    for k, (q, opts) in enumerate(qs):
        if k < max_cards and len(opts) >= 2:
            cards += 1
        else:
            rest.append((q, opts))
    if not cards:
        return None
    out = list(say)
    for k, (q, opts) in enumerate(rest, 1):
        out += [f"{k}）{q}", *opts]
    if any(opts for _, opts in rest):
        out.append(f"上面的回选项字母或选项文字，或者用自己的话说；另外 {cards} 个问题在选项卡里，点选就行。")
    elif rest:
        out.append(f"上面的直接打字回答；另外 {cards} 个问题在选项卡里，点选就行，也可以用自己的话说。")
    else:
        out.append(f"我在选项卡里问你 {cards} 个问题，点选就行；都不合适的话，直接用自己的话说。")
    return '\n'.join(out)


def t_b2_card(old, new):
    if not isinstance(old, str) or not isinstance(new, str) or old == new:
        return None
    return ['B2-CARD'] if b2_card(old) == new else None


def t_b1_ref(old, new):
    if not isinstance(old, str) or not isinstance(new, str) or old == new:
        return None
    return ['B1-REF'] if b1_ref(old) == new else None


def derive() -> list[dict]:
    base = []
    for f in replay.EXPECTATIONS_CHAIN[:replay.EXPECTATIONS_CHAIN.index(FILES['B1-REF'])]:
        if f.exists():
            base += json.loads(f.read_text(encoding='utf-8'))
    entries, problems = [], []
    env = {'HEX_LOOP': '0', 'HEX_STRICT': '1', 'HEX_HARNESS': '0', 'HEX_VISIBLE_GATE': '0', 'HEX_BACKENDS_SCAN': '0'}
    for recs, seed in GROUPS:
        home = os.path.join(tempfile.mkdtemp(prefix='hex-derive-dev11-'), 'home')
        if seed:
            shutil.copytree(ROOT / seed, home)
        os.environ.update(env, HEX_HOME=home)
        os.environ.pop('HEX_TRANSCRIPT', None)
        for rec in recs:
            rows = [json.loads(x) for x in (ROOT / rec).read_text(encoding='utf-8').splitlines() if x.strip()]
            ver = replay.record_version(str(ROOT / rec), rows)
            for i, row in enumerate(rows, 1):
                got, want = replay.comparison_views(replay.run_row(row), row['output'], ver)
                if LATER and 'user_text' in got:   # box-opt：后来登记的展示文字变化先还原，再核对 dev11 当初登记的值
                    from derive_expectations_boxopt import unflow
                    got['user_text'] = unflow(got['user_text'])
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
                    ch = (t_b1_ref(want.get(f), got.get(f)) or t_b2_card(want.get(f), got.get(f))) if f == 'user_text' else None
                    if not ch:
                        problems.append(f'{rec} 第 {i} 次调用的 {f}：解释不了的差异')
                        continue
                    entries.append({'record': rec, 'call': i, 'field': f, 'old_sha256': replay._sha(want.get(f)), 'new': got.get(f),
                                    'change': ch[0], 'reason': REASONS[ch[0]]})
    if problems:
        raise SystemExit('有解释不了的差异，不登记：\n' + '\n'.join(problems))
    return entries


if __name__ == '__main__':
    es = derive()
    key = lambda e: {k: e[k] for k in ('record', 'call', 'field', 'old_sha256', 'new')}
    if '--check' in sys.argv:
        same = True
        for code, f in FILES.items():
            reg = json.loads(f.read_text(encoding='utf-8')) if f.exists() else []
            mine = [e for e in es if e['change'] == code]
            ok_ = [key(e) for e in mine] == [key(e) for e in reg]
            same &= ok_
            print(f'{f.name}：推出 {len(mine)} 条（{code}），与已登记的 {len(reg)} 条一致：{ok_}')
        print(f'全部一致：{same}')
        raise SystemExit(0 if same else 1)
    print(json.dumps([{k: e[k] for k in ('record', 'call', 'field', 'change')} for e in es], ensure_ascii=False, indent=1))
    if '--write' in sys.argv:
        for code, f in FILES.items():
            mine = [e for e in es if e['change'] == code]
            if f.exists():
                print(f'{f.name} 已存在，不覆盖（--check 会核对它是否仍然正确）')
                continue
            with open(f, 'x', encoding='utf-8') as fh:
                json.dump(mine, fh, ensure_ascii=False, indent=1)
            print(f'已写入 {len(mine)} 条到 {f.name}')
