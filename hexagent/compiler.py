"""按模型卡把已有画面描述编译为可逐项核对的提示词。"""
from __future__ import annotations

import re

from . import models
from .engine import FILLER, aesthetic_groups
from .text import cjk_ratio, compact, empty_words


def compile_prompt(model: str, *, subject: str = '', decisions: list[dict] | None = None,
                   text_overlay: list[str] | None = None, ratio: str = '',
                   avoid: list[str] | None = None, base_prompt: str = '') -> dict:
    card = models.resolve(model) or models.cards()['generic']
    warnings = []
    ordered = []
    filled = []
    core = set()
    if decisions is not None and not isinstance(decisions, list):
        raise ValueError('decisions 需要 JSON 数组')
    for decision in decisions or []:
        if not isinstance(decision, dict):
            raise ValueError('decisions 每一项都需要是对象')
        aspect = decision.get('aspect', '')
        fragment = decision.get('at') or decision.get('what') or decision.get('text')
        if not isinstance(aspect, str) or not isinstance(fragment, str) or not compact(fragment):
            raise ValueError('决定需要有效的 at、what 或 text 描述，aspect 应为文字')
        fragment = fragment.strip()
        groups = aesthetic_groups(aspect)
        what = decision.get('what') or fragment
        if not isinstance(what, str):
            raise ValueError('决定的 what 应为文字')
        value = compact(what)
        if len(groups) == 1 and len(value) >= 2 and not empty_words(what) and not any(
                value.startswith(compact(f)) for f in FILLER):
            core.update(groups)
        if '构图' in groups:
            slot = 0
        elif any(k in aspect.lower() for k in ('主体', '动作', 'subject', 'action')):
            slot = 1
        elif '光' in groups:
            slot = 2
        elif '色' in groups:
            slot = 3
        else:
            slot = 4
        ordered.append((slot, fragment))
        filled.append({**decision, 'at': fragment})
    ordered = [(1, s.strip()) for s in (subject, base_prompt) if s.strip()] + ordered
    parts = [s for _, s in sorted(ordered, key=lambda pair: pair[0])]
    lang = card['language']
    if lang == 'user':
        lang = 'zh' if cjk_ratio(' '.join(parts + (text_overlay or []))) > 0.3 else 'en'
    zh = lang == 'zh'
    for label in text_overlay or []:
        parts.append(f'画面文字为“{label}”' if zh else f'Visible text reads "{label}"')
    if text_overlay and card['text_in_image'] != 'good':
        warnings.append(f"{card['label']} 的画面文字能力较弱或未经确认，请核对字形与拼写。")
    if avoid and card['negative'] in ('positive', 'none'):
        warnings.append('模型卡不支持负面提示词，请将排除项改写为正面描述。')
    if card['ratio'] == 'flag' and ratio and not re.fullmatch(r'[1-9]\d*:[1-9]\d*', ratio):
        warnings.append('画幅需要正整数 W:H，已省略 --ar。')
        ratio = ''
    if lang == 'en' and cjk_ratio(' '.join(s for _, s in ordered)) > 0.3:
        warnings.append('请提供英文描述或英文 at 片段。' + card.get('craft', {}).get('words', ''))
    body = ('，' if zh else ', ').join(parts)
    rendered = models.render(card, body, ratio, avoid or [], lang)
    if card['negative'] == 'separate':
        rendered['negative_prompt'] = ', '.join(avoid or [])
    return dict(ok=True, model=card['id'], language=lang, negative_prompt='',
                decisions=filled, missing_core=[g for g in ('光', '色', '构图') if g not in core],
                warnings=warnings) | rendered
