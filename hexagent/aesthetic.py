"""R42–R44（aesthetic-gap）→ dev14（用户 2026-11-12 15:16 批准“按方案改”）：把“好看”落到每一步。
  direction ：先写这类题材最常见的拍法并明确不用它，再从用户自己的收藏/参考里挑一个意外的点（不再写两个备选主意）
  pro ref   ：主参考是作者可查的专业作品、真看过 ≥800px 的图；拆成光源、机位、媒介、一个点缀色（不算颜色面积）
  scene     ：最终提示词是一段场景描述：一个具体瞬间、一个有实物光源的主光、镜头/胶片、一个点缀色；不写百分比
  gate      ：dev17 起出图后用 gate.py 拼图、宿主每张开 3 个独立会话二选一，HEX 数票（取代宿主自报的更好/更差/差不多）
HEX 自己不看图：并排比的结论是宿主的判断（记 declared_by=host）。
dev15（用户 2026-11-12 16:25 批准）：海报/东方意境先从手法库（knowledge/playbook.json）挑一种手法（technique），代替“否掉最常见的拍法”；
  终检按专业维度逐项答，再和手法范例 + 用户认可过的图并排比；卡片里的常见错误只提醒。
"""
from __future__ import annotations

import csv
import functools
import hashlib
import json
import os
import re
from pathlib import Path

from . import performance, store, visual
from .text import compact, empty_words


def on(s: dict) -> bool:
    """自检循环开着才生效（默认开）。HEX_AESTHETIC=0 或 config.json 里 limits.aesthetic=false 关掉——
    测试里旧用例按 R40 以前的流程跑（和 HEX_HARNESS=0 同一个做法），审美关卡的用例自己打开。"""
    return bool(s.get('harness')) and os.environ.get('HEX_AESTHETIC') != '0' \
        and (store.config().get('limits') or {}).get('aesthetic') is not False


# ---------------------------------------------------------------- 1) 方向：先否掉最常见的拍法，再从用户收藏里借一个意外
CONCEPT_SHAPE = ('vision.concept：一句话视觉主意——这张图靠哪一个对比/意外成立，不是题材复述；'
                 'vision.twist：{"from":"用户库里的图（library/ 下的路径）或已记录的参考 id","take":"从那张图里借的一个意外的点"}')


def library() -> Path:
    return store.home() / 'library'


def library_files() -> list[str]:
    tsv = library() / 'pins.tsv'
    if not tsv.is_file():
        return []
    with open(tsv, encoding='utf-8') as f:
        return [r['file'] for r in csv.DictReader(f, delimiter='\t') if r.get('file')]


def library_note() -> str | None:
    files = library_files()
    if not files:
        return None
    with open(library() / 'pins.tsv', encoding='utf-8') as f:
        boards = sorted({r.get('board', '') for r in csv.DictReader(f, delimiter='\t')} - {''})
    return (f'用户库 {library()}：pins.tsv 列了他自己收藏的 {len(files)} 张图（画板：{"、".join(boards)}；file 是相对 library/ 的路径）。'
            '写 vision.twist 前打开几张同题材或相邻题材的图，挑一个意外的点')


def _twist_ok(src: str, s: dict) -> bool:
    if src in {r['id'] for r in s.get('refs') or [] if r.get('status') != 'rejected'}:
        return True
    rel = src.split('library/', 1)[-1].lstrip('/')
    return rel in library_files() and (library() / rel).is_file()


def check_concept(v: dict, prev: dict | None, s: dict | None = None) -> tuple[list[str], dict]:
    c = v.get('concept') if isinstance(v.get('concept'), str) else ''
    keys = ('concept', 'technique', 'twist')
    if not c.strip() and prev and prev.get('concept'):
        return [], {k: prev[k] for k in keys if k in prev}   # 改 vision 时没重写主意：沿用上一次的
    s = s or {}
    txt = lambda k: v.get(k).strip() if isinstance(v.get(k), str) else ''
    tw = v.get('twist') if isinstance(v.get('twist'), dict) else {}
    errs = []
    if len(compact(c)) < 10:
        errs.append(CONCEPT_SHAPE)
    elif (ew := empty_words(c)) and len(compact(c)) < 24:
        errs.append(f"vision.concept：只有「{'、'.join(ew)}」这类空词——写成一个看得见的对比或意外")
    te, tech = check_technique(v.get('technique'), s)
    errs += te
    has_src = bool(library_files() or s.get('refs'))
    if len(compact(str(tw.get('take', '')))) < 4 or (has_src and not _twist_ok(str(tw.get('from', '')).strip(), s)):
        errs.append('vision.twist：从用户库（library/ 下 pins.tsv 里的 file）或已记录的参考 id 里挑一张，写借它的哪一个意外的点。' + CONCEPT_SHAPE
                    if has_src else 'vision.twist.take：写一个意外的点（这次没有用户库和参考，from 写 none）')
    if errs:
        return errs, {}
    return [], {'concept': c.strip()[:80], **({'technique': tech} if tech else {}),
                'twist': {'from': str(tw.get('from', 'none')).strip()[:160], 'take': str(tw['take']).strip()[:80]}}


