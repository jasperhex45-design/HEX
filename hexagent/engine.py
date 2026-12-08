"""HEX 会话引擎：把模糊需求做成用户确认的提示词。
宿主提交原话和判断，HEX 核对来源、需求、授权与交付状态并渲染 user_text。
跨阶段契约委派给 contracts，图像执行仍由宿主负责。
"""
from __future__ import annotations

import copy
import hashlib
import os
import re
import uuid
from pathlib import Path

from .text import bigrams

from . import __version__, aesthetic, asking, backends, contracts, craft, critique, dissect, harness, hosts, lessons, models, opening, phrases, refs as refs_mod, render, research, store, styles, taste, uses, visible, visual
from .text import RATIO, TITLE, URL, compact, dice, empty_words, nfkc, private_hits, quote_in

# 跨题材通用、几乎总会影响结果的几项。其余维度（光、时代、镜头…）由宿主按需求命名。
CORE = {
    '用途': ('用途', '用在哪', '发布平台', '平台', '场景用途', 'purpose', 'use'),
    '主体': ('主体', '内容', '画什么', 'subject'),
    '画幅': ('画幅', '比例', '尺寸', '横竖', 'ratio', 'aspect', 'aspect_ratio'),
    '模型': ('模型', '出图工具', '工具', 'model'),
    '风格': ('风格', '方向', '视觉方向', '审美方向', 'style', 'look'),
}
SOURCES_BRIEF = ('user', 'picked', 'hex')
SOURCES_DECISION = ('user', 'picked', 'adopted', 'hex', 'history', 'ref', 'style')   # adopted（a6）：宿主提出、用户亲口采用
PAYLOAD_KEYS = {'user', 'brief', 'ask', 'directions', 'draft', 'refs', 'learn', 'forget', 'pick', 'say', 'topic',
                'caps_update', 'memory_scope', 'retry_drop', 'outcome', 'review', 'style_save', 'route', 'revision', 'intent', 'inspect', 'vision'}
SECTION_OF = {'brief': 'brief', 'refs': 'refs', 'directions': 'directions', 'draft': 'draft', 'ask': 'ask', 'learn': 'learn',
              'forget': 'forget', 'pick': 'pick', 'say': 'say', 'topic': 'topic', 'caps_update': 'caps_update',
              'memory_scope': 'memory_scope', 'retry_drop': 'retry_drop', 'user': 'user', 'style_save': 'style_save',
              'route': 'route', 'revision': 'revision', 'intent': 'intent', 'inspect': 'inspect', 'vision': 'vision'}
FILLER = ('随便', '都行', '看着办', '默认', '自定', '无', '待定', 'n/a', 'tbd', '略', '同上')
AVOID_RX = re.compile(r'不要(?:出现)?(?:任何)?([^，。,；;！!\s]{1,12})|别(?:放|加|出现)([^，。,；;！!\s]{1,10})|no\s+(text|logo|watermark|people)', re.I)
# a5：“不要求 / 不要紧”是“不 + 要求/要紧”这样的词，不是“不要 + X”（真实 Step E：“不要求一张照片…”被切成“求一张照片…”）
NOT_BUYAO = ('求', '紧')
# a5：引号里的话是在“引用”（标题文字、别人说的话、参考上的字），不当作用户本人对画面的否定要求
QUOTE_SPAN = re.compile(r'「[^」]*」|『[^』]*』|“[^”]*”|"[^"]*"')
CLAUSE_END = '，。,；;！!？?\n'
QUOTE_CHARS = '「」『』“”"'
CLAUSE_STOP = CLAUSE_END + QUOTE_CHARS   # a6（C7）：补全分句时不越过引号边界
# a5：需求项的“领域”。visual = 画面内容，必须进提示词；workflow = 流程/授权/记忆范围/出图门槛/参考用法/来源披露/宿主工作方式，
# 必须留在提示词之外；unclassified = HEX 自动抽出、还没人确认是哪一类（落进提示词即可，或由宿主/用户归类）
DOMAINS = ('visual', 'workflow')
WORKFLOW_KINDS = {'memory': '记忆范围', 'generation': '出图/暂不生成', 'confirmation': '确认门槛', 'reference_usage': '参考附件的用法',
                  'provenance': '来源与披露', 'host_workflow': '宿主的工作方式', 'review': '评审/验收的说法', 'other': '其他流程说明'}
WORKFLOW_ENFORCED = {'memory': '记忆范围（memory_scope）：本会话不从这句话学长期口味',
                     'generation': '出图门槛：确认之后另一条消息说张数、环境允许，才会发工单',
                     'confirmation': '确认门槛：只认看过当前这版之后单独发的「确认」',
                     'review': '记录在会话里；对结果的评价用 review 记（通过/部分/不通过），HEX 不会因为某一项改好就记成通过'}
PROCESS_HINT = re.compile(r'本轮|先不生成|不生成|长期口味|记成|单独确认|下一条.{0,4}确认|参考使用说明|来源页|拍摄方式未验证|未验证|未核实|https?://', re.I)
QUOTED_TEXT = re.compile(r'「([^」]{1,40})」|“([^”]{1,40})”')
COMMON_RATIOS = {'1:1', '4:5', '5:4', '3:4', '4:3', '2:3', '3:2', '9:16', '16:9', '21:9', '9:21', '5:7', '7:5',
                 '1:2', '2:1', '16:10', '10:16', '3:1', '1:3', '4:1', '1:4'}
TEXT_HINT = re.compile(r'文字|标题|写着|字样|文案|slogan|字', re.I)
NOT_AVOID = ('太', '那么', '这么', '再', '问', '改', '用', '找', '跳过', '管', '急', '担心', '客气')
BAD_WHY = re.compile(r'本地|本机|已安装|免费|方便|8188|comfy', re.I)
LEAK = re.compile(r'hex\.json|sessions/|taste\.json|HEX_HOME|8188|comfy|\.secrets', re.I)
PROMISE = re.compile(r'保证|一定(?:会)?好看|绝对好看|100%')


def _machine_err(s: dict, field: str, *texts) -> str | None:
    """a9-dev11（v4.2 B1）：宿主写的、会原样显示给用户的文字里有机器标记 → 拒收，并告诉宿主是哪几个词（只给宿主看）。
    B1b：用户自己说过的词不算（这次会话里用户的原话 + 已记下的 source=user/picked 引用；只读，不改记账）。"""
    if os.environ.get('HEX_VISIBLE_GATE') == '0':   # 重放 dev11 之前的旧记录时关掉（那时宿主说明里写 r1、seq9 不拒收）
        return None
    said = '\n'.join([user_words(s)] + [str(a.get('quote') or '') for a in s['aspects'].values()
                                         if isinstance(a, dict) and a.get('source') in ('user', 'picked')])
    hits = []
    for t in texts:
        hits += [w for w in visible.machine_words(t, said) if w not in hits]
    if not hits:
        return None
    return (f"{field}：这段会原样显示给用户，里面有机器标记（{'、'.join(hits[:6])}）——"
            '用户看不懂字段名、环境变量、阶段名、内部编号、JSON、路径或报错原文，改成大白话再交')


SOFT_TAG = '建议（不拦）：'


def _strict() -> bool:
    """a9-dev8：门槛分两级。保护用户的（原话真伪、硬要求、确认、长期口味、出图张数）一直拒收；
    只关乎“写得够不够讲究”的（光/色/构图三项、决定要在提示词里对得上、每轮修改方案要引用新参考）默认只提醒。
    HEX_STRICT=1 恢复成全部拒收（重放旧版本记录时用）。"""
    return os.environ.get('HEX_STRICT') == '1'


def _soft(errs: list, warns: list, msg: str) -> None:
    if _strict():
        errs.append(msg)
    else:
        warns.append(SOFT_TAG + msg)


class Reject(Exception):
    def __init__(self, errors: list[str]):
        super().__init__('; '.join(errors))
        self.errors = errors
        self.retry = None


def reject_body(e: Reject) -> dict:
    out = {'ok': False, 'errors': e.errors,
           'note': '本轮没有写入会话；只改 retry.fix 里的部分，retry.keep 里已通过校验的部分原样保留，带同样的 user 重发同一轮'}
    if e.retry:
        out['retry'] = e.retry
    return out


def canon(name: str) -> str:
    c = compact(name)
    for k, al in CORE.items():
        if c in {compact(a) for a in al}:
            return k
    return (name or '').strip()


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


def user_words(s: dict) -> str:
    words = [m['text'] for m in s['messages'] if m['role'] == 'user']
    words += [m['text'] for m in _inherited_words(s)]
    return '\n'.join(words)


def _inherited_words(s: dict, visited: set | None = None) -> list[dict]:
    if 'inherited_user_messages' in s:
        return s['inherited_user_messages']
    # Old handoffs have only the source pointer. Read that source without
    # rewriting either session or inventing provenance for an unavailable one.
    source_id = (s.get('handoff_from') or {}).get('session')
    visited = (visited or set()) | {s['id']}
    if not source_id or source_id in visited:
        return []
    try:
        source = store.load_session(source_id)
    except store.BadState:
        return []
    if source is None:
        return []
    return _inherited_words(source, visited) + [
        {'session': source_id, 'seq': m['seq'], 'text': m['text']}
        for m in source['messages'] if m['role'] == 'user']


def _pending_draft(s: dict, before_seq: int | None = None) -> dict | None:
    """已经展示、还没确认、之后也没有被新的追问/方向取代的那一版草稿。"""
    if s['confirmed'] or not s['drafts'] or not s['drafts'][-1].get('shown_seq') or s['drafts'][-1].get('stale'):
        return None
    d = s['drafts'][-1]
    later = [m for m in s['messages'] if m['role'] == 'hex' and m['seq'] > d['shown_seq']
             and (before_seq is None or m['seq'] < before_seq)]
    return None if any(m['kind'] in ('ask', 'directions') for m in later) else d


def _last(s: dict, role: str) -> dict | None:
    return next((m for m in reversed(s['messages']) if m['role'] == role), None)


def _add_msg(s: dict, role: str, text: str, kind: str = '') -> dict:
    m = {'seq': len(s['messages']) + 1, 'role': role, 'text': text, 'kind': kind, 'at': store.now()}
    if role == 'hex':
        m['hash'] = _sha(text)
    s['messages'].append(m)
    return m


def coverage(value: str, against: str) -> float:
    """value 的字有多少出现在 against 里（字符二元组口径；很短的值按整体包含算）。只用来发现明显不对应，不判断语义。"""
    c, a = compact(value), compact(against)
    if not c:
        return 0.0
    if len(c) <= 2:
        return 1.0 if c in a else 0.0
    b = bigrams(value)
    return sum(1 for x in b if x in a) / len(b)


def lands(what: str, final: str, at=None) -> bool:
    """一个决定是否真的落进了最终提示词：at（最终提示词里的原文片段）逐字出现，或 what 与最终文本大部分对得上。"""
    if isinstance(at, str) and at.strip():
        return compact(at) in compact(final)
    w = compact(what)
    if len(w) <= 6:   # 短的决定（“红色背景”）必须逐字出现：差一个字可能就是相反的意思
        return bool(w) and w in compact(final)
    return coverage(what, final) >= 0.5


def _load(sid: str | None) -> dict:
    try:
        s = store.load_session(sid)
    except store.BadState as e:
        raise Reject([str(e)])
    if s is None:
        raise Reject(['没有进行中的会话：先 start --brief "<用户原话>"'])
    s.setdefault('delivered_seqs', [])
    s.setdefault('pending_learn', [])
    s.setdefault('video_seq', 1 if s.get('video') else None)
    s.setdefault('caps_history', [])
    s.setdefault('pending_forget', [])
    s.setdefault('memory_scope', None)
    s.setdefault('selections', [])
    s.setdefault('reclassifications', [])
    s.setdefault('pending_reclassify', [])
    s.setdefault('receipts', [])
    s.setdefault('reviews', [])
    s.setdefault('open_targets', [])
    s.setdefault('handoff_from', None)
    s.setdefault('pending_style', None)
    s.setdefault('styles_saved', [])
    s.setdefault('style_offered', False)
    # Normalize older sessions whose confirmed receipt had already been corrected.
    image = (s.get('confirmed') or {}).get('image')
    if image and (replacement := next((r for r in s['receipts'] if r.get('supersedes') == image), None)):
        _invalidate_confirmation(s, replacement['seq'], '样图回执已更正')
    return s


# ---------------------------------------------------------------- start
def start(brief, caps=None, host='', handoff_from=None, ask_tool=None) -> dict:
    if not isinstance(brief, str) or len(compact(brief)) < 2:
        raise Reject(['brief：需要用户的原话（字符串，至少 2 个字），原样粘贴，不要改写'])
    if caps is None:
        caps = []
    if not isinstance(caps, list) or not all(isinstance(c, str) for c in caps):
        raise Reject(['caps：字符串列表，只能是 search / open / see / generate'])
    if not isinstance(host, str):
        raise Reject(['host：字符串'])
    brief = brief.strip()
    caps = sorted({c.strip() for c in caps if c.strip()})
    unknown = set(caps) - {'search', 'open', 'see', 'generate'}
    if unknown:
        raise Reject([f"caps 只能是 search,open,see,generate；不认识：{'、'.join(sorted(unknown))}"])
    hf = None
    if handoff_from is not None:
        # a6（C8）：从另一个会话交接过来（例如原会话没有 generate，不能中途加）。只记出处；不继承确认、张数、口味、参考编号。
        if not isinstance(handoff_from, dict) or not isinstance(handoff_from.get('session'), str):
            raise Reject(['handoff_from：{"session":"原会话编号","draft_id":"原草稿 draft_id（可选，推荐）"}；旧写法 draft_hash 仍可用，但同一 hash 对应多版草稿时会被拒'])
        try:
            src = store.load_session(handoff_from['session'])
        except store.BadState as e:
            raise Reject([f'handoff_from.session：{e}'])
        dh, did = handoff_from.get('draft_hash'), handoff_from.get('draft_id')
        di = None
        if did is not None or dh is not None:
            di, err = find_draft(src, did, dh)
            if err:
                raise Reject([f"handoff_from.{'draft_id' if did is not None else 'draft_hash'}：{err}"])
        hf = {'session': src['id'], 'draft_hash': dh if di is None else src['drafts'][di]['hash'],
              'draft_id': None if di is None else draft_id_of(src, di), 'source_confirmed': bool(src.get('confirmed')), 'inherits': [],
              'note': '只是出处。新会话要重新展示草稿、由用户重新确认、再单独说张数；原会话的确认和工单都不带过来。'}
    declared_profile, ask_tool_err = hosts.normalize_ask_tool(ask_tool)
    stored_ask_tool = ask_tool if declared_profile is not None else None
    host_key, host_prof, _ = hosts.resolve_effective(host, stored_ask_tool)
    sid = 'hx-' + store.CLOCK().strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:4]
    s = {'format': 'hexagent.v1', 'id': sid, 'created': store.now(), 'host': host, 'ask_tool': stored_ask_tool, 'caps': caps,
         'brief': brief, 'messages': [], 'aspects': {}, 'unclear': [], 'refs': [], 'topic': [],
         'direction_batches': [], 'picked': None, 'drafts': [], 'confirmed': None, 'delegated': False,
         'video': False, 'video_seq': None, 'ask_turns': 0, 'learned': [], 'taste_used': [], 'generation': None,
         'changes': [], 'delivered_seqs': [], 'pending_learn': [], 'pending_forget': [], 'caps_history': [],
         'memory_scope': None, 'selections': [], 'reclassifications': [], 'pending_reclassify': [],
         'receipts': [], 'reviews': [], 'open_targets': [], 'handoff_from': hf,
         'pending_style': None, 'styles_saved': [], 'style_offered': False,
         # a9-dev6：出图路线 + 样图 + 每轮“诊断/参考/方案”的循环。HEX_LOOP=0 关掉（重放旧版本记录时用）
         'loop': 0 if os.environ.get('HEX_LOOP') == '0' else 1, 'backends': backends.detect(host_key, host_prof['label'] if host_key not in ('generic', 'host_declared') else '', 'generate' in caps),
         'route': None, 'revisions': [], 'inspects': [], 'auto_steps': 0}
    s['harness'] = 1 if s['loop'] and harness.on() else 0   # a9-dev9：工单 + 自检循环 + 经验库（HEX_HARNESS=0 关掉）
    if hf and s['loop']:
        # 已经定下的需求和出图途径接着用，用户不用再说一遍；确认和工单仍然不带过来
        s['aspects'] = {k: {**v, 'inherited': src['id']} for k, v in (src.get('aspects') or {}).items() if k != '媒介'}
        s['inherited_user_messages'] = copy.deepcopy(_inherited_words(src)) + [
            {'session': src['id'], 'seq': m['seq'], 'text': m['text']}
            for m in src['messages'] if m['role'] == 'user']
        s['topic'] = list(src.get('topic') or [])
        if src.get('route'):
            s['route'] = dict(src['route'])
        hf['inherits'] = [x for x, ok in (('aspects', s['aspects']), ('topic', s['topic']), ('route', s['route'])) if ok]
        hf['note'] = '已定的需求和出图途径接着用；原会话的确认和工单不带过来。'
    m = _add_msg(s, 'user', brief, 'brief')
    _auto_understand(s, brief, 1)
    if s['loop'] and (b := backends.match(brief, s['backends'])) is not None:
        _set_route(s, b, brief, m['seq'])
    elif s['loop'] and not s.get('route'):
        _default_route(s, m['seq'])
    out = {'ok': True, 'session': sid, 'caps': caps,
           'host_profile': hosts.describe(host, stored_ask_tool, ask_tool_err),
           'setup': hosts.setup(host, ask_tool=stored_ask_tool, ask_tool_err=ask_tool_err),
           'backends': backends.summary(s['backends'])}
    if ask_tool_err:
        out['warnings'] = [ask_tool_err]
    if s.get('route'):
        out['route'] = s['route']
        if s['route'].get('default'):
            out['route_note'] = ROUTE_DEFAULT_NOTE
    if 'generate' not in caps:
        # a6（C8）：一开始就说清楚
        out['capability_note'] = ('本会话没有声明 generate：之后不能在会话中途加出图能力（只能交付提示词）。如果之后要在宿主里出图，'
                                  '要新开一个带 generate 的会话（可以用 handoff 带上出处），重新展示、重新确认、再说张数。')
    if hf:
        out['handoff_from'] = hf
    if phrases.is_video(brief) and not phrases.KEYFRAME_VALUE.search(brief):
        s['video'], s['video_seq'] = True, m['seq']
        _add_msg(s, 'hex', render.VIDEO_LINE, 'video')
        out['user_text'] = render.VIDEO_LINE
    out.update(_report(s, first=True))
    try:
        with store.lock():
            store.save_session(s)
            store.set_current(sid)
    except store.BadState as e:
        raise Reject([str(e)])
    return out


