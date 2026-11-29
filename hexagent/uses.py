"""按用途的需求画像：这张图在哪被看到、靠什么成立、值得问哪个深层问题、找参考时怎么判断合不合适。

用户的方向（2026-11-10）：HEX 要“智能地帮用户理清深层需求”，并且“用自己的审美去找真正符合需求的参考”。
这里不做判断，只把对应用途的经验在合适的时候递给宿主（next.use_profile），由宿主按当下的需求取用。
内容来自通用设计经验，不是平台官方规格。
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from .text import nfkc

PATH = Path(__file__).resolve().parent / 'knowledge' / 'uses.json'

# 找参考时的判断标准（先对需求，再谈好看）
JUDGE_RULES = [
    '先对需求再谈好看：这条参考和用户的用途、主体、想要的感觉，对得上几样？三样里对不上两样就不要。',
    '拿得走具体做法：说得出它的光、色、构图哪一点可以借；只能说“好看/高级”的不记。',
    '至少一条来自同一用途的真实成品（真实的封面、海报、商品图），而不是同题材随便一张图。',
    '主参考只用专业作品：作者和出处可查（博物馆公有领域、署名电影剧照、获奖/编辑精选的设计和插画），并且真的看过 ≥800px 的图；图库、素材模板、剪贴画、壁纸站、AI 图库一律不当参考。',
    '挑主意最清楚、明暗和色彩最有设计的那张（缩到缩略图仍然成立），不是挑最“安全”的；几张参考要在主意上不同，不只是换配色。',
    '和用户这次的硬要求冲突的，再好也弃，并在参考上写明为什么不用。',
]


@lru_cache(maxsize=1)
def data() -> dict:
    return json.loads(PATH.read_text(encoding='utf-8'))


def match(*texts: str) -> dict | None:
    """按用户说的用途（优先）或原话，找对应的用途画像。按传入顺序匹配，先命中的算。"""
    for t in texts:
        low = nfkc(t or '').casefold()
        if not low.strip():
            continue
        best = None
        for u in data()['uses']:
            hit = max((len(k) for k in u['match'] if k.casefold() in low), default=0)
            if hit and (best is None or hit > best[0]):
                best = (hit, u)
        if best:
            return best[1]
    return None


def profile(use_value: str, brief: str, subject: str = '', style: str = '') -> dict | None:
    u = match(use_value, brief)
    if not u:
        return None
    fill = {'subject': subject or '主体', 'style': style or '同类'}
    return {'use': u['label'], 'viewing': u['viewing'], 'must': u['must'], 'ratio': u['ratio'], 'pitfalls': u['pitfalls'],
            'ask': u['ask'], 'search': [q.format(**fill) for q in u['search']], 'judge': u['judge'],
            'note': '这是这类用途通常靠什么成立（通用经验，不是平台官方规格）：出稿前对一遍 must，看图时对一遍 pitfalls；用户这次说的优先。'}


def lens() -> list[str]:
    return data()['lens']
