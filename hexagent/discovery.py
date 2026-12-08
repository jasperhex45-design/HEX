"""主动发现与探索自学引擎（dev23）：让 HEX 不再只复读历史口味与风格库。

与 taste.json / styles.json / lessons.json 严格隔离，独立存放在 HEX_HOME/discovery.json：
1. 候选灵感池（cards）：存放 HEX 主动猎图、跨界研究或模型玩法拆解出的“视觉招式”，
   默认处于 candidate 状态，在 A/B 双稿的 B 稿（探索配额）中试探验证；用户选 B 或明确认可后转正，
   绝不越权自动污染用户的 taste.json 或 aesthetic.json。
2. 盲区自检（audit_blindspots）：基于全库真实文件计数分析品类失衡、lessons.gaps 缺口、
   灵感池空白与近期会话集中度，主动生成下一次外部猎图与自学任务（hunt_missions）。
3. 探索配额建议（exploration_brief）：每次出图给出「A 稳妥 + B 探索」的具体跨界招式或候选灵感卡，
   并动态对照用户 taste.json 的全部 avoid 红线过滤（taste 损坏时安全停推并披露原因）。
4. 隐式假设提炼（synthesize_hypotheses）：严格跳过 memory_scope.session_only=true 会话，
   按核心命题去重与独立会话计数，从选稿、反复改稿与胜出探索招式中提炼待求证假设。

本模块零网络/子进程导入，只做本地读写与推理分析，所有写操作均受 store.lock() 保护。
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from . import dissect, lessons, store, taste
from .refs import instruction_like
from .text import compact, dice, private_hits

FORMAT = 'hexagent.discovery.v1'
MAX_CARDS = 200
MAX_HYPOTHESES = 60
MAX_TAG_LEN = 20
CARD_STATUSES = ('candidate', 'trial', 'promoted', 'dismissed')
HYP_STATUSES = ('open', 'confirmed', 'dismissed')
CATEGORIES = ('poster', 'film', 'graphic_art', 'product', 'automotive', 'any')

_VAGUE_MECHANISM_RX = re.compile(r'^(?:很高级|好看|有质感|氛围感|大片感|不错|精致|唯美)[。！!.\s]*$')
_AVOID_SPLIT_RX = re.compile(r'[，,。.;；!！?？、/\s()（）「」『』""\'\']+|以及|或者|还有|与|和')
_AVOID_PREFIX_RX = re.compile(r'^(?:严禁|禁止|不要|别用|别放|别加|别出现|拒绝|切忌|避免|不含|不能有|不允许出现|不允许)')
_AVOID_GENERIC = frozenset({'画面', '风格', '效果', '感觉', '整体', '背景', '人物', '题材', '任何', '明确', '点名', '否则', '绝对', '出现'})

# 当灵感池尚无对应品类的候选卡时，按品类给出跨界探索种子（均只提供“视角/光影/构成机制”，绝不固化题材）
_CROSS_DOMAIN_SEEDS: dict[str, list[dict]] = {
    'poster': [
        {
            'title': '建筑摄影硬光斜切借作海报版面骨架',
            'source_domain': 'architecture_photography',
            'mechanism': '用实体建筑投影的 30–45° 强斜线自然分割明暗两区，让文字顺着受光墙面或阴影边界排布，取代人工色块贴字',
            'why_new': '跳出常规居中/网格平面海报，让物理光线本身承担排版网格',
            'tags': ['海报', '硬光', '斜切', '排版'],
        },
        {
            'title': '瑞士展览招贴的极端字号比例与负空间张力',
            'source_domain': 'swiss_exhibition',
            'mechanism': '主视觉缩至画面一角形成强密度锚点，超大无衬线标题与极细信息行形成 8:1 字号落差，保留 ≥55% 纯净呼吸面',
            'why_new': '用极端比例差与失衡留白制造高级张力，打破四平八稳',
            'tags': ['海报', '留白', '字号落差', '极简'],
        },
    ],
    'film': [
        {
            'title': '舞台侧逆光与前景实体框景（Frame within Frame）',
            'source_domain': 'stage_and_architecture',
            'mechanism': '机位退至门框/廊柱/车窗后方借前景暗轮廓裁切画面 1/3，主体置于偏置三分位受单侧强动机光勾边，形成窥视纵深感',
            'why_new': '打破平坦正面中景人像，用真实物理遮挡建立空间层次与叙事张力',
            'tags': ['人像', '电影', '框景', '纵深'],
        },
        {
            'title': '长焦微距与自然透射光斑（Gobo / Caustics）',
            'source_domain': 'macro_optics',
            'mechanism': '85–135mm 中长焦贴近局部肢体或表情，利用树叶/百叶窗/水面折射的自然物理光斑落在肩颈或背景上，保留空气透明感',
            'why_new': '用微观光影细节与局部裁切替代全景交代，带来更主观的作者视角',
            'tags': ['人像', '光斑', '长焦', '明媚'],
        },
    ],
    'product': [
        {
            'title': '雕塑展台式低角度硬光与长投影构成',
            'source_domain': 'sculpture_museum',
            'mechanism': '低机位仰拍配合单点硬聚光，让产品本体与拉长 2 倍以上的几何投影共同组成画面构图，材质反光只留一条窄高光带',
            'why_new': '跳出电商白底/柔光箱棚拍惯性，赋予静物雕塑级的体量感与秩序',
            'tags': ['产品', '硬光', '长投影', '雕塑感'],
        },
        {
            'title': '生活化微乱现场与自然窗光切入',
            'source_domain': 'editorial_still_life',
            'mechanism': '放弃无菌影棚，把产品放进带真实使用痕迹的桌面/窗台一角，靠斜射自然日光与轻微景深虚化建立可信的 editorial 质感',
            'why_new': '用真实生活温度与克制不完美打破塑料商业棚拍味',
            'tags': ['产品', '自然光', '静物', '真实感'],
        },
    ],
    'automotive': [
        {
            'title': '平面构成俯拍与地面标线几何对话',
            'source_domain': 'graphic_composition',
            'mechanism': '60–90° 高俯视机位把车身压成色块符号，与地面球场线/停车格/斑马线或长阴影形成强几何交错',
            'why_new': '跳出常规车头 45° 展厅视角，用平面图形节奏重新解构车身形态',
            'tags': ['汽车', '俯拍', '几何', '构成'],
        },
        {
            'title': '慢门动态拖影与车灯色带极简抽象',
            'source_domain': 'motion_photography',
            'mechanism': '低机位贴地追焦，1/15–1/30s 慢门把背景拉成纯粹横向色流，车身局部保持锐利，仅保留车灯与漆面两条连贯高光带',
            'why_new': '用纯粹速度感与极简线条替代静态摆拍',
            'tags': ['汽车', '慢门', '动态', '速度'],
        },
    ],
    'graphic_art': [
        {
            'title': '版画套色错位与有限双色墨阶',
            'source_domain': 'printmaking_risograph',
            'mechanism': '限制全画仅用 2 种高辨识专色加纸张底色，利用 1–2mm 轻微套印错位与网点叠印产生手作版画的呼吸与张力',
            'why_new': '用克制的物理印刷限制激发更强的图形辨识度，告别满屏塑料渐变',
            'tags': ['插画', '平面', '双色', '版画'],
        },
        {
            'title': '东方留白构图融合超现实单点比例反转',
            'source_domain': 'surreal_editorial',
            'mechanism': '整体保留古典克制的单色调与大片留白，只在视觉焦点处引入一处反常识的尺度对比或几何错视，制造一眼记住的记忆点',
            'why_new': '在优雅秩序里植入一个意外支点，让画面既有诗意又有当代锋芒',
            'tags': ['插画', '留白', '超现实', '尺度'],
        },
    ],
}

_HUNT_RECIPES: dict[str, dict] = {
    'product': {
        'focus': '静物/产品实拍与 Editorial 商业摄影（避开电商白底棚拍）',
        'queries': [
            'editorial still life photography hard shadow minimalism',
            'luxury object photography natural window light magazine',
        ],
        'extract': '拆解材质高光收口、实体投影几何、道具克制比例与非对称留白',
    },
    'film': {
        'focus': '实拍电影剧照、独立摄影师人像与自然光叙事（避开 AI 写真模板）',
        'queries': [
            'independent portrait photography natural sunlight framing',
            'cinematography still frame within frame motivated lighting',
        ],
        'extract': '拆解动机光源与实体遮挡、非居中人物动势、景别焦段与暗部通透度',
    },
    'poster': {
        'focus': '国际获奖展览海报、瑞士平面设计与当代字体空间实验',
        'queries': [
            'swiss typographic exhibition poster layout award',
            'contemporary graphic design poster experimental typography',
        ],
        'extract': '拆解字号极端层级、文字与物理空间的融合关系、网格破格点',
    },
    'automotive': {
        'focus': '实拍汽车杂志大片、人车时装叙事与极简空间车摄',
        'queries': [
            'automotive editorial photography minimalist architecture sunlight',
            'classic car panning shot magazine photography',
        ],
        'extract': '拆解机位高度、车身连续宽反射、环境几何与人车互动张力',
    },
    'graphic_art': {
        'focus': '当代版画、Editorial 概念插画与东方现代视觉艺术',
        'queries': [
            'editorial conceptual illustration limited color palette risograph',
            'contemporary graphic art minimalist surreal composition',
        ],
        'extract': '拆解有限色阶控制、图形负空间反转与手作肌理层次',
    },
}


def path() -> Path:
    return store.home() / 'discovery.json'


def _empty() -> dict:
    return {'format': FORMAT, 'cards': [], 'hypotheses': []}


def _seed_id(title: str) -> str:
    return 'seed-' + hashlib.sha1(title.encode('utf-8')).hexdigest()[:6]


def _find_seed(cid: str) -> tuple[str, dict] | None:
    for cat, seeds in _CROSS_DOMAIN_SEEDS.items():
        for sd in seeds:
            if _seed_id(sd['title']) == cid:
                return cat, sd
    return None


def _card_record_valid(c) -> bool:
    if not isinstance(c, dict):
        return False
    for k in ('id', 'title', 'mechanism', 'status'):
        if not isinstance(c.get(k), str) or not c[k].strip():
            return False
    if c['status'] not in CARD_STATUSES:
        return False
    cat = c.get('category', 'any')
    if not isinstance(cat, str) or cat not in CATEGORIES:
        return False
    for k in ('trials', 'wins'):
        v = c.get(k, 0)
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            return False
    if 'tags' in c and (not isinstance(c['tags'], list) or not all(isinstance(t, str) for t in c['tags'])):
        return False
    return True


def _hyp_record_valid(h) -> bool:
    if not isinstance(h, dict):
        return False
    for k in ('id', 'text', 'status'):
        if not isinstance(h.get(k), str) or not h[k].strip():
            return False
    if h['status'] not in HYP_STATUSES:
        return False
    return True


def load() -> dict:
    p = path()
    if not p.exists():
        return _empty()
    try:
        d = store.read_json(p, None)
    except Exception:  # noqa: BLE001
        return {**_empty(), '_corrupt': True}
    if not isinstance(d, dict) or d.get('format') != FORMAT:
        return {**_empty(), '_corrupt': True}
    cards = d.get('cards')
    hyps = d.get('hypotheses')
    if not isinstance(cards, list) or not isinstance(hyps, list):
        return {**_empty(), '_corrupt': True}
    seen_cids: set[str] = set()
    for c in cards:
        if not _card_record_valid(c) or c['id'] in seen_cids:
            return {**_empty(), '_corrupt': True}
        seen_cids.add(c['id'])
    seen_hids: set[str] = set()
    for h in hyps:
        if not _hyp_record_valid(h) or h['id'] in seen_hids:
            return {**_empty(), '_corrupt': True}
        seen_hids.add(h['id'])
    return d


def save(d: dict) -> bool:
    if d.get('_corrupt'):
        return False
    clean = {k: v for k, v in d.items() if k != '_corrupt'}
    store.write_json(path(), clean)
    return True


def _card_id(category: str, title: str, mechanism: str) -> str:
    raw = f'{category}|{compact(title)}|{compact(mechanism)[:40]}'.encode('utf-8')
    return 'x-' + hashlib.sha1(raw).hexdigest()[:6]


def _hyp_id(core: str) -> str:
    return 'h-' + hashlib.sha1(compact(core).encode('utf-8')).hexdigest()[:6]


def _active_avoids() -> tuple[list[str], str | None]:
    """返回 (活跃避雷项列表, 错误信息)。taste 损坏时不静默放行，返回错误以便停止探索推荐。"""
    try:
        entries = taste.read_data().get('entries') or []
    except taste.Corrupt as exc:
        return [], str(exc)
    out = []
    for e in entries:
        if e.get('kind') == 'avoid' and taste.effective_status(e) == 'active' and taste.weight(e) >= taste.SHOW_MIN:
            txt = str(e.get('text') or '').strip()
            if txt:
                out.append(txt)
    return out, None


def _extract_avoid_terms(avoid_text: str) -> list[str]:
    """从任意用户 avoid 条目中动态抽取核心禁用短语，不再局限于硬编码清单。"""
    terms: list[str] = []
    for seg in _AVOID_SPLIT_RX.split(avoid_text):
        s = _AVOID_PREFIX_RX.sub('', seg.strip()).strip()
        if not s:
            continue
        # 若子句仍较长，尝试切出「不要/严禁/禁止」后面的核心词
        for m in re.finditer(r'(?:严禁|禁止|不要|别用|拒绝)([^，,。.;；、\s]{2,10})', seg):
            sub = m.group(1).strip()
            if len(sub) >= 2 and sub not in _AVOID_GENERIC:
                terms.append(sub)
        if 2 <= len(s) <= 12 and s not in _AVOID_GENERIC:
            terms.append(s)
        elif len(s) > 12:
            # 对长短语按常见名词边界切 2–4 字核心片段（保留前 2 个最具辨识度片段）
            for sub in re.findall(r'[\u4e00-\u9fff]{2,6}|[a-zA-Z]{3,16}', s)[:4]:
                if sub not in _AVOID_GENERIC:
                    terms.append(sub)
    return list(dict.fromkeys(terms))


def _hits_avoid(text: str, avoids: list[str]) -> bool:
    """动态检查候选探索招式是否踩中用户任意一条 avoid 红线（支持整词命中与复合词双半段同现）。"""
    c = compact(text)
    if not c or not avoids:
        return False
    for av in avoids:
        for term in _extract_avoid_terms(av):
            ct = compact(term)
            if len(ct) >= 2 and ct in c:
                return True
            if len(ct) >= 4:
                mid = len(ct) // 2
                left, right = ct[:mid], ct[mid:]
                if len(left) >= 2 and len(right) >= 2 and left in c and right in c:
                    return True
    return False


def validate_card(item) -> list[str]:
    if not isinstance(item, dict):
        return ['灵感卡必须是 JSON 对象：{title, category, mechanism, source_domain?, source?, why_new?, tags?}']
    errs = []
    title = str(item.get('title') or '').strip()
    mech = str(item.get('mechanism') or '').strip()
    cat = str(item.get('category') or 'any').strip() or 'any'
    if not 2 <= len(title) <= 40:
        errs.append('title：2–40 字，概括这项视觉招式或发现')
    if len(mech) < 8 or _VAGUE_MECHANISM_RX.match(mech):
        errs.append('mechanism：至少 8 字，写清可执行的视觉规律（光位/色板/机位/构成/写法），不要只写“很高级”')
    if cat not in CATEGORIES:
        errs.append(f"category 必须是 {'/'.join(CATEGORIES)}")
    tags = item.get('tags', [])
    if tags is not None:
        if not isinstance(tags, list) or len(tags) > 8 or not all(isinstance(t, str) for t in tags):
            errs.append('tags 应为最多 8 个短字符串的列表')
        else:
            for t in tags:
                ts = t.strip()
                if not ts:
                    continue
                if len(ts) > MAX_TAG_LEN:
                    errs.append(f'tags 每项不超过 {MAX_TAG_LEN} 字')
                    break
                if (hits := private_hits(ts)):
                    errs.append(f"tags 含敏感信息（{'、'.join(hits)}），灵感池不收")
                    break
                if (ins := instruction_like(ts)):
                    errs.append(f"tags 含疑似指令内容（「{ins}」），灵感池只存客观视觉规律")
                    break
    for field in ('title', 'mechanism', 'source', 'source_domain', 'why_new'):
        val = str(item.get(field) or '')
        if not val:
            continue
        if (hits := private_hits(val)):
            errs.append(f"{field} 含敏感信息（{'、'.join(hits)}），灵感池不收")
        if (ins := instruction_like(val)):
            errs.append(f"{field} 含疑似指令内容（「{ins}」），灵感池只存客观视觉规律")
    return errs


def _materialize_seed(d: dict, cid: str) -> dict | None:
    """首次对内置 seed-* 种子做 trial/promote/dismiss 时，将其正式登记入灵感池。"""
    hit = _find_seed(cid)
    if not hit:
        return None
    cat, sd = hit
    now = store.now()
    card = {
        'id': cid,
        'title': sd['title'],
        'category': cat,
        'source_domain': sd.get('source_domain', 'cross_domain_seed'),
        'source': 'hex_cross_domain_seed',
        'mechanism': sd['mechanism'],
        'why_new': sd.get('why_new', ''),
        'tags': list(sd.get('tags') or []),
        'status': 'candidate',
        'trials': 0,
        'wins': 0,
        'created': now,
        'updated': now,
    }
    d['cards'].append(card)
    return card


def add_card(item: dict) -> dict:
    """写入一条主动发现的候选灵感卡（带锁、按品类与机制去重，容量满且全为 promoted 时明确拒收）。"""
    errs = validate_card(item)
    if errs:
        return {'ok': False, 'errors': errs}
    with store.lock():
        d = load()
        if d.get('_corrupt'):
            return {'ok': False, 'errors': ['discovery.json 格式损坏，已暂停写入以防覆盖']}
        title = str(item['title']).strip()
        mech = str(item['mechanism']).strip()
        cat = str(item.get('category') or 'any').strip() or 'any'
        tags = [t.strip() for t in (item.get('tags') or []) if isinstance(t, str) and t.strip()][:8]
        now = store.now()
        for c in d['cards']:
            if c.get('status') == 'dismissed':
                continue
            same_cat = c.get('category') == cat
            same_title_and_cat = same_cat and compact(c.get('title', '')) == compact(title)
            same_mech = same_cat and dice(c.get('mechanism', ''), mech) >= 0.65
            if same_title_and_cat or same_mech:
                c['updated'] = now
                c['tags'] = list(dict.fromkeys((c.get('tags') or []) + tags))[:8]
                if item.get('source') and not c.get('source'):
                    c['source'] = str(item['source']).strip()[:120]
                if item.get('why_new') and not c.get('why_new'):
                    c['why_new'] = str(item['why_new']).strip()[:140]
                save(d)
                return {'ok': True, 'action': 'merged', 'card': c}

        if len(d['cards']) >= MAX_CARDS:
            evictable = [i for i, x in enumerate(d['cards']) if x.get('status') != 'promoted']
            if not evictable:
                return {'ok': False, 'errors': [f'灵感池已达上限 {MAX_CARDS} 条且均为已转正卡片，请先清理旧卡再添加']}
            evictable.sort(key=lambda idx: (
                d['cards'][idx].get('status') != 'dismissed',
                d['cards'][idx].get('wins', 0),
                d['cards'][idx].get('updated', ''),
            ))
            del d['cards'][evictable[0]]

        cid = _card_id(cat, title, mech)
        existing_ids = {c.get('id') for c in d['cards']}
        n = 1
        base = cid
        while cid in existing_ids:
            n += 1
            cid = f'{base}-{n}'
        card = {
            'id': cid,
            'title': title,
            'category': cat,
            'source_domain': str(item.get('source_domain') or 'web_discovery').strip()[:40],
            'source': str(item.get('source') or '').strip()[:120],
            'mechanism': mech[:260],
            'why_new': str(item.get('why_new') or '').strip()[:140],
            'tags': tags,
            'status': 'candidate',
            'trials': 0,
            'wins': 0,
            'created': now,
            'updated': now,
        }
        d['cards'].append(card)
        save(d)
        return {'ok': True, 'action': 'added', 'card': card}


def record_trial(cid: str, won: bool = False, note: str = '') -> dict:
    """记录某张灵感卡（含内置 seed-* 种子）在 B 稿探索中试探过；若用户选了 B（won=True），自动升为 promoted。"""
    if not isinstance(won, bool):
        return {'ok': False, 'errors': ['won 必须是布尔值 true 或 false']}
    with store.lock():
        d = load()
        if d.get('_corrupt'):
            return {'ok': False, 'errors': ['discovery.json 格式损坏']}
        c = next((x for x in d['cards'] if x.get('id') == cid), None)
        if not c and cid.startswith('seed-'):
            c = _materialize_seed(d, cid)
        if not c:
            return {'ok': False, 'errors': [f'没有灵感卡 {cid}']}
        c['trials'] = int(c.get('trials') or 0) + 1
        if won:
            c['wins'] = int(c.get('wins') or 0) + 1
            c['status'] = 'promoted'
        elif c.get('status') == 'candidate':
            c['status'] = 'trial'
        if note:
            c['last_note'] = str(note).strip()[:120]
        c['updated'] = store.now()
        save(d)
        return {'ok': True, 'card': c}


def promote(cid: str, note: str = '') -> dict:
    """将灵感卡标为已认可（promoted），或将隐式假设标为 confirmed。"""
    with store.lock():
        d = load()
        if d.get('_corrupt'):
            return {'ok': False, 'errors': ['discovery.json 格式损坏']}
        if cid.startswith('h-'):
            h = next((x for x in d['hypotheses'] if x.get('id') == cid), None)
            if not h:
                return {'ok': False, 'errors': [f'没有假设 {cid}']}
            h['status'] = 'confirmed'
            h['updated'] = store.now()
            save(d)
            return {'ok': True, 'hypothesis': h}
        c = next((x for x in d['cards'] if x.get('id') == cid), None)
        if not c and cid.startswith('seed-'):
            c = _materialize_seed(d, cid)
        if not c:
            return {'ok': False, 'errors': [f'没有灵感卡 {cid}']}
        c['status'] = 'promoted'
        c['wins'] = int(c.get('wins') or 0) + 1
        if note:
            c['last_note'] = str(note).strip()[:120]
        c['updated'] = store.now()
        save(d)
        return {'ok': True, 'card': c}


def dismiss(cid: str, reason: str = '') -> dict:
    """标记某条灵感卡或假设为不需要，后续不再推荐。"""
    with store.lock():
        d = load()
        if d.get('_corrupt'):
            return {'ok': False, 'errors': ['discovery.json 格式损坏']}
        if cid.startswith('h-'):
            h = next((x for x in d['hypotheses'] if x.get('id') == cid), None)
            if not h:
                return {'ok': False, 'errors': [f'没有假设 {cid}']}
            h['status'] = 'dismissed'
            if reason:
                h['reason'] = str(reason).strip()[:100]
            h['updated'] = store.now()
            save(d)
            return {'ok': True, 'hypothesis': h}
        c = next((x for x in d['cards'] if x.get('id') == cid), None)
        if not c and cid.startswith('seed-'):
            c = _materialize_seed(d, cid)
        if not c:
            return {'ok': False, 'errors': [f'没有灵感卡 {cid}']}
        c['status'] = 'dismissed'
        if reason:
            c['dismiss_reason'] = str(reason).strip()[:100]
        c['updated'] = store.now()
        save(d)
        return {'ok': True, 'card': c}


def _recent_sessions(limit: int = 30) -> list[dict]:
    sdir = store.home() / 'sessions'
    if not sdir.is_dir():
        return []
    files = sorted(sdir.glob('*.json'), key=lambda p: p.name, reverse=True)[:limit]
    out = []
    for f in files:
        s = store.read_json(f, None)
        if isinstance(s, dict):
            out.append(s)
    return out


def _full_library_counts(cats: list[str]) -> dict[str, int]:
    """统计本地参考库全量真实文件数（不受 scan_library 30 条返回上限截断）。"""
    counts = {c: 0 for c in cats}
    for p in dissect._collect_library_files():
        parts = [x.lower() for x in p.parts]
        matched = next((c for c in cats if c.lower() in parts), None)
        if matched:
            counts[matched] += 1
    return counts


def audit_blindspots() -> dict:
    """盲区自检：基于全库真实计数分析品类失衡、未补齐缺口、灵感池覆盖率与会话集中度。"""
    pack = dissect.load_aesthetic()
    cats = list((pack.get('categories') or {}).keys())
    lib_counts = _full_library_counts(cats)
    total_lib = sum(lib_counts.values())

    d = load()
    live_cards = [c for c in d['cards'] if c.get('status') in ('candidate', 'trial', 'promoted')]
    card_counts = {c: sum(1 for x in live_cards if x.get('category') == c) for c in cats}

    ls = lessons.load()
    gaps = ls.get('gaps') or []

    # 统计近期会话品类分布（跳过 session_only 会话），检测信息茧房集中度
    recent = [s for s in _recent_sessions(limit=25) if not (s.get('memory_scope') or {}).get('session_only')]
    sess_cats: dict[str, int] = {}
    for s in recent:
        brief = str(s.get('brief') or '')
        use_v = str(((s.get('aspects') or {}).get('用途') or {}).get('value') or '')
        cat = dissect.classify_category(brief, use_v)
        sess_cats[cat] = sess_cats.get(cat, 0) + 1

    blindspots: list[dict] = []
    missions: list[dict] = []

    # 1. 优先把 lessons.gaps 里的真实缺口转为猎图任务
    for g in gaps[-5:]:
        cat = str(g.get('category') or 'film')
        note = str(g.get('note') or '').strip()
        qs = list(g.get('queries') or [])
        if not qs and cat in _HUNT_RECIPES:
            qs = list(_HUNT_RECIPES[cat]['queries'])
        blindspots.append({'type': 'recorded_gap', 'category': cat, 'detail': note, 'hits': g.get('n', 1)})
        missions.append({
            'priority': 'high',
            'category': cat,
            'why': f'历史任务暴露的真实缺口：{note}',
            'queries': qs[:2],
            'extract': _HUNT_RECIPES.get(cat, {}).get('extract', '拆解光位、色板、机位与构成规律'),
        })

    # 2. 检测参考库薄弱品类（<15 张或占比 <5%）与灵感池空白品类
    for c in cats:
        cnt = lib_counts.get(c, 0)
        ccnt = card_counts.get(c, 0)
        if cnt < 15 or (total_lib >= 40 and cnt / max(total_lib, 1) < 0.05):
            blindspots.append({
                'type': 'thin_library',
                'category': c,
                'detail': f'本地参考库仅 {cnt} 张（占全库 {round(cnt * 100 / max(total_lib, 1), 1)}%），容易反复撞图',
            })
            rec = _HUNT_RECIPES.get(c, {})
            missions.append({
                'priority': 'high',
                'category': c,
                'why': f'{c} 参考库偏薄（仅 {cnt} 张），需要主动搜集优质实拍/设计并拆解新招式',
                'queries': list(rec.get('queries') or [f'{c} editorial photography lighting composition']),
                'extract': rec.get('extract', '拆解光位、色板、机位与构成规律'),
            })
        elif ccnt == 0:
            blindspots.append({
                'type': 'empty_discovery_pool',
                'category': c,
                'detail': f'{c} 灵感池尚无主动发现的跨界候选卡，B 稿探索目前只能靠内置种子',
            })
            rec = _HUNT_RECIPES.get(c, {})
            missions.append({
                'priority': 'medium',
                'category': c,
                'why': f'为 {c} 补充主动发现的跨界新招式，避免只复用历史风格库',
                'queries': list(rec.get('queries') or [f'{c} contemporary visual art lighting']),
                'extract': rec.get('extract', '拆解光位、色板、机位与构成规律'),
            })

    # 3. 检测近期会话单一品类高度集中（≥4 次且占比 ≥70%），提醒跨界破圈
    total_sess = sum(sess_cats.values())
    if total_sess >= 4:
        top_cat, top_n = max(sess_cats.items(), key=lambda kv: kv[1])
        if top_n / total_sess >= 0.7:
            blindspots.append({
                'type': 'session_concentration',
                'category': top_cat,
                'detail': f'近 {total_sess} 次会话中有 {top_n} 次集中在 {top_cat}，存在风格惯性收窄风险',
            })
            rec = _HUNT_RECIPES.get(top_cat, {})
            missions.append({
                'priority': 'medium',
                'category': top_cat,
                'why': f'近期高频集中在 {top_cat}（{top_n}/{total_sess}），主动引入跨领域视觉手法破除审美疲劳',
                'queries': list(rec.get('queries') or [f'{top_cat} cross disciplinary visual direction']),
                'extract': rec.get('extract', '拆解跨界光位、色板、机位与构成规律'),
            })

    return {
        'ok': True,
        'library_counts': lib_counts,
        'discovery_card_counts': card_counts,
        'recent_session_categories': sess_cats,
        'recorded_gaps': len(gaps),
        'blindspots': blindspots,
        'hunt_missions': missions[:6],
    }


def synthesize_hypotheses(limit: int = 5) -> dict:
    """从近期非 session_only 会话的隐式选择与改稿轨迹中提炼候选审美假设（按核心命题去重、独立会话计数）。"""
    with store.lock():
        d = load()
        if d.get('_corrupt'):
            return {'ok': False, 'errors': ['discovery.json 格式损坏']}

        candidates: list[dict] = []

        # 1. 从 taste.json 里被屏蔽的 inferred（仅选过未确认）条目里提取待求证假设
        try:
            t_entries = taste.load().get('entries') or []
        except taste.Corrupt:
            t_entries = []
        for e in t_entries:
            if taste.effective_status(e) == 'inferred':
                txt = str(e.get('text') or '').strip()
                sids = list(dict.fromkeys(str(v.get('session') or '') for v in (e.get('evidence') or []) if v.get('session')))
                if txt:
                    candidates.append({
                        'core': f'inferred:{txt}',
                        'text': f'你在过往选方向时倾向「{txt}」，是否升为你的通用偏好？',
                        'signal': 'inferred_taste',
                        'sessions': sids[-5:],
                        'confidence': round(min(0.9, 0.4 + 0.15 * len(sids)), 2),
                    })

        # 2. 从近期会话里统计反复改稿模式与真实选稿（selections），严格跳过 session_only=true
        recent = [s for s in _recent_sessions(limit=25) if not (s.get('memory_scope') or {}).get('session_only')]
        rev_buckets: dict[str, list[str]] = {}
        sel_buckets: dict[str, list[str]] = {}
        for s in recent:
            sid = str(s.get('id') or '')
            for rev in (s.get('revisions') or []):
                if not isinstance(rev, dict):
                    continue
                for prob in (rev.get('problems') or []):
                    ptxt = str(prob).strip()
                    if len(ptxt) < 4:
                        continue
                    matched = next((k for k in rev_buckets if dice(k, ptxt) >= 0.55), None)
                    key = matched or ptxt[:48]
                    rev_buckets.setdefault(key, [])
                    if sid and sid not in rev_buckets[key]:
                        rev_buckets[key].append(sid)
            for sel in (s.get('selections') or []):
                if not isinstance(sel, dict):
                    continue
                name = str(sel.get('name') or sel.get('title') or '').strip()
                if len(name) >= 3:
                    matched = next((k for k in sel_buckets if dice(k, name) >= 0.6), None)
                    key = matched or name[:36]
                    sel_buckets.setdefault(key, [])
                    if sid and sid not in sel_buckets[key]:
                        sel_buckets[key].append(sid)

        for prob_text, sids in rev_buckets.items():
            if len(sids) >= 2:
                candidates.append({
                    'core': f'revision:{prob_text}',
                    'text': f'近期 {len(sids)} 个会话都因「{prob_text}」返工（宿主诊断），建议核实后沉淀为前置避坑项',
                    'signal': 'recurring_revision',
                    'sessions': sids[-5:],
                    'confidence': round(min(0.95, 0.5 + 0.15 * len(sids)), 2),
                })

        for sel_name, sids in sel_buckets.items():
            if len(sids) >= 2:
                candidates.append({
                    'core': f'selection:{sel_name}',
                    'text': f'你在近期 {len(sids)} 个会话里连续选中了「{sel_name}」取向，是否整理为常驻偏好？',
                    'signal': 'recurring_selection',
                    'sessions': sids[-5:],
                    'confidence': round(min(0.9, 0.45 + 0.15 * len(sids)), 2),
                })

        # 3. 统计灵感池中在 B 稿胜出的招式，提议升格为常驻技法
        for c in d['cards']:
            if c.get('status') == 'promoted' and int(c.get('wins') or 0) >= 1:
                candidates.append({
                    'core': f'win:{c["id"]}',
                    'text': f'探索招式「{c["title"]}」在 B 稿中已被你认可（胜出 {c["wins"]} 次），可正式纳入你的常驻审美技法',
                    'signal': 'exploration_win',
                    'sessions': [],
                    'confidence': round(min(0.95, 0.65 + 0.1 * int(c.get('wins') or 1)), 2),
                })

        now = store.now()
        added = 0
        for cand in candidates:
            hid = _hyp_id(cand['core'])
            old = next((x for x in d['hypotheses'] if x.get('id') == hid or (x.get('core') and x.get('core') == cand['core'])), None)
            if old:
                if old.get('status') == 'open':
                    old['confidence'] = max(float(old.get('confidence') or 0), cand['confidence'])
                    old['sessions'] = list(dict.fromkeys((old.get('sessions') or []) + cand['sessions']))[-5:]
                    old['updated'] = now
                continue
            d['hypotheses'].append({
                'id': hid,
                'core': cand['core'][:80],
                'text': cand['text'][:160],
                'signal': cand['signal'],
                'sessions': cand['sessions'],
                'confidence': cand['confidence'],
                'status': 'open',
                'created': now,
                'updated': now,
            })
            added += 1

        if len(d['hypotheses']) > MAX_HYPOTHESES:
            d['hypotheses'] = d['hypotheses'][-MAX_HYPOTHESES:]
        save(d)
        open_hyps = [h for h in d['hypotheses'] if h.get('status') == 'open']
        open_hyps.sort(key=lambda x: (-float(x.get('confidence') or 0), x.get('updated', '')))
        return {'ok': True, 'added': added, 'open': open_hyps[:limit]}


def exploration_brief(brief: str = '', category: str = '', query: str = '', limit: int = 2) -> dict:
    """为当前任务生成「A 稳妥 + B 探索」的探索配额指引与具体候选招式（动态过滤 avoid 红线）。"""
    cat = (category or '').strip()
    if not cat or cat not in CATEGORIES:
        cat = dissect.classify_category(f'{brief} {query}'.strip(), '')
    avoids, avoid_err = _active_avoids()
    if avoid_err:
        return {
            'category': cat,
            'ab_quota': '当前无法读取口味避雷红线，已暂停自动探索推荐，请先修复 taste.json',
            'avoid_unavailable': avoid_err,
            'candidates': [],
        }

    d = load()
    q_c = compact(f'{brief} {query}')

    # 优先挑灵感池里的 candidate / trial 卡片（尚未转正，正好放到 B 稿试探）
    scored: list[tuple[float, dict]] = []
    dismissed_ids = {c.get('id') for c in d['cards'] if c.get('status') == 'dismissed'}
    for c in d['cards']:
        if c.get('status') not in ('candidate', 'trial'):
            continue
        if _hits_avoid(f"{c.get('title', '')} {c.get('mechanism', '')}", avoids):
            continue
        score = 0.0
        if c.get('category') == cat:
            score += 2.0
        elif c.get('category') == 'any':
            score += 1.0
        else:
            score += 0.5
        if q_c and any(compact(t) and compact(t) in q_c for t in (c.get('tags') or [])):
            score += 0.8
        score += 0.4 if int(c.get('trials') or 0) == 0 else 0.1
        scored.append((score, {
            'id': c['id'],
            'title': c['title'],
            'source_domain': c.get('source_domain', ''),
            'mechanism': c['mechanism'],
            'why_new': c.get('why_new', ''),
            'origin': 'discovery_pool',
        }))
    scored.sort(key=lambda x: -x[0])
    picks = [row for _, row in scored[:limit]]

    # 灵感池不够时，用跨领域内置种子补位（同样过 avoid 与 dismissed 过滤）
    if len(picks) < limit:
        seeds = _CROSS_DOMAIN_SEEDS.get(cat) or _CROSS_DOMAIN_SEEDS['film']
        for sd in seeds:
            sid = _seed_id(sd['title'])
            if sid in dismissed_ids:
                continue
            if _hits_avoid(f"{sd['title']} {sd['mechanism']}", avoids):
                continue
            if any(compact(p['title']) == compact(sd['title']) for p in picks):
                continue
            picks.append({
                'id': sid,
                'title': sd['title'],
                'source_domain': sd['source_domain'],
                'mechanism': sd['mechanism'],
                'why_new': sd['why_new'],
                'origin': 'cross_domain_seed',
            })
            if len(picks) >= limit:
                break

    return {
        'category': cat,
        'ab_quota': 'A 稿按稳妥与历史偏好执行；B 稿留 20%–30% 探索配额，跳出历史套路试探下方新招式（严守避雷红线），用户选 B 即用 discover_trial(won=true) 转正',
        'candidates': picks,
    }


def inbox(include_all: bool = False) -> dict:
    """只读查看整个主动发现收件箱：候选灵感卡 + 待求证假设 + 盲区自检摘要。"""
    d = load()
    cards = d['cards'] if include_all else [c for c in d['cards'] if c.get('status') in ('candidate', 'trial', 'promoted')]
    hyps = d['hypotheses'] if include_all else [h for h in d['hypotheses'] if h.get('status') == 'open']
    bs = audit_blindspots()
    return {
        'ok': True,
        'cards': cards,
        'hypotheses': hyps,
        'blindspots_summary': {
            'library_counts': bs['library_counts'],
            'discovery_card_counts': bs['discovery_card_counts'],
            'recorded_gaps': bs['recorded_gaps'],
            'top_missions': bs['hunt_missions'][:3],
        },
        **({'corrupt': True} if d.get('_corrupt') else {}),
    }
