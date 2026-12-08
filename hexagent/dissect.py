"""可替换审美包、按品类专业拆解与本地参考库扫描（dev20）。

- 出厂内置默认审美包：knowledge/default_aesthetic.json
- 用户可按全局或单品类覆写/整包替换：HEX_HOME/aesthetic.json
- 负责四件事：加载有效审美包、识别任务品类、生成专业检索与拆解镜头、扫描本地个人参考库。
"""
from __future__ import annotations

import copy
import functools
import hashlib
import json
import re
from pathlib import Path

from . import aesthetic, craft, library_index, models, store, visual
from .text import compact, nfkc

IMG_EXTS = library_index.IMG_EXTS
DEFAULT_FILE = Path(__file__).resolve().parent / 'knowledge' / 'default_aesthetic.json'
PLAYBOOK_FILE = Path(__file__).resolve().parent / 'knowledge' / 'playbook.json'
_PB_CACHE: dict = {'key': None, 'data': None}
_AI_POLLUTION_RX = re.compile(
    r'(?<![A-Za-z0-9])(?:ai[\s_-]*generated|aigenerated|aigc|ai[\s_-]*art|midjourney|nijijourney|niji\d*|civitai|liblibai|liblib|lora|stable[\s_-]*diffusion|sdxl)(?![A-Za-z0-9])',
    re.I,
)
_SPAM_DECISION_RX = re.compile(
    r'高清参考素材|send\s+a\s+dm\s+on|follow.*instagram|#weddinginspo|^#design$|^\(1\)\s*instagram$|^apple$|^🦙$',
    re.I,
)


@functools.lru_cache(maxsize=1)
def default_pack() -> dict:
    return json.loads(DEFAULT_FILE.read_text(encoding='utf-8'))


def user_pack_path() -> Path:
    return store.home() / 'aesthetic.json'


