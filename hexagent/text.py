"""文字工具：归一化、原话核对、空词检查、隐私检查、相似度。

这里全是字符串规则。它们只能发现“文字层面”的问题（空词、编造原话、泄露隐私），
不能判断画面好不好看——这一点在所有输出里都如实标注。
"""
from __future__ import annotations

import re
import unicodedata

_PUNCT_SPACE = re.compile(r'[\s　]+')


def nfkc(s: str) -> str:
    return unicodedata.normalize('NFKC', s or '')


def compact(s: str) -> str:
    """去掉空白和标点、统一大小写：用于“原话里有没有这句”的核对。"""
    s = nfkc(s).casefold()
    return ''.join(c for c in s if not c.isspace() and not unicodedata.category(c).startswith('P')
                   and c not in '「」『』“”‘’《》')


def quote_in(quote: str, said: str, min_len: int = 2) -> bool:
    """quote 去掉标点后，是否逐字出现在用户说过的话里。"""
    q = compact(quote)
    return len(q) >= min_len and q in compact(said)


def bigrams(s: str) -> set[str]:
    c = compact(s)
    return {c[i:i + 2] for i in range(max(len(c) - 1, 1))} if c else set()


def dice(a: str, b: str) -> float:
    x, y = bigrams(a), bigrams(b)
    if not x or not y:
        return 0.0
    return 2 * len(x & y) / (len(x) + len(y))


# 空词：本身不会让画面产生具体变化的词。用户说了可以，但 HEX 写的提示词正文里不能用它们充数。
EMPTY_WORDS_ZH = ('高级感', '氛围感', '电影感', '质感满满', '大片感', '高端大气', '商业感', '有感觉',
                  '很美', '唯美', '绝美', '震撼', '炫酷', '好看', '精美', '完美')
EMPTY_WORDS_EN = ('cinematic', 'premium', 'epic', 'stunning', 'masterpiece', 'best quality', 'ultra detailed',
                  'highly detailed', '8k', '4k', 'award winning', 'breathtaking', 'gorgeous', 'beautiful',
                  'amazing', 'trending on artstation', 'hyper realistic', 'hyperrealistic')
_QUOTED = re.compile(r'「[^」]*」|“[^”]*”|"[^"]*"|\'[^\']*\'')


def empty_words(text: str) -> list[str]:
    """正文里的空词（引号里的上画面文字不算）。"""
    body = _QUOTED.sub(' ', nfkc(text)).casefold()
    hits = [w for w in EMPTY_WORDS_ZH if w in body]
    hits += [w for w in EMPTY_WORDS_EN if re.search(r'(?<![a-z])' + re.escape(w) + r'(?![a-z])', body)]
    return hits


PRIVATE = {
    '邮箱': re.compile(r'[\w.+-]+@[\w-]+\.[\w.-]+'),
    '手机号': re.compile(r'(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)'),
    '疑似密钥': re.compile(r'\b(?:sk|pk|ghp|gho|xox[abp])[-_][A-Za-z0-9_\-]{12,}|\bAKIA[0-9A-Z]{16}\b|'
                       r'(?:api[_-]?key|secret|token|password)\s*[:=]', re.I),
    '本机路径': re.compile(r'[A-Za-z]:\\Users\\|/home/[\w.-]+/|\.secrets'),
}


def private_hits(text: str) -> list[str]:
    return [k for k, rx in PRIVATE.items() if rx.search(text or '')]


def cjk_ratio(text: str) -> float:
    letters = [c for c in nfkc(text) if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if '一' <= c <= '鿿') / len(letters)


URL = re.compile(r'https?://[^\s<>"\'，。；）)]+')
TITLE = re.compile(r'《([^》]{1,40})》')
RATIO = re.compile(r'(?<![\d.])(\d{1,2})\s*[:：比]\s*(\d{1,2})(?![\d.])')