def concept_lines(v: dict) -> list[str]:
    if not v.get('concept'):
        return []
    out = [f"这张图的主意：{v['concept'].rstrip('。')}。"]
    if (t := v.get('technique')):
        out.append(f"这次用的手法是「{technique(t['id'])['name']}」：{t['why'].rstrip('。')}。")
    if (v.get('twist') or {}).get('take'):
        frm = Path(v['twist']['from']).name if v['twist']['from'] != 'none' else ''
        out.append(f"意外的一点：{v['twist']['take'].rstrip('。')}" + (f"（来自你收藏的 {frm}）" if frm else '') + '。')
    return out


# ---------------------------------------------------------------- 1b) dev15 手法库：分类 → 选手法 → 卡片进上下文 → 拿范例对照
EASTERN = re.compile(r'东方|国风|水墨|意境|山水|工笔|写意|宋画|禅意|中式|笔墨')
POSTERISH = re.compile(r'海报|poster|主视觉|封面|书封|专辑', re.I)


def playbook() -> dict:
    from . import dissect
    return dissect.effective_playbook()


def said(s: dict) -> str:
    return ' '.join(m['text'] for m in s.get('messages') or [] if m['role'] == 'user') or s.get('brief', '')


def category(s: dict) -> str | None:
    t = said(s)
    return 'poster' if POSTERISH.search(t) else 'eastern' if EASTERN.search(t) else None


def technique(tid: str) -> dict:
    return playbook()['techniques'].get(tid) or {}


def menu(cat: str) -> dict:
    c = playbook()['categories'][cat]
    pref = str(c.get('prefix') or cat[0]).upper()
    ids = [i for i in playbook()['techniques'] if i.startswith(pref)]   # P… 海报，E… 东方意境，F… 电影，S… 产品
    return {'scenes': c['scenes'], 'global': c['global'],
            'techniques': {i: f"{technique(i)['name']}：{technique(i)['when']}" for i in ids}}


TECH_SHAPE = ('vision.technique：{"id":"手法库里的一种（order.vision.playbook）","why":"一句话：为什么这次用它，要说到这次的主题'
              '（换个主题照样成立的不算）"}——先按场景挑推荐的那 2–3 种，再选一种')


def check_technique(t, s: dict) -> tuple[list[str], dict | None]:
    cat = category(s)
    if not cat:
        return [], None
    t = t if isinstance(t, dict) else {}
    tid, why = str(t.get('id', '')).strip().upper(), compact(str(t.get('why', '')))
    if tid not in menu(cat)['techniques']:
        return [TECH_SHAPE + f"；可选：{'、'.join(menu(cat)['techniques'])}"], None
    if len(why) < 8 or not any(why[i:i + 2] in compact(said(s)) for i in range(len(why) - 1)):
        return ['vision.technique.why：理由要说到这次的主题（用户原话里的东西），只换主题照样成立的不算'], None
    return [], {'id': tid, 'why': str(t['why']).strip()[:80]}


def card(tid: str) -> dict:
    """写提示词前放进上下文的手法卡：破题心法 / 构图 / 字 / 光 / 颜色 / 常见错误 / 怎么跟模型说 + 范例图。"""
    t = technique(tid)
    keys = ('name', 'rationale', 'layout', 'type', 'light', 'colour', 'fails', 'do_not_confuse_with', 'gen')
    return {k: t[k] for k in keys if k in t} | {'exemplars': exemplars(tid)}


def exemplars(tid: str) -> list[str]:
    d = library() / 'playbook' / technique(tid).get('refs', '-')
    return sorted(str(p) for p in d.iterdir() if p.suffix.lower() in IMG)[:3] if d.is_dir() else []


# ---------------------------------------------------------------- 1c) K4 字体清单（海报程序排字用）
def fonts() -> list[dict]:
    p = Path(os.environ.get('HEX_FONTS') or store.home() / 'fonts_manifest.json')
    try:
        d = json.loads(p.read_text(encoding='utf-8'))
    except Exception:
        return []
    return [{k: f.get(k, '') for k in ('name', 'path', 'use', 'license')} for f in d.get('fonts') or []
            if isinstance(f, dict) and Path(str(f.get('path', ''))).is_file()]


