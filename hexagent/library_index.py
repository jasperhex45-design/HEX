"""本地图库缩略采样，索引只保存尺寸、统计标签和文件身份。"""
from __future__ import annotations

import colorsys
import json
import os
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import store

IMG_EXTS = ('.png', '.jpg', '.jpeg', '.webp')
PROFILE = ('aspect', 'brightness', 'contrast', 'temperature', 'color_tags')
VISUAL_TERMS = (
    ('brightness', 'dark', ('暗调', '低调', '黑夜')),
    ('brightness', 'bright', ('明亮', '通透', '过曝')),
    ('contrast', 'high', ('高反差', '硬光')),
    ('contrast', 'soft', ('柔光', '柔和')),
    ('temperature', 'warm', ('暖色', '暖调')),
    ('temperature', 'cool', ('冷色', '蓝调', '青绿')),
    ('color_tags', '红橙', ('红橙',)),
    ('color_tags', '钴蓝', ('蓝调', '钴蓝')),
    ('color_tags', '青绿', ('青绿',)),
    ('color_tags', '黑白', ('黑白', '单色')),
    ('aspect', 'portrait', ('竖版', '竖图')),
    ('aspect', 'landscape', ('横版', '宽幅')),
    ('aspect', 'square', ('方图',)),
)


def _root(directory):
    return Path(directory) if directory else store.home() / 'library'


def _read(root):
    try:
        data = store.read_json(root / 'index.json', {})
    except RecursionError:
        return {}
    return data if isinstance(data, dict) else {}


def _entries(data):
    rows = data.get('entries')
    if not isinstance(rows, list):
        return {}
    required = (*PROFILE, 'width', 'height', 'ratio', 'saturation', 'category', 'size_bytes', 'mtime_ns')
    return {r['rel_path']: r for r in rows if isinstance(r, dict)
            and isinstance(r.get('rel_path'), str) and all(k in r for k in required)
            and isinstance(r['color_tags'], list)}


def load_index(library_dir: str | Path = '') -> dict[str, dict]:
    return _entries(_read(_root(library_dir)))


def _dimensions(width, height):
    aspect = 'square' if width == height else 'portrait' if width < height else 'landscape'
    return dict(width=width, height=height, aspect=aspect, ratio=round(width / height, 2))


def _header_size(path):
    """Pillow 缺失时仅解析尺寸所在的头部字段，不读取像素。"""
    with path.open('rb') as stream:
        h = stream.read(30)
        if h.startswith(b'\x89PNG\r\n\x1a\n') and h[12:16] == b'IHDR':
            return int.from_bytes(h[16:20], 'big'), int.from_bytes(h[20:24], 'big')
        if h[:4] == b'RIFF' and h[8:12] == b'WEBP' and len(h) == 30:
            if h[12:16] == b'VP8X':
                return 1 + int.from_bytes(h[24:27], 'little'), 1 + int.from_bytes(h[27:30], 'little')
            if h[12:16] == b'VP8L' and h[20] == 0x2f:
                bits = int.from_bytes(h[21:25], 'little')
                return 1 + (bits & 0x3fff), 1 + ((bits >> 14) & 0x3fff)
            if h[12:16] == b'VP8 ' and h[23:26] == b'\x9d\x01\x2a':
                return int.from_bytes(h[26:28], 'little') & 0x3fff, int.from_bytes(h[28:30], 'little') & 0x3fff
        if h[:2] == b'\xff\xd8':
            stream.seek(2)
            while stream.read(1) == b'\xff':
                marker = stream.read(1)
                while marker == b'\xff':
                    marker = stream.read(1)
                if not marker or marker in (b'\xda', b'\xd9'):
                    break
                length = int.from_bytes(stream.read(2), 'big')
                if length < 2:
                    break
                if 0xc0 <= marker[0] <= 0xcf and marker[0] not in (0xc4, 0xc8, 0xcc):
                    frame = stream.read(5)
                    return int.from_bytes(frame[3:5], 'big'), int.from_bytes(frame[1:3], 'big')
                stream.seek(length - 2, 1)
    return 0, 0


