"""宿主提问适配：同一个“追问”，按宿主能用的方式发出去。

问题：不同宿主向用户提问的方式不一样。
- 有结构化提问工具的宿主（例如 Claude 的 AskUserQuestion）：弹出选项卡，用户点选；
- 只能发文字的宿主（聊天类应用、没有提问工具的命令行智能体）：得把问题写成编号 + 字母选项，等用户回复；
- 有些宿主模型“不爱问”，直接跳过追问就出稿。

HEX 的做法（代码不联网，也不调用任何宿主）：
1. 每个宿主一份“提问档案”（profile）：能不能原生提问、限制是什么（几问、几项、标题多长）、有没有核实过；
2. 宿主提交 ask 时，HEX 同时给出 ask_pack：原生工具的现成参数，或可直接发给用户的文字版；
3. 缺口还没问时，next 里给 suggested_ask（现成的追问骨架），弱宿主只需要照着发；
4. 用户的回答永远逐字放进下一次 turn 的 user —— 不管是点选的选项文字还是自己打的字。

档案分三种可信度（verified）：
- "schema"：做档案的人在会话里直接看到了该宿主提问工具的参数定义；
- False：按公开资料或常见做法整理，没有在真实宿主里实测——宿主版本不同可能不一样，以宿主当前文档为准；
- "user"：用户自己在 HEX_HOME/hosts.json 里声明的。
识别不了的宿主一律按纯文字提问（最稳，所有宿主都能做到）。
"""
from __future__ import annotations

import re

from . import store
from .text import compact, nfkc

TEXT_MODE = {'mode': 'text'}

