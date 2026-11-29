"""出图路线：开工前先看这台机器上有哪些能出图的途径，好在提问时直接给用户点选。

用户的原话：「如果这个模型本身就有内置的生图，那可以直接生一版出来看；没有的话就问用户用什么模型……
装配的时候就去搜一下本地哪些能出图，然后再问的时候，选项不就有了吗？」

HEX 自己仍然不调用任何生成接口、不连任何端口：这里只**看配置和文件是否存在**，
把找到的途径列成选项；真正出图由宿主用它自己的工具执行（HEX 只发工单）。
- 宿主内置：宿主自己的生图工具（例如 Codex 的 imagegen 技能）；
- MCP：宿主配置里登记的、名字像出图服务的 MCP（例如 comfy-local）；
- 命令行：PATH 上的出图命令（例如小云雀、即梦的 CLI）；
- API：环境变量里**有没有**某家出图服务的密钥——只看名字是否存在，从不读取取值；
- 用户声明：HEX_HOME/backends.json 里用户自己写的途径。
HEX_BACKENDS_SCAN=0 可以关掉自动扫描（只留用户声明的）。
"""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

from . import store
from .text import compact, nfkc, quote_in

PROMPT_ONLY = {'id': 'prompt_only', 'label': '只要提示词，我自己去出图', 'kind': 'none', 'model': 'generic',
               'how': '不出图：确认后交付提示词。', 'evidence': ''}

# 名字像出图服务的 MCP / 命令 → (显示名, 模型卡)
IMAGE_HINTS: list[tuple[re.Pattern, str, str]] = [
    (re.compile(r'comfy', re.I), 'ComfyUI（本机）', 'generic'),
    (re.compile(r'yunque|xyq|小云雀', re.I), '小云雀', 'seedream'),
    (re.compile(r'dreamina|jimeng|即梦', re.I), '即梦', 'seedream'),
    (re.compile(r'seedream', re.I), 'Seedream', 'seedream'),
    (re.compile(r'midjourney|\bmj\b', re.I), 'Midjourney', 'midjourney'),
    (re.compile(r'flux|bfl', re.I), 'FLUX', 'flux'),
    (re.compile(r'qwen[-_]?image|wanx|tongyi', re.I), '通义 / Qwen-Image', 'qwen-image'),
    (re.compile(r'nano[-_]?banana|gemini[-_]?image|imagen', re.I), 'Gemini 图像', 'nano-banana'),
    (re.compile(r'gpt[-_]?image|dall[-_]?e|openai[-_]?image', re.I), 'GPT Image', 'gpt-image'),
    (re.compile(r'stable[-_]?diffusion|sdxl|\bsd[-_]?webui|a1111|forge', re.I), 'Stable Diffusion（本机）', 'sdxl'),
    (re.compile(r'image[-_]?gen|imagegen|txt2img|text[-_]?to[-_]?image|t2i', re.I), '出图服务', 'generic'),
]

CLI_NAMES = ['xiaoyunque', 'xyq', 'dreamina', 'jimeng', 'mflux-generate', 'comfy']

# 环境变量名 → (显示名, 模型卡)。只判断“有没有”，从不读取值。
API_ENV: list[tuple[str, str, str]] = [
    ('ARK_API_KEY', '火山方舟 Seedream（API）', 'seedream'),
    ('VOLC_ACCESSKEY', '火山引擎（API）', 'seedream'),
    ('OPENAI_API_KEY', 'OpenAI GPT Image（API）', 'gpt-image'),
    ('GEMINI_API_KEY', 'Gemini 图像（API）', 'nano-banana'),
    ('GOOGLE_API_KEY', 'Gemini 图像（API）', 'nano-banana'),
    ('BFL_API_KEY', 'FLUX（BFL API）', 'flux'),
    ('DASHSCOPE_API_KEY', '通义万相 / Qwen-Image（API）', 'qwen-image'),
    ('REPLICATE_API_TOKEN', 'Replicate（API）', 'generic'),
    ('FAL_KEY', 'fal.ai（API）', 'generic'),
    ('STABILITY_API_KEY', 'Stability（API）', 'sdxl'),
]


