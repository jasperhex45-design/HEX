"""MCP（Model Context Protocol）stdio 服务：让支持 MCP 的宿主把 HEX 当成原生工具调用，而不是靠宿主自己拼 shell 命令。

传输：标准输入/输出，每行一条 JSON-RPC 2.0 消息。只用标准库。
工具：hex_start / hex_turn / hex_status / hex_taste / hex_guide —— 与命令行完全同一套逻辑。
本服务不联网、不调用任何生成接口。
"""
from __future__ import annotations

import json
import sys

from . import __version__, cli, discovery, dissect, engine, export_prompt, hosts, styles, taste

import os
import traceback

SUPPORTED = ('2025-06-18', '2025-03-26', '2024-11-05')   # 新的在前
PROTOCOL = SUPPORTED[0]


def admin_enabled() -> bool:
    """口味库的改动（edit/forget/purge/restore）默认不开放给模型调用：只有运营方显式设置 HEX_MCP_ADMIN=1 才开放。
    用户在对话里要求撤回或纠正，走 hex_turn 的 forget / memory_scope（必须有用户这一轮的原话）。"""
    return os.environ.get('HEX_MCP_ADMIN') == '1'

_ANN_MUTATING = {'readOnlyHint': False, 'destructiveHint': False, 'idempotentHint': False, 'openWorldHint': False}
_ANN_READONLY = {'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': False}

TOOLS = [
    {'name': 'hex_start', 'description': '用户一提到 hex/HEX，或让你用 HEX 做任何图（头像、海报、产品图、壁纸、插画…），先调用它——'
                                         '不要自己直接出图或自己写提示词，出图也照 HEX 的 order 走。'
                                         '用用户第一句原话开一个 HEX 会话。caps 只写宿主真的具备的能力；generate 只能在这里声明，中途不能加。'
                                         '从另一个会话交接时带 handoff_from（只记出处，不继承确认）。'
                                         '宿主能出图就在 caps 里写 generate。route.default 只表示当前代选路线；先执行 ask_first，问清模型和关键决定，再按实际工单执行。'
                                         '返回 backends 只表示发现的途径，实际执行能力待核验。',
     'annotations': _ANN_MUTATING,
     'inputSchema': {'type': 'object', 'properties': {
         'brief': {'type': 'string', 'description': '用户原话，原样'},
         'caps': {'type': 'array', 'items': {'type': 'string', 'enum': ['search', 'open', 'see', 'generate']}},
         'host': {'type': 'string'},
         'ask_tool': {'description': '宿主自带的结构化提问工具（工具名字符串，或 {"name":"AskUserQuestion","max_questions":4,"min_options":2,"max_options":4,"header_max":12}）；声明后 HEX 直接产出原生选择卡参数，不依赖宿主名字匹配'},
         'handoff_from': {'type': 'object', 'properties': {'session': {'type': 'string'}, 'draft_id': {'type': 'string'}, 'draft_hash': {'type': 'string'}}}},
         'required': ['brief']}},
    {'name': 'hex_turn', 'description': '一轮：user=用户这一轮原话；其余是宿主的判断（intent/brief/refs/ask/directions/pick/draft/revision/route/learn/forget/memory_scope/caps_update/retry_drop/outcome/inspect/review/say/topic）。'
                                        '返回 user_text（原样发给用户）和 order（下一张工单：只做它说的那一件事）。字段说明见 hex_guide。',
     'annotations': _ANN_MUTATING,
     'inputSchema': {'type': 'object', 'properties': {
         'payload': {'type': 'object', 'description': 'turn 的 JSON 对象'},
         'session': {'type': 'string'}}, 'required': ['payload']}},
    {'name': 'hex_status', 'description': '当前会话的理解、下一步建议、相关口味。图像关卡工单可能准备本机派生拼图。legacy_report=true 时只读列出旧版本留下、'
                                          '没有类别记录的硬要求（更正要经用户确认，用 hex_turn 的 brief.classify）。',
     'annotations': _ANN_READONLY,
     'inputSchema': {'type': 'object', 'properties': {'session': {'type': 'string'}, 'legacy_report': {'type': 'boolean'},
                                                     'handoff': {'type': 'boolean'}}}},
    {'name': 'hex_taste', 'description': '口味库：list（只读）。edit / forget / purge / restore 是管理操作，默认关闭（需运营方设置 HEX_MCP_ADMIN=1）；'
                                         '用户在对话里要撤回，请用 hex_turn 的 forget。',
     'annotations': _ANN_READONLY,
     'inputSchema': {'type': 'object', 'properties': {
         'action': {'type': 'string', 'enum': ['list', 'forget', 'purge', 'edit', 'restore']},
         'id': {'type': 'string'}, 'text': {'type': 'string'},
         'tags': {'type': 'array', 'items': {'type': 'string'}}, 'all': {'type': 'boolean'}}, 'required': ['action']}},
    {'name': 'hex_style', 'description': '风格库、审美包与主动探索灵感池：list / show / aesthetic_show / library_scan / library_audit / library_board / export_prompt / discover_inbox / discover_suggest（只读），'
                                         '以及 discover_add / discover_trial / discover_dismiss（读写独立灵感草稿箱，不改写用户口味库）。风格卡由用户在对话里同意后才会存（hex_turn 的 style_save）；'
                                         'forget / purge / aesthetic_set / aesthetic_reset 是管理操作，默认关闭（需运营方设置 HEX_MCP_ADMIN=1），用户可在本机用 hexagent style/aesthetic 命令。',
     'annotations': _ANN_MUTATING,
     'inputSchema': {'type': 'object', 'properties': {
         'action': {'type': 'string', 'enum': ['list', 'show', 'forget', 'purge', 'aesthetic_show', 'library_scan', 'library_audit', 'library_board', 'export_prompt', 'aesthetic_set', 'aesthetic_reset', 'discover_inbox', 'discover_suggest', 'discover_add', 'discover_trial', 'discover_dismiss']},
         'id': {'type': 'string'}, 'all': {'type': 'boolean'},
         'patch': {'type': 'object'}, 'replace': {'type': 'boolean'},
         'category': {'type': 'string'}, 'query': {'type': 'string'}, 'host': {'type': 'string'}},
         'required': ['action']}},
    {'name': 'hex_guide', 'description': '宿主执行说明（短）。full=true 返回完整字段说明和审美方法。',
     'annotations': _ANN_READONLY,
     'inputSchema': {'type': 'object', 'properties': {'full': {'type': 'boolean'}}}},
]