# ---------------------------------------------------------------- 2) 专业主参考
TIERS = {'A': '作者和出处可查的大师/职业作品（博物馆公有领域、署名电影剧照、布光拆解）',
         'B': '策展或获奖的当代作品（D&AD、TDC、ADC、Behance 精选、站酷编辑推荐…）',
         'C': '聚合平台（Pinterest、花瓣、小红书）——只有追到 A/B 类原作者才算（写 traced_to）'}
BLOCKED = re.compile(
    r'design006|58pic|qiantu|千图|pikbest|pixnio|jooinn|stockcake|etsy\.|freepik|shutterstock|istockphoto|istock\.|gettyimages'
    r'|unsplash|pexels|pixabay|wallhaven|wallpaperflare|wallpaperaccess|wincustomize|lexica\.art|civitai|prompthero|openart\.ai'
    r'|dreamstime|123rf|depositphotos|vecteezy|canva\.com|nipic|昵图|摄图|包图|ibaotu|699pic|tukuppt|图虫创意|dribbble\.com/shots', re.I)
MIN_PX = 800
PRO_SHAPE = ('主参考（main: true）要能当审美标杆：tier（A/B/C）、author（作者/导演/摄影/工作室）、seen: "image"（真打开看过图）、'
             f'seen_px（你实际看到的图的长边像素，≥{MIN_PX}）；C 类再写 traced_to（追到的原作者和作品）。'
             '图库、素材模板、剪贴画、壁纸站、AI 图库不能当参考。找不到就如实说，不标 main')


def blocked(src: str) -> str | None:
    m = BLOCKED.search(src or '')
    return m.group(0) if m else None


def check_pro_ref(r: dict, i: int, caps: set, poster: bool = False) -> tuple[list[str], list[str]]:
    """返回 (errs, warns)。主参考不合格拒收；备选参考来自图库只提醒。"""
    p = f'refs[{i}]'
    src = ' '.join(str(r.get(k, '')) for k in ('src', 'title'))
    hit = blocked(src)
    if r.get('main') is not True:
        return [], ([f'{p}：「{hit}」是图库/模板/AI 图库，不适合当参考——换成作者可查的专业作品，或标 rejected'] if hit and r.get('anti') is not True else [])
    errs = []
    if hit:
        errs.append(f'{p}：「{hit}」是图库/模板/AI 图库，不能当主参考。{PRO_SHAPE}')
    if 'see' not in caps:
        errs.append(f'{p}.main：本会话不能看图（caps 没有 see），就没有能当标杆的主参考——不要标 main，告诉用户你是凭经验定的')
    elif r.get('seen') != 'image':
        errs.append(f'{p}.seen：主参考必须真的打开看过图（seen: "image"）；只读了文字或摘要的只能当备选')
    px = r.get('seen_px')
    if not (isinstance(px, int) and px >= MIN_PX):
        errs.append(f'{p}.seen_px：主参考要看过长边 ≥{MIN_PX}px 的图（缩略图看不出光和质感）；写你实际看到的像素')
    local = next((v for v in (r.get('local_path'), r.get('path'), r.get('src'))
                  if isinstance(v, str) and v.strip() and Path(v).is_file()), None)
    if local:
        info = visual.inspect_ref_image(local, min_long_edge=MIN_PX)
        if not info.get('pillow') or 'unreadable' in info.get('issues', []):
            errs.append(f'{p}.main：本地主参考必须可解码读取，不能用 seen_px 声明代替真实图片校验')
        elif info.get('long_edge', 0) < MIN_PX:
            errs.append(f"{p}.main：本地主参考实际长边 {info.get('long_edge', 0)}px < {MIN_PX}px，请换真实大图")
    if r.get('tier') not in TIERS:
        errs.append(f"{p}.tier：A/B/C——" + '；'.join(f'{k}＝{v}' for k, v in TIERS.items()))
    elif r['tier'] == 'C' and len(compact(str(r.get('traced_to', '')))) < 2:
        errs.append(f'{p}.traced_to：C 类（Pinterest/花瓣…）要追到原作者和作品才能当主参考')
    if len(compact(str(r.get('author', '')))) < 2:
        errs.append(f'{p}.author：作者是谁（画家/导演+摄影/工作室/设计师）——说不出作者的不能当主参考')
    errs += check_extract(r.get('extract'), i, poster=poster)
    return errs, []