PROFILES: dict[str, dict] = {
    'claude': {
        'label': 'Claude（Claude Code / Claude 应用）', 'aliases': ['claude', 'claude code', 'claude-code', 'claude.ai', 'cowork', 'anthropic', '克劳德'],
        'mode': 'native', 'verified': 'schema',
        'native': {'tool': 'AskUserQuestion', 'max_questions': 4, 'min_options': 2, 'max_options': 4, 'header_max': 12, 'multi_select': True,
                   'other_auto': True,
                   'shape': '{"questions":[{"question":"…？","header":"≤12字","multiSelect":false,"options":[{"label":"…","description":"…"}]}]}'},
        'note': '用户随时可以选“其他”自己打字，所以不用写“其他”选项；自由回答类的问题（没有 2 个以上具体选项）放在 plain_questions 里，用普通文字问。',
    },
    'codex': {
        'label': 'Codex（CLI / 应用）', 'aliases': ['codex', 'codex cli', 'openai codex', 'codex-cli'],
        'mode': 'text', 'verified': False,
        'note': '若当前会话有可用的可点击选择卡工具（如 request_user_input / AskUserQuestion），请在 hex_start 时传入 ask_tool="request_user_input"（或直接使用 ask_pack.native_candidate.arguments）弹出选择卡，不要发纯文字。'
                '若该工具不可用则 HEX 不依赖它：MCP 通道若支持 elicitation 则由服务自动发卡（在用户的 Codex 里已真机弹出过；返回 ask_result.channel=elicitation 时不要再发 user_text，把 user_reply 放进下一次 turn）。'
                '都不可用或调用失败时，再退回 ask_pack.text（纯文字）并停下等待用户回复。'
                'Codex 顺滑 3 条：① intent 只填 reply/media/consent/quote 四键（不加多余键，quote 逐字抄 user）；② 首轮有 suggested_ask 时照发选择，不跳步直出草稿；③ 起稿前把相关 taste 写进 decisions 或 taste_skip，避免来回拒收。',
        'nudge': True,
    },
    'copilot': {
        'label': 'GitHub Copilot（VS Code / Copilot Chat）', 'aliases': ['copilot', 'github copilot', 'vscode', 'vs code', 'visual studio code'],
        'mode': 'text', 'verified': False,
        'note': '按纯文字提问作为兜底。按钮走 MCP：通过 MCP 接入时，HEX 的服务会自己发 elicitation（选择卡），VS Code 的 Copilot Chat 会弹出选择界面'
                '（按公开资料整理，未实测，界面细节随版本而变）。用户在选择卡里答完后，返回里有 elicitation.user_reply：把它逐字放进下一次 turn 的 user，不要再发 user_text。',
        'nudge': True,
    },
    'doubao': {
        'label': '豆包（App / 网页 / 桌面 / Coze）',
        'aliases': ['doubao', '豆包', 'doubao-desktop', '豆包桌面', 'coze', '扣子', 'trae', 'marscode', 'seed', 'bytedance'],
        'mode': 'text', 'verified': False,
        'note': '若在桌面/Coze 等支持工具的端接入：有选择卡工具时传 ask_tool 或直接使用 ask_pack.native_candidate.arguments；'
                '在豆包 App/网页纯聊天端：严防深度思考死循环！一次只发 1 轮 1–2 个带 A/B/C 选项的硬问题并立刻停下等待，'
                '或直接用 hexagent export-prompt --host doubao 导出极简提示词。',
        'nudge': True,
    },
    'deepseek': {
        'label': 'DeepSeek', 'aliases': ['deepseek', '深度求索'],
        'mode': 'text', 'verified': False,
        'note': '按纯文字提问：编号 + 字母选项，一次只发这一条消息，发完就停；推理模型容易自己替用户把答案想完——不要。',
        'nudge': True,
    },
    'dsh': {
        'label': 'DeepSeek Harness（dsh）', 'aliases': ['dsh', 'deepseek-harness', 'deepseekharness', 'deepseek harness'],
        'mode': 'text', 'verified': False,
        'note': '通过 Cordis 插件 @deepseek-ai/dsh-mcp-client（工具名 mcp__hex__hex_*）与 ~/.dsh/skills/hex-agent/SKILL.md 接入。'
                '按纯文字提问（编号 + 字母选项），一次只发这一条消息，发完立刻停下等用户回复；推理模型容易自己替用户把答案想完——不要；'
                'intent 只填 reply/media/consent/quote 四键，不加多余键。',
        'nudge': True,
    },
    'kimi': {
        'label': 'Kimi', 'aliases': ['kimi', '月之暗面', 'moonshot'],
        'mode': 'text', 'verified': False,
        'note': '按纯文字提问。', 'nudge': True,
    },
    'qwen': {
        'label': '通义千问', 'aliases': ['qwen', '千问', '通义', 'tongyi'],
        'mode': 'text', 'verified': False,
        'note': '按纯文字提问。', 'nudge': True,
    },
    'generic-agent': {
        'label': '通用智能体框架（harness）', 'aliases': ['harness', 'agent', 'generic-agent', 'langchain', 'autogen', 'openai-agents'],
        'mode': 'text', 'verified': False,
        'note': '框架自己可能带“向用户提问”的工具，名字和参数各不相同。没在 hosts.json 里声明之前按纯文字提问。', 'nudge': True,
    },
    'workbuddy': {
        'label': 'WorkBuddy（桌面 / IDE）',
        'aliases': ['workbuddy', 'work buddy', 'work-buddy', 'workbuddy agent', 'workbuddy-agent',
                    'codebuddy', 'code buddy', 'codebuddy-cli', '腾讯 workbuddy'],
        'mode': 'native', 'verified': False,
        'native': {'tool': 'AskUserQuestion', 'max_questions': 4, 'min_options': 2, 'max_options': 4, 'header_max': 12,
                   'multi_select': True, 'other_auto': True,
                   'shape': '{"questions":[{"question":"…？","header":"≤12字","multiSelect":false,"options":[{"label":"…","description":"…"}]}]}'},
        'note': 'WorkBuddy 内置 AskUserQuestion 选择卡（多版本参数上限未全面实测，以当前工具定义为准）；少于 2 个具体选项的问题走文字。'
                '用户可选“其他”自由输入，所以不写“其他”选项。工具不可用时退回 fallback_text 并停下等待用户。',
    },
    'generic': {
        'label': '未识别的宿主', 'aliases': [], 'mode': 'text', 'verified': False,
        'note': '没认出是哪个宿主，按纯文字提问（所有宿主都能做到）。想让 HEX 认识它，在 HEX_HOME/hosts.json 里加一份档案。', 'nudge': True,
    },
}