ARG_TYPES = {
    'hex_start': {'brief': str, 'caps': list, 'host': str, 'ask_tool': (str, dict), 'handoff_from': dict},
    'hex_turn': {'payload': dict, 'session': str},
    'hex_status': {'session': str, 'legacy_report': bool, 'handoff': bool},
    'hex_taste': {'action': str, 'id': str, 'text': str, 'tags': list, 'all': bool},
    'hex_style': {'action': str, 'id': str, 'all': bool, 'patch': dict, 'replace': bool, 'category': str, 'query': str, 'host': str},
    'hex_guide': {'full': bool},
}
REQUIRED = {'hex_start': ('brief',), 'hex_turn': ('payload',), 'hex_taste': ('action',), 'hex_style': ('action',)}


def _check_args(name: str, args) -> list[str]:
    if name not in ARG_TYPES:
        return [f'没有工具 {name}']
    if not isinstance(args, dict):
        return ['arguments 必须是对象']
    errs = [f'缺少参数 {k}' for k in REQUIRED.get(name, ()) if k not in args]
    for k, v in args.items():
        t = ARG_TYPES[name].get(k)
        if t is None:
            errs.append(f'未知参数 {k}')
        elif not isinstance(v, t) or (t is not bool and isinstance(v, bool)):
            tname = ' / '.join(x.__name__ for x in t) if isinstance(t, tuple) else t.__name__
            errs.append(f'参数 {k} 应为 {tname}')
    for k in ('caps', 'tags'):
        if isinstance(args.get(k), list) and not all(isinstance(x, str) for x in args[k]):
            errs.append(f'参数 {k} 应为字符串列表')
    return errs