def _deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if k == 'mode':
            continue
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_aesthetic() -> dict:
    """加载当前生效审美包。支持 HEX_HOME/aesthetic.json 按 merge 或 replace 模式覆盖。"""
    base = copy.deepcopy(default_pack())
    upath = user_pack_path()
    if not upath.is_file():
        return {**base, 'source': 'builtin', 'user_path': str(upath)}
    try:
        user_data = json.loads(upath.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {**base, 'source': 'builtin', 'user_path': str(upath), 'warning': 'aesthetic.json 解析失败，暂时回退内置审美包'}
    if not isinstance(user_data, dict):
        return {**base, 'source': 'builtin', 'user_path': str(upath)}
    if user_data.get('mode') == 'replace':
        cats = user_data.get('categories') if isinstance(user_data.get('categories'), dict) else {}
        if not cats:
            cats = base['categories']
        merged = {
            'version': str(user_data.get('version') or base['version']),
            'global_anti_ai': user_data.get('global_anti_ai') if isinstance(user_data.get('global_anti_ai'), list) else base['global_anti_ai'],
            'categories': cats,
            'library_dirs': user_data.get('library_dirs') if isinstance(user_data.get('library_dirs'), list) else [],
            **({'playbook_overrides': user_data['playbook_overrides']} if isinstance(user_data.get('playbook_overrides'), dict) else {}),
        }
        return {**merged, 'source': 'user_replaced', 'user_path': str(upath)}
    merged = _deep_merge(base, user_data)
    return {**merged, 'source': 'user_merged', 'user_path': str(upath)}


def save_user_aesthetic(patch: dict, replace: bool = False) -> dict:
    """写入或更新 HEX_HOME/aesthetic.json。"""
    if not isinstance(patch, dict) or not patch:
        return {'ok': False, 'errors': ['aesthetic patch 必须是非空对象']}
    upath = user_pack_path()
    if replace:
        data = {**patch, 'mode': 'replace'}
    else:
        existing = store.read_json(upath, {})
        if not isinstance(existing, dict):
            existing = {}
        data = _deep_merge(existing, patch)
        data['mode'] = 'merge'
    store.write_json(upath, data)
    eff = load_aesthetic()
    return {'ok': True, 'source': eff['source'], 'path': str(upath), 'categories': list((eff.get('categories') or {}).keys())}


def reset_user_aesthetic() -> dict:
    """删除用户自定义 aesthetic.json，恢复出厂默认审美包。"""
    upath = user_pack_path()
    existed = upath.is_file()
    if existed:
        try:
            upath.unlink()
        except OSError as e:
            return {'ok': False, 'errors': [f'删除失败：{e}']}
    return {'ok': True, 'reset': existed, 'source': 'builtin', 'path': str(upath)}


_BG_CLAUSE = re.compile(r'(?:背景|墙上|身后|旁边|远处)(?:有|是|里|贴着|挂着|放着)[^，。,.；;！？!?]*')
_PHOTO_DIRECT = re.compile(r'拍一张|拍个|实拍|纪实摄影|摄影照片|棚拍|电影剧照|剧照|照片|cinematography|photograph', re.I)
_NEG_CLAUSE = re.compile(r'(?:不要|别用|去掉|避开|排除|不含|拒绝|no\s+|without\s+)\s*([^\s,，。；;、]+)', re.I)
_NEG_POS_SUFFIX = re.compile(r'^(.+?)(街拍|海报|人像|照片|摄影|分镜|剧照|产品|插画|水墨|壁纸|头像|建筑|风景|猫|车)$')
_PHOTO_AUTH = re.compile(r'摄影|实拍|胶片|剧照|棚拍|cinematography|photographic|film still', re.I)


def classify_category(text: str, use: str = '') -> str:
    """根据原话与用途识别品类：poster / film / product / graphic_art（剥离背景道具干扰）。"""
    pack = load_aesthetic()
    cats = pack.get('categories') or {}
    u = nfkc(use).casefold()
    fg_text = _BG_CLAUSE.sub(' ', nfkc(text or ''))
    poster_kws = ('海报', 'poster', '主视觉', '封面', '书封', '专辑', 'kv', '宣传图')
    if any(k in u for k in poster_kws):
        return 'poster' if 'poster' in cats else next(iter(cats), 'graphic_art')
    t = nfkc(f'{use} {fg_text}').casefold()
    if any(k in t for k in poster_kws):
        return 'poster' if 'poster' in cats else next(iter(cats), 'graphic_art')
    scores: dict[str, int] = {}
    for cid, cfg in cats.items():
        kws = cfg.get('keywords') or []
        sc = sum(2 if nfkc(str(k)).casefold() in u else 1
                 for k in kws if str(k).strip() and nfkc(str(k)).casefold() in t)
        if sc:
            scores[cid] = sc
    if scores:
        return max(scores, key=lambda c: scores[c])
    from . import composer
    if 'film' in cats and composer.is_figure_brief(f'{use} {fg_text}'):
        return 'film'
    return 'graphic_art' if 'graphic_art' in cats else next(iter(cats), 'poster')


def poster_text_strategy(model_id: str = '', text_lines: int = 1) -> dict:
    """海报文字设计与排版自动分流。"""
    card = models.cards().get(model_id) if model_id else None
    t_cap = (card or {}).get('text_in_image', 'unknown')
    if text_lines <= 2 and t_cap == 'good':
        return {
            'mode': 'direct_with_layout',
            'label': '提示词直出主标题 + 版式控制',
            'reason': f'{(card or {}).get("label") or model_id} 支持中/短标题直接渲染，且文字不超过 2 行，直接在提示词写清字形气质、体量、落点承载面与字图关系。',
        }
    return {
        'mode': 'clean_plate_then_typeset',
        'label': '先出真实承载面无字底图 + 后期/程序排版',
        'reason': '文案行数较多或当前模型文字渲染不稳定，先出预留了真实承载面的无字底图，再配合排版规范放字，保证字形与对齐精度。',
    }


def detect_medium(s: dict) -> dict:
    """判定主媒介（显式媒介设定/具有媒介决定权的参考 > 前景主体摄影意图 > 非摄影关键词）。"""
    pack = load_aesthetic()
    kws = [str(k).casefold() for k in ((pack.get('medium_rules') or {}).get('non_photo_keywords') or []) if k]
    a = s.get('aspects') or {}
    v = s.get('vision') if isinstance(s.get('vision'), dict) else {}
    explicit_med = nfkc(f"{v.get('medium', '')} {(a.get('媒介') or {}).get('value', '')} {(a.get('风格') or {}).get('value', '')}").casefold()
    if (hit := next((k for k in kws if k in explicit_med), None)):
        return {'primary': 'non_photo', 'label': hit, 'authority': 'user'}
    if _PHOTO_AUTH.search(explicit_med):
        return {'primary': 'photo', 'label': '摄影写实', 'authority': 'user'}
    for r in reversed(s.get('refs') or []):
        if r.get('status') == 'rejected' or r.get('anti'):
            continue
        if r.get('role') in ('媒介', '色光', '风格'):
            ext = r.get('extract') if isinstance(r.get('extract'), dict) else {}
            blob = nfkc(' '.join([str(ext.get('medium', '')), str(r.get('title', '')), ' '.join(r.get('takeaways') or [])])).casefold()
            if (hit := next((k for k in kws if k in blob), None)):
                return {'primary': 'non_photo', 'label': hit, 'authority': 'ref'}
            if _PHOTO_AUTH.search(blob):
                return {'primary': 'photo', 'label': '摄影写实', 'authority': 'ref'}
    said = ' '.join(m['text'] for m in (s.get('messages') or []) if m.get('role') == 'user') or str(s.get('brief', ''))
    fg_blob = _BG_CLAUSE.sub(' ', nfkc(' '.join([
        said, str(v.get('line', '')), str(v.get('concept', '')), str((a.get('用途') or {}).get('value', '')),
    ]))).casefold()
    if _PHOTO_DIRECT.search(fg_blob):
        return {'primary': 'photo', 'label': '摄影写实', 'authority': 'user'}
    if (hit := next((k for k in kws if k in fg_blob), None)):
        return {'primary': 'non_photo', 'label': hit, 'authority': 'user'}
    return {'primary': 'photo', 'label': '摄影/综合写实', 'authority': 'default'}


def _extract_negations(query: str) -> tuple[str, list[str]]:
    raw = nfkc(query or '')
    negs: list[str] = []
    rebuilt_pos: list[str] = []
    for m in _NEG_CLAUSE.finditer(raw):
        tok = m.group(1).strip('，。,；;！!？?').casefold()
        if not tok:
            continue
        sm = _NEG_POS_SUFFIX.match(tok)
        if sm and len(sm.group(1)) >= 2:
            neg_core, pos_suf = sm.group(1), sm.group(2)
            rebuilt_pos.append(pos_suf)
            negs.append(neg_core)
            if len(neg_core) >= 4 and all('\u4e00' <= ch <= '\u9fff' for ch in neg_core):
                negs.extend(neg_core[i:i + 2] for i in range(0, len(neg_core) - 1, 2))
        else:
            negs.append(tok)
            if len(tok) >= 4 and all('\u4e00' <= ch <= '\u9fff' for ch in tok):
                negs.extend(tok[i:i + 2] for i in range(0, len(tok) - 1, 2))
    cleaned = (_NEG_CLAUSE.sub(' ', raw) + ' ' + ' '.join(rebuilt_pos)).strip()
    return cleaned, list(dict.fromkeys(negs))


def _load_curated_meta(folder: Path, cache: dict) -> dict[str, dict]:
    if folder in cache:
        return cache[folder]
    cards: dict[str, dict] = {}
    cf = folder / 'cards.json'
    if cf.is_file():
        try:
            raw = json.loads(cf.read_text(encoding='utf-8'))
            items = raw.get('cards', raw) if isinstance(raw, dict) else raw
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict):
                        key = str(item.get('file') or item.get('name') or Path(str(item.get('path', ''))).name).strip()
                        if key:
                            cards[key] = item
        except (OSError, ValueError):
            pass
    cache[folder] = cards
    return cards


