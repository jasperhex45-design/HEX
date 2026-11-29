"""经验库（a9-dev9）：HEX 从自己做过的活里攒经验，下次同类任务直接用上。

和口味库不是一回事：
  - 口味库记“这位用户喜欢什么”，要用户点头才记；
  - 经验库记“这类图第一版常在哪里被改”，来源是 HEX 自己的修改方案和自检结论（不是用户原话），自动记。
三样东西：
  lessons  按（用途，模型）记下被改过的地方；同一条在两个以上的会话里出现、而且改完以后用户点了头，就提议升成出稿前的必查项，
           用户同意才升（a9-dev10：一次偶然的发现不能静默改写标准）；
  runs     每类任务做了几次、几次一版过、一共改了几轮；
  slips    宿主在哪一步被 HEX 退回过、最近一次因为什么（下次派同一步时提醒）。
只存在本机 HEX_HOME 里，不联网。文件损坏时当作没有经验，并且不再写入（不覆盖）。
"""
from __future__ import annotations

import uuid

from . import store
from .text import dice, private_hits

FORMAT = 'hexagent.lessons.v1'
PROVEN = 2          # 在这么多个不同会话里出现过，才提议升成必查项
LIVE = ('active', 'proposed', 'proven')   # declined：用户不要当必查项，也不再当提示
MAX_LESSONS = 200
MAX_GAPS = 100
CAUSES = ('library_gap', 'retrieval_miss', 'prompt_drop', 'model_noncompliance', 'user_preference')


def _path():
    return store.home() / 'lessons.json'


def load() -> dict:
    p = _path()
    if not p.exists():
        return {'format': FORMAT, 'lessons': [], 'runs': {}, 'slips': {}, 'gaps': []}
    try:
        d = store.read_json(p, None)
    except Exception:   # noqa: BLE001
        d = None
    if not isinstance(d, dict) or d.get('format') != FORMAT or not isinstance(d.get('lessons'), list) \
            or not isinstance(d.get('runs'), dict) or not isinstance(d.get('slips'), dict):
        return {'format': FORMAT, 'lessons': [], 'runs': {}, 'slips': {}, 'gaps': [], '_corrupt': True}
    if not isinstance(d.get('gaps'), list):
        d['gaps'] = []
    return d


def save(d: dict) -> bool:
    if d.get('_corrupt'):
        return False
    store.write_json(_path(), d)
    return True


def note(d: dict, use: str, model: str, text: str, sid: str, kind: str = 'fix', cause: str = '') -> dict | None:
    """记一条“这类图被改过的地方”。相近的并成一条并累计会话数。"""
    text = ' '.join(str(text).split())[:120]
    if len(text) < 4 or private_hits(text):
        return None
    for e in d['lessons']:
        if e['use'] == use and e.get('status', 'active') in LIVE and dice(e['text'], text) >= 0.6:
            if sid not in e['sessions']:
                e['sessions'].append(sid)
                e['sessions'] = e['sessions'][-10:]
                e['n'] += 1
            e['last'] = store.now()
            if model not in e['models']:
                e['models'].append(model)
            if cause in CAUSES and not e.get('cause'):
                e['cause'] = cause
            if e.get('status', 'active') == 'active' and e['n'] >= PROVEN:
                e['status'] = 'proposed'
            return e
    e = {'id': 'L-' + uuid.uuid4().hex[:6], 'use': use, 'models': [model], 'kind': kind, 'text': text, 'n': 1,
         'sessions': [sid], 'first': store.now(), 'last': store.now(), 'status': 'active',
         **({'cause': cause} if cause in CAUSES else {})}
    d['lessons'].append(e)
    if len(d['lessons']) > MAX_LESSONS:   # 满了：先丢只出现过一次、最旧的
        d['lessons'].sort(key=lambda x: (x['n'] >= PROVEN, x['last']))
        del d['lessons'][0]
    return e