def call(name, args) -> dict:
    """所有异常都变成结构化错误，服务本身不退出。"""
    if not isinstance(name, str):
        return {'ok': False, 'errors': ['name 必须是字符串']}
    if (bad := _check_args(name, args)):
        return {'ok': False, 'errors': bad}
    try:
        if name == 'hex_start':
            return engine.start(args['brief'], args.get('caps') or [], args.get('host', ''), args.get('handoff_from'), args.get('ask_tool'))
        if name == 'hex_turn':
            return engine.turn(args['payload'], args.get('session'))
        if name == 'hex_status':
            if args.get('handoff'):
                return engine.handoff(args.get('session'))
            if args.get('legacy_report'):
                return engine.legacy_session_report(args.get('session'))
            return engine.status(args.get('session'))
        if name == 'hex_style':
            act = args['action']
            if act == 'list':
                return {'ok': True, 'cards': styles.listing(bool(args.get('all')))}
            if act == 'show':
                c = styles.find(styles.load(), args.get('id', ''))
                return {'ok': True, 'card': c} if c else {'ok': False, 'errors': [f"没有风格卡 {args.get('id', '')}"]}
            if act == 'aesthetic_show':
                return {'ok': True, **dissect.load_aesthetic()}
            if act == 'library_scan':
                return {'ok': True, 'items': dissect.scan_library(args.get('category', ''), args.get('query', ''))}
            if act == 'library_audit':
                return dissect.audit_library()
            if act == 'library_board':
                return dissect.library_board(args.get('category', ''), args.get('query', ''))
            if act == 'export_prompt':
                h = args.get('host', 'doubao')
                c = args.get('category', '')
                txt = export_prompt.render_chat_prompt(host=h, category=c)
                return {'ok': True, 'host': h, 'category': c or 'all', 'chars': len(txt), 'prompt': txt}
            if act == 'discover_inbox':
                return discovery.inbox(bool(args.get('all')))
            if act == 'discover_suggest':
                return {'ok': True, **discovery.exploration_brief(args.get('query', ''), args.get('category', ''), args.get('query', ''))}
            if act == 'discover_add':
                return discovery.add_card(args.get('patch'))
            if act == 'discover_trial':
                if not args.get('id'):
                    return {'ok': False, 'errors': ['discover_trial 需要 id']}
                p = args.get('patch') if isinstance(args.get('patch'), dict) else {}
                won = p.get('won', False)
                if not isinstance(won, bool):
                    return {'ok': False, 'errors': ['discover_trial 的 patch.won 必须是布尔值 true 或 false']}
                return discovery.record_trial(args['id'], won, str(p.get('note', '')))
            if act == 'discover_dismiss':
                if not args.get('id'):
                    return {'ok': False, 'errors': ['discover_dismiss 需要 id']}
                p = args.get('patch') if isinstance(args.get('patch'), dict) else {}
                return discovery.dismiss(args['id'], str(p.get('reason', '')))
            if act not in ('forget', 'purge', 'aesthetic_set', 'aesthetic_reset'):
                return {'ok': False, 'errors': [f'不认识的 action：{act}']}
            if not admin_enabled():
                return {'ok': False, 'errors': ['风格库与审美包的修改/删除不开放给模型直接调用。用户想改：请他在本机用 hexagent style 或 hexagent aesthetic 命令，'
                                                '或由运营方设置 HEX_MCP_ADMIN=1']}
            if act == 'aesthetic_set':
                return dissect.save_user_aesthetic(args.get('patch'), bool(args.get('replace')))
            if act == 'aesthetic_reset':
                return dissect.reset_user_aesthetic()
            if not args.get('id'):
                return {'ok': False, 'errors': [f'{act} 需要 id']}
            return styles.forget(args['id']) if act == 'forget' else styles.purge(args['id'])
        if name == 'hex_taste':
            act = args['action']
            if act == 'list':
                return {'ok': True, 'entries': taste.listing(bool(args.get('all')))}
            if act not in ('forget', 'purge', 'edit', 'restore'):
                return {'ok': False, 'errors': [f'不认识的 action：{act}']}
            if not admin_enabled():
                return {'ok': False, 'errors': ['口味库的修改不开放给模型直接调用。用户在对话里要撤回：用 hex_turn 的 forget（附用户这一轮的原话）；'
                                                '其他管理操作请用户在本机用 hexagent taste 命令，或由运营方设置 HEX_MCP_ADMIN=1']}
            if not args.get('id'):
                return {'ok': False, 'errors': [f'{act} 需要 id']}
            out = {'forget': lambda: taste.forget(args['id'], args.get('text', '')), 'purge': lambda: taste.purge(args['id']),
                   'restore': lambda: taste.restore(args['id']),
                   'edit': lambda: taste.edit(args['id'], args.get('text'), args.get('tags'))}[act]()
            return out if out.get('ok') else {'ok': False, 'errors': [out.get('error', '失败')]}
        return {'ok': True, 'guide': cli.guide_text(bool(args.get('full')))}
    except engine.Reject as e:
        return engine.reject_body(e)
    except taste.Corrupt as e:
        return {'ok': False, 'errors': [str(e)]}
    except Exception as e:  # noqa: BLE001 —— 兜底：报告内部错误，但服务继续
        return {'ok': False, 'errors': [f'HEX 内部错误（{type(e).__name__}）：{e}'], 'internal': True,
                'trace': traceback.format_exc(limit=3)[-800:]}