def _meta_for_image(p: Path, cache: dict) -> dict:
    meta = dict(_load_curated_meta(p.parent, cache).get(p.name) or {})
    for suffix in ('.json', '.meta.json'):
        side = p.with_suffix(suffix)
        if side.is_file():
            try:
                extra = json.loads(side.read_text(encoding='utf-8'))
                if isinstance(extra, dict):
                    meta.update(extra)
            except (OSError, ValueError):
                pass
    return meta


def _library_roots(library_dir, pack):
    roots = [Path(library_dir) if library_dir else store.home() / 'library']
    for raw in ([] if library_dir else pack.get('library_dirs') or []):
        if isinstance(raw, str) and raw.strip():
            roots.append(Path(raw.strip()))
    return roots


def _collect_library_files(*, library_dir: str | Path = '', roots=None) -> list[Path]:
    if roots is None:
        roots = _library_roots(library_dir, load_aesthetic())
    files: list[Path] = []
    seen_paths: set[str] = set()
    for root in roots:
        if not root.is_dir():
            continue
        stack: list[tuple[Path, int]] = [(root, 0)]
        while stack:
            cur, depth = stack.pop()
            try:
                entries = list(cur.iterdir())
            except OSError:
                continue
            for p in entries:
                if p.is_dir():
                    if depth < 3 and not p.name.startswith(('.', '_')) \
                            and not (depth == 0 and p.name == 'playbook'):
                        stack.append((p, depth + 1))
                elif p.is_file() and p.suffix.lower() in IMG_EXTS:
                    sp = str(p.resolve())
                    if sp not in seen_paths:
                        seen_paths.add(sp)
                        files.append(p)
    return files


