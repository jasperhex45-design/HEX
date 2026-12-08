"""找素材 → 融进设计：HEX 不联网，只做两件事——
1. research_plan：根据已经弄清的需求，列出“该找什么”（每一类素材为什么要找、搜什么词、要拿走哪类视觉属性），
   宿主按它去搜/回忆，再用 refs 记录；
2. fusion：草稿出来后核对“找来的东西有没有真的融进画面”——
   每个被采用的参考，它的视觉属性有没有落进最终提示词；同一维度（光/色/构图）是不是东拼西凑了好几个来源。
都是按字面的核对，只提醒，不代替审美判断。
"""
from __future__ import annotations

from . import dissect, lessons, taste, uses
from .text import compact

MAX_REFS = 6


def _active_taste_excludes(s: dict) -> list[str]:
    """抽取用户高权重个人避雷项（当轮用户已点名要求的内容自动豁免）。"""
    said = ' '.join(m['text'] for m in (s.get('messages') or []) if m.get('role') == 'user') or str(s.get('brief', ''))
    low_said = compact(said)
    out = []
    try:
        entries = taste.read_data().get('entries') or []
    except taste.Corrupt:
        return []
    for e in entries:
        if e.get('kind') == 'avoid' and taste.effective_status(e) == 'active' and taste.weight(e) >= taste.SHOW_MIN:
            txt = str(e.get('text', '')).strip()
            if txt and compact(txt) not in low_said:
                out.append(txt)
    return out[:10]


def _v(aspects: dict, *keys: str) -> str:
    for k in keys:
        for name, a in aspects.items():
            if name == k or name.startswith(k):
                return str(a.get('value', '')).strip()
    return ''


def research_plan(s: dict, can_search: bool) -> dict:
    a = s['aspects']
    subject, style, use = _v(a, '主体'), _v(a, '风格'), _v(a, '用途')
    facets = []
    up = uses.profile(use, s.get('brief', ''), subject, style) if s.get('loop') else None
    if style or subject:
        facets.append({'facet': '风格范本', 'why': '风格还没落到具体的光、色、构图，需要看别人是怎么做的',
                       'queries': [q for q in (f'{style} {subject} 摄影 / 剧照 / 设计案例'.strip(), f'{style} 光线 色调 构图 分析'.strip()) if q.strip()],
                       'extract': ['光（方向/软硬/冷暖）', '色（主色/强调色/饱和度）', '构图（景别/主体位置/留白）']})
    if subject:
        facets.append({'facet': '主体的真实样子', 'why': f'「{subject}」画得像不像要靠真实结构和材质，不能凭印象',
                       'queries': [f'{subject} 结构 细节 实物', f'{subject} 材质 反光'],
                       'extract': ['关键结构/比例', '材质和表面反光', '容易画错的细节']})
    if use:
        facets.append({'facet': '用途的规格习惯', 'why': f'用在「{use}」有它自己的版面和留白习惯',
                       'queries': [f'{use} 图片 尺寸 构图 留白'] + (up['search'] if up else []),
                       'extract': ['画幅比例', '给文字/裁切留的位置']})
    if s.get('harness') and not s.get('drafts'):
        facets.insert(0, {'facet': '手法对比', 'why': '第一版之前自己找 3–4 张取向不同的参考，用户只要指一张，不用描述',
                          'queries': [q for q in (f'{subject} {style} 电影 剧照 机位'.strip(), f'{subject} 摄影 光线 构图 案例'.strip()) if q.strip()],
                          'extract': ['technique：一句话手法（机位/景别 + 光位 + 动作时刻）', '分三类：场景事实不搬；视觉规则可以借；机位构图这类混合决定只在用户选了才借',
                                      'use：inspiration（借方向）或 execution（照着做）；再记 1–2 张反例（不要的样子）'],
                          'how': '自己挑最贴需求的一张标 main: true，其余标 alt: true；每一条手法都先判断这次适不适用'})
    facets.append({'facet': '模型的写法', 'why': '同一个意思，不同出图工具要用不同写法才稳', 'queries': [],
                   'extract': ['这个模型吃什么长度/语言/权重写法'], 'local': True,
                   'how': '不用搜：HEX 的模型卡（draft.model）已经按这个模型整理过'})
    dis = dissect.dissect_brief(s, exclude=_active_taste_excludes(s))
    use_v = _v(a, '用途')
    cat_v = dis.get('category')
    gap_rows = []
    for g in (lessons.load().get('gaps') or []):
        gc = str(g.get('category') or '')
        if gc in (cat_v, use_v, '') or (gc != '其他' and dissect.classify_category(gc, gc) == cat_v):
            gap_rows.append(g)
    return {
        'facets': facets,
        'budget': f'每类最多 2 条，总共不超过 {MAX_REFS} 条；找不到就如实说，不要凑数',
        'how': ('本地库（local_library_hits）只是可选底库之一，严禁只翻本地旧图敷衍新题材！用你的搜索/浏览能力优先按 pro_search_recipes 联网搜 2–3 张贴合本题的新鲜高水准参考（可混搭 1 张高匹配本地图）下载到本机填进 refs（src 或 local_path 写本地路径），'
                'HEX 会自动拼成 A/B/C/D 视觉参考联系图供用户看图拍板；不要只写“很高级”。'
                if can_search else
                '本会话没有声明 search：优先查看 local_library_hits 中的本地参考，或凭确实知道的作品给参考（found_by=host_knowledge，src 只写作品名）。'),
        'fuse': FUSE_RULES,
        'anti_domains_note': '严禁商业素材图库与 AI 聚合站（shutterstock / pexels / pixabay / unsplash / istock / getty / 58pic / civitai / lexica 等），不要乱找无用商业图！优先搜索 Pinterest、Instagram、X（Twitter）及专业人像/时尚/小众写真站（models.com / dazeddigital.com / anothermag.com / ignant.com / kaltblut-magazine.com / booooooom.com / are.na / behance.net / film-grab.com），主参考长边 ≥800px。',
        'consensus_hint': '多图参考支持两种模式：role_based（默认，一图一责、严防同层冲突）或 consensus（在每条参考写 mode="consensus" 以跨情绪板提炼共识并显式保留差异，不做平均值）；可附 source_residue 列明禁带原图人/物/字。',
        'dissect': dis,
        **({'historical_gaps': [g['note'] for g in gap_rows[-3:]]} if gap_rows else {}),
        **({'judge': uses.JUDGE_RULES + ([f"这类用途（{up['use']}）再看：" + '；'.join(up['judge'])] if up else [])} if s.get('loop') else {}),
    }


