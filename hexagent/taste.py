"""口味库：HEX 唯一允许“变大”的部分。

两类条目放在同一个文件里，用 kind 区分：
- prefer / avoid：这位用户的个人口味（喜欢什么、不要什么）；
- craft：HEX 自己的审美经验（从反馈里总结出的做法，例如「白色产品放白底要加接触阴影」）。

学习规则：
1. 只从用户自己的话学：每条证据都带一句用户原话（quote），HEX 会核对它真的出现在本会话的用户消息里。
2. 证据有强弱：用户明说 1.0；从几个方向里挑了一个 0.3；用了某条历史偏好且用户确认 0.2。
3. 证据随时间衰减（半衰期 120 天），所以旧口味会慢慢让位给新反馈。
4. 用户说了相反的话：宿主在 learn 里用 against 指出被反驳的条目，HEX 给它记一条负证据；
   权重掉到阈值以下就不再提示。用户也可以直接撤回（forget）或彻底删除（purge）。
5. 当前需求优先：历史偏好只作为“提示”给宿主；本次用户已经表态的那一项，代码拒绝用历史偏好覆盖（见 engine）。
6. 不收隐私：邮箱、手机号、密钥、本机路径一律拒收。
"""
from __future__ import annotations

import math
import hashlib
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path

from . import store
from .text import compact, dice, private_hits

KINDS = ('prefer', 'avoid', 'craft')
STRENGTH = {'said': 1.0, 'picked': 0.3, 'reused': 0.2, 'contradicted': -1.0}
HALF_LIFE_DAYS = 120
SHOW_MIN = 0.35   # 单次“选方向”(0.3) 不会单独被提示；要再出现一次或用户明说才会
MAX_ENTRIES, MAX_BYTES = 500, 256 * 1024


def path() -> Path:
    return store.home() / 'taste.json'


class Corrupt(Exception):
    """口味库文件存在但读不懂：绝不覆盖它（否则用户积累的口味会丢）。"""


def load() -> dict:
    p = path()
    if not p.exists():
        return {'version': 1, 'entries': []}
    data = store.read_json(p, None)
    if not isinstance(data, dict) or not isinstance(data.get('entries'), list):
        raise Corrupt(f'口味库文件损坏或格式不对：{p.name}。HEX 不会覆盖它；请先备份/修复（或移走后重新开始）')
    for i, e in enumerate(data['entries']):
        if (why := _entry_problem(e)):
            raise Corrupt(f'口味库第 {i + 1} 条结构不对（{why}）。HEX 不会覆盖它；请修复或移走后重新开始')
    return data


_report_data = ContextVar('taste_report_data', default=None)


@contextmanager
def report_snapshot():
    data = load()
    previous = _report_data.set(data)
    try:
        yield data
    finally:
        _report_data.reset(previous)


def read_data() -> dict:
    data = _report_data.get()
    return data if data is not None else load()


def _entry_problem(e) -> str | None:
    if not isinstance(e, dict):
        return '不是对象'
    for k, t in (('id', str), ('kind', str), ('text', str), ('status', str), ('evidence', list)):
        if not isinstance(e.get(k), t):
            return f'缺少或类型不对：{k}'
    if e['kind'] not in KINDS:
        return f'kind={e["kind"]}'
    for v in e['evidence']:
        if not isinstance(v, dict) or not isinstance(v.get('strength'), (int, float)) or not isinstance(v.get('at'), str):
            return '证据格式不对'
    return None


def save(data: dict) -> None:
    store.write_json(path(), data)


def _age_days(at: str) -> float:
    try:
        then = datetime.fromisoformat(at)
    except (TypeError, ValueError):
        return 0.0
    if then.tzinfo is None:  # 没写时区的时间按 UTC 处理（手工编辑过的文件常见）
        from datetime import timezone
        then = then.replace(tzinfo=timezone.utc)
    return max((store.CLOCK() - then).total_seconds() / 86400, 0.0)