def _diversify_hits(hits: list[tuple[int, float, dict]], limit: int) -> list[dict]:
    """MMR 风格多样性重排：在相关度相近时优先覆盖不同 technique_id，避免锚板与召回锁死在同一种手法。"""
    pool = sorted(hits, key=lambda x: (-x[0], -x[1], x[2]['name']))
    selected: list[dict] = []
    tech_counts: dict[str, int] = {}
    while pool and len(selected) < limit:
        best_idx = 0
        best_key = None
        for idx, (sc, mt, row) in enumerate(pool):
            tid = str(row.get('technique_id') or '').strip()
            eff = sc - (3 * tech_counts.get(tid, 0) if tid else 0)
            key = (eff, mt, -idx)
            if best_key is None or key > best_key:
                best_key = key
                best_idx = idx
        _, _, chosen = pool.pop(best_idx)
        selected.append(chosen)
        tid = str(chosen.get('technique_id') or '').strip()
        if tid:
            tech_counts[tid] = tech_counts.get(tid, 0) + 1
    return selected


def scan_library(category: str = '', query: str = '', limit: int = 8, exclude: list[str] | None = None,
                 *, library_dir: str | Path = '') -> list[dict]:
    """扫描 HEX_HOME/library 与 library_dirs 中的参考图：
    - 否定词仅作排除约束、绝不作为正召回依据；
    - 支持读取精选卡片元数据（cards.json / .meta.json）并优先召回 seen_via=='view_image'；
    - 找不到匹配项时如实返回 []。
    """
    pack = load_aesthetic()
    cat_kws = [str(k).casefold() for k in ((pack.get('categories') or {}).get(category) or {}).get('keywords') or []]
    cleaned_q, q_negs = _extract_negations(query)
    raw_tokens = [w for w in re.split(r'[\s,，、/]+', cleaned_q.casefold()) if len(w) >= 1]
    q_tokens: list[str] = []
    for w in raw_tokens:
        if w not in q_tokens:
            q_tokens.append(w)
        # Expand unspaced Chinese phrases (>=4 CJK chars) into 2-char bigrams for semantic matching
        cjk_runs = re.findall(r'[\u4e00-\u9fff]{4,}', w)
        for run in cjk_runs:
            for i in range(len(run) - 1):
                bg = run[i:i + 2]
                if bg not in q_tokens:
                    q_tokens.append(bg)
    pos_set = set(q_tokens)
    neg_tokens = [n for n in q_negs + [nfkc(str(x)).casefold().strip() for x in (exclude or []) if str(x).strip()] if n and n not in pos_set]

    meta_cache: dict[Path, dict] = {}
    hits: list[tuple[int, float, dict]] = []
    seen_stems: set[tuple[str, str]] = set()
    need_match = bool(category.strip() or q_tokens)

    roots = _library_roots(library_dir, pack)
    indices = {root: library_index.load_index(root) for root in roots if (root / 'index.json').is_file()}
    terms = [(field, value) for field, value, words in library_index.VISUAL_TERMS
             if any(w in cleaned_q for w in words)]
    excluded = [(field, value) for field, value, words in library_index.VISUAL_TERMS
                if any(w in n for w in words for n in neg_tokens)]
    for p in _collect_library_files(roots=roots):
        meta = _meta_for_image(p, meta_cache)
        if meta.get('status') == 'quarantined':
            continue
        meta_blob = ' '.join(str(meta.get(k, '')) for k in (
            'board', 'dominant_decision', 'transfer_conditions', 'tags', 'title',
            'attribution', 'interpretation', 'design_rationale', 'technique_id', 'author_or_award',
        ))
        low = nfkc(f'{p.parent.name}/{p.name} {meta_blob}').casefold()
        if any(n in low for n in neg_tokens):
            continue
        profile = None
        matched = set()
        for root, index in indices.items():
            if not p.is_relative_to(root):
                continue
            entry = index.get(p.relative_to(root).as_posix())
            if entry:
                try:
                    st = p.stat()
                except OSError:
                    continue
                if (entry.get('mtime_ns'), entry.get('size_bytes')) != (st.st_mtime_ns, st.st_size):
                    continue
                profile = {k: entry[k] for k in library_index.PROFILE}
                matched = {(k, v) for k, v in terms + excluded
                           if (v in profile[k] if k == 'color_tags' else profile[k] == v)}
                break
        if any(term in matched for term in excluded):
            continue
        stem_key = (p.parent.name.casefold(), p.stem.casefold())
        if stem_key in seen_stems:
            continue
        seen_stems.add(stem_key)

        score = 5 * len(matched)
        if category and category.casefold() in low:
            score += 4
        score += min(6, sum(2 for k in cat_kws if k and k in low))
        score += sum(5 for q in q_tokens if q and q in low)
        curated = meta.get('seen_via') == 'view_image' or meta.get('status') == 'curated'
        anchor = bool(meta.get('anchor'))
        suspect_origin = meta.get('origin_confidence') == 'ai_or_cgi_suspect'
        if curated and (score > 0 or not need_match):
            score += 2
        if anchor and not suspect_origin and (score > 0 or not need_match):
            score += 1
        if need_match and score <= 0:
            continue
        if suspect_origin:
            score -= 4
        try:
            mtime = p.stat().st_mtime
        except OSError:
            mtime = 0.0
        row = {'path': str(p), 'name': p.name, 'folder': p.parent.name, 'score': score}
        if profile:
            row['visual_profile'] = profile
        if meta:
            row['curated'] = curated
            if anchor and not suspect_origin:
                row['anchor'] = True
            for mk in ('dominant_decision', 'attribution', 'interpretation', 'origin_confidence',
                       'design_rationale', 'transfer_conditions', 'do_not_transfer',
                       'technique_id', 'author_or_award', 'lookdev_axes'):
                if meta.get(mk):
                    row[mk] = meta[mk]
        hits.append((score, mtime, row))

    return _diversify_hits(hits, max(1, min(limit, 30)))


