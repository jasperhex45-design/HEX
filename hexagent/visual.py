"""视觉拼图与参考图像质检引擎（dev20/dev22）：
- 生成参考联系图与成图/局部对比板（纯图片 JPG）；
- 基于 Pillow 核查本地参考图物理尺寸、可读性与 8x8 dHash 近似重复（只读检测）。
"""
from __future__ import annotations

import hashlib
from pathlib import Path

CJK_FONTS = (
    'C:/Windows/Fonts/msyh.ttc',
    'C:/Windows/Fonts/simhei.ttf',
    '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
    '/System/Library/Fonts/PingFang.ttc',
)


def _load_font(ImageFont, size: int):
    for f in CJK_FONTS:
        if Path(f).is_file():
            try:
                return ImageFont.truetype(f, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _fit_height(im, target_h: int, Image):
    w = max(1, round(im.width * target_h / max(1, im.height)))
    return im.resize((w, target_h), Image.LANCZOS)


def _fit_box(im, max_w: int, max_h: int, Image):
    scale = min(max_w / max(1, im.width), max_h / max(1, im.height))
    nw, nh = max(1, round(im.width * scale)), max(1, round(im.height * scale))
    return im.resize((nw, nh), Image.LANCZOS)


def _draw_header(draw, x: int, y: int, w: int, h: int, text: str, font, bg=(24, 24, 28), fg=(245, 245, 248)):
    draw.rectangle([x, y, x + w, y + h], fill=bg)
    txt = (text or '')[:32]
    draw.text((x + 14, y + h // 2), txt, fill=fg, font=font, anchor='lm')


def build_reference_board(items: list[dict], out_path: str) -> dict:
    """将 2–4 个本地可读图片项拼成带 A/B/C/D 编号和简短手法说明的单张联系图 JPG。"""
    valid = [it for it in (items or []) if isinstance(it, dict) and isinstance(it.get('path'), str) and Path(it['path']).is_file()]
    if len(valid) < 2:
        return {'ok': False, 'reason': '可用本地参考图少于 2 张'}
    valid = valid[:4]
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return {'ok': False, 'reason': '未安装 Pillow，无法生成参考联系图'}

    cell_w, cell_h, hdr_h, gap = 560, 560, 52, 24
    cols = 2
    rows = (len(valid) + 1) // 2
    canvas_w = cols * cell_w + (cols + 1) * gap
    canvas_h = rows * (cell_h + hdr_h) + (rows + 1) * gap
    canvas = Image.new('RGB', (canvas_w, canvas_h), (18, 18, 22))
    draw = ImageDraw.Draw(canvas)
    font = _load_font(ImageFont, 22)

    rendered = []
    for idx, it in enumerate(valid):
        r, c = divmod(idx, cols)
        x0 = gap + c * (cell_w + gap)
        y0 = gap + r * (cell_h + hdr_h + gap)
        label = str(it.get('label') or chr(65 + idx)).strip()
        cap = str(it.get('caption') or Path(it['path']).stem).strip()
        header = f"{label}. {cap}" if cap else label
        _draw_header(draw, x0, y0, cell_w, hdr_h, header, font, bg=(34, 36, 44))
        draw.rectangle([x0, y0 + hdr_h, x0 + cell_w, y0 + hdr_h + cell_h], fill=(28, 28, 34))
        try:
            with Image.open(it['path']) as raw:
                im = raw.convert('RGB')
            fitted = _fit_box(im, cell_w - 8, cell_h - 8, Image)
            px = x0 + (cell_w - fitted.width) // 2
            py = y0 + hdr_h + (cell_h - fitted.height) // 2
            canvas.paste(fitted, (px, py))
            rendered.append({'label': label, 'path': it['path'], 'caption': cap})
        except OSError as e:
            draw.text((x0 + 20, y0 + hdr_h + 40), f'打不开: {e}'[:30], fill=(220, 120, 120), font=font)

    if len(rendered) < 2:
        return {'ok': False, 'reason': '可读参考图不足 2 张'}
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out, 'JPEG', quality=90)
    return {'ok': True, 'path': str(out), 'count': len(rendered), 'items': rendered}


def build_review_board(generated_path: str, ref_path: str | None = None,
                       crops: list[tuple[float, float, float, float]] | None = None,
                       out_path: str = '') -> dict:
    """生成出图对比与 100% 局部放大验收板 JPG：上半区（参考 vs 本版成图），下半区（关键局部放大）。"""
    gpath = Path(generated_path or '')
    if not gpath.is_file():
        return {'ok': False, 'reason': '生成图文件不存在'}
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return {'ok': False, 'reason': '未安装 Pillow，无法生成对比验收板'}

    try:
        with Image.open(gpath) as raw_g:
            gen_im = raw_g.convert('RGB')
    except OSError as e:
        return {'ok': False, 'reason': f'生成图打不开：{e}'}

    ref_im = None
    has_ref = False
    if ref_path and Path(ref_path).is_file():
        try:
            with Image.open(ref_path) as raw_r:
                ref_im = raw_r.convert('RGB')
            has_ref = True
        except OSError:
            ref_im = None

    top_h, crop_size, hdr_h, gap = 640, 460, 44, 24
    top_panels = []
    if ref_im is not None:
        top_panels.append(('参考标杆', _fit_height(ref_im, top_h, Image)))
    top_panels.append(('本版成图', _fit_height(gen_im, top_h, Image)))

    norm_crops = list(crops) if crops else [
        (0.25, 0.25, 0.75, 0.75),  # 核心主体区
        (0.15, 0.05, 0.85, 0.45),  # 上半部细节/文字区
    ]
    crop_panels = []
    for idx, (lx, ty, rx, by) in enumerate(norm_crops[:2], 1):
        x1 = max(0, min(gen_im.width - 1, round(lx * gen_im.width)))
        y1 = max(0, min(gen_im.height - 1, round(ty * gen_im.height)))
        x2 = max(x1 + 20, min(gen_im.width, round(rx * gen_im.width)))
        y2 = max(y1 + 20, min(gen_im.height, round(by * gen_im.height)))
        sub = gen_im.crop((x1, y1, x2, y2))
        crop_panels.append((f'局部放大 {idx}', _fit_box(sub, crop_size, crop_size, Image)))

    top_row_w = sum(im.width for _, im in top_panels) + gap * (len(top_panels) + 1)
    bot_row_w = len(crop_panels) * crop_size + gap * (len(crop_panels) + 1)
    canvas_w = max(top_row_w, bot_row_w)
    canvas_h = gap + hdr_h + top_h + gap + hdr_h + crop_size + gap
    canvas = Image.new('RGB', (canvas_w, canvas_h), (18, 18, 22))
    draw = ImageDraw.Draw(canvas)
    font = _load_font(ImageFont, 22)

    cur_x = (canvas_w - (sum(im.width for _, im in top_panels) + gap * (len(top_panels) - 1))) // 2
    for title, im in top_panels:
        _draw_header(draw, cur_x, gap, im.width, hdr_h, title, font, bg=(38, 42, 52))
        canvas.paste(im, (cur_x, gap + hdr_h))
        cur_x += im.width + gap

    bot_y = gap + hdr_h + top_h + gap
    cur_x = (canvas_w - (len(crop_panels) * crop_size + gap * (len(crop_panels) - 1))) // 2
    for title, im in crop_panels:
        _draw_header(draw, cur_x, bot_y, crop_size, hdr_h, title, font, bg=(42, 36, 44))
        draw.rectangle([cur_x, bot_y + hdr_h, cur_x + crop_size, bot_y + hdr_h + crop_size], fill=(26, 26, 30))
        px = cur_x + (crop_size - im.width) // 2
        py = bot_y + hdr_h + (crop_size - im.height) // 2
        canvas.paste(im, (px, py))
        cur_x += crop_size + gap

    if not out_path:
        out_path = str(gpath.with_name(gpath.stem + '-review-board.jpg'))
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out, 'JPEG', quality=90)
    return {'ok': True, 'path': str(out), 'has_ref': has_ref, 'crop_count': len(crop_panels)}


def compute_dhash(im) -> str:
    """计算图像 8x8 水平梯度感知哈希（16 位十六进制）。"""
    gray = im.convert('L').resize((9, 8))
    px = list(gray.get_flattened_data()) if hasattr(gray, 'get_flattened_data') else list(gray.getdata())
    bits = 0
    bit_idx = 0
    for y in range(8):
        row = y * 9
        for x in range(8):
            if px[row + x] > px[row + x + 1]:
                bits |= 1 << bit_idx
            bit_idx += 1
    return f'{bits:016x}'


def dhash_distance(h1: str, h2: str) -> int:
    """两条 16 位十六进制 dHash 的汉明距离。"""
    if not (h1 and h2):
        return 64
    return bin(int(h1, 16) ^ int(h2, 16)).count('1')


def inspect_ref_image(path: str, min_long_edge: int = 800) -> dict:
    """只读检查本地参考图：文件存在性、SHA256、宽高像素、纵横比与 dHash。"""
    p = Path(path or '')
    if not p.is_file():
        return {'ok': False, 'path': str(p), 'issues': ['file_missing']}
    sha = hashlib.sha256(p.read_bytes()).hexdigest()
    try:
        from PIL import Image
    except ImportError:
        return {'ok': True, 'pillow': False, 'path': str(p), 'sha256': sha, 'issues': []}
    try:
        with Image.open(p) as raw:
            w, h = raw.size
            dhash = compute_dhash(raw)
    except OSError:
        return {'ok': False, 'pillow': True, 'path': str(p), 'sha256': sha, 'issues': ['unreadable']}
    long_edge = max(w, h)
    ratio = round(w / max(1, h), 4)
    issues = []
    if long_edge < min_long_edge:
        issues.append('low_res')
    if w <= 0 or h <= 0 or max(w / max(1, h), h / max(1, w)) > 4.5:
        issues.append('extreme_aspect')
    return {
        'ok': not issues,
        'pillow': True,
        'path': str(p),
        'sha256': sha,
        'width': w,
        'height': h,
        'long_edge': long_edge,
        'aspect_ratio': ratio,
        'dhash': dhash,
        'issues': issues,
    }


def find_near_duplicates(records: list[dict], max_dist: int = 4, max_ratio_diff: float = 1.15) -> list[dict]:
    """筛出疑似重复/近似的本地参考图对（仅作复核提示，绝不自动删图）。"""
    valid = [r for r in (records or []) if isinstance(r, dict) and r.get('dhash') and r.get('path')]
    pairs = []
    for i in range(len(valid)):
        a = valid[i]
        ra = float(a.get('aspect_ratio') or 1.0)
        for j in range(i + 1, len(valid)):
            b = valid[j]
            if a['path'] == b['path']:
                continue
            rb = float(b.get('aspect_ratio') or 1.0)
            ratio_diff = max(ra / max(0.01, rb), rb / max(0.01, ra))
            dist = dhash_distance(a['dhash'], b['dhash'])
            if dist <= max_dist and ratio_diff <= max_ratio_diff:
                pairs.append({
                    'a': a['path'],
                    'b': b['path'],
                    'id_a': a.get('id', ''),
                    'id_b': b.get('id', ''),
                    'distance': dist,
                    'sha256_equal': bool(a.get('sha256') and a.get('sha256') == b.get('sha256')),
                })
    return pairs


def prepare_ref_image(src_path: str, out_path: str, *, mode: str = 'copy',
                      crop: tuple[int, int, int, int] | None = None,
                      erase: list[tuple[int, int, int, int]] | None = None,
                      size: tuple[int, int] | None = None,
                      threshold: int = 128, blur_radius: float = 24.0,
                      background: str = '#efefef', foreground: str = 'dark',
                      overwrite: bool = False) -> dict:
    """只读读取原图并导出清洗后参考图（支持裁剪、抹除文字块、剪影、线稿、模糊构图去细节）。"""
    if mode not in ('copy', 'silhouette', 'lineart', 'blur'):
        return {'ok': False, 'reason': f'不支持的 mode: {mode}'}
    src = Path(src_path or '')
    out = Path(out_path or '')
    if not src.is_file():
        return {'ok': False, 'reason': '原图不存在'}
    if src.resolve() == out.resolve():
        return {'ok': False, 'reason': '输出路径不能与原图相同（原图只读）'}
    if out.exists() and not overwrite:
        return {'ok': False, 'reason': '输出文件已存在，请换新路径或传 overwrite=True'}
    try:
        from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageOps
    except ImportError:
        return {'ok': False, 'reason': '未安装 Pillow，无法清洗参考图'}
    bg = ImageColor.getrgb(background)[:3]
    try:
        with Image.open(src) as opened:
            im = ImageOps.exif_transpose(opened).convert('RGBA')
    except OSError as exc:
        return {'ok': False, 'reason': f'原图打不开：{exc}'}
    w, h = im.size
    draw = ImageDraw.Draw(im)
    for box in erase or []:
        l, t, r, b = [int(v) for v in box]
        l, t = max(0, l), max(0, t)
        r, b = min(w, r), min(h, b)
        if r > l and b > t:
            draw.rectangle((l, t, r - 1, b - 1), fill=bg + (255,))
    if crop:
        l, t, r, b = [int(v) for v in crop]
        l, t = max(0, l), max(0, t)
        r, b = min(w, r), min(h, b)
        if r <= l or b <= t:
            return {'ok': False, 'reason': '无效裁剪范围'}
        im = im.crop((l, t, r, b))
    flat = Image.new('RGBA', im.size, bg + (255,))
    flat.alpha_composite(im)
    gray = ImageOps.grayscale(flat.convert('RGB'))
    if mode == 'silhouette':
        if foreground == 'alpha':
            res = im.getchannel('A').point(lambda v: 0 if v > threshold else 255).convert('RGB')
        elif foreground == 'dark':
            res = gray.point(lambda v: 0 if v < threshold else 255).convert('RGB')
        else:
            res = gray.point(lambda v: 0 if v > threshold else 255).convert('RGB')
    elif mode == 'lineart':
        res = gray.filter(ImageFilter.FIND_EDGES).point(lambda v: 0 if v > threshold else 255).convert('RGB')
        ImageDraw.Draw(res).rectangle((0, 0, res.width - 1, res.height - 1), outline='white')
    elif mode == 'blur':
        res = flat.convert('RGB').filter(ImageFilter.GaussianBlur(max(0.0, float(blur_radius))))
    else:
        res = flat.convert('RGB')
    if size and size[0] > 0 and size[1] > 0:
        resample = Image.Resampling.LANCZOS if hasattr(Image, 'Resampling') else Image.LANCZOS
        res = ImageOps.pad(res, (int(size[0]), int(size[1])), method=resample, color=bg)
    out.parent.mkdir(parents=True, exist_ok=True)
    res.save(out)
    return {'ok': True, 'path': str(out), 'width': res.width, 'height': res.height, 'mode': mode}


def apply_35mm_film_stock(src_path: str, out_path: str, *,
                          grain_strength: float = 0.36,
                          halation_strength: float = 0.22,
                          pro_mist: float = 0.22,
                          overwrite: bool = True) -> dict:
    """对成图做物理 35mm 柯达银盐胶片冲印后处理：
    1) Tiffen 1/4 Black Pro-Mist 黑柔微漫射（消除 AI 数码死锐边缘）
    2) Film Halation 高光边缘红橙色胶片光渗
    3) Kodak 2383 胶片洗印灰阶曲线（暗部微抬 + 高光柔和肩部）
    4) 500T 双尺度（细颗粒 + 中团簇）物理银盐粗颗粒（重点落在暗部与中间调）
    """
    src = Path(src_path or '')
    out = Path(out_path or '')
    if not src.is_file():
        return {'ok': False, 'reason': '原图不存在'}
    if src.resolve() == out.resolve():
        return {'ok': False, 'reason': '输出路径不能与原图相同'}
    if out.exists() and not overwrite:
        return {'ok': False, 'reason': '输出文件已存在'}
    try:
        from PIL import Image, ImageChops, ImageFilter, ImageOps
    except ImportError:
        return {'ok': False, 'reason': '未安装 Pillow，无法执行 35mm 胶片冲印后处理'}
    try:
        with Image.open(src) as opened:
            img = ImageOps.exif_transpose(opened).convert('RGB')
    except OSError as exc:
        return {'ok': False, 'reason': f'原图打不开：{exc}'}
    w, h = img.size

    # 1. Tiffen 1/4 Black Pro-Mist optical micro-bloom
    pm = max(0.0, min(0.6, float(pro_mist)))
    if pm > 0:
        soft = img.filter(ImageFilter.GaussianBlur(radius=1.2))
        img = Image.blend(img, soft, pm)

    # 2. Film Halation (warm red-amber glow bleeding around high-luminance edges)
    hs = max(0.0, min(0.6, float(halation_strength)))
    if hs > 0:
        luma = img.convert('L')
        hi = luma.point(lambda p: max(0, min(255, int((p - 165) * 2.8))))
        hi_blur = hi.filter(ImageFilter.GaussianBlur(radius=10.0))
        r, g, b = img.split()
        r = ImageChops.add(r, hi_blur.point(lambda p: int(p * hs)))
        g = ImageChops.add(g, hi_blur.point(lambda p: int(p * (hs * 0.36))))
        img = Image.merge('RGB', (r, g, b))

    # 3. Kodak 2383 photochemical curve (matte lifted blacks + compressed highlights)
    def _curve(p: int) -> int:
        x = p / 255.0
        y = 0.025 + 0.945 * (x ** 1.05)
        return max(0, min(255, int(y * 255)))

    r, g, b = img.split()
    r = r.point(_curve)
    g = g.point(_curve)
    b = b.point(lambda p: max(0, min(255, int(_curve(p) * 0.96))))
    img = Image.merge('RGB', (r, g, b))

    # 4. Multi-scale 35mm 500T organic silver-halide grain (fine + medium clump)
    gs = max(0.0, min(0.8, float(grain_strength)))
    if gs > 0:
        n_fine = Image.effect_noise((w, h), 24.0)
        bilinear = Image.Resampling.BILINEAR if hasattr(Image, 'Resampling') else Image.BILINEAR
        n_med = Image.effect_noise((max(1, w // 2), max(1, h // 2)), 28.0).resize((w, h), bilinear)
        grain = Image.blend(n_fine, n_med, 0.44)
        grain_rgb = Image.merge('RGB', (grain, grain, grain))
        over = ImageChops.overlay(img, grain_rgb)
        img = Image.blend(img, over, gs)

    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return {'ok': True, 'path': str(out), 'width': w, 'height': h, 'stock': 'kodak_500T_2383'}