def weight(entry: dict) -> float:
    w = 0.0
    for ev in entry.get('evidence', []):
        w += ev.get('strength', 0) * math.pow(0.5, _age_days(ev.get('at', '')) / HALF_LIFE_DAYS)
    return round(w, 3)


def effective_status(entry: dict) -> str:
    """条目“实际上”是什么状态（读时判定，不改文件）：
    - active：有“选过”以外的正面证据（用户亲口说过 said、确认后复用 reused 等）的个人口味，或做法经验（craft）；
    - inferred：只有“从几个方向里挑了一个”这类推断证据（a3 及更早版本自动写入的），**不是**用户确认过的口味——
      不会被提示、不能在草稿里当历史口味用，可以被用户的一句话直接撤掉；
    - retracted：已撤回。"""
    st = entry.get('status')
    if st != 'active':
        return st or 'unknown'
    if entry.get('kind') == 'craft':
        return 'active'
    hows = {v.get('how') for v in entry.get('evidence', []) if isinstance(v, dict)}
    # 只有“选过”（picked）这一种证据 = 旧版本由选方向自动写入、用户从没确认过的推断。
    # 其他来源（said / reused / 更早版本的写法）照旧算有效，避免误伤用户确认过的条目。
    pos = hows - {'contradicted'}
    return 'inferred' if pos and pos <= {'picked'} else 'active'


def said_quote(entry: dict) -> str:
    """这条口味最近一次来自用户自己表态的原话（“确认”这类复用证据不算）。"""
    ev = [v for v in entry.get('evidence', []) if v.get('how') in ('said', 'picked')]
    return str((ev or entry.get('evidence') or [{}])[-1].get('quote', ''))


def find(data: dict, eid: str) -> dict | None:
    return next((e for e in data['entries'] if e.get('id') == eid), None)


def validate_learn(item, said_this_session: str) -> list[str]:
    """一条 learn 是否可写。返回问题列表（空 = 可写）。"""
    from .text import quote_in
    probs = []
    if not isinstance(item, dict):
        return ['learn 每项必须是对象：{"kind","text","quote"}']
    if item.get('kind') not in KINDS:
        probs.append(f"kind 只能是 {'/'.join(KINDS)}")
    text, quote = item.get('text'), item.get('quote')
    if not isinstance(text, str) or len(text.strip()) < 2:
        probs.append('text：一句具体的口味或做法（至少 2 个字）')
    if not isinstance(quote, str) or not quote_in(quote, said_this_session):
        probs.append('quote 必须是用户在本会话里的原话片段（逐字，至少 2 个字）——口味只能从用户自己的话学')
    for field in ('text', 'quote'):
        if isinstance(item.get(field), str) and (hits := private_hits(item[field])):
            probs.append(f"{field} 含{'、'.join(hits)}，口味库不收")
    tags = item.get('tags', [])
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        probs.append('tags 是字符串列表（适用范围，如 ["海报"]；[] = 通用）')
    elif bad := [t for t in tags if t.strip() and not quote_in(t, said_this_session)]:
        probs.append(f"tags 只能用用户说过的词（{'、'.join(bad)} 用户没说过）")
    if not isinstance(item.get('against', []), list):
        probs.append('against 是被这句话反驳的条目 id 列表')
    return probs


ONE_OFF = ('这次', '这一次', '这回', '这张', '这一张', '本次', '今天', '这一版', '这版', '这个项目', '暂时', '临时', '先用',
           'this time', 'this one', 'for now')
LASTING = ('以后', '下次', '每次', '一直', '总是', '平时', '向来', '通常', '都要', '都别', '永远',
           'always', 'never', 'in general', 'from now on')
TASTE = ('喜欢', '讨厌', '偏爱', '习惯', '受不了', 'i like', 'i prefer', "i don't like", 'i love', 'i hate')


POSTPONE = ('再讨论', '以后再说', '回头再', '先不定', '再定', '再看', '以后再聊')
CLAUSE_SPLIT = re.compile(r'[，,。.;；!！?？\n]|但是|不过|可是')


