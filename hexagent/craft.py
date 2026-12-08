"""box-opt：手法库——把用户的感觉词（张力、氛围感、高级感……）翻成看得见的手法，在合适的步骤递给宿主（next.craft）。

用户 2026-11-11 的要求：用户只会说“要有张力”，说不出透视、光影、动作；HEX 要像有经验的摄影师/画师那样，
自己把感觉词翻成机位、光、动作、构图、色彩，写进提示词，出图后按同一组手法自检。
只作建议，不拒收（用户决定 c）；人物比例的检查项另由 harness 并进自检清单。
内容来源见 knowledge/craft.json 的 sources（调研报告 /workspace/hex-craft-research/REPORT.md）。
"""
from __future__ import annotations

import json
import re
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

from .text import nfkc

PATH = Path(__file__).resolve().parent / 'knowledge' / 'craft.json'
GRAMMAR_PATH = Path(__file__).resolve().parent / 'knowledge' / 'visual_grammar.json'
POSE_ANGLE_PATH = Path(__file__).resolve().parent / 'knowledge' / 'pose_angle_recipes.json'
LEVER_NAMES = {'camera': '机位/透视', 'light': '光', 'action': '动作/姿势', 'composition': '构图', 'color': '色彩'}
MODEL_KEYS = {'gpt-image': 'codex-builtin', 'qwen-image': 'qwen-image', 'krea': 'krea', 'moss': 'moss'}


@lru_cache(maxsize=1)
def data() -> dict:
    return json.loads(PATH.read_text(encoding='utf-8'))