TEXT_RULES = [
    '把 ask_pack.text 原样发给用户，然后停下，等用户回复；不要替用户回答，也不要接着往下做。',
    '如果你自己带有结构化点选工具（如 AskUserQuestion），也可用 ask_pack.native_candidate.arguments 直接弹出选择卡；没有或调用失败时发 text 并停下。',
    '用户回复后，把他的原话逐字放进下一次 turn 的 user（回“1A 2B”也照搬）。',
    '用户只回了一部分，没回的不要重复问，按合理默认处理并在草稿里披露。',
]
NATIVE_RULES = [
    '用 ask_pack.arguments 调用宿主的提问工具，等用户答完。工具不可用或调用报错：立刻把 ask_pack.fallback_text 原样发给用户并停下等回复，不要卡住。',
    '把用户的回答（选项文字或他自己打的字）逐字放进下一次 turn 的 user；不要只写“用户选了 A”。',
    'plain_questions 里的自由回答问题，在同一条回复里用普通文字问（user_text 里已经写好了）。',
    '卡片自带问题和选项：聊天里只发 user_text（里面不再列卡片里的问题和选项），不要自己再把选项打一遍。',
]
NUDGE = ('这个宿主的模型常会跳过追问直接出稿：缺口没问之前不要出草稿。照 next.suggested_ask 发，不需要自己想问什么——'
         '发出去、停下、等用户回复。用户明说“你定/别问了”才可以不问。')


def _norm(s: str) -> str:
    return re.sub(r'[\s_\-]+', '', nfkc(s or '').casefold())


def _user_profiles() -> dict:
    """HEX_HOME/hosts.json：{"hosts": {"key": {...profile 字段...}}}。读不懂就忽略（提问适配不该因为配置坏了而拦住用户）。"""
    data = store.read_json(store.home() / 'hosts.json', {})
    hosts = data.get('hosts') if isinstance(data, dict) else None
    out = {}
    if isinstance(hosts, dict):
        for k, v in hosts.items():
            if isinstance(k, str) and isinstance(v, dict) and v.get('mode') in ('native', 'text'):
                nat = v.get('native')
                if v['mode'] == 'native' and not (isinstance(nat, dict) and isinstance(nat.get('tool'), str)):
                    continue
                out[k] = {'label': str(v.get('label', k)), 'aliases': [str(a) for a in v.get('aliases', []) if isinstance(a, str)] or [k],
                          'mode': v['mode'], 'native': nat if v['mode'] == 'native' else None, 'verified': 'user',
                          'note': str(v.get('note', '')), 'nudge': bool(v.get('nudge', v['mode'] == 'text'))}
    return out


def all_profiles() -> dict:
    return {**PROFILES, **_user_profiles()}


def _clamp_int(val, default: int, lo: int, hi: int) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        return default
    return max(lo, min(hi, val))


def normalize_ask_tool(spec) -> tuple[dict | None, str]:
    """宿主在 start/turn 时自声明的提问工具能力（按能力而非只按名字）。
    支持工具名字符串（如 "AskUserQuestion"）或对象 {"name":"AskUserQuestion","max_questions":4,"min_options":2,"max_options":4,"header_max":12}。
    返回 (native_profile, 错误说明)；spec 为 None 时返回 (None, '')。"""
    if spec is None:
        return None, ''
    if isinstance(spec, str):
        name = spec.strip()
        if not name or len(name) > 64:
            return None, 'ask_tool：工具名应为 1–64 字非空字符串'
        spec_d: dict = {'name': name}
    elif isinstance(spec, dict):
        raw_name = spec.get('name') or spec.get('tool')
        if not isinstance(raw_name, str) or not raw_name.strip() or len(raw_name.strip()) > 64:
            return None, 'ask_tool.name：需要非空工具名字符串（1–64 字）'
        spec_d = spec
        name = raw_name.strip()
    else:
        return None, 'ask_tool：应为工具名字符串或 {"name":"AskUserQuestion", ...} 对象'
    max_q = _clamp_int(spec_d.get('max_questions'), 4, 1, 4)
    min_o = _clamp_int(spec_d.get('min_options'), 2, 2, 4)
    max_o = _clamp_int(spec_d.get('max_options'), 4, min_o, 5)
    hdr_max = _clamp_int(spec_d.get('header_max'), 12, 4, 24)
    nat = {
        'tool': name,
        'max_questions': max_q,
        'min_options': min_o,
        'max_options': max_o,
        'header_max': hdr_max,
        'multi_select': bool(spec_d.get('multi_select', False)),
        'other_auto': bool(spec_d.get('other_auto', True)),
    }
    return {
        'label': f'宿主自声明提问工具（{name}）',
        'aliases': [],
        'mode': 'native',
        'verified': 'host_declared',
        'native': nat,
        'note': f'由宿主自声明的原生提问工具 {name}（最多 {max_q} 问、每问 {min_o}–{max_o} 项、header≤{hdr_max} 字）；调用失败时立刻退回 fallback_text 并停下等用户。',
    }, ''