def clause_of(message: str, quote: str) -> str:
    """原话里包含 quote 的那几个分句（长期/本次的判断只看这一段，不看整条消息里无关的词）。"""
    parts = [x for x in CLAUSE_SPLIT.split(message or '') if x.strip()]
    q = compact(quote)
    hit = [x for x in parts if compact(x) and (compact(x) in q or q in compact(x) or _overlap(compact(x), q))]
    return '，'.join(hit) if hit else quote


def _overlap(a: str, b: str) -> bool:
    return len(a) >= 2 and len(b) >= 2 and any(a[i:i + 2] in b for i in range(len(a) - 1))


def is_lasting(clause: str) -> bool:
    low = (clause or '').casefold()
    if any(w in low for w in POSTPONE):
        return False
    one_off = any(w in low for w in ONE_OFF)
    return any(w in low for w in LASTING) or (any(w in low for w in TASTE) and not one_off)


def durability_problem(kind: str, clause: str, before_delivery: bool) -> str | None:
    """这段原话能不能拿来学“长期口味”（只看引用所在的分句）。
    - craft（HEX 自己的做法经验）：不限；
    - 交付前：只有分句里明确说了“以后/一直/我喜欢…”才行，否则是本次任务的要求；
    - 交付后：可以，但个人口味一律先问用户确认（见 engine 的待确认记忆）。"""
    if kind == 'craft':
        return None
    if before_delivery and not is_lasting(clause):
        return '这句是本次任务的要求（交付前说的，分句里没有“以后/一直/我喜欢”这类长期说法），不是长期口味'
    return None


def entry_id(data: dict, kind: str, text: str) -> str:
    """由内容决定的 id（同一套输入重放时 id 不变），和已有条目冲突时加序号。"""
    base = 't-' + hashlib.sha1(f'{kind}|{compact(text)}'.encode('utf-8')).hexdigest()[:6]
    ids, eid, n = {e['id'] for e in data['entries']}, base, 1
    while eid in ids:
        n += 1
        eid = f'{base}-{n}'
    return eid


def learn(data: dict, item: dict, session_id: str, how: str = 'said') -> dict:
    """写入一条证据（调用前已 validate）。返回 {action, id}。"""
    kind, text = item['kind'], item['text'].strip()
    tags = [t.strip() for t in item.get('tags') or [] if isinstance(t, str) and t.strip()]
    ev = {'session': session_id, 'quote': item['quote'].strip(), 'how': how,
          'strength': STRENGTH[how], 'at': store.now()}
    if item.get('confirm_quote'):
        ev['confirmed_by'] = item['confirm_quote']  # 用户对“以后都按这个来吗？”的回答
    result = {'contradicted': []}
    for eid in item.get('against') or []:
        if (old := find(data, eid)) is not None and effective_status(old) == 'active':
            old['evidence'].append({**ev, 'how': 'contradicted', 'strength': STRENGTH['contradicted']})
            old['updated'] = ev['at']
            result['contradicted'].append(eid)
    # 反向条目自动对冲：新说「不要 X」时，文字相近的「喜欢 X」记负证据（反之亦然）
    opposite = {'prefer': 'avoid', 'avoid': 'prefer'}.get(kind)
    for e in data['entries']:
        if opposite and e.get('kind') == opposite and effective_status(e) == 'active' and dice(e['text'], text) >= 0.6 \
                and e['id'] not in result['contradicted'] and how == 'said':
            e['evidence'].append({**ev, 'how': 'contradicted', 'strength': STRENGTH['contradicted']})
            result['contradicted'].append(e['id'])
    same = next((e for e in data['entries'] if e.get('kind') == kind and e.get('status') in ('active', 'inferred')   # 推断条目被用户亲口确认后转正
                 and (compact(e['text']) == compact(text) or dice(e['text'], text) >= 0.6)), None)
    if same:
        same['evidence'].append(ev)
        if how == 'said':
            same['status'] = 'active'
        same['tags'] = list(dict.fromkeys(same.get('tags', []) + tags))
        same['updated'] = ev['at']
        return {**result, 'action': 'reinforced', 'id': same['id']}
    entry = {'id': entry_id(data, kind, text), 'kind': kind, 'text': text, 'aspect': item.get('aspect') or '',
             'tags': tags, 'evidence': [ev], 'status': 'active', 'created': ev['at'], 'updated': ev['at']}
    data['entries'].append(entry)
    return {**result, 'action': 'added', 'id': entry['id']}


