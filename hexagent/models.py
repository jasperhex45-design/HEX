"""模型写法卡：识别用户点名的模型、按模型写法组装最终提示词、按需求给推荐候选。

每张卡的 facts 列出依据和来源（official / secondary / unverified）。推荐只作参考，理由必须来自需求本身。
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from .text import cjk_ratio, nfkc
from . import phrases

KNOWLEDGE = Path(__file__).resolve().parent / 'knowledge'


@lru_cache(maxsize=1)
def cards() -> dict:
    out = {}
    for p in sorted((KNOWLEDGE / 'models').glob('*.json')):
        c = json.loads(p.read_text(encoding='utf-8'))
        out[c['id']] = c
    return out


def _alias_hit(alias: str, low: str) -> bool:
    a = alias.casefold()
    if re.fullmatch(r'[a-z0-9 .\-]+', a):
        return re.search(r'(?<![a-z0-9])' + re.escape(a) + r'(?![a-z0-9])', low) is not None
    return a in low


def named(text: str) -> tuple[str, str] | None:
    """用户原话里点名的模型：(id, 命中的原词)。"""
    low = nfkc(text).casefold()
    best = None
    for cid, c in cards().items():
        for a in c['aliases']:
            if _alias_hit(a, low) and (best is None or len(a) > len(best[1])):
                best = (cid, a)
    return best


NEG_BEFORE = re.compile(r'(?:不要用|不用|别用|不想用|不选|别选|不是|之前用|以前用|原来用|原先用|之前是|以前是|用过|不再用|换掉|弃用|除了)\s*$')   # dev11 N1B4b：加“用过”
PAST_BEFORE = re.compile(r'(?:之前用|以前用|原来用|原先用|之前是|以前是|用过)\s*$')   # a9-dev11（B4）：只是说过去用过，不是否定；N1B4b 加“用过”
POS_BEFORE = re.compile(r'(?:换成|改用|改成|现在用|就用|我用|用|选|要用|打算用|准备用|这次|这回|现在要|还是用)\s*$')   # dev11 N1B4b：加“这次/这回/现在要/还是用”

# a9-dev11（N1B4b）：一句话是不是在说“用什么出图”——只有这样的回答才记成模型备注
MODEL_TALK = re.compile(r'模型|工具|平台|出图用|用什么(?:生成|出图|画)|生成器|软件|显卡|会员|本地(?:跑|部署|装|有)|插件|网页版|客户端|(?<![A-Za-z])api(?![A-Za-z])'
                        r'|用\s*[A-Za-z][A-Za-z0-9.\-]{0,30}\s*(?:跑(?:图)?|出图|出片|生成)(?![的来])', re.I)   # dev11 N1B4c 加「用 X 跑/生成」；N1B4d：「出」只认出图/出片，后面跟「的/来」（「用C4D出来那种」）是风格参照
PRODUCT_NAME = re.compile(r'(?<![A-Za-z0-9])(?:[A-Za-z]*[a-z][A-Z][A-Za-z0-9]*|[A-Za-z]+\d[A-Za-z0-9]*|[A-Z]{3,})(?![A-Za-z0-9])')
NOT_PRODUCT = {'HDR', 'RGB', 'CMYK', 'LOGO', 'DIY', 'KOL', 'UGC', 'PNG', 'JPG', 'JPEG'}


def model_evidence(text: str, sel: dict | None = None) -> dict | None:
    """a9-dev11（N1B4c）：这句话在说模型的证据。None = 不在说模型；
    {'weak': False} = 提到了 HEX 认识的模型（含被否定/说成以前用的），或有“模型/工具/平台/出图用/用 X 跑…”这类词；
    {'weak': True, 'name': 词} = 唯一的证据是一个像产品名的英文词（可能是工具，也可能是 Cinema4D、IKEA 这类风格参照）。"""
    sel = sel if sel is not None else selection(text)
    if sel.get('selected') or sel.get('ambiguous') or sel.get('negated'):
        return {'weak': False}
    t = nfkc(text)
    if MODEL_TALK.search(t):
        return {'weak': False}
    names = [m.group(0) for m in PRODUCT_NAME.finditer(t) if m.group(0).upper() not in NOT_PRODUCT]
    return {'weak': True, 'name': names[0]} if names else None


def about_model(text: str, sel: dict | None = None) -> bool:
    """a9-dev11（N1B4b）：这句话确实在说模型（强或弱证据都算，见 model_evidence）。"""
    return model_evidence(text, sel) is not None


def selection(text: str) -> dict:
    """区分“提到了”和“当前选定”：被否定或说成“之前用”的模型不算选择。
    返回 {'selected': (id, 原词) | None, 'negated': [id…], 'ambiguous': [id…], 'past': [id…]}。
    a9-dev11（B4）：past = negated 里只被“以前用/之前是…”这类说过去的词提到、没被明确否定（不要用/别用…）的模型。"""
    low = nfkc(text).casefold()
    hits = []  # (位置, id, 原词)
    for cid, c in cards().items():
        for a in sorted(c['aliases'], key=len, reverse=True):
            al = a.casefold()
            pat = (r'(?<![a-z0-9])' + re.escape(al) + r'(?![a-z0-9])') if re.fullmatch(r'[a-z0-9 .\-]+', al) else re.escape(al)
            for m in re.finditer(pat, low):
                if not any(m.start() < e and s < m.end() for s, e, _, _ in hits):
                    hits.append((m.start(), m.end(), cid, a))
    hits.sort()
    if phrases.selection_context_blocked(low):
        return {'selected': None, 'negated': [], 'ambiguous': list(dict.fromkeys(cid for _, _, cid, _ in hits)), 'past': []}
    chosen, negated = [], []
    for st, _, cid, a in hits:
        before = low[max(0, st - 6):st]
        (negated if NEG_BEFORE.search(before) else chosen).append((st, cid, a, bool(POS_BEFORE.search(before))))
    neg_ids = {cid for _, cid, _, _ in negated}
    strong = {cid for st, cid, _, _ in negated if not PAST_BEFORE.search(low[max(0, st - 6):st])}
    keep = [x for x in chosen if x[1] not in neg_ids or x[3]]
    ids = list(dict.fromkeys(x[1] for x in keep))
    if len(ids) == 1:
        x = keep[-1]
        return {'selected': (x[1], x[2]), 'negated': sorted(neg_ids - {x[1]}), 'ambiguous': [], 'past': sorted(neg_ids - strong - {x[1]})}
    if len(ids) > 1:
        affirmed = [x for x in keep if x[3]]
        if len({x[1] for x in affirmed}) == 1:
            x = affirmed[-1]
            return {'selected': (x[1], x[2]), 'negated': sorted(neg_ids), 'ambiguous': [], 'past': sorted(neg_ids - strong)}
        return {'selected': None, 'negated': sorted(neg_ids), 'ambiguous': ids, 'past': sorted(neg_ids - strong)}
    return {'selected': None, 'negated': sorted(neg_ids), 'ambiguous': [], 'past': sorted(neg_ids - strong)}


def resolve(model: str) -> dict | None:
    if not isinstance(model, str):
        return None
    if model in cards():
        return cards()[model]
    hit = named(model)
    return cards()[hit[0]] if hit else None


NEG_IN_BODY = re.compile(r'\b(?:no|without|avoid|not)\b\s+\w+|不要|不出现|无文字|没有文字', re.I)


def check_draft(card: dict, body: str, avoid: list[str], prompt_lang: str | None) -> tuple[list[str], list[str]]:
    """按写法卡检查草稿。返回 (错误, 提醒)。"""
    errs, warns = [], []
    want = prompt_lang or card['language']
    ratio = cjk_ratio(body)
    if want == 'en' and ratio > 0.3:
        errs.append(f"{card['label']} 的写法卡要求英文正文（用户另有要求时在 draft.prompt_lang 写明并在 brief 里记原话）")
    if want == 'zh' and ratio < 0.3:
        warns.append(f"{card['label']} 写法卡建议中文描述；如果有理由用英文，保留即可")
    if card['negative'] == 'flag' and NEG_IN_BODY.search(body):
        errs.append('Midjourney 的排除项只能放进 avoid（渲染成 --no），正文里不要写 no/without/不要')
    if card['negative'] == 'positive' and avoid:
        warns.append(f"{card['label']} 不支持负面提示：avoid 不会写进提示词，请把它改写成正面描述")
    if card['ratio'] == 'flag' and re.search(r'--ar\b', body):
        errs.append('画幅写在 draft.aspect_ratio，HEX 会渲染成 --ar；正文里不要重复写')
    return errs, warns


def render(card: dict, body: str, aspect_ratio: str | None, avoid: list[str], lang: str) -> dict:
    """组装最终交付的提示词。返回 {prompt, negative_prompt?, settings?}。"""
    body, avoid = body.strip(), [a.strip() for a in avoid if isinstance(a, str) and a.strip()]
    zh = lang == 'zh' or (lang == 'user' and cjk_ratio(body) > 0.3)
    out = {}
    if card['ratio'] == 'flag':
        tail = (f' --ar {aspect_ratio}' if aspect_ratio else '') + (f" --no {', '.join(avoid)}" if avoid else '')
        out['prompt'] = body + tail
        return out
    parts = [body.rstrip('。.') + ('。' if zh else '.')]
    if aspect_ratio and card['ratio'] == 'sentence' and aspect_ratio not in body:
        parts.append(f'画幅 {aspect_ratio}。' if zh else f'Aspect ratio {aspect_ratio}.')
    if avoid and card['negative'] in ('sentence', 'both'):
        parts.append(('画面中不出现：' + '、'.join(avoid) + '。') if zh else ('Do not include: ' + ', '.join(avoid) + '.'))
    out['prompt'] = ' '.join(parts) if not zh else ''.join(parts)
    if avoid and card['negative'] in ('field', 'both'):
        out['negative_prompt'] = ', '.join(avoid)
    if aspect_ratio and (card['ratio'] == 'note' or card.get('ratio_param')):
        out['settings'] = f'画幅 {aspect_ratio}（平台有画幅/尺寸选项时，优先在选项里设）'
    return out


def evidence_note(card: dict) -> str:
    """给用户的一句话：这张写法卡的依据程度。"""
    return {'official': '写法要点有官方文档依据', 'partial': '写法要点部分有官方依据、部分为第三方转述',
            'none': '没有专门的写法依据'}.get(card.get('verification'), '写法依据未知')


def candidates(needs_text: bool, chinese_text: bool) -> list[dict]:
    """按需求列推荐候选（不看环境里装了什么）。"""
    rows = []
    for cid, c in cards().items():
        if cid == 'generic' or c.get('listed') is False:   # box-opt：只在用户点名时用的卡（moss-image）不进推荐候选
            continue
        score, why = 0, []
        if needs_text:
            score += {'good': 2, 'weak': -2}.get(c['text_in_image'], 0)
            why.append(f"画面文字能力：{c['text_in_image']}")
        if chinese_text and c['language'] == 'zh':
            score += 1
            why.append('中文写法')
        rows.append({'id': cid, 'label': c['label'], 'score': score, 'notes': '；'.join(why) or '无特别加减分',
                     'verification': c['verification']})
    return sorted(rows, key=lambda r: -r['score'])