def _match_pool(pool: dict, h: str, source_tag: str) -> tuple[str, dict, str] | None:
    """先精确匹配，再按最长别名子串匹配，避免短词（如 agent/vscode）抢先截胡。"""
    for key, p in pool.items():
        if key == 'generic':
            continue
        names = [key] + list(p.get('aliases') or [])
        if any(_norm(n) == h for n in names if _norm(n)):
            return key, p, f'{source_tag}_exact'
    best: tuple[int, str, dict] | None = None
    for key, p in pool.items():
        if key == 'generic':
            continue
        names = [key] + list(p.get('aliases') or [])
        for n in names:
            nn = _norm(n)
            if nn and nn in h:
                if best is None or len(nn) > best[0]:
                    best = (len(nn), key, p)
    if best is not None:
        return best[1], best[2], f'{source_tag}_alias'
    return None


def resolve_effective(host: str, ask_tool=None) -> tuple[str, dict, str]:
    """解析最终生效的提问档案：(档案 key, 档案, matched_by)。
    优先级：宿主自声明 ask_tool -> HEX_HOME/hosts.json -> 内置档案（精确->最长别名）-> generic。"""
    profiles = all_profiles()
    h = _norm(host)
    base_key, base_p, base_by = 'generic', profiles['generic'], 'generic'
    if h:
        user = _user_profiles()
        hit = _match_pool(user, h, 'user_hosts') or _match_pool(PROFILES, h, 'builtin')
        if hit:
            base_key, base_p, base_by = hit
            if base_key in profiles:
                base_p = profiles[base_key]
    declared_p, _ = normalize_ask_tool(ask_tool)
    if declared_p is not None:
        merged = {**declared_p, 'label': base_p['label'] if base_key != 'generic' else declared_p['label']}
        return (base_key if base_key != 'generic' else 'host_declared'), merged, 'ask_tool'
    return base_key, base_p, base_by


def resolve(host: str) -> tuple[str, dict]:
    """host 字符串 → (档案 key, 档案)。认不出的给 generic。用户自己的档案优先。"""
    key, p, _ = resolve_effective(host)
    return key, p


def describe(host: str, ask_tool=None, ask_tool_err: str = '') -> dict:
    """start 返回给宿主的一小段：这个宿主按什么方式提问、有没有核实过。"""
    key, p, matched_by = resolve_effective(host, ask_tool)
    raw = (host or '').strip()[:60]
    d = {'key': key, 'label': p['label'], 'ask_mode': p['mode'], 'verified': p['verified'], 'note': p.get('note', ''),
         'recognized': key != 'generic' or not raw, 'matched_by': matched_by, 'raw_host': raw}
    if raw and key == 'generic':
        d['note'] = f'没认出宿主「{raw[:30]}」：' + p['note']
    if ask_tool_err:
        d['note'] = f'{ask_tool_err}；' + d['note']
    if p['mode'] == 'native':
        d['native_tool'] = p['native']['tool']
    return d


def _cut(s: str, n: int) -> str:
    s = (s or '').strip()
    return s if len(s) <= n else s[:n]