def capacity_problem(data: dict) -> str | None:
    import json
    size = len(json.dumps(data, ensure_ascii=False).encode('utf-8'))
    if len(data['entries']) > MAX_ENTRIES or size > MAX_BYTES:
        return f'口味库已有 {len(data["entries"])} 条 / {size} 字节，超过上限；请用户用 taste 命令整理（HEX 不会自动删除）'
    return None


def _relevance(entry: dict, text: str) -> float:
    tags = entry.get('tags') or []
    if not tags:
        return 1.0 if entry['kind'] == 'craft' else 0.8  # 通用口味：可用但不如对题的
    c = compact(text)
    activated: set[str] = set()
    if re.search(r'(?<![a-z0-9])cos(?:play)?(?![a-z0-9])|大片|妆造|模特|角色|衣着|穿搭|街拍|旅拍', text, re.I):
        activated.update(('人像', '写真', '时尚'))
    if any(w in c for w in ('衣着', '穿搭', '妆造', '战衣', '礼服')):
        activated.add('服装')
    if any(w in c for w in ('机位', '仰拍', '俯拍', '广角', '透视', '特写')):
        activated.add('构图')
    if any(w in c for w in ('逆光', '打光', '光线', '霓虹')):
        activated.add('光影')
    return 1.0 if any(compact(t) and (compact(t) in c or compact(t) in activated) for t in tags) else 0.0


def hints(text: str, limit: int = 6) -> dict:
    """给宿主的提示：本题相关的个人口味 + HEX 审美经验。只是提示，当前原话永远优先。"""
    data, mine, craft = read_data(), [], []
    for e in data['entries']:
        if effective_status(e) != 'active':   # 推断条目（只被“选过”）不提示
            continue
        w = weight(e)
        if w < SHOW_MIN:
            continue
        rel = _relevance(e, text)
        if rel <= 0:
            continue
        row = {'id': e['id'], 'kind': e['kind'], 'text': e['text'], 'aspect': e.get('aspect', ''),
               'tags': e.get('tags', []), 'weight': w, 'evidence': len(e['evidence']), 'last_quote': said_quote(e)}
        (craft if e['kind'] == 'craft' else mine).append((w * rel, row))
    pick = lambda rows: [r for _, r in sorted(rows, key=lambda x: -x[0])[:limit]]
    return {'personal': pick(mine), 'craft': pick(craft)}


def listing(include_retracted: bool = False) -> list[dict]:
    out = []
    for e in read_data()['entries']:
        if effective_status(e) not in ('active', 'inferred') and not include_retracted:
            continue
        out.append({'id': e['id'], 'kind': e['kind'], 'text': e['text'], 'tags': e.get('tags', []),
                    'weight': weight(e), 'status': effective_status(e), 'stored_status': e.get('status'), 'evidence': [
                        {'quote': v.get('quote', ''), 'how': v.get('how', ''), 'at': v.get('at', '')} for v in e['evidence']]})
    return out


def _forget(eid: str, reason: str = '') -> dict:
    data = load()
    e = find(data, eid)
    if e is None:
        return {'ok': False, 'error': f'没有条目 {eid}'}
    e['status'], e['retracted'] = 'retracted', {'at': store.now(), 'reason': reason}
    save(data)
    return {'ok': True, 'id': eid, 'status': 'retracted'}