# ---------------------------------------------------------------- a9-dev5：选择卡（MCP elicitation）
# 按钮是宿主界面画的，HEX 画不出来。MCP 有一条标准通道：服务端发 elicitation/create，宿主弹出表单/选择框，用户点选后把结果回给服务端。
# 这条通道由 HEX 的服务发起，不靠模型自觉——“不爱问”的宿主模型也会弹出真按钮。
# 只在宿主于 initialize 里声明了 elicitation 才用；宿主拒绝/取消/不支持/没回答，一律退回文字提问（user_text 照常发给用户）。
_CLIENT: dict = {'elicitation': False, 'name': ''}


def client_supports_elicitation(caps) -> bool:
    """规范里 elicitation 为 {} 就是表单模式；只声明了 url 模式的不算。HEX_MCP_ELICIT=0 可以关掉。"""
    if os.environ.get('HEX_MCP_ELICIT') == '0' or not isinstance(caps, dict) or 'elicitation' not in caps:
        return False
    e = caps['elicitation']
    return not isinstance(e, dict) or not e or 'form' in e


def build_form(qs, say: str = ''):
    """把一轮 ask 变成 elicitation 的表单：每个有 ≥2 个选项的问题是一个单选字段（选项文字就是显示和取值）；
    没有选项的自由回答题，和“都不合适”的出口，合并进最后一栏「用自己的话说」。不预选任何项——推荐只写在说明里，选择权在用户。
    返回 (请求参数, {字段: (问题, aspect, 选项)})；没有一个问题适合做选择时返回 None。"""
    props, fields, free = {}, {}, []
    for i, q in enumerate(qs if isinstance(qs, list) else [], 1):
        if not isinstance(q, dict) or not isinstance(q.get('q'), str):
            continue
        title = q['q'].strip()[:200]
        opts = [o.strip() for o in (q.get('options') or []) if isinstance(o, str) and o.strip()][:5]
        if len(opts) < 2:
            free.append(title)
            continue
        f = {'type': 'string', 'title': title, 'enum': opts}
        rec = q.get('recommend')
        if isinstance(rec, dict) and isinstance(rec.get('pick'), int) and not isinstance(rec.get('pick'), bool) and 1 <= rec['pick'] <= len(opts):
            f['description'] = f"我倾向「{opts[rec['pick'] - 1]}」：{str(rec.get('why', '')).strip()}（你也可以选别的）"
        props[f'choice{i}'] = f   # 字段名 choice1.. < z_other：不管宿主按字母序还是按给出的顺序排，选项都在自由输入框前面
        fields[f'choice{i}'] = (title, str(q.get('aspect') or ''), opts)
    if not fields:
        return None
    props['z_other'] = {'type': 'string', 'title': '都不合适？用自己的话说', 'maxLength': 500}
    if free:
        props['z_other']['description'] = '还想请你说说：' + '；'.join(free)
    message = (say or '').strip() or '先选一下方向（也可以不选，直接在最后一栏用自己的话说）'
    return {'message': message[:500], 'requestedSchema': {'type': 'object', 'properties': props}}, fields


def _note_fallback(out: dict, status: str) -> None:
    """选择卡没拿到回答：ask_result 仍是这个宿主原来的下一条通道（原生点选工具或文字），只补一句选择卡的结果。"""
    if isinstance(out.get('ask_result'), dict):
        out['ask_result']['elicitation'] = status


FALLBACK = '没有拿到选择卡的回答：照常把 user_text 原样发给用户，等他回复（回字母或用自己的话说都行）。'


