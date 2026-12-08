"""重放对话记录：把记录里每一次调用（start / turn / taste）按原样重新执行，并和记录的输出逐项比较。

用法：
  python tools/replay.py records/v2/raw/s1.jsonl records/v2/raw/s2.jsonl ...   # 按给定顺序在同一个新的数据目录里重放
  python tools/replay.py --record OUT.jsonl SCRIPT.json                          # 执行一份会话脚本并留存记录
  python tools/replay.py --seed STATE_DIR a.jsonl ...                             # 先复制一份旧状态再重放（迁移记录用）
  python tools/replay.py --version N a.jsonl ...                                  # 记录不在 records/vN/ 下时指定它的版本

比较的字段：见 KEYS（含 a6 起的 receipt / review / candidates / open_targets 等），以及是否交付、出图工单（issued/reason/count）。
a7：版本感知（FIELD_SINCE），有意的变化只通过 tools/replay_expectations.json 精确登记（见 tools/derive_expectations.py）。
时间戳、会话编号、交付文件的具体路径不比较（它们每次运行本来就不同）。
MCP 记录：在进程内走 mcp_server.handle（JSON-RPC 处理层），不经过 stdio 管道；stdio 管道本身由测试 test_findings_a3 覆盖。
注意：重放只重放 HEX 这一侧。宿主当时做的网页搜索不会重新执行；记录里的参考内容按原样重新提交。
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hexagent import cli  # noqa: E402

KEYS = ('ok', 'errors', 'user_text', 'user_reply_is', 'next', 'understood', 'learned', 'pending_memory', 'memory_dropped',
        'forgotten', 'warnings', 'pending_forget', 'forget_dropped', 'retry', 'inferred_unconfirmed', 'entries',
        'reclassified', 'pending_reclassify', 'reclassify_dropped', 'provenance_corrected', 'legacy_hard_items',
        # a7：a6 起的新接口也要比较（独立复测指出：之前 receipt/review/candidates 等不在比较范围里，篡改了也测不出来）
        'how_to_fix', 'rows_by_consent', 'receipt', 'review', 'candidates', 'capability_note', 'handoff_from',
        'receipts', 'reviews', 'open_targets', 'open_candidates',
        # a8：草稿唯一编号
        'draft_id', 'draft_index')

# a7：版本感知。某个字段是从哪个版本开始才有的。重放旧版本的记录时，**只有**“记录产生时还不存在”的字段可以在新输出里多出来；
# 其余字段（包括记录版本已经有的新接口）一律严格比较，多了、少了、变了都算不一致。
FIELD_SINCE = {
    'retry': 4, 'pending_forget': 4, 'forget_dropped': 4, 'memory_scope': 4, 'inferred_unconfirmed': 4, 'applied': 4,
    'reclassified': 5, 'pending_reclassify': 5, 'reclassify_dropped': 5, 'provenance_corrected': 5, 'legacy_hard_items': 5,
    'how_to_fix': 5,
    'receipt': 6, 'review': 6, 'candidates': 6, 'capability_note': 6, 'handoff_from': 6,
    'receipts': 6, 'reviews': 6, 'open_targets': 6, 'open_candidates': 6,
    'rows_by_consent': 7,
    'draft_id': 8, 'draft_index': 8,
}

# a8：旧记录里还不存在的字段，新输出可以多出来——但不再是“任何内容都行”：必须符合下面的结构，并守住关键不变量
# （例如回执永远 verified_by_hex=false）。结构不对就算不一致。
_RECEIPT_STATUS = {'completed', 'failed', 'unknown'}
_VERDICTS = {'pass', 'partial', 'fail', 'undecided'}


def _lst(x, item=lambda v: True):
    return isinstance(x, list) and all(item(v) for v in x)


def _receipt_ok(r):
    return isinstance(r, dict) and isinstance(r.get('id'), str) and isinstance(r.get('ticket_hash'), str) \
        and r.get('status') in _RECEIPT_STATUS and r.get('verified_by_hex') is False and r.get('declared_by') == 'host'


def _review_ok(r):
    return isinstance(r, dict) and isinstance(r.get('id'), str) and r.get('verdict') in _VERDICTS \
        and isinstance(r.get('quote'), str) and r.get('basis') in ('ticket', 'untracked')


SCHEMA = {
    'retry': lambda v: isinstance(v, dict) and _lst(v.get('keep')) and _lst(v.get('fix')),
    'pending_forget': lambda v: _lst(v, lambda x: isinstance(x, str)),
    'forget_dropped': lambda v: _lst(v, lambda x: isinstance(x, str)),
    'memory_scope': lambda v: isinstance(v, tuple) and len(v) == 2,
    'inferred_unconfirmed': lambda v: _lst(v, lambda x: isinstance(x, dict) and 'id' in x),
    'applied': lambda v: v is None or _lst(v, lambda x: isinstance(x, str)),
    'reclassified': lambda v: _lst(v, lambda x: isinstance(x, dict) and isinstance(x.get('aspect'), str) and x.get('to') in ('visual', 'workflow')),
    'pending_reclassify': lambda v: _lst(v, lambda x: isinstance(x, str)),
    'reclassify_dropped': lambda v: _lst(v, lambda x: isinstance(x, str)),
    'provenance_corrected': lambda v: _lst(v, lambda x: isinstance(x, str)),
    'legacy_hard_items': lambda v: _lst(v, lambda x: isinstance(x, dict) and isinstance(x.get('aspect'), str)),
    'how_to_fix': lambda v: isinstance(v, str) and v,
    'receipt': _receipt_ok,
    'review': _review_ok,
    'receipts': lambda v: _lst(v, _receipt_ok),
    'reviews': lambda v: _lst(v, _review_ok),
    'candidates': lambda v: _lst(v, lambda x: isinstance(x, dict) and isinstance(x.get('aspect'), str) and isinstance(x.get('quote'), str)),
    'open_candidates': lambda v: _lst(v, lambda x: isinstance(x, dict) and isinstance(x.get('aspect'), str)),
    'open_targets': lambda v: _lst(v, lambda x: isinstance(x, dict) and isinstance(x.get('what'), str) and 'addressed_in' in x),
    'capability_note': lambda v: isinstance(v, str) and 'generate' in v,
    'handoff_from': lambda v: v is None or (isinstance(v, dict) and isinstance(v.get('session'), str) and v.get('inherits') == []),
    'rows_by_consent': lambda v: isinstance(v, dict) and set(v) == {'host_may_classify', 'needs_user_confirm'},
    'draft_id': lambda v: isinstance(v, str) and bool(__import__('re').fullmatch(r'd\d+-[0-9a-f]{12}', v)),
    'draft_index': lambda v: isinstance(v, int) and v >= 0,
}
assert set(SCHEMA) == set(FIELD_SINCE), '每个“可以多出来”的字段都要有结构检查'
EXPECTATIONS = Path(__file__).resolve().parent / 'replay_expectations.json'
# a8：每个版本的有意变化各登记在自己的文件里，按版本顺序**依次**套用（后一版的旧值指纹针对前一版套用之后的值），
# 这样 a7 登记过的条目不用改写。
EXPECTATIONS_CHAIN = [EXPECTATIONS, Path(__file__).resolve().parent / 'replay_expectations.a8.json',
                      Path(__file__).resolve().parent / 'replay_expectations.a8-quote.json',   # a8 两类变化各一个文件，各自只含一种变换
                      Path(__file__).resolve().parent / 'replay_expectations.dev11-ref.json',  # a9-dev11 B1：可见文字里的参考编号（tools/derive_expectations_dev11.py）
                      Path(__file__).resolve().parent / 'replay_expectations.dev11-card.json',  # a9-dev11 B2：卡片模式下照发的文字不再列选项（同上）
                      Path(__file__).resolve().parent / 'replay_expectations.boxopt-flowhead.json']  # box-opt：说明标题换成普通话（tools/derive_expectations_boxopt.py）
ROOT = Path(__file__).resolve().parents[1]


_TS = __import__('re').compile(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:[+-]\d\d:\d\d|Z)?')


def _drop_at(x):
    """比较时去掉时间戳（每次运行都不同）。a8：只去掉“键名是 at 且值确实是 ISO 时间”的项；at 里放别的东西照常比较。"""
    if isinstance(x, dict):
        return {k: _drop_at(v) for k, v in x.items() if not (k == 'at' and isinstance(v, str) and _TS.fullmatch(v))}
    if isinstance(x, list):
        return [_drop_at(v) for v in x]
    return x


def _sha(x) -> str:
    import hashlib
    return hashlib.sha256(json.dumps(x, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()


def record_version(path: str, rows: list[dict], override: int | None = None) -> int:
    """记录是哪个版本产生的。a8：三个来源必须互相一致，不一致就拒绝重放（防止把新记录放进 records/v3/ 或 --version 1 来放宽比较）：
    - 记录里输出自带的 version（a8 起每个输出都有；更早的版本只有部分命令有）——最可信，全部必须相同；
    - 路径 records/vN/；
    - 命令行 --version N（只在前两者都没有时才允许使用）。"""
    import re
    emb = set()
    for r in rows:
        v = (r.get('output') or {}).get('version')
        if isinstance(v, str) and (m := re.fullmatch(r'1\.0\.0a(\d+)', v)):
            emb.add(int(m.group(1)))
    if len(emb) > 1:
        raise SystemExit(f'{path}：记录里混有多个版本的输出 {sorted(emb)}，拒绝重放')
    m = re.search(r'records/v(\d+)/', Path(path).resolve().as_posix())
    by_path = int(m.group(1)) if m else None
    if emb and by_path is not None and by_path not in emb:
        raise SystemExit(f'{path}：路径说是 v{by_path}，记录里的输出却是 a{min(emb)} 产生的，拒绝重放')
    known = next(iter(emb)) if emb else by_path
    if override is not None:
        if known is not None and override != known:
            raise SystemExit(f'{path}：--version {override} 与记录本身的版本 a{known} 不一致，拒绝重放')
        return override
    if known is None:
        raise SystemExit(f'无法判断 {path} 的版本：放在 records/vN/ 下，或用 --version N 指定')
    return known


def load_expectations() -> list[dict]:
    files = EXPECTATIONS_CHAIN if EXPECTATIONS == EXPECTATIONS_CHAIN[0] else [EXPECTATIONS]   # 测试里替换了 EXPECTATIONS 时只用替换的那一个
    out = []
    for f in files:
        if f.exists():
            out += json.loads(f.read_text(encoding='utf-8'))
    return out


def _run(argv: list[str], stdin: str | None = None) -> dict:
    buf = io.StringIO()
    old_stdin = sys.stdin
    try:
        if stdin is not None:
            sys.stdin = io.TextIOWrapper(io.BytesIO(stdin.encode('utf-8')), encoding='utf-8')
        with contextlib.redirect_stdout(buf):
            cli.main(argv)
    finally:
        sys.stdin = old_stdin
    return json.loads(buf.getvalue())


# a9：新增的、只出现在 next 里的提示字段（旧记录里不存在）。它们有自己的新测试（tests/test_a9_*.py），重放旧记录时不参与比较。
A9_NEXT_KEYS = ('suggested_ask', 'ask_how', 'must_ask_before_draft', 'research_plan', 'style_offer')


def view(out: dict) -> dict:
    v = {k: _drop_at(out.get(k)) for k in KEYS if k in out}
    if isinstance(v.get('warnings'), list):   # a9：融合提醒是新增的（旧记录里没有），有自己的新测试
        v['warnings'] = [w for w in v['warnings'] if not (isinstance(w, str) and w.startswith(('融合：', '提问：')))] or None
        if v['warnings'] is None:
            del v['warnings']
    if isinstance(v.get('next'), dict):
        v['next'] = {k: x for k, x in v['next'].items() if k not in A9_NEXT_KEYS}
    v['delivered'] = bool(out.get('delivery'))
    if 'generation' in out:
        g = out['generation']
        # a8：工单内容也比较（画面提示词、附件、说明、出图途径、hash、张数…；时间戳除外）
        v['generation'] = {'issued': g.get('issued'), 'reason': g.get('reason'), 'ticket': _drop_at(g.get('ticket'))}
    if 'applied' in out:
        v['applied'] = out['applied'].get('changed')
    if 'entries' in out and isinstance(out['entries'], list):
        v['entries'] = [(e.get('id'), e.get('status'), e.get('text')) for e in out['entries']]
    if 'memory_scope' in out:
        v['memory_scope'] = (out['memory_scope'].get('session_only'), out['memory_scope'].get('quote'))
    if 'learned' in out:
        v['learned'] = [(x.get('action'), x.get('id'), tuple(x.get('contradicted') or ())) for x in out['learned']]
    return v


def comparison_views(output: dict, recorded: dict, version: int) -> tuple[dict, dict]:
    got, want = view(output), view(recorded)
    # a3–a8 的旧记录没有这句只读开场提示；文案漂移和记录已有的值仍须严格比较。
    if 3 <= version <= 8 and isinstance(want.get('next'), dict) and 'aesthetic_baseline' not in want['next']:
        nxt = got.get('next')
        if isinstance(nxt, dict) and nxt.get('aesthetic_baseline') == (
            '当前先用 HEX 默认的审美机制起稿；你随时可以直接发你自己的参考图、审美库或偏好，'
            'HEX 会在使用过程中逐步迭代成你自己的审美。'
        ):
            nxt.pop('aesthetic_baseline')
    return got, want


def run_row(row: dict) -> dict:
    argv, inp = row['argv'], row.get('input')
    if argv[0] == 'mcp':   # 经 JSON-RPC 处理层重放
        from hexagent import mcp_server
        r = mcp_server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': argv[1], 'arguments': inp}})
        return r['result']['structuredContent']
    if argv[0] == 'turn':
        return _run(['turn', '--json', json.dumps(inp, ensure_ascii=False)])
    return _run(argv)


def replay(paths: list[str], seed: str | None = None, version: int | None = None) -> int:
    """seed：先把这个数据目录复制进临时目录再重放（用于从旧版本状态继续的记录；原目录不动）。
    version：记录的版本（默认按路径 records/vN/ 判断）。
    有意的行为变化只通过 tools/replay_expectations.json 处理：按“记录文件 + 第几次调用 + 字段”精确定位，
    旧值的 sha256 必须对得上，才换成记下的新值；对不上、或这份记录里有没用到的条目，都算失败。"""
    bad = 0
    exps = load_expectations()
    tmp = tempfile.mkdtemp(prefix='hex-replay-')   # a4：新建临时目录，重放后保留，不做任何删除
    home = os.path.join(tmp, 'home')
    if seed:
        import shutil
        shutil.copytree(seed, home)
    os.environ['HEX_HOME'] = home
    os.environ['HEX_LOOP'] = '0'            # a9-dev6：旧记录是在没有“样图/修改方案”循环的版本下录的
    os.environ['HEX_STRICT'] = '1'          # a9-dev8：旧记录是在“光色构图/落点/每轮参考”都拒收的版本下录的
    os.environ['HEX_HARNESS'] = '0'         # a9-dev9：旧记录是在没有工单/自检的版本下录的
    os.environ['HEX_VISIBLE_GATE'] = '0'    # a9-dev11：旧记录是在“宿主说明里的机器标记不拒收”的版本下录的
    os.environ['HEX_BACKENDS_SCAN'] = '0'   # 不扫本机出图途径，结果才可重复
    os.environ.pop('HEX_TRANSCRIPT', None)
    for p in paths:
        rows = [json.loads(x) for x in Path(p).read_text(encoding='utf-8').splitlines() if x.strip()]
        ver = record_version(p, rows, version)
        rp = Path(p).resolve()
        mine = [e for e in exps if rp == (ROOT / e['record']).resolve()]
        used = set()
        for i, row in enumerate(rows, 1):
            got, want = comparison_views(run_row(row), row['output'], ver)
            for n, e in enumerate(mine):
                if e['call'] != i:
                    continue
                f = e['field']
                if _sha(want.get(f)) != e['old_sha256']:
                    bad += 1
                    print(f'✗ {Path(p).name} 第 {i} 次调用：预期变化 {e["change"]} 已过期（记录里的 {f} 和当初登记的旧值对不上）')
                    continue
                want[f] = e['new']
                if f == 'warnings' and not e['new']:
                    want.pop(f)
                used.add(n)
            for k in set(got) - set(want):
                if FIELD_SINCE.get(k, 0) > ver:
                    if not SCHEMA[k](got[k]):   # a8：可以多出来，但结构必须对
                        bad += 1
                        print(f'✗ {Path(p).name} 第 {i} 次调用：新字段 {k} 的结构不对：{json.dumps(got[k], ensure_ascii=False)[:300]}')
                    got.pop(k)   # 这个字段在记录的版本里还不存在
            if got != want:
                bad += 1
                diff = {k: (want.get(k), got.get(k)) for k in set(got) | set(want) if got.get(k) != want.get(k)}
                print(f'✗ {Path(p).name} 第 {i} 次调用不一致：{json.dumps(diff, ensure_ascii=False)[:600]}')
        for n, e in enumerate(mine):
            if n not in used:
                bad += 1
                print(f'✗ {Path(p).name}：登记的预期变化 {e["change"]}（第 {e["call"]} 次调用 {e["field"]}）没有用上')
        print(f'{"✓" if not bad else "…"} {Path(p).name}：{len(rows)} 次调用已重放（记录版本 a{ver}）')
    print(f'（重放用的数据目录保留在 {tmp}，未删除）')
    print('全部一致' if not bad else f'{bad} 处不一致')
    return 1 if bad else 0


def run_script(script: str, record: str) -> int:
    """script：[{"cmd":"start","brief":…,"caps":…,"host":…} | {"cmd":"turn","payload":{…},"expect_ok":true} | {"cmd":"taste",…}]"""
    os.environ['HEX_TRANSCRIPT'] = record
    steps = json.loads(Path(script).read_text(encoding='utf-8'))
    for i, st in enumerate(steps, 1):
        if st['cmd'] == 'start':
            argv = ['start', '--brief', st['brief'], '--caps', st.get('caps', ''), '--host', st.get('host', '')]
        elif st['cmd'] == 'turn':
            argv = ['turn', '--json', json.dumps(st['payload'], ensure_ascii=False)]
        elif st['cmd'] == 'migrate':
            argv = ['migrate', *st.get('args', [])]
        else:
            argv = ['taste', *st['args']]
        out = _run(argv)
        if out.get('ok') is not st.get('expect_ok', True):
            print(f'✗ 第 {i} 步结果和预期不符：{json.dumps(out, ensure_ascii=False)[:800]}')
            return 1
    print(f'✓ {script}：{len(steps)} 步')
    return 0


if __name__ == '__main__':
    a = sys.argv[1:]
    if a and a[0] == '--record':
        raise SystemExit(run_script(a[2], a[1]))
    ver = None
    if a and a[0] == '--version':
        ver, a = int(a[1]), a[2:]
    if a and a[0] == '--seed':
        raise SystemExit(replay(a[2:], a[1], ver))
    raise SystemExit(replay(a, None, ver))
