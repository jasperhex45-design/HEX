"""提示词的文字层面自检。

只检查“有没有写清楚”：焦点、光、色、构图、是否关键词堆砌、是否太长。
它不能、也不声称判断画面是否好看；真正的审美判断由宿主模型做，并由用户反馈校正。
"""
from __future__ import annotations

import re

from .text import nfkc

LIGHT = re.compile(r'光|阴影|影子|逆光|侧光|顶光|剪影|霓虹|灯|日落|黄昏|清晨|[暖夕斜朝落]阳|斜照|照亮|照射|映照|投射|打光|布光|晒|曦|霞|暮|烛|明暗|反差|高光|辉|light|shadow|backlit|rim|softbox|sun|neon|dusk|dawn|glow|lamp', re.I)
COLOR = re.compile(r'色|调|饱和|palette|colou?r|tone|warm|cool|monochrome|pastel|muted|teal|amber|orange|blue|red|green|white|black|grey|gray', re.I)
COMPOSE = re.compile(r'构图|居中|三分|留白|特写|近景|中景|全景|远景|俯|仰|机位|前景|背景|画面(?:左|右|上|下)|对称|'
                     r'中央|中心|位于画面|占(?:据)?画面(?:的)?(?:\d|[一二三四五六七八九十])|左侧|右侧|左边|右边|上方|下方|上半|下半|景深|视角|平视|正面|侧面|背面|'
                     r'close-?up|wide shot|medium shot|composition|negative space|rule of thirds|(?:lower|upper|top|bottom) (?:third|half)|'
                     r'edges? of the frame|in the frame|frame[sd]? |seen from|from behind|three-quarter|'
                     r'foreground|background|centered|low angle|high angle|overhead|eye level|framing', re.I)


# 排除语（“画面中不出现文字”“没有 logo”“--no text”）不是画面决定：里面的“画面中”“光”之类的字不该算数
NEGATION = re.compile(r'(?:不出现|不要出现|不要|没有|避免|禁止|无)[^，。,.；;\n]*|--no\s+[^,，。.\n]*|\bwithout\s+[^,，。.\n]*', re.I)


def check(prompt: str) -> list[str]:
    p = nfkc(prompt)
    pos = NEGATION.sub(' ', p)   # 只用来判断光/色/构图有没有写；长度、堆砌这类检查仍看原文
    notes = []
    if not LIGHT.search(pos):
        notes.append('没看到光的描述（方向/软硬/光源）：光往往决定画面情绪')
    if not COLOR.search(pos):
        notes.append('没看到色彩决定：主色/冷暖/饱和度至少定一项')
    if not COMPOSE.search(pos):
        notes.append('没看到构图或景别：主体在哪、多大、从哪看')
    segs = [s for s in re.split(r'[,，、]', p) if s.strip()]
    sents = [s for s in re.split(r'[。.!！?？\n]', p) if s.strip()]
    # a8：中文里用顿号/逗号列举是正常的完整句子（复测里一段 14 句的流畅提示词也被判成堆砌）。
    # 只有“很多短片段、而且几乎没有句号把它们组织成句子”（平均每句超过 8 个片段）才提醒。
    if len(segs) > 20 and sum(len(s.strip()) for s in segs) / len(segs) < 14 and len(segs) / max(1, len(sents)) > 8:
        notes.append('像关键词堆砌：多数模型更吃完整句子，删掉不服务于意图的词')
    if len(p) > 1200:
        notes.append(f'提示词 {len(p)} 字符，偏长：多余细节会稀释主体')
    if len(p) < 40:
        notes.append('提示词偏短：主体、光、构图可能没写全')
    return notes