def card_side_text(say: str, rest: list[tuple[str, list[str]]], n_cards: int) -> str:
    """a9-dev11（B2）：原生卡片模式下，和卡片一起发在聊天里的文字。只有卡片之外的内容，外加一句怎么答。
    B2b：rest 是卡片放不下的问题（问题, 选项）；带选项的照样列出选项（A. B. …），不能丢。"""
    lines = [say.strip()] if (say or '').strip() else []
    for i, (q, opts) in enumerate(rest, 1):
        lines.append(f"{i}）{q}")
        lines += [f"   {chr(65 + j)}. {o}" for j, o in enumerate(opts)]
    if any(opts for _, opts in rest):
        lines.append(f"上面的回选项字母或选项文字，或者用自己的话说；另外 {n_cards} 个问题在选项卡里，点选就行。")
    elif rest:
        lines.append(f"上面的直接打字回答；另外 {n_cards} 个问题在选项卡里，点选就行，也可以用自己的话说。")
    else:
        lines.append(f"我在选项卡里问你 {n_cards} 个问题，点选就行；都不合适的话，直接用自己的话说。")
    return '\n'.join(lines)


def _build_native_questions(qs: list[dict], max_questions: int = 4, min_options: int = 2,
                            max_options: int = 4, header_max: int = 12) -> tuple[list[dict], list[str], list[tuple[str, list[str]]]]:
    native_qs, plain, rest = [], [], []   # rest（B2b）：卡片外的问题连同它们的选项，给聊天文字用
    for q in qs[:max_questions]:
        opts = [o.strip() for o in (q.get('options') or []) if isinstance(o, str) and o.strip()][:max_options]
        if len(opts) >= min_options:
            rec = q.get('recommend') if isinstance(q.get('recommend'), dict) else {}
            pick = rec.get('pick') if isinstance(rec.get('pick'), int) else 0
            native_qs.append({'question': q['q'].strip(), 'header': _cut(str(q.get('aspect') or '问题'), header_max),
                              'multiSelect': False,
                              # 推荐理由放在被推荐的那个选项的 description 里（选项卡自带说明位），不混进问题句
                              'options': [{'label': o, 'description': (f"推荐：{str(rec.get('why', '')).strip()}" if j + 1 == pick else '')}
                                          for j, o in enumerate(opts)]})
        else:
            plain.append(q['q'].strip())
            rest.append((q['q'].strip(), opts))
    plain += [q['q'].strip() for q in qs[max_questions:]]
    rest += [(q['q'].strip(), [o.strip() for o in (q.get('options') or []) if isinstance(o, str) and o.strip()])
             for q in qs[max_questions:]]
    return native_qs, plain, rest


def ask_pack(host: str, qs: list[dict], say: str = '', text: str = '', ask_tool=None) -> dict:
    """把一轮 ask 变成宿主能直接用的形式。qs 已经通过了 _apply_ask 的校验。"""
    key, p, matched_by = resolve_effective(host, ask_tool)
    pack: dict = {'host': key, 'mode': p['mode'], 'verified': p['verified'], 'matched_by': matched_by}
    if p['mode'] == 'native':
        n = p['native']
        native_qs, plain, rest = _build_native_questions(
            qs, n.get('max_questions', 4), n.get('min_options', 2), n.get('max_options', 4), n.get('header_max', 12))
        pack.update({'tool': n['tool'], 'arguments': {'questions': native_qs}, 'plain_questions': plain, 'rules': NATIVE_RULES,
                     'fallback_text': text})   # 原生工具不可用/报错时，退回这段完整文字（含全部问题和选项）
        # a9-dev11（B2）：卡片已经带着问题和选项，聊天里照发的文字只留卡片之外的东西（say、自由回答题），不再重复列选项。
        # 假设：宿主在聊天里发 user_text、同时弹出卡片——各宿主实际怎么并排显示没核实（见 visible_text_verified）。
        pack['visible_text'] = card_side_text(say, rest, len(native_qs))
        pack['visible_text_verified'] = False
        if not native_qs:
            pack['mode'] = 'text'   # 没有一个问题够做选项卡：整轮改用文字
            pack.update({'text': text, 'rules': TEXT_RULES})
            pack.pop('tool'), pack.pop('arguments'), pack.pop('plain_questions')
            pack.pop('visible_text'), pack.pop('visible_text_verified')   # B2b：退回文字时照发完整文字，不用卡片模式的可见文字
    else:
        pack.update({'text': text, 'rules': TEXT_RULES})
        cand_qs, cand_plain, _ = _build_native_questions(qs)
        if cand_qs:
            pack['native_candidate'] = {
                'tool_hint': 'AskUserQuestion（或宿主自带的结构化提问工具）',
                'arguments': {'questions': cand_qs},
                'plain_questions': cand_plain,
            }
    if p.get('nudge'):
        pack['nudge'] = NUDGE
    return pack