def _auto_understand(s: dict, text: str, seq: int, memory_context: bool = False) -> None:
    """a7：在原抽取之外，给本次新建的硬性项记下出处（origin=auto）。画幅、引号里的上画面文字本身就是画面内容（domain=visual）；
    “不要…”的否定仍是未分类候选。这样新会话里的项不会被误标成旧版本留下的（legacy）。"""
    before = set(s['aspects'])
    _auto_understand_inner(s, text, seq, memory_context)
    for k in set(s['aspects']) - before:
        a = s['aspects'][k]
        if a.get('hard') and 'origin' not in a:
            a['origin'] = 'auto'
            a.setdefault('domain', 'visual' if not k.startswith('排除:') else 'unclassified')


def _auto_understand_inner(s: dict, text: str, seq: int, memory_context: bool = False) -> None:
    """只抽取不需要“理解”的明确信息：当前选定的模型（被否定/说成“之前用”的不算）、常见画幅、
    引号里的上画面文字、明说不要的东西、参考链接/片名、整体委托。"""
    sel = models.selection(text)
    cur = s['aspects'].get('模型')
    cur_card = models.resolve(str(cur['value'])) if cur and cur['source'] in ('user', 'picked') else None
    asked_model = '模型' in (s.pop('asked_aspects', None) or [])   # a9-dev11（B4）：上一轮 HEX 收下的提问里有没有模型题（只读这一次）
    if sel['selected']:
        _set_aspect(s, '模型', sel['selected'][0], 'user', sel['selected'][1], seq, hard=False)
        s.pop('model_note', None)
    elif cur_card and cur_card['id'] in sel['negated'] and cur_card['id'] in sel.get('past', []):
        # a9-dev11（B4）：用户已经答过/选过的模型，后来一句长话里只说了“以前用它”、没选新的——不清空，记成要问清的矛盾
        others = [x for x in sel['ambiguous'] if x != cur_card['id']]
        s['unclear'] = list(dict.fromkeys(s['unclear'] + [
            f"模型：用户之前选了 {cur_card['label']}，这句话里说「以前用」它" + (f"，又提到了 {'、'.join(others)}" if others else '')
            + "，要问清这次还用不用它"]))
    elif cur_card and cur_card['id'] in sel['negated']:
        s['changes'].append({'aspect': '模型', 'from': cur['value'], 'to': '（用户否定了，未选新的）', 'seq': seq})
        del s['aspects']['模型']
    ev = models.model_evidence(text, sel) if asked_model and not sel['selected'] else None   # dev11 N1B4c：证据分强弱
    if asked_model and not sel['selected'] and '模型' not in s['aspects'] and text.strip() and not phrases.is_global_delegate(text) \
            and ev:   # dev11 N1B4b：只答了别的题（如风格）不算回答了模型题，模型仍是缺口
        # a9-dev11（B4）：用户在回答模型题，但没唯一点出一个 HEX 认识的模型（列了一串、说了 HEX 不认识的名字、或让 HEX 挑）：
        # 原话整句记成模型备注，这道题算答过——HEX 不再建议追问，草稿也不再请他报模型
        s['model_note'] = {'quote': text, 'mentioned': list(sel['ambiguous']), 'seq': seq, 'source': 'user'}
        if ev.get('weak'):   # dev11 N1B4c：只有一个像产品名的词（可能只是风格参照）——记成弱备注，草稿里请他核对
            s['model_note'].update(weak=True, name=ev['name'])
        s['unclear'] = [u for u in s['unclear'] if '模型' not in u]
    elif sel['ambiguous']:
        s['unclear'] = list(dict.fromkeys(s['unclear'] + [f"模型：用户同时提到了 {'、'.join(sel['ambiguous'])}，要问清用哪个"]))
    for m in RATIO.finditer(nfkc(text)):  # 只认常见画幅，避免把“10:30”这类时间当成比例
        if f'{m.group(1)}:{m.group(2)}' in COMMON_RATIOS:
            _set_aspect(s, '画幅', f'{m.group(1)}:{m.group(2)}', 'user', m.group(0), seq, hard=True)
            break
    if TEXT_HINT.search(text):  # 只有提到“文字/标题/写着…”时，引号里的内容才当作上画面的字
        for m in QUOTED_TEXT.finditer(text):
            t = m.group(1) or m.group(2)
            if not empty_words(t):
                _set_aspect(s, f'画面文字:{t}', t, 'user', t, seq, hard=True)
    t = nfkc(text)
    quoted = [(m.start(), m.end()) for m in QUOTE_SPAN.finditer(t)]
    for m in AVOID_RX.finditer(t):
        a = next(g for g in m.groups() if g)
        if phrases.is_delegate(a) or a.startswith(NOT_AVOID) or models.resolve(a):
            continue
        if m.group(0).startswith('不要') and m.group(0)[2:3] in NOT_BUYAO:
            continue   # “不要求…”“不要紧”：不是“不要 X”
        if any(b <= m.start() < e for b, e in quoted):
            continue   # 引号里的话是引用，不是用户本人的否定要求
        end = m.end()
        while end < len(t) and t[end] not in CLAUSE_STOP:
            end += 1
        quote = m.group(0)
        if end > m.end():
            # a6（C1）：不再截断。宾语没在 12 个字内结束时，按整个分句记（到标点或引号为止），
            # 否则“不要因为背景改好了就说全部通过”会变成“…全部通”这种残句硬要求
            a = a + t[m.end():end]
            quote = t[m.start():end]
        key = canon(f'排除:{a}')
        fresh = key not in s['aspects']
        memory_reply_only = memory_context and bool(phrases.MEM_ACTION_NO.search(m.group(0)))
        _set_aspect(s, f'排除:{a}', a, 'user', quote, seq, hard=True, invalidate=not memory_reply_only)
        if fresh:   # HEX 自动抽出的否定：先当“未分类”的候选，落进提示词或由宿主/用户归类
            s['aspects'][key].update({'domain': 'unclassified', 'origin': 'auto'})
    for src in URL.findall(text) + [f'《{t}》' for t in TITLE.findall(text)]:
        if not any(r['src'] == src for r in s['refs']):
            s['refs'].append({'id': f"r{len(s['refs']) + 1}", 'src': src, 'found_by': 'user', 'seen': 'none',
                              'status': 'candidate', 'why': '用户给的参考', 'takeaways': []})
    if phrases.is_global_delegate(text) and not s['drafts']:
        s['delegated'] = True


def _draft_content_sha(d: dict) -> str:
    """草稿的“完整内容”指纹：画面提示词 + 模型卡 + 模型说明 + 决定 + 附件（含 limits）+ 说明 + 出图途径。
    a8：hash 字段仍只覆盖画面提示词和模型卡（历史记录、工单、回执里都用过它，不改它的含义）。"""
    return _sha(json_dump({'rendered': d.get('rendered'), 'model': d.get('model'), 'model_line': d.get('model_line'),
                           'decisions': d.get('decisions'), 'attachments': d.get('attachments') or [],
                           'notes': d.get('notes') or [], 'backend': d.get('backend')}))


def draft_id_of(s: dict, i: int) -> str:
    """a8（复测 P2）：草稿的唯一编号 = d + 草稿序号（从 0 开始，与 draft_index、status 的 index 一致）+ 完整内容指纹。同一会话里不会重复，内容可核对。
    旧版本保存的草稿没有这个字段时按同样规则现算，不改写文件。"""
    d = s['drafts'][i]
    return d.get('draft_id') or f"d{i}-{_draft_content_sha(d)[:12]}"


def find_draft(s: dict, draft_id=None, draft_hash=None):
    """按唯一编号找草稿；只给 hash 时，hash 对应多版就报“有歧义”。返回 (index, 错误)。"""
    if draft_id is not None:
        hits = [i for i in range(len(s['drafts'])) if draft_id_of(s, i) == draft_id]
        return (hits[0], None) if hits else (None, '没有这个 draft_id')
    hits = [i for i, d in enumerate(s['drafts']) if d['hash'] == draft_hash]
    if not hits:
        return None, '没有这个草稿 hash'
    if len(hits) > 1:
        return None, (f"hash {draft_hash} 对应 {len(hits)} 版草稿（画面提示词相同，附件/说明不同）：请改用 draft_id，"
                      f"可选：{'、'.join(draft_id_of(s, i) for i in hits)}")
    return hits[0], None


def open_candidates(s: dict) -> list[dict]:
    """HEX 自动抽出、还没被归类、也还没在任何展示过的草稿里落地的“不要…”候选。"""
    last_shown = max((d.get('shown_seq') or 0 for d in s['drafts']), default=0)
    return [{'aspect': k, 'quote': a.get('quote', ''), 'seq': a.get('seq', 0)} for k, a in s['aspects'].items()
            if a.get('origin') == 'auto' and a.get('domain') == 'unclassified' and a.get('seq', 0) > last_shown]


def domain_of(a: dict) -> str | None:
    """需求项属于哪一类。旧版本（a4 及更早）的硬要求没有记录类别：一律当“未分类”（照旧要进提示词），不在读取时改写。"""
    if a.get('domain') in DOMAINS + ('unclassified',):
        return a['domain']
    return 'unclassified' if a.get('hard') else None


def origin_of(a: dict) -> str:
    return a.get('origin') or 'legacy'


def shown_in_draft(s: dict, a: dict) -> bool:
    """这一项在某版已经展示给用户的草稿里生效过（用户可能以为它是画面要求）。"""
    return any(d.get('shown_seq') and a.get('seq', 0) <= d['shown_seq'] for d in s['drafts'])


def needs_user_confirm(s: dict, a: dict) -> bool:
    """把一条硬要求移出提示词之前，要不要用户明确同意：
    本轮新抽出、还没在任何展示过的草稿里生效过的自动项，宿主可以先归类（会在草稿里显示给用户看）；
    其余（旧版本留下的、已经在草稿里当画面要求生效过的、用户原话经宿主记录的硬要求）都要用户同意。"""
    return bool(a.get('hard')) and (origin_of(a) != 'auto' or shown_in_draft(s, a))


def _set_aspect(s, name, value, source, quote, seq, hard=False, why='', meaning='', invalidate=True):
    key = canon(name)
    old = s['aspects'].get(key)
    if old and old['source'] in ('user', 'picked') and source in ('user', 'picked') and compact(str(old['value'])) != compact(str(value)):
        s['changes'].append({'aspect': key, 'from': old['value'], 'to': value, 'seq': seq})
    s['aspects'][key] = {'value': value, 'source': source, 'quote': quote, 'why': why,
                         'hard': bool(hard or (old or {}).get('hard')), 'seq': seq}
    for k in ('domain', 'origin', 'kind', 'clause'):   # 归类结果不会因为同一项被再次提到而悄悄丢掉
        if old and k in old:
            s['aspects'][key][k] = old[k]
    if meaning:
        s['aspects'][key]['meaning'] = meaning
        s['aspects'][key]['meaning_by'] = 'host（未核实）'
    if invalidate and (old or {}).get('domain') != 'workflow' \
            and (old is None or compact(str(old['value'])) != compact(str(value))) and s.get('drafts'):
        _mark_stale(s, seq, f'需求变了：{key}')


def _invalidate_confirmation(s: dict, seq: int, why: str) -> None:
    if s.get('confirmed'):
        s.setdefault('confirmation_history', []).append({**s['confirmed'], 'invalidated': {'seq': seq, 'why': why}})
        s['confirmed'] = None


def _mark_stale(s: dict, seq: int, why: str) -> None:
    """Invalidate the current draft and its confirmation after a requirement change."""
    if s['drafts'] and s['drafts'][-1].get('shown_seq') and not s['drafts'][-1].get('stale'):
        s['drafts'][-1]['stale'] = {'seq': seq, 'why': why}
        _invalidate_confirmation(s, seq, why)


# ---------------------------------------------------------------- turn
def turn(payload, sid=None) -> dict:
    if sid is not None and not isinstance(sid, str):
        raise Reject(['session：字符串'])
    try:
        with store.lock():
            try:
                return _turn(payload, sid)
            except Reject as e:
                _note_reject(payload, sid, e)
                raise
    except store.BadState as e:
        raise Reject([str(e)])
    except taste.Corrupt as e:
        raise Reject([str(e)])


