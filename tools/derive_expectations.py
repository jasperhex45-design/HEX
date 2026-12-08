"""a7：为旧记录登记“有意的行为变化”（tools/replay_expectations.json）。

做法：用当前代码重放每份旧记录；对每个不一致的字段，只尝试下面这些**写死的、逐字的**变换（每个都对应一个处置编号）。
只有“旧值经过这些变换后与新输出完全相等”时才登记（记下旧值的 sha256 和完整新值）；任何解释不了的差异都会报错退出，不登记。
重放时（tools/replay.py）按“记录 + 第几次调用 + 字段 + 旧值 sha256”精确套用，不做子串忽略。

用法：python tools/derive_expectations.py --check        # 用当前代码核对已登记的 a7 + a8 条目正好解释全部差异（不写文件）
      python tools/derive_expectations.py --a8 --write   # 按变化类别写 a8 的登记文件（已存在的文件不覆盖）
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import replay  # noqa: E402

V4 = 'records/v4/raw/round4-safe-20261108-235337-81fbe7'
V5 = 'records/v5/round5-safe-20261109-004405-ebb8df'
V6 = 'records/v6/round6-safe-20261109-112902-6bb644'
V7 = 'records/v7/round7-safe-20261109-115145-59ae88'
GROUPS = [  # 同一组的记录按顺序在同一个新的数据目录里重放（和测试、日志里的用法一致）；seed = 先复制的旧状态
    ([f'records/v3/raw/{n}.jsonl' for n in ('s1', 's2', 's3', 's4', 's5', 's6', 's7', 's8', 's9', 's10-mcp')], None),
    ([f'{V4}/{n}.jsonl' for n in ('s1', 's2', 's4', 's5', 's6')], None),
    ([f'{V4}/s3-from-a3-synthetic.jsonl'], 'tests/fixtures/a3_synthetic/state'),
    *[([f'{V5}/{n}.jsonl'], 'tests/fixtures/a4_synthetic_E/state') for n in ('s1', 's2', 's4')],
    ([f'{V5}/s3.jsonl'], None),
    ([f'{V6}/s1.jsonl'], 'tests/fixtures/a5_synthetic_GH1/state'),
    ([f'{V6}/s2b.jsonl'], None),
    ([f'{V6}/s2.jsonl'], None),   # a8：脚本写错、被正确拒收的那次未完成运行（复测指出作者测试没重放它）
    ([f'{V7}/s1.jsonl'], 'tests/fixtures/a5_synthetic_G_v2/state'),
    ([f'{V7}/s2.jsonl'], None),
]
KW = '文字自检（不代表画面效果）：像关键词堆砌：多数模型更吃完整句子，删掉不服务于意图的词'


def t_a8_warnings(old, new):
    """A8-KW：流畅的中文长提示词不再被误判为关键词堆砌——只允许“去掉这一整条提醒”这一种变化。"""
    old = old or []
    return ['A8-KW'] if KW in old and [w for w in old if w != KW] == (new or []) else None


def t_a8_quote(old, new):
    """A8-QUOTE：显示“你说的”原话时用用户原文，不再用规范化（NFKC）后的文字。
    只允许：长度相同；每个不同的字符都满足 NFKC(新字符) == 旧字符；并且都落在「…」（你说的）这样的引用里。"""
    import unicodedata
    if not isinstance(old, str) or not isinstance(new, str) or len(old) != len(new) or old == new:
        return None
    spans = [(m.start(1), m.end(1)) for m in re.finditer(r'「([^」]*)」（你说的）', new)]
    for i, (a, b) in enumerate(zip(old, new)):
        if a != b and not (unicodedata.normalize('NFKC', b) == a and any(x <= i < y for x, y in spans)):
            return None
    return ['A8-QUOTE']


A8 = {'warnings': t_a8_warnings, 'user_text': t_a8_quote}
A8_FILE = {'A8-KW': 1, 'A8-QUOTE': 2}   # 登记进 EXPECTATIONS_CHAIN 的第几个文件

C8_OLD = 'caps_update：generate 不能中途加；出图仍要用户确认后另发张数，并且运行环境允许'
C8_NEW = ('caps_update：generate 不能中途加（这是设计上的限制，不要绕过）。要出图就新开一个带 generate 的会话：'
          'hex_status {handoff:true} 拿到交接包，hex_start 时带 handoff_from；新会话要重新展示、重新确认、再说张数')
C10_OLD = '没有指定模型，提示词按通用写法；告诉我你用哪个模型，我可以按它的写法再改一版\n【出图方式】你说的「'
C10_NEW_RE = re.compile(r'提示词按通用写法；出图途径是你说的「([^」]*)」，它底层用哪个模型 HEX 不知道，不需要你再提供\n【出图方式】你说的「\1」')
C9_RE = re.compile(r'参考 r\d+ 的来源改了，但 why 还是旧文字（「[^」]*」）：如果它描述了旧来源，按 id 再提交一次新的 why；核对过不用改就写 keep_why: true')
HOWTO_A5 = ('不在这里改。请宿主把要移出提示词的项和理由给用户看；用户同意后，在下一次 hex_turn 里用 brief.classify '
            '（domain=workflow + kind + why + confirm_quote=用户同意的原话）。HEX 会在会话里留下更正前后的完整记录。')
ATT_OLD_HEAD = '【参考附件】单独附上，不要粘进提示词：'
ATT_NEW_HEAD = '【参考附件】单独附上，不要粘进提示词（用途是宿主写的说明，HEX 不核实）：'


def t_errors(old, new):
    if isinstance(old, list) and C8_OLD in old and [C8_NEW if e == C8_OLD else e for e in old] == new:
        return ['C8']
    return None


def t_warnings(old, new):
    old = old or []
    if not isinstance(new, list):
        return None
    extra = [w for w in new if C9_RE.fullmatch(w)]          # 整条模板完全匹配，不是子串
    rest = [w for w in new if not C9_RE.fullmatch(w)]
    return ['C9'] if extra and rest == old else None


def t_user_text(old, new):
    if not isinstance(old, str) or not isinstance(new, str):
        return None
    changes, cur = [], old
    if C10_OLD in cur:   # C10：只替换“模型那一行 + 紧跟的出图方式行”这一段，原文出现一次
        if cur.count(C10_OLD) != 1:
            return None
        i = cur.index(C10_OLD)
        tail = cur[i + len(C10_OLD):]
        q = tail.split('」', 1)[0]
        old_seg = C10_OLD + q + '」'
        new_seg = f'提示词按通用写法；出图途径是你说的「{q}」，它底层用哪个模型 HEX 不知道，不需要你再提供\n【出图方式】你说的「{q}」'
        assert C10_NEW_RE.fullmatch(new_seg)
        cur = cur.replace(old_seg, new_seg, 1)
        changes.append('C10')
    if ATT_OLD_HEAD in cur:   # a7-ATT：附件标题加一句来源说明；后面每一行加上 [rN]（N 必须与新输出逐行一致）
        lines, nl = cur.split('\n'), new.split('\n')
        if len(lines) != len(nl):
            return None
        out, in_att = [], False
        for a, b in zip(lines, nl):
            if a == ATT_OLD_HEAD:
                out.append(ATT_NEW_HEAD); in_att = True; continue
            if in_att and a.startswith('- '):
                m = re.fullmatch(r'- \[(r\d+)\] (.*)', b)
                if not m or m.group(2) != a[2:]:
                    return None
                out.append(b); continue
            in_att = False
            out.append(a)
        cur = '\n'.join(out)
        changes.append('A7-ATT')
    return changes if changes and cur == new else None


def t_how_to_fix(old, new):
    from hexagent import engine  # noqa: F401
    return ['A7-HOWTO'] if old == HOWTO_A5 and isinstance(new, str) and new.startswith('这里只读，不改。按每一行的 needs_user_confirm_to_move_out 处理') else None


T = {'errors': t_errors, 'warnings': t_warnings, 'user_text': t_user_text, 'how_to_fix': t_how_to_fix}
REASON = {'C8': '拒收文字补上了交接方法（C8）', 'C9': '新增“来源改了但 why 没改”的提醒（C9）', 'C10': '出图途径已知时不再请用户报模型（C10）',
          'A7-ATT': '附件行加上参考编号，标题注明用途是宿主写的（a7 第 1、5 项）', 'A7-HOWTO': 'legacy_report 通用说明与逐行同意规则一致（a7 第 3 项）',
          'A8-KW': '流畅的中文长提示词不再误报“像关键词堆砌”（a8 复测次要问题）',
          'A8-QUOTE': '“你说的”引用显示用户原文，不再显示规范化后的标点（a8 自查发现：全角逗号曾被显示成半角）'}


def derive(mode: str = 'a7') -> list[dict]:
    """mode=a7：从原始记录推 a7 那一批（只用于核对已登记的文件）；mode=a8：先依次套用已登记的 a7 条目，再用 A8 变换解释剩下的差异。"""
    base = json.loads(replay.EXPECTATIONS.read_text(encoding='utf-8')) if mode == 'a8' else []
    table = A8 if mode == 'a8' else T
    entries, problems = [], []
    for recs, seed in GROUPS:
      tmp = tempfile.mkdtemp(prefix='hex-derive-')
      home = os.path.join(tmp, 'home')
      if seed:
          import shutil
          shutil.copytree(ROOT / seed, home)
      os.environ['HEX_HOME'] = home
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
                fn = table.get(f)
                ch = fn(want.get(f), got.get(f)) if fn else None
                if not ch:
                    problems.append(f'{rec} 第 {i} 次调用的 {f}：解释不了的差异')
                    continue
                entries.append({'record': rec, 'call': i, 'field': f, 'old_sha256': replay._sha(want.get(f)), 'new': got.get(f),
                                'change': '+'.join(ch), 'reason': '；'.join(REASON[c] for c in ch)})
    if problems:
        raise SystemExit('有解释不了的差异，不登记：\n' + '\n'.join(problems))
    return entries


if __name__ == '__main__':
    if '--check' in sys.argv:
        # 用当前代码核对：a7 条目 + 各 a8 文件的条目依次套用后，剩下的差异必须为零（也就是 a8 文件正好登记了全部 a8 变化）
        es = derive('a8')
        key = lambda e: {k: e[k] for k in ('record', 'call', 'field', 'old_sha256', 'new')}
        same = True
        for code, idx in A8_FILE.items():
            f = replay.EXPECTATIONS_CHAIN[idx]
            reg = json.loads(f.read_text(encoding='utf-8')) if f.exists() else []
            mine = [e for e in es if e['change'] == code]
            ok_ = [key(e) for e in mine] == [key(e) for e in reg]
            same &= ok_
            print(f'{f.name}：推出 {len(mine)} 条（{code}），与已登记的一致：{ok_}')
        same &= all(e['change'] in A8_FILE for e in es)
        print(f'a7 已登记 {len(json.loads(replay.EXPECTATIONS.read_text(encoding="utf-8")))} 条；a8 共推出 {len(es)} 条；全部一致：{same}')
        raise SystemExit(0 if same else 1)
    mode = 'a8' if '--a8' in sys.argv else 'a7'
    es = derive(mode)
    print(json.dumps([{k: e[k] for k in ('record', 'call', 'field', 'change')} for e in es], ensure_ascii=False, indent=1))
    if '--write' in sys.argv:
        groups = {replay.EXPECTATIONS: es} if mode == 'a7' else {}
        if mode == 'a8':
            for e in es:
                groups.setdefault(replay.EXPECTATIONS_CHAIN[A8_FILE[e['change']]], []).append(e)
        for target, part in groups.items():
            if target.exists():
                print(f'{target.name} 已存在，不覆盖（--check 会核对它是否仍然正确）')
                continue
            with open(target, 'x', encoding='utf-8') as fh:
                json.dump(part, fh, ensure_ascii=False, indent=1)
            print(f'已写入 {len(part)} 条到 {target.name}')
