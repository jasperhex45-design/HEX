"""box-opt：开头那一轮问什么——只问约 3 个真正决定画面、答案能直接写进提示词的关键问题，然后 HEX 自己往下做。

用户 2026-11-11 的要求（t961/t962/t964）：
- 开头一次问清约 3 个核心问题（主题/主体、构图/角度、用途、风格方向、模型里最要紧的几个），不零碎、不多；
- 关键问题不能漏：漏了导致做出一张没法用的图，和问太多一样糟；
- 问专业的、能反馈到模型参数的问题；之后由 HEX 做主，不挤牙膏。
排序方法借 DeepMind《Proactive Agents for Multi-Turn T2I Generation Under Uncertainty》（ICML 2025）：
每个候选问题打“对画面的影响 × 现在有多不确定”两个分，只取前 3 个。分数是经验值（起草），不是测量值。
这里只出“建议的问题”（next.suggested_ask），不改 ask 的校验。
"""
from __future__ import annotations

import re

from . import composer, craft
from .text import nfkc

IDENTITY = re.compile(r'我女朋友|女朋友|男朋友|老婆|老公|媳妇|对象|我妈|我爸|孩子的|宝宝的|我自己|本人|我的照片|证件照|写真|'
                      r'我卖|我家的|我们家的|我们的产品|自家|店里的|我做的|手工.{0,6}(?:蜡烛|饰品|皂|包)|我的(?:产品|猫|狗)|我家(?:猫|狗)')
TEXT_USES = ('poster', 'kv', 'cover')
HAS_INFO = re.compile(r'\d{1,2}\s*[月/.号日]|\d{1,2}:\d{2}|地址|路\d|号楼|电话|优惠|折|满减|买一送一|时间[:：]')
EVENT_DATE = re.compile(r'\d{1,2}\s*月\s*\d{1,2}\s*[日号]'
                        r'|(?<!\d)\d{4}([/.-])(?:0?[1-9]|1[0-2])\1(?:0?[1-9]|[12]\d|3[01])(?!\d)')
EVENT_ADDRESS = re.compile(r'[^，。；,;\n]{2,40}(?:路|街|巷)\s*\d+\s*号')
VAGUE_TEXT = re.compile(r'(?:海报|画面|图)?上?(?:要|需要|得)?(?:有|加|放|配|写)(?:点|些|上)?(?:字|文字|文案)(?:的)?|(?:必须)?有字.{0,12}')
ILLUSTRATION = re.compile(r'插画|手绘|绘本|漫画|动漫|卡通|画风|illustration', re.I)
PAINT_STYLE = re.compile(r'赛璐璐|水彩|扁平|厚涂|水墨|油画|像素|日漫|吉卜力|新海诚|迪士尼|皮克斯|线稿')
FOOD = re.compile(r'奶茶|咖啡|饮品|果茶|茶饮|拿铁|蛋糕|甜品|面包|冰淇淋|汉堡|披萨|火锅|饮料|酒|果汁|新品')
SCENE = re.compile(r'街|店|城市|房间|室内|森林|竹林|山|海|雨|夜|建筑|街道|风景|景|村|楼')


def _composition_q(text: str, use_id: str, figure: bool, aspects: dict | None = None, max_options: int = 4) -> dict:
    if use_id in TEXT_USES:
        opts = ['主体占大半，字压在留白处', '主体小、大面积留白给字', '用图形或大字本身做主角']
        return {'aspect': '构图', 'q': '画面想怎么取景？', 'options': opts,
                'why': '取景决定主体占多大、机位多高、留多少环境——直接写进提示词的景别和机位',
                'feeds': ['构图', '机位/透视']}
    cat = 'product' if use_id == 'product' else ('film' if figure else '')
    comp = composer.compose_directions(text, category=cat, aspects=aspects or {}, max_options=max_options, include_auto=True)
    q = comp.get('question') or {}
    if q.get('options') and len(q['options']) >= 2:
        out_q = {k: v for k, v in q.items() if k != 'recipe_ids'}
        out_q['_composer_snapshot'] = comp
        return out_q
    opts = ['低机位：地面入画，显得高大', '人眼高度平视：像路过时看到', '高处俯瞰：看到全貌']
    return {'aspect': '构图', 'q': '画面想怎么取景？', 'options': opts,
            'why': '取景决定主体占多大、机位多高、留多少环境——直接写进提示词的景别和机位',
            'feeds': ['构图', '机位/透视']}