def _safe_slug(text: str) -> str:
    s = re.sub(r'[^0-9A-Za-z_\-\u4e00-\u9fff]+', '_', (text or '').strip()).strip('_')
    return s[:40] or 'all'


def library_board(category: str = '', query: str = '', max_images: int = 4, force: bool = False,
                  *, library_dir: str | Path = '', hits: list[dict] | None = None, filtered: bool = False) -> dict:
    """将当前类目命中的最多 4 张参考图拼成单张 2×2 视觉锚板（HEX_HOME/library/_boards/<cat>.jpg）。"""
    limit = max(1, min(max_images, 4))
    hits = scan_library(category, query, limit=limit, library_dir=library_dir) if hits is None else hits[:limit]
    if not hits:
        return {'ok': True, 'category': category or 'all', 'board_path': None, 'count': 0, 'images': [], 'cached': False}
    if len(hits) == 1:
        return {'ok': True, 'category': category or 'all', 'board_path': hits[0]['path'], 'count': 1, 'images': hits, 'cached': False}
    sig_parts = [category or 'all', query or '']
    for h in hits:
        hp = Path(h['path'])
        try:
            sig_parts.append(f"{hp}@{hp.stat().st_mtime_ns}")
        except OSError:
            sig_parts.append(str(hp))
    sig = hashlib.sha1('|'.join(sig_parts).encode('utf-8')).hexdigest()
    bdir = (Path(library_dir) if library_dir else store.home() / 'library') / '_boards'
    slug = _safe_slug(category or 'all')
    if filtered:
        slug = f'{slug}_{sig}'
    elif query.strip():
        slug = f"{slug}_{hashlib.sha1(query.strip().encode('utf-8')).hexdigest()[:8]}"
    out_path = bdir / f'{slug}.jpg'
    sig_path = bdir / f'{slug}.sig'
    if not force and out_path.is_file() and sig_path.is_file():
        try:
            if sig_path.read_text(encoding='utf-8').strip() == sig:
                return {'ok': True, 'category': category or 'all', 'board_path': str(out_path),
                        'count': len(hits), 'images': hits, 'cached': True}
        except OSError:
            pass
    items = []
    for idx, h in enumerate(hits, 1):
        decision = str(h.get('dominant_decision') or '').strip()
        caption = decision if decision and not _SPAM_DECISION_RX.search(decision) else Path(h['name']).stem
        items.append({'label': str(idx), 'caption': caption[:28], 'path': h['path']})
    res = visual.build_reference_board(items, str(out_path))
    if not res.get('ok'):
        return {'ok': False, 'errors': [res.get('reason', '生成参考锚板失败')],
                'category': category or 'all', 'count': 0, 'images': hits}
    try:
        sig_path.write_text(sig, encoding='utf-8')
    except OSError:
        pass
    return {'ok': True, 'category': category or 'all', 'board_path': str(out_path),
            'count': len(hits), 'images': hits, 'cached': False}