# ---------------------------------------------------------------- 3) 参考拆解模板
EXTRACT_SHAPE = ('refs[].extract：{"idea":"它的一句话主意","composition":{"subject_pos":"主体位置和大小"},'
                 '"medium":"媒介和质感","typography":"（海报）网格、字重、横竖排、字和图怎么咬合"}。'
                 '适用且有观察依据时可填 light（source/direction）、lens_angle、accent；不写颜色面积和百分比')


def check_extract(x, i: int, poster: bool = False) -> list[str]:
    p = f'refs[{i}].extract'
    if not isinstance(x, dict):
        return [f'{p}：主参考要写清可见的做法。' + EXTRACT_SHAPE]
    errs = []
    s = lambda v: v.strip() if isinstance(v, str) else ''
    if len(compact(s(x.get('idea')))) < 6:
        errs.append(f'{p}.idea：它靠什么成立（一句话主意）')
    cp = x.get('composition') if isinstance(x.get('composition'), dict) else {}
    if len(compact(s(cp.get('subject_pos')))) < 2:
        errs.append(f'{p}.composition.subject_pos：主体在哪、多大')
    if len(compact(s(x.get('medium')))) < 2:
        errs.append(f'{p}.medium：媒介和质感')
    if poster and len(compact(s(x.get('typography')))) < 4:
        errs.append(f'{p}.typography：海报要拆字：网格、字重、横排还是竖排、字和图怎么咬合')
    return errs


def main_ref(s: dict) -> dict | None:
    return next((r for r in reversed(s.get('refs') or []) if r.get('main') is True and r.get('status') != 'rejected' and r.get('extract')), None)


# ---------------------------------------------------------------- 4) 出图后的关卡：和同题标杆拼图，宿主开独立会话投票，HEX 数票
DIMS = ('构图', '光', '色', '质感', '主意', '情绪')   # ShotBench（景别/机位/构图/光型/光照）+ ArtiMuse（构图设计/视觉元素/技法/原创/主题/情绪）
IMG = ('.png', '.jpg', '.jpeg', '.webp')


def approved_images(s: dict) -> list[str]:
    """用户认可过的同题图，新的在前：HEX_HOME/approved/<题材>/（文件夹名出现在用户这次的话里才算同题），再加用户这次自己给的参考图。
    dev17：approved/ 根目录下没分题材的图不用了——以前按文件名排序取第一张，会拿海报去比人像。"""
    d, t = store.home() / 'approved', compact(said(s))
    subs = [x for x in sorted(d.iterdir()) if x.is_dir() and compact(x.name) and compact(x.name) in t] if d.is_dir() else []
    got = sorted((p for x in subs for p in x.iterdir() if p.suffix.lower() in IMG), key=lambda p: p.stat().st_mtime, reverse=True)
    return [str(p) for p in got] + [str(r['src']) for r in reversed(s.get('refs') or []) if r.get('found_by') == 'user' and r.get('status') != 'rejected'
                                     and str(r.get('src', '')).lower().endswith(IMG) and Path(str(r['src'])).is_file()]


def against(s: dict) -> list[str]:
    """关卡的标杆：手法范例最多 2 张 + 用户认可过的同题图 1 张（一张样图最多比 3 张 × 2 种顺序 × gate.VOTES 票）。"""
    t = (s.get('vision') or {}).get('technique')
    return ((exemplars(t['id'])[:2] if t else []) + approved_images(s)[:1])[:3]


def latest_ticket_receipt(s: dict) -> dict | None:
    """Match the current ticket, with hash fallback for receipts predating draft IDs."""
    gen = s.get('generation') or {}
    if not gen.get('hash'):
        return None
    return next((r for r in reversed(s.get('receipts', [])) if _matches_ticket(r, gen)), None)


def _matches_ticket(receipt: dict, ticket: dict) -> bool:
    return (receipt['ticket_hash'] == ticket.get('hash')
            and (not ticket.get('draft_id') or receipt.get('draft_id') in (None, ticket['draft_id']))
            and (ticket.get('request_seq') is None or receipt.get('request_seq') in (None, ticket['request_seq'])))


def receipt_inspection(s: dict, receipt: dict) -> dict | None:
    """Find observations for this receipt or unchanged bytes on the same ticket."""
    inspections = s.get('inspects', [])
    for inspection in reversed(inspections):
        if inspection['receipt'] == receipt['id']:
            digest = inspection.get('image_sha') or (inspection.get('gate') or {}).get('image_sha')
            return inspection if not digest or digest == current_image_sha(s) else None
    if not receipt.get('supersedes'):
        return None
    prior_ids = {r['id'] for r in s.get('receipts', []) if _matches_ticket(r, s.get('generation') or {})
                 and r['id'] != receipt['id']}
    candidates = [x for x in inspections if x['receipt'] in prior_ids and x.get('image_sha')]
    if candidates and (digest := current_image_sha(s)):
        return next((x for x in reversed(candidates) if x['image_sha'] == digest), None)
    return None