def _turn(payload, sid) -> dict:
    s0 = _load(sid)
    if not isinstance(payload, dict):
        raise Reject(['turn 的输入必须是 JSON 对象'])
    errs = [f'未知字段 {k}（可用：{"、".join(sorted(PAYLOAD_KEYS))}）' for k in sorted(set(payload) - PAYLOAD_KEYS)]
    s = copy.deepcopy(s0)
    tdata = taste.load()
    taste_changed = False
    out: dict = {'ok': True, 'session': s['id']}
    warnings: list[str] = []
    pre_text: list[str] = []   # HEX 自己必须先说的话（视频边界、过时确认等）
    auto_text = ''
    post_text: list[str] = []  # 追加在后面（记忆确认、撤回回执）
    new_cards: list[dict] = []   # 用户刚同意存的风格卡：整轮通过后才写文件

    # 1) 用户这一轮的原话
    umsg = None
    if 'user' in payload:
        if not isinstance(payload['user'], str) or not payload['user'].strip():
            errs.append('user：用户这一轮的原话（逐字粘贴，字符串）')
        else:
            umsg = _add_msg(s, 'user', payload['user'].strip())
    intent = {}
    if 'intent' in payload:
        intent, e = _parse_intent(payload['intent'], umsg)
        errs += e
        if intent:
            umsg['intent'] = intent

    def consent() -> str:
        kw = phrases.memory_reply(umsg['text'])
        if intent.get('consent') == 'no':
            return 'no'
        return 'yes' if intent.get('consent') == 'yes' and kw != 'no' and not phrases.memory_veto(umsg['text']) else kw

    def reply_after_draft() -> str:
        kw = phrases.classify_after_draft(umsg['text'], merged_on())
        r = intent.get('reply')
        if r is None:
            return kw
        out['intent_by'] = 'host'
        if r == 'confirm':
            if kw == 'confirm':
                return kw
            hit = phrases.confirm_veto(umsg['text'])
            if kw == 'revise' and _current_image_ticket(s) and _image_feedback(umsg['text']):
                out['intent_by'] = 'host_vetoed'
                return kw
            if hit or _gen_route(s):
                out['intent_by'] = 'host_vetoed'
                warnings.append('intent：用户这句话不是明确的确认，已请用户单独回「确认」或说要改哪里')
                return 'ambiguous'
            return 'confirm'
        return 'ambiguous' if r == 'unsure' else r

    said = user_words(s)
    last_hex = next((m for m in reversed(s['messages'][:-1] if umsg else s['messages']) if m['role'] == 'hex'), None)
    verdict = None
    prompt_switch = keep_prompt = False
    if umsg:
        utext = umsg['text']
        memory_context = any(s.get(k) for k in ('pending_learn', 'pending_style', 'pending_forget', 'pending_lesson', 'pending_reclassify')) \
            or any(k in payload for k in ('learn', 'forget', 'style_save', 'memory_scope'))
        # 1a) 上一轮问过“要记住吗”：只有明确肯定才记（拿不准就不记）
        if s['pending_learn']:
            ans = consent()
            pend, s['pending_learn'] = s['pending_learn'], []
            if ans == 'yes':
                for it in pend:
                    res = taste.learn(tdata, {**it, 'confirm_quote': utext}, s['id'], 'said')
                    s['learned'].append({**res, 'kind': it['kind'], 'text': it['text'], 'quote': it['quote'], 'confirmed_by': utext})
                    out.setdefault('learned', []).append(res)
                taste_changed = True
            else:
                out['memory_dropped'] = [it['text'] for it in pend]
        # 1a'') 上一轮问过“要存成风格卡吗”：只有明确肯定才存（拿不准就不存）
        if s.get('pending_style'):
            ans = consent()
            card, s['pending_style'] = s['pending_style'], None
            if ans == 'yes':
                card.update({'consent_quote': utext, 'created': store.now(), 'status': 'active'})
                new_cards.append(card)
            else:
                out['style_dropped'] = card['name']
        # 1a') 上一轮问过“要从长期口味里删掉吗”：同样只有明确肯定才删
        if s['pending_forget']:
            ans = consent()
            pend, s['pending_forget'] = s['pending_forget'], []
            if ans == 'yes':
                for it in pend:
                    e = taste.find(tdata, it['taste'])
                    if e and taste.effective_status(e) in ('active', 'inferred'):
                        _retract(e, it['quote'], s, utext)
                        out.setdefault('forgotten', []).append(e['id'])
                        post_text.append(render.FORGOT_LINE.format(text=e['text'], quote=it['quote']))
                        taste_changed = True
            else:
                out['forget_dropped'] = [it['taste'] for it in pend]
        # 1a'''') a9-dev10：上一轮问过“同类图以后都先查这一项吗”：明确肯定才升成必查项，否定就不再提
        if s.get('pending_lesson'):
            ans = consent()
            ids, s['pending_lesson'] = s['pending_lesson'], []
            if ans in ('yes', 'no'):
                ld = lessons.load()
                done = lessons.decide(ld, ids, ans == 'yes', utext)
                if done and lessons.save(ld):
                    out['lesson_' + ('adopted' if ans == 'yes' else 'declined')] = [e['id'] for e in done]
        # 1a'') 上一轮问过“这几句要移到提示词外面吗”：用户明确肯定才移
        if s['pending_reclassify']:
            ans = consent()
            pend, s['pending_reclassify'] = s['pending_reclassify'], []
            if ans == 'yes':
                for rec in pend:
                    if rec['aspect'] in s['aspects']:
                        _do_reclassify(s, {**rec, 'confirmed_by': utext, 'seq': umsg['seq']}, tdata, out, post_text)
            else:
                out['reclassify_dropped'] = [r['aspect'] for r in pend]
        # 1b) 每一轮都守“只做图片”：用户中途要视频，也要先回到关键帧
        if intent.get('media') == 'still':
            # 宿主判断用户要的是静图（例如「动画角色的二维绘制感」只是画风）：听宿主的；草稿里写了视频/运镜仍会被拒
            if s['video']:
                s['video'] = False
                out['video_cleared'] = utext
        elif s['video'] and phrases.is_still_claim(utext):
            # 用户已经说了要静图（「这是静态海报」）：HEX 自己解除，不让宿主再绕一圈
            s['video'] = False
            out['video_cleared'] = utext
        elif intent.get('media') == 'video' or (phrases.is_video(utext) and not phrases.KEYFRAME_VALUE.search(utext)):
            s['video'], s['video_seq'] = True, umsg['seq']
            s['aspects'].pop('媒介', None)
            _mark_stale(s, umsg['seq'], '用户改成了视频需求')
            pre_text.append(render.VIDEO_LINE)
        # 1c) 草稿展示之后的回复
        pending = _pending_draft(s, umsg['seq'])
        requested_route = payload.get('route', {})
        if (_gen_route(s) and not s['confirmed'] and isinstance(requested_route, dict)
                and requested_route.get('backend', 'prompt_only') in ('prompt_only', backends.PROMPT_ONLY['label'])):
            remaining = backends.prompt_selection(utext)
            prompt_switch = remaining is not None
            keep_prompt = remaining == [] and pending is not None and intent.get('reply') in (None, 'confirm')
        if keep_prompt:
            pass  # A pure route change is neither feedback on the draft nor confirmation.
        elif (_direct_image_rejection(utext) and _current_image_ticket(s)
                and (aesthetic.latest_ticket_receipt(s) or {}).get('status') == 'completed'):
            verdict = umsg['draft_reply'] = out['user_reply_is'] = 'revise'
            _mark_stale(s, umsg['seq'], '用户明确拒绝当前图像')
        elif pending is not None:
            verdict = reply_after_draft()
            img = _shown_image(s) if verdict == 'confirm' else None
            if verdict == 'confirm' and img is False:   # dev17：样图还没给用户看过（还在出、在重做、或没过关卡）：这句确认落不到图上
                verdict, auto_text = 'ambiguous', NOT_SHOWN_LINE
            if verdict == 'confirm' and isinstance(img, dict) and img.get('blocking_unknown'):
                verdict, auto_text = 'ambiguous', '这张图还有结构细节看不清，需要先补足观察或换个做法，再请你确认。'
            umsg['draft_reply'] = out['user_reply_is'] = verdict
            if verdict == 'confirm':
                d = s['drafts'][-1]
                s['confirmed'] = {'draft': len(s['drafts']) - 1, 'hash': d['hash'], 'draft_id': draft_id_of(s, len(s['drafts']) - 1),
                                  'quote': utext, **(img or {}),
                                  'seq': umsg['seq'], 'shown_seq': d['shown_seq'], 'at': store.now()}
                s['delivered_seqs'].append(umsg['seq'])
            elif verdict == 'delegate':
                auto_text = render.DELEGATE_LINE.format(q=utext[:20])
            elif verdict == 'ambiguous' and not auto_text:
                auto_text = render.AMBIGUOUS_LINE
            elif verdict == 'revise':
                _mark_stale(s, umsg['seq'], '用户提了修改')
        elif s['drafts'] and not s['confirmed'] and reply_after_draft() == 'confirm':
            # 有草稿但已过时（用户改过需求 / 转成视频）：这句「确认」不能落到旧版本上
            verdict = 'confirm_stale'
            out['user_reply_is'] = verdict
            if not pre_text:
                pre_text.append(render.STALE_LINE)
        elif not s['confirmed'] and not s['drafts'] and (intent.get('reply') == 'delegate' or phrases.is_global_delegate(utext)):
            if s['ask_turns'] > 0 or phrases.is_global_delegate(utext) or (intent.get('reply') == 'delegate' and phrases.is_delegate(intent.get('quote', ''))):
                s['delegated'] = True
            else:
                out['intent_by'] = 'host_vetoed'
                warnings.append('intent：首轮尚未向用户提供选择，且引语未表达“你定/别问了”的委托意愿，不跳过首轮追问；请照常给用户提供选择')
        elif s['confirmed'] and not memory_context and (phrases._has(utext, phrases.CHANGE_REQ) or intent.get('reply') == 'revise'):
            verdict = 'revise'
            _mark_stale(s, umsg['seq'], '用户提了修改')
        if not keep_prompt and verdict in (None, 'revise', 'question'):
            _auto_understand(s, utext, umsg['seq'], memory_context)
        if s.get('harness') and (verdict == 'revise' or (verdict is None and intent.get('reply') == 'revise')):
            # dev11 N3（Q3/Q6）：用户的纠正当轮进锁定清单；只回给宿主（out.vision + 下一版 rubric 的 k 项），不对用户说
            warnings += harness.lock_correction(s, utext, umsg['seq'])
            if s.get('vision'):
                out['vision'] = s['vision']

    # 1c') a9-dev6：出图路线。用户点选/说出某条本机途径（或“只要提示词”）就记下；宿主也可以显式写 route
    if umsg and s.get('route') and not prompt_switch:
        selected_backend = next((b for b in s.get('backends') or [] if b['id'] == s['route']['id']), s['route'])
        if backends.refused(umsg['text'], selected_backend):
            s['route'] = None
            _mark_stale(s, umsg['seq'], '用户撤回了出图途径')
    if 'route' in payload:
        errs += _apply_route(s, payload['route'], umsg, said, out, keep_draft=keep_prompt)
    elif prompt_switch:
        _set_route(s, backends.PROMPT_ONLY, umsg['text'], umsg['seq'], keep_draft=keep_prompt)
        out['route'] = s['route']
    elif umsg and s.get('loop') and (not s.get('route') or (s['route'].get('default') and not s['confirmed'])) \
            and (b := backends.match(umsg['text'], s.get('backends') or [])) is not None:
        _set_route(s, b, umsg['text'], umsg['seq'])
        out['route'] = s['route']
    elif umsg and s.get('loop') and (s.get('route') or {}).get('default') and not s['confirmed'] and _switch_for_named_model(s, umsg):
        out['route'] = s['route']
    elif umsg and s.get('loop') and (s.get('route') or {}).get('default') and not s['confirmed'] \
            and (b := _default_backend(s)) and b['id'] != s['route']['id']:   # dev14：用户补充的话让题材变了（人物/写实、产品、排字）
        _set_route(s, b, '', umsg['seq'], default=True)
        out['route'] = s['route']

    # 1d) 重发被拒的同一轮：上次已经通过校验的需求项要原样带上（或在 retry_drop 里说明为什么放弃）
    retry_errs, retry_warn, retry_hit = _retry_check(s, payload, umsg)
    errs += retry_errs
    warnings += retry_warn

    # 1e) 宿主中途报告能力变化（例如用户这一轮发来了图片附件，宿主能看图了）
    if 'caps_update' in payload:
        errs += _apply_caps(s, payload['caps_update'], umsg)

    # 2) 题目标签（只能用用户说过的词，用来给口味分范围）
    if 'topic' in payload:
        tp = payload['topic']
        if not isinstance(tp, list) or not all(isinstance(t, str) and quote_in(t, said) for t in tp):
            errs.append('topic：1–4 个用户说过的词（如 ["海报"]），用于把口味归到题目下')
        else:
            s['topic'] = list(dict.fromkeys(s['topic'] + [t.strip() for t in tp]))[:4]

    # 3) 需求理解
    if 'brief' in payload:
        errs += _apply_brief(s, payload['brief'], said)
        s['host_read'] = True
        if isinstance(payload['brief'], dict) and 'classify' in payload['brief']:
            errs += _apply_classify(s, payload['brief']['classify'], umsg, tdata, out, post_text)
        if not errs:
            _resolve_overlapping_candidates(s, payload['brief'], tdata, out, post_text)

    # 4) 参考
    if 'refs' in payload:
        if not isinstance(payload['refs'], list):
            errs.append('refs：列表')
        else:
            known = {r['id']: r for r in s['refs']}
            soft_mode = (store.config().get('limits') or {}).get('soft_checks') is True
            for i, r in enumerate(payload['refs']):
                e = refs_mod.validate(r, set(s['caps']), i, known)
                if s.get('harness') and not e and isinstance(r, dict) and r.get('id') not in known:
                    role_errs = harness.check_ref_role(r, i)   # a9-dev10：新参考要写清负责哪一层、灵感还是执行、不借什么
                    if role_errs and soft_mode and not r.get('anti'):
                        r = {**r}
                        r.setdefault('role', '构图')
                        r.setdefault('use', 'inspiration')
                        r.setdefault('not_take', '不搬具体人物和文字')
                        warnings.append(f'refs[{i}] 已自动补齐默认参考分工（role/use/not_take），建议后续按实际微调')
                    else:
                        e = role_errs
                if aesthetic.on(s) and not e and isinstance(r, dict):
                    # R43（aesthetic-gap）：主参考只用作者可查、真看过 ≥800px 的专业作品，并拆成能写进提示词的参数
                    e, aw = aesthetic.check_pro_ref({**known.get(r.get('id'), {}), **r}, i, set(s['caps']),
                                                    poster=harness.task_key(s)[0] in harness.CONCEPT_USES)
                    if e and soft_mode and {**known.get(r.get('id'), {}), **r}.get('main') is not True:
                        warnings += [f'建议（未阻塞）：{msg}' for msg in e]
                        e = []
                    warnings += aw
                errs += e
                if not e:
                    old = next((x for x in s['refs'] if r.get('id') and x['id'] == r['id']), None)
                    before = {k: old.get(k) for k in refs_mod.PROVENANCE} if old else None
                    old_why = old.get('why') if old else None
                    r = {k: v for k, v in r.items() if k not in ('provenance_why', 'keep_why')} if old else r
                    rr = refs_mod.merge(s['refs'], r)
                    rr['touched_seq'] = umsg['seq'] if umsg else len(s['messages'])   # a9-dev6：这一轮找来/复看过的参考
                    if before is not None and any(rr.get(k) != before[k] for k in refs_mod.PROVENANCE):
                        rr.setdefault('provenance_history', []).append({
                            'seq': umsg['seq'] if umsg else len(s['messages']), 'before': before,
                            'after': {k: rr.get(k) for k in refs_mod.PROVENANCE}, 'why': payload['refs'][i].get('provenance_why', ''),
                            'why_text_before': old_why, 'why_text_after': rr.get('why'),
                            'declared_by': 'host', 'verified_by_hex': False, 'at': store.now()})
                        out.setdefault('provenance_corrected', []).append(rr['id'])
                        if 'why' not in payload['refs'][i] and payload['refs'][i].get('keep_why') is not True:
                            # a6（C9）：结构化来源改了，但 why 文字没动，可能还写着旧说法（P3：提醒，不拒收，保持 a5 兼容）
                            warnings.append(f"参考 {rr['id']} 的来源改了，但 why 还是旧文字（「{old_why}」）：如果它描述了旧来源，"
                                            f"按 id 再提交一次新的 why；核对过不用改就写 keep_why: true")
                    if rr.get('seen') == 'image':
                        rr['seen_note'] = refs_mod.SEEN_IMAGE_NOTE
                    if r.get('found_by') == 'host_search' and r.get('seen', 'none') == 'none' and not (before is not None and 'seen' not in r):
                        warnings.append(f"参考 {rr.get('src')} 只看了搜索摘要：takeaways 只能来自摘要文字，不要写成看过图")

    if 'refs' in payload and not errs:
        local_items = []
        for idx, rr in enumerate(s['refs']):
            if rr.get('status') == 'rejected' or rr.get('anti'):
                continue
            lpath = next((cand for cand in (rr.get('local_path'), rr.get('path'), rr.get('src'))
                          if isinstance(cand, str) and Path(cand).is_file()), None)
            if lpath:
                cap = str(rr.get('technique') or rr.get('title') or (rr.get('takeaways') or [''])[0] or rr['id']).strip()
                local_items.append({'path': lpath, 'label': chr(65 + len(local_items)), 'caption': cap})
        if len(local_items) >= 2:
            bkey = hashlib.sha256('|'.join(x['path'] for x in local_items[:4]).encode()).hexdigest()[:8]
            board_path = str(store.home() / 'boards' / s['id'] / f'refs-{bkey}.jpg')
            board_res = visual.build_reference_board(local_items[:4], board_path)
            if board_res.get('ok'):
                s['reference_board'] = board_res
                out['reference_board'] = board_res
                out['reference_board_note'] = '已生成 A/B/C/D 视觉参考联系图（reference_board.path），请直接发给用户看图定方向与细节。'
        ref_q, q_warns = refs_mod.quality_warnings(s['refs'])
        warnings += q_warns
        if ref_q:
            out['ref_quality'] = ref_q

    if 'refs' in payload and s.get('harness') and not errs:
        warnings += harness.ref_overlaps(s['refs'])
        if not s['drafts']:
            s['research_tries'] = s.get('research_tries', 0) + 1   # box-opt：第一版之前找过几次参考（只找一次，不卡住）
            if s.get('loop') and len([r for r in s['refs'] if r.get('technique') and r.get('status') != 'rejected']) < 3:
                warnings.append('建议（不拦）：refs：第一版之前最好有 3–4 张取向不同的参考，每张写 technique（一句话手法，例如“低机位 + 逆光 + 人物占画高 1/3”），'
                                '一张标 main: true 当这一版的主参考，其余标 alt: true 当备选（HEX 会在样图旁边列给用户，他指一张就换）')

    # 5) 选方向
    if 'pick' in payload:
        errs += _apply_pick(s, payload['pick'], umsg, last_hex, tdata)
        warnings += s.pop('_turn_warnings', [])

    # 5a) a9-dev10：宿主对需求的理解（情绪目标、一句话定位、锁定/可变/自由、概念载体、故事瞬间）
    vision_said = ''
    if 'vision' in payload:
        e, v = harness.check_vision(payload['vision'], s, user_words(s))
        errs += e
        if not e:
            unlock = v.pop('_unlock', [])
            warnings += v.pop('_warnings', [])
            said_v = harness.vision_text(v)   # dev11 N3（Q6）：复述只用宿主自己交的；HEX 补回的锁不对用户说
            ue, uw = harness.keep_user_locks(s, v, unlock)   # dev11 N3（Q7）：漏交的用户锁自动补回 + 提醒宿主
            errs += ue   # dev11 N3c：unlock 对不上任何一条用户锁时拒收（列出现有原话）
            warnings += uw
            if not ue and v != {k: x for k, x in (s.get('vision') or {}).items() if k != 'seq'}:
                if s.get('vision'):
                    s.setdefault('vision_history', []).append(s['vision'])
                s['vision'] = {**v, 'seq': len(s['messages'])}
                vision_said = said_v
            out['vision'] = s['vision']

    # 6) 这一轮对用户说什么（追问 / 方向 / 草稿，三选一）
    if verdict == 'confirm' and not s['confirmed']:
        verdict = 'revise'
        out['user_reply_is'] = verdict
    outward = [k for k in ('ask', 'directions', 'draft', 'revision') if k in payload]
    if len(outward) > 1:
        errs.append(f"一轮只能发一种：{'、'.join(outward)} 只能选一个")
    say = payload.get('say', '')
    if 'say' in payload and (not isinstance(say, str) or LEAK.search(say) or PROMISE.search(say) or private_hits(say)):
        errs.append('say：字符串；给用户的话里不能有文件/路径/内部词、隐私，也不能承诺画面效果（“保证好看”）')
        say = ''
    elif 'say' in payload and (me := _machine_err(s, 'say', say)):
        errs.append(me)
        say = ''
    say = visible.ref_words(say)   # r1 → 参考1
    if verdict == 'confirm' and outward:
        errs.append('用户刚确认了这一版：这一轮不要再改稿或追问，先交付')
    text = ''
    if 'ask' in payload:
        label_notes = asking.strip_labels(payload['ask'])   # a9-dev4：选项自带的 A./1. 编号先去掉，HEX 自己编号
        e, text = _apply_ask(s, payload['ask'], said, say)
        errs += e
        if not e:
            warnings += contracts.audit_ask_composition(s, payload['ask'])
            out['ask_pack'] = hosts.ask_pack(s.get('host', ''), payload['ask'], say, text, ask_tool=s.get('ask_tool'))
            s['asked_aspects'] = [canon(q['aspect'] if isinstance(q.get('aspect'), str) else '') for q in payload['ask']]   # a9-dev11（B4）：只记下问了哪些项，给下一句用户回答用
            out['ask_result'] = hosts.ask_result(s.get('host', ''), out['ask_pack'])   # a9-dev5：每次提问回到同一个入口
            text = out['ask_pack'].get('visible_text', text)   # a9-dev11（B2）：user_text 在这里拼，接入层给了卡片模式的可见文字就用它（不看宿主名）
            if s.get('harness') and not s['drafts'] and s['ask_turns'] == 1:
                # box-opt：开头那一轮，用一句大白话说清答完之后 HEX 会自己做什么（用户不知道 HEX 有哪些本事）
                line = opening.opening_line((s.get('route') or {}).get('label', '') if (s.get('route') or {}).get('default') else '')
                text = line + ('\n' + text if text else '')   # FIX-SPEC P0-1：开场白放在第一轮提问的最前面
                for k in ('text', 'fallback_text'):
                    if isinstance(out['ask_pack'].get(k), str):
                        out['ask_pack'][k] = line + '\n' + out['ask_pack'][k]
            warnings += label_notes + asking.review_asks(payload['ask'])   # 提问质量提醒（只提醒，不拒收）
    elif 'directions' in payload:
        e, text = _apply_directions(s, payload['directions'], said, tdata, say, umsg)
        errs += e
    elif 'draft' in payload:
        if s['confirmed'] and verdict != 'confirm':
            s['confirmed'] = None  # 交付后用户要改：开新一版，旧确认作废
        redo = harness.pending_redo(s) if s.get('harness') else None
        if s.get('harness') and not s.get('vision') and not errs:
            errs.append('draft：出第一版之前先写 vision（你对需求的理解，HEX 会复述给用户），可以和 draft 同一轮交。' + harness.VISION_SHAPE)
        e, w, text = _apply_draft(s, payload['draft'], said, tdata, say)
        if s.get('harness') and not e:
            soft_mode = (store.config().get('limits') or {}).get('soft_checks') is True
            # a9-dev9：出稿自检。检查项由 HEX 定（这类用途靠什么成立 + 经验库里反复被改的地方），宿主逐条指出提示词里哪一句做到了
            e, sc = harness.check_self(payload['draft'].get('selfcheck'), harness.rubric(s),
                                       ' '.join(str(v) for v in s['drafts'][-1]['rendered'].values()))
            if e and soft_mode:
                w += [f'建议（未阻塞）：{msg}' for msg in e]
                e = []
            body_all = ' '.join(str(v) for v in s['drafts'][-1]['rendered'].values())
            rv_open = next((r for r in reversed(s.get('revisions', [])) if not r.get('applied')), None)
            if not e and rv_open and rv_open.get('keep'):
                # a9-dev10：修改方案里说了“必须保留”的部分，新一版里要原样还在
                e = [f"draft.prompt：修改方案说要保留「{k['what']}」，但「{k['at'][:30]}」不在新提示词里了——"
                     f"只改方案里说要改的地方，保留的部分原样带上" for k in rv_open['keep'] if not quote_in(k['at'], body_all)]
            if not e:
                s['drafts'][-1]['selfcheck'] = sc
                if rv_open:
                    rv_open['applied'] = s['drafts'][-1].get('draft_id') or len(s['drafts']) - 1
                if redo:
                    s['drafts'][-1]['auto_redo'] = redo.get('repair_problems', redo['problems'])
                for m in harness.lint_effects(body_all, user_words(s), payload['draft'].get('decisions'), s.get('vision')):
                    _soft(e, w, m)
                if aesthetic.on(s):   # dev14：最终提示词是一段场景描述——不写百分比；贴了用户原话只提醒
                    if PCT.search(body_all):
                        e.append('draft.prompt：有百分比——写成一段场景描述（瞬间、主光和它的光源、镜头/胶片、一个点缀色），不写比例和面积')
                    for q in _pasted_quotes(s, body_all):
                        _soft(e, w, f'draft.prompt 原样贴了用户的话「{q}」——把它翻成画面里看得见的样子')
                for m in craft.against(user_words(s), body_all):   # box-opt（P0-2）：感觉词翻反了（暖 → 暗调）只提醒
                    _soft(e, w, m)
        errs += e
        warnings += w
        if (fu := s.pop('_fusion', None)):
            out['fusion'] = fu
    elif 'revision' in payload:
        e, w, text = _apply_revision(s, payload['revision'], say)
        errs += e
        warnings += w
    elif say:
        text = say.strip()

    # 6a) 出图回执（a6，C2）：宿主报告工单执行的结果。HEX 不看图、不验证，只记谁说了什么、证据是哪一级
    if 'outcome' in payload:
        confirmed_image = (s.get('confirmed') or {}).get('image')
        errs += _apply_outcome(s, payload['outcome'], umsg, out, confirming=verdict == 'confirm')
        if (receipt := out.get('receipt')) and (s.get('generation') or {}).get('preview'):
            if receipt['status'] in ('failed', 'unknown'):
                auto_text = UNAVAILABLE_PREVIEW_LINE
            elif confirmed_image and not s['confirmed']:
                auto_text = '样图回执已更正。看到当前样图后，请再单独确认。'

    # 6a'') a9-dev9：样图自检。宿主先自己看一遍图，对照检查项逐条判断；不合格且还有次数，就自己改一版再给用户
    if 'inspect' in payload:
        e, note = _apply_inspect(s, payload['inspect'], out)
        errs += e
        if note and not text:
            text = note

    # 6a') 用户对结果的评价（a6，C2）：原话 + 判断（通过/部分/不通过/未定）+ 要保留的 / 要改的
    if 'review' in payload:
        errs += _apply_review(s, payload['review'], umsg, out, post_text)
        if not errs and umsg and umsg.get('draft_reply') == 'revise' and verdict == 'confirm':
            verdict = out['user_reply_is'] = 'revise'
            s['delivered_seqs'].remove(umsg['seq'])
            s['confirmation_history'].pop()

    # 6b) 记忆范围：用户说“这次的选择只限本次，别记成长期口味”
    if 'memory_scope' in payload:
        e, fg = _apply_memory_scope(s, payload['memory_scope'], umsg, tdata)
        errs += e
        for ent, q in fg:
            out.setdefault('forgotten', []).append(ent['id'])
            post_text.append(render.FORGOT_LINE.format(text=ent['text'], quote=q))
            taste_changed = True
        if not e and umsg:
            post_text.append(render.SCOPE_LINE.format(quote=payload['memory_scope']['quote']))
            out['memory_scope'] = s['memory_scope']

    # 7) 学习：个人口味先问用户“以后都按这个来吗？”，确认后才记；做法经验（craft）直接记
    if 'learn' in payload:
        if not isinstance(payload['learn'], list):
            errs.append('learn：列表')
        else:
            for i, item in enumerate(payload['learn']):
                p = taste.validate_learn(item, said)
                if not p:
                    srcm = next((m for m in reversed(s['messages']) if m['role'] == 'user' and quote_in(item['quote'], m['text'])), None)
                    before = not any(q <= srcm['seq'] for q in s['delivered_seqs']) if srcm else True
                    clause = taste.clause_of(srcm['text'], item['quote']) if srcm else item['quote']
                    if (why := taste.durability_problem(item['kind'], clause, before)):
                        p = [why]
                    sc = s.get('memory_scope')
                    if not p and item['kind'] != 'craft' and sc and (not srcm or srcm['seq'] <= sc['seq']):
                        p = [f"用户说过「{sc['quote']}」（只限本次）；要记长期口味，得是用户在那之后亲口说的“以后都…”"]
                errs += [f'learn[{i}]：{x}' for x in p]
                if p or errs:
                    continue
                item = {k: item[k] for k in ('kind', 'text', 'quote', 'tags', 'aspect', 'against') if k in item}
                item['tags'] = item['tags'] if 'tags' in item else s['topic']  # 显式 [] = 通用口味
                if item['kind'] == 'craft':
                    res = taste.learn(tdata, item, s['id'], 'said')
                    s['learned'].append({**res, 'kind': 'craft', 'text': item['text'], 'quote': item['quote']})
                    out.setdefault('learned', []).append(res)
                    taste_changed = True
                else:
                    s['pending_learn'].append(item)
                    out.setdefault('pending_memory', []).append(item['text'])
            if s['pending_learn'] and 'pending_memory' in out:
                post_text.append(render.memory_question(s['pending_learn']))
            if (cap := taste.capacity_problem(tdata)):
                errs.append(cap)

    # 7a) 风格卡：宿主只给名字/标签/场合；内容由 HEX 从用户确认过的草稿里取；用户下一句明确肯定才存
    if 'style_save' in payload:
        errs += _apply_style_save(s, payload['style_save'], out, post_text)

    # 7b) 撤回口味（分层）：
    #   - 没被用户确认过的推断条目（如旧版本由“选方向”自动写入的）：引用用户这一轮原话即可撤回，不查关键词；
    #   - 用户确认过的条目：这句话本身明说撤回（删/撤/别再按…）就直接撤；否则先问一句，用户回“对”才撤。
    #   减少记忆只要用户原话；删除用户确认过的记忆要用户确认。
    if 'forget' in payload:
        fl = payload['forget']
        if not isinstance(fl, list):
            errs.append('forget：[{"taste":"t-…","quote":"用户这一轮的原话"}]')
        elif not umsg:
            errs.append('forget：只能在用户这一轮的话里有撤回/纠正意思时使用（同一个 turn 里要有 user）')
        else:
            asked = []
            for i, x in enumerate(fl):
                e = taste.find(tdata, x.get('taste', '')) if isinstance(x, dict) and isinstance(x.get('taste'), str) else None
                q = str(x.get('quote', '')) if isinstance(x, dict) else ''
                st = taste.effective_status(e) if e else None
                if e is not None and e['id'] in out.get('forgotten', []):
                    continue   # 同一轮里 memory_scope 已经撤回了它
                if st not in ('active', 'inferred'):
                    errs.append(f'forget[{i}].taste：一条有效的口味 id（hex_taste list 里能看到；已撤回的不用再撤）。'
                                '用户只是说“这次的选择别记成长期口味”而口味库里没有对应条目时，用 memory_scope，不用 forget')
                elif not quote_in(q, umsg['text']):
                    errs.append(f'forget[{i}].quote：必须是用户这一轮的原话（逐字）')
                elif st == 'inferred' or phrases.is_withdrawal(taste.clause_of(umsg['text'], q)):
                    _retract(e, q, s)
                    out.setdefault('forgotten', []).append(e['id'])
                    post_text.append(render.FORGOT_LINE.format(text=e['text'], quote=q))
                    taste_changed = True
                else:
                    s['pending_forget'].append({'taste': e['id'], 'quote': q, 'seq': umsg['seq']})
                    asked.append(e)
            if asked:
                out['pending_forget'] = [e['id'] for e in asked]
                post_text.append(render.forget_question(asked))

    if errs:
        raise Reject(errs)

    # Issue against the final validated state of this turn, after structured
    # requirements and route changes have had a chance to invalidate consent.
    if umsg and s['confirmed']:
        n = phrases.generation_count(umsg['text'])
        merged = phrases.consent_count(umsg['text']) if s['confirmed']['seq'] == umsg['seq'] and merged_on() else None
        if merged is not None:
            n = merged
        if n is not None:
            if s['confirmed']['seq'] == umsg['seq'] and merged is None:
                out['generation'] = {'issued': False, 'user_note': render.GEN_SEPARATE_LINE}
            else:
                out['generation'] = _generation(s, n, umsg['text'], umsg['seq'])

    # 7c) a9-dev6：用户选了能出图的途径 → 新稿直接出一张样图（不用先把提示词甩给用户、也不用等「确认」+ 张数）
    if 'draft' in payload and (s.get('route') or {}).get('kind') not in (None, 'none') and not s['confirmed']:
        pv = _preview(s)
        out['generation'] = pv
        if pv['issued']:
            d = s['drafts'][-1]
            text = render.preview(d['decisions'], s['route']['label'], {r['id']: r for r in s['refs']}, say)
            if d.get('auto_redo'):
                text = AUTO_REDO_LINE + '\n' + '\n'.join(f'- {p}' for p in d['auto_redo']) + '\n' + text
            if s['route'].get('default') and not s['route'].get('told'):
                text += '\n' + ROUTE_SWITCH_LINE
                s['route']['told'] = True

    # 8) 组织本轮给用户的原文
    if verdict == 'confirm':
        d = s['drafts'][s['confirmed']['draft']]
        for tid in d.get('taste_ids', []):  # 用了历史口味且用户确认：给那条口味一点正证据
            e = taste.find(tdata, tid)
            if e and taste.effective_status(e) == 'active':
                e['evidence'].append({'session': s['id'], 'quote': umsg['text'], 'how': 'reused',
                                      'strength': taste.STRENGTH['reused'], 'at': store.now()})
                taste_changed = True
        gen_note = (out.get('generation') or {}).get('user_note', '')
        text = render.delivered(models.cards()[d['model']], d['rendered'], d['model_line'], gen_note,
                                outside=_outside(s, d.get('notes') or [], d.get('attachments') or [], d.get('backend'), d),
                                once=bool((s.get('memory_scope') or {}).get('session_only')), visual_note=d.get('visual_note', ''))
        out['delivery'] = _write_delivery(s, d)
        if (prop := _harvest(s)):
            s['pending_lesson'] = [e['id'] for e in prop]
            post_text.append(render.lesson_question(prop))
    elif keep_prompt and 'draft' not in payload and (d := _pending_draft(s)):
        prompt_note = '已切换为只交提示词。请看下面这版提示词，满意后单独回「确认」。'
        taste_rows = {e['id']: {'last_quote': taste.said_quote(e)} for e in tdata['entries'] if e['id'] in d.get('taste_ids', [])}
        text = render.draft(models.cards()[d['model']], d['rendered'], d['model_line'], d['decisions'],
                            {r['id']: r for r in s['refs']}, taste_rows, '\n'.join(filter(None, (text, prompt_note))),
                            landed=d.get('landed'),
                            outside=_outside(s, d.get('notes') or [], d.get('attachments') or [], d.get('backend'), d),
                            merged=merged_on(), visual_note=d.get('visual_note', ''))
    elif not text and auto_text:
        text = auto_text
    elif not text and out.get('generation'):
        text = out['generation']['user_note']
    if vision_said and verdict != 'confirm':
        text = vision_said + ('\n\n' + text if text else '')
    if 'draft' in payload and text and s.get('harness') and s['delegated'] and s['ask_turns'] == 0 and len(s['drafts']) == 1 \
            and (al := assume_line(s['drafts'][-1])):   # 只在一开口就说别问时（f2 复测：答了题、只说“取景你定”的不算）
        text = al + '\n\n' + text   # box-opt：用户说了别问——第一版开头一句交代关键假设
    full = '\n'.join(x for x in pre_text + [text] + post_text if x)
    if full:
        kind = next((k for k in ('ask', 'directions', 'draft', 'revision') if k in payload), 'delivered' if verdict == 'confirm' else 'say')
        if pre_text and kind == 'say' and s['video'] and render.VIDEO_LINE in pre_text:
            kind = 'video'
        if kind == 'say' and vision_said and full == vision_said:
            kind = 'vision'   # a9-dev10：只是复述理解，不是在等用户回答
        elif kind == 'say' and s.get('harness') and not s['drafts'] and 'refs' in payload and 'user' not in payload:
            kind = 'progress'   # box-opt（f1 复测）：找完参考顺手说一句进度，不是在等用户回答——接着出稿，不停下
        m = _add_msg(s, 'hex', full, kind)
        if kind == 'draft' or (kind == 'say' and keep_prompt and _pending_draft(s)):
            s['drafts'][-1]['shown_seq'] = m['seq']
        out['user_text'] = full
    if taste_changed:
        taste.save(tdata)
    engine_inspect.flush_pending_lessons(s)
    for card in new_cards:
        try:
            styles.add(card)
            s['styles_saved'].append({'id': card['id'], 'name': card['name']})
            out.setdefault('style_saved', []).append({'id': card['id'], 'name': card['name']})
        except styles.Corrupt as e:
            out.setdefault('style_not_saved', []).append(str(e))
    nd = s.pop('_new_draft', None)
    if nd:   # a8：草稿的唯一编号（外部引用这版草稿时用它，不用只覆盖画面提示词的 hash）
        out['draft_id'], out['draft_index'] = nd, len(s['drafts']) - 1
    s['auto_steps'] = 0 if umsg else s.get('auto_steps', 0) + 1
    out.update(_report(s))
    store.save_session(s)
    if retry_hit:
        store.resolve_rejection(s['id'], retry_hit)
    warnings += s.pop('_fmt_warns', [])
    if warnings:
        out['warnings'] = warnings
    return out


