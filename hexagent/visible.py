"""a9-dev11：用户可见文字的“机器标记”规则（v4.2 呈现红线：可见文字里机器标记 = 0）。

只管宿主写、会被原样显示给用户的说明文字（say、draft.notes、附件用途/局限、评审观察、修改方案）。
提示词正文不在这里查（会被整段复制进生图工具，里面的 --ar 之类是模型参数）；网址整体不查。
"""
import re

URL = re.compile(r'https?://\S+')
MACHINE = re.compile(
    r'```'
    r'|\bHEX[_-][A-Za-z0-9_]*'                                    # 环境变量、内部文档名
    r'|\bseq\d+\b'                                                # 内部消息序号
    r'|\b(?:order|brief|draft|retry|next|vision|review|revision|inspect|refs|intent|outcome|route|ask)\.[a-z_]+\b'   # 字段路径
    r'|\b[a-z]{2,}(?:_[a-z0-9]+)+\b'                              # 字段名/阶段名/工具名（user_text、ask_or_draft、hex_turn…）
    r'|\{\s*"|"[A-Za-z_]+"\s*:'                                   # JSON 片段
    r'|\b[A-Za-z_]{3,}=\S'                                        # key=value
    r'|(?<!\S)--(?:image|json|brief|host|caps|sid|payload)\b'     # 命令行参数
    r'|[A-Za-z]:\\|~/|/home/|/tmp/|\.(?:json|py|jsonl|log)\b'      # 路径、文件
    r'|Traceback|\b[A-Z][a-z]+Error\b|\bException\b')             # 报错原文
# B1b：前面已经写了“参考”（可带一个空格）时只换编号，不再补一个“参考”（否则成了“参考 参考1–4”）
REF = re.compile(r'(参考\s?)?(?<![A-Za-z0-9])r(\d+)(?:\s*([–\-~～到至])\s*r(\d+))?(?![A-Za-z0-9])')


TOKEN_SPLIT = re.compile(r'[^A-Za-z0-9_]+')   # 用户原话按 [A-Za-z0-9_] 以外的字符切成词


def machine_words(text: str, users_words: str = '') -> list[str]:
    """宿主写给用户的一段话里的机器标记（去重、保序）；网址先去掉。
    B1b：users_words 是用户自己说过的话（原话、记下的引用）——用户说过的词（如 qwen_image、high_key）宿主照着复述，不算机器标记。
    B2b：只认整词（不分大小写）：用户说 my_qwen_image_v2，宿主写 qwen_image 照样算机器标记。"""
    if not isinstance(text, str):
        return []
    said = set(TOKEN_SPLIT.split((users_words or '').lower())) - {''}   # B2b：按整词比对，不是子串
    hits = []
    for m in MACHINE.finditer(URL.sub(' ', text)):
        w = m.group(0).strip()
        if w and w not in hits and w.lower() not in said:
            hits.append(w)
    return hits


def ref_words(text: str) -> str:
    """参考编号换成用户看得懂的说法：r1 → 参考1，r1–r4 → 参考1–4（和附件行“参考1：…”对得上）。网址里的不动。"""
    if not isinstance(text, str) or 'r' not in text:
        return text
    parts, last = [], 0
    for u in URL.finditer(text):
        parts.append(REF.sub(_ref, text[last:u.start()]))
        parts.append(u.group(0))
        last = u.end()
    parts.append(REF.sub(_ref, text[last:]))
    return ''.join(parts)


def _ref(m) -> str:
    return (m.group(1) or '参考') + m.group(2) + (f"{m.group(3)}{m.group(4)}" if m.group(4) else '')


def ref_label(ref_id: str) -> str:
    """附件行的编号：r3 → 参考3。"""
    return ref_words(ref_id) if REF.fullmatch(ref_id or '') else '参考'