def current_image(s: dict) -> str | None:
    """本机图像文件来自当前工单的最新回执。"""
    receipt = latest_ticket_receipt(s)
    if not receipt or receipt['status'] != 'completed':
        return None
    return next((a['path'] for a in receipt['artifacts'] if a.get('path') and Path(a['path']).is_file()), None)


def current_image_sha(s: dict) -> str | None:
    image = current_image(s)
    if image:
        try:
            digest = hashlib.sha256()
            with Path(image).open('rb') as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    digest.update(block)
            return digest.hexdigest()
        except OSError:
            pass
    return None


GATE_HOW = ('每张拼图开 votes 个互不相干的新会话，只给 prompt 和那一张拼图，按 schema 二选一；把每次的 pick 原样收进 '
            'inspect.gate：{"拼图 id":["左","右","左"],…}。不要自己替它们判，也不要只开一个会话；票不齐就如实交已有的，HEX 记成“未验证”')


def gate_order(s: dict, *, render: bool = True) -> dict | None:
    """出图后的关卡（dev17）：没有同题标杆 → None；拼不了图 → 未验证；否则给宿主拼好的对照图。
    dev20：HEX_GATE_VOTES=0 或 config.json limits.gate_votes=false 时跳过 3 票盲选，改走单轮对比验收。"""
    if os.environ.get('HEX_GATE_VOTES') == '0' or (store.config().get('limits') or {}).get('gate_votes') is False:
        return None
    ag = against(s)
    if not ag:
        return None
    img = current_image(s)
    if not img:
        return {'status': 'unverified', 'why': '回执里没有这张图的本机文件（outcome.artifacts[].path）'}
    from . import gate   # gate 依赖 PIL，用到才导入
    try:
        with performance.span('aesthetic.identify'):
            h = hashlib.sha256(Path(img).read_bytes()).hexdigest()
            t = hashlib.sha256(h.encode() + b''.join(Path(b).read_bytes() for b in ag)).hexdigest()   # 票绑定候选图 + 这几张标杆的内容
        outdir = str(store.home() / 'gate' / s['id'] / t[:16])
        tag = t[:6] + '-'
        if render:
            pairs = gate.prepare(img, ag, outdir, tag)
        else:
            from PIL import Image
            pairs = gate.pair_plan(ag, outdir, tag)
            # 已生成的两版拼图见证了本组内容可解码；首次直接交票仍须检查源图。
            if not all(Path(p['image']).is_file() for p in pairs):
                for path in (img, *ag):
                    with Image.open(path) as source:
                        source.load()
    except ImportError:
        return {'status': 'unverified', 'why': '没装 PIL，拼不了对照图'}
    except OSError as e:
        return {'status': 'unverified', 'why': f'图打不开：{e}'[:80]}
    return {'status': 'ready', 'pairs': [{'id': p['id'], 'image': p['image']} for p in pairs], 'votes': gate.VOTES,
            'prompt': gate.PROMPT, 'schema': gate.SCHEMA, 'how': GATE_HOW, '_pairs': pairs, '_sha': h}


def check_gate(picks, s: dict) -> tuple[list[str], dict | None]:
    """返回 (errs, 结果)。结果 status：pass / fail / unverified（缺票、拼不了图）/ none（没有同题标杆）。"""
    o = gate_order(s, render=False)
    if o is None:
        return [], {'status': 'none'}
    if o['status'] != 'ready':
        return [], {'status': 'unverified', 'why': o['why']}
    if any((x.get('gate') or {}).get('image_sha') == o['_sha'] for x in s.get('inspects', [])):   # 同一张图换个回执重交也不行
        return ['inspect：这张图已经过过关卡了，结论不改；要再比就重新出一张'], None
    from . import gate
    if not isinstance(picks, dict) or not set(picks) <= {p['id'] for p in o['pairs']} \
            or not all(isinstance(v, list) and all(x in gate.SIDES for x in v) for v in picks.values()):
        return ['inspect.gate：' + GATE_HOW + f"；拼图：{'、'.join(p['id'] for p in o['pairs'])}"], None
    with performance.span('gate.tally'):
        r = gate.tally(o['_pairs'], picks)
    if r['status'] == 'unverified':
        r['why'] = f"缺票：{'、'.join(r.pop('missing'))}"
    return [], {**r, 'against': [Path(x).name for x in against(s)], 'image_sha': o['_sha'], 'declared_by': 'host_votes'}