@lru_cache(maxsize=1)
def grammar_data() -> dict:
    """读取视觉语法词典；缺失或损坏时安全回退空字典，不抛未捕获异常。"""
    try:
        value = json.loads(GRAMMAR_PATH.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


@lru_cache(maxsize=1)
def pose_angle_data() -> dict:
    """读取离线摄影词典；缺失或损坏时不影响原有手法建议。"""
    _indexed_rows.cache_clear()
    try:
        value = json.loads(POSE_ANGLE_PATH.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(value, dict) or value.get('format') != 'hexagent.pose_angle_recipes.v1':
        return {}
    for key in ('camera_angles', 'composition_recipes', 'safe_poses'):
        rows = value.get(key)
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            return {}
        text_fields = {
            'camera_angles': ('id', 'category', 'name_en', 'name_zh'),
            'composition_recipes': ('slug', 'name', 'principle'),
            'safe_poses': ('id', 'class_cn', 'name_cn', 'name_en', 'desc_en'),
        }[key]
        if any(not isinstance(row.get(field), str) for row in rows for field in text_fields):
            return {}
        if key == 'camera_angles' and any(
            not isinstance(row.get(field), list) or any(not isinstance(term, str) for term in row[field])
            for row in rows for field in ('prompt_terms', 'physical_anchors', 'avoid_reversal')
        ):
            return {}
    return value


_POSE_ANGLE_CUES = {
    'high_angle': ('俯拍', '俯视', '高机位', '高角度', 'high angle', 'bird eye', "bird's eye", 'birds eye', 'top down', 'overhead', 'aerial'),
    'low_angle': ('仰拍', '仰视', '低机位', '低仰', '贴地', 'low angle', 'worm eye', "worm's eye", 'worms eye', 'ground level', 'low perspective'),
    'top_down': ('顶视', '垂直俯拍', '鸟瞰', '上帝视角', 'bird eye', "bird's eye", 'birds eye', 'top down', 'overhead', 'aerial'),
    'close_up': ('特写', '近景', 'close up', 'closeup', 'macro'),
    'wide_angle': ('大透视', '广角', '近大远小', 'wide angle', 'ultra wide', 'foreshortening'),
    'sitting': ('坐姿', '坐着', '坐下', '坐', 'sitting', 'seated', 'sit'),
    'standing': ('站立', '站姿', 'standing', 'stand'),
    'kneeling': ('跪姿', '跪立', '单膝跪', 'kneeling', 'half kneeling'),
    'lying': ('躺姿', '躺着', '仰卧', '俯卧', '侧卧', 'lying', 'prone'),
    'squatting': ('蹲姿', '蹲坐', '深蹲', 'squat', 'squatting'),
    'leaning_back': ('后仰', '后撑', 'leaning back', 'arched back'),
    'leaning_forward': ('前倾', '弯腰', 'bent forward', 'leaning forward'),
    'twisting': ('扭转', '扭腰', 'twist', 'twisted'),
    'gesture': ('手势', '比心', '托腮', '敬礼', 'gesture', 'heart', 'salute'),
    'stairs': ('台阶', '阶梯', '楼梯', 'stairs', 'staircase'),
    'travel': ('旅拍', '旅行', '风景', '景色', 'travel', 'scenery', 'landscape'),
    'portrait': ('人像', '肖像', 'portrait'),
    'still_life': ('静物', '食物', '咖啡', '美食', 'still life', 'food', 'cafe', 'café', 'tabletop'),
}
_ANGLE_INTENTS = {
    'bird-eye-view': ('top_down',), 'top-down-rear': ('top_down',),
    'close-up': ('close_up',), 'close-up-detail': ('close_up',), 'extreme-close-up': ('close_up',),
    'wide-angle': ('wide_angle',), 'panoramic-ultra-wide': ('wide_angle', 'travel'),
    'low-angle-wide': ('wide_angle',), 'establishing-shot': ('travel',),
}
_RECIPE_INTENTS = {
    'portrait-1': ('portrait', 'standing'), 'portrait-2': ('portrait', 'sitting', 'stairs'),
    'close-up': ('portrait', 'close_up'), 'side-chick': ('portrait', 'travel'),
    'travel-shot': ('travel', 'high_angle'), 'one-third': ('travel',), 'two-third': ('travel',),
    'vanishing-point': ('still_life', 'high_angle'), 'one-point-vertex': ('still_life', 'high_angle'),
    'two-point-vertex': ('still_life', 'high_angle'), 'triangle-1': ('still_life', 'high_angle'),
    'triangle-2': ('still_life', 'high_angle'),
    'aerial-triangle': ('still_life', 'high_angle', 'top_down'),
    'one-point-aerial': ('still_life', 'high_angle', 'top_down'),
}
_POSE_INTENTS = {'sitting', 'standing', 'kneeling', 'lying', 'squatting',
                 'leaning_back', 'leaning_forward', 'twisting', 'gesture'}


def _pose_search_text(text: str) -> str:
    return re.sub(r'\s+', ' ', re.sub(r'[-_–—/]+', ' ', nfkc(text or '').casefold())).strip()


def _phrase_pattern(phrase: str):
    if not phrase:
        return None
    if re.search(r'[\u3400-\u9fff]', phrase):
        return re.compile(re.escape(phrase))
    return re.compile(r'(?<!\w)' + re.escape(phrase) + r'(?!\w)')


@lru_cache(maxsize=2048)
def _pose_pattern(phrase: str):
    return _phrase_pattern(_pose_search_text(phrase))


def _pose_phrase_in(phrase: str, text: str) -> bool:
    pattern = _pose_pattern(phrase)
    return bool(pattern and pattern.search(text))


@lru_cache(maxsize=1)
def _indexed_rows() -> dict:
    dictionary = pose_angle_data()
    index = {}
    for key, group, fields in (
        ('angles', 'camera_angles', ('name_en', 'name_zh', 'prompt_terms')),
        ('recipes', 'composition_recipes', ('slug', 'name', 'principle')),
        ('poses', 'safe_poses', ('class_cn', 'name_cn', 'name_en')),
    ):
        rows = index[key] = []
        for row in dictionary.get(group, []):
            labels = [term for field in fields for term in
                      (row[field] if isinstance(row[field], list) else [row[field]])]
            searchable = _pose_search_text(' '.join(labels))
            extra = ''
            if key == 'angles':
                intents = {row['category'], *_ANGLE_INTENTS.get(row['id'], ())}
            elif key == 'recipes':
                intents = set(_RECIPE_INTENTS.get(row['slug'], ()))
                extra = _pose_search_text(json.dumps(row.get('setup_steps', []), ensure_ascii=False))
            else:
                extra = _pose_search_text(row['desc_en'])
                pose_text = _pose_search_text(' '.join(row[k] for k in ('name_cn', 'name_en', 'desc_en')))
                intents = {k for k in _POSE_INTENTS if any(_pose_phrase_in(c, pose_text) for c in _POSE_ANGLE_CUES[k])}
            cue_hits = {k for k in intents if any(_pose_phrase_in(c, searchable) for c in _POSE_ANGLE_CUES.get(k, ()))}
            matchers = tuple(pattern for label in labels if (pattern := _pose_pattern(label)))
            rows.append((row, intents, matchers, cue_hits, searchable + ' ' + extra))
    return index


def lookup_pose_angles(text: str, *, category: str = '', limit_angles: int = 4,
                       limit_recipes: int = 3, limit_poses: int = 4) -> dict:
    """按中英文机位、构图与动作检索；只返回有依据的匹配，不填充无关候选。"""
    query = _pose_search_text(f'{text or ""} {category or ""}')
    out = {'angles': [], 'recipes': [], 'poses': []}
    if not query:
        return out
    active = {key for key, cues in _POSE_ANGLE_CUES.items()
              if any(_pose_phrase_in(cue, query) for cue in cues)}
    direction = active & {'high_angle', 'low_angle'}
    residual = query
    for cue in sorted({cue for key in active for cue in _POSE_ANGLE_CUES[key]}, key=len, reverse=True):
        normalized = _pose_search_text(cue)
        if re.search(r'[\u3400-\u9fff]', normalized):
            residual = residual.replace(normalized, ' ')
        else:
            residual = re.sub(r'(?<!\w)' + re.escape(normalized) + r'(?!\w)', ' ', residual)
    tokens = set(re.findall(r'[a-z0-9]+|[\u3400-\u9fff]{2,}', residual))
    tokens -= {'the', 'and', 'with', 'from', 'for', 'shot', 'view', 'angle', 'camera', 'eye', 'level'}
    tokens = {t for t in tokens if len(t) >= 3 or re.search(r'[\u3400-\u9fff]', t)}
    token_patterns = [_phrase_pattern(token) for token in tokens]
    dictionary = pose_angle_data()
    index_by_group = _indexed_rows() if dictionary else {}
    for key, limit in (('angles', limit_angles), ('recipes', limit_recipes), ('poses', limit_poses)):
        if limit <= 0:
            continue
        scored = []
        for index, (row, intents, matchers, cue_hits, searchable) in enumerate(index_by_group.get(key, ())):
            if key != 'poses' and len(direction) == 1 and intents & ({'high_angle', 'low_angle'} - direction):
                continue
            if key == 'poses':
                primary_pose = active & {'sitting', 'standing', 'kneeling', 'lying', 'squatting'}
                if primary_pose and not primary_pose & intents:
                    continue
                if active and active <= {'high_angle', 'low_angle', 'top_down', 'close_up', 'wide_angle'}:
                    continue
            score = 20 * len(active & intents) + 5 * len(active & cue_hits)
            if key == 'angles' and len(direction) == 1 and direction & intents:
                score += 30
            score += 12 * sum(bool(p.search(query)) for p in matchers)
            score += sum(bool(p.search(searchable)) for p in token_patterns)
            if score:
                scored.append((score, index, row))
        scored.sort(key=lambda item: (-item[0], item[1]))
        out[key] = [deepcopy(row) for _, _, row in scored[:limit]]
    return out


def _compact_pose_angle_hits(hits: dict) -> dict:
    fields = {
        'angles': ('id', 'name_zh', 'prompt_terms', 'physical_anchors', 'avoid_reversal'),
        'recipes': ('id', 'slug', 'principle', 'setup_steps', 'tip'),
        'poses': ('id', 'class_cn', 'name_cn', 'desc_en'),
    }
    compact = {key: [] for key in fields}
    # 先给每个命中类别一个位置，总共最多三条，每类最多两条。
    remaining = 3
    for index in range(2):
        for key, keys in fields.items():
            if remaining and len(hits[key]) > index:
                compact[key].append({k: hits[key][index][k] for k in keys if k in hits[key][index]})
                remaining -= 1
    return {key: rows for key, rows in compact.items() if rows}


def _as_dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def grammar(medium: str = 'photo', category: str = '') -> dict:
    """按媒介与品类返回双层技法底座：第一层【标准基本功】+ 第二层【独特视觉杀手锏】+ 配比铁律。"""
    gd = _as_dict(grammar_data())
    if not gd:
        return {}
    compact_table = lambda section: {
        k: f"{v.get('label', k)}：{v.get('effect', '')}"
        for k, v in _as_dict(gd.get(section)).items() if isinstance(v, dict)
    }
    proto = _as_dict(gd.get('selection_protocol'))
    engines = {
        k: f"{v.get('label', k)}（{v.get('color_tear', '')}；{v.get('vitality', '')}）"
        for k, v in _as_dict(gd.get('emotional_engines')).items() if isinstance(v, dict)
    }
    if medium == 'non_photo':
        return {
            'selection_protocol': proto,
            'emotional_engines': engines,
            'shot_sizes': compact_table('shot_sizes'),
            'design_techniques': compact_table('design_techniques'),
            'signature_design_moves': compact_table('signature_design_moves'),
        }
    lineages = {}
    for k, v in _as_dict(gd.get('style_lineages')).items():
        if not isinstance(v, dict):
            continue
        lineages[k] = {
            'label': v.get('label', k),
            'masters': [f"{m.get('name', '')}: {m.get('signature', '')}" for m in (v.get('masters') or []) if isinstance(m, dict)],
            'optical_and_color_grammar': dict(_as_dict(v.get('optical_and_color_grammar'))),
            'original_scene_variations': list(v.get('original_scene_variations') or []) if isinstance(v.get('original_scene_variations'), list) else [],
        }
    out = {
        'selection_protocol': proto,
        'emotional_engines': engines,
        'camera_angles': compact_table('camera_angles'),
        'shot_sizes': compact_table('shot_sizes'),
        'focal_lengths': compact_table('focal_lengths'),
        'photo_techniques': compact_table('photo_techniques'),
        'signature_photo_moves': compact_table('signature_photo_moves'),
    }
    cpb = _as_dict(gd.get('candid_pose_bank'))
    if cpb:
        out['candid_pose_bank'] = {
            k: {'label': v.get('label', k), 'moves': list(v.get('moves') or []) if isinstance(v.get('moves'), list) else []}
            for k, v in cpb.items() if isinstance(v, dict)
        }
    wc = _as_dict(gd.get('wardrobe_craft'))
    if wc:
        out['wardrobe_craft'] = wc
    if lineages:
        out['style_lineages'] = lineages
    lc = _as_dict(gd.get('lighting_craft'))
    if lc:
        out['lighting_craft'] = lc
    if category in ('poster', 'graphic_art', 'automotive', 'product'):
        out['design_techniques'] = compact_table('design_techniques')
        out['signature_design_moves'] = compact_table('signature_design_moves')
    return out


def recommend_skill_combos(text: str, medium: str = 'photo', category: str = '', limit: int = 3) -> list[dict]:
    """根据用户需求词、媒介与品类，自动挑选 2–3 套「1 标准底盘 + 1 独特杀手锏」推荐组合。"""
    gd = _as_dict(grammar_data())
    combos = _as_dict(gd.get('intent_skill_combos'))
    if not combos:
        return []
    low = nfkc(f'{text or ""} {category or ""}').casefold()
    scored: list[tuple[int, str, dict]] = []
    for cid, cfg in combos.items():
        if not isinstance(cfg, dict):
            continue
        cues = [str(c).casefold() for c in (cfg.get('match_cues') or []) if str(c).strip()]
        hits = sum(2 for c in cues if c in low)
        if medium == 'non_photo' and cid in ('vast_oceanic_stillness', 'commanding_editorial_power'):
            hits += 1
        scored.append((hits, cid, cfg))
    scored.sort(key=lambda x: (-x[0], x[1]))
    picked = [x for x in scored if x[0] > 0][:limit] or scored[:min(2, len(scored))]
    return [
        {
            'id': cid,
            'label': cfg.get('label', cid),
            'base': cfg.get('base', ''),
            'signature_options': list(cfg.get('signature_options') or []),
            'rule': '从中任选 1 个独特杀手锏配这套标准底盘，严禁多杀手锏叠加',
        }
        for _, cid, cfg in picked
    ]


def feelings_in(text: str) -> list[dict]:
    """原话里出现的感觉词（按出现顺序，最多 3 个）。别名也算；长词优先，免得“大片感”同时算成“大片”。"""
    low = nfkc(text or '').casefold()
    hits = []
    for f in data()['feelings']:
        words = [f['word']] + list(f.get('aliases') or [])
        pos = [low.find(w.casefold()) for w in words if w and w.casefold() in low]
        if pos:
            hits.append((min(pos), f))
    hits.sort(key=lambda x: x[0])
    out = []
    for _, f in hits:
        if f not in out:
            out.append(f)
    return out[:3]


_NEG_FIG_PREFIX_RX = re.compile(r'(?:不要|别|不用|不是|无|没有|不含|去掉|取消|排除|禁止|拒绝|避免)\s*(?:有|出现|放|加|画|拍|带)?\s*$', re.I)


def has_figure(text: str) -> bool:
    low = nfkc(text or '').casefold()
    for w in data().get('figure_words', []):
        wl = w.casefold()
        pat = rf'\b{re.escape(wl)}\b' if wl.isascii() else re.escape(wl)
        for m in re.finditer(pat, low):
            prefix = low[max(0, m.start() - 10):m.start()]
            if not _NEG_FIG_PREFIX_RX.search(prefix):
                return True
    return False


def _model_key(model_id: str) -> str:
    m = (model_id or '').casefold()
    for k, v in MODEL_KEYS.items():
        if k in m:
            return v
    return ''


_LIGHTING_ROUTES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ('soft_wrap_negative_fill', ('高奢', '时尚', '杂志', '清透', '高级', '肖像', '美妆', '特写', 'editorial', 'fashion', 'luxury', 'portrait', 'closeup')),
    ('direct_hard_flash', ('先锋', '酷', '潮', '夜', '街头', '闪光', '大透视', '超广角', '倾斜', '派对', 'flash', 'night', 'street', 'edgy', 'avant')),
    ('mixed_kelvin_practical', ('夜', '霓虹', '都市', '电影', '咖啡', '酒吧', '雨', '灯', '赛博', 'night', 'neon', 'cinema', 'city')),
    ('overhead_pool_light', ('哥特', '教堂', '修女', '戏剧', '孤独', '舞台', '暗调', '悬疑', '雕塑', 'gothic', 'church', 'dramatic', 'stage')),
    ('butterfly_paramount', ('美妆', '特写', '正面', '气场', '大女主', '高定', '封面', 'beauty', 'closeup', 'cover', 'glamour')),
    ('wrap_around_bounce', ('明媚', '夏日', '海边', '沙滩', '阳光', '日常', '旅拍', '白墙', '空气感', 'sunlit', 'summer', 'beach', 'travel', 'airy')),
    ('contre_jour_rim_fill', ('逆光', '发丝', '黄昏', '落日', '薄纱', '奔跑', '明媚', '浪漫', 'backlight', 'sunset', 'golden')),
    ('organic_dappled_caustics', ('花', '树影', '林', '水面', '泳池', '窗外', '夏日', '倒置', 'flower', 'foliage', 'water', 'dappled')),
    ('short_lighting', ('人像', '写真', '电影', '故事', '侧脸', '胶片', '情绪', 'portrait', 'film', 'cinematic')),
    ('rembrandt_sculpt', ('古典', '油画', '雕塑', '厚重', '史诗', '暗调', 'classical', 'painting', 'sculpt')),
    ('split_window_light', ('窗', '室内', '静谧', '东方', '茶', '书房', 'window', 'indoor', 'quiet')),
)


def recommend_lighting(text: str, category: str = '', limit: int = 3) -> list[dict]:
    """按需求动态路由 2–3 套截然不同的实战布光方案，打破“总是画一根缝光切眼”的单一套路。"""
    gd = _as_dict(grammar_data())
    patterns = _as_dict(_as_dict(gd.get('lighting_craft')).get('portrait_sculpting_patterns'))
    if not patterns:
        return []
    low = nfkc(f'{text or ""} {category or ""}').casefold()
    scored: list[tuple[int, int, str]] = []
    for idx, (pid, cues) in enumerate(_LIGHTING_ROUTES):
        if pid not in patterns:
            continue
        hits = sum(2 for c in cues if c in low)
        scored.append((hits, -idx, pid))
    scored.sort(reverse=True)
    chosen = [pid for hits, _, pid in scored if hits > 0][:limit]
    # 至少给出 2–3 套风格有区分度的备选，避免模型滑回单一窄缝光
    fallback_order = ('soft_wrap_negative_fill', 'short_lighting', 'direct_hard_flash', 'wrap_around_bounce', 'mixed_kelvin_practical')
    for pid in fallback_order:
        if len(chosen) >= limit:
            break
        if pid in patterns and pid not in chosen:
            chosen.append(pid)
    return [
        {
            'id': pid,
            'light': str(patterns[pid]),
            'anti_slit': '禁用无物理依据的一根垂直窄缝光切眼，按此光型写清真实光源面积、方位与暗部过渡',
        }
        for pid in chosen[:limit]
    ]


def guide(text: str, model_id: str = '', step: str = '', figure: bool = False,
          *, session: dict | None = None, compact: bool = False) -> dict | None:
    """给宿主的手法建议：每个感觉词的五个杠杆、这个模型的写法差别、需要时的选择题、自检项和常见坑。"""
    fs = feelings_in(text)
    pose_hits = {}
    if step in ('draft', 'revise', 'research', 'directions_or_draft', 'auto_redo'):
        pose_hits = _compact_pose_angle_hits(lookup_pose_angles(text, limit_angles=2, limit_recipes=2, limit_poses=2))
    uses_grammar = step in ('research', 'draft', 'directions_or_draft', 'inspect', 'auto_redo', '')
    medium = 'photo'
    if uses_grammar and (not compact or not (fs or figure or pose_hits)):
        from . import dissect
        context = session if session is not None else {'brief': text}
        medium = dissect.detect_medium(context)['primary']
    if not fs and not figure and not pose_hits and medium == 'photo' and step not in ('inspect', 'critique_research_plan', 'research'):
        return None
    d = data()
    mk = _model_key(model_id)
    items = []
    for f in fs:
        it = {'word': f['word'], 'levers': {LEVER_NAMES[k]: v for k, v in f['levers'].items() if k in LEVER_NAMES},
              'selfcheck': f.get('selfcheck', []), 'src': f.get('src', [])}
        for k in ('mechanism', 'eye_anchor', 'formula', 'split', 'when', 'not_when', 'pitfalls', 'avoid'):
            if f.get(k):
                it[k] = f[k]
        if mk and (f.get('model') or {}).get(mk):
            it['model_note'] = f['model'][mk]
        if step in ('ask_first', 'ask_range', 'ask_or_draft') and f.get('ask'):
            it['ask'] = f['ask'][0]
        items.append(it)
    out = {'feelings': items,
           'how': '用户说的是感觉，你来翻成手法：每个感觉词挑 1–2 个主杠杆写重（写看得见的事实：机位高度、光的方向和软硬、动作停在哪一刻、主体在画面的位置和占比），'
                  '其余写轻；感觉词本身不进提示词。用到的手法写进 draft.decisions（光/构图/色各一条，source=hex，why 写它为什么能产生这种感觉），出图后按 selfcheck 自查。',
           'rules': d['meta']['rules']}
    if pose_hits:
        out['pose_angle_hits'] = pose_hits
    if step in ('draft', 'revise', 'research', 'directions_or_draft', 'auto_redo', ''):
        lopts = recommend_lighting(text, limit=3)
        if lopts:
            out['lighting_options'] = lopts
    if compact:
        return out
    if mk and (d['meta'].get('model_notes') or {}).get(mk if mk != 'codex-builtin' else 'codex-builtin(gpt-image 系)'):
        out['model_notes'] = d['meta']['model_notes'][mk if mk != 'codex-builtin' else 'codex-builtin(gpt-image 系)']
    if figure:
        out['anatomy'] = [c['check'] for c in d['anatomy_checks']]
    if step in ('research', 'draft', 'critique_research_plan', 'directions_or_draft'):
        out['reference_flow'] = d['reference_flow']
    if step in ('research', 'draft', 'directions_or_draft', 'inspect', 'auto_redo') and d.get('anti_cliche'):
        out['anti_cliche'] = d['anti_cliche']   # R41（aesthetic-gap）：俗套清单——命中两条以上就换主意
    if step in ('inspect', 'critique_research_plan', 'auto_redo') and d.get('judgment_chain'):
        out['judgment_chain'] = d['judgment_chain']
    if any(it.get('mechanism') for it in items):
        out['one_mechanism'] = '这个感觉只选 1 个主导机制（见 mechanism），写清第一眼看哪（eye_anchor）、靠什么施压、哪些地方必须清楚可读；不要几种手段叠在一起。'
    if uses_grammar:
        vg = grammar(medium)
        if vg:
            out['visual_grammar'] = vg
        combos = recommend_skill_combos(text, medium=medium)
        if combos:
            out['recommended_skill_combos'] = combos
    return out


def ask_for(text: str) -> list[dict]:
    """原话里有“方向分歧大”的感觉词时，手法库给的那道选择题（最多 1 道：只取第一个有分歧的词）。"""
    for f in feelings_in(text):
        if f.get('ask'):
            q = f['ask'][0]
            return [{'aspect': '风格', 'q': q['q'], 'options': list(q['options']),
                     'why': f"「{f['word']}」有几种做法，画面差别很大：它决定机位、光和动作怎么安排", 'feeds': ['机位/透视', '光', '动作/姿势']}]
    return []


def against(text: str, prompt: str) -> list[str]:
    """box-opt（FIX-SPEC P0-2）：用户说了某个感觉词，提示词里却写了它的反向词（「暖」却写低亮度/暗调/克制饱和）。只作提醒。"""
    low = nfkc(prompt or '').casefold()
    out = []
    for f in feelings_in(text):
        hit = [a for a in f.get('avoid', []) if a.casefold() in low]
        if hit:
            out.append(f"建议（不拦）：用户要的是「{f['word']}」，提示词里却有「{'、'.join(hit)}」——这会让画面往反方向走"
                       f"（{(f.get('pitfalls') or [''])[0]}）")
    return out