# ---------------------------------------------------------------- 拒收与重发
def _section(err: str) -> str:
    if err.startswith(('硬要求', '「')) or '在最终提示词里' in err:
        return 'draft'   # 草稿整体核对（硬要求、流程说明混进提示词）
    m = re.match(r'([a-z_]+)', err)
    return m.group(1) if m and m.group(1) in PAYLOAD_KEYS else 'turn'


def _retry_plan(payload, errors: list[str]) -> dict:
    """被拒时告诉宿主：哪些部分已经通过校验、重发时原样保留；哪些要改。"""
    fix = sorted({_section(e) for e in errors})
    keep = sorted(k for k in payload if k in PAYLOAD_KEYS and k not in fix) if isinstance(payload, dict) else []
    plan = {'keep': keep, 'fix': fix}
    br = payload.get('brief') if isinstance(payload, dict) else None
    if isinstance(br, dict) and isinstance(br.get('set'), list):
        bad = {int(m.group(1)) for e in errors if (m := re.match(r'brief\.set\[(\d+)\]', e))}
        plan['brief_set_ok'] = [i for i in range(len(br['set'])) if i not in bad]
        plan['brief_set_fix'] = sorted(bad)
    return plan


def _note_reject(payload, sid, exc: Reject) -> None:
    """把被拒的请求记到 rejected/<会话>.json（只做重发核对的旁路记录，不改会话状态）。"""
    exc.retry = _retry_plan(payload, exc.errors)
    try:
        s = _load(sid)
    except (store.BadState, Reject):
        s = None
    so = bool((s and (s.get('memory_scope') or {}).get('session_only')) or (isinstance(payload, dict) and isinstance(payload.get('memory_scope'), dict) and payload['memory_scope'].get('session_only')))
    if harness.on() and exc.errors and not so:
        try:   # a9-dev9：记下宿主在哪一步被退回，下次派同一步时提醒（session_only 不写长期经验库）
            lessons.slip(_section(exc.errors[0]), exc.errors[0])
        except (OSError, store.BadState):
            pass
    if s is None or not isinstance(payload, dict) or not isinstance(payload.get('user'), str) or not payload['user'].strip():
        return
    br = payload.get('brief') if isinstance(payload.get('brief'), dict) else {}
    items = br.get('set') if isinstance(br.get('set'), list) else []
    ok_items = [items[i] for i in exc.retry.get('brief_set_ok', []) if isinstance(items[i], dict)
                and isinstance(items[i].get('aspect'), str)]
    seq, sha = len(s['messages']) + 1, _sha(payload['user'].strip())
    brief_ok = [{'aspect': canon(x['aspect']), 'quote': x.get('quote', ''), 'source': x.get('source', '')} for x in ok_items]
    had = {k for k in payload if k in PAYLOAD_KEYS}
    prev = store.pending_rejection(s['id'], sha, seq)
    if prev:   # 同一轮连续被拒：前几次已经通过校验的需求项继续要求带上（除非这次已经在 retry_drop 里说明放弃）
        rd = payload.get('retry_drop') if isinstance(payload.get('retry_drop'), list) else []   # a6：fuzz 发现非列表会崩
        dropped = {canon(x['aspect']) for x in rd if isinstance(x, dict) and isinstance(x.get('aspect'), str)}
        have = {x['aspect'] for x in brief_ok}
        brief_ok += [x for x in prev['brief_ok'] if x['aspect'] not in have and x['aspect'] not in dropped]
        had |= set(prev['had'])
        store.resolve_rejection(s['id'], prev['id'])
    store.log_rejection(s['id'], {'at': store.now(), 'seq': seq, 'user_sha': sha, 'brief_ok': brief_ok,
                                  'had': sorted(had), 'errors': exc.errors, 'retry': exc.retry})