# ---------------------------------------------------------------- 追问骨架（弱宿主照着发）
USE_OPTIONS = ['社交平台配图', '电商主图/产品图', '海报或印刷品', '头像/壁纸/个人收藏']
STYLE_OPTIONS = ['写实摄影', '电影剧照质感', '手绘/插画', '3D 渲染']
SUBJECT_Q = '画面里主要拍/画什么？说得越具体越好（谁、什么东西、在做什么）。'


# a9-dev2：按题材换成更贴题的风格选项（光、色、做法真的不一样，不是换个名字）。关键词按先后匹配，没命中用通用的 STYLE_OPTIONS。
STYLE_BY_DOMAIN: list[tuple[tuple[str, ...], list[str]]] = [
    (('产品', '耳机', '电商', '主图', '包装', '手表', '香水', '护肤', '饮品', '食物', '美食'),
     ['干净棚拍：白底或渐变底，轮廓清楚', '生活场景：放进真实使用环境', '极简暗调：深色底、一束硬光', '创意视觉：悬浮、飞溅、强光影']),
    (('人像', '写真', '头像', '模特', '肖像', '自拍', '女孩', '男孩'),
     ['自然光写实：窗光、真实肤色', '剧照人物：有叙事的环境和动作', '时尚大片：硬光、强色块、姿态', '插画或二次元：线条和平涂色']),
    (('汽车', '跑车', '车'),
     ['胶片街拍：颗粒、暖色、自然光', '夜景霓虹：湿地面、冷暖对撞', '硬光俯拍：强阴影、勾出车身线条', '极简留白：单主体、大面积干净背景']),
    (('街拍', '街头', '城市', '夜景', '夜市'),
     ['胶片街拍：颗粒、暖色、自然光', '夜景霓虹：湿地面、冷暖对撞', '抓拍瞬间：动态感、人与环境同框', '极简留白：单主体、大面积干净背景']),
    (('建筑', '佛塔', '寺', '塔', '室内', '空间', '园林', '房子'),
     ['自然光写实：真实材质、日光方向清楚', '黄昏蓝调：天光冷、室内灯暖', '硬光几何：强阴影切割立面', '极简留白：单一建筑、干净天空']),
    (('猫', '狗', '宠物', '动物', '兔', '鸟', '熊猫'),
     ['自然光写实：毛发细节、眼神光', '可爱插画：圆润线条、柔和色', '剧照氛围：浅景深、有环境的瞬间', '极简海报：单主体、大面积纯色背景']),
    (('封面', '小红书', '海报', 'banner', 'kv', '头图'),
     ['留白版式：主体小，给标题让位', '强冲击：主体占满，高对比', '生活方式：自然光、温暖日常', '插画拼贴：图形化、色块明快']),
]