def _home() -> Path:
    return store._safe_home()


def _codex_dir() -> Path:
    return Path(os.environ.get('CODEX_HOME') or (_home() / '.codex'))


def _codex_mcp_names() -> list[str]:
    p = _codex_dir() / 'config.toml'
    try:
        text = p.read_text(encoding='utf-8')
    except OSError:
        return []
    # 不依赖 tomllib 的完整解析：只取 [mcp_servers.<名字>] 表头（.env 子表跳过）
    names = re.findall(r'^\s*\[mcp_servers\.(?:"([^"]+)"|([A-Za-z0-9_\-]+))\]\s*$', text, re.M)
    return [a or b for a, b in names]


def _claude_mcp_names() -> list[str]:
    out: list[str] = []
    for p in (_home() / '.claude.json', Path.cwd() / '.mcp.json'):
        try:
            data = json.loads(p.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            for k in ('mcpServers',):
                if isinstance(data.get(k), dict):
                    out += list(data[k])
            for proj in (data.get('projects') or {}).values() if isinstance(data.get('projects'), dict) else []:
                if isinstance(proj, dict) and isinstance(proj.get('mcpServers'), dict):
                    out += list(proj['mcpServers'])
    return out


def _host_builtin(host_key: str) -> list[dict]:
    """宿主自带的出图能力。只认能在本机找到证据的。"""
    found = []
    if host_key == 'codex':
        sk = _codex_dir() / 'skills' / '.system' / 'imagegen'
        if sk.exists():
            found.append({'id': 'host:codex-imagegen', 'label': 'Codex 自带生图', 'kind': 'host_builtin', 'model': 'gpt-image',
                          'how': '用你（Codex）自带的生图能力（imagegen）直接出图；把工单里的 prompt 原样交给它。',
                          'evidence': 'Codex 的系统技能目录里有 imagegen',
                          'keys': ['自带的生图', '自带生图', '自己的生图', '内置生图', '内置的生图', 'imagegen']})
    return found


def _user_declared() -> list[dict]:
    p = store.home() / 'backends.json'
    try:
        data = json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    out = []
    for i, b in enumerate(data if isinstance(data, list) else []):
        if isinstance(b, dict) and isinstance(b.get('label'), str) and b['label'].strip():
            out.append({'id': f"user:{b.get('id') or i}", 'label': b['label'].strip(), 'kind': str(b.get('kind') or 'user'),
                        'model': str(b.get('model') or 'generic'), 'how': str(b.get('how') or '按用户声明的方式出图'),
                        'evidence': '用户在 backends.json 里声明'})
    return out


def detect(host_key: str = '', host_label: str = '', declared_generate: bool = False) -> list[dict]:
    """返回本机能出图的途径（不含“只要提示词”）。顺序：宿主内置 → MCP → 命令行 → API → 用户声明。"""
    found: list[dict] = []
    scan = os.environ.get('HEX_BACKENDS_SCAN', '1') != '0'
    if scan:
        found += _host_builtin(host_key)
        if declared_generate and not found:
            # 宿主开会话时声明了 generate：它自己能出图。HEX 不知道它底层是哪个模型，按通用写法
            found.append({'id': 'host:declared', 'label': f"{host_label} 自带生图" if host_label else '自带的生图', 'kind': 'host_builtin', 'model': 'generic',
                          'how': '用你（宿主）自己的生图能力直接出图；把工单里的 prompt 原样交给它。',
                          'evidence': '宿主开会话时声明了 generate 能力（HEX 没核实）',
                          'keys': ['自带的生图', '自带生图', '自己的生图', '内置生图', '内置的生图', '你直接出', '你来出图']})
        mcps = _codex_mcp_names() if host_key == 'codex' else _claude_mcp_names() if host_key == 'claude' else _codex_mcp_names() + _claude_mcp_names()
        for name in dict.fromkeys(mcps):
            if name.lower().startswith('hex'):
                continue
            for pat, label, model in IMAGE_HINTS:
                if pat.search(name):
                    found.append({'id': f'mcp:{name}', 'label': f'{label}', 'kind': 'mcp', 'model': model,
                                  'how': f'用宿主里已接好的 MCP 服务「{name}」出图（按它自己的工具说明调用）；本机服务没开就如实告诉用户。',
                                  'evidence': f'宿主配置里登记了 MCP「{name}」', 'keys': [name, label.split('（')[0]]})
                    break
        for cmd in CLI_NAMES:
            path = shutil.which(cmd)
            if not path:
                continue
            label, model = next(((lb, m) for pat, lb, m in IMAGE_HINTS if pat.search(cmd)), (cmd, 'generic'))
            found.append({'id': f'cli:{cmd}', 'label': f'{label}（命令行）', 'kind': 'cli', 'model': model,
                          'how': f'用命令行工具 {cmd} 出图（先看它的 --help）。', 'evidence': f'PATH 上有 {cmd}',
                          'keys': [cmd, label]})
        seen_api = set()
        for env, label, model in API_ENV:
            if os.environ.get(env) and label not in seen_api:
                seen_api.add(label)
                found.append({'id': f'api:{env.lower()}', 'label': label, 'kind': 'api', 'model': model,
                              'how': f'用 {label} 的接口出图（密钥在环境变量 {env}，HEX 没读取它）。', 'evidence': f'环境变量 {env} 存在'})
    found += _user_declared()
    # 同名去重（例如 MCP 和命令行都是 ComfyUI）
    out, labels = [], set()
    for b in found:
        if b['label'] not in labels:
            labels.add(b['label'])
            out.append(b)
    return out[:6]


def options(found: list[dict], cap: int = 4) -> list[str]:
    """出图途径的点选项：找到的途径（最多 cap-1 个）+「只要提示词」。"""
    return [b['label'] for b in found][:max(cap - 1, 1)] + [PROMPT_ONLY['label']]


PROMPT_CHOICE = re.compile(r'(?:我)?只(?:要|给(?:我)?)提示词(?:就(?:行|好)|即可)?|我自己(?:去)?出图')
PROMPT_FIRST = re.compile(r'先给(?:我)?提示词')
IMAGE_DECLINE = re.compile(r'(?:我)?(?:先|现在)?(?:不(?:需要|用|要|必|想|再)?|别)(?:你)?(?:再)?(?:出图|生图|生成)(?:了)?')


def prompt_selection(text: str) -> list[str] | None:
    """Return clauses outside a prompt-only selection, or None if it was not selected."""
    from . import phrases
    t = phrases.nfkc(text).strip()
    if phrases.selection_context_blocked(t) or phrases.DEFER.search(t) or phrases.ACTION_PAST.search(t):
        return None
    clauses = [part.strip() for part in phrases.REPLY_CLAUSES.split(t) if part.strip()]
    if any('提示词' in clause and phrases.ACTION_NO.search(clause) for clause in clauses):
        return None
    paused = phrases.generation_permission(t) is False
    choices = [clause for clause in clauses
               if PROMPT_CHOICE.fullmatch(clause) or (paused and PROMPT_FIRST.fullmatch(clause))]
    if not choices:
        return None
    return [clause for clause in clauses if clause not in choices and not IMAGE_DECLINE.fullmatch(clause)]


def match(text: str, found: list[dict]) -> dict | None:
    """Match a current affirmative option selection, preserving its qualifiers."""
    from . import phrases
    t = phrases.nfkc(text or '').strip()
    if not t:
        return None
    if prompt_selection(t) is not None:
        return PROMPT_ONLY
    for b in sorted(found, key=lambda x: -len(x['label'])):
        if phrases.selection_affirmed(t, b['label']):
            return b
    low = t.casefold()
    for b in found:
        if any(len(k) >= 2 and phrases.selection_affirmed(low, k) for k in b.get('keys') or []):
            return b
    return None


def external_backend(label: str) -> dict:
    """An external platform names a delivery destination, not its underlying model."""
    label = label.strip()
    return {'id': 'external:' + compact(label).casefold()[:24], 'label': label, 'kind': 'none',
            'external_platform': label, 'model': 'generic',
            'how': '外部出图平台：确认后交付提示词，由用户在外部平台生成，出图后可回传做看图评价。'}


def external_name(quote: str) -> str:
    """Recognize platform names; arbitrary option prose is not a destination."""
    text = nfkc(quote).strip()
    known = re.search(r'(?<![a-z0-9])(?:Google\s+Flow|Flow|Midjourney)(?![a-z0-9])'
                      r'|可灵(?:网页版)?|即梦网页版', text, re.I)
    if known:
        return known.group()
    return ''


def external_selection(label: str, quote: str, current_text: str, found: list[dict]) -> dict | None:
    """Accept current, quoted external selections, including native answer labels."""
    from . import phrases
    if not isinstance(label, str) or not label.strip() or not quote_in(quote, current_text):
        return None
    label = label.strip()
    key = compact(label).casefold()
    if any(key == compact(str(name)).casefold() for backend in found
           for name in (backend['id'], backend['label'], *(backend.get('keys') or []))):
        return None
    if not quote_in(label, quote):
        return None
    text = nfkc(current_text).strip()
    if phrases.selection_context_blocked(text) or phrases.DEFER.search(text):
        return None
    if phrases.selection_affirmed(text, label):
        return external_backend(label)
    mentions = [part.strip() for part in re.split(r'[，,。；;！!\n]|(?:不过|但是|但)', text)
                if nfkc(label).casefold() in part.casefold()]
    if any(phrases.ACTION_NO.search(part) or phrases.ACTION_PAST.search(part)
           or re.search(r'不(?:再)?(?:使用|调用)', part) for part in mentions):
        return None
    option = re.compile(r'(?:A\s*\d+|\d+)\s*:\s*' + re.escape(nfkc(label)) + r'[。!！]?', re.I)
    if any(option.fullmatch(part) for part in mentions):
        return external_backend(label)
    return None


def summary(found: list[dict]) -> dict:
    return {'found': found, 'options': options(found),
            'note': ('HEX 只看了配置和文件是否存在，没连任何服务、没读任何密钥；途径能不能用，以真正出图的结果为准。'
                     if found else '本机没找到能出图的途径：只能交付提示词，或请用户说他用什么出图。')}


def refused(text: str, backend: dict) -> bool:
    """Only a targeted refusal withdraws a route that was already selected."""
    from . import phrases
    names = [backend['label']] + (backend.get('keys') or [])
    for clause in re.split(r'[，,。；;！!\n]|(?:不过|但是|但)', text):
        if any(name.casefold() in clause.casefold() for name in names) and phrases.ACTION_NO.search(clause):
            return True
    return False


WORKFLOW_MODELS = [(re.compile(r'krea', re.I), 'krea2'), (re.compile(r'qwen|千问', re.I), 'qwen-image'), (re.compile(r'moss', re.I), 'moss-image')]


def workflow_model(names) -> str | None:
    """box-opt（FIX-SPEC P1-2）：按本机 ComfyUI 工作流的文件名认出模型（只看文件名，不读内容）。
    例如 krea2_turbo_int8.json → krea2，MOSS/moss-small-test.workflow.json → moss-image。认不出返回 None（按通用写法）。"""
    for n in names or []:
        for rx, mid in WORKFLOW_MODELS:
            if rx.search(str(n)):
                return mid
    return None