def _parse_intent(it, umsg) -> tuple[dict, list[str]]:
    """a9-dev8：用户这句话是什么意思，由宿主判断并引用原话；HEX 只核对引用是真的，并在危险方向兜底（见 phrases.confirm_veto）。"""
    shape = ('intent：{"reply":"confirm/revise/question/unsure/delegate","media":"still/video","consent":"yes/no",'
             '"quote":"用户这一轮原话里支持你判断的那一段（逐字）"}——reply/media/consent 至少写一个')
    if not umsg:
        return {}, ['intent：判断的是用户这一轮的话，同一个 turn 里要有 user']
    if not isinstance(it, dict) or set(it) - {'reply', 'media', 'consent', 'quote', 'why', 'reason', 'note'} or not set(it) & {'reply', 'media', 'consent'}:
        return {}, [shape]
    if it.get('reply', phrases.INTENT_REPLY[0]) not in phrases.INTENT_REPLY or it.get('media', 'still') not in phrases.INTENT_MEDIA \
            or it.get('consent', 'yes') not in phrases.INTENT_CONSENT:
        return {}, [shape]
    if not isinstance(it.get('quote'), str) or not it['quote'].strip() or not quote_in(it['quote'], umsg['text']):
        return {}, ['intent.quote：用户这一轮原话里支持你判断的那一段（逐字）']
    return {k: it[k] for k in ('reply', 'media', 'consent', 'quote') if k in it}, []


def _retry_check(s, payload, umsg) -> tuple[list[str], list[str], str | None]:
    rd = payload.get('retry_drop')
    if rd is not None and (not isinstance(rd, list) or not all(isinstance(x, dict) and isinstance(x.get('aspect'), str)
                                                               and isinstance(x.get('why'), str) and len(x['why'].strip()) >= 4 for x in rd)):
        return ['retry_drop：[{"aspect":"上次通过校验、这次要放弃的需求项","why":"为什么放弃（如用户这次改口了）"}]'], [], None
    if not umsg:
        return (['retry_drop：只在重发被拒的同一轮（带同样的 user）时使用'] if rd else []), [], None
    rej = store.pending_rejection(s['id'], _sha(umsg['text']), umsg['seq'])
    if not rej:
        return (['retry_drop：没有找到被拒的同一轮；只在重发时使用'] if rd else []), [], None
    br = payload.get('brief') if isinstance(payload.get('brief'), dict) else {}
    now_aspects = {canon(x['aspect']) for x in (br.get('set') if isinstance(br.get('set'), list) else [])
                   if isinstance(x, dict) and isinstance(x.get('aspect'), str)}
    dropped_ok = {canon(x['aspect']) for x in rd or []}
    missing = [x for x in rej['brief_ok'] if x['aspect'] not in now_aspects and x['aspect'] not in dropped_ok]
    errs = []
    if missing:
        errs.append('这是重发被拒的同一轮：上次已经通过校验的需求项这次没带上——'
                    + '；'.join(f"「{x['aspect']}」（原话：{x['quote']}）" for x in missing)
                    + '。请把它们原样放回 brief.set；确实要放弃的，写进 retry_drop 并说明原因。只写在 say 里不算记录。')
    warns = []
    for k in ('directions', 'draft', 'ask'):
        if k in rej['had'] and k not in payload:
            warns.append(f'上次被拒的请求里有 {k}，这次没有：写在 say 里的方案文字只是给用户看的话，HEX 不会把它记成结构化的{k}'
                         '（不能被选择、细化或核对）。需要时下一轮再用结构化字段补上。')
    return errs, warns, rej['id']


def _apply_caps(s, cu, umsg) -> list[str]:
    """宿主报告本会话能力变化（含可选的 host / ask_tool 宿主提问能力更新）。HEX 只记录“宿主说它现在能/不能做什么”，自己从不看图、不联网。"""
    if not isinstance(cu, dict) or not set(cu) <= {'add', 'remove', 'why', 'host', 'ask_tool'}:
        return ['caps_update：{"add":["see"], "remove":[], "why":"能力为什么变了（如：用户这一轮发了图片附件，宿主能看图）"}']
    add, rem = cu.get('add', []), cu.get('remove', [])
    if not all(isinstance(x, list) and all(isinstance(c, str) for c in x) for x in (add, rem)):
        return ['caps_update.add/remove：字符串列表']
    known = {'search', 'open', 'see', 'generate'}
    bad = sorted((set(add) | set(rem)) - known)
    if bad:
        return [f"caps_update：只能是 search/open/see/generate；不认识：{'、'.join(bad)}"]
    if 'generate' in add:
        return ['caps_update：generate 不能中途加（这是设计上的限制，不要绕过）。要出图就新开一个带 generate 的会话：'
                'hex_status {handoff:true} 拿到交接包，hex_start 时带 handoff_from；新会话要重新展示、重新确认、再说张数']
    has_host_update = 'host' in cu or 'ask_tool' in cu
    if 'host' in cu and not isinstance(cu['host'], str):
        return ['caps_update.host：字符串']
    if 'ask_tool' in cu and cu['ask_tool'] is not None:
        _, ask_err = hosts.normalize_ask_tool(cu['ask_tool'])
        if ask_err:
            return [ask_err]
    if set(add) & set(rem) or (not has_host_update and not (set(add) - set(s['caps']) or set(rem) & set(s['caps']))):
        return ['caps_update：要真的有变化（新加的能力原来没有，或去掉的能力原来有），add 和 remove 不能重叠']
    if not isinstance(cu.get('why'), str) or len(cu['why'].strip()) < 4:
        return ['caps_update.why：写一句为什么变了（会记录在会话里，作为宿主的声明）']
    before = list(s['caps'])
    s['caps'] = sorted((set(s['caps']) | set(add)) - set(rem))
    rec = {'seq': umsg['seq'] if umsg else len(s['messages']), 'before': before, 'after': s['caps'],
           'add': sorted(set(add)), 'remove': sorted(set(rem)), 'why': cu['why'].strip(),
           'declared_by': 'host', 'verified_by_hex': False, 'at': store.now()}
    if 'host' in cu:
        s['host'] = cu['host']
        rec['host'] = cu['host']
    if 'ask_tool' in cu:
        s['ask_tool'] = cu['ask_tool']
        rec['ask_tool'] = cu['ask_tool']
    s['caps_history'].append(rec)
    return []


def _retract(e: dict, quote: str, s: dict, confirmed_by: str = '') -> None:
    was = taste.effective_status(e)
    e['status'] = 'retracted'
    e['retracted'] = {'at': store.now(), 'quote': quote, 'session': s['id'], 'was': was,
                      **({'confirmed_by': confirmed_by} if confirmed_by else {})}


def _apply_memory_scope(s, ms, umsg, tdata):
    if not umsg:
        return ['memory_scope：要和用户这一轮的原话一起发（同一个 turn 里要有 user）'], []
    if not isinstance(ms, dict) or ms.get('session_only') is not True or not isinstance(ms.get('quote'), str):
        return ['memory_scope：{"session_only": true, "quote": "用户这一轮说“只限这次/别记成长期口味”的原话（逐字）"}'], []
    if not quote_in(ms['quote'], umsg['text']):
        return ['memory_scope.quote：必须是用户这一轮的原话（逐字）'], []
    s['memory_scope'] = {'session_only': True, 'quote': ms['quote'], 'seq': umsg['seq'], 'at': store.now(),
                         'source': 'user', 'interpreted_by': 'host'}
    gone = []
    for e in tdata['entries']:   # 本会话里推断出来、用户没确认过的个人口味：随这句话一起撤回
        evs = [v for v in e.get('evidence', []) if isinstance(v, dict)]
        if e.get('kind') in ('prefer', 'avoid') and taste.effective_status(e) == 'inferred' and evs \
                and all(v.get('session') == s['id'] for v in evs):
            _retract(e, ms['quote'], s)
            gone.append((e, ms['quote']))
    return [], gone


OUTCOME_STATUS = ('completed', 'failed', 'unknown', 'blocked')   # blocked（a9-dev6）：出图服务的审核拦截
OUTCOME_EVIDENCE = {'native_envelope': '宿主说拿到了原生服务的执行记录', 'host_observed': '宿主说它看到了产出文件/像素',
                    'operator_log': '只有操作方的日志', 'none': '没有任何证据'}
VERDICTS = {'pass': '通过', 'partial': '部分达标', 'fail': '不通过', 'undecided': '还没定'}
REVIEWERS = {'owner': '用户本人', 'proxy': '受托的代理', 'unknown': '不确定是谁'}
SHA256 = re.compile(r'[0-9a-f]{64}')


def _apply_outcome(s, oc, umsg, out, *, confirming=False) -> list[str]:
    gen = s.get('generation') or {}
    if not isinstance(oc, dict):
        return ['outcome：{"ticket":"工单 hash","status":"completed/failed/unknown","evidence":"native_envelope/host_observed/operator_log/none",'
                '"artifacts":[{"label":"…","sha256":"（可选）","path":"本机文件路径（关卡要用）"}],"backend":{"name":"…","model":"unknown"},"references_used":"attached_as_input/not_attached/unknown"}']
    if not gen.get('hash'):
        return ['outcome：这个会话没有发出过出图工单。没有工单的出图（例如外部诊断）不能记成工单回执；'
                '用户要评价它，用 review 并写 basis: "untracked"']
    if oc.get('ticket') not in {gen['hash'], gen.get('draft_id')} - {None}:
        return [f"outcome.ticket：要等于已发出工单的 draft_id（{gen.get('draft_id')}）或 hash（{gen['hash']}）"
                if gen.get('draft_id') else f"outcome.ticket：要等于已发出工单的 hash（{gen['hash']}）"]
    errs = []
    st, ev = oc.get('status'), oc.get('evidence')
    if st not in OUTCOME_STATUS:
        errs.append(f"outcome.status：{'/'.join(OUTCOME_STATUS)}（不知道就写 unknown）")
    if ev not in OUTCOME_EVIDENCE:
        errs.append(f"outcome.evidence：{'/'.join(OUTCOME_EVIDENCE)}")
    elif ev == 'none' and st == 'completed':
        errs.append('outcome：没有证据（evidence=none）就不能说 completed，写 unknown')
    arts = oc.get('artifacts', [])
    if not isinstance(arts, list) or not all(isinstance(a, dict) and isinstance(a.get('label'), str) and a['label'].strip()
                                            and (a.get('sha256') is None or (isinstance(a['sha256'], str) and SHA256.fullmatch(a['sha256'])))
                                            for a in arts):
        errs.append('outcome.artifacts：[{"label":"产出文件的名字或说明","sha256":"（可选）64 位小写十六进制"}]')
    elif st == 'completed' and not arts:
        errs.append('outcome：completed 要至少列一个产出（label 即可）')
    bk = oc.get('backend')
    if bk is not None and (not isinstance(bk, dict) or not isinstance(bk.get('name'), str) or not isinstance(bk.get('model', 'unknown'), str)):
        errs.append('outcome.backend：{"name":"出图途径","model":"宿主知道的模型名，不知道就写 unknown"}')
    ru = oc.get('references_used', 'unknown')
    if ru not in ('attached_as_input', 'not_attached', 'unknown'):
        errs.append('outcome.references_used：attached_as_input / not_attached / unknown（附上了不等于模型真的用上了）')
    sup = oc.get('supersedes')
    prev = aesthetic.latest_ticket_receipt(s)
    if sup is not None and (not prev or sup != prev['id']):
        errs.append('outcome.supersedes：必须引用当前工单的最新回执')
    if sup is None and prev and prev['status'] not in ('blocked', 'failed'):
        errs.append(f"outcome：这张工单已经有回执 {prev['id']}；回执不能改，要更正就新记一条并写 supersedes: \"{prev['id']}\"")
    if errs:
        return errs
    replaces_confirmation = sup is not None and sup == (s.get('confirmed') or {}).get('image')
    if replaces_confirmation and confirming:
        return ['outcome：请先单独更正回执，展示更正后的样图后再请用户确认']
    rid = f"o{len(s['receipts']) + 1}"
    s['receipts'].append({'id': rid, 'ticket_hash': gen['hash'], **({'draft_id': gen['draft_id']} if gen.get('draft_id') else {}),
                          'request_seq': gen.get('request_seq'), 'confirm_seq': gen.get('confirm_seq'),
                          'count': gen.get('count'), 'status': st, 'evidence': ev, 'evidence_label': OUTCOME_EVIDENCE[ev],
                          'artifacts': [{'label': a['label'].strip(), 'sha256': a.get('sha256'),
                                         **({'path': a['path']} if isinstance(a.get('path'), str) else {})} for a in arts],
                          'backend': {'name': bk['name'], 'model': bk.get('model', 'unknown')} if bk else None,
                          'references_used': ru, 'note': oc.get('note') if isinstance(oc.get('note'), str) else '',
                          'supersedes': sup, 'declared_by': 'host', 'verified_by_hex': False,
                          'seq': umsg['seq'] if umsg else len(s['messages']), 'at': store.now()})
    out['receipt'] = s['receipts'][-1]
    if replaces_confirmation:
        _invalidate_confirmation(s, out['receipt']['seq'], '样图回执已更正')
    return []


def _apply_review(s, rv, umsg, out, post_text) -> list[str]:
    if isinstance(rv, dict) and rv.get('from_seq') is not None:
        # 补记：用户之前（例如旧版本时）已经说过的评价，现在才结构化记下来。引用那一条的原话，标成“补记”
        fs = rv['from_seq']
        src = next((m for m in s['messages'] if m['role'] == 'user' and m['seq'] == fs), None) if isinstance(fs, int) else None
        if src is None:
            return ['review.from_seq：要补记的那条用户消息的 seq（hex_status 里能看到）']
        gen = s.get('generation') or {}
        if rv.get('receipt') is not None and gen.get('request_seq') and fs <= gen['request_seq']:
            return ['review.from_seq：评价要在出图请求之后说的']
        umsg = {**src, 'recorded_later': True}
    if not umsg:
        return ['review：要和用户这一轮的原话一起发（同一个 turn 里要有 user）']
    if not isinstance(rv, dict):
        return ['review：{"receipt":"o1","verdict":"pass/partial/fail/undecided","quote":"用户评价的原话","reviewer":"owner/proxy/unknown",'
                '"kept":[{"what":"…","quote":"…"}],"fix":[{"what":"…","quote":"…"}],"host_observation":"（可选）你自己看图的观察"}']
    errs = []
    rec = rv.get('receipt')
    if rec is None:
        if rv.get('basis') != 'untracked':
            errs.append('review.receipt：评价的是哪条回执（outcome 返回的 id）；评价的结果不是 HEX 工单产出的，写 "receipt": null, "basis": "untracked"')
    elif not any(r['id'] == rec for r in s['receipts']):
        errs.append('review.receipt：没有这条回执（先用 outcome 记回执；状态不知道也可以记 unknown）')
    v = rv.get('verdict')
    if v not in VERDICTS:
        errs.append(f"review.verdict：{'/'.join(VERDICTS)}")
    if not isinstance(rv.get('quote'), str) or not quote_in(rv['quote'], umsg['text']):
        errs.append('review.quote：用户这一轮表达评价的原话（逐字）')
    who = rv.get('reviewer', 'unknown')
    if who not in REVIEWERS:
        errs.append(f"review.reviewer：{'/'.join(REVIEWERS)}（宿主声明，HEX 无法核实）")
    lists = {}
    for k in ('kept', 'fix'):
        xs = rv.get(k, [])
        if not isinstance(xs, list) or not all(isinstance(x, dict) and isinstance(x.get('what'), str) and x['what'].strip()
                                              and isinstance(x.get('quote'), str) and quote_in(x['quote'], umsg['text']) for x in xs):
            errs.append(f'review.{k}：[{{"what":"具体哪一点","quote":"用户这一轮的原话（逐字）"}}]')
            xs = []
        lists[k] = xs
    if v == 'pass' and lists['fix']:
        errs.append('review：判断是通过，但又列了要改的地方——是“部分达标”（partial）吧？按用户的原话选')
    ho = rv.get('host_observation')
    if ho is not None and (not isinstance(ho, str) or LEAK.search(ho) or PROMISE.search(ho)):
        errs.append('review.host_observation：一段文字（你自己的观察，会标成宿主的观察）')
    elif ho and (me := _machine_err(s, 'review.host_observation', ho)):
        errs.append(me)
    if errs:
        return errs
    rid = f"v{len(s['reviews']) + 1}"
    s['reviews'].append({'id': rid, 'receipt': rec, 'basis': 'ticket' if rec else 'untracked', 'verdict': v, 'quote': rv['quote'],
                         'reviewer': who, 'kept': lists['kept'], 'fix': lists['fix'],
                         'host_observation': ho or '', 'seq': umsg['seq'], 'at': store.now(),
                         'recorded_later': bool(umsg.get('recorded_later')),
                         'note': 'HEX 没有看图；这是评价的记录，不是 HEX 的验收'})
    current = aesthetic.latest_ticket_receipt(s)
    if (who == 'owner' and v in ('fail', 'partial') and rec and current and rec == current['id']
            and umsg['seq'] > current['seq'] and _current_image_ticket(s, historical=True)
            and umsg['seq'] >= ((s.get('confirmed') or {}).get('seq') or 0)):
        _mark_stale(s, umsg['seq'], '用户对当前图像的评价要求修改')
        if not umsg.get('recorded_later'):
            umsg['draft_reply'] = 'revise'
            out['user_reply_is'] = 'revise'
    for x in lists['fix']:
        s['open_targets'].append({'what': x['what'].strip(), 'quote': x['quote'], 'review': rid, 'seq': umsg['seq'], 'addressed_in': None})
    engine_inspect.record_review_learning(s, rv, lists)
    out['review'] = s['reviews'][-1]
    if who == 'owner' and s.get('loop'):
        out['review_note'] = render.review_line(s['reviews'][-1], VERDICTS[v], REVIEWERS[who])   # box-opt（P1-3）：用户本人的评价只回宿主，不对他复述“记下了…HEX 没有看图”
    else:
        post_text.append(render.review_line(s['reviews'][-1], VERDICTS[v], REVIEWERS[who]))
    return []