def _restore(eid: str) -> dict:
    data = load()
    e = find(data, eid)
    if e is None or e.get('status') != 'retracted':
        return {'ok': False, 'error': f'没有已撤回的条目 {eid}'}
    was = (e.get('retracted') or {}).get('was')
    e['status'] = 'inferred' if was == 'inferred' else 'active'   # 撤回前是“未确认的推断”的，恢复后仍是推断，不会因此转正
    e.setdefault('history', []).append({'restored': store.now()})
    save(data)
    return {'ok': True, 'id': eid, 'status': effective_status(e)}


def _purge(eid: str) -> dict:
    data = load()
    before = len(data['entries'])
    data['entries'] = [e for e in data['entries'] if e.get('id') != eid]
    if len(data['entries']) == before:
        return {'ok': False, 'error': f'没有条目 {eid}'}
    save(data)
    return {'ok': True, 'id': eid, 'status': 'purged'}


def _edit(eid: str, text: str | None = None, tags: list[str] | None = None) -> dict:
    """改文字或适用范围（tags=[] 表示通用）。旧值留在 history 里。"""
    data = load()
    e = find(data, eid)
    if e is None:
        return {'ok': False, 'error': f'没有条目 {eid}'}
    if text is None and tags is None:
        return {'ok': False, 'error': '要改什么：--text 或 --tags'}
    if hits := private_hits((text or '') + ' '.join(tags or [])):
        return {'ok': False, 'error': f"含{'、'.join(hits)}，口味库不收"}
    e.setdefault('history', []).append({'text': e['text'], 'tags': e.get('tags', []), 'at': store.now()})
    if text is not None and text.strip():
        e['text'] = text.strip()
    if tags is not None:
        e['tags'] = [t.strip() for t in tags if t.strip()]
    e['updated'] = store.now()
    save(data)
    return {'ok': True, 'id': eid, 'text': e['text'], 'tags': e['tags']}


def _locked(fn):
    def wrapper(*a, **kw):
        with store.lock():
            return fn(*a, **kw)
    wrapper.__name__ = fn.__name__.lstrip('_')
    wrapper.__doc__ = fn.__doc__
    return wrapper


forget, purge, edit, restore = _locked(_forget), _locked(_purge), _locked(_edit), _locked(_restore)


def migration_report(data: dict | None = None) -> dict:
    """只读：列出旧版本（a3 及更早）自动写入、但从未经用户确认的推断条目。不改任何文件。"""
    data = data or load()
    inferred = [{'id': e['id'], 'text': e['text'], 'sessions': sorted({v.get('session', '') for v in e['evidence'] if isinstance(v, dict)}),
                 'evidence': [v.get('how') for v in e['evidence'] if isinstance(v, dict)]}
                for e in data['entries'] if effective_status(e) == 'inferred']
    return {'entries': len(data['entries']), 'inferred_unconfirmed': inferred,
            'note': 'a4 读这些条目时一律当作“未确认的推断”：不提示、不能当历史口味用；文件内容不变。'
                    '如需把状态写进文件，用 hexagent migrate --apply（会先备份原文件）。'}


def _migrate_apply() -> dict:
    """把推断条目在文件里明确标成 inferred（先备份整个 taste.json，原条目和证据都保留）。"""
    import shutil
    p = path()
    data = load()
    targets = [e for e in data['entries'] if effective_status(e) == 'inferred' and e.get('status') == 'active']
    if not targets:
        return {'ok': True, 'changed': [], 'backup': None}
    bak = p.with_name(f"taste.json.pre-a4-{store.CLOCK().strftime('%Y%m%d-%H%M%S')}.bak")
    shutil.copy2(p, bak)
    for e in targets:
        e['status'] = 'inferred'
        e.setdefault('history', []).append({'migrated': store.now(), 'from': 'active', 'why': '只有“选过”的推断证据，未经用户确认'})
    save(data)
    return {'ok': True, 'changed': [e['id'] for e in targets], 'backup': bak.name}


migrate_apply = _locked(_migrate_apply)