def elicit(out: dict, qs, say: str, chan) -> None:
    """对一次成功的 ask 发起选择卡，把结果写进 out['elicitation']。任何失败都只是退回文字，不影响 HEX 的会话状态。"""
    built = build_form(qs, say)
    if built is None:
        return
    form, fields = built
    try:
        reply = chan.request('elicitation/create', form)
    except Exception:  # noqa: BLE001 —— 选择卡是锦上添花：通道出问题就退回文字
        reply = None
    if not isinstance(reply, dict) or 'result' not in reply:
        out['elicitation'] = {'status': 'unavailable', 'instruction': FALLBACK}
        _note_fallback(out, 'unavailable')
        return
    res = reply['result'] if isinstance(reply['result'], dict) else {}
    content = res.get('content') if isinstance(res.get('content'), dict) else {}
    answers = [{'q': t, 'aspect': a, 'answer': content[k]} for k, (t, a, opts) in fields.items()
               if isinstance(content.get(k), str) and content[k] in opts]
    note = content.get('z_other').strip() if isinstance(content.get('z_other'), str) else ''
    if res.get('action') == 'accept' and (answers or note):
        reply_text = '；'.join([a['answer'] for a in answers] + ([note] if note else []))
        out['elicitation'] = {'status': 'answered', 'answers': answers, 'note': note, 'user_reply': reply_text,
                              'instruction': '用户已经在选择卡里回答了：不要再把 user_text 发一遍；把 user_reply 逐字放进下一次 hex_turn 的 user，再按他的回答继续。'}
        out['ask_result'] = {'channel': 'elicitation', 'status': 'answered', 'user_reply': reply_text,
                             'do': '用户已在选择卡里点选了：不要再发 user_text，也不要再问一遍。', 'then': hosts.THEN}
        # a9-dev11（B2）：合同是“有 user_text 就原样发”——卡已经答完还留着它，就会把问题和选项再发一遍。挪走，只留作记录。
        if 'user_text' in out:
            out['elicitation']['not_sent_text'] = out.pop('user_text')
    else:
        status = res.get('action') if res.get('action') in ('decline', 'cancel') else 'empty'
        out['elicitation'] = {'status': status, 'instruction': FALLBACK}
        _note_fallback(out, status)


class Channel:
    """在处理一次工具调用的过程中，向客户端发请求并等它的回复（stdio 上同一条流）。"""

    def __init__(self, lines, out):
        self.lines, self.out, self.n = lines, out, 0

    def _write(self, msg: dict) -> None:
        self.out.write(json.dumps(msg, ensure_ascii=False) + '\n')
        self.out.flush()

    def request(self, method: str, params: dict):
        self.n += 1
        rid = f'hex-el-{self.n}'
        self._write({'jsonrpc': '2.0', 'id': rid, 'method': method, 'params': params})
        for line in self.lines:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if isinstance(msg, dict) and msg.get('id') == rid and 'method' not in msg and ('result' in msg or 'error' in msg):
                return msg
            try:   # 等待期间来的别的消息（ping、取消通知…）：照常处理，但不允许再嵌套发选择卡
                other = handle(msg)
            except Exception:  # noqa: BLE001
                other = None
            if other is not None:
                self._write(other)
        return None   # 流结束了