def candidates(s: dict, gaps: list[str], base: list[dict], route_default: bool, n_backends: int, max_options: int = 4) -> list[tuple[int, dict]]:
    """所有候选问题和它们的分（影响 × 不确定度）。base 是原来按缺口给的骨架（主体/用途/风格/模型）。"""
    a = s['aspects']
    said = ' '.join(m['text'] for m in s['messages'] if m['role'] == 'user') or s.get('brief', '')
    val = lambda k: str((a.get(k) or {}).get('value', ''))
    from . import uses
    guessed_use = (a.get('用途') or {}).get('source') == 'hex'   # f4 复测 + 审核 night2：宿主猜的用途不算知道，也不拿来认用途（猜「海报」就不问了）
    up = uses.match('' if guessed_use else val('用途'), said)
    use_id = up['id'] if up else ''
    figure = composer.is_figure_brief(said + ' ' + val('主体'), 'product' if use_id == 'product' else '')
    by_aspect = {q['aspect']: q for q in base}
    out: list[tuple[int, dict]] = []
    if '主体' in gaps:
        out.append((25, {**by_aspect.get('主体', {'aspect': '主体', 'q': '画面里主要是什么？', 'options': []}), 'feeds': ['主体']}))
    if IDENTITY.search(nfkc(said)) and '身份' not in a:
        what = '产品' if use_id == 'product' or re.search(r'卖|产品|商品|店', said) else ('它' if re.search(r'猫|狗', said) else '人')
        out.append((20, {'aspect': '身份', 'q': f'要和真实的{what}一模一样吗？有照片就发我一张',
                         'options': ['有，我发给你（按照片保留长相/外形）', '没有，先做个概念样子看看'],
                         'why': f'有照片我就照着保留{what}的样子；没有的话画出来只是“像这一类”，不会是你那一个',
                         'feeds': ['主体', '参考图']}))
    # 只知道一句（例如品名）时，仍要问店名/日期。s3 复测：宿主把「海报上要有字」也记成一条画面文字——这种没写出具体字的不算
    concrete = [k for k in a if k.startswith('画面文字') and not VAGUE_TEXT.fullmatch(str(a[k].get('value', '')).strip(' 。，'))]
    # Project copy can arrive as one normalized brief value. Read its literal details,
    # without promoting the host's attribution or treating a placeholder as an address.
    visual_values = (nfkc(item['value']) for item in a.values()
                     if item.get('domain') not in ('workflow', 'unclassified') and isinstance(item.get('value'), str))
    event_copy = any(EVENT_DATE.search(value) and EVENT_ADDRESS.search(value) for value in visual_values)
    if use_id in TEXT_USES and not HAS_INFO.search(said) and len(concrete) < 2 and not event_copy:
        out.append((20, {'aspect': '画面文字', 'q': '画面上除了你说的，还要放哪些字？',
                         'options': ['就现在说的这些', '再加店名或 Logo（直接写给我）', '再加日期/时间和地址（直接写给我）', '再加一句活动或优惠（直接写给我）'],
                         'why': '字的多少决定版式和留给文字的面积；我不会替你编日期、地址这类信息',
                         'feeds': ['画面文字', '版式']}))
    split = craft.ask_for(said)
    style_known = '风格' in a or bool(s.get('picked'))
    # s4 复测：宿主把「插画那种感觉」记成 风格=插画，画风问题就被跳过了——只说了“插画”不算定了画风
    if ILLUSTRATION.search(said) and not s.get('picked') and not PAINT_STYLE.search(said + ' ' + val('风格')):
        # FIX-SPEC P1-1 / 客户实测 s4：「插画那种感觉」差别很大，画风比“还原程度”重要得多
        out.append((18, {'aspect': '风格', 'q': '想要哪种插画画风？',
                         'options': ['日系赛璐璐：干净线条、平涂上色', '水彩绘本：纸张肌理、颜色晕开', '扁平矢量：色块简洁、像海报', '厚涂：笔触明显、光影浓'],
                         'why': '插画的画风差别很大，决定线条、上色方式和质感', 'feeds': ['媒介', '笔触', '色彩']}))
    if FOOD.search(said) and use_id in ('poster', 'product', 'cover', 'kv') and '包装' not in a:
        # 客户实测 s3：杯子和包装没问也没定好（杯盖两版都没画出）；食欲的拍法 HEX 自己定（next.craft「有食欲」）
        out.append((17, {'aspect': '包装', 'q': '杯子/包装用什么样的？',
                         'options': ['透明杯 + 平盖 + 吸管（能看到分层）', '纸杯，杯身印店名', '你定（我按常见款画，之后可换成你家的）'],
                         'why': '真实门店有自己的杯子；杯型和杯盖决定产品像不像、好不好喝的样子', 'feeds': ['主体', '材质']}))
    locked_comp = composer.detect_locked_composition(said, a)
    is_illus = bool(ILLUSTRATION.search(said) and not s.get('picked') and not PAINT_STYLE.search(said + ' ' + val('风格')))
    comp_q = (
        _composition_q(said, use_id, figure, aspects=a, max_options=max_options)
        if (not locked_comp['angle_locked'] and '构图' not in a and '景别' not in a) else None
    )
    has_composer = bool(comp_q and comp_q.get('_composer_snapshot') and not is_illus and use_id not in TEXT_USES)
    if locked_comp['angle_locked'] and not style_known and use_id not in TEXT_USES and not is_illus:
        # 机位构图已由用户锁定：不重复问机位，直接给出该锁定构图下的「光影×服装×色彩」导演组合
        out.append((17, _composition_q(said, use_id, figure, aspects=a, max_options=max_options)))
    elif has_composer and not style_known:
        # 智能导演组合器已一并覆盖机位透视、光型、服装与色彩，优先于旧版泛化电影感3选项
        out.append((18, comp_q))
    elif split and not style_known:
        out.append((16, split[0]))
    elif not style_known and '风格' in by_aspect:
        out.append((16, {**by_aspect['风格'], 'feeds': ['光', '色彩', '媒介']}))
    if comp_q is not None and not (has_composer and not style_known):
        camera_covered = bool(split) and not style_known
        comp_score = 8 if camera_covered else (17 if (not style_known and not is_illus and use_id not in TEXT_USES) else 13)
        out.append((comp_score, comp_q))
    if '用途' in gaps or (('用途' not in a or guessed_use) and not use_id):
        # o1b：宿主没把用途列进 unclear 时也要问——用途决定画幅和留白，漏了会做出一张横图给手机壁纸用
        out.append((12 if '用途' in gaps else 10, {**by_aspect.get('用途', {'aspect': '用途', 'q': '这张图用在哪里？',
                                                                       'options': ['手机壁纸（竖图）', '发朋友圈/小红书', '电脑壁纸或横幅（横图）']}),
                                                  'why': '用途决定画幅（横/竖）和要不要给字留位置', 'feeds': ['画幅', '文字区']}))
    if '模型' in gaps and '模型' in by_aspect:
        out.append((15, {**by_aspect['模型'], 'feeds': ['提示词写法']}))
    elif route_default and s.get('harness') and '模型' not in a and not s.get('model_note') and (s.get('route') or {}).get('model') == 'generic':
        from . import backends
        opts = backends.options(s.get('backends') or [], cap=max_options)
        out.append((16, {'aspect': '模型', 'q': '这次想用什么模型生图，还是直接给你提示词？', 'options': opts,
                         'why': '不同模型和本机/外部途径的提示词写法与交付方式完全不同，先定好用模型直出还是只要提示词',
                         'feeds': ['提示词写法', '出图路线']}))
    # 已知具体模型的途径不占题位；默认 generic 路线先确认模型直出或只给提示词。
    return out