def audit_library(min_long_edge: int = 800) -> dict:
    """只读审计本地参考库健康度：核查物理尺寸、可读性、SHA256 漂移与 dHash 近似重复。"""
    files = _collect_library_files()
    meta_cache: dict[Path, dict] = {}
    records, low_res, unreadable, extreme_aspect, sha_mismatch = [], [], [], [], []
    ai_suspects, spam_captions = [], []
    curated_count = 0
    for p in files:
        info = visual.inspect_ref_image(str(p), min_long_edge=min_long_edge)
        issues = set(info.get('issues') or [])
        if 'unreadable' in issues:
            unreadable.append(str(p))
        if 'low_res' in issues:
            low_res.append({'path': str(p), 'long_edge': info.get('long_edge', 0)})
        if 'extreme_aspect' in issues:
            extreme_aspect.append(str(p))
        meta = _meta_for_image(p, meta_cache)
        pollution_meta = {k: meta.get(k, '') for k in (
            'dominant_decision', 'title', 'tags', 'source_link', 'board',
        )}
        if _AI_POLLUTION_RX.search(p.name) or _AI_POLLUTION_RX.search(json.dumps(pollution_meta, ensure_ascii=False)):
            ai_suspects.append(str(p))
        if _SPAM_DECISION_RX.search(str(meta.get('dominant_decision') or '').strip()):
            spam_captions.append(str(p))
        if meta.get('seen_via') == 'view_image' or meta.get('status') == 'curated':
            curated_count += 1
        exp_sha = meta.get('source_sha256')
        if exp_sha and info.get('sha256') and exp_sha != info['sha256']:
            sha_mismatch.append({'path': str(p), 'expected': exp_sha, 'actual': info['sha256']})
        if info.get('dhash'):
            records.append(info)
    near_dups = visual.find_near_duplicates(records)
    healthy = len(files) - len(set(unreadable) | {x['path'] for x in low_res})
    return {
        'ok': True,
        'total': len(files),
        'healthy': max(0, healthy),
        'curated_count': curated_count,
        'low_res': low_res,
        'unreadable': unreadable,
        'extreme_aspect': extreme_aspect,
        'sha_mismatch': sha_mismatch,
        'near_duplicates': near_dups,
        'ai_suspects': ai_suspects,
        'spam_captions': spam_captions,
    }


def _extract_topic(s: dict) -> str:
    a = s.get('aspects') or {}
    parts = [str((a.get(k) or {}).get('value', '')).strip() for k in ('主体', '风格', '用途') if a.get(k)]
    text = ' '.join(p for p in parts if p)
    return text or str(s.get('brief', '')).strip()[:40]