def handle(msg, chan=None) -> dict | None:
    if not isinstance(msg, dict) or msg.get('jsonrpc') != '2.0' or not isinstance(msg.get('method'), str):
        mid = msg.get('id') if isinstance(msg, dict) and isinstance(msg.get('id'), (str, int)) else None
        return {'jsonrpc': '2.0', 'id': mid, 'error': {'code': -32600, 'message': 'Invalid Request'}}
    mid, method, params = msg.get('id'), msg['method'], msg.get('params', {})
    if mid is not None and (not isinstance(mid, (str, int)) or isinstance(mid, bool)):
        return {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32600, 'message': 'Invalid Request: id'}}
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return None if mid is None else {'jsonrpc': '2.0', 'id': mid, 'error': {'code': -32602, 'message': 'Invalid params: must be an object'}}
    if mid is None:  # 通知（如 notifications/initialized）：不回复
        return None
    if method == 'initialize':
        _CLIENT['elicitation'] = client_supports_elicitation(params.get('capabilities'))
        ci = params.get('clientInfo')
        _CLIENT['name'] = ci.get('name', '').strip()[:80] if isinstance(ci, dict) and isinstance(ci.get('name'), str) else ''
        want = params.get('protocolVersion')
        result = {'protocolVersion': want if want in SUPPORTED else PROTOCOL,   # 不认识的版本：回我们支持的最新版，由客户端决定是否继续
                  'capabilities': {'tools': {'listChanged': False}},
                  'serverInfo': {'name': 'hexagent', 'version': __version__},
                  'instructions': 'HEX 是调度，你是执行者。用户提到 hex/HEX 或让你用它做图时，第一步就调用 hex_start（不要先自己出图、也不要绕过它）。'
                                  'hex_start 的 caps 照实写：能联网搜索/打开网页就带 search、open，能看图带 see，能出图带 generate（少写 search 会跳过找参考）；'
                                  '如果你自己带有可点击选择卡工具（如 AskUserQuestion / request_user_input），在 hex_start 里带上 ask_tool（工具名字符串或参数对象）。'
                                  '提问阶段优先用选择卡弹出（ask_pack.arguments 或 ask_pack.native_candidate.arguments），不要直接发纯文字 A/B/C 列表；只有没有选择卡工具或调用失败时才发 user_text。'
                                  '本地模型（ComfyUI 等）一次只跑一个会话，别并行排队。'
                                  '对用户说话不要提 SKILL.md、skill 路径、HEX 的内部规则名（方案卡确认规则、通用卡校验）；方案和参考直接放在聊天里。'
                                  '先调用 hex_guide 读一次说明。每次返回：有 user_text 就原样发给用户；'
                                  '然后看 order——order.wait=true 就停下等用户，否则立刻照 order.goal 做，按 order.submit 交回 hex_turn。'
                                  '用户每说一句话，下一次 hex_turn 的 user 逐字粘贴原话。'
                                  '如果返回里有 elicitation.status=answered：用户已经在宿主的选择卡里回答了，不要再发 user_text，'
                                  '把 elicitation.user_reply 逐字放进下一次 hex_turn 的 user。'}
    elif method == 'ping':
        result = {}
    elif method == 'tools/list':
        result = {'tools': TOOLS}
    elif method == 'tools/call':
        name, args = params.get('name'), params.get('arguments', {})
        host_source = ''
        if name == 'hex_start' and isinstance(args, dict) and not str(args.get('host') or '').strip() and _CLIENT['name']:
            args = {**args, 'host': _CLIENT['name']}   # 模型没写宿主：用 MCP 连接时客户端自己报的名字，不靠模型猜
            host_source = 'mcp_client'
        out = call(name, {} if args is None else args)
        if isinstance(out, dict):
            out.setdefault('version', __version__)   # a8：同 CLI，每个输出都带版本
        cli._record(['mcp', str(name)], args, out)   # 先记录：选择卡的结果是这次连接才有的，不进可重放的记录
        hosts.backend_hints(out)   # box-opt：工单上的可选出图开关建议（未验证），只在 MCP 接入层加
        if name == 'hex_start' and isinstance(out, dict) and out.get('ok') and isinstance(args, dict):
            _, ask_err = hosts.normalize_ask_tool(args.get('ask_tool'))
            out['setup'] = hosts.setup(args.get('host', '') or '', _CLIENT['elicitation'], host_source, args.get('ask_tool'), ask_err)   # 开工前配置好：宿主、通道顺序
        if (chan is not None and name == 'hex_turn' and _CLIENT['elicitation'] and isinstance(out, dict) and out.get('ok')
                and out.get('ask_pack') and isinstance(args, dict) and isinstance(args.get('payload'), dict) and args['payload'].get('ask')):
            elicit(out, args['payload']['ask'], args['payload'].get('say', '') if isinstance(args['payload'].get('say', ''), str) else '', chan)
        result = {'content': [{'type': 'text', 'text': json.dumps(out, ensure_ascii=False)}],
                  'structuredContent': out, 'isError': not out.get('ok', False)}
    else:
        return {'jsonrpc': '2.0', 'id': mid, 'error': {'code': -32601, 'message': f'Method not found: {method}'}}
    return {'jsonrpc': '2.0', 'id': mid, 'result': result}


def serve(stdin=None, stdout=None) -> int:
    lines = iter(stdin or sys.stdin)
    out = stdout or sys.stdout
    chan = Channel(lines, out)
    _CLIENT['elicitation'], _CLIENT['name'] = False, ''
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            reply = {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Parse error'}}
        else:
            try:
                reply = handle(msg, chan)
            except Exception as e:  # noqa: BLE001 —— 协议层兜底，服务不退出
                mid = msg.get('id') if isinstance(msg, dict) and isinstance(msg.get('id'), (str, int)) else None
                reply = {'jsonrpc': '2.0', 'id': mid, 'error': {'code': -32603, 'message': f'Internal error: {type(e).__name__}'}}
        if reply is not None:
            out.write(json.dumps(reply, ensure_ascii=False) + '\n')
            out.flush()
    return 0


def main() -> int:
    if hasattr(sys.stdin, 'reconfigure'):
        sys.stdin.reconfigure(encoding='utf-8')
        sys.stdout.reconfigure(encoding='utf-8')
    return serve()