def plan(s: dict, gaps: list[str], base: list[dict], route_default: bool, n_backends: int, k: int = 3, max_options: int = 4) -> list[dict]:
    """按分数取前 k 个；同一个 aspect 只留一个。每个问题带 why（它决定画面的什么）和 feeds（答案写进哪几个参数）。"""
    seen, out = set(), []
    for score, q in sorted(candidates(s, gaps, base, route_default, n_backends, max_options=max_options), key=lambda x: -x[0]):
        if q['aspect'] in seen:
            continue
        seen.add(q['aspect'])
        snap = q.get('_composer_snapshot')
        clean_q = {kk: vv for kk, vv in q.items() if kk != '_composer_snapshot'}
        if isinstance(snap, dict):
            composer.record_offered_recipes(s, snap)
        out.append({**clean_q, 'score': score})
        if len(out) >= k:
            break
    return out


PLAN_LINE = ('我先问你几个会决定画面的问题；你答完（不想答的说“你定”就行），我自己去找几张参考、定机位/光/色，直接出第一张样图，'
             '出完先自己检查比例和细节再给你看；之后你只要说哪里不对，我来改。')   # FIX-SPEC P0-1 opening_line：放在第一轮提问最前面


def opening_line(route_label: str = '') -> str:
    return PLAN_LINE + (f'这次默认用「{route_label}」出图，想换随时说。' if route_label else '')
ASK_RULE = ('这一轮就问 suggested_ask 里这几个（措辞可以改得更贴题，与原话冲突的选项换掉；不要少问其中分数≥16 的关键问题，也不要再加别的）。'
            '问完这一轮就不追问别的（只有 HEX 派第二轮补关键项时才再问一次）：没答的由你按合理默认定，写进 decisions 并在草稿里说明“X 我先按 Y，不对告诉我”。'
            '每个答案都要落进提示词：feeds 写了它决定哪几个参数。')
