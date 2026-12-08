"""dev16 关卡：候选图和一张标杆左右并排拼成一张图，宿主看图二选一（没有"差不多"）。只用换边后仍选同一张图的配对决定能否交付。
拼图要 PIL（宿主本来就用 PIL 排字）；只在调用时导入，HEX 其余部分仍零依赖。"""
from __future__ import annotations

import json
import random
from pathlib import Path

from .aesthetic import DIMS
from . import performance

SIDES = ('左', '右')
H, GAP, TOP = 960, 48, 72
CJK = ('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc', 'C:/Windows/Fonts/msyh.ttc', 'C:/Windows/Fonts/simhei.ttf',
       '/System/Library/Fonts/PingFang.ttc')

EFFORT = 'high'   # 宿主判断时的推理强度；校准见 dev16-gate/round2、round4（和用户盲选一致约 83%：拦明显差的，不是审美裁判）
VOTES = 3         # 同一张拼图并行开 3 个新会话各判一次，取多数；是否真能压住重跑的随机性见 dev16-gate/round4/vote3
PROMPT = ('这张图左右并排放了同一个题目的两张图，上方只标了「左」「右」。请真的看图，判断哪一张作为这个题目的成品更好、更值得交给用户。'
          '\n只比画面本身：构图（网格、层级、裁切、留白）、光、色、质感（材质、字体、笔触）、主意（有没有一个让画面成立的想法，有字时图和字是否咬合）、情绪。'
          '有字时，字怎么排、字和图怎么咬合要比；字写的是什么意思、贴不贴题、哪国文字不比。不猜哪张是参考、哪张是作品，不因清晰度、压缩或尺寸不同加减分。'
          '纯字海报没有光或照片时，这一项写"不适用"，不要因为有照片就加分。\n必须二选一，不许说一样或差不多。'
          '先在 dims 里每项写一句左右对比，再给 pick（"左"或"右"）、一句理由 why（说具体看到的差别）和 sure（你有多确定：低/中/高）。'
          '\n只输出 JSON：{"dims":{"构图":"…","光":"…","色":"…","质感":"…","主意":"…","情绪":"…"},"pick":"左或右","why":"…","sure":"低/中/高"}')
SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['dims', 'pick', 'why', 'sure'],
          'properties': {'dims': {'type': 'object', 'additionalProperties': False, 'required': list(DIMS),
                                  'properties': {d: {'type': 'string'} for d in DIMS}},
                         'pick': {'type': 'string', 'enum': list(SIDES)}, 'why': {'type': 'string'},
                         'sure': {'type': 'string', 'enum': ['低', '中', '高']}}}


def pair(cand: str, bench: str, out: str, rng: random.Random | None = None, cand_side: str | None = None) -> dict:
    """拼对照图：两张先过同一道"缩小+JPEG"（抹平原图清晰度和压缩史），再缩到同高，上方只标左/右，不写文件名。"""
    side = cand_side or (rng or random.Random()).choice(SIDES)
    paths = (cand, bench) if side == '左' else (bench, cand)
    _compose([_normalize(path) for path in paths], out)
    return {'path': out, 'cand_side': side, 'left': paths[0], 'right': paths[1]}


def _normalize(path):
    import io
    from PIL import Image

    with performance.span('gate.normalize'):
        with Image.open(path) as source:
            im = source.convert('RGB')
        im = im.resize((round(im.width * 720 / im.height), 720), Image.LANCZOS)
        with io.BytesIO() as buf:
            im.save(buf, 'JPEG', quality=80)
            with Image.open(buf) as jpeg:
                im = jpeg.convert('RGB')
    with performance.span('gate.resize'):
        return im.resize((round(im.width * H / im.height), H), Image.LANCZOS)