def _style_options(said_brief: str, subject: str = '', use: str = '') -> list[str]:
    """按题材挑风格选项。主体说了什么最重要，用途次之，整句原话最低——
    「做一张头像，拍一辆车」里，头像是用途、车才是主体，不能因为出现“头像”就给人像选项。
    同分时按 STYLE_BY_DOMAIN 的先后；一个关键词都没命中用通用的 STYLE_OPTIONS。"""
    parts = [(nfkc(str(t or '')).casefold(), w) for t, w in ((subject, 3), (use, 2), (said_brief, 1))]
    use_words = {'头像': 0}   # 头像是用途词不是主体词（可以是人，也可以是车、猫、建筑、logo）：自己不决定题材，
    #                           只有出现真正的主体词（人像/女孩/猫/车…）才选对应的选项；只说“头像”就用通用选项
    best, best_score = None, 0
    for keys, opts in STYLE_BY_DOMAIN:
        score = sum(w * use_words.get(k, 1) for text, w in parts for k in keys if k in text)
        if score > best_score:
            best, best_score = opts, score
    return best or STYLE_OPTIONS


GENERIC_MODEL = '只要提示词（通用写法）'
DELEGATE = '你定吧'


def _model_options(model_options: list[str], cap: int) -> list[str]:
    """模型追问的选项：固定保留「只要提示词」和「你定吧」两个入口，其余按 model_options 里已有的相关度顺序填满上限。
    （以前是过滤掉「你定吧」再硬截前 4 项，会把「只要提示词」和排在后面的候选一起丢掉。）"""
    keep = [o for o in (GENERIC_MODEL, DELEGATE) if o in model_options or o == DELEGATE]
    rest = [o for o in model_options if o not in (GENERIC_MODEL, DELEGATE)]
    room = max(cap - len(keep), 0)
    out = rest[:room]
    if GENERIC_MODEL in keep:
        out.append(GENERIC_MODEL)
    out.append(DELEGATE)
    return out[:cap]


def suggested_ask(gaps: list[str], model_options: list[str] | None, style_known: bool, said_brief: str = '',
                  subject: str = '', use: str = '', max_options: int = 5, route_first: bool = False,
                  model_first: bool = False) -> list[dict]:
    """缺口 → 现成的追问（最多 3 问）。内容是骨架，宿主可以改得更贴题；已经说清的项不会出现。
    每个问题带 why（它决定画面的什么）——有效的问题都说得出这一点。
    subject / use 是宿主已经登记的主体和用途（比整句原话更可靠）；max_options 是这个宿主一问最多能放几个选项（原生提问工具常是 4）。"""
    qs: list[dict] = []
    if '主体' in gaps:
        qs.append({'aspect': '主体', 'q': SUBJECT_Q, 'options': [],
                   'why': '主体决定画面的核心和构图重心，没有它后面的光、色、构图都没法定'})
    if '用途' in gaps:
        qs.append({'aspect': '用途', 'q': '这张图用在哪里？', 'options': USE_OPTIONS,
                   'why': '用途决定画幅比例、主体大小和给文字留的位置'})
    if not style_known:
        qs.append({'aspect': '风格', 'q': '这几种画面里，哪一种最接近你想要的？', 'options': _style_options(said_brief, subject, use),
                   'why': '风格决定光的软硬、色彩的数量和构图的松紧'})
    if '模型' in gaps and model_options:
        mq = {'aspect': '模型', 'q': '用哪个出图工具？', 'options': _model_options(model_options, max_options),
              'why': '不同出图工具吃的提示词写法不一样，要按它来写'}
        if route_first:
            mq['why'] = '决定提示词按哪家的写法写，也决定能不能直接出一张样图给你看'
            qs.insert(min(2, len(qs)), mq)   # a9-dev6：出图途径要尽早定（定了才能出样图）；风格可以下一轮用方向来定
        else:
            qs.append(mq)
    if model_first and len(qs) > 3 and any(q['aspect'] == '模型' for q in qs[3:]):
        # a9-dev11（N1，只在 ask_first 工单时）：模型一定要在这一轮的 3 问里；放不下时风格让位（下一轮再问，或用默认定）
        qs = [q for q in qs if q['aspect'] != '风格']
    return qs[:3]


# ---------------------------------------------------------------- a9-dev5：开工前按宿主配置好 + 每次提问回到同一个入口
THEN = '用户答完后，把他的回答（点选的选项文字，或他自己打的字）逐字放进下一次 hex_turn 的 user。'


