"""Apply a reviewed local-library curation manifest while preserving image bytes."""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hexagent import dissect, store, visual  # noqa: E402

CATEGORIES = ('poster', 'film', 'graphic_art', 'product', 'automotive')
EXCLUDED = {'_quarantine', '_boards', 'playbook'}


def _inside(lib: Path, rel: str | Path) -> Path:
    p = Path(str(rel).replace('\\', '/'))
    if p.is_absolute() or not p.parts or '..' in p.parts:
        raise ValueError(f'Expected a library-relative path: {rel}')
    target = (lib / p).resolve()
    if not target.is_relative_to(lib):
        raise ValueError(f'Path leaves library: {rel}')
    return target


def _active(lib: Path, p: Path) -> bool:
    return not any(part in EXCLUDED or part.startswith(('.', '_'))
                   for part in p.relative_to(lib).parts[:-1])


def apply_manifest(library_dir: str | Path = '', manifest_path: str | Path = '', *,
                   dry_run: bool = False) -> dict:
    """Plan all edits first; dry runs report changes without writing any files.

    Counts reflect changed images, cards and copies. Forced board rebuilding is
    reported separately, so repeated applications leave the library content intact.
    """
    lib = (Path(library_dir) if library_dir else store.home() / 'library').resolve()
    mpath = Path(manifest_path) if manifest_path else lib / 'curated_manifest.json'
    manifest = json.loads(mpath.read_text(encoding='utf-8'))
    patterns = manifest.get('spam_patterns') or []
    spam_rx = re.compile('|'.join(f'(?:{p})' for p in patterns), re.I) if patterns else None
    report = dict(ok=True, quarantined=0, reclassified=0, curated_updated=0,
                  spam_cleaned=0, exemplars_copied=0, exemplars_removed=0, boards_rebuilt=0)

    # Track planned moves so later steps and dry runs see the same final paths.
    origins: dict[Path, Path] = {}
    removed: set[Path] = set()
    meta_origins: dict[Path, Path] = {}
    removed_meta: set[Path] = set()
    moves: list[tuple[Path, Path]] = []
    updates: dict[Path, dict] = {}
    copies: list[tuple[Path, Path]] = []

    def exists(p: Path) -> bool:
        return p not in removed and origins.get(p, p).is_file()

    def meta_at(side: Path) -> dict:
        if side in updates:
            return dict(updates[side])
        original = meta_origins.get(side, side)
        if not original.is_file():
            return {}
        meta = json.loads(original.read_text(encoding='utf-8'))
        if not isinstance(meta, dict):
            raise ValueError(f'Metadata must be an object: {original}')
        return meta

    def meta_for(img: Path) -> dict:
        return meta_at(img.with_suffix('.meta.json'))

    def update_meta(img: Path, patch: dict, *, drop: tuple[str, ...] = ()) -> bool:
        old = meta_for(img)
        new = {k: v for k, v in old.items() if k not in drop}
        new.update(patch)
        if new == old:
            return False
        updates[img.with_suffix('.meta.json')] = new
        return True

    def move_pair(src: Path, dst: Path) -> None:
        if exists(dst) or dst.with_suffix('.meta.json').exists():
            raise FileExistsError(f'Refusing to replace an existing library item: {dst}')
        moves.append((src, dst))
        origins[dst] = origins.pop(src, src)
        removed.add(src)
        old_side = src.with_suffix('.meta.json')
        new_side = dst.with_suffix('.meta.json')
        meta_origins[new_side] = meta_origins.pop(old_side, old_side)
        removed_meta.add(old_side)
        if old_side in updates:
            updates[new_side] = updates.pop(old_side)

    quarantined: set[Path] = set()
    for entry in manifest.get('quarantine') or []:
        src = _inside(lib, entry['rel_path'])
        dst = _inside(lib, Path('_quarantine') / src.relative_to(lib))
        quarantined.add(src)
        if exists(src):
            move_pair(src, dst)
            report['quarantined'] += 1
        if exists(dst):
            update_meta(dst, {'status': 'quarantined', 'quarantine_reason': entry.get('reason', '')})

    reclassified: dict[Path, tuple[Path, str]] = {}
    for entry in manifest.get('reclassify') or []:
        src = _inside(lib, entry['from_rel'])
        category = entry['to_category']
        if category not in CATEGORIES:
            raise ValueError(f'Unknown library category: {category}')
        dst = _inside(lib, Path(category) / src.name)
        reclassified[src] = (dst, category)
        if exists(src) and src != dst:
            move_pair(src, dst)
            report['reclassified'] += 1
        if exists(dst):
            update_meta(dst, {'category': category})

    for card in manifest.get('curated_cards') or []:
        img = _inside(lib, card['rel_path'])
        if not exists(img) or not _active(lib, img):
            continue
        meta = meta_for(img)
        origin_conf = str(card.get('origin_confidence') or 'unverified').strip()
        is_suspect = origin_conf == 'ai_or_cgi_suspect'
        interpretation = card.get('interpretation') if 'interpretation' in card else card.get('design_rationale', '')
        attribution = card.get('attribution', '') if 'attribution' in card else ''
        patch = {
            'status': 'curated', 'seen_via': 'view_image',
            'anchor': False if is_suspect else bool(card.get('anchor', False)),
            'dominant_decision': card['dominant_decision'],
            'attribution': attribution,
            'interpretation': interpretation,
            'origin_confidence': origin_conf,
            'transfer_conditions': card.get('transfer_conditions', ''),
            'do_not_transfer': card.get('do_not_transfer', ''),
            'technique_id': card.get('technique_id', ''),
            'lookdev_axes': card.get('lookdev_axes', {}),
        }
        fields = ('source_sha256', 'width', 'height', 'long_edge', 'dhash')
        if any(not meta.get(k) for k in fields):
            info = visual.inspect_ref_image(str(origins.get(img, img)))
            for k in fields:
                value = info.get('sha256' if k == 'source_sha256' else k)
                if not meta.get(k) and value is not None:
                    patch[k] = value
        if update_meta(img, patch, drop=('author_or_award', 'design_rationale')):
            report['curated_updated'] += 1

    sidecars = (set(lib.rglob('*.meta.json')) - removed_meta) | set(updates) | set(meta_origins)
    for side in sorted(sidecars):
        if not _active(lib, side):
            continue
        meta = meta_at(side)
        decision = str(meta.get('dominant_decision') or '').strip()
        raw_stem = side.name[:-len('.meta.json')]
        if meta.get('status') != 'curated' and decision and (
                (spam_rx is not None and spam_rx.search(decision)) or decision == raw_stem):
            updates[side] = {**meta, 'dominant_decision': ''}
            report['spam_cleaned'] += 1

    destinations: set[Path] = set()
    stale_exemplars: list[Path] = []
    for ref_subpath, sources in (manifest.get('playbook_exemplars') or {}).items():
        pb_dir = _inside(lib, Path('playbook') / ref_subpath)
        expected_in_dir: set[Path] = set()
        for idx, src_rel in enumerate(sources, 1):
            src = _inside(lib, src_rel)
            if not exists(src) or not _active(lib, src):
                continue
            dst = pb_dir / f'{idx:02d}_{src.name}'
            if dst in destinations:
                raise ValueError(f'Duplicate exemplar target: {dst}')
            destinations.add(dst)
            expected_in_dir.add(dst)
            original = origins.get(src, src)
            if not dst.is_file() or dst.read_bytes() != original.read_bytes():
                copies.append((src, dst))
                report['exemplars_copied'] += 1
        if pb_dir.is_dir():
            for existing_f in sorted(pb_dir.iterdir()):
                if existing_f.is_file() and existing_f.suffix.lower() in dissect.IMG_EXTS and existing_f not in expected_in_dir:
                    stale_exemplars.append(existing_f)
                    report['exemplars_removed'] += 1

    pins = lib / 'pins.tsv'
    tsv_text = None
    if pins.is_file():
        with pins.open(encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f, delimiter='\t')
            fieldnames = reader.fieldnames or []
            rows = list(reader)
        valid = []
        for row in rows:
            raw = row.get('file') or ''
            if not raw:
                continue
            img = _inside(lib, raw)
            if img in quarantined:
                continue
            if img in reclassified:
                img, category = reclassified[img]
                row['file'] = img.relative_to(lib).as_posix()
                if 'category' in fieldnames:
                    row['category'] = category
            if exists(img) and _active(lib, img):
                valid.append(row)
        buf = io.StringIO(newline='')
        writer = csv.DictWriter(buf, fieldnames=fieldnames, delimiter='\t', lineterminator='\n')
        writer.writeheader()
        writer.writerows(valid)
        tsv_text = buf.getvalue()

    if not dry_run:
        for src, dst in moves:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            side = src.with_suffix('.meta.json')
            if side.is_file():
                shutil.move(str(side), str(dst.with_suffix('.meta.json')))
        for side, meta in updates.items():
            store.write_json(side, meta)
        for src, dst in copies:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        for obsolete in stale_exemplars:
            if obsolete.is_file():
                obsolete.unlink()
        if tsv_text is not None and pins.read_text(encoding='utf-8') != tsv_text:
            tmp = pins.with_suffix('.tsv.tmp')
            tmp.write_text(tsv_text, encoding='utf-8', newline='')
            tmp.replace(pins)
        occupied = {p.relative_to(lib).parts[0]
                    for p in dissect._collect_library_files(library_dir=lib)}
        for category in CATEGORIES:
            board = dissect.library_board(category, force=True, library_dir=lib)
            if not board.get('ok'):
                report['ok'] = False
                report.setdefault('errors', []).extend(board.get('errors') or [f'Board failed: {category}'])
            # Search can match another category's captions; an empty category
            # must not retain a historical board because of those fuzzy hits.
            if category not in occupied or (board.get('ok') and board.get('count', 0) == 0):
                for suffix in ('.jpg', '.sig'):
                    stale = lib / '_boards' / f'{category}{suffix}'
                    if stale.is_file():
                        stale.unlink()
            elif board.get('ok') and board.get('count', 0) > 1:
                report['boards_rebuilt'] += 1
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Apply a reviewed HEX library curation manifest')
    parser.add_argument('--library', default='')
    parser.add_argument('--manifest', default='')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)
    try:
        report = apply_manifest(args.library, args.manifest, dry_run=args.dry_run)
    except (OSError, ValueError, KeyError) as exc:
        report = {'ok': False, 'errors': [str(exc)]}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