def _compose(ims, out):
    from PIL import Image, ImageDraw, ImageFont

    with performance.span('gate.compose'):
        W = ims[0].width + ims[1].width + GAP * 3
        canvas = Image.new('RGB', (W, H + TOP + GAP), (128, 128, 128))
        d = ImageDraw.Draw(canvas)
        font = next((ImageFont.truetype(f, 44) for f in CJK if Path(f).is_file()), ImageFont.load_default())
        x = GAP
        for im, lab in zip(ims, SIDES):
            canvas.paste(im, (x, TOP))
            d.text((x + im.width // 2, TOP // 2), lab, fill=(255, 255, 255), font=font, anchor='mm')
            x += im.width + GAP
    with performance.span('gate.write'):
        canvas.save(out, 'JPEG', quality=88)


def read_pick(reply) -> dict:
    """宿主的回答 → {'pick','why','dims'}；不是二选一就报错（没有 same）。"""
    r = reply if isinstance(reply, dict) else json.loads(str(reply).strip().removeprefix('```json').removesuffix('```'))
    if r.get('pick') not in SIDES:
        raise ValueError('pick 必须是「左」或「右」')
    return {'pick': r['pick'], 'why': str(r.get('why', ''))[:200], 'sure': r.get('sure', ''), 'dims': {d: str((r.get('dims') or {}).get(d, ''))[:80] for d in DIMS}}


def majority(picks: list[str]) -> str:
    """同一张拼图的几次独立判断 → 多数的那一边。票数必须是奇数，不会平。"""
    if len(picks) % 2 == 0 or any(p not in SIDES for p in picks):
        raise ValueError('picks 要是奇数个「左」/「右」')
    return max(SIDES, key=picks.count)


def prepare(cand: str, benches: list[str], outdir: str, tag: str = '') -> list[dict]:
    """候选对每张标杆拼两张（候选在左、在右各一张）。拼图 id 带上 tag（候选图的 sha 前缀），旧图的票交不到新图上。"""
    with performance.span('gate.prepare'):
        Path(outdir).mkdir(parents=True, exist_ok=True)
        pairs = pair_plan(benches, outdir, tag)
        images = {}
        for p in pairs:
            paths = (cand, p['bench']) if p['cand_side'] == '左' else (p['bench'], cand)
            for path in paths:
                if path not in images:
                    images[path] = _normalize(path)
            _compose([images[path] for path in paths], p['image'])
        return pairs


def pair_plan(benches: list[str], outdir: str, tag: str) -> list[dict]:
    pairs = []
    for i, bench in enumerate(benches, 1):
        for side, lr in zip(SIDES, 'LR'):
            pid = f'{tag}b{i}{lr}'
            pairs.append({'id': pid, 'bench': bench, 'cand_side': side, 'image': str(Path(outdir) / f'{pid}.jpg')})
    return pairs


def tally(pairs: list[dict], picks: dict) -> dict:
    """picks = {拼图 id: [VOTES 个「左」/「右」]}。每张拼图都正好 VOTES 票才下结论；缺票 = 未验证（不是没过）。"""
    missing = [p['id'] for p in pairs if len(picks.get(p['id']) or []) != VOTES]
    if missing:
        return {'status': 'unverified', 'missing': missing}
    votes: dict[str, list[bool]] = {}
    for p in pairs:
        votes.setdefault(p['bench'], []).append(majority(picks[p['id']]) == p['cand_side'])
    v = verdict(votes)
    return {'status': 'pass' if v['deliver'] else 'fail', 'votes': v['votes'],
            'lost_to': [Path(b).name for b, w in votes.items() if not any(w)],
            **({'why': '左右互换后没有稳定的比较结果'} if votes and v['flips'] == len(votes) else {})}


def verdict(votes: dict[str, list[bool]]) -> dict:
    """候选对每张标杆左右各判一次，votes = {标杆: [候选在第一种顺序赢?, 第二种顺序赢?]}。
    只用换边后仍选同一张图的配对判定。没有稳定配对时不能过关。"""
    wins = sum(all(pair) for pair in votes.values())
    losses = sum(not any(pair) for pair in votes.values())
    flips = len(votes) - wins - losses
    return {'deliver': wins + losses > 0 and wins >= losses,
            'votes': f'{2 * wins + flips}/{2 * len(votes)}', 'flips': flips}