FUSE_RULES = [
    '融合不是堆料：每个维度（光、色、构图）只选一个主来源，其他参考只补细节；同一维度混用几个参考，画面会打架。',
    '每个采用的参考，至少有一条 decisions 是 source=ref（写 ref 编号）并落进提示词；没用上的参考标成 rejected 并说明为什么（标 alt: true 的备选参考除外——它们留着给用户换）。',
    '参考的视觉属性要“翻译”成这张图自己的做法（换成这个主体、这个场景），不要整段搬；更不要写“参考某某作品的画面”。',
    '用户这次已经说了的项，参考不能覆盖它。',
]


def fusion_report(s: dict, good: list[dict], final: str, lands) -> tuple[list[dict], list[str]]:
    """good = 通过校验的 decisions；lands(what, final, at) 是 engine 的字面核对函数。"""
    refs = {r['id']: r for r in s['refs']}
    used: dict[str, list[dict]] = {}
    for x in good:
        if x.get('source') == 'ref' and x.get('ref') in refs:
            used.setdefault(x['ref'], []).append(x)
    report, warns = [], []
    for rid, xs in used.items():
        r = refs[rid]
        rows = [{'what': x['what'], 'aspect': x.get('aspect', ''), 'in_prompt': bool(lands(x['what'], final, x.get('at')))} for x in xs]
        report.append({'ref': rid, 'title': r.get('title') or r['src'], 'decisions': rows})
    avail = [r for r in s['refs'] if r.get('takeaways') and r.get('status') not in ('rejected',)]
    if avail and not used:
        warns.append(f'融合：记了 {len(avail)} 条参考，但草稿里没有 source=ref 的决定——找来的东西没融进设计。'
                     f'用上的写 source=ref（带 ref 编号），不用的把参考标成 rejected 并说明原因')
    elif avail:
        idle = [r['id'] for r in avail if r['id'] not in used and r.get('status') != 'adopted' and r.get('alt') is not True]   # box-opt：备选参考（alt）留给用户换，不算闲置
        if idle:
            warns.append(f"融合：参考 {'、'.join(idle)} 没被任何决定用到，也没被否掉——用上，或标成 rejected")
    by_group: dict[str, set] = {}
    for x in good:
        if x.get('source') == 'ref' and x.get('ref'):
            for g in ('光', '色', '构图'):
                if _in_group(x.get('aspect', ''), g):
                    by_group.setdefault(g, set()).add(x['ref'])
    for g, ids in by_group.items():
        if len(ids) > 1:
            warns.append(f"融合：「{g}」这一维度同时用了 {len(ids)} 个参考（{'、'.join(sorted(ids))}）——选一个主来源，其他只补细节，否则画面会打架")
    for row in report:
        miss = [d['what'] for d in row['decisions'] if not d['in_prompt']]
        if miss:
            warns.append(f"融合：参考 {row['ref']} 的决定「{'、'.join(miss)}」在最终提示词里找不到对应原文")
    for r in s['refs']:
        if r.get('status') == 'rejected' or r.get('anti'):
            continue
        for hd in r.get('hybrid_decisions') or []:
            if hd.get('scope') == 'preserve' and isinstance(hd.get('item'), str) and hd['item'].strip():
                if not lands(hd['item'], final, None):
                    warns.append(f"融合：参考 {r['id']} 的混合保留项（preserve）「{hd['item']}」未在最终提示词里体现")
    return report, warns


def _in_group(aspect: str, g: str) -> bool:
    from . import engine
    return g in engine.aesthetic_groups(aspect)