def dissect_brief(s: dict, model_id: str = '', exclude: list[str] | None = None) -> dict:
    """结合当前生效审美包，输出品类、专业搜图配方、拆解镜头、媒介路由、去偏补丁与手法卡。"""
    pack = load_aesthetic()
    a = s.get('aspects') or {}
    said = ' '.join(m['text'] for m in s.get('messages') or [] if m.get('role') == 'user') or str(s.get('brief', ''))
    use_val = str((a.get('用途') or {}).get('value', ''))
    cat = classify_category(said, use_val)
    cfg = (pack.get('categories') or {}).get(cat) or {}
    topic = _extract_topic(s)
    recipes = [str(r).replace('{topic}', topic) for r in (cfg.get('pro_search_recipes') or [])]

    route_model = model_id or str((s.get('route') or {}).get('model') or (a.get('模型') or {}).get('value', '')).strip()
    card = None
    if route_model:
        card = models.cards().get(route_model) or models.resolve(route_model)
        if card:
            route_model = card['id']
    text_lines = len([k for k in a if k.startswith('画面文字')]) or 1
    out = {
        'aesthetic_source': pack.get('source', 'builtin'),
        'category': cat,
        'category_label': cfg.get('label', cat),
        'pro_search_recipes': recipes,
        'dissect_lens': list(cfg.get('dissect_lens') or []),
        'prompt_rules': list(cfg.get('prompt_rules') or []),
        'concept_derivation': list(pack.get('concept_derivation') or []),
        'award_rationale_archetypes': list(cfg.get('award_rationale_archetypes') or []),
        'anti_ai_checks': list(pack.get('global_anti_ai') or []) + list(cfg.get('anti_ai_checks') or []),
        'realism_split': pack.get('realism_split') or {},
        'anti_copy_rules': list(pack.get('anti_copy_rules') or []),
        'medium': detect_medium(s),
        'model_anti_bias': list(((card or {}).get('craft') or {}).get('anti_bias') or []),
        'active_core_rules_limit': '3-5',
        'local_library_hits': scan_library(cat, topic, limit=6, exclude=exclude),
    }
    med_primary = out['medium'].get('primary', 'photo')
    out['visual_grammar'] = craft.grammar(medium=med_primary, category=cat)
    out['recommended_skill_combos'] = craft.recommend_skill_combos(
        f'{said} {topic}', medium=med_primary, category=cat, limit=3,
    )
    if out['local_library_hits']:
        try:
            b = library_board(cat, hits=out['local_library_hits'], filtered=bool(exclude or _extract_negations(topic)[1]))
            if b.get('board_path'):
                out['anchor_board'] = b['board_path']
        except Exception:
            pass
    pb = effective_playbook()
    if cat in (pb.get('categories') or {}):
        c_cfg = pb['categories'][cat]
        pref = str(c_cfg.get('prefix') or cat[0]).upper()
        techs = {tid: {'name': t.get('name', ''), 'when': t.get('when', ''), 'layout': t.get('layout', ''),
                       'rationale': t.get('rationale', '')}
                 for tid, t in (pb.get('techniques') or {}).items() if tid.startswith(pref)}
        out['category_playbook'] = {'global': c_cfg.get('global') or [], 'techniques': techs}
    if cat == 'poster':
        out['poster_text_strategy'] = poster_text_strategy(route_model, text_lines)
    return out


@functools.lru_cache(maxsize=1)
def _default_playbook() -> dict:
    return json.loads(PLAYBOOK_FILE.read_text(encoding='utf-8'))


def effective_playbook() -> dict:
    """合一知识层（dev21）：读取内置 playbook.json，并实时合并 HEX_HOME/aesthetic.json 中的 playbook_overrides。"""
    upath = user_pack_path()
    try:
        mtime = upath.stat().st_mtime_ns if upath.is_file() else None
    except OSError:
        mtime = None
    key = (str(upath), mtime)
    if _PB_CACHE['key'] == key and _PB_CACHE['data'] is not None:
        return _PB_CACHE['data']
    base = copy.deepcopy(_default_playbook())
    eff = load_aesthetic()
    over = eff.get('playbook_overrides')
    if isinstance(over, dict) and over:
        base = _deep_merge(base, over)
    _PB_CACHE['key'], _PB_CACHE['data'] = key, base
    return base


def unified_context(s: dict, model_id: str = '') -> dict:
    """将当前有效审美包、品类拆解与手法库统一聚合。"""
    info = dissect_brief(s, model_id=model_id)
    pb = effective_playbook()
    return {
        **info,
        'playbook_categories': list((pb.get('categories') or {}).keys()),
        'technique_count': len(pb.get('techniques') or {}),
    }