def channel_plan(host: str, elicitation: bool = False, ask_tool=None) -> list[dict]:
    """这个宿主提问时依次尝试的通道。HEX 开工前就定好，模型不用自己判断。"""
    key, p, _ = resolve_effective(host, ask_tool)
    plan: list[dict] = []
    if elicitation:
        plan.append({'channel': 'elicitation', 'by': 'HEX 的 MCP 服务自己向宿主发选择卡，用户点选；不靠你。没点选/被拒绝就进入下一条'})
    if p['mode'] == 'native':
        plan.append({'channel': 'native_tool', 'tool': p['native']['tool'],
                     'by': f"你用宿主的原生提问工具 {p['native']['tool']} 弹出点选卡（参数见 ask_pack.arguments）；工具不可用或报错就进入下一条"})
    plan.append({'channel': 'text', 'by': '把 user_text 原样发给用户，然后停下等他回复（兜底，所有宿主都能做到）'})
    return plan


def setup(host: str, elicitation: bool = False, source: str = '', ask_tool=None, ask_tool_err: str = '') -> dict:
    """hex_start 返回的“已配置好”摘要：识别到的宿主、提问通道的顺序、哪些没核实。"""
    key, p, matched_by = resolve_effective(host, ask_tool)
    plan = channel_plan(host, elicitation, ask_tool)
    names = {'elicitation': '选择卡', 'native_tool': '原生点选工具', 'text': '文字'}
    out = {'host': key, 'label': p['label'], 'host_source': source or ('ask_tool' if matched_by == 'ask_tool' else ('argument' if host.strip() else 'unknown')),
           'matched_by': matched_by, 'raw_host': (host or '').strip()[:60],
           'ask_channels': plan, 'verified': p['verified'],
           'summary': f"{p['label']}：" + ' → '.join(names[c['channel']] for c in plan),
           'rule': '每次提交 ask 后只看返回的 ask_result.do，照做；无论走哪条通道，用户的回答都回到下一次 hex_turn 的 user。'}
    if ask_tool_err:
        out['ask_tool_warning'] = ask_tool_err
    return out


def ask_result(host: str, pack: dict) -> dict:
    """每次 ask 都返回同一种结果：这一轮走哪条通道、你下一步只做一件事。不同通道最后都回到同一个入口（下一次 hex_turn 的 user）。"""
    if pack.get('mode') == 'native':
        return {'channel': 'native_tool', 'status': 'host_action',
                'do': f"把 user_text 发给用户（里面没有卡片里的问题和选项，不要自己补），同时用 ask_pack.arguments 调用 {pack.get('tool')}（用户点选）；"
                      "工具不可用或报错：改发 ask_pack.fallback_text（完整的问题和选项）并停下等回复。",
                'then': THEN}
    if pack.get('native_candidate'):
        return {'channel': 'text', 'status': 'wait_user',
                'do': '如果你当前有可用的选择卡/提问工具（如 AskUserQuestion / request_user_input），优先用它弹出 ask_pack.native_candidate.arguments（不要再发纯文字 A/B/C 列表）；'
                      '没有选择卡工具或调用失败时，把 user_text 原样发给用户，然后停下等回复，不要代答。',
                'then': THEN}
    return {'channel': 'text', 'status': 'wait_user', 'do': '把 user_text 原样发给用户，然后停下等回复，不要代答。', 'then': THEN}


def backend_hints(out) -> None:
    """box-opt（REPORT §8，未验证，待用户决定）：出图工单上附一个可选的 backend_hints，
    来自模型卡的同名字段（目前只有 moss-image：{"prompt_enhancer": "off"}）。只是建议——宿主或出图 MCP 不支持就不起作用，
    HEX 也收不到回执核实；不改工单的其他字段、不进记账。"""
    from . import models
    if not isinstance(out, dict):
        return
    stack = [out]
    while stack:
        d = stack.pop()
        for k, v in list(d.items()):
            if isinstance(v, dict):
                if k == 'ticket' and v.get('model'):
                    hint = (models.cards().get(v['model']) or {}).get('backend_hints')
                    if hint:
                        v['backend_hints'] = {**hint, 'note': '可选建议：出图工具支持这个开关就照做，不支持就忽略；回执里写实际送进模型的文字'}
                stack.append(v)