def _apply_classify(s, items, umsg, tdata, out, post_text) -> list[str]:
    """brief.classify：给已有的需求项定类别（画面 / 流程）。移出提示词的每一步都留记录；
    旧的或已经在草稿里生效过的硬要求，要用户这一轮的原话同意（confirm_quote），否则 HEX 先问用户。"""
    if not isinstance(items, list) or not items:
        return ['brief.classify：[{"aspect":"排除:…","domain":"workflow","kind":"memory","why":"…","confirm_quote":"用户这一轮同意移出的原话（可选）"}]']
    errs, ask = [], []
    for i, c in enumerate(items):
        p = f'brief.classify[{i}]'
        if not isinstance(c, dict) or not isinstance(c.get('aspect'), str):
            errs.append(f'{p}：对象，aspect 写现有需求项的名字（status 的 understood / classification 里能看到）')
            continue
        key = canon(c['aspect'])
        a = s['aspects'].get(key)
        if a is None:
            errs.append(f"{p}.aspect：没有「{c['aspect']}」这一项")
            continue
        dom, kind, why = c.get('domain'), c.get('kind'), c.get('why')
        if dom not in DOMAINS:
            errs.append(f'{p}.domain：visual 或 workflow')
            continue
        if dom == 'workflow' and kind not in WORKFLOW_KINDS:
            errs.append(f"{p}.kind：{'/'.join(WORKFLOW_KINDS)}")
            continue
        if not isinstance(why, str) or len(why.strip()) < 4:
            errs.append(f'{p}.why：一句理由（为什么它是画面内容 / 流程说明）')
            continue
        if domain_of(a) == dom and (dom == 'visual' or a.get('kind') == kind):
            continue   # 已经是这一类，不重复记录
        cq = c.get('confirm_quote')
        rec = {'aspect': key, 'to': dom, 'kind': kind if dom == 'workflow' else None, 'why': why.strip(), 'by': 'host',
               'before': copy.deepcopy(a), 'seq': umsg['seq'] if umsg else len(s['messages']), 'at': store.now()}
        if dom == 'workflow' and needs_user_confirm(s, a):
            if cq is not None:
                if not umsg or not isinstance(cq, str) or not quote_in(cq, umsg['text']):
                    errs.append(f'{p}.confirm_quote：必须是用户这一轮的原话（逐字），表示同意把这类说明移出提示词')
                    continue
                rec['confirmed_by'] = cq
            else:
                ask.append(rec)
                continue
        _do_reclassify(s, rec, tdata, out, post_text)
    if ask and not errs:
        s['pending_reclassify'] = ask
        out['pending_reclassify'] = [r['aspect'] for r in ask]
        post_text.append(render.reclassify_question([{**r, 'quote': r['before'].get('quote', ''),
                                                      'kind_label': WORKFLOW_KINDS[r['kind']]} for r in ask]))
    return errs


def _resolve_overlapping_candidates(s, brief, tdata, out, post_text) -> None:
    """a8（复测）：宿主在 brief.set 里已经把用户那整句话记成流程项（source=user、domain=workflow），
    而 HEX 从同一句话里自动抽出的“不要…”候选就是这句话的一部分时，跟着归到同一类，不用再单独 classify。
    只处理“新抽出、不需要用户同意”的候选；需要用户同意的照旧。每一条都留更正记录。"""
    items = brief.get('set') if isinstance(brief, dict) and isinstance(brief.get('set'), list) else []
    for it in items:
        if not (isinstance(it, dict) and it.get('source') == 'user' and it.get('domain') == 'workflow'
                and isinstance(it.get('quote'), str) and it.get('kind') in WORKFLOW_KINDS):
            continue
        whole = compact(it['quote'])
        for k, a in list(s['aspects'].items()):
            if a.get('origin') == 'auto' and a.get('domain') == 'unclassified' and not needs_user_confirm(s, a) \
                    and len(compact(a.get('quote', ''))) >= 4 and compact(a.get('quote', '')) in whole:
                _do_reclassify(s, {'aspect': k, 'to': 'workflow', 'kind': it['kind'], 'by': 'brief.set（同一句用户原话）',
                                   'why': f"宿主已把包含它的整句原话记成 {WORKFLOW_KINDS[it['kind']]}：「{it['quote']}」",
                                   'before': copy.deepcopy(a), 'seq': a.get('seq', 0), 'at': store.now()}, tdata, out, post_text)


def _do_reclassify(s, rec, tdata, out, post_text) -> None:
    a = s['aspects'][rec['aspect']]
    a['domain'] = rec['to']
    if rec['to'] == 'workflow':
        a['kind'] = rec['kind']
        a['hard'] = False   # 不再是画面硬要求；按类别在提示词之外执行或显示（旧值留在 before 里）
        rec['enforced_by'] = WORKFLOW_ENFORCED.get(rec['kind'], '显示在提示词之外（不复制进生图工具），并且不允许出现在提示词里')
        if rec['kind'] == 'memory' and not s.get('memory_scope'):
            s['memory_scope'] = {'session_only': True, 'quote': a.get('quote', ''), 'seq': a.get('seq', 0), 'at': store.now(),
                                 'source': 'user', 'interpreted_by': 'host', 'via': 'brief.classify'}
    else:
        a.pop('kind', None)
    rec['after'] = copy.deepcopy(a)
    s['reclassifications'].append(rec)
    out.setdefault('reclassified', []).append({'aspect': rec['aspect'], 'to': rec['to'], 'kind': rec.get('kind')})


def _attribution_ok(key: str, value, quote: str) -> bool:
    """source=user/picked 的值必须看得出来自那句原话：值的大部分字出现在引用里（模型名按别名认）。
    这只能发现“明显不对应”（如原话说白色、值写红色），不能证明理解正确。"""
    if key == '模型':
        a, b = models.resolve(str(value)), models.resolve(str(quote))
        return bool(a and b and a['id'] == b['id'])
    return coverage(str(value), quote) >= 0.5


def _apply_brief(s, brief, said) -> list[str]:
    errs, fmt = [], s.setdefault('_fmt_warns', [])
    if not isinstance(brief, dict):
        return ['brief：对象 {"set":[...], "unclear":[...]}']
    if not isinstance(brief.get('set', []), list):
        return ['brief.set：列表']
    shown = s['drafts'] and s['drafts'][-1].get('shown_seq') and not s['confirmed']
    for i, it in enumerate(brief.get('set') or []):
        p = f'brief.set[{i}]'
        if isinstance(it, dict) and 'value' not in it and it.get('source') in ('user', 'picked') and isinstance(it.get('quote'), str):
            it = {**it, 'value': it['quote']}   # 不写 value = 就按原话记（逐字）
        if not isinstance(it, dict) or not isinstance(it.get('aspect'), str) or not it['aspect'].strip() \
                or not isinstance(it.get('value'), (str, int, float)) or isinstance(it.get('value'), bool):
            errs.append(f'{p}：{{"aspect":"用途","value":"小红书封面","source":"user","quote":"小红书"}}（value 是字符串；source=user 时可以不写 value，按原话记）')
            continue
        meaning = it.get('meaning')
        if meaning is not None and (not isinstance(meaning, str) or not 2 <= len(meaning.strip()) <= 200):
            errs.append(f'{p}.meaning：你对这句话的理解（2–200 字，可选；会标成“宿主的理解，未核实”）')
            continue
        src, key = it.get('source'), canon(it['aspect'])
        quote = it.get('quote', '')
        if not isinstance(src, str) or src not in SOURCES_BRIEF:
            errs.append(f"{p}.source：{'/'.join(SOURCES_BRIEF)}（历史口味不进需求，只在草稿 decisions 里用）")
            continue
        if src in ('user', 'picked'):   # dev14：引用/来源的格式问题只提醒，HEX 自己改成核对得上的记法
            if (not isinstance(quote, str) or not quote_in(quote, said)) and _strict():   # 重放旧记录：照旧拒收
                errs.append(f'{p}.quote：source={src} 时必须引用用户原话片段（逐字）；你推断的写 source=hex 并给 why')
                continue
            if (bad_attr := isinstance(quote, str) and quote_in(quote, said) and not _attribution_ok(key, it['value'], quote)) and _strict():
                errs.append(f"{p}：value「{it['value']}」和原话「{quote}」对不上（HEX 只能核对字面，不能证明改写后的意思等价）。"
                            f"用户的原话就照原话写（或不写 value）；你的理解写在 meaning 里（会标成宿主的理解）；"
                            f"你补充的决定拆出来写 source=hex 并给 why；如果这句话是在说“只限这次/别记成长期口味”，用 memory_scope")
                continue
            if not isinstance(quote, str) or not quote_in(quote, said):
                fmt.append(f'{p}.quote：不是用户原话（逐字），已按宿主的判断记（source=hex）')
                why = it.get('why') if isinstance(it.get('why'), str) and len(it['why'].strip()) >= 4 else '宿主标成用户的话，但原话对不上'
                src, quote, it = 'hex', '', {**it, 'why': why}
            elif bad_attr:
                fmt.append(f"{p}：value「{it['value']}」和原话「{quote}」对不上，已按原话记；你的写法记成宿主的理解（meaning）")
                meaning = meaning if isinstance(meaning, str) and meaning.strip() else str(it['value'])[:200]
                it = {**it, 'value': quote}
        if src == 'hex':
            old = s['aspects'].get(key)
            if old and old['source'] in ('user', 'picked'):
                errs.append(f"{p}：「{key}」用户已经说过（原话：{old['quote']}），HEX 不能用自己的判断覆盖")
                continue
            if not isinstance(it.get('why'), str) or len(it['why'].strip()) < 4:
                errs.append(f'{p}.why：HEX 自己定的，要写一句依据（贴着用户的话或用途）')
                continue
            if len(compact(str(it['value']))) >= 6 and compact(str(it['value'])) in compact(said):
                # a7：用户原话里一字不差出现过的，是用户的话——dev14：直接改记成 source=user，只提醒
                if _strict():
                    errs.append(f"{p}：「{it['value']}」是用户原话里的内容，不是宿主的说明——写 source=user，quote 引那段原话"
                                f"（是流程/评审说法的话，再加 domain=workflow + kind，例如 kind=review）")
                    continue
                fmt.append(f"{p}：「{it['value']}」是用户原话里的内容，已改记成 source=user")
                src, quote = 'user', str(it['value'])
        if key == '媒介':
            if not s['video']:
                pass
            elif src not in ('user', 'picked') or not phrases.KEYFRAME_VALUE.search(str(it['value'])):
                errs.append(f'{p}：视频需求只能在用户亲口同意写“关键帧/静帧图片”后解除（source=user，value 写关键帧），HEX 不能自己定')
                continue
            else:
                srcm = next((m for m in reversed(s['messages']) if m['role'] == 'user' and quote_in(quote, m['text'])), None)
                if not srcm or srcm['seq'] <= (s['video_seq'] or 0) or not phrases.agrees_keyframe(srcm['text']):
                    errs.append(f'{p}：要引用用户在“只做图片”那句之后、同意写关键帧的原话')
                    continue
                s['video'] = False
        dom, kind = it.get('domain'), it.get('kind')
        if dom is not None or kind is not None:
            if dom not in DOMAINS:
                errs.append(f"{p}.domain：visual（画面内容，进提示词）或 workflow（流程/记忆/授权/来源说明，留在提示词外）")
                continue
            if dom == 'workflow' and kind not in WORKFLOW_KINDS:
                errs.append(f"{p}.kind：{'/'.join(WORKFLOW_KINDS)}")
                continue
            if dom == 'workflow' and it.get('hard'):
                errs.append(f'{p}：流程说明不是画面硬要求，不要写 hard（HEX 会按它的类别在提示词之外执行或显示）')
                continue
            old = s['aspects'].get(key)
            if old and domain_of(old) not in (None, dom):
                errs.append(f"{p}：「{key}」现在的类别是 {domain_of(old)}，要改类别请用 brief.classify（会留记录，必要时请用户确认）")
                continue
        last_user = _last(s, 'user')
        _set_aspect(s, key, it['value'], src, quote if isinstance(quote, str) else '', last_user['seq'] if last_user else 0,
                    hard=bool(it.get('hard')), why=it.get('why', '') if isinstance(it.get('why'), str) else '',
                    meaning=meaning.strip() if isinstance(meaning, str) else '', invalidate=dom != 'workflow')
        if dom is not None:
            s['aspects'][key].setdefault('origin', 'host')
            s['aspects'][key]['domain'] = dom
            if dom == 'workflow':
                s['aspects'][key]['kind'] = kind
        if shown and src in ('user', 'picked') and dom != 'workflow':
            _mark_stale(s, last_user['seq'] if last_user else 0, f'需求变了：{key}')
    if 'unclear' in brief:
        u = brief['unclear']
        if not isinstance(u, list) or not all(isinstance(x, str) for x in u):
            errs.append('brief.unclear：你判断还不清楚、会影响结果的点（字符串列表；清楚了就给空列表）')
        else:
            s['unclear'] = [x.strip() for x in u if x.strip()]
    return errs


def _apply_ask(s, qs, said, say) -> tuple[list[str], str]:
    errs, max_q = [], store.limit('max_questions', 3)
    if s['delegated']:
        return ['用户已经说了“你定/别问了”：不再追问，直接给方向或草稿，并把替他定的写清楚'], ''
    if s['ask_turns'] >= store.limit('max_ask_turns', 3):
        return [f"已经问了 {s['ask_turns']} 轮：剩下的不确定点用合理默认并在草稿里披露，别再问"], ''
    if not isinstance(qs, list) or not 1 <= len(qs) <= max_q:
        return [f'ask：1–{max_q} 个问题'], ''
    for i, q in enumerate(qs):
        p = f'ask[{i}]'
        if not isinstance(q, dict) or not isinstance(q.get('q'), str) or len(q['q'].strip()) < 4:
            errs.append(f'{p}.q：问题原文')
            continue
        key = canon(q.get('aspect') if isinstance(q.get('aspect'), str) else '')
        if not key:
            errs.append(f'{p}.aspect：这个问题想弄清哪一项（用于避免重复问）')
        old = s['aspects'].get(key)
        if old and old['source'] in ('user', 'picked') and not q.get('conflict'):
            errs.append(f"{p}：「{key}」用户已经说过（原话：{old['quote']}），不要再问；真有矛盾就写 \"conflict\": true 并在问题里点明矛盾")
        opts = q.get('options') or []
        if not isinstance(opts, list) or len(opts) > 5 or not all(isinstance(o, str) and o.strip() for o in opts):
            errs.append(f'{p}.options：0–5 个具体选项（字符串）')
        else:
            bad = [w for o in opts for w in empty_words(o) if not quote_in(w, said)]
            if bad:
                errs.append(f"{p}.options 含空词（{'、'.join(dict.fromkeys(bad))}）：写成看得见的差别")
        if asking.LEAN_IN_QUESTION.search(nfkc(q['q'])):
            # 展示出去用户就看到“我建议选 A”，像是已经替他选了——所以在展示前拦下，让宿主改用 recommend
            errs.append(f'{p}.q：问题句里不要夹带推荐（“我建议选…”），用户会以为你已经替他选了。问题句只问问题；'
                        '想推荐就写进这个问题的 recommend：{"pick": 选项序号(从1数), "why": "一句理由"}，HEX 会放在选项后面')
        rec = q.get('recommend')
        if rec is not None:   # a9-dev4：推荐单独放，渲染在选项后面，不混进问题句里
            if not (isinstance(rec, dict) and isinstance(rec.get('pick'), int) and not isinstance(rec.get('pick'), bool)
                    and isinstance(opts, list) and 1 <= rec['pick'] <= len(opts)
                    and isinstance(rec.get('why'), str) and len(rec['why'].strip()) >= 4):
                errs.append(f'{p}.recommend：{{"pick": 选项序号（从 1 数，不超过选项个数）, "why": "一句理由（≥4 字）"}}')
    if errs:
        return errs, ''
    s['ask_turns'] += 1
    return [], render.ask(qs, say)


DIR_FIELDS = ('name', 'picture', 'light', 'color', 'composition', 'fits')


