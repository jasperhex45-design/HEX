"""风格库：用户同意后，把一次做成的设计方式收成“风格卡”，下次相关需求可以直接用。

和口味库的区别：
- 口味库（taste）记“用户喜欢/不要什么”这类单条偏好；
- 风格库（styles）记“一整套做法”：光、色、构图各怎么定，用了哪些参考的哪些视觉属性，适合什么场合。

规则：
1. 只有用户同意才存。流程：宿主提出 style_save（只给名字、标签、适用场景）→ HEX 把“要存成风格卡吗”原文发给用户 →
   用户下一句明确肯定才写入。卡片内容由 HEX 从已确认的草稿里取，宿主不能自己编内容。
2. 只存文字：决定、参考的链接/片名和视觉属性描述。不存图片，不存用户的隐私信息、本机路径。
3. 参考只是资料：卡片里出现像指令的句子一律拒收。
4. 用户随时可以撤回（forget）或彻底删除（purge）；损坏的文件绝不覆盖。
5. 用的时候：卡片只是“提示”，当前用户原话永远优先；decisions 里写 source=style + 卡片 id。
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from . import store
from .text import compact, private_hits

MAX_CARDS, MAX_BYTES = 200, 512 * 1024
FACETS = ('光', '色', '构图')


class Corrupt(Exception):
    """风格库文件存在但读不懂：绝不覆盖。"""


def path() -> Path:
    return store.home() / 'styles.json'


def load() -> dict:
    p = path()
    if not p.exists():
        return {'version': 1, 'cards': []}
    data = store.read_json(p, None)
    if not isinstance(data, dict) or not isinstance(data.get('cards'), list):
        raise Corrupt(f'风格库文件损坏或格式不对：{p.name}。HEX 不会覆盖它；请先备份/修复（或移走后重新开始）')
    for i, c in enumerate(data['cards']):
        if not isinstance(c, dict) or not all(isinstance(c.get(k), t) for k, t in (('id', str), ('name', str), ('status', str), ('facets', dict))):
            raise Corrupt(f'风格库第 {i + 1} 张卡结构不对。HEX 不会覆盖它；请修复或移走后重新开始')
    return data


def save(data: dict) -> None:
    store.write_json(path(), data)


def card_id(name: str, session: str) -> str:
    return 's-' + hashlib.sha1(f'{name}|{session}'.encode('utf-8')).hexdigest()[:6]


def find(data: dict, cid: str) -> dict | None:
    return next((c for c in data['cards'] if c.get('id') == cid), None)


def check_fields(name, tags, when) -> list[str]:
    from .refs import instruction_like
    errs = []
    if not isinstance(name, str) or not 2 <= len(name.strip()) <= 20:
        errs.append('style_save.name：风格卡的名字，2–20 个字（用画面特征起名，如“雨夜霓虹街拍”）')
    if tags is not None and (not isinstance(tags, list) or len(tags) > 6 or not all(isinstance(t, str) and 1 <= len(t.strip()) <= 12 for t in tags)):
        errs.append('style_save.tags：0–6 个短标签（用来在以后相关需求里找到它，如“街拍”“夜景”）')
    if when is not None and (not isinstance(when, str) or len(when.strip()) > 80):
        errs.append('style_save.when：一句话说适合什么场合（80 字内，可省略）')
    for label, val in (('name', name), ('when', when), ('tags', ' '.join(tags) if isinstance(tags, list) and all(isinstance(t, str) for t in tags) else '')):
        if isinstance(val, str):
            if private_hits(val):
                errs.append(f'style_save.{label}：不能含邮箱、手机号、密钥、本机路径等隐私')
            if (hit := instruction_like(val)):
                errs.append(f'style_save.{label} 里有像指令的内容（「{hit}」）')
    return errs


def capacity_problem(data: dict) -> str | None:
    live = [c for c in data['cards'] if c.get('status') == 'active']
    if len(live) >= MAX_CARDS:
        return f'风格库已有 {len(live)} 张卡（上限 {MAX_CARDS}）：先让用户删掉不用的'
    if len(str(data).encode('utf-8')) > MAX_BYTES:
        return '风格库文件太大：先让用户清理不用的卡'
    return None


def add(card: dict) -> dict:
    data = load()
    if (why := capacity_problem(data)):
        raise Corrupt(why)
    if any(c.get('status') == 'active' and compact(c['name']) == compact(card['name']) for c in data['cards']):
        raise Corrupt(f"已经有一张叫「{card['name']}」的风格卡：换个名字，或让用户先撤回旧的")
    data['cards'].append(card)
    save(data)
    return card


def listing(include_retracted: bool = False) -> list[dict]:
    return [c for c in load()['cards'] if include_retracted or c.get('status') == 'active']


def forget(cid: str, why: str = '') -> dict:
    data = load()
    c = find(data, cid)
    if not c or c.get('status') != 'active':
        return {'ok': False, 'errors': [f'没有有效的风格卡 {cid}']}
    c['status'], c['retracted_at'], c['retracted_why'] = 'retracted', store.now(), why
    save(data)
    return {'ok': True, 'retracted': cid, 'name': c['name']}


def purge(cid: str) -> dict:
    data = load()
    n = len(data['cards'])
    data['cards'] = [c for c in data['cards'] if c.get('id') != cid]
    if len(data['cards']) == n:
        return {'ok': False, 'errors': [f'没有风格卡 {cid}']}
    save(data)
    return {'ok': True, 'purged': cid}


def build_card(s: dict, ss: dict, d: dict, facets: dict, adopted: list, tags: list[str], draft_id: str) -> dict:
    """构造可持久化且含跨端可迁移视觉语法的风格卡（完全兼容旧卡片格式）。"""
    from . import dissect
    medium = dissect.detect_medium(s)
    rules: list[str] = []
    for x in d.get('decisions') or []:
        what = str(x.get('what', '')).strip()
        if what and what not in rules:
            rules.append(what)
    for g in FACETS:
        for item in facets.get(g) or []:
            if item and item not in rules:
                rules.append(item)
    residue = []
    for r in s.get('refs') or []:
        if r.get('status') == 'rejected' or r.get('anti'):
            continue
        for val in list(r.get('source_residue') or []) + ([r.get('not_take')] if r.get('not_take') else []):
            t = str(val).strip()
            if t and t not in residue:
                residue.append(t)
    card = {
        'id': card_id(ss['name'].strip(), s['id']),
        'name': ss['name'].strip(),
        'status': 'active',
        'tags': [t.strip() for t in tags],
        'when': (ss.get('when') or '').strip(),
        'facets': facets,
        'refs': adopted,
        'model': d['model'],
        'prompt_example': d['rendered'].get('prompt', ''),
        'from_session': s['id'],
        'draft_id': draft_id,
        'decision_sources': sorted({x['source'] for x in d['decisions']}),
        'primary_medium': medium.get('label', '摄影/综合写实'),
        'core_rules': rules[:8],
        'transfer_scope': {
            'strong': ['光影方向与光比', '色彩主次关系', '主媒介与表面质感'],
            'conditional': ['机位焦段', '构图占比（须按新主体与用途重裁决）'],
            'do_not_transfer': residue[:8],
        },
        'source_residue': residue[:8],
        'drift_warnings': ['复用时只在提示词里激活 3–5 条 core_rules，防止词海过载', '严禁带入 source_residue 所列原人物/文字/道具'],
    }
    if isinstance(ss.get('series_lock'), dict) and ss['series_lock']:
        card['series_lock'] = ss['series_lock']
    return card


def hints(text: str, limit: int = 3) -> list[dict]:
    """本题相关的风格卡（标签或名字出现在需求文字里）。只是提示，当前原话永远优先。"""
    c = compact(text)
    rows = []
    try:
        cards = load()['cards']
    except Corrupt:
        return []
    for card in cards:
        if card.get('status') != 'active':
            continue
        keys = [t for t in (card.get('tags') or []) + [card['name']] if compact(t)]
        hit = sum(1 for t in keys if compact(t) in c)
        if hit:
            rows.append((hit, card))
    rows.sort(key=lambda x: -x[0])
    out = []
    for _, k in rows[:limit]:
        row = {'id': k['id'], 'name': k['name'], 'when': k.get('when', ''), 'tags': k.get('tags', []),
               'facets': k['facets'], 'model': k.get('model', ''), 'refs': len(k.get('refs', []))}
        for ext_k in ('primary_medium', 'transfer_scope', 'source_residue', 'drift_warnings', 'series_lock'):
            if k.get(ext_k):
                row[ext_k] = k[ext_k]
        if k.get('core_rules'):
            row['core_rules'] = list(k['core_rules'])[:5]
        out.append(row)
    return out
