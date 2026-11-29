"""HEX 专业字体设计与自由矢量排版引擎（hexagent.typeset）。

核心理念（Vision-in-the-Loop Freeform Art Direction）：
- 字体库（HEX 数据目录下的 fonts，5 大字体人格）与无头 Chromium/Edge 渲染器是自由画笔，不是死板模具；
- 推荐工作流：模型出极净无字底图 → 多模态看底图读出真实暗区、负空间与引导线角度 →
  现场为该张图定制专属 HTML/CSS/SVG 排版（通过 wrap_custom_html 注入本地字体与底图）→
  无头 1:1 像素渲染 → 自己看图挑刺微调（改两行 CSS 1 秒重渲）→ 交付；
- 内置 T1–T6 仅作为快速原型脚手架，绝不作为强制固定模板。
"""
from __future__ import annotations

import base64
import html
import json
import os
from pathlib import Path
from typing import Any

from . import store

_KNOWLEDGE_DIR = Path(__file__).resolve().parent / 'knowledge'


def fonts_dir() -> Path:
    hex_home = str(store.home())
    p = Path(hex_home) / 'fonts'
    p.mkdir(parents=True, exist_ok=True)
    return p


def load_typography_config() -> dict[str, Any]:
    cfg_path = _KNOWLEDGE_DIR / 'typography.json'
    if cfg_path.is_file():
        return json.loads(cfg_path.read_text(encoding='utf-8'))
    return {'font_voices': {}, 'layouts': {}}


def list_installed_fonts() -> list[dict[str, Any]]:
    fdir = fonts_dir()
    out = []
    for p in sorted(fdir.iterdir()):
        if p.is_file() and p.suffix.lower() in ('.ttf', '.otf', '.ttc', '.woff2'):
            out.append({'name': p.name, 'path': str(p), 'size': p.stat().st_size})
    return out


def _file_uri(path: str | Path) -> str:
    return Path(path).resolve().as_uri()


def _font_face_css(fdir: Path) -> str:
    mapping = [
        ('HexUnbounded', 'Unbounded-VF.ttf', 'normal'),
        ('HexSyne', 'Syne-VF.ttf', 'normal'),
        ('HexSpaceGrotesk', 'SpaceGrotesk-VF.ttf', 'normal'),
        ('HexBricolage', 'BricolageGrotesque-VF.ttf', 'normal'),
        ('HexOswald', 'Oswald-VF.ttf', 'normal'),
        ('HexAnton', 'Anton-Regular.ttf', 'normal'),
        ('HexBebas', 'BebasNeue-Regular.ttf', 'normal'),
        ('HexBodoni', 'BodoniModa-VF.ttf', 'normal'),
        ('HexBodoni', 'BodoniModa-Italic-VF.ttf', 'italic'),
        ('HexInstrument', 'InstrumentSerif-Regular.ttf', 'normal'),
        ('HexInstrument', 'InstrumentSerif-Italic.ttf', 'italic'),
        ('HexCormorant', 'CormorantGaramond-VF.ttf', 'normal'),
        ('HexCormorant', 'CormorantGaramond-Italic.ttf', 'italic'),
        ('HexMono', 'JetBrainsMono-VF.ttf', 'normal'),
        ('HexNotoSerifSC', 'NotoSerifSC-VF.ttf', 'normal'),
        ('HexNotoSansSC', 'NotoSansSC-VF.ttf', 'normal'),
        ('HexMaShanZheng', 'MaShanZheng-Regular.ttf', 'normal'),
        ('HexZCOOLXiaoWei', 'ZCOOLXiaoWei-Regular.ttf', 'normal'),
        ('HexZCOOLHuangYou', 'ZCOOLQingKeHuangYou-Reg.ttf', 'normal'),
    ]
    rules = []
    for family, fname, style in mapping:
        fp = fdir / fname
        if fp.is_file():
            rules.append(
                f"@font-face {{ font-family: '{family}'; src: url('{_file_uri(fp)}') format('truetype'); "
                f"font-weight: 100 900; font-style: {style}; }}"
            )
    return '\n'.join(rules)


def _img_data_uri(path: str | Path) -> str:
    p = Path(path)
    ext = p.suffix.lower().lstrip('.')
    mime = 'image/jpeg' if ext in ('jpg', 'jpeg') else f'image/{ext or "png"}'
    b64 = base64.b64encode(p.read_bytes()).decode('ascii')
    return f'data:{mime};base64,{b64}'