def _apply_style_save(s, ss, out, post_text) -> list[str]:
    if not isinstance(ss, dict):
        return ['style_save：{"name":"风格卡名字","tags":["标签"],"when":"适合什么场合（可省略）"}——内容由 HEX 从已确认的草稿里取']
    if not s.get('confirmed'):
        return ['style_save：要等用户确认了一版提示词、拿到成品之后再提议存风格卡（先有用户认可的设计，才有值得存的做法）']
    if (s.get('memory_scope') or {}).get('session_only'):
        return ['style_save：用户说过这次的选择只限本次，不存风格卡']
    if s.get('pending_style'):
        return ['style_save：上一张风格卡还在等用户回答（要不要存），先等他回复']
    errs = styles.check_fields(ss.get('name'), ss.get('tags'), ss.get('when'))
    if errs:
        return errs
    d = s['drafts'][s['confirmed']['draft']]
    facets: dict[str, list] = {g: [] for g in styles.FACETS}
    for x in d['decisions']:
        gs = aesthetic_groups(x.get('aspect') or '')
        if len(gs) == 1:
            facets[next(iter(gs))].append(x['what'].strip())
    if not any(facets.values()):
        return ['style_save：这一版草稿里没有可以存的光、色、构图决定']
    adopted = [{'src': r['src'], 'title': r.get('title', ''), 'found_by': r['found_by'], 'takeaways': list(r.get('takeaways') or [])}
               for r in s['refs'] if r.get('status') == 'adopted']
    tags = ss['tags'] if isinstance(ss.get('tags'), list) else list(s['topic'])[:6]
    card = styles.build_card(s, ss, d, facets, adopted, tags, draft_id_of(s, s['confirmed']['draft']))
    bad = private_hits(json_dump(card)) or [h for h in [refs_mod.instruction_like(json_dump(card))] if h]
    if bad:
        return [f"style_save：内容里有隐私或像指令的内容（{'、'.join(bad)}）：风格卡只存画面做法，改掉再提议"]
    s['pending_style'] = card
    s['style_offered'] = True
    out['pending_style'] = {'id': card['id'], 'name': card['name']}
    post_text.append(render.style_question(card))
    return []


def _apply_directions(s, items, said, tdata, say, umsg=None) -> tuple[list[str], str]:
    errs = []
    refine = bool(s['picked']) and isinstance(items, list) and len(items) == 1
    if not isinstance(items, list) or not (refine or (1 if s['delegated'] else 2) <= len(items) <= 4):
        hint = '；用户已经选定方向时，只给 1 个 = 细化他选的那个' if s['picked'] else '；只给 1 个的情况：用户委托，或用户已经选定方向后的细化'
        return [f'directions：2–4 个可选方向{hint}'], ''
    seen_looks = [] if refine else [(compact(d['light']), compact(d['color'])) for b in s['direction_batches'] for d in b['items']]
    ref_ids = {r['id'] for r in s['refs']}
    valid = []
    for i, d in enumerate(items):
        p = f'directions[{i}]'
        if not isinstance(d, dict) or any(not isinstance(d.get(k), str) or len(d[k].strip()) < 2 for k in DIR_FIELDS):
            errs.append(f"{p}：每个方向都要有 {'、'.join(DIR_FIELDS)}（字符串）")
            continue
        valid.append(d)
        bad = [w for k in ('picture', 'light', 'color', 'composition') for w in empty_words(d[k]) if not quote_in(w, said)]
        if bad:
            errs.append(f"{p} 含空词（{'、'.join(dict.fromkeys(bad))}）：写成能看见的光、色、构图")
        grounded = _grounded(d['fits'], said) or any(r in d['fits'] for r in ref_ids) or \
            any(e['id'] in d['fits'] for e in tdata['entries'])
        if not grounded:
            errs.append(f'{p}.fits：说明为什么适合时，要引用用户的原话（逐字片段）、参考 id 或口味 id，不能只写“更有张力”')
        rl = d.get('refs', [])
        if not isinstance(rl, list) or any(not isinstance(r, str) or r not in ref_ids for r in rl):
            errs.append(f'{p}.refs：只能引用已记录的参考 id')
        if (compact(d['light']), compact(d['color'])) in seen_looks:
            errs.append(f'{p}：光和色与之前给过的方向完全一样，换一批要真的不同')
    for i in range(len(valid)):
        for j in range(i + 1, len(valid)):
            a, b = valid[i], valid[j]
            if dice(a['light'] + a['color'] + a['composition'], b['light'] + b['color'] + b['composition']) > 0.75:
                errs.append(f'directions 第 {i + 1} 和第 {j + 1} 个太像：方向之间要在光、色或构图上有看得见的差别')
    if errs:
        return errs, ''
    if refine:
        ref = {**items[0], 'seq': len(s['messages']) + 1, 'of': s['picked']['index'],
               'of_name': s['picked']['direction']['name'], 'status': 'proposed（未确认）'}
        s['picked'].setdefault('refinements', []).append(ref)
        return [], render.refinement(items[0], s['picked']['direction']['name'], say, {r['id']: r for r in s['refs']})
    s['direction_batches'].append({'seq': len(s['messages']) + 1, 'items': items})
    return [], render.directions(items, say, {r['id']: r for r in s['refs']})


def _grounded(text: str, said: str) -> bool:
    """fits 里是否引用了用户原话片段：「…」里的内容或任意 ≥3 字的连续片段。"""
    for m in re.finditer(r'「([^」]+)」|“([^”]+)”|"([^"]+)"', text):
        if quote_in(next(g for g in m.groups() if g), said):
            return True
    c, u = compact(text), compact(said)
    return any(c[i:i + 3] in u for i in range(max(len(c) - 2, 0)))


def _apply_pick(s, pick, umsg, last_hex, tdata) -> list[str]:
    if not isinstance(pick, dict) or not isinstance(pick.get('direction'), int) or isinstance(pick.get('direction'), bool):
        return ['pick：{"direction": 用户选的序号(从1开始), "quote": "用户原话片段", "adjust": "用户要改的地方(可选)"}']
    if s['picked'] and umsg and pick['direction'] == s['picked']['index'] \
            and s['picked'].get('batch_seq', s['direction_batches'][-1]['seq'] if s['direction_batches'] else None) \
            == (s['direction_batches'][-1]['seq'] if s['direction_batches'] else None):
        # a6（C4）：重复提交同一个已选方向 = 幂等，不再整轮回滚；只提醒一句
        s.setdefault('_turn_warnings', []).append(f"pick：方向 {pick['direction']} 已经选过了，这次的重复 pick 不再记录；细化请只用 directions（1 个）")
        return []
    if not s['direction_batches'] or not umsg or not last_hex or last_hex['kind'] != 'directions':
        hint = (f"；用户已经选了方向 {s['picked']['index']}，细化时不要再写 pick，只写 directions（1 个）" if s['picked']
                else '')
        return [f'pick：只能在给出方向之后、用户回复的这一轮记录{hint}']
    items = s['direction_batches'][-1]['items']
    if not 1 <= pick['direction'] <= len(items):
        return [f'pick.direction：1–{len(items)}']
    if not quote_in(str(pick.get('quote', '')), umsg['text'], min_len=1):
        return ['pick.quote：用户这一轮原话里表示选择的片段（逐字）']
    d = items[pick['direction'] - 1]
    s['picked'] = {'index': pick['direction'], 'direction': d, 'quote': pick['quote'], 'batch_seq': s['direction_batches'][-1]['seq'],
                   'adjust': pick.get('adjust', '') if isinstance(pick.get('adjust'), str) else ''}
    _set_aspect(s, '风格', d['name'], 'picked', pick['quote'], umsg['seq'])
    # a4：选方向只是“这次选了这个”，只记在本会话里，不写长期口味库。
    # 要变成长期口味，必须走 learn → HEX 问“以后都按这个来吗？” → 用户肯定。
    s['selections'].append({'seq': umsg['seq'], 'index': pick['direction'], 'name': d['name'], 'quote': pick['quote'],
                            'scope': 'session', 'at': store.now()})
    return []


AESTHETIC_WORDS = {'光': ('光', 'light', '照明', '明暗'), '色': ('色', 'colo', 'palette', '调'),
                   '构图': ('构图', '景别', '机位', '镜头', '留白', '位置', '视角', '透视', 'composition', 'framing', 'camera')}
AESTHETIC_HINT = {'光': '光从哪来、软硬、冷暖', '色': '主色/强调色/饱和度', '构图': '主体在哪、多大、从哪看、留白给什么'}


def aesthetic_groups(aspect: str) -> set[str]:
    low = (aspect or '').casefold()
    return {g for g, ws in AESTHETIC_WORDS.items() if any(w in low for w in ws)}


