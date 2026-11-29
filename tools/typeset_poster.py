"""HEX 无头矢量海报排版命令行渲染器（tools/typeset_poster.py）。

调用纯逻辑模块 hexagent.typeset.build_poster_html，通过本机 Edge/Chrome 无头模式
进行 1:1 像素级矢量字体合成（保持 hexagent/* 核心包零子进程安全边界）。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image
from hexagent import typeset


def find_headless_browser() -> str | None:
    candidates = [
        r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
        r'C:\Program Files\Microsoft\Edge\Application\msedge.exe',
        r'C:\Program Files\Google\Chrome\Application\chrome.exe',
        r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    for cmd in ('msedge', 'chrome', 'google-chrome', 'chromium'):
        found = shutil.which(cmd)
        if found:
            return found
    return None


def render_custom_html(
    base_image: str,
    out_path: str,
    html_file: str,
    *,
    fg_mask_image: str | None = None,
) -> dict:
    """自由定制模式：读取 Agent 为当前底图现场编写的 HTML/CSS/SVG 并 1:1 无头渲染。"""
    src = Path(base_image)
    out = Path(out_path)
    hf = Path(html_file)
    if not src.is_file():
        return {'ok': False, 'reason': f'底图不存在：{src}'}
    if not hf.is_file():
        return {'ok': False, 'reason': f'定制 HTML 文件不存在：{hf}'}
    with Image.open(src) as im:
        w, h = im.size
    out.parent.mkdir(parents=True, exist_ok=True)
    browser = find_headless_browser()
    if not browser:
        return {'ok': False, 'reason': '未找到无头 Edge/Chrome，无法执行自由 HTML/SVG 渲染'}
    raw_html = hf.read_text(encoding='utf-8')
    full_html = typeset.wrap_custom_html(str(src), w, h, raw_html, fg_mask_image=fg_mask_image)
    with tempfile.TemporaryDirectory(prefix='hex_freeform_') as td:
        compiled = Path(td) / 'freeform.html'
        compiled.write_text(full_html, encoding='utf-8')
        cmd = [
            browser, '--headless=new', '--disable-gpu', '--hide-scrollbars',
            '--force-device-scale-factor=1', f'--window-size={w},{h}',
            f'--screenshot={out.resolve()}', compiled.resolve().as_uri(),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if proc.returncode == 0 and out.is_file() and out.stat().st_size > 1000:
            return {'ok': True, 'engine': 'headless_chromium', 'mode': 'freeform_html', 'path': str(out), 'width': w, 'height': h}
        return {'ok': False, 'reason': f'无头渲染失败：{proc.stderr.strip()[:240]}'}


def render_poster(
    base_image: str,
    out_path: str,
    *,
    layout: str = 'T1',
    title: str = '',
    subtitle: str = '',
    meta_top_left: str = '',
    meta_top_right: str = '',
    meta_bottom_left: str = '',
    meta_bottom_right: str = '',
    accent_color: str = '#E3262E',
    text_color: str = '#F5F6F2',
    fg_mask_image: str | None = None,
) -> dict:
    src = Path(base_image)
    out = Path(out_path)
    if not src.is_file():
        return {'ok': False, 'reason': f'底图不存在：{src}'}
    with Image.open(src) as im:
        w, h = im.size
    out.parent.mkdir(parents=True, exist_ok=True)
    browser = find_headless_browser()
    if browser:
        html_str = typeset.build_poster_html(
            str(src), w, h, layout=layout, title=title, subtitle=subtitle,
            meta_top_left=meta_top_left, meta_top_right=meta_top_right,
            meta_bottom_left=meta_bottom_left, meta_bottom_right=meta_bottom_right,
            accent_color=accent_color, text_color=text_color, fg_mask_image=fg_mask_image,
        )
        with tempfile.TemporaryDirectory(prefix='hex_typeset_') as td:
            html_file = Path(td) / 'poster.html'
            html_file.write_text(html_str, encoding='utf-8')
            cmd = [
                browser, '--headless=new', '--disable-gpu', '--hide-scrollbars',
                '--force-device-scale-factor=1', f'--window-size={w},{h}',
                f'--screenshot={out.resolve()}', html_file.resolve().as_uri(),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            if proc.returncode == 0 and out.is_file() and out.stat().st_size > 1000:
                return {'ok': True, 'engine': 'headless_chromium', 'layout': layout.upper(), 'path': str(out), 'width': w, 'height': h}
    return typeset.render_poster_pillow(str(src), str(out), layout=layout, title=title, text_color=text_color)


def main() -> int:
    ap = argparse.ArgumentParser(description='HEX 自由矢量海报排版渲染器（支持 --html-file 自由定制模式与 T1–T6 脚手架）')
    ap.add_argument('--base', required=True, help='极净无字底图路径')
    ap.add_argument('--out', required=True, help='输出合成海报路径')
    ap.add_argument('--html-file', default=None, help='【推荐】Agent 为当前底图现场定制的 HTML/CSS/SVG 文件路径')
    ap.add_argument('--layout', default='T1', choices=['T1', 'T2', 'T3', 'T4', 'T5', 'T6'])
    ap.add_argument('--title', default='')
    ap.add_argument('--subtitle', default='')
    ap.add_argument('--tl', default='')
    ap.add_argument('--tr', default='')
    ap.add_argument('--bl', default='')
    ap.add_argument('--br', default='')
    ap.add_argument('--accent', default='#E3262E')
    ap.add_argument('--color', default='#F5F6F2')
    ap.add_argument('--fg-mask', default=None)
    args = ap.parse_args()
    if args.html_file:
        res = render_custom_html(args.base, args.out, args.html_file, fg_mask_image=args.fg_mask)
    else:
        if not args.title:
            print(json.dumps({'ok': False, 'reason': '脚手架模式必须提供 --title，或使用 --html-file 自由定制模式'}, ensure_ascii=False))
            return 1
        res = render_poster(
            args.base, args.out, layout=args.layout, title=args.title, subtitle=args.subtitle,
            meta_top_left=args.tl, meta_top_right=args.tr, meta_bottom_left=args.bl,
            meta_bottom_right=args.br, accent_color=args.accent, text_color=args.color,
            fg_mask_image=args.fg_mask,
        )
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res.get('ok') else 1


if __name__ == '__main__':
    raise SystemExit(main())
