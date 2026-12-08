"""智能视觉组合器与配方驱动内核（dev24）：解决“维度多、组合爆炸”与“选项少且平庸”的结构矛盾。

设计原则（基于二/三阶影响推演与两轮独立只读审查加固）：
1. 单一事实源（Single Source of Truth）：实时读取 visual_grammar.json、
   pose_angle_recipes.json、discovery.json 与 taste.json 动态拼装；知识缺失、损坏或
   子结构异常时安全降级为可恢复兜底配方（knowledge_unavailable=True），不抛异常。
2. 统一物理互斥与依赖协调出口：常规组合、探索破圈位、跨轮/同句改轴、以及自主安排的 B 配方
   全部经过同一校验协调出口；若任何配方无法通过互斥校验则绝不放行非法组合。
3. 不可变快照与上下文严格绑定：每轮展示给用户的组合完整快照（含 msg_count）落盘在
   session['recipe_snapshots']；仅匹配快照之后的有效肯定选择，杜绝版本号（2.1）、画幅（3:4）、
   否定句（不要第二个）或疑问句（第二个吗？）误切配方。
4. 分句顺序解析：构图锁定、单轴微调、自动返工（auto_redo）共用“禁止改/保留/修改”分句顺序引擎，
   正确识别「不要改光影，只改服装」「保持服装与构图，把主光改成柔光」，超两轴显式转完整修订。
5. 归因安全：选组合套餐只生成本次会话的 Shot Recipe，绝不直接写入 taste.json。

本模块零网络/子进程导入，兼容 Python 3.10+。
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import re

from . import craft, discovery, dissect, hosts, store, taste
from .text import compact, nfkc


def _as_dict(v) -> dict:
    return v if isinstance(v, dict) else {}


_LOCKED_ANGLE_PATTERNS: tuple[tuple[str, str, re.Pattern], ...] = (
    ('top_down_90', '垂直顶拍', re.compile(r'垂直俯拍|垂直顶拍|90度俯拍|顶拍|鸟瞰|上帝视角|top[\s-]*down|bird(?:\'?s)?[\s-]*eye|overhead', re.I)),
    ('high_angle', '高机位俯拍', re.compile(r'俯拍|俯视|高机位|高角度|从上往下|high[\s-]*angle', re.I)),
    ('ultra_wide_foreshortening', '超广角大透视仰拍', re.compile(r'大透视|超广角|鱼眼|12mm|14mm|16mm|18mm|foreshortening|ultra[\s-]*wide', re.I)),
    ('worm_eye_low', '低机位仰拍', re.compile(r'仰拍|仰视|贴地|低机位|低角度|从下往上|low[\s-]*angle|worm(?:\'?s)?[\s-]*eye', re.I)),
    ('inverted_tilted_closeup', '倒置倾斜逼近', re.compile(r'倒置|侧躺|倒立|旋转90|荷兰角|大幅倾斜|dutch[\s-]*(?:tilt|angle)', re.I)),
    ('over_the_shoulder', '越肩目击视角', re.compile(r'越肩|过肩|背影偷拍|over[\s-]*the[\s-]*shoulder|\bots\b', re.I)),
    ('telephoto_offcenter_env', '长焦偏置环境', re.compile(r'长焦|85mm|135mm|远距压缩|telephoto', re.I)),
    ('eye_level', '人眼平视视角', re.compile(r'平视|平拍|人眼高度|眼平|平角|eye[\s-]*level', re.I)),
)

_LOCKED_SHOT_PATTERNS: tuple[tuple[str, str, re.Pattern], ...] = (
    ('ECU', '极近微距特写', re.compile(r'极近|微距|大特写|贴脸|眼部特写|特写|close[\s-]*up|macro|\becu\b', re.I)),
    ('CU_MCU', '近景/胸上', re.compile(r'近景|半身|胸上|肩上|medium[\s-]*close', re.I)),
    ('MFS_FS', '七分身/全身', re.compile(r'全身|七分身|整个人|full[\s-]*body', re.I)),
    ('EWS_WS', '大远景留白', re.compile(r'大远景|远景|大全景|全景|大留白|wide[\s-]*shot|\bews\b', re.I)),
)

_ANGLE_EXCLUSION_GROUPS: dict[str, tuple[str, ...]] = {
    'high_angle': ('high_angle', 'top_down_90'),
    'top_down_90': ('top_down_90', 'high_angle'),
    'worm_eye_low': ('worm_eye_low', 'ultra_wide_foreshortening'),
    'ultra_wide_foreshortening': ('ultra_wide_foreshortening', 'worm_eye_low'),
    'inverted_tilted_closeup': ('inverted_tilted_closeup', 'dutch_tilt'),
    'eye_level': ('eye_level',),
    'over_the_shoulder': ('over_the_shoulder',),
    'telephoto_offcenter_env': ('telephoto_offcenter_env',),
}

_CLAUSE_SPLIT_RX = re.compile(r'[，,。;；!！?？\n]+|(?<!\d)\.(?=\s|$)|(?=(?:但是|不过|可是|而是|现在|改[成换为]|换[成做为]|不用|不要|别用|别拍|不再|只改|仅改))')
_NEG_PREFIX_RX = re.compile(r'(?:不要用|不要拍|不要|别用|别拍|别搞|别来|别|不用|不是|拒绝|去掉|取消|避免|禁止|不喜欢|不想|不想要|不再用|不再要|无|没有|不含|排除)\s*(?:有|出现|放|加|画|拍|带)?\s*$', re.I)
_HIST_CLAUSE_RX = re.compile(r'^(?:原来|之前|刚才|上一张|上一版|本来|以前|旧的|原本)(?:是|的|用了|拍的|画的|按|选)?')

_ANGLE_SHORT: dict[str, str] = {
    'ultra_wide_foreshortening': '超广角贴地大透视仰拍',
    'high_angle': '高位俯拍地面纵深',
    'inverted_tilted_closeup': '倾斜倒置贴脸逼近特写',
    'worm_eye_low': '低机位仰拍拉气场',
    'over_the_shoulder': '越肩私密抓拍视角',
    'telephoto_offcenter_env': '长焦远距偏置留白',
    'low_travel_vast': '低机位大景小人留白',
    'top_down_90': '垂直顶拍平面几何',
    'oblique_wall_skim': '贴面斜切空间纵深',
    'dutch_tilt': '微倾失衡动态视角',
    'eye_level': '人眼平视真实纪实视角',
}

_LIGHT_SHORT: dict[str, str] = {
    'soft_wrap_negative_fill': '大面积柔包光配深邃暗侧',
    'direct_hard_flash': '先锋直打硬闪配贴身黑影',
    'mixed_kelvin_practical': '冷暖双色温实景混光',
    'overhead_pool_light': '头顶剧场聚光池压迫感',
    'butterfly_paramount': '高位雕塑美妆光',
    'wrap_around_bounce': '环境反射奶油通透光',
    'contre_jour_rim_fill': '大逆光发丝发光配通透面光',
    'organic_dappled_caustics': '自然树影/水波有机斑驳光',
    'short_lighting': '电影感短边立体暗面光',
    'rembrandt_sculpt': '古典伦勃朗三角塑形光',
    'split_window_light': '窗边整片自然侧光',
}

_FALLBACK_PATTERNS: dict[str, str] = {
    'soft_wrap_negative_fill': '大面积侧向柔光柔和包裹主体，另一侧保持深邃负补光压暗以建立清晰明暗层次',
    'short_lighting': '电影感短边主光落在远离镜头一侧勾勒立体结构，受光面干净过渡至深色暗面',
    'overhead_pool_light': '头顶定向聚光束形成明确亮区聚光池，周围环境大幅压暗凸显戏剧张力',
    'contre_jour_rim_fill': '强逆光勾出轮廓发丝与边缘高光，正面由环境漫反射自然提亮保留细节',
}

_WARDROBE_SHORT: dict[str, str] = {
    'architectural_silhouette': '雕塑立领与不对称解构剪裁',
    'material_contrast': '重磅暗纹面料叠透光欧根纱/蕾丝',
    'couture_details': '做旧暗银扣饰与立体褶裥细节',
    'thematic_elevation': '秀场先锋解构造型',
}

_COLOR_TONE_SHORT: dict[str, str] = {
    'radiant_euphoria': '清透晴蓝冷底配暖阳明金',
    'fate_tension': '冷青深暗配一抹滚烫朱红/熔金',
    'visceral_warmth': '深青暗调配温润琥珀暖光',
    'dangerous_surreal': '高饱和剧场色场配锋利撞色',
    'oceanic_weight': '单一纯净大色场配唯一高光焦点',
}

_VEHICLE_MODEL_RX = re.compile(
    r'\b(?:model\s*[3syx]|bmw|audi|benz|tesla|porsche|ferrari|lamborghini|suv|mpv|gt\d*)\b|'
    r'汽车|车型|跑车|超跑|轿车|电车|越野车|摩托车|车展|座驾|轮毂',
    re.I,
)
_EXPLICIT_HUMAN_RX = re.compile(
    r'修女|少女|少年|女孩|女生|男孩|男生|女人|男人|女士|男士|女模|男模|车模|模特|人像|人物|写真|肖像|'
    r'侠客|武士|剑客|忍者|战士|士兵|骑士|舞者|运动员|情侣|老人|小孩|孩子|僧|女神|男神|司机|车主|'
    r'\b(?:portrait|person|woman|man|girl|boy|nun|samurai|warrior|(?:fashion|photo|runway)\s+model)\b',
    re.I,
)

_REMIX_AXIS_RX: tuple[tuple[str, re.Pattern], ...] = (
    ('构图/机位', re.compile(r'构图|机位|角度|俯拍|仰拍|平拍|平视|倾斜|倒置|特写|全景|大远景|远景|全身|半身|近景|景别|广角|长焦|镜头远近|裁切', re.I)),
    ('光影', re.compile(r'光|明暗|阴影|逆光|闪光|暗部|太亮|太暗|光条|一根缝|曝光|色温|补光|高光', re.I)),
    ('服装', re.compile(r'服装|衣服|穿搭|领口|裙|外套|西装|斗篷|材质|面料|配饰|头纱|造型|剪裁', re.I)),
    ('色彩', re.compile(r'色|色调|配色|冷暖|饱和|发灰|偏黄|偏蓝|颜色|主色|影调', re.I)),
    ('姿势/神态', re.compile(r'姿势|动作|站姿|坐姿|眼神|看镜头|表情|笑|手势|姿态|抓拍|神态', re.I)),
)

# 否定修改（“不要改光影 / 别动构图”）最高优先级 → keep
_NO_CHANGE_RX = re.compile(r'(?:不要|别|不用|不必|无须|无需|勿|切勿|停止)\s*(?:去)?\s*(?:改|动|换|调整|改变|变动|替换|破坏|丢|去掉|重做)')
_KEEP_CLAUSE_RX = re.compile(r'(?<!不)(?<!别)(?<!没)(?:很棒|很好|不错|保留|不变|别动|保持|维持|满意|喜欢|可以|挺好|不动|留着|成立|原样)')
_CHANGE_CLAUSE_RX = re.compile(r'不喜欢|不满意|不想|不想要|不要|别用|别拍|换|改|调|去掉|取消|加强|加重|重做|修正|修复|调整|替换|太|差|不够|偏|失真|过暗|过曝|消除|解决')

_ORDINAL_MAP = {'一': 1, '1': 1, 'a': 1, '二': 2, '2': 2, 'b': 2, '三': 3, '3': 3, 'c': 3, '四': 4, '4': 4, 'd': 4}
_NON_PICK_CONTEXT_RX = re.compile(r'画幅|比例|尺寸|像素|分辨率|模型|nano|banana|seedream|flux|gpt|krea|moss|qwen|comfy|\d+\s*[:：x×/]\s*\d+|\d+\.\d+|mm\b', re.I)
_NEG_PICK_RX = re.compile(r'(?:不要|别|不用|不是|不选|排除|取消|不喜欢|不想|不想要|换掉|否决)\s*(?:选|要|用)?\s*')
_QUESTION_PICK_RX = re.compile(r'(?:吗|么|呢|好不好|行不行|合适吗|可以吗|对吗|是不是)\s*[?？]*$|[?？]\s*$')

_EXPLICIT_ORDINAL_RX = re.compile(
    r'(?<![0-9A-Za-z.:：/-])第\s*([一二三四1-4])\s*(?:个|项|套|组|种|版|方案)?(?![0-9.:：/])|'
    r'(?:^|[\s，,。.;；：:])(?:选|改选|挑|定|就选|就要|换成第|改为第|用第)\s*([一二三四1-4A-Da-d])(?:\s*(?:号|个|项|套|组|方案))?(?=$|[\s，,。.;；!！、])|'
    r'(?:选项|方案)\s*([一二三四1-4A-Da-d])(?![0-9.:：/])',
    re.I,
)
_STANDALONE_ORDINAL_RX = re.compile(r'^\s*(?:就|选|要)?\s*([1-4A-Da-d])(?:\s*(?:[.、个项套组号吧就行]))?\s*$', re.I)
_AUTO_PICK_RX = re.compile(r'自主安排|交给\s*hex|你安排|你来定|你定吧|随便你安排|双构图对比|最后一个|最后一项', re.I)


def is_figure_brief(text: str, category: str = '') -> bool:
    """精准判断是否为人像/人物题材：区分否定人物（不要人物）与车型名（model 3）。"""
    norm = nfkc(text or '')
    has_positive_human = False
    for m in _EXPLICIT_HUMAN_RX.finditer(norm):
        prefix = norm[max(0, m.start() - 10):m.start()]
        if not _NEG_PREFIX_RX.search(prefix):
            has_positive_human = True
            break
    if category == 'automotive' or _VEHICLE_MODEL_RX.search(norm):
        return has_positive_human
    return has_positive_human or craft.has_figure(norm)


def _match_in_clause(clause: str, patterns: tuple[tuple[str, str, re.Pattern], ...]) -> tuple[list[tuple[str, str, str]], list[str]]:
    """在同一分句内区分正向要求与紧邻否定项（如“不要俯拍”）。"""
    positives: list[tuple[str, str, str]] = []
    excluded: list[str] = []
    for pid, label, rx in patterns:
        for m in rx.finditer(clause):
            prefix = clause[max(0, m.start() - 10):m.start()]
            if _NEG_PREFIX_RX.search(prefix):
                if pid not in excluded:
                    excluded.append(pid)
            else:
                positives.append((pid, label, m.group(0)))
                break
    return positives, excluded


def detect_locked_composition(text: str, aspects: dict | None = None) -> dict:
    """分句解析当前有效构图/机位/景别锁定与排除项：忽略历史句，排除否定句，后句覆盖前句。"""
    a = _as_dict(aspects)
    segments: list[str] = []
    if isinstance(text, str) and text.strip():
        segments.append(text.strip())
    for k in ('构图', '景别', '机位', '视角'):
        item = _as_dict(a.get(k))
        v = item.get('value')
        if isinstance(v, str) and v.strip():
            segments.append(v.strip())

    angle_id, angle_label = '', ''
    shot_id, shot_label = '', ''
    matched: list[str] = []
    excluded_angles: list[str] = []
    excluded_shots: list[str] = []

    for seg in segments:
        clauses = [c.strip() for c in _CLAUSE_SPLIT_RX.split(nfkc(seg)) if c.strip()]
        for cl in clauses:
            is_hist = bool(_HIST_CLAUSE_RX.search(cl))
            a_pos, a_exc = _match_in_clause(cl, _LOCKED_ANGLE_PATTERNS)
            s_pos, s_exc = _match_in_clause(cl, _LOCKED_SHOT_PATTERNS)
            for eid in a_exc:
                for g in _ANGLE_EXCLUSION_GROUPS.get(eid, (eid,)):
                    if g not in excluded_angles:
                        excluded_angles.append(g)
                if angle_id in _ANGLE_EXCLUSION_GROUPS.get(eid, (eid,)):
                    angle_id, angle_label = '', ''
            for eid in s_exc:
                if eid not in excluded_shots:
                    excluded_shots.append(eid)
                if shot_id == eid:
                    shot_id, shot_label = '', ''
            if is_hist:
                continue
            if a_pos:
                pid, label, raw = a_pos[-1]
                angle_id, angle_label = pid, label
                if raw not in matched:
                    matched.append(raw)
                if pid in excluded_angles:
                    excluded_angles.remove(pid)
            if s_pos:
                pid, label, raw = s_pos[-1]
                shot_id, shot_label = pid, label
                if raw not in matched:
                    matched.append(raw)
                if pid in excluded_shots:
                    excluded_shots.remove(pid)

    explicit_aspect = bool(
        (_as_dict(a.get('构图')).get('source') == 'user' and not _NEG_PREFIX_RX.search(str(_as_dict(a.get('构图')).get('value') or '')))
        or (_as_dict(a.get('景别')).get('source') == 'user' and not _NEG_PREFIX_RX.search(str(_as_dict(a.get('景别')).get('value') or '')))
    )
    angle_locked = bool(angle_id)
    shot_locked = bool(shot_id)
    locked = bool(angle_locked or shot_locked or explicit_aspect)
    return {
        'locked': locked,
        'angle_locked': angle_locked,
        'shot_locked': shot_locked,
        'angle_id': angle_id,
        'angle_label': angle_label,
        'shot_id': shot_id,
        'shot_label': shot_label,
        'excluded_angles': excluded_angles,
        'excluded_shots': excluded_shots,
        'matched_terms': matched,
    }


def _physical_anchors_for(angle_id: str) -> tuple[list[str], list[str]]:
    """从 pose_angle_recipes.json 与 visual_grammar.json 实时拉取防反物理锚点（不另存副本）。"""
    gd = _as_dict(craft.grammar_data())
    ca = _as_dict(_as_dict(gd.get('camera_angles')).get(angle_id))
    anchors: list[str] = []
    avoid_rev: list[str] = []

    if angle_id in ('high_angle', 'top_down_90'):
        anchors.append('见发顶/头饰顶部、向下收缩肩线、背景必须是向下延伸的地面（地板/台阶/地毯/水面）')
        avoid_rev.append('严禁在俯拍里描写天花板、穹顶或高空（写穹顶必把模型拉回仰拍）')
    elif angle_id in ('worm_eye_low', 'ultra_wide_foreshortening'):
        anchors.append('前景鞋尖/手掌/下颌底面贴近镜头产生近大远小拉伸，背景天花板/晴空/建筑向画顶汇聚')
        avoid_rev.append('严禁在仰拍里大篇幅描写地面或退回平视全身站桩')
    elif angle_id == 'inverted_tilted_closeup':
        anchors.append('打破竖直重力线，人物面部横置或大幅倾斜并配前景贴镜遮挡与清晰光影焦点')
        avoid_rev.append('严禁自动摆正成规矩竖直大头照')
    elif angle_id == 'eye_level':
        anchors.append('相机保持人眼自然高度平视主体，地平线稳落中段，强调真实在场感与环境纵深')
        avoid_rev.append('严禁漂移成高位俯拍压扁或极端低机位仰拍变形')
    elif ca.get('avoid'):
        avoid_rev.append(str(ca['avoid'])[:90])

    lookup_map = {
        'high_angle': 'high angle',
        'top_down_90': 'bird eye top down',
        'worm_eye_low': 'low angle worm eye',
        'ultra_wide_foreshortening': 'wide low angle',
        'over_the_shoulder': 'over the shoulder',
        'dutch_tilt': 'dutch angle',
        'eye_level': 'eye level',
    }
    if angle_id in lookup_map:
        hits = craft.lookup_pose_angles(lookup_map[angle_id], limit_angles=1, limit_recipes=0, limit_poses=0).get('angles') or []
        if hits:
            terms = hits[0].get('prompt_terms') or []
            if terms:
                anchors.append('英文镜头词：' + ', '.join(terms[:3]))
    return anchors, avoid_rev


def is_mutually_exclusive(
    angle_id: str,
    shot_id: str,
    light_id: str,
    pose_key: str,
    *,
    figure: bool,
    summary_text: str,
    avoids: list[str],
    excluded_angles: list[str] | tuple[str, ...] = (),
    excluded_shots: list[str] | tuple[str, ...] = (),
) -> str | None:
    """统一物理互斥铁律 + 排除红线校验。返回冲突原因或 None。"""
    if angle_id and angle_id in excluded_angles:
        return f'命中用户明确排除机位（{angle_id}）'
    if shot_id and shot_id in excluded_shots:
        return f'命中用户明确排除景别（{shot_id}）'
    if shot_id == 'ECU' and (pose_key == 'walking_stride' or angle_id == 'top_down_90'):
        return '微距特写与全身大跨步/顶拍冲突'
    if angle_id == 'top_down_90' and light_id == 'contre_jour_rim_fill':
        return '垂直顶拍与水平逆光剪影物理冲突'
    if angle_id == 'inverted_tilted_closeup' and shot_id == 'EWS_WS':
        return '倒置逼近特写与大远景冲突'
    if (shot_id == 'EWS_WS' or angle_id == 'low_travel_vast') and light_id == 'butterfly_paramount':
        return '大远景极小人物无法体现面部蝴蝶光'
    if angle_id == 'ultra_wide_foreshortening' and light_id == 'split_window_light':
        return '极端大透视张力需强方向硬光/直闪/混光支撑，避免温和窗侧光泄气'
    if not figure and pose_key:
        return '非人像题材不配人体姿势'
    if discovery._hits_avoid(summary_text, avoids):
        return '命中用户个人避雷红线'
    return None


def _pick_angle_pool(brief: str, category: str, figure: bool) -> list[tuple[str, str]]:
    """按题材动态生成候选 (angle_id, shot_id) 池（实时对齐 visual_grammar.json）。"""
    low = nfkc(brief).casefold()
    if category == 'poster':
        return [
            ('ultra_wide_foreshortening', 'MFS_FS'),
            ('high_angle', 'EWS_WS'),
            ('oblique_wall_skim', 'CU_MCU'),
            ('top_down_90', 'EWS_WS'),
            ('worm_eye_low', 'MFS_FS'),
        ]
    if category == 'automotive':
        return [
            ('top_down_90', 'EWS_WS'),
            ('worm_eye_low', 'MFS_FS'),
            ('oblique_wall_skim', 'CU_MCU'),
            ('high_angle', 'EWS_WS'),
            ('eye_level', 'MFS_FS'),
        ]
    if category == 'product' or not figure:
        return [
            ('worm_eye_low', 'CU_MCU'),
            ('top_down_90', 'CU_MCU'),
            ('oblique_wall_skim', 'ECU'),
            ('high_angle', 'CU_MCU'),
            ('eye_level', 'CU_MCU'),
        ]
    pool = [
        ('ultra_wide_foreshortening', 'MFS_FS'),
        ('high_angle', 'CU_MCU'),
        ('inverted_tilted_closeup', 'ECU'),
        ('over_the_shoulder', 'CU_MCU'),
        ('telephoto_offcenter_env', 'MFS_FS'),
        ('low_travel_vast', 'EWS_WS'),
        ('eye_level', 'MFS_FS'),
    ]
    if any(k in low for k in ('旅拍', '街头', '街道', '海边', '海岸', '山野', '山间', '雪山', '旅行', 'travel')):
        pool = [
            ('low_travel_vast', 'EWS_WS'),
            ('telephoto_offcenter_env', 'MFS_FS'),
            ('high_angle', 'CU_MCU'),
            ('ultra_wide_foreshortening', 'MFS_FS'),
            ('over_the_shoulder', 'CU_MCU'),
            ('eye_level', 'MFS_FS'),
        ]
    elif any(k in low for k in ('哥特', '暗', '戏剧', '修女', '高定', '时尚', '张力', '酷', '潮')):
        pool = [
            ('high_angle', 'CU_MCU'),
            ('ultra_wide_foreshortening', 'MFS_FS'),
            ('inverted_tilted_closeup', 'ECU'),
            ('worm_eye_low', 'MFS_FS'),
            ('oblique_wall_skim', 'CU_MCU'),
            ('eye_level', 'MFS_FS'),
        ]
    return pool


def _pick_pose_key(angle_id: str, shot_id: str, figure: bool) -> str:
    if not figure:
        return ''
    if shot_id == 'ECU' or angle_id == 'inverted_tilted_closeup':
        return 'hands_micro_action'
    if angle_id in ('high_angle', 'top_down_90'):
        return 'seated_reclined'
    if angle_id in ('ultra_wide_foreshortening', 'worm_eye_low', 'low_travel_vast'):
        return 'walking_stride'
    if angle_id == 'over_the_shoulder':
        return 'turning_glancing'
    return 'turning_glancing'


def _default_shot_for_angle(angle_id: str, excluded_shots: list[str] | tuple[str, ...] = ()) -> str:
    pref = {
        'inverted_tilted_closeup': ['ECU', 'CU_MCU'],
        'top_down_90': ['MFS_FS', 'EWS_WS', 'CU_MCU'],
        'low_travel_vast': ['EWS_WS', 'MFS_FS'],
        'ultra_wide_foreshortening': ['MFS_FS', 'CU_MCU', 'EWS_WS'],
        'worm_eye_low': ['MFS_FS', 'CU_MCU', 'EWS_WS'],
        'high_angle': ['CU_MCU', 'MFS_FS', 'ECU', 'EWS_WS'],
        'eye_level': ['MFS_FS', 'CU_MCU', 'EWS_WS'],
    }.get(angle_id, ['CU_MCU', 'MFS_FS', 'EWS_WS', 'ECU'])
    for sid in pref:
        if sid not in excluded_shots:
            return sid
    return pref[0]


def _pick_color_engines(brief: str) -> list[str]:
    low = nfkc(brief).casefold()
    if any(k in low for k in ('明媚', '夏日', '晴', '海', '阳光', '花', '少女')):
        return ['radiant_euphoria', 'oceanic_weight', 'visceral_warmth', 'dangerous_surreal']
    if any(k in low for k in ('哥特', '修女', '暗', '戏剧', '孤', '冷', '武侠', '侠')):
        return ['fate_tension', 'visceral_warmth', 'dangerous_surreal', 'oceanic_weight']
    if any(k in low for k in ('夜', '赛博', '酷', '潮', '街头', '先锋')):
        return ['dangerous_surreal', 'visceral_warmth', 'fate_tension', 'oceanic_weight']
    return ['fate_tension', 'radiant_euphoria', 'visceral_warmth', 'oceanic_weight']


def _load_runtime_pools(brief: str, cat: str) -> tuple[dict, dict, list[str], dict, list[str], bool]:
    """深层类型守卫读取知识库；任何子结构损坏（如列表替代字典）都优雅降级，绝不抛 AttributeError。"""
    gd = _as_dict(craft.grammar_data())
    lc = _as_dict(gd.get('lighting_craft'))
    raw_patterns = _as_dict(lc.get('portrait_sculpting_patterns'))
    valid_patterns = {str(k): str(v) for k, v in raw_patterns.items() if isinstance(k, str) and isinstance(v, str) and v.strip()}
    degraded = not valid_patterns
    patterns = valid_patterns if not degraded else dict(_FALLBACK_PATTERNS)

    wc = _as_dict(gd.get('wardrobe_craft'))
    raw_wp = _as_dict(wc.get('pillars'))
    wardrobe_pillars = [str(k) for k, v in raw_wp.items() if isinstance(k, str) and isinstance(v, str) and v.strip()] or [
        'architectural_silhouette', 'material_contrast', 'couture_details', 'thematic_elevation',
    ]
    raw_pb = _as_dict(gd.get('candid_pose_bank'))
    pose_bank = {k: v for k, v in raw_pb.items() if isinstance(v, dict)}
    light_recs = craft.recommend_lighting(brief, category=cat, limit=8) if not degraded else []
    light_ids = [x['id'] for x in light_recs if isinstance(x, dict) and x.get('id') in patterns]
    for pid in patterns:
        if pid not in light_ids:
            light_ids.append(pid)
    return gd, patterns, wardrobe_pillars, pose_bank, light_ids, degraded


def _reconcile_recipe(
    rec: dict,
    *,
    figure: bool,
    avoids: list[str],
    patterns: dict,
    pose_bank: dict,
    light_ids: list[str],
    angle_pool: list[tuple[str, str]],
    excluded_angles: list[str] | tuple[str, ...] = (),
    excluded_shots: list[str] | tuple[str, ...] = (),
    preferred_axis: str = '',
    freeze_existing: bool = False,
    orig_angle: str | None = None,
    orig_shot: str | None = None,
    orig_light: str | None = None,
) -> dict | None:
    """统一校验与依赖协调出口：覆盖互斥、用户排除、探索机制冲突，校验不通过绝不放行非法配方。"""
    out = deepcopy(rec)
    aid = str(out.get('angle_id') or '')
    sid = str(out.get('shot_id') or '')
    lid = str(out.get('light_id') or (light_ids[0] if light_ids else 'short_lighting'))
    orig_aid = aid if orig_angle is None else str(orig_angle)
    orig_sid = sid if orig_shot is None else str(orig_shot)
    orig_lid = lid if orig_light is None else str(orig_light)
    orig_origin = str(out.get('origin') or '')
    pk = _pick_pose_key(aid, sid, figure)

    def _chk(a_id: str, s_id: str, l_id: str, p_key: str, mech: str = '') -> str | None:
        return is_mutually_exclusive(
            a_id, s_id, l_id, p_key,
            figure=figure,
            summary_text=f"{_ANGLE_SHORT.get(a_id, a_id)} {_LIGHT_SHORT.get(l_id, l_id)} {mech} {patterns.get(l_id, '')}",
            avoids=avoids,
            excluded_angles=excluded_angles,
            excluded_shots=excluded_shots,
        )

    mech = str(out.get('mechanism') or '')
    # 若探索机制本身与当前目标/排除冲突，先在协调时剥离过期机制，避免“俯拍配超广角仰拍机制”
    if mech:
        mech_lk = detect_locked_composition(mech)
        mech_bad = (
            (mech_lk['angle_id'] and aid and mech_lk['angle_id'] != aid)
            or (mech_lk['shot_id'] and sid and mech_lk['shot_id'] != sid)
            or (mech_lk['angle_id'] in excluded_angles)
            or (mech_lk['shot_id'] in excluded_shots)
            or discovery._hits_avoid(mech, avoids)
        )
        if mech_bad:
            out.pop('mechanism', None)
            out.pop('discovery_card_id', None)
            if out.get('origin') == 'discovery_explore':
                out['origin'] = 'composed_remixed'
            mech = ''

    err = _chk(aid, sid, lid, pk, mech)
    all_angle_cands = list(dict.fromkeys([a for a, _ in angle_pool] + ['eye_level', 'worm_eye_low', 'high_angle', 'low_travel_vast', 'oblique_wall_skim', 'over_the_shoulder', 'telephoto_offcenter_env']))
    all_shot_cands = ['CU_MCU', 'MFS_FS', 'EWS_WS', 'ECU']

    if err:
        # 1. 若机位本身被排除或与新改景别冲突：优先迁到兼容且未被排除的机位
        if aid in excluded_angles or preferred_axis == 'shot':
            for cand_a in all_angle_cands:
                if cand_a in excluded_angles or cand_a == aid:
                    continue
                cand_s = sid if sid not in excluded_shots else _default_shot_for_angle(cand_a, excluded_shots)
                cand_pk = _pick_pose_key(cand_a, cand_s, figure)
                if not _chk(cand_a, cand_s, lid, cand_pk, mech):
                    aid, sid, pk = cand_a, cand_s, cand_pk
                    err = None
                    break
        # 2. 若景别被排除或与新改机位冲突：迁移景别
        if err and (sid in excluded_shots or preferred_axis in ('angle', 'both')):
            for cand_s in [_default_shot_for_angle(aid, excluded_shots)] + all_shot_cands:
                if cand_s in excluded_shots:
                    continue
                cand_pk = _pick_pose_key(aid, cand_s, figure)
                if not _chk(aid, cand_s, lid, cand_pk, mech):
                    sid, pk = cand_s, cand_pk
                    err = None
                    break
        # 3. 尝试只换兼容光型
        if err:
            for cand_l in light_ids:
                if not _chk(aid, sid, cand_l, pk, mech):
                    lid = cand_l
                    err = None
                    break
        # 4. 兜底全局合法扫描（严格遵守 excluded_angles / excluded_shots / avoids）
        if err:
            a_list = [aid] if (preferred_axis in ('angle', 'both') and aid not in excluded_angles) else [a for a in all_angle_cands if a not in excluded_angles]
            s_list = [sid] if (preferred_axis in ('shot', 'both') and sid not in excluded_shots) else [s for s in all_shot_cands if s not in excluded_shots]
            for cand_a in a_list:
                for cand_s in s_list:
                    cand_pk = _pick_pose_key(cand_a, cand_s, figure)
                    for cand_l in light_ids:
                        if not _chk(cand_a, cand_s, cand_l, cand_pk, ''):
                            aid, sid, lid, pk = cand_a, cand_s, cand_l, cand_pk
                            if mech:
                                out.pop('mechanism', None)
                                out.pop('discovery_card_id', None)
                                if out.get('origin') == 'discovery_explore':
                                    out['origin'] = 'composed_remixed'
                                mech = ''
                            err = None
                            break
                    if not err:
                        break
                if not err:
                    break
        if err:
            return None

    # 最终二次校验探索机制是否与协调后的 (aid, sid) 保持一致
    if out.get('mechanism'):
        mech_lk2 = detect_locked_composition(str(out['mechanism']))
        if (mech_lk2['angle_id'] and mech_lk2['angle_id'] != aid) or (mech_lk2['shot_id'] and mech_lk2['shot_id'] != sid):
            out.pop('mechanism', None)
            out.pop('discovery_card_id', None)
            if out.get('origin') == 'discovery_explore':
                out['origin'] = 'composed_remixed'

    mutated = (aid != orig_aid or sid != orig_sid or lid != orig_lid or str(out.get('origin') or '') != orig_origin)
    out['angle_id'] = aid
    out['shot_id'] = sid
    out['light_id'] = lid
    out['pose_key'] = pk
    if not figure:
        out['pose_move'] = ''
        out['wardrobe_pillar'] = ''
        out['wardrobe_detail'] = ''
    # 会话按轴冻结原则（2026-11-27 Grill 拍板）：未发生变更的轴永远保留冻结快照文案，绝不因知识库后续扩容漂移
    if (not freeze_existing) or (lid != orig_lid) or (not out.get('light_detail')):
        out['light_detail'] = str(patterns.get(lid, out.get('light_detail', _LIGHT_SHORT.get(lid, lid))))[:120]
    if figure and ((not freeze_existing) or (aid != orig_aid) or (sid != orig_sid) or (not out.get('pose_move'))):
        pose_entry = _as_dict(pose_bank.get(pk)) if pk else {}
        raw_moves = pose_entry.get('moves')
        pose_moves = [str(x) for x in raw_moves if isinstance(x, str) and x.strip()] if isinstance(raw_moves, list) else []
        out['pose_move'] = pose_moves[0] if pose_moves else str(out.get('pose_move', ''))
    if (not freeze_existing) or (aid != orig_aid) or (not out.get('physical_anchors')):
        anchors, avoid_rev = _physical_anchors_for(aid)
        out['physical_anchors'] = anchors or out.get('physical_anchors') or []
        out['avoid_reversal'] = avoid_rev or out.get('avoid_reversal') or []
    elif not out.get('avoid_reversal'):
        _, avoid_rev = _physical_anchors_for(aid)
        out['avoid_reversal'] = avoid_rev or []
    # 若协调后机位/景别/光型/来源发生变化，或原 option 文案残留旧机位/旧排除词/已剥离的探索头衔，立即同步重建 option 描述
    if out.get('id') != 'rcp-auto':
        opt_cur = str(out.get('option') or '')
        opt_lk = detect_locked_composition(opt_cur)
        stale_opt = (
            mutated
            or (opt_lk['angle_id'] and opt_lk['angle_id'] != aid)
            or (opt_lk['shot_id'] and opt_lk['shot_id'] != sid)
            or (opt_lk['angle_id'] in excluded_angles)
            or (opt_lk['shot_id'] in excluded_shots)
            or (opt_cur.startswith('探索破圈：') and out.get('origin') != 'discovery_explore')
        )
        if stale_opt or not opt_cur:
            a_short = _ANGLE_SHORT.get(aid, aid)
            l_short = _LIGHT_SHORT.get(lid, lid)
            tail = _WARDROBE_SHORT.get(str(out.get('wardrobe_pillar') or ''), '') or _COLOR_TONE_SHORT.get(str(out.get('color_engine') or ''), '')
            out['option'] = (f'{a_short} + {l_short}（{tail}）' if tail else f'{a_short} + {l_short}')[:46]
    return out


def _explore_card_compatible(exp_card: dict, locked: dict, avoids: list[str]) -> bool:
    """校验探索卡的视觉机制与当前锁定机位/景别、用户排除项、避雷红线是否物理兼容。"""
    text = f"{exp_card.get('title', '')} {exp_card.get('mechanism', '')}"
    if discovery._hits_avoid(text, avoids):
        return False
    card_lock = detect_locked_composition(text)
    if locked.get('angle_locked') and card_lock.get('angle_id') and card_lock['angle_id'] != locked['angle_id']:
        return False
    if locked.get('shot_locked') and card_lock.get('shot_id') and card_lock['shot_id'] != locked['shot_id']:
        return False
    if card_lock.get('angle_id') and card_lock['angle_id'] in (locked.get('excluded_angles') or ()):
        return False
    if card_lock.get('shot_id') and card_lock['shot_id'] in (locked.get('excluded_shots') or ()):
        return False
    return True


def compose_directions(
    brief: str,
    *,
    category: str = '',
    aspects: dict | None = None,
    max_options: int = 4,
    include_auto: bool = True,
) -> dict:
    """动态生成 2–4 套正交导演组合方向（机位×构图×光影×服装×色彩）与对应后台 Shot Recipe。"""
    cat = (category or '').strip() or dissect.classify_category(brief, '')
    raw_fig_text = brief + ' ' + str(_as_dict(_as_dict(aspects).get('主体')).get('value', ''))
    figure = is_figure_brief(raw_fig_text, cat)
    locked = detect_locked_composition(brief, aspects)
    avoids, avoid_err = discovery._active_avoids()
    excluded_angles = list(locked.get('excluded_angles') or [])
    excluded_shots = list(locked.get('excluded_shots') or [])

    gd, patterns, wardrobe_pillars, pose_bank, light_ids, degraded = _load_runtime_pools(brief, cat)
    wp_map = _as_dict(_as_dict(gd.get('wardrobe_craft')).get('pillars'))
    angle_pool = _pick_angle_pool(brief, cat, figure)
    color_pool = _pick_color_engines(brief)

    target_n = max(2, min(4, int(max_options or 4)))
    combo_slots = target_n - 1 if (include_auto and target_n >= 3) else target_n

    exp_card = None
    if not avoid_err:
        exp = discovery.exploration_brief(brief, cat, brief, limit=4)
        for cand in (exp.get('candidates') or []):
            if isinstance(cand, dict) and cand.get('origin') == 'discovery_pool' and _explore_card_compatible(cand, locked, avoids):
                exp_card = cand
                break

    recipes: list[dict] = []
    used_angles: set[str] = set()
    used_lights: set[str] = set()
    used_wardrobes: set[str] = set()

    if locked['angle_locked'] and locked['shot_locked']:
        base_angle_cands = [(locked['angle_id'], locked['shot_id'])]
    elif locked['angle_locked']:
        base_angle_cands = [(locked['angle_id'], _default_shot_for_angle(locked['angle_id'], excluded_shots))]
    elif locked['shot_locked']:
        base_angle_cands = [(a, locked['shot_id']) for a, _ in angle_pool if a not in excluded_angles]
    else:
        base_angle_cands = [(a, s) for a, s in angle_pool if a not in excluded_angles and s not in excluded_shots]
    if not base_angle_cands:
        fallback_a = next((a for a in ('eye_level', 'worm_eye_low', 'high_angle', 'oblique_wall_skim') if a not in excluded_angles), 'eye_level')
        fallback_s = locked['shot_id'] or _default_shot_for_angle(fallback_a, excluded_shots)
        base_angle_cands = [(fallback_a, fallback_s)]

    vary_angles = not locked['angle_locked']

    for slot in range(combo_slots):
        if slot == combo_slots - 1 and exp_card and len(recipes) >= 1:
            card_lk = detect_locked_composition(f"{exp_card.get('title', '')} {exp_card.get('mechanism', '')}")
            aid = locked['angle_id'] if locked['angle_locked'] else (card_lk['angle_id'] or next((a for a, _ in base_angle_cands if a not in used_angles), base_angle_cands[0][0]))
            sid = locked['shot_id'] if locked['shot_locked'] else (card_lk['shot_id'] or _default_shot_for_angle(aid, excluded_shots))
            for lid in light_ids:
                if lid in used_lights:
                    continue
                short_title = str(exp_card.get('title', '跨界破圈视角'))[:18]
                l_short = _LIGHT_SHORT.get(lid, lid)
                wp = wardrobe_pillars[slot % len(wardrobe_pillars)] if figure else ''
                ce = color_pool[slot % len(color_pool)]
                cand_rec = {
                    'id': f'rcp-exp-{exp_card["id"]}',
                    'origin': 'discovery_explore',
                    'option': f'探索破圈：{short_title} + {l_short}'[:44],
                    'angle_id': aid,
                    'shot_id': sid,
                    'light_id': lid,
                    'wardrobe_pillar': wp,
                    'wardrobe_detail': str(wp_map.get(wp, ''))[:110] if wp else '',
                    'color_engine': ce,
                    'mechanism': str(exp_card.get('mechanism', ''))[:140],
                    'discovery_card_id': exp_card['id'],
                }
                checked = _reconcile_recipe(
                    cand_rec, figure=figure, avoids=avoids, patterns=patterns, pose_bank=pose_bank,
                    light_ids=light_ids, angle_pool=angle_pool, excluded_angles=excluded_angles, excluded_shots=excluded_shots,
                )
                if checked and checked.get('origin') == 'discovery_explore' and checked['light_id'] not in used_lights and (not vary_angles or checked['angle_id'] not in used_angles):
                    used_lights.add(checked['light_id'])
                    used_angles.add(checked['angle_id'])
                    recipes.append(checked)
                    break
            if len(recipes) == slot + 1:
                continue

        picked = None
        for aid, sid in base_angle_cands:
            if vary_angles and aid in used_angles:
                continue
            for lid in light_ids:
                if lid in used_lights:
                    continue
                pk = _pick_pose_key(aid, sid, figure)
                wp = next((w for w in wardrobe_pillars if w not in used_wardrobes), wardrobe_pillars[0]) if figure else ''
                ce = color_pool[slot % len(color_pool)]
                a_short = locked['angle_label'] if locked['angle_locked'] else _ANGLE_SHORT.get(aid, aid)
                l_short = _LIGHT_SHORT.get(lid, lid)
                w_short = _WARDROBE_SHORT.get(wp, '')
                c_short = _COLOR_TONE_SHORT.get(ce, '')
                if locked['angle_locked']:
                    opt_txt = f'{l_short} + {w_short or c_short}'
                else:
                    tail = w_short if (figure and slot % 2 == 0) else c_short
                    opt_txt = f'{a_short} + {l_short}（{tail}）' if tail else f'{a_short} + {l_short}'
                if is_mutually_exclusive(
                    aid, sid, lid, pk, figure=figure,
                    summary_text=opt_txt + ' ' + str(patterns.get(lid, '')),
                    avoids=avoids, excluded_angles=excluded_angles, excluded_shots=excluded_shots,
                ):
                    continue
                raw_rec = {
                    'id': 'rcp-' + hashlib.sha1(f'{aid}|{sid}|{lid}|{wp}|{ce}'.encode('utf-8')).hexdigest()[:6],
                    'origin': 'fallback_degraded' if degraded else 'composed',
                    'option': opt_txt[:46],
                    'angle_id': aid,
                    'shot_id': sid,
                    'light_id': lid,
                    'pose_key': pk,
                    'wardrobe_pillar': wp,
                    'wardrobe_detail': str(wp_map.get(wp, ''))[:110] if wp else '',
                    'color_engine': ce,
                }
                checked = _reconcile_recipe(
                    raw_rec, figure=figure, avoids=avoids, patterns=patterns, pose_bank=pose_bank,
                    light_ids=light_ids, angle_pool=angle_pool, excluded_angles=excluded_angles, excluded_shots=excluded_shots,
                )
                if checked:
                    picked = checked
                    used_angles.add(checked['angle_id'])
                    used_lights.add(checked['light_id'])
                    if wp:
                        used_wardrobes.add(wp)
                    break
            if picked:
                break
        if picked:
            recipes.append(picked)

    if include_auto and len(recipes) >= 2 and len(recipes) < target_n:
        primary = recipes[0]
        alt = recipes[1]
        auto_rec = deepcopy(primary)
        auto_rec.update({
            'id': 'rcp-auto',
            'origin': 'hex_auto',
            'option': '交给 HEX 自主安排（外部给 A+B 双版，本机先出 A 可补 B）',
            'ab_auto': True,
            'alt_recipe': {
                'id': alt['id'],
                'origin': alt.get('origin', 'composed'),
                'option': alt.get('option', ''),
                'angle_id': alt['angle_id'],
                'shot_id': alt['shot_id'],
                'light_id': alt['light_id'],
                'light_detail': alt.get('light_detail', ''),
                'pose_key': alt.get('pose_key', ''),
                'pose_move': alt.get('pose_move', ''),
                'wardrobe_pillar': alt.get('wardrobe_pillar', ''),
                'wardrobe_detail': alt.get('wardrobe_detail', ''),
                'color_engine': alt.get('color_engine', ''),
                'physical_anchors': alt.get('physical_anchors', []),
                'avoid_reversal': alt.get('avoid_reversal', []),
                **({'mechanism': alt['mechanism']} if alt.get('mechanism') else {}),
                **({'discovery_card_id': alt['discovery_card_id']} if alt.get('discovery_card_id') else {}),
            },
        })
        recipes.append(auto_rec)

    q_aspect = '风格' if locked['angle_locked'] else '构图'
    if locked['angle_locked']:
        locked_desc = ' / '.join(x for x in (locked['angle_label'], locked['shot_label']) if x) or '你指定的构图'
        q_text = f'已锁定「{locked_desc}」，光影与造型组合更偏哪种大片效果？'
        q_why = '构图已按你要求锁定；这一题直接定光影、服装设计感与色彩氛围组合，选定后贯穿搜图、起草与审片'
        feeds = ['光', '服装', '色彩']
    elif locked['shot_locked']:
        q_text = f'已锁定「{locked["shot_label"]}」景别，想配哪种机位与光影组合？'
        q_why = '景别已按你要求锁定；每项已做好无冲突的机位透视、光型与色调配对，选定即锁定本轮配方单'
        feeds = ['构图', '机位/透视', '光', '服装', '色彩']
    else:
        q_text = '这组画面想要哪种导演构图与光影组合？'
        q_why = '每项已把机位透视、光型、造型与色调做好无冲突配对，选定即锁定本轮画面配方单'
        feeds = ['构图', '机位/透视', '光', '服装', '色彩']

    question = {
        'aspect': q_aspect,
        'q': q_text,
        'options': [r['option'] for r in recipes],
        'why': q_why,
        'feeds': feeds,
        'recipe_ids': [r['id'] for r in recipes],
    }
    return {
        'category': cat,
        'composition_locked': locked,
        'question': question,
        'recipes': recipes,
        **({'knowledge_unavailable': True} if degraded else {}),
        **({'avoid_unavailable': avoid_err} if avoid_err else {}),
    }


def _snapshot_id(snap: dict) -> str:
    if isinstance(snap.get('snapshot_id'), str) and snap['snapshot_id']:
        return snap['snapshot_id']
    rows = [
        f"{r.get('id', '')}|{r.get('angle_id', '')}|{r.get('shot_id', '')}|{r.get('light_id', '')}|{r.get('color_engine', '')}"
        for r in (snap.get('recipes') or []) if isinstance(r, dict)
    ]
    raw = f"{snap.get('user_msg_count', '')}|{snap.get('category', '')}|" + ';'.join(rows)
    return 'snap-' + hashlib.sha1(raw.encode('utf-8')).hexdigest()[:10]


def record_offered_recipes(s: dict, comp: dict) -> None:
    """把本轮展示给用户的完整配方快照冻结在会话中（含消息游标与唯一 snapshot_id），供后续轮次精确还原。"""
    recipes = comp.get('recipes') or []
    if not recipes or not isinstance(s, dict):
        return
    snaps = s.setdefault('recipe_snapshots', [])
    user_msg_count = sum(1 for m in (s.get('messages') or []) if isinstance(m, dict) and m.get('role') == 'user')
    new_snap = {
        'user_msg_count': user_msg_count,
        'category': comp.get('category', ''),
        'composition_locked': deepcopy(comp.get('composition_locked') or {}),
        'recipes': deepcopy(recipes),
    }
    new_snap['snapshot_id'] = _snapshot_id(new_snap)
    if snaps and _snapshot_id(snaps[-1]) == new_snap['snapshot_id']:
        return
    snaps.append(new_snap)
    if len(snaps) > 6:
        del snaps[:-6]


def _split_pick_clauses(text: str) -> list[str]:
    """按标点与转折拆分选择分句，保留问号在分句末以识别疑问句，绝不把版本号（如 2.1）拆裂。"""
    parts = [p.strip() for p in re.split(r'[，,。;；!！\n]+|(?<!\d)\.(?=\s|$)|(?=(?:但是|不过|可是|而是|现在|改选|换成|改为))', nfkc(text)) if p.strip()]
    return parts or [nfkc(text).strip()]


def _match_recipe_in_text(text: str, recipes: list[dict], *, allow_ordinal: bool = True) -> tuple[dict | None, int, list[str]]:
    """在一段文本内按分句倒序匹配用户最新有效肯定选择；拒绝否定句、疑问句与模型/画幅数字误匹配。"""
    if not text or not recipes:
        return None, -1, []
    clauses = _split_pick_clauses(text)
    for cl_idx in range(len(clauses) - 1, -1, -1):
        cl = clauses[cl_idx]
        if _HIST_CLAUSE_RX.search(cl) or _QUESTION_PICK_RX.search(cl):
            continue
        if _NEG_PICK_RX.search(cl):
            # 仅在整句/分句明显在否定选择时跳过该分句（如“不要第二个”）
            continue
        c_cl = compact(cl)
        for r in recipes:
            if r.get('id') and r['id'] in cl:
                return r, cl_idx, clauses
        for r in recipes:
            opt_c = compact(r.get('option', ''))
            if opt_c and len(opt_c) >= 6 and (opt_c in c_cl or opt_c[:10] in c_cl or (len(c_cl) >= 6 and c_cl in opt_c)):
                return r, cl_idx, clauses
        if _AUTO_PICK_RX.search(cl):
            auto_r = next((r for r in recipes if r.get('id') == 'rcp-auto' or r.get('origin') == 'hex_auto'), None)
            if auto_r:
                return auto_r, cl_idx, clauses
        if allow_ordinal and not _NON_PICK_CONTEXT_RX.search(cl):
            matches = list(_EXPLICIT_ORDINAL_RX.finditer(cl))
            if matches:
                tok = next((g for g in matches[-1].groups() if g), '').casefold()
                idx = _ORDINAL_MAP.get(tok)
                if idx and 1 <= idx <= len(recipes):
                    return recipes[idx - 1], cl_idx, clauses
            sm = _STANDALONE_ORDINAL_RX.fullmatch(cl)
            if sm:
                idx = _ORDINAL_MAP.get(sm.group(1).casefold())
                if idx and 1 <= idx <= len(recipes):
                    return recipes[idx - 1], cl_idx, clauses
    # 特征词重合兜底（仅对肯定非疑问分句生效，且禁止匹配非选择模型/画幅语句）
    pos_clauses = [
        (i, c) for i, c in enumerate(clauses)
        if not _HIST_CLAUSE_RX.search(c) and not _QUESTION_PICK_RX.search(c) and not _NEG_PICK_RX.search(c) and not _NON_PICK_CONTEXT_RX.search(c)
    ]
    if not pos_clauses:
        return None, -1, clauses
    pos_text = ' '.join(c for _, c in pos_clauses)
    c_pos = compact(pos_text)
    best, best_score = None, 0
    for r in recipes:
        score = 0
        for tok in (
            _ANGLE_SHORT.get(r.get('angle_id', ''), '')[:6],
            _LIGHT_SHORT.get(r.get('light_id', ''), '')[:6],
            '探索破圈' if r.get('origin') == 'discovery_explore' else '',
            '自主安排' if r.get('origin') == 'hex_auto' else '',
        ):
            if tok and compact(tok) in c_pos:
                score += 2
        if score > best_score:
            best_score = score
            best = r
    return best, (pos_clauses[-1][0] if best else -1), clauses


def resolve_active_recipe(s: dict) -> dict | None:
    """精确还原当前会话激活的 Shot Recipe：严格绑定快照游标、同句/后续改轴、B 配方与统一互斥校验。"""
    brief = str(s.get('brief') or '')
    user_msgs = [str(m.get('text') or '') for m in (s.get('messages') or []) if isinstance(m, dict) and m.get('role') == 'user']
    snaps = s.get('recipe_snapshots') or []

    if snaps:
        snap = snaps[-1]
        recipes = snap.get('recipes') or []
        cat = snap.get('category') or dissect.classify_category(brief, '')
        cur_snap_id = _snapshot_id(snap)
        snap_start = snap.get('user_msg_count')
        if not isinstance(snap_start, int):
            snap_start = 1 if len(user_msgs) > 1 else 0
    else:
        _, prof, _ = hosts.resolve_effective(s.get('host', ''), s.get('ask_tool'))
        cap = min(5, (prof.get('native') or {}).get('max_options', 4)) if prof['mode'] == 'native' else 4
        comp = compose_directions(brief, aspects=s.get('aspects') or {}, max_options=cap, include_auto=True)
        recipes = comp.get('recipes') or []
        cat = comp.get('category') or dissect.classify_category(brief, '')
        snap_start = 1 if len(user_msgs) > 1 else 0
        if recipes:
            record_offered_recipes(s, comp)
        cur_snap_id = _snapshot_id(s['recipe_snapshots'][-1]) if s.get('recipe_snapshots') else ''
    if not recipes:
        return None

    # 若本会话已有同快照冻结结果，且无任何新增用户消息与构图/风格要素改动，直接原样返回冻结配方，绝不重查实时知识库导致漂移
    a_dict = _as_dict(s.get('aspects'))
    aspects_sig = '|'.join(f"{k}:{_as_dict(a_dict.get(k)).get('value', '')}" for k in ('构图', '景别', '机位', '视角', '风格', '主体'))
    prev_active = s.get('active_recipe')
    if (
        isinstance(prev_active, dict)
        and prev_active.get('snapshot_id') == cur_snap_id
        and prev_active.get('applied_msg_count') == len(user_msgs)
        and prev_active.get('applied_aspects_sig') == aspects_sig
    ):
        frozen_out = deepcopy(prev_active)
        if frozen_out.get('ab_auto') and isinstance(frozen_out.get('alt_recipe'), dict):
            is_local_route = _as_dict(s.get('route')).get('kind') == 'comfyui'
            frozen_out['ab_plan'] = (
                '本机出图默认先按主配方出 A 稿交付；B 配方（alt_recipe）已就绪，用户想对比时再补出 B'
                if is_local_route else
                '外部给提示词直接交付 A 主配方 + B 备选（alt_recipe）双版；若改走本机出图则默认先出 A、想对比再补出 B'
            )
            s['active_recipe'] = deepcopy(frozen_out)
        return frozen_out

    chosen = None
    chosen_msg_idx = -1
    chosen_cl_idx = -1
    chosen_clauses: list[str] = []

    # 1. 仅扫描当前快照游标之后的用户消息（绝不让旧快照的“第二个”污染新快照）
    for idx in range(len(user_msgs) - 1, max(-1, snap_start - 1), -1):
        hit, cl_idx, clauses = _match_recipe_in_text(user_msgs[idx], recipes, allow_ordinal=True)
        if hit:
            chosen, chosen_msg_idx, chosen_cl_idx, chosen_clauses = hit, idx, cl_idx, clauses
            break

    # 2. 若游标后消息里没有直接选项回复，检查宿主写入 aspects['构图'/'风格'] 的已选文案
    if chosen is None:
        a = _as_dict(s.get('aspects'))
        for k in ('构图', '风格'):
            v = str(_as_dict(a.get(k)).get('value') or '')
            if v:
                hit, _, _ = _match_recipe_in_text(v, recipes, allow_ordinal=False)
                if hit:
                    chosen = hit
                    chosen_msg_idx = snap_start - 1
                    break

    # 3. 兜底仅在同快照身份（snapshot_id）匹配时沿用 active_recipe，严禁旧快照借同名 ID 穿透新快照
    if chosen is None:
        prev = s.get('active_recipe')
        recipe_ids = {r.get('id') for r in recipes}
        if isinstance(prev, dict) and prev.get('snapshot_id') == cur_snap_id and prev.get('id') in recipe_ids:
            chosen = prev
        else:
            chosen = recipes[0]
        chosen_msg_idx = snap_start - 1

    out = deepcopy(chosen)

    # 4. 收集同句后续改轴分句（如“第一个，把景别改成大远景”）+ 选定之后的全部用户消息
    post_texts: list[str] = []
    if chosen_msg_idx >= 0 and chosen_cl_idx >= 0 and chosen_cl_idx + 1 < len(chosen_clauses):
        opt_c = compact(chosen.get('option', ''))
        tail_parts = [c for c in chosen_clauses[chosen_cl_idx + 1:] if not (opt_c and compact(c) and compact(c) in opt_c)]
        if tail_parts:
            post_texts.append('，'.join(tail_parts))
    if chosen_msg_idx + 1 < len(user_msgs):
        post_texts.extend(user_msgs[chosen_msg_idx + 1:])

    latest_angle, latest_shot = '', ''
    excl_angles: list[str] = []
    excl_shots: list[str] = []

    # 先吸收初始开场需求中的排除约束（如“不要俯拍”）
    lk_init = detect_locked_composition(brief, s.get('aspects') or {})
    for ea in lk_init['excluded_angles']:
        if ea not in excl_angles:
            excl_angles.append(ea)
    for es in lk_init['excluded_shots']:
        if es not in excl_shots:
            excl_shots.append(es)

    for msg in post_texts:
        lk = detect_locked_composition(msg)
        for ea in lk['excluded_angles']:
            if ea not in excl_angles:
                excl_angles.append(ea)
            if latest_angle == ea:
                latest_angle = ''
        for es in lk['excluded_shots']:
            if es not in excl_shots:
                excl_shots.append(es)
            if latest_shot == es:
                latest_shot = ''
        if lk['angle_id']:
            latest_angle = lk['angle_id']
            if latest_angle in excl_angles:
                excl_angles.remove(latest_angle)
        if lk['shot_id']:
            latest_shot = lk['shot_id']
            if latest_shot in excl_shots:
                excl_shots.remove(latest_shot)

    preferred = ''
    if latest_angle and latest_shot:
        preferred = 'both'
    elif latest_shot and latest_shot != out.get('shot_id'):
        preferred = 'shot'
    elif latest_angle and latest_angle != out.get('angle_id'):
        preferred = 'angle'

    snap_orig_angle = str(out.get('angle_id') or '')
    snap_orig_shot = str(out.get('shot_id') or '')
    snap_orig_light = str(out.get('light_id') or '')
    if latest_angle:
        out['angle_id'] = latest_angle
    if latest_shot:
        out['shot_id'] = latest_shot

    raw_fig_text = brief + ' ' + str(_as_dict(_as_dict(s.get('aspects')).get('主体')).get('value', ''))
    figure = is_figure_brief(raw_fig_text, cat)
    avoids, _ = discovery._active_avoids()
    _, patterns, _, pose_bank, light_ids, _ = _load_runtime_pools(brief, cat)
    angle_pool = _pick_angle_pool(brief, cat, figure)

    reconciled = _reconcile_recipe(
        out, figure=figure, avoids=avoids, patterns=patterns, pose_bank=pose_bank,
        light_ids=light_ids, angle_pool=angle_pool,
        excluded_angles=excl_angles, excluded_shots=excl_shots,
        preferred_axis=preferred,
        freeze_existing=True,
        orig_angle=snap_orig_angle, orig_shot=snap_orig_shot, orig_light=snap_orig_light,
    )
    if reconciled is None:
        # 校验无法找到任何合法组合时绝不放行非法配方
        return None
    out = reconciled

    # 5. 若为自主安排双配方，B 配方（alt_recipe）同样必须服从新锁定与全部排除约束
    if out.get('ab_auto') and isinstance(out.get('alt_recipe'), dict):
        alt_in = deepcopy(out['alt_recipe'])
        alt_orig_angle = str(alt_in.get('angle_id') or '')
        alt_orig_shot = str(alt_in.get('shot_id') or '')
        alt_orig_light = str(alt_in.get('light_id') or '')
        if latest_angle:
            alt_in['angle_id'] = latest_angle
        if latest_shot:
            alt_in['shot_id'] = latest_shot
        alt_excl_angles = list(excl_angles)
        if not latest_angle and out['angle_id'] not in alt_excl_angles:
            alt_excl_angles.append(out['angle_id'])
        alt_rec = _reconcile_recipe(
            alt_in, figure=figure, avoids=avoids, patterns=patterns, pose_bank=pose_bank,
            light_ids=[l for l in light_ids if l != out['light_id']] + [out['light_id']],
            angle_pool=angle_pool,
            excluded_angles=alt_excl_angles, excluded_shots=excl_shots,
            preferred_axis=preferred,
            freeze_existing=True,
            orig_angle=alt_orig_angle, orig_shot=alt_orig_shot, orig_light=alt_orig_light,
        )
        if alt_rec is None:
            alt_rec = _reconcile_recipe(
                alt_in, figure=figure, avoids=avoids, patterns=patterns, pose_bank=pose_bank,
                light_ids=[l for l in light_ids if l != out['light_id']] + [out['light_id']],
                angle_pool=angle_pool,
                excluded_angles=excl_angles, excluded_shots=excl_shots,
                preferred_axis=preferred,
                freeze_existing=True,
                orig_angle=alt_orig_angle, orig_shot=alt_orig_shot, orig_light=alt_orig_light,
            )
        if alt_rec is not None:
            out['alt_recipe'] = alt_rec
            is_local_route = _as_dict(s.get('route')).get('kind') == 'comfyui'
            out['ab_plan'] = (
                '本机出图默认先按主配方出 A 稿交付；B 配方（alt_recipe）已就绪，用户想对比时再补出 B'
                if is_local_route else
                '外部给提示词直接交付 A 主配方 + B 备选（alt_recipe）双版；若改走本机出图则默认先出 A、想对比再补出 B'
            )
        else:
            out.pop('alt_recipe', None)
            out.pop('ab_plan', None)

    out['snapshot_id'] = cur_snap_id
    out['applied_msg_count'] = len(user_msgs)
    out['applied_aspects_sig'] = aspects_sig
    out['taste_rule'] = '组合套餐仅锁定本轮配方，不直接拆分写入长期口味库 taste.json'
    s['active_recipe'] = deepcopy(out)
    return out


def _parse_remix_clauses(text: str, *, default_to_change: bool = False) -> tuple[list[str], list[str]]:
    """共享分句顺序解析器：优先识别「不要改/别动」和保留分句，按先后顺序覆盖状态。"""
    clauses = [c.strip() for c in _CLAUSE_SPLIT_RX.split(nfkc(text or '')) if c.strip()]
    axis_state: dict[str, str] = {}
    order: list[str] = []
    for cl in clauses:
        hits = [axis for axis, rx in _REMIX_AXIS_RX if rx.search(cl)]
        if not hits:
            continue
        if _NO_CHANGE_RX.search(cl):
            state = 'keep'
        else:
            is_change = bool(_CHANGE_CLAUSE_RX.search(cl))
            is_keep = bool(_KEEP_CLAUSE_RX.search(cl)) and not is_change
            if is_keep:
                state = 'keep'
            elif is_change or default_to_change:
                state = 'change'
            else:
                state = 'change'
        for ax in hits:
            axis_state[ax] = state
            if ax not in order:
                order.append(ax)
    changed = [ax for ax in order if axis_state.get(ax) == 'change']
    kept = [ax for ax in order if axis_state.get(ax) == 'keep']
    return changed, kept


def single_axis_remix_plan(recipe: dict | None, user_text: str) -> dict | None:
    """按分句时间顺序解析保留/修改轴：处理「不要改 X」「不喜欢 X」、后句覆盖、超两轴转完整修订。"""
    if not recipe or not user_text:
        return None
    changed, _ = _parse_remix_clauses(user_text, default_to_change=False)
    if not changed:
        return None
    all_axes = ('构图/机位', '光影', '服装', '色彩', '姿势/神态')
    locked = [ax for ax in all_axes if ax not in changed]
    if len(changed) > 2:
        return {
            'mode': 'full_revision',
            'change_axes': changed,
            'keep_locked_axes': locked,
            'active_recipe_id': recipe.get('id', ''),
            'how': (
                f"本轮同时修改 {len(changed)} 个维度（{'、'.join(changed)}），转为完整重构修订；"
                f"保留未变动轴（{'、'.join(locked) if locked else '无'}）。"
            ),
        }
    return {
        'mode': 'single_axis_remix',
        'change_axes': changed,
        'keep_locked_axes': locked,
        'active_recipe_id': recipe.get('id', ''),
        'how': f"仅替换「{'、'.join(changed)}」轴，原样锁死「{'、'.join(locked)}」对应的上一版已成立设定，严禁连带漂移。",
    }


def auto_redo_remix_plan(recipe: dict | None, problems: list | None, keep: list | None = None) -> dict | None:
    """自动返工（auto_redo）专用：分句解析 problems 与 keep，保留句绝不误解锁为修改轴。"""
    if not recipe or not problems:
        return None
    prob_texts: list[str] = []
    for p in problems:
        if isinstance(p, str):
            prob_texts.append(p)
        elif isinstance(p, dict):
            prob_texts.append('；'.join(str(p.get(k, '')) for k in ('fix', 'note', 'check', 'what', 'effect') if p.get(k)))
    keep_texts: list[str] = []
    for k in (keep or []):
        if isinstance(k, str):
            keep_texts.append(k)
        elif isinstance(k, dict):
            keep_texts.append('；'.join(str(k.get(f, '')) for f in ('what', 'note', 'check') if k.get(f)))

    changed, _ = _parse_remix_clauses('；'.join(prob_texts), default_to_change=True)
    if not changed:
        return None
    all_axes = ('构图/机位', '光影', '服装', '色彩', '姿势/神态')
    locked = [ax for ax in all_axes if ax not in changed]
    keep_joined = nfkc(' '.join(keep_texts))
    explicit_keep = [ax for ax, rx in _REMIX_AXIS_RX if rx.search(keep_joined) and ax not in changed]
    if len(changed) > 2:
        return {
            'mode': 'full_revision',
            'source': 'auto_redo',
            'change_axes': changed,
            'keep_locked_axes': locked,
            'active_recipe_id': recipe.get('id', ''),
            'how': f"自动返工涉及 {len(changed)} 个失败维度（{'、'.join(changed)}），转为完整重做并尽量保留（{'、'.join(explicit_keep or locked) or '无'}）。",
        }
    return {
        'mode': 'single_axis_remix',
        'source': 'auto_redo',
        'change_axes': changed,
        'keep_locked_axes': locked,
        'active_recipe_id': recipe.get('id', ''),
        'how': f"自动返工仅修正「{'、'.join(changed)}」失败项，原样锁死「{'、'.join(locked)}」已成立设定。",
    }


def _has_confirmed_render(sess: dict) -> bool:
    """确认成片门槛：已 confirm 且存在绑定到「当前已确认草稿」的已完成成图回执（旧草稿历史回执与纯文字草稿确认均不算成片）。"""
    if not isinstance(sess, dict) or not sess.get('confirmed'):
        return False
    conf = _as_dict(sess.get('confirmed'))
    conf_idx = conf.get('draft')
    drafts = sess.get('drafts') if isinstance(sess.get('drafts'), list) else []
    conf_draft = drafts[conf_idx] if isinstance(conf_idx, int) and 0 <= conf_idx < len(drafts) and isinstance(drafts[conf_idx], dict) else None
    conf_hash = str(conf_draft.get('hash') or '') if conf_draft else ''
    conf_draft_id = str(conf_draft.get('draft_id') or '') if conf_draft else ''

    def _matches_confirmed_draft(item: dict) -> bool:
        if not conf_draft:
            # 无 drafts 列表的最小会话：若回执显式带 draft_index 且与 conf_idx 不符，拒绝；否则放行
            if item.get('draft_index') is not None and conf_idx is not None and item.get('draft_index') != conf_idx:
                return False
            return True
        item_hash = str(item.get('draft_hash') or item.get('hash') or '')
        item_did = str(item.get('draft_id') or '')
        item_idx = item.get('draft_index')
        if item_hash:
            return bool(conf_hash and item_hash == conf_hash)
        if item_did:
            return bool(conf_draft_id and item_did == conf_draft_id)
        if isinstance(item_idx, int):
            return item_idx == conf_idx
        return False

    matched_receipt_ids: set[str] = set()
    for r in (sess.get('receipts') or []):
        if isinstance(r, dict) and r.get('status') == 'completed' and (r.get('artifacts') or r.get('image')) and _matches_confirmed_draft(r):
            if r.get('id'):
                matched_receipt_ids.add(str(r['id']))
            return True
    for o in (sess.get('outcomes') or []):
        if isinstance(o, dict) and o.get('status') == 'completed' and (o.get('artifacts') or o.get('image')) and _matches_confirmed_draft(o):
            return True
    gen = _as_dict(sess.get('generation'))
    if (gen.get('image') or gen.get('artifacts')) and _matches_confirmed_draft(gen):
        return True
    if not conf_draft:
        for rv in (sess.get('reviews') or []):
            if isinstance(rv, dict) and rv.get('verdict') == 'pass' and rv.get('receipt') and (not matched_receipt_ids or str(rv['receipt']) in matched_receipt_ids):
                return True
    return False


def _session_order_key(sess: dict, fallback_name: str = '') -> tuple[str, str]:
    """按逻辑确认/创建顺序排序（不受文件重存 mtime 扰动）：优先 confirmed.at → created → session id 时间戳。"""
    conf = _as_dict(sess.get('confirmed'))
    conf_at = str(conf.get('at') or '')
    created = str(sess.get('created') or '')
    sid = str(sess.get('id') or fallback_name)
    m = re.match(r'hx-(\d{8}-\d{6})', sid)
    sid_ts = m.group(1) if m else ''
    primary = conf_at or created or sid_ts
    return (primary, sid)


def repeated_preference_offer(s: dict, min_sessions: int = 2) -> dict | None:
    """只读扫描近期连续确认成片会话：按逻辑时间倒序，仅在连续 ≥2 次确认成片偏爱同一机位/光型时提议经 learn 确认写入（绝不自动写 taste.json）。"""
    if not _has_confirmed_render(s):
        return None
    if _as_dict(s.get('memory_scope')).get('session_only'):
        return None
    cur_r = s.get('active_recipe')
    if not isinstance(cur_r, dict):
        return None
    cur_id = str(s.get('id') or '')
    cur_angle = str(cur_r.get('angle_id') or '')
    cur_light = str(cur_r.get('light_id') or '')
    if not cur_angle and not cur_light:
        return None

    angle_streak = 1 if cur_angle else 0
    light_streak = 1 if cur_light else 0
    angle_open = bool(cur_angle)
    light_open = bool(cur_light)

    sess_dir = store.home() / 'sessions'
    if sess_dir.is_dir():
        try:
            raw_files = list(sess_dir.glob('hx-*.json'))
        except OSError:
            raw_files = []
        prior_sessions: list[tuple[tuple[str, str], dict]] = []
        cur_order = _session_order_key(s, cur_id)
        for p in raw_files:
            data = store.read_json(p, None)
            if not isinstance(data, dict) or not _has_confirmed_render(data):
                continue
            if _as_dict(data.get('memory_scope')).get('session_only'):
                continue
            sid = str(data.get('id') or p.stem)
            if sid == cur_id:
                continue
            ok_key = _session_order_key(data, p.stem)
            if cur_order[0] and ok_key[0] and ok_key > cur_order:
                continue
            prior_sessions.append((ok_key, data))
        prior_sessions.sort(key=lambda item: item[0], reverse=True)
        for _, data in prior_sessions[:15]:
            if not angle_open and not light_open:
                break
            rec = data.get('active_recipe')
            if not isinstance(rec, dict):
                angle_open = False
                light_open = False
                break
            if angle_open:
                if rec.get('angle_id') == cur_angle:
                    angle_streak += 1
                else:
                    angle_open = False
            if light_open:
                if rec.get('light_id') == cur_light:
                    light_streak += 1
                else:
                    light_open = False

    existing_txt = ''
    try:
        td = taste.read_data()
        existing_txt = ' '.join(
            str(e.get('text', '')) for e in (td.get('entries') or [])
            if isinstance(e, dict) and e.get('status', 'active') == 'active'
        )
    except Exception:  # noqa: BLE001
        existing_txt = ''

    candidates: list[tuple[int, str, str, str]] = []
    if cur_light and light_streak >= min_sessions:
        lbl = _LIGHT_SHORT.get(cur_light, cur_light)
        if lbl not in existing_txt and cur_light not in existing_txt:
            candidates.append((light_streak, '光影', cur_light, lbl))
    if cur_angle and angle_streak >= min_sessions:
        lbl = _ANGLE_SHORT.get(cur_angle, cur_angle)
        if lbl not in existing_txt and cur_angle not in existing_txt:
            candidates.append((angle_streak, '构图/机位', cur_angle, lbl))
    if not candidates:
        return None
    candidates.sort(key=lambda x: -x[0])
    cnt, axis, rid, label = candidates[0]
    return {
        'axis': axis,
        'id': rid,
        'label': label,
        'count': cnt,
        'say': f'你连续 {cnt} 次确认成片都偏爱「{label}」，交付后可问一句要不要通过 learn 记成长期口味（仅用户明确肯定后才写入）。',
    }