def _apply_draft(s, d, said, tdata, say) -> tuple[list[str], list[str], str]:
    errs, warns = [], []
    if not isinstance(d, dict):
        return ['draft：对象'], [], ''
    contracts.prepare_draft_composition(s)
    if s['video']:
        return ['现在是视频需求：只做图片。先把“只做图片”的话发给用户；用户同意写关键帧后，在 brief 里记 '
                '{"aspect":"媒介","value":"关键帧","source":"user","quote":"<用户同意的原话>"}'], [], ''
    it = _iteration_state(s)
    if it and it['stage'] in ('plan', 'wait') and not s['delegated']:
        sk = d.get('research_skip')
        later = ' '.join(m['text'] for m in s['messages'] if m['role'] == 'user' and m['seq'] > it['image_seq'])
        if not (isinstance(sk, dict) and isinstance(sk.get('quote'), str) and quote_in(sk['quote'], later)
                and phrases.is_global_delegate(sk['quote'])):
            return [('出过图、用户也说了看法：下一版之前先看图诊断、针对问题找参考，用 revision 把修改方案给用户看（见 next）。'
                     if it['stage'] == 'plan' else '修改方案已经发给用户：等他回复（同意或要调整）再出新稿。')
                    + '用户明说“别给方案了，你直接改”时，写 draft.research_skip {"quote":"他的原话"}'], [], ''
    body = d.get('prompt')
    if not isinstance(body, str) or len(body.strip()) < 12:
        errs.append('draft.prompt：提示词正文（字符串，至少 12 个字符）')
        body = ''
    elif phrases.VIDEO_PROMPT.search(body):
        errs.append('draft.prompt：写成了视频/运镜（时长、推拉镜头等）；HEX 只做单张图片的提示词')
    card = models.resolve(d.get('model', '')) if isinstance(d.get('model'), str) else None
    if (unknown_model := card is None):
        errs.append(f"draft.model：{'/'.join(k for k, c in models.cards().items() if c.get('listed') is not False)}（不知道用户用什么就写 generic）。"
                    f"用户说的是出图工具/平台（例如“某某自带的生图能力”）而不是具体模型时：model 写 generic，"
                    f"把用户原话写进 draft.backend {{\"name\":\"…\",\"quote\":\"用户原话\"}}；不要猜它底层是哪个模型")
        card, legacy_model_errors = models.resolve('generic'), list(errs)
    backend = d.get('backend')
    if backend is not None:
        if not isinstance(backend, dict) or not isinstance(backend.get('name'), str) or not backend['name'].strip() \
                or not isinstance(backend.get('quote'), str) or not quote_in(backend['quote'], said):
            errs.append('draft.backend：{"name":"用户说的出图方式","quote":"用户原话（逐字）"}——只记用户说的出图途径，HEX 不推断它底层是哪个模型')
            backend = None
        else:
            backend = {'name': backend['name'].strip(), 'quote': backend['quote'], 'verified_by_hex': False}
    notes = d.get('notes') or []
    if not isinstance(notes, list) or not all(isinstance(n, dict) and isinstance(n.get('text'), str) and n['text'].strip()
                                             and n.get('kind', 'other') in WORKFLOW_KINDS for n in notes):
        errs.append(f"draft.notes：[{{\"kind\":\"{'/'.join(WORKFLOW_KINDS)}\",\"text\":\"不属于画面、不能复制进生图工具的说明\"}}]")
        notes = []
    elif any(LEAK.search(n['text']) or PROMISE.search(n['text']) for n in notes):
        errs.append('draft.notes：不能有文件/路径/内部词，也不能承诺画面效果')
        notes = []
    elif me := _machine_err(s, 'draft.notes', *[n['text'] for n in notes]):
        errs.append(me)
        notes = []
    attachments = d.get('attachments') or []
    ref_ids = {r['id'] for r in s['refs']}
    if not isinstance(attachments, list) or not all(isinstance(x, dict) and x.get('ref') in ref_ids and isinstance(x.get('use'), str)
                                                   and len(x['use'].strip()) >= 2
                                                   and (x.get('limits') is None or isinstance(x['limits'], str)) for x in attachments):
        errs.append('draft.attachments：[{"ref":"已记录的参考 id","use":"这张参考图单独附上时用来核对/借鉴什么","limits":"（可选）这张图证明不了什么，例如侧视图核对不了轮距"}]（参考图是附件，不写进提示词）')
        attachments = []
    elif me := _machine_err(s, 'draft.attachments', *[x.get(k) or '' for x in attachments for k in ('use', 'limits')]):
        errs.append(me)
        attachments = []
    asp_model = s['aspects'].get('模型')
    if asp_model and asp_model['source'] in ('user', 'picked'):
        want = models.resolve(str(asp_model['value']))
        if want and want['id'] != card['id']:
            errs.append(f"draft.model：用户当前选的是 {want['label']}（原话：{asp_model['quote']}），不能换成 {card['label']}")
        model_line = f"{card['label']}（你指定的）"
    elif card['id'] == 'generic' and (s.get('model_note') or {}).get('weak'):
        # dev11 N1B4c：弱备注不说“不需要你再提供”，可见地请他核对
        model_line = f"你提到的「{s['model_note']['name']}」我当作画面参照；出图模型还没定，提示词先按通用写法——你用哪个模型告诉我，我按它的写法改"   # dev11 N3d：弱证据多半是风格参照，不说成“出图工具”
    elif card['id'] == 'generic' and s.get('model_note'):
        # a9-dev11（B4）：用户已经回答过模型题（原话记在模型备注里），不再请他报模型
        mn = s['model_note']
        names = '、'.join(models.resolve(x)['label'] for x in mn.get('mentioned') or [] if models.resolve(x))
        model_line = (f"提示词按通用写法；你说的「{mn['quote']}」我记下了" + (f"（提到了 {names}，没说这次用哪个）" if names else '')
                      + "，不需要你再提供；想按其中某一个的写法改，直接说")
    elif card['id'] == 'generic':
        model_line = '没有指定模型，提示词按通用写法；告诉我你用哪个模型，我可以按它的写法再改一版'
    elif _gen_route(s) and card['id'] == s['route'].get('model'):
        model_line = f"按 {card['label']} 的写法（直接用「{s['route']['label']}」出图）"
    else:
        why = d.get('model_why', '')
        if not isinstance(why, str) or len(why.strip()) < 6:
            errs.append('draft.model_why：推荐这个模型的一句理由（来自需求本身，如“要在画面里写中文标题”）')
            why = ''
        elif BAD_WHY.search(why):
            errs.append('draft.model_why：推荐只看需求，不能因为“本地有/方便/免费”')
        model_line = f"推荐 {card['label']}——{why.strip()}（{models.evidence_note(card)}；能力会随版本变化）"
    if backend and card['id'] == 'generic':
        # a6（C10）：出图途径已知时，不再请用户报模型；底层模型 HEX 不知道，也不编
        model_line = f"提示词按通用写法；出图途径是你说的「{backend['quote']}」，它底层用哪个模型 HEX 不知道，不需要你再提供"
    avoid = d.get('avoid') or []
    if not isinstance(avoid, list) or not all(isinstance(a, str) for a in avoid):
        errs.append('draft.avoid：字符串列表（用户明确不要的东西）')
        avoid = []
    ar = d.get('aspect_ratio')
    if ar is not None and (not isinstance(ar, str) or not RATIO.fullmatch(ar.strip())):
        errs.append('draft.aspect_ratio：形如 "3:4"')
        ar = None
    if body:
        if ew := [w for w in empty_words(body)]:
            errs.append(f"draft.prompt 正文有空词（{'、'.join(ew)}）：换成具体的光、色、构图、材质；用户说过的空词要“翻译”出来")
        e2, w2 = models.check_draft(card, body, avoid, d.get('prompt_lang') if isinstance(d.get('prompt_lang'), str) else None)
        errs += e2
        warns += w2
    lang = d.get('prompt_lang') if isinstance(d.get('prompt_lang'), str) else card['language']
    rendered = models.render(card, body, ar, avoid, lang) if body else {'prompt': ''}
    if body and s.get('harness') and (sz := size_note(s, ar)):
        rendered['settings'] = (rendered['settings'] + '；' if rendered.get('settings') else '') + sz
    final = ' '.join(v for v in rendered.values() if isinstance(v, str))   # 用户最终拿到的全部文字
    # 逐条来源
    decisions = d.get('decisions')
    taste_ids, ref_by_id = [], {r['id']: r for r in s['refs']}
    if not isinstance(decisions, list) or not decisions:
        errs.append('draft.decisions：逐条写画面里的关键决定和来源（用户说的 / 用户选的 / HEX 定的 / 历史口味 / 参考）')
        decisions = []
    good = []
    for i, x in enumerate(decisions):
        p = f'draft.decisions[{i}]'
        if not isinstance(x, dict) or not isinstance(x.get('what'), str) or not x['what'].strip() \
                or not isinstance(x.get('aspect', ''), str) or not isinstance(x.get('at', ''), str):
            errs.append(f'{p}：{{"aspect":"光","what":"左上方大柔光箱","source":"hex","why":"…","at":"(可选)最终提示词里的原文片段"}}')
            continue
        good.append(x)
        src, key = x.get('source'), canon(x.get('aspect') or '')
        cur = s['aspects'].get(key)
        if src not in SOURCES_DECISION:
            errs.append(f"{p}.source：{'/'.join(SOURCES_DECISION)}")
            continue
        if _strict() and src in ('user', 'picked', 'adopted') and not quote_in(str(x.get('quote', '')), said):
            errs.append(f'{p}.quote：source={src} 要引用用户原话（逐字片段；adopted 引用用户表示采用的那句话）；你补的写 source=hex')
        elif _strict() and src == 'hex' and len(compact(x['what'])) >= 4 and compact(x['what']) in compact(said):
            errs.append(f"{p}：「{x['what']}」用户原话里就有，不是 HEX 替用户定的——写 source=user（quote 引原话），"
                        f"或者是你提出、用户采用的，写 source=adopted（quote 引用户表示采用的话）")
        elif src in ('user', 'picked', 'adopted') and not quote_in(str(x.get('quote', '')), said):
            # dev14：引用对不上只提醒，按宿主的决定记（HEX_STRICT=1 重放旧记录时照旧拒收）
            warns.append(f'{p}.quote：不是用户原话（逐字），已按宿主的决定记（source=hex）')
            src = x['source'] = 'hex'
            x['why'] = x.get('why') if isinstance(x.get('why'), str) and len(x['why'].strip()) >= 4 else '宿主标成用户的话，但原话对不上'
        elif src == 'hex' and len(compact(x['what'])) >= 4 and compact(x['what']) in compact(said):
            # a6（C6）：用户原话里一字不差出现过的决定是用户的——dev14：直接改记成 source=user，只提醒
            warns.append(f"{p}：「{x['what']}」用户原话里就有，已改记成 source=user")
            src, x['source'], x['quote'] = 'user', 'user', x['what']
        if src == 'hex' and (not isinstance(x.get('why'), str) or len(x['why'].strip()) < 4):
            errs.append(f'{p}.why：HEX 替用户定的要写理由')
        elif src == 'history':
            e = taste.find(tdata, x.get('taste', '')) if isinstance(x.get('taste'), str) else None
            if not e or taste.effective_status(e) != 'active':
                errs.append(f'{p}.taste：引用一条有效的口味 id（start/next 里的 taste 提示）')
            elif not key:
                errs.append(f'{p}.aspect：用历史口味时要写它管哪一项，HEX 要核对当前需求有没有对这一项表态')
            else:
                taste_ids.append(e['id'])
        elif src == 'style':
            try:
                c = styles.find(styles.load(), x.get('style', '')) if isinstance(x.get('style'), str) else None
            except styles.Corrupt as ex:
                c, bad_lib = None, str(ex)
            if not c or c.get('status') != 'active':
                errs.append(f'{p}.style：引用一张有效的风格卡 id（start/next 里的 styles 提示；已撤回的不能用）')
            else:
                x['style_name'] = c['name']
                s.setdefault('styles_used', [])
                if c['id'] not in s['styles_used']:
                    s['styles_used'].append(c['id'])
        elif src == 'ref':
            r = ref_by_id.get(x.get('ref', '')) if isinstance(x.get('ref'), str) else None
            if not r or r.get('status') == 'rejected' or not r.get('takeaways'):
                errs.append(f'{p}.ref：引用一条已记录、有 takeaways、没被否掉的参考 id')
            else:
                r['status'] = 'adopted'
        # 用户这次已经表态的项：HEX 的判断、历史口味、参考都不能替代它（参考的权威低于用户本人）
        if src in ('hex', 'history', 'ref', 'style') and key and cur and cur['source'] in ('user', 'picked'):
            if _strict():
                errs.append(f"{p}：「{key}」这次用户已经说了（原话：{cur['quote']}），当前需求优先；"
                            f"{ {'hex': 'HEX 的判断', 'history': '历史口味', 'ref': '参考', 'style': '风格卡'}[src] }不能替代它，应写 source=user 并按用户的来")
            else:   # dev14：来源标错只提醒——这一项按用户说的记（source=user，引他的原话）；硬要求另有核对
                warns.append(f"{p}：「{key}」这次用户已经说了（原话：{cur['quote']}），已改记成 source=user；内容要按他说的来")
                x['source'], x['quote'] = 'user', cur['quote']
        if s.get('harness'): x.pop('landed', None)
        if body and not lands(x['what'], final, x.get('at')):
            x['landed'] = False
            _soft(errs, warns, f"{p}：「{x['what']}」在最终提示词里找不到——用 at 写出它在最终提示词里的原文片段（换了语言/写法时必需）")
    # 审美决定：光、色、构图各至少一条“只管这一件事”的具体决定，并且真的落进了提示词
    have = set()
    for i, x in enumerate(good):
        gs = aesthetic_groups(x.get('aspect') or '')
        if len(gs) > 1:
            _soft(errs, warns, f"draft.decisions[{i}]：「{x.get('aspect')}」一条同时管了{'、'.join(sorted(gs))}——每条决定只管一件事，分开写")
            continue
        w = compact(x['what'])
        if gs and (len(w) < 2 or any(compact(f) == w or w.startswith(compact(f)) for f in FILLER) or empty_words(x['what'])):
            _soft(errs, warns, f"draft.decisions[{i}]：「{x['what']}」不是具体的决定（要写看得见的做法，如“左上方大柔光箱、接触阴影”）")
            continue
        have |= gs
    for g in ('光', '色', '构图'):
        if g not in have:
            _soft(errs, warns, f'draft.decisions 缺少「{g}」的具体决定：{AESTHETIC_HINT[g]}（用户说的写 source=user，你定的写 why）')
    # 相关的历史口味/审美经验：要么用（source=history），要么写明这次为什么不用（taste_skip）
    skips = d.get('taste_skip') or []
    if not isinstance(skips, list) or not all(isinstance(x, dict) and isinstance(x.get('why'), str) and len(x['why'].strip()) >= 4
                                              and isinstance(x.get('taste'), str) for x in skips):
        errs.append('draft.taste_skip：[{"taste":"t-…","why":"这次不用的理由（如：用户这次说要很暗）"}]')
        skips = []
    relevant = taste.hints(s['brief'] + ' ' + ' '.join(s['topic']))
    used = set(taste_ids)
    skipped = {x.get('taste') for x in skips}
    for h in relevant['personal'] + relevant['craft']:
        if h['id'] not in used | skipped:
            label = '你的审美经验' if h['kind'] == 'craft' else '用户以前的口味'
            errs.append(f"{label}「{h['text']}」（{h['id']}）和本题相关：用它（decisions 里 source=history）或在 taste_skip 里写这次为什么不用")
    # 硬要求：按“用户最终拿到的文字”核对，不按中间字段核对
    landed = []
    for key, a in s['aspects'].items():
        if domain_of(a) == 'workflow':
            # 流程说明：必须留在提示词外面（否则会被复制进生图工具当成画面内容）
            v = compact(str(a['value']))
            if len(v) >= 4 and v in compact(final):
                errs.append(f"「{a['value']}」是流程说明（{WORKFLOW_KINDS.get(a.get('kind'), '流程')}），出现在了可复制的提示词里："
                            f"从 draft.prompt 删掉，需要告诉用户的放进 draft.notes")
            continue
        if not a['hard']:
            continue
        if compact(str(a['value'])) and compact(str(a['value'])) in compact(final):
            landed.append({'req': a['value'], 'at': str(a['value'])})
            continue
        via = next((x for x in good if x.get('source') in ('user', 'picked') and isinstance(x.get('at'), str) and x['at'].strip()
                    and compact(x['at']) in compact(final)
                    and (canon(x.get('aspect') or '') == key or quote_in(a['quote'], str(x.get('quote', '')))
                         or quote_in(str(x.get('quote', '')), a['quote']))), None)
        if via:
            landed.append({'req': a['value'], 'at': via['at']})
        else:
            tail = ''
            if domain_of(a) == 'unclassified' and (origin_of(a) == 'auto' or (origin_of(a) == 'legacy' and key.startswith('排除:'))):
                tail = (f"。这一项是 HEX 从用户原话里自动抽出的否定，{'旧版本留下、' if origin_of(a) == 'legacy' else ''}还没确认是不是画面内容："
                        f"如果它其实是流程/记忆/授权/参考用法/来源说明，用 brief.classify 把「{key}」归为 workflow"
                        f"{'（它已经在给用户看过的草稿里当画面要求生效过，要附上用户这一轮同意的原话 confirm_quote，否则 HEX 会先问用户）' if needs_user_confirm(s, a) else ''}；"
                        f"不要删掉它或伪造 at 片段")
            errs.append(f"硬要求「{a['value']}」（原话：{a['quote']}）没有出现在最终提示词里"
                        f"{'（这个模型不支持负面提示，要改写成正面描述写进正文）' if key.startswith('排除:') and card['negative'] == 'positive' else ''}；"
                        f"如果换了语言或写法，在对应的 source=user 决定里用 at 写出它在最终提示词里的原文片段{tail}")
    # 用户改过主意：按最新的来
    for ch in s['changes']:
        if compact(str(ch['from'])) and compact(str(ch['from'])) in compact(final) and compact(str(ch['to'])) not in compact(final):
            errs.append(f"「{ch['aspect']}」用户从「{ch['from']}」改成了「{ch['to']}」，草稿还在用旧的")
    ce, cw, meta = contracts.check_draft_contracts(s, d, final, good, card)
    errs += ce
    warns += cw
    if errs:
        return (legacy_model_errors if unknown_model and not s.get('harness') else errs), warns, ''
    fu_rows, fu_warns = research.fusion_report(s, good, final, lands)
    warns += fu_warns + refs_mod.residue_warnings(s['refs'], final) + engine_inspect.scoped_keep_warnings(s, final)
    if fu_rows:
        s['_fusion'] = fu_rows
    warns += [f'文字自检（不代表画面效果）：{n}' for n in critique.check(rendered['prompt'])]
    hits = sorted({m.group(0) for m in PROCESS_HINT.finditer(rendered['prompt'])})
    if hits:
        warns.append(f"提示词里有像流程/来源说明的字样（{'、'.join(hits)}；这是按字面的提醒，可能误报）：它们会被一起复制进生图工具；"
                     f"不是画面内容的话，移到 draft.notes 或 draft.attachments")
    if card['negative'] == 'positive' and avoid:
        warns.append(f"{card['label']} 不支持负面提示：avoid 不会写进提示词（硬要求已按正文核对）")
    user_empty = [w for w in empty_words(said)]
    if user_empty and not any(x.get('source') == 'hex' for x in good):
        warns.append(f"用户说过「{'、'.join(user_empty)}」：最好在 decisions 里写清它被落成了什么具体做法")
    taste_rows = {e['id']: {'last_quote': taste.said_quote(e)} for e in tdata['entries'] if e['id'] in taste_ids}
    skip_rows = [{'text': e['text'], 'quote': taste.said_quote(e), 'why': next(x['why'] for x in skips if x.get('taste') == e['id']),
                  'kind': e['kind']} for e in tdata['entries'] if e['id'] in skipped]
    # a6（C2）：上一张图的评价里“要改的”逐条对照新稿（按字面，找不到只提醒，不拒收）
    for t in s['open_targets']:
        if t['addressed_in'] is None:
            hit = lands(t['what'], final)
            t['addressed_in'] = {'draft_hash': _sha(json_dump(rendered) + card['id']), 'found_in_prompt': hit}
            if not hit:
                warns.append(f"评价里要改的「{t['what']}」（用户说：「{t['quote']}」）在新稿里找不到对应的原文——HEX 只核对字面；"
                             f"如果换了写法，在 decisions 里写清它落成了什么")
    s['drafts'].append({'model': card['id'], 'model_line': model_line, 'body': body, 'avoid': avoid, 'aspect_ratio': ar,
                        'decisions': good, 'rendered': rendered, 'taste_ids': taste_ids, 'taste_skip': skips,
                        'landed': landed, 'intent_seq': len(s['messages']),
                        'notes': notes, 'attachments': attachments, 'backend': backend, **meta,
                        'hash': _sha(json_dump(rendered) + card['id']), 'shown_seq': None, 'at': store.now()})
    s['drafts'][-1]['draft_id'] = f"d{len(s['drafts']) - 1}-{_draft_content_sha(s['drafts'][-1])[:12]}"
    s['_new_draft'] = s['drafts'][-1]['draft_id']
    contracts.reconcile_external_route(s, s['drafts'][-1])
    s['taste_used'] = list(dict.fromkeys(s['taste_used'] + taste_ids))
    text = render.draft(card, rendered, model_line, good, ref_by_id, taste_rows, say,
                        skipped=[r for r in skip_rows if r['kind'] != 'craft'], landed=landed,
                        outside=_outside(s, notes, attachments, backend, s['drafts'][-1]), merged=merged_on(), visual_note=meta.get('visual_note', ''))
    return [], warns, text


def _full_clause(s, a) -> str:
    """显示给用户时用完整的分句（旧版本只存了被截断的片段，例如“不要求一张照片把所有细节都拍”少了“全”）。"""
    q = a.get('quote') or str(a['value'])
    if a.get('clause'):
        return a['clause']
    for m in reversed(s['messages']):
        if m['role'] == 'user':
            t = nfkc(m['text'])
            i = t.find(nfkc(q))
            if i >= 0:
                j = i + len(nfkc(q))
                while j < len(t) and t[j] not in CLAUSE_STOP:   # a6（C7）：遇到引号就停，不把别的话拼进“你说的”
                    j += 1
                # a8：显示“你说的”时用用户原文（a7 及以前显示的是规范化后的文字，例如全角逗号变成了半角）；
                # 规范化改变了长度、无法逐字对位时才退回规范化文字
                return m['text'][i:j] if len(m['text']) == len(t) else t[i:j]
    return q


def _outside(s, notes, attachments, backend, d=None) -> dict:
    """不属于画面、不进可复制提示词的东西：用户的流程说明、宿主写的说明、参考附件用法、出图途径。"""
    refs = {r['id']: r for r in s['refs']}
    wf = []
    for a in s['aspects'].values():
        if domain_of(a) != 'workflow':
            continue
        if a.get('source') in ('user', 'picked') and a.get('quote'):
            # a6（C3）：只有用户原话才标“你说的”
            wf.append({'kind': WORKFLOW_KINDS.get(a.get('kind'), '流程说明'), 'quote': _full_clause(s, a), 'source': a['source'],
                       'seq': a.get('seq')})
        else:
            wf.append({'kind': WORKFLOW_KINDS.get(a.get('kind'), '流程说明'), 'text': str(a['value']), 'source': a.get('source') or 'hex',
                       'why': a.get('why', ''), 'seq': a.get('seq')})
    # a8：同一类里，一条“你说的”被另一条“你说的”整句包含（自动候选被同一句整句评审话一并归类）时，只显示整句，不重复
    said = [w for w in wf if 'quote' in w]
    wf = [w for w in wf if 'quote' not in w or not any(o is not w and o['kind'] == w['kind'] and len(compact(o['quote'])) > len(compact(w['quote']))
                                                         and compact(w['quote']) in compact(o['quote']) for o in said)]
    nts = [{'kind': WORKFLOW_KINDS.get(n.get('kind', 'other'), '说明'), 'text': n['text'].strip(), 'raw_kind': n.get('kind', 'other')}
           for n in notes]
    # a6（C11）：确认之后再展示（交付文字、交付文件、出图工单）时，给草稿阶段写下的说明标上“当时”的阶段，
    # 免得“本轮不生成 / 未确认”被当成现在的状态。原文不改。
    conf = s.get('confirmed')
    if d is not None and conf:
        later = '确认' + ('和出图请求' if (s.get('generation') or {}).get('hash') == d.get('hash') else '')
        shown = d.get('shown_seq')
        for w in wf:
            if w.get('kind') in (WORKFLOW_KINDS['generation'], WORKFLOW_KINDS['confirmation']) and (w.get('seq') or 0) < conf['seq']:
                w['stage'] = f'展示草稿之前说的；之后已被第 {conf["seq"]} 轮的{later}取代'
        for n in nts:
            n['stage'] = f'写于展示草稿时（第 {shown} 轮）' + (f'；之后已被第 {conf["seq"]} 轮的{later}取代'
                                                         if n['raw_kind'] in ('generation', 'confirmation') else '')
    for n in nts:
        n.pop('raw_kind')
    return {'workflow': wf,
            'notes': nts,
            'attachments': [{'ref': x['ref'], 'name': refs[x['ref']].get('title') or refs[x['ref']]['src'], 'use': x['use'].strip(),
                             **{k: refs[x['ref']][k] for k in ('role', 'not_take') if refs[x['ref']].get(k)},
                             **({'limits': x['limits'].strip()} if isinstance(x.get('limits'), str) and x['limits'].strip() else {})}
                            for x in attachments],
            'backend': backend, 'attachment_reminder': (d or {}).get('attachment_reminder', '')}


def json_dump(x) -> str:
    import json
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


# ---------------------------------------------------------------- 拆分模块重导出（dev21：保持外部符号与 monkeypatch 完全兼容）
from .engine_route import (  # noqa: E402, F401
    BLOCKED_HELP, BLOCK_LIMIT, NOT_SHOWN_LINE, PCT, PHOTO, QUOTE_RUN, ROUTE_DEFAULT_NOTE, ROUTE_SWITCH_LINE,
    TYPESET, UNAVAILABLE_PREVIEW_LINE, _apply_route, _backend_allowed, _blocked_count, _codex_only,
    _current_image_ticket, _default_backend, _default_route, _gen_route, _generation, _generation_disabled,
    _kill_switch, _pasted_quotes, _preview, _preview_consent, _preview_route_conflict, _set_route,
    _shown_image, _switch_for_named_model, merged_on, size_note,
)
from . import engine_inspect
from .engine_inspect import (  # noqa: E402, F401
    AUTO_REDO_LINE, GATE_BLOCKED, GATE_LOST, GATE_PASS, GATE_UNVERIFIED, INSPECT_PASS_LABEL,
    INSPECT_SHOW_LINE, INSPECT_STUCK_LINE, INSPECT_STUCK_NEXT, INSPECT_UNSURE_LINE, _apply_inspect,
    _apply_revision, _direct_image_rejection, _harvest, _image_feedback, _inspect_pass_line,
    _iteration_state, _last_image_seq, _write_delivery, assume_line, record_review_learning, scoped_keep_warnings,
)
from .engine_advice import (  # noqa: E402, F401
    CRITIQUE_STEPS, HOST_RULES, _advise, _ask_first, _cur_status, _guidance, _legacy_note,
    _loop_advice, _report, advise, handoff, legacy_session_report, status,
)