def record_gap(d: dict, category: str, query: str, note_text: str, sid: str, cause: str = 'library_gap') -> dict | None:
    """记一条参考库缺失或检索漏召回缺口（不污染用户口味库）。"""
    txt = ' '.join(str(note_text).split())[:140]
    q = ' '.join(str(query).split())[:80]
    if len(txt) < 2 or private_hits(txt + ' ' + q):
        return None
    gaps = d.setdefault('gaps', [])
    for g in gaps:
        if g.get('category') == category and dice(g.get('note', ''), txt) >= 0.7:
            g['n'] = g.get('n', 1) + 1
            g['last'] = store.now()
            if q and q not in g.get('queries', []):
                g['queries'] = (g.get('queries', []) + [q])[-5:]
            return g
    g = {'id': 'G-' + uuid.uuid4().hex[:6], 'category': category or '', 'cause': cause,
         'queries': [q] if q else [], 'note': txt, 'n': 1, 'sessions': [sid] if sid else [], 'last': store.now()}
    gaps.append(g)
    if len(gaps) > MAX_GAPS:
        del gaps[0]
    return g


def record_failure(use: str, model: str, text: str, sid: str, cause: str = 'model_noncompliance', query: str = '') -> dict:
    """按五分法归因记录未通过项：缺参考记入 gaps，执行/提示缺陷记入 lessons，用户偏好绝不越权自动写入口味库。"""
    if cause not in CAUSES:
        return {'ok': False, 'error': f'未知归因：{cause}'}
    if cause == 'user_preference':
        return {'ok': True, 'routed': 'taste_requires_user_confirm'}
    d = load()
    if cause in ('library_gap', 'retrieval_miss'):
        g = record_gap(d, use, query, text, sid, cause=cause)
        if not g:
            return {'ok': False, 'error': '缺口描述过短或含敏感词'}
        return {'ok': save(d), 'routed': 'gaps', 'entry': g}
    e = note(d, use, model, text, sid, kind=cause, cause=cause)
    if not e:
        return {'ok': False, 'error': '经验描述过短或含敏感词'}
    return {'ok': save(d), 'routed': 'lessons', 'entry': e}


def for_task(d: dict, use: str, model: str) -> tuple[list[dict], list[dict]]:
    """（用户同意当必查项的，其余还在观察、当提示的）。同模型的排前面。"""
    hit = [e for e in d['lessons'] if e['use'] == use and e.get('status', 'active') in LIVE]
    hit.sort(key=lambda e: (model in e['models'], e['n'], e['last']), reverse=True)
    return [e for e in hit if e['status'] == 'proven'][:3], [e for e in hit if e['status'] != 'proven'][:3]


def decide(d: dict, ids: list[str], yes: bool, quote: str) -> list[dict]:
    """用户对“以后同类图都先查这一项吗？”的回答。"""
    done = []
    for e in d['lessons']:
        if e['id'] in ids and e.get('status') == 'proposed':
            e['status'] = 'proven' if yes else 'declined'
            e['decided'] = {'quote': quote[:80], 'at': store.now()}
            done.append(e)
    return done


def run(d: dict, use: str, model: str, rounds: int) -> dict:
    r = d['runs'].setdefault(f'{use}|{model}', {'sessions': 0, 'first_pass': 0, 'rounds': 0})
    r['sessions'] += 1
    r['first_pass'] += 1 if rounds == 0 else 0
    r['rounds'] += rounds
    return r


def slip(section: str, err: str) -> None:
    d = load()
    x = d['slips'].setdefault(section, {'n': 0, 'last': ''})
    x['n'] += 1
    x['last'] = ' '.join(str(err).split())[:160]
    save(d)


def listing() -> dict:
    d = load()
    return {'ok': True, 'lessons': [e for e in d['lessons'] if e.get('status', 'active') in LIVE],
            'runs': d['runs'], 'slips': d['slips'], 'gaps': d.get('gaps', []), **({'corrupt': True} if d.get('_corrupt') else {})}


def forget(lid: str) -> dict:
    d = load()
    e = next((x for x in d['lessons'] if x['id'] == lid), None)
    if not e:
        return {'ok': False, 'error': f'没有这条经验 {lid}'}
    d['lessons'].remove(e)
    return {'ok': save(d), 'removed': lid}


def clear() -> dict:
    d = load()
    n = len(d['lessons'])
    d.update({'lessons': [], 'runs': {}, 'slips': {}, 'gaps': []})
    return {'ok': save(d), 'removed': n}
