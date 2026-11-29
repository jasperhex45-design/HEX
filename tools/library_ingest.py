"""HEX 参考库批量导入与清洗工具（dev22）：
- 支持从本地 Pinterest 导出目录（pins.tsv + pins/）或通用图片目录筛选高质量参考进入 HEX_HOME/library；
- 自动过滤 AI 糖水标签、低于 min_long_edge（默认 800px）的小图、SHA256 精确重复与 dHash 近似重复；
- 为保留图片生成 .meta.json 精选索引与统一 pins.tsv，原目录只读不改。
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import shutil
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from hexagent import store, visual  # noqa: E402

IMG_EXTS = ('.png', '.jpg', '.jpeg', '.webp')
_FMT_TO_EXT = {'JPEG': '.jpg', 'PNG': '.png', 'WEBP': '.webp'}
AI_TAG_RX = re.compile(
    r'(?<![A-Za-z0-9])(?:ai[\s_-]*generated|aigenerated|aigc|ai[\s_-]*art|midjourney|nijijourney|niji\d*|civitai|liblibai|liblib|lora|stable[\s_-]*diffusion|sdxl)(?![A-Za-z0-9])',
    re.I,
)
_PINIMG_RX = re.compile(r'^https?://i\.pinimg\.com/(?:236x|474x|564x|736x|1200x|originals)/(.+)$', re.I)

BOARD_TO_CATEGORY = (
    (('海报', 'poster', '主视觉', '封面', 'kv', '平面设计', '排版', 'typography', 'design'), 'poster'),
    (('电影', '分镜', '剧照', '人像', '摄影', '街拍', '时尚', 'film', 'cinema', 'portrait', 'photo', 'photography', 'movie', 'scene', 'still', 'cinematic', 'fashion'), 'film'),
    (('汽车', '跑车', '车摄', '人车', 'car', 'auto', 'porsche', 'ferrari', 'automotive'), 'automotive'),
    (('产品', '静物', '包装', 'product', 'watch', 'bottle'), 'product'),
    (('平面', '插畫', '插画', '动漫', '水墨', '国风', 'graphic', 'art', 'illustration'), 'graphic_art'),
)
UNSORTED_BOARD_KEYS = ('未整理', '未整理的点子', 'unsorted', 'all pins', 'all_pins', 'ideas', '其他')


def _match_category(text: str) -> str:
    low = (text or '').strip().casefold()
    if not low:
        return ''
    for kws, cat in BOARD_TO_CATEGORY:
        if any(k in low for k in kws):
            return cat
    return ''


def map_board_to_category(board: str, default_cat: str = 'graphic_art', description: str = '') -> str:
    low = (board or '').strip().casefold()
    if low and low not in UNSORTED_BOARD_KEYS:
        hit = _match_category(low)
        if hit:
            return hit
    if description:
        hit = _match_category(description)
        if hit:
            return hit
    return default_cat


def _safe_name(text: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', '_', (text or '').strip()).strip('_')
    return cleaned[:32] or 'ref'


def _normalize_pin_id(pin_url: str) -> str:
    raw = (pin_url or '').strip()
    if not raw:
        return ''
    m = re.search(r'/pin/([^/?#]+)', raw, re.I)
    return m.group(1).casefold() if m else raw.casefold()


def _is_dhash_dup(dh: str, ar: float, refs: list[tuple[str, float]]) -> bool:
    if not dh:
        return False
    for k_dh, k_ar in refs:
        if k_dh and visual.dhash_distance(dh, k_dh) <= 4 and max(ar / max(0.01, k_ar), k_ar / max(0.01, ar)) <= 1.15:
            return True
    return False


def _load_existing_index(dest: Path) -> dict:
    shas: set[str] = set()
    pin_ids: set[str] = set()
    dhashes: list[tuple[str, float]] = []
    if not dest.is_dir():
        return {'shas': shas, 'pin_ids': pin_ids, 'dhashes': dhashes}
    for meta_p in sorted(dest.rglob('*.meta.json')):
        try:
            meta = json.loads(meta_p.read_text(encoding='utf-8'))
        except Exception:
            continue
        sha = str(meta.get('source_sha256') or '').strip()
        if sha:
            shas.add(sha)
        pid = _normalize_pin_id(str(meta.get('pin_url') or ''))
        if pid:
            pin_ids.add(pid)
        dh = str(meta.get('dhash') or '').strip()
        if dh:
            w = int(meta.get('width') or 0)
            h = int(meta.get('height') or 0)
            dhashes.append((dh, (w / max(1, h)) if (w > 0 and h > 0) else 1.0))
    return {'shas': shas, 'pin_ids': pin_ids, 'dhashes': dhashes}


def _merge_pins_tsv(dest: Path, tsv_rows: list[tuple[str, str, str, str]]) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    tsv_out = dest / 'pins.tsv'
    new_files = {x[1] for x in tsv_rows}
    existing_rows: list[tuple[str, str, str, str]] = []
    if tsv_out.is_file():
        with open(tsv_out, encoding='utf-8', errors='replace') as f:
            for er in csv.DictReader(f, delimiter='\t'):
                ef = (er.get('file') or '').strip()
                if ef and ef not in new_files:
                    existing_rows.append((er.get('board', ''), ef, er.get('category', ''), er.get('sha256', '')))
    with open(tsv_out, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f, delimiter='\t')
        w.writerow(['board', 'file', 'category', 'sha256'])
        for r in existing_rows + tsv_rows:
            w.writerow(r)


def _unique_target_path(out_dir: Path, stem_prefix: str, ext: str, sha: str) -> Path:
    cand = out_dir / f'{stem_prefix}{ext}'
    if not cand.exists():
        return cand
    short = (sha or '')[:8] or 'dup'
    alt = out_dir / f'{stem_prefix}_{short}{ext}'
    idx = 2
    while alt.exists():
        alt = out_dir / f'{stem_prefix}_{short}_{idx}{ext}'
        idx += 1
    return alt


def ingest_pinterest(src_dir: str, dest_dir: str = '', *, min_long_edge: int = 800,
                     include_ai: bool = False, dry_run: bool = False) -> dict:
    src = Path(src_dir)
    dest = Path(dest_dir) if dest_dir else (store.home() / 'library')
    tsv = src / 'pins.tsv'
    if not tsv.is_file():
        return {'ok': False, 'error': f'未找到 pins.tsv：{tsv}'}

    with open(tsv, encoding='utf-8', errors='replace') as f:
        rows = list(csv.DictReader(f, delimiter='\t'))

    existing = _load_existing_index(dest)
    seen_pin_ids = set(existing['pin_ids'])
    candidates = []
    skipped_existing = 0
    skipped_missing = 0
    skipped_ai = 0
    skipped_low_res = 0
    skipped_unreadable = 0
    skipped_dup = 0

    for row in rows:
        board = (row.get('board') or '').strip()
        rel = (row.get('file') or '').strip()
        fpath = src / rel
        if not fpath.is_file():
            skipped_missing += 1
            continue
        pin_id = _normalize_pin_id(row.get('pin_url') or '')
        if pin_id and pin_id in seen_pin_ids:
            skipped_existing += 1
            continue
        desc = (row.get('description') or '').strip()
        slink = (row.get('source_link') or '').strip()
        if not include_ai and AI_TAG_RX.search(f'{desc} {slink}'):
            skipped_ai += 1
            continue
        info = visual.inspect_ref_image(str(fpath), min_long_edge=min_long_edge)
        iss = set(info.get('issues') or [])
        if 'unreadable' in iss or 'file_missing' in iss:
            skipped_unreadable += 1
            continue
        if 'low_res' in iss or 'extreme_aspect' in iss:
            skipped_low_res += 1
            continue
        cat = map_board_to_category(board, description=desc)
        area = int(info.get('width') or 0) * int(info.get('height') or 0)
        if pin_id:
            seen_pin_ids.add(pin_id)
        candidates.append({
            'row': row, 'board': board, 'category': cat, 'fpath': fpath,
            'info': info, 'area': area,
        })

    # 先按像素面积降序，保证去重时留下最高清版本
    candidates.sort(key=lambda c: -c['area'])
    kept: list[dict] = []
    seen_shas = set(existing['shas'])
    ref_dhashes = list(existing['dhashes'])
    for cand in candidates:
        info = cand['info']
        sha = info.get('sha256', '')
        if sha and sha in seen_shas:
            skipped_dup += 1
            continue
        dh = info.get('dhash', '')
        ar = float(info.get('aspect_ratio') or 1.0)
        if _is_dhash_dup(dh, ar, ref_dhashes):
            skipped_dup += 1
            continue
        if sha:
            seen_shas.add(sha)
        if dh:
            ref_dhashes.append((dh, ar))
        kept.append(cand)

    by_category: dict[str, int] = {}
    tsv_rows: list[tuple[str, str, str, str]] = []
    for k in kept:
        cat = k['category']
        by_category[cat] = by_category.get(cat, 0) + 1
        if dry_run:
            continue
        board_prefix = _safe_name(k['board'] or cat)
        ext = k['fpath'].suffix.lower()
        out_dir = dest / cat
        out_dir.mkdir(parents=True, exist_ok=True)
        out_img = _unique_target_path(out_dir, f'{board_prefix}_{k["fpath"].stem}', ext, k['info'].get('sha256', ''))
        shutil.copy2(k['fpath'], out_img)

        desc = ' '.join((k['row'].get('description') or '').split())[:120]
        meta = {
            'source_sha256': k['info'].get('sha256', ''),
            'board': k['board'],
            'category': cat,
            'pin_url': (k['row'].get('pin_url') or '').strip(),
            'source_link': (k['row'].get('source_link') or '').strip(),
            'width': k['info'].get('width', 0),
            'height': k['info'].get('height', 0),
            'long_edge': k['info'].get('long_edge', 0),
            'dhash': k['info'].get('dhash', ''),
            'seen_via': 'ingested',
            'dominant_decision': desc or f'{k["board"] or cat} 高清参考素材',
        }
        out_img.with_suffix('.meta.json').write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding='utf-8')
        tsv_rows.append((k['board'] or cat, f'{cat}/{out_img.name}', cat, k['info'].get('sha256', '')))

    if not dry_run:
        _merge_pins_tsv(dest, tsv_rows)

    return {
        'ok': True,
        'dry_run': dry_run,
        'source': str(src),
        'dest': str(dest),
        'total_rows': len(rows),
        'ingested': len(kept),
        'by_category': by_category,
        'skipped_existing': skipped_existing,
        'skipped_ai': skipped_ai,
        'skipped_low_res': skipped_low_res,
        'skipped_unreadable': skipped_unreadable,
        'skipped_dup': skipped_dup,
        'skipped_missing': skipped_missing,
    }


def pinimg_candidate_urls(img_url: str) -> list[str]:
    raw = (img_url or '').strip()
    if not raw:
        return []
    m = _PINIMG_RX.match(raw)
    if not m:
        return [raw]
    tail = m.group(1)
    ordered = [
        f'https://i.pinimg.com/originals/{tail}',
        f'https://i.pinimg.com/1200x/{tail}',
        f'https://i.pinimg.com/736x/{tail}',
        raw,
    ]
    out: list[str] = []
    for u in ordered:
        if u not in out:
            out.append(u)
    return out


def _read_manifest_rows(manifest: Path) -> list[dict]:
    if manifest.suffix.lower() == '.json':
        data = json.loads(manifest.read_text(encoding='utf-8'))
        if isinstance(data, dict):
            rows = data.get('pins') or data.get('items') or []
            return list(rows) if isinstance(rows, list) else []
        return list(data) if isinstance(data, list) else []
    with open(manifest, encoding='utf-8', errors='replace') as f:
        return list(csv.DictReader(f, delimiter='\t'))


def _detect_img_ext(data: bytes, url: str) -> str:
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.format and im.format.upper() in _FMT_TO_EXT:
                return _FMT_TO_EXT[im.format.upper()]
    except Exception:
        pass
    low = (url or '').split('?', 1)[0].lower()
    for ext in IMG_EXTS:
        if low.endswith(ext):
            return '.jpg' if ext == '.jpeg' else ext
    return '.jpg'


def ingest_manifest(manifest_path: str, dest_dir: str = '', *, min_long_edge: int = 800,
                    include_ai: bool = False, dry_run: bool = False,
                    timeout: float = 15.0, fetcher=None) -> dict:
    manifest = Path(manifest_path)
    dest = Path(dest_dir) if dest_dir else (store.home() / 'library')
    if not manifest.is_file():
        return {'ok': False, 'error': f'未找到 manifest：{manifest}'}

    rows = _read_manifest_rows(manifest)
    existing = _load_existing_index(dest)
    seen_pin_ids = set(existing['pin_ids'])
    seen_img_urls: set[str] = set()

    skipped_existing = 0
    skipped_ai = 0
    skipped_low_res = 0
    skipped_download = 0
    skipped_unreadable = 0
    skipped_dup = 0
    pending: list[dict] = []

    for row in rows:
        if not isinstance(row, dict):
            continue
        board = (row.get('board') or '').strip()
        pin_url = (row.get('pin_url') or '').strip()
        img_url = (row.get('img_url') or row.get('image_url') or '').strip()
        desc = (row.get('description') or '').strip()
        slink = (row.get('source_link') or '').strip()
        pin_id = _normalize_pin_id(pin_url)
        if pin_id and pin_id in seen_pin_ids:
            skipped_existing += 1
            continue
        if not pin_id and img_url and img_url in seen_img_urls:
            skipped_existing += 1
            continue
        if not include_ai and AI_TAG_RX.search(f'{desc} {slink}'):
            skipped_ai += 1
            continue
        if not img_url:
            skipped_download += 1
            continue
        if pin_id:
            seen_pin_ids.add(pin_id)
        if img_url:
            seen_img_urls.add(img_url)
        pending.append({
            'board': board, 'pin_url': pin_url, 'pin_id': pin_id,
            'img_url': img_url, 'desc': desc, 'slink': slink,
        })

    if dry_run:
        by_cat: dict[str, int] = {}
        for item in pending:
            c = map_board_to_category(item['board'], description=item['desc'])
            by_cat[c] = by_cat.get(c, 0) + 1
        return {
            'ok': True, 'dry_run': True, 'source': str(manifest), 'dest': str(dest),
            'total_rows': len(rows), 'candidates': len(pending), 'ingested': 0,
            'by_category': by_cat, 'skipped_existing': skipped_existing,
            'skipped_ai': skipped_ai, 'skipped_low_res': 0,
            'skipped_download': skipped_download, 'skipped_unreadable': 0, 'skipped_dup': 0,
        }

    def _default_fetch(url: str) -> bytes:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()

    get_bytes = fetcher or _default_fetch
    downloaded: list[dict] = []

    with tempfile.TemporaryDirectory(prefix='hex_pin_sync_') as td:
        tmp_root = Path(td)
        for idx, item in enumerate(pending):
            chosen = None
            saw_low_res = False
            saw_unreadable = False
            for cand_i, url in enumerate(pinimg_candidate_urls(item['img_url'])):
                try:
                    data = get_bytes(url)
                except Exception:
                    continue
                if not data:
                    continue
                ext = _detect_img_ext(data, url)
                tmp_path = tmp_root / f'pin_{idx}_{cand_i}{ext}'
                tmp_path.write_bytes(data)
                info = visual.inspect_ref_image(str(tmp_path), min_long_edge=min_long_edge)
                iss = set(info.get('issues') or [])
                if 'unreadable' in iss or 'file_missing' in iss:
                    saw_unreadable = True
                    continue
                if 'low_res' in iss or 'extreme_aspect' in iss:
                    saw_low_res = True
                    break
                chosen = {'fpath': tmp_path, 'ext': ext, 'info': info, 'used_url': url}
                break

            if not chosen:
                if saw_low_res:
                    skipped_low_res += 1
                elif saw_unreadable:
                    skipped_unreadable += 1
                else:
                    skipped_download += 1
                continue

            area = int(chosen['info'].get('width') or 0) * int(chosen['info'].get('height') or 0)
            downloaded.append({
                **item, **chosen,
                'category': map_board_to_category(item['board'], description=item['desc']),
                'area': area,
            })

        downloaded.sort(key=lambda c: -c['area'])
        kept: list[dict] = []
        seen_shas = set(existing['shas'])
        ref_dhashes = list(existing['dhashes'])
        for cand in downloaded:
            info = cand['info']
            sha = info.get('sha256', '')
            if sha and sha in seen_shas:
                skipped_dup += 1
                continue
            dh = info.get('dhash', '')
            ar = float(info.get('aspect_ratio') or 1.0)
            if _is_dhash_dup(dh, ar, ref_dhashes):
                skipped_dup += 1
                continue
            if sha:
                seen_shas.add(sha)
            if dh:
                ref_dhashes.append((dh, ar))
            kept.append(cand)

        by_category: dict[str, int] = {}
        tsv_rows: list[tuple[str, str, str, str]] = []
        for k in kept:
            cat = k['category']
            by_category[cat] = by_category.get(cat, 0) + 1
            board_prefix = _safe_name(k['board'] or cat)
            sha = k['info'].get('sha256', '')
            base_id = _safe_name(k['pin_id'] or sha[:12] or k['fpath'].stem)
            out_dir = dest / cat
            out_dir.mkdir(parents=True, exist_ok=True)
            out_img = _unique_target_path(out_dir, f'{board_prefix}_{base_id}', k['ext'], sha)
            shutil.copy2(k['fpath'], out_img)

            desc_short = ' '.join(k['desc'].split())[:120]
            meta = {
                'source_sha256': sha,
                'board': k['board'],
                'category': cat,
                'pin_url': k['pin_url'],
                'img_url': k['used_url'],
                'source_link': k['slink'],
                'width': k['info'].get('width', 0),
                'height': k['info'].get('height', 0),
                'long_edge': k['info'].get('long_edge', 0),
                'dhash': k['info'].get('dhash', ''),
                'seen_via': 'pinterest_web_sync',
                'dominant_decision': desc_short or f'{k["board"] or cat} 高清参考素材',
            }
            out_img.with_suffix('.meta.json').write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding='utf-8')
            tsv_rows.append((k['board'] or cat, f'{cat}/{out_img.name}', cat, sha))

    _merge_pins_tsv(dest, tsv_rows)
    return {
        'ok': True,
        'dry_run': False,
        'source': str(manifest),
        'dest': str(dest),
        'total_rows': len(rows),
        'ingested': len(kept),
        'by_category': by_category,
        'skipped_existing': skipped_existing,
        'skipped_ai': skipped_ai,
        'skipped_low_res': skipped_low_res,
        'skipped_download': skipped_download,
        'skipped_unreadable': skipped_unreadable,
        'skipped_dup': skipped_dup,
    }


def ingest_directory(src_dir: str, category: str, dest_dir: str = '', *,
                     min_long_edge: int = 800, dry_run: bool = False) -> dict:
    src = Path(src_dir)
    dest = Path(dest_dir) if dest_dir else (store.home() / 'library')
    if not src.is_dir():
        return {'ok': False, 'error': f'源目录不存在：{src}'}
    imgs = sorted(p for p in src.rglob('*') if p.is_file() and p.suffix.lower() in IMG_EXTS)
    existing = _load_existing_index(dest)
    kept, skipped_low, skipped_bad, skipped_dup = [], 0, 0, 0
    seen_shas = set(existing['shas'])
    ref_dhashes = list(existing['dhashes'])
    for p in imgs:
        info = visual.inspect_ref_image(str(p), min_long_edge=min_long_edge)
        iss = set(info.get('issues') or [])
        if 'unreadable' in iss:
            skipped_bad += 1
            continue
        if 'low_res' in iss or 'extreme_aspect' in iss:
            skipped_low += 1
            continue
        sha = info.get('sha256', '')
        if sha and sha in seen_shas:
            skipped_dup += 1
            continue
        dh = info.get('dhash', '')
        ar = float(info.get('aspect_ratio') or 1.0)
        if _is_dhash_dup(dh, ar, ref_dhashes):
            skipped_dup += 1
            continue
        if sha:
            seen_shas.add(sha)
        if dh:
            ref_dhashes.append((dh, ar))
        kept.append((p, info))
        if not dry_run:
            out_dir = dest / category
            out_dir.mkdir(parents=True, exist_ok=True)
            out_img = _unique_target_path(out_dir, p.stem, p.suffix.lower(), sha)
            shutil.copy2(p, out_img)
            out_img.with_suffix('.meta.json').write_text(json.dumps({
                'source_sha256': sha, 'category': category,
                'width': info.get('width', 0), 'height': info.get('height', 0),
                'long_edge': info.get('long_edge', 0), 'dhash': dh,
                'seen_via': 'ingested', 'dominant_decision': p.stem,
            }, ensure_ascii=False, indent=2), encoding='utf-8')
    return {
        'ok': True, 'dry_run': dry_run, 'dest': str(dest), 'category': category,
        'ingested': len(kept), 'skipped_low_res': skipped_low,
        'skipped_unreadable': skipped_bad, 'skipped_dup': skipped_dup,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='将本地 Pinterest 导出或参考图集清洗入库 HEX_HOME/library')
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--pinterest-dir', help='含 pins.tsv 与 pins/ 的 Pinterest 导出目录')
    g.add_argument('--manifest', help='含 Pinterest 网页抓图清单的 .tsv 或 .json 文件')
    g.add_argument('--dir', help='通用本地图片目录')
    ap.add_argument('--category', default='graphic_art', help='配合 --dir 指定的目标品类')
    ap.add_argument('--dest', default='', help='目标参考库路径（默认 HEX_HOME/library）')
    ap.add_argument('--min-long-edge', type=int, default=800, help='最低长边像素门槛（默认 800）')
    ap.add_argument('--include-ai', action='store_true', help='是否保留含 AI 标签的 pin')
    ap.add_argument('--dry-run', action='store_true', help='仅统计不写入磁盘')
    args = ap.parse_args(argv)
    if args.pinterest_dir:
        rep = ingest_pinterest(args.pinterest_dir, args.dest, min_long_edge=args.min_long_edge,
                               include_ai=args.include_ai, dry_run=args.dry_run)
    elif args.manifest:
        rep = ingest_manifest(args.manifest, args.dest, min_long_edge=args.min_long_edge,
                              include_ai=args.include_ai, dry_run=args.dry_run)
    else:
        rep = ingest_directory(args.dir, args.category, args.dest,
                               min_long_edge=args.min_long_edge, dry_run=args.dry_run)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep.get('ok') else 1


if __name__ == '__main__':
    raise SystemExit(main())