def _features(path, max_side, image_module):
    if image_module is None:
        row = dict(width=None, height=None, ratio=None, aspect='', brightness='', contrast='',
                   temperature='', saturation='', color_tags=[])
        w, h = _header_size(path)
        if w and h:
            row.update(_dimensions(w, h))
        return row
    from PIL import ImageStat
    with image_module.open(path) as original:
        w, h = original.size
        size = _dimensions(h, w) if original.getexif().get(274) in (5, 6, 7, 8) else _dimensions(w, h)
        original.thumbnail((max_side, max_side))
        rgb = original.convert('RGB')
    luminance = ImageStat.Stat(rgb.convert('L'))
    brightness = luminance.mean[0]
    hues = Counter()
    chroma = warmth = 0
    for count, (r, g, b) in rgb.getcolors(maxcolors=rgb.width * rgb.height):
        hue, saturation, value = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        weight = count * saturation * value
        warmth += count * (r - b)
        chroma += weight
        if weight:
            angle = hue * 360
            tag = ('红橙' if angle < 47 or angle >= 340 else '黄' if angle < 70 else
                   '青绿' if angle < 192 else '钴蓝' if angle < 265 else '紫')
            hues[tag] += weight
    pixels = rgb.width * rgb.height
    # 小面积高饱和强调色也能决定暗调照片的色相。
    dominant = hues.most_common(1)[0][0] if chroma / pixels > 0.012 else '黑白'
    delta = warmth / pixels
    contrast = max(luminance.stddev[0], max(ImageStat.Stat(rgb).stddev) * 0.75)
    return dict(**size, brightness='dark' if brightness < 85 else 'bright' if brightness >= 165 else 'mid',
                contrast='high' if contrast >= 42 else 'soft' if contrast < 22 else 'mid',
                temperature='warm' if delta > 5 else 'cool' if delta < -5 else 'neutral',
                saturation='vivid' if chroma / pixels >= 0.16 else 'muted', color_tags=[dominant])


def build_index(library_dir: str | Path = '', *, max_side: int = 128) -> dict:
    if max_side < 1:
        raise ValueError('max_side 必须大于零')
    try:
        from PIL import Image
    except ImportError:
        Image = None
    decode_errors = (OSError, ValueError, SyntaxError) + ((Image.DecompressionBombError,) if Image else ())
    root = _root(library_dir)
    root.mkdir(parents=True, exist_ok=True)
    path = root / 'index.json'
    settings = dict(max_side=max_side, decoder='pillow' if Image else 'header')
    data = _read(root)
    old = _entries(data) if data.get('settings') == settings else {}
    rows = []
    reused = skipped = 0
    for directory, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.') and d not in ('_boards', '_quarantine'))
        for name in sorted(names):
            p = Path(directory) / name
            if p.suffix.lower() not in IMG_EXTS or p.is_symlink():
                continue
            rel = p.relative_to(root)
            key = rel.as_posix()
            try:
                stat = p.stat()
                previous = old.get(key, {})
                if (previous.get('mtime_ns'), previous.get('size_bytes')) == (stat.st_mtime_ns, stat.st_size):
                    rows.append(previous)
                    reused += 1
                    continue
                features = _features(p, max_side, Image)
            except decode_errors:
                skipped += 1
                continue
            rows.append(dict(**features, category=rel.parts[0] if len(rel.parts) > 1 else '',
                             rel_path=key, mtime_ns=stat.st_mtime_ns, size_bytes=stat.st_size))
    with NamedTemporaryFile(dir=root, prefix='.index-', suffix='.tmp', delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        tmp_path.write_text(json.dumps(dict(settings=settings, entries=rows), ensure_ascii=False), encoding='utf-8')
        os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)
    return dict(ok=True, library_dir=str(root), index_path=str(path), total=len(rows),
                indexed=len(rows) - reused, reused=reused, skipped=skipped)