def _build_html(
    base_image: str,
    width: int,
    height: int,
    layout: str,
    title: str,
    subtitle: str = '',
    meta_top_left: str = '',
    meta_top_right: str = '',
    meta_bottom_left: str = '',
    meta_bottom_right: str = '',
    accent_color: str = '#E3262E',
    text_color: str = '#F5F6F2',
    fg_mask_image: str | None = None,
) -> str:
    fcss = _font_face_css(fonts_dir())
    bg_uri = _img_data_uri(base_image)
    t_esc = html.escape(title)
    s_esc = html.escape(subtitle)
    tl_esc = html.escape(meta_top_left)
    tr_esc = html.escape(meta_top_right)
    bl_esc = html.escape(meta_bottom_left)
    br_esc = html.escape(meta_bottom_right)
    u = min(width, height) / 1000.0  # responsive scale unit

    fg_layer = ''
    if fg_mask_image and os.path.isfile(fg_mask_image):
        fg_uri = _img_data_uri(fg_mask_image)
        fg_layer = f'<img class="fg-mask" src="{fg_uri}" />'

    layout = (layout or 'T1').upper()
    if layout == 'T1':
        # Swiss Asymmetric Grid + 4-Corner Micro-Typography + 0.5px Hairlines
        body = f"""
        <div class="canvas">
          <img class="bg" src="{bg_uri}" />
          <div class="t1-top-bar">
            <div class="mono-block">{tl_esc}</div>
            <div class="mono-block right">{tr_esc}</div>
          </div>
          <div class="t1-rule-top"></div>
          <div class="t1-hero">
            <div class="t1-title">{t_esc}</div>
            <div class="t1-sub-row">
              <span class="t1-dot"></span>
              <span class="t1-sub">{s_esc}</span>
            </div>
          </div>
          {fg_layer}
          <div class="t1-bottom-bar">
            <div class="mono-block">{bl_esc}</div>
            <div class="mono-block right">{br_esc}</div>
          </div>
        </div>
        """
        extra_css = f"""
        .t1-top-bar {{
          position: absolute; top: {36*u:.1f}px; left: {48*u:.1f}px; right: {48*u:.1f}px;
          display: flex; justify-content: space-between; align-items: flex-start;
          color: {text_color}; opacity: 0.82;
        }}
        .t1-rule-top {{
          position: absolute; top: {84*u:.1f}px; left: {48*u:.1f}px; right: {48*u:.1f}px;
          height: {max(1.0, 1.2*u):.1f}px; background: {text_color}; opacity: 0.28;
        }}
        .t1-hero {{
          position: absolute; top: {104*u:.1f}px; left: {44*u:.1f}px; right: {48*u:.1f}px;
          display: flex; flex-direction: column; align-items: flex-start;
        }}
        .t1-title {{
          font-family: 'HexSyne', 'HexSpaceGrotesk', 'HexDIN', sans-serif;
          font-weight: 800; font-size: {195*u:.1f}px; line-height: 0.86;
          letter-spacing: -0.04em; color: {text_color};
        }}
        .t1-sub-row {{
          margin-top: {22*u:.1f}px; margin-left: {6*u:.1f}px;
          display: flex; align-items: center; gap: {14*u:.1f}px;
        }}
        .t1-dot {{
          width: {9*u:.1f}px; height: {9*u:.1f}px; background: {accent_color}; display: inline-block;
        }}
        .t1-sub {{
          font-family: 'HexSpaceGrotesk', 'HexDIN', sans-serif;
          font-weight: 500; font-size: {20*u:.1f}px; letter-spacing: 0.30em;
          color: {text_color}; opacity: 0.92; text-transform: uppercase;
        }}
        .t1-bottom-bar {{
          position: absolute; bottom: {34*u:.1f}px; left: {48*u:.1f}px; right: {48*u:.1f}px;
          display: flex; justify-content: space-between; align-items: flex-end;
          color: {text_color}; opacity: 0.78;
        }}
        .mono-block {{
          font-family: 'HexMono', monospace; font-weight: 400; font-size: {13.5*u:.1f}px;
          letter-spacing: 0.16em; line-height: 1.55; white-space: pre-line; text-transform: uppercase;
        }}
        .mono-block.right {{ text-align: right; }}
        """
    elif layout == 'T2':
        # Oversized Extended Bleed (Ultra-wide Unbounded spanning ~94% width)
        body = f"""
        <div class="canvas">
          <img class="bg" src="{bg_uri}" />
          <div class="t2-meta-top">
            <span>{tl_esc}</span>
            <span class="t2-accent-tag">{tr_esc}</span>
          </div>
          <div class="t2-bleed-wrap">
            <div class="t2-title">{t_esc}</div>
          </div>
          <div class="t2-sub-bar">
            <div class="t2-line"></div>
            <div class="t2-sub">{s_esc}</div>
            <div class="t2-line"></div>
          </div>
          {fg_layer}
          <div class="t2-footer">
            <span>{bl_esc}</span>
            <span>{br_esc}</span>
          </div>
        </div>
        """
        extra_css = f"""
        .t2-meta-top {{
          position: absolute; top: {32*u:.1f}px; left: {40*u:.1f}px; right: {40*u:.1f}px;
          display: flex; justify-content: space-between; align-items: center;
          font-family: 'HexMono', monospace; font-size: {13*u:.1f}px; letter-spacing: 0.2em;
          color: {text_color}; opacity: 0.78; text-transform: uppercase;
        }}
        .t2-accent-tag {{
          border: {max(1.0, 1.2*u):.1f}px solid {text_color}; padding: {4*u:.1f}px {10*u:.1f}px;
        }}
        .t2-bleed-wrap {{
          position: absolute; top: {72*u:.1f}px; left: -{8*u:.1f}px; right: -{8*u:.1f}px;
          text-align: center; overflow: hidden;
        }}
        .t2-title {{
          font-family: 'HexUnbounded', 'HexSyne', sans-serif;
          font-weight: 800; font-size: {275*u:.1f}px; line-height: 0.85;
          letter-spacing: 0.04em; color: {text_color};
        }}
        .t2-sub-bar {{
          position: absolute; top: {326*u:.1f}px; left: {40*u:.1f}px; right: {40*u:.1f}px;
          display: flex; align-items: center; gap: {20*u:.1f}px;
        }}
        .t2-line {{
          flex: 1; height: {max(1.0, 1.2*u):.1f}px; background: {text_color}; opacity: 0.35;
        }}
        .t2-sub {{
          font-family: 'HexMono', monospace; font-weight: 500; font-size: {16*u:.1f}px;
          letter-spacing: 0.34em; color: {text_color}; opacity: 0.92; text-transform: uppercase;
          white-space: nowrap;
        }}
        .t2-footer {{
          position: absolute; bottom: {32*u:.1f}px; left: {40*u:.1f}px; right: {40*u:.1f}px;
          display: flex; justify-content: space-between;
          font-family: 'HexMono', monospace; font-size: {13*u:.1f}px; letter-spacing: 0.18em;
          color: {text_color}; opacity: 0.75; text-transform: uppercase;
        }}
        """
    elif layout == 'T3':
        # Luxury Editorial Serif (MILE & MARK inspired high-fashion breathing space)
        body = f"""
        <div class="canvas">
          <img class="bg" src="{bg_uri}" />
          <div class="t3-top-kicker">{tl_esc}</div>
          <div class="t3-hero">
            <div class="t3-title">{t_esc}</div>
            <div class="t3-sub">{s_esc}</div>
          </div>
          {fg_layer}
          <div class="t3-bottom">
            <span>{bl_esc}</span>
            <span>{br_esc}</span>
          </div>
        </div>
        """
        extra_css = f"""
        .t3-top-kicker {{
          position: absolute; top: {44*u:.1f}px; left: 0; right: 0; text-align: center;
          font-family: 'HexMono', monospace; font-size: {12.5*u:.1f}px; letter-spacing: 0.38em;
          color: {text_color}; opacity: 0.72; text-transform: uppercase;
        }}
        .t3-hero {{
          position: absolute; top: {108*u:.1f}px; left: {56*u:.1f}px; right: {56*u:.1f}px;
          text-align: center;
        }}
        .t3-title {{
          font-family: 'HexCormorant', Georgia, serif;
          font-weight: 300; font-size: {182*u:.1f}px; line-height: 0.92;
          letter-spacing: 0.24em; padding-left: 0.24em; color: {text_color};
        }}
        .t3-sub {{
          margin-top: {18*u:.1f}px;
          font-family: 'HexCormorant', Georgia, serif; font-style: italic;
          font-weight: 400; font-size: {30*u:.1f}px; letter-spacing: 0.12em;
          color: {text_color}; opacity: 0.88;
        }}
        .t3-bottom {{
          position: absolute; bottom: {38*u:.1f}px; left: {54*u:.1f}px; right: {54*u:.1f}px;
          display: flex; justify-content: space-between;
          font-family: 'HexMono', monospace; font-size: {12*u:.1f}px; letter-spacing: 0.24em;
          color: {text_color}; opacity: 0.72; text-transform: uppercase;
        }}
        """
    elif layout == 'T4':
        # Condensed Display + 90-degree Vertical Edge Ruler
        body = f"""
        <div class="canvas">
          <img class="bg" src="{bg_uri}" />
          <div class="t4-edge-left">{tl_esc}</div>
          <div class="t4-edge-right">{tr_esc}</div>
          <div class="t4-hero">
            <div class="t4-title">{t_esc}</div>
            <div class="t4-sub">{s_esc}</div>
          </div>
          {fg_layer}
        </div>
        """
        extra_css = f"""
        .t4-edge-left {{
          position: absolute; left: {28*u:.1f}px; top: {50*u:.1f}px;
          writing-mode: vertical-rl; transform: rotate(180deg);
          font-family: 'HexMono', monospace; font-size: {13*u:.1f}px; letter-spacing: 0.26em;
          color: {text_color}; opacity: 0.78; text-transform: uppercase;
        }}
        .t4-edge-right {{
          position: absolute; right: {28*u:.1f}px; bottom: {50*u:.1f}px;
          writing-mode: vertical-rl;
          font-family: 'HexMono', monospace; font-size: {13*u:.1f}px; letter-spacing: 0.26em;
          color: {text_color}; opacity: 0.78; text-transform: uppercase;
        }}
        .t4-hero {{
          position: absolute; top: {46*u:.1f}px; right: {68*u:.1f}px; text-align: right;
        }}
        .t4-title {{
          font-family: 'HexOswald', 'HexDIN', sans-serif;
          font-weight: 700; font-size: {230*u:.1f}px; line-height: 0.88;
          letter-spacing: 0.02em; color: {text_color};
        }}
        .t4-sub {{
          margin-top: {14*u:.1f}px;
          font-family: 'HexMono', monospace; font-size: {16*u:.1f}px; letter-spacing: 0.24em;
          color: {text_color}; opacity: 0.88; text-transform: uppercase;
        }}
        """
    elif layout == 'T6':
        # Eastern Vertical Songti + Vermilion Seal
        body = f"""
        <div class="canvas">
          <img class="bg" src="{bg_uri}" />
          <div class="t6-col">
            <div class="t6-title">{t_esc}</div>
            <div class="t6-sub">{s_esc}</div>
            <div class="t6-seal">{tl_esc or '印'}</div>
          </div>
          {fg_layer}
        </div>
        """
        extra_css = f"""
        .t6-col {{
          position: absolute; top: {72*u:.1f}px; right: {64*u:.1f}px;
          display: flex; flex-direction: row-reverse; align-items: flex-start; gap: {24*u:.1f}px;
        }}
        .t6-title {{
          writing-mode: vertical-rl; font-family: 'HexNotoSerifSC', serif;
          font-weight: 700; font-size: {116*u:.1f}px; letter-spacing: 0.22em;
          color: {text_color}; line-height: 1.05;
        }}
        .t6-sub {{
          writing-mode: vertical-rl; font-family: 'HexNotoSerifSC', serif;
          font-weight: 400; font-size: {26*u:.1f}px; letter-spacing: 0.34em;
          color: {text_color}; opacity: 0.82; margin-top: {18*u:.1f}px;
        }}
        .t6-seal {{
          width: {34*u:.1f}px; height: {34*u:.1f}px; background: {accent_color}; color: #fff;
          font-family: 'HexNotoSerifSC', serif; font-size: {18*u:.1f}px; font-weight: 700;
          display: flex; align-items: center; justify-content: center; margin-top: {18*u:.1f}px;
        }}
        """
    else:
        # T5 Subject-Text Occlusion (Giant condensed behind subject mask)
        body = f"""
        <div class="canvas">
          <img class="bg" src="{bg_uri}" />
          <div class="t5-hero">{t_esc}</div>
          {fg_layer}
          <div class="t5-sub">{s_esc}</div>
        </div>
        """
        extra_css = f"""
        .t5-hero {{
          position: absolute; top: {120*u:.1f}px; left: 0; right: 0; text-align: center;
          font-family: 'HexOswald', 'HexUnbounded', sans-serif;
          font-weight: 700; font-size: {360*u:.1f}px; line-height: 0.85;
          letter-spacing: 0.04em; color: {text_color}; opacity: 0.94;
        }}
        .t5-sub {{
          position: absolute; bottom: {40*u:.1f}px; left: 0; right: 0; text-align: center;
          font-family: 'HexMono', monospace; font-size: {16*u:.1f}px; letter-spacing: 0.3em;
          color: {text_color}; opacity: 0.86; text-transform: uppercase;
        }}
        """

    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
{fcss}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{ width: {width}px; height: {height}px; overflow: hidden; background: #000; }}
.canvas {{ position: relative; width: {width}px; height: {height}px; overflow: hidden; }}
.bg, .fg-mask {{
  position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; display: block;
}}
.fg-mask {{ pointer-events: none; }}
{extra_css}
</style>
</head>
<body>
{body}
</body>
</html>"""


def wrap_custom_html(
    base_image: str,
    width: int,
    height: int,
    custom_html: str,
    fg_mask_image: str | None = None,
) -> str:
    """将 Agent 为当前底图即兴定制的 HTML/CSS/SVG 包装成可直接无头渲染的完整文档。

    支持占位符：
      {{FONTS_CSS}}   -> 自动注入 HEX 数据目录下 fonts 的全部本地商用字体 @font-face
      {{BASE_IMAGE}}  -> 底图 data URI
      {{FG_MASK}}     -> 可选前景遮罩 data URI（用于图字咬合）
      {{WIDTH}}       -> 底图原生像素宽度
      {{HEIGHT}}      -> 底图原生像素高度
    若 custom_html 本身已是完整 <!DOCTYPE html> 文档，则仅替换占位符；
    否则自动包裹标准 1:1 画布与底图容器，使 Agent 只需写叠加层 HTML + <style>。
    """
    fcss = _font_face_css(fonts_dir())
    bg_uri = _img_data_uri(base_image)
    fg_uri = _img_data_uri(fg_mask_image) if (fg_mask_image and os.path.isfile(fg_mask_image)) else ''

    def _sub(s: str) -> str:
        return (
            s.replace('{{FONTS_CSS}}', fcss)
            .replace('{{BASE_IMAGE}}', bg_uri)
            .replace('{{FG_MASK}}', fg_uri)
            .replace('{{WIDTH}}', str(width))
            .replace('{{HEIGHT}}', str(height))
        )

    stripped = custom_html.lstrip()
    if stripped.lower().startswith(('<!doctype', '<html')):
        return _sub(custom_html)

    fg_tag = f'<img class="fg-mask" src="{fg_uri}" />' if fg_uri else ''
    snippet = _sub(custom_html)
    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
{fcss}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{ width: {width}px; height: {height}px; overflow: hidden; background: #000; }}
.canvas {{ position: relative; width: {width}px; height: {height}px; overflow: hidden; }}
.bg, .fg-mask {{
  position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; display: block;
}}
.fg-mask {{ pointer-events: none; }}
</style>
</head>
<body>
<div class="canvas">
  <img class="bg" src="{bg_uri}" />
  {snippet}
  {fg_tag}
</div>
</body>
</html>"""


def build_poster_html(
    base_image: str,
    width: int,
    height: int,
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
) -> str:
    """生成 1:1 像素级矢量海报 HTML（供 tools/typeset_poster.py 无头渲染器调用）。"""
    return _build_html(
        base_image, width, height, layout, title, subtitle,
        meta_top_left=meta_top_left,
        meta_top_right=meta_top_right,
        meta_bottom_left=meta_bottom_left,
        meta_bottom_right=meta_bottom_right,
        accent_color=accent_color,
        text_color=text_color,
        fg_mask_image=fg_mask_image,
    )


def render_poster_pillow(
    base_image: str,
    out_path: str,
    *,
    layout: str = 'T1',
    title: str = '',
    text_color: str = '#F5F6F2',
) -> dict[str, Any]:
    """纯 Python Pillow 离线回退合成器（零子进程依赖）。"""
    from PIL import Image, ImageDraw, ImageFont

    src = Path(base_image)
    out = Path(out_path)
    if not src.is_file():
        return {'ok': False, 'reason': f'底图不存在：{src}'}
    out.parent.mkdir(parents=True, exist_ok=True)
    img = Image.open(src).convert('RGB')
    w, h = img.size
    draw = ImageDraw.Draw(img)
    fdir = fonts_dir()
    font_file = fdir / 'Syne-VF.ttf'
    if not font_file.is_file():
        font_file = fdir / 'SpaceGrotesk-VF.ttf'
    font_main = ImageFont.truetype(str(font_file), int(min(w, h) * 0.16)) if font_file.is_file() else ImageFont.load_default()
    draw.text((int(w * 0.06), int(h * 0.08)), title, fill=text_color, font=font_main)
    img.save(out)
    return {
        'ok': True,
        'engine': 'pillow_fallback',
        'layout': layout.upper(),
        'path': str(out),
        'width': w,
        'height': h,
    }
