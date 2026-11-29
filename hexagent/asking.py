"""提问质量：问题是用来给方向的，所以每个问题都必须有效。

什么叫有效的问题（宿主提问前自检，HEX 提交后再按字面核对一遍）：
1. 能改变画面：答案不同，光、色、构图、用途规格或主体就会不同。说不出“它决定画面的什么”（why）的问题别问，直接替用户定并披露。
2. 用户答得出：问意图、用途、观感、参考作品；不问采样步数、种子、LoRA 这类技术参数——那是专家替他定的事。
3. 好回答：画面感上的问题给 2–4 个“看得见差别”的具体选项，让用户点选，而不是让他从零描述。
4. 不问已知的、不问泛话（“还有什么要补充的吗”）、不一次堆问题。

这里只做字面核对，只提醒、不拒收，不代替宿主的判断。提醒统一以「提问：」开头。
"""
from __future__ import annotations

import re

from .text import compact, nfkc

# 技术参数：用户不该被问到，专家自己定
TECH = re.compile(r'采样|步数|cfg|seed|种子|sampler|scheduler|lora|checkpoint|denois|steps|vae|显存|提示词权重|负面提示词怎么写', re.I)
# 泛问：问了也不会推进画面
FILLER = re.compile(r'还有(?:什么|别的)?.{0,6}(?:补充|要求|想法|想说)|你觉得(?:怎么样|如何|呢)|喜欢吗|还需要.{0,4}吗|有什么想法|随便说说')
# 画面感类的问题：开放问答很难答，应该给看得见差别的选项
VISUAL_ASPECTS = ('风格', '光', '色', '配色', '氛围', '情绪', '构图', '景别', '机位', '质感', '调性', '画面感', '方向')


# 选项自带的编号：A. / B、/ (C) / 1. / 2）。HEX 渲染时自己编 A/B/C，宿主再写一遍就会变成「A. A. 塔内远景」。
# 数字只认「数字+、或）」，或「数字+.（后面不是数字）」，避免把「2.39:1」「3D 渲染」改坏。
_LABEL = re.compile(r'^\s*[（(]?(?:[A-Ea-e][.．、)）:：]|[1-5][、)）]|[1-5][.．](?!\d))\s*')
# 问题句里夹带推荐（“我建议选 A”）：用户会觉得已经替他选好了
LEAN_IN_QUESTION = re.compile(r'我(?:建议|推荐|倾向|觉得选|会选)|建议(?:选|你选)|推荐(?:选|你选)')


def strip_labels(qs) -> list[str]:
    """去掉选项里自带的编号（原地改，最多去两层），返回给宿主的提醒。只动字符串选项；去完变空就保持原样。"""
    notes: list[str] = []
    if not isinstance(qs, list):
        return notes
    for i, q in enumerate(qs, 1):
        opts = q.get('options') if isinstance(q, dict) else None
        if not isinstance(opts, list):
            continue
        hit = False
        for j, o in enumerate(opts):
            if not isinstance(o, str):
                continue
            c = o
            for _ in range(2):
                c2 = _LABEL.sub('', c, count=1)
                if c2 == c or not c2.strip():
                    break
                c = c2
            if c != o:
                opts[j] = c.strip()
                hit = True
        if hit:
            notes.append(f'提问：第 {i} 个问题的选项自带了编号（A./1. 之类）——HEX 会自己编 A/B/C，已经替你去掉；以后选项只写内容')
    return notes


def _opts(q: dict) -> list[str]:
    o = q.get('options')
    return [x.strip() for x in o if isinstance(x, str) and x.strip()] if isinstance(o, list) else []


def review_asks(qs: list[dict]) -> list[str]:
    """通过了 ask 校验的问题 → 质量提醒（可能为空）。"""
    warns: list[str] = []
    for i, q in enumerate(qs, 1):
        if not isinstance(q, dict) or not isinstance(q.get('q'), str):
            continue
        tag = f'提问：第 {i} 个问题'
        text = nfkc(q['q'])
        opts = _opts(q)
        aspect = str(q.get('aspect') or '')
        why = q.get('why')
        if not (isinstance(why, str) and len(why.strip()) >= 4):
            warns.append(f'{tag}没写 why——说明答案会改变画面的什么（用途规格 / 光 / 色 / 构图 / 主体）。'
                         '说不出来的问题就别问，直接替用户定，并在草稿里说明你定了什么')
        if TECH.search(text) or any(TECH.search(nfkc(o)) for o in opts):
            warns.append(f'{tag}在问技术参数——用户不一定懂，也不该由他来定。这是专家的事：你来定，并告诉他你定了什么')
        if LEAN_IN_QUESTION.search(text):
            warns.append(f'{tag}的问题句里夹带了推荐（“我建议选…”）——用户会觉得已经替他选好了。'
                         '问题句只问问题；推荐写进这个问题的 recommend：{"pick": 选项序号(从1数), "why": "一句理由"}，HEX 会放在选项后面')
        if FILLER.search(text):
            warns.append(f'{tag}是泛问，答案推不动画面。换成具体的：问用途、画面里的主体、想要的感觉像哪部作品')
        if len(opts) == 1:
            warns.append(f'{tag}只有 1 个选项，不构成选择：要么给 2–4 个看得见差别的选项，要么改成自由回答')
        elif len({compact(o) for o in opts}) < len(opts):
            warns.append(f'{tag}有重复的选项')
        if not opts and any(k in aspect for k in VISUAL_ASPECTS):
            warns.append(f'{tag}问的是画面感（{aspect}）却没给选项——让用户从零描述很难答。'
                         '给 2–4 个看得见差别的方向（光、色、构图不同），并说你推荐哪个、为什么')
    return warns
