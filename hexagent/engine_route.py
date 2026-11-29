"""出图路线、授权、样图工单与尺寸门控（从 engine.py 拆分 · dev21）。"""
from __future__ import annotations

import copy
import os
import re

from . import aesthetic, backends, craft, harness, models, phrases, refs as refs_mod, store, uses
from .text import compact, nfkc, quote_in


def _eng():
    from . import engine
    return engine


BLOCK_LIMIT = 2   # 同一版提示词被审核拦截这么多次之后，原样重试不会有不同结果

BLOCKED_HELP = [
    '不要原样重试：同一段提示词被拦，再发一遍结果多半一样。服务一般不说具体原因，不要断言是哪个词触发的，如实告诉用户“被拦了、原因没说”。',
    '常见诱因（只是可能）：点名的版权角色或真人、贴身服装 + 身体部位描写、未成年感的人物 + 任何身体描写、暴力血腥、品牌商标。',
    '改写的办法：①不点名角色，改写成“原创角色”，只保留可识别的设计语言（发色、服装配色、道具）；②去掉身体部位、贴身、曲线这类词，'
    '改成景别和姿态（“中景，侧身回望”）；③把画面重心从人物移到环境/光/构图；④换一条出图途径（next.alternatives）。',
    '改写后的提示词是新的一版草稿：先用 revision 告诉用户你改了什么、为什么（会影响多像原角色），用户同意再出。',
]

NOT_SHOWN_LINE = '这一版的样图还没给你看过（还在出图、在重做，或者没过和参考的对比），等你看过图再确认。想改走提示词路线，可以说「只要提示词」。'
UNAVAILABLE_PREVIEW_LINE = '这次没有可确认的样图。你可以改选「只要提示词」，看过提示词后再确认。'

ROUTE_DEFAULT_NOTE = ('route.default 表示当前代选路线。开场按 ask_first 问清模型和关键决定，复用已有答案，随后按实际 order 执行。'
                      '用户点名其他模型或只要提示词时，沿用他的选择。')
ROUTE_SWITCH_LINE = '（想用别的出图工具就告诉我，我改成按那个工具的写法给你提示词。）'

PCT = re.compile(r'\d{1,3}(?:\.\d+)?\s*[%％]|百分之')
QUOTE_RUN = 8
PHOTO = re.compile(r'真实|写实|照片|摄影|胶片|实拍|真人|电影感|人像|肖像|写真|photo|film', re.I)
TYPESET = re.compile(r'海报|标题|文字|字体|排版|放字|logo|poster|typograph', re.I)


def _kill_switch() -> bool:
    return os.environ.get('HEX_NO_GEN', '').strip().lower() in ('1', 'true', 'yes', 'on')


def _generation_disabled(s: dict) -> str | None:
    if _kill_switch():
        return 'HEX_NO_GEN'
    if 'generate' not in s['caps'] or os.environ.get('HEX_ALLOW_GEN') != '1':
        return 'not_enabled'
    return None


def _generation(s, n: int, quote: str, seq: int) -> dict:
    """出图只发“工单”给宿主执行；HEX 自己不调用任何生成接口。
    条件：确认之后另一条用户消息里带张数；caps 有 generate；HEX_ALLOW_GEN=1；HEX_NO_GEN 没有打开（它优先，是总开关）。"""
    e = _eng()
    d = s['drafts'][s['confirmed']['draft']]
    if reason := _generation_disabled(s):
        note = '这里的出图功能被关闭了' if reason == 'HEX_NO_GEN' else '这里没有开启出图'
        return {'issued': False, 'reason': reason, 'user_note': f'提示词已经交付；{note}，你可以把它贴到上面推荐的模型里生成。'}
    if not 1 <= n <= store.limit('max_images', 4):
        return {'issued': False, 'reason': 'count', 'user_note': f'一次最多 {store.limit("max_images", 4)} 张。'}
    s['generation'] = {'count': n, 'quote': quote, 'request_seq': seq, 'confirm_seq': s['confirmed']['seq'],
                       'hash': d['hash'], 'draft_id': e.draft_id_of(s, s['confirmed']['draft']), 'draft_index': s['confirmed']['draft'],
                       'model': d['model'], 'at': store.now()}
    o = e._outside(s, d.get('notes') or [], d.get('attachments') or [], d.get('backend'), d)
    return {'issued': True, 'ticket': {**s['generation'], 'prompt': d['rendered'],   # prompt 只有画面内容
                                       'attachments': o['attachments'], 'workflow': o['workflow'] + o['notes'], 'backend': o['backend']},
            'user_note': f'好，按确认的这一版出 {n} 张。'}


def _current_image_ticket(s, *, historical: bool = False) -> bool:
    e = _eng()
    gen, i = s.get('generation') or {}, len(s['drafts']) - 1
    if i < 0:
        return False
    draft = s['drafts'][i]
    return ((historical or not draft.get('stale')) and gen.get('draft_index') == i and gen.get('hash') == draft['hash']
            and gen.get('draft_id') in (None, e.draft_id_of(s, i)))


def _shown_image(s, *, historical: bool = False) -> dict | None | bool:
    """dev17：确认要落在“已经给用户看过的这张图”上。
    返回 {'image': 回执 id, 'gate': 关卡结论}；当前这版没发过出图工单（只交提示词）→ None；发过但还没有给用户看过的图 → False。"""
    if not _current_image_ticket(s, historical=historical):
        return None
    receipt = aesthetic.latest_ticket_receipt(s)
    if not receipt or receipt['status'] != 'completed':
        return False
    inspection = aesthetic.receipt_inspection(s, receipt)
    if inspection:
        return {'image': receipt['id'], 'gate': (inspection.get('gate') or {}).get('status', 'none'),
                **harness.inspect_observation(inspection),
                'visual_review': refs_mod.current_visual_review(s['refs'], inspection.get('visual_review'))} if inspection.get('shown') else False
    if s.get('harness') and 'see' in s['caps']:
        return False
    return {'image': receipt['id'], 'gate': 'unverified', 'visual_review': {'status': 'unreviewed'}}


def _gen_route(s) -> bool:
    """用户选了一条能出图的途径（不是“只要提示词”）。"""
    return bool(s.get('loop')) and (s.get('route') or {}).get('kind') not in (None, 'none')


def _pasted_quotes(s, body: str) -> list[str]:
    """dev14：提示词里原样出现的用户原话片段（≥8 个字连续一致；硬要求的值不算）。"""
    cb = compact(body)
    hard = [compact(str(a['value'])) for a in s['aspects'].values() if a.get('hard')]
    out = []
    for m in s['messages']:
        if m['role'] != 'user':
            continue
        cm = compact(m['text'])
        i = 0
        while i + QUOTE_RUN <= len(cm):
            if cm[i:i + QUOTE_RUN] in cb:
                j = i + QUOTE_RUN
                while j < len(cm) and cm[i:j + 1] in cb:
                    j += 1
                if not any(cm[i:j] in h for h in hard):
                    out.append(cm[i:j][:30])
                i = j
            else:
                i += 1
    return out[:3]


def _set_route(s, b: dict, quote: str, seq: int, default: bool = False, *, keep_draft: bool = False) -> None:
    e = _eng()
    if keep_draft:
        # Switching deliverables does not change the prompt. Retire the preview ticket.
        s['generation'] = None
    elif s.get('route') and s['route']['id'] != b['id']:
        e._mark_stale(s, seq, '用户换了出图工具')
    s['route'] = {'id': b['id'], 'label': b['label'], 'kind': b['kind'], 'model': b.get('model', 'generic'),
                  'how': b.get('how', ''), 'quote': quote, 'seq': seq, **({'default': True} if default else {})}
    if b.get('external_platform'):
        s['route'].update(external_platform=b['external_platform'], default=False)
    cur = s['aspects'].get('模型')
    if b.get('model') and b['model'] != 'generic' and models.resolve(b['model']) and not (cur and cur['source'] == 'user'):
        if default:
            e._set_aspect(s, '模型', b['model'], 'hex', '', seq, why=f"宿主自己能出图（{b['label']}），按它的写法")
        else:
            e._set_aspect(s, '模型', b['model'], 'picked', quote, seq, why=f"用户选的出图途径「{b['label']}」按这个模型的写法")


def _codex_only(text: str) -> bool:
    """dev14：只有认一款具体的真实产品（EP9 这类型号）或要排字时才用宿主自带生图（Codex）。
    dev15：有真字体（K4 清单）时海报字由程序排，模型只出底图，排字不再逼着走 Codex。"""
    plain = re.sub(r'\S*\.(?:png|jpe?g|webp)\b|https?://\S+', ' ', nfkc(text), flags=re.I)
    names = [m.group(0) for m in models.PRODUCT_NAME.finditer(plain)
             if m.group(0).upper() not in models.NOT_PRODUCT | {'HEX'} and not models.named(m.group(0))]
    return bool(names) or (bool(TYPESET.search(text)) and not aesthetic.fonts())


def _default_backend(s) -> dict | None:
    """dev14：本机 ComfyUI 可用（backends.json 里 kind=comfyui）时，人物/写实题材默认走它（Krea + 用户认可的 LoRA）；
    认具体产品、要排字的走宿主自带生图；其余照旧首选宿主自带生图。"""
    found = [b for b in s.get('backends') or [] if _backend_allowed(s, b)]
    hb = next((b for b in found if b['kind'] == 'host_builtin'), None)
    local = next((b for b in found if b['kind'] == 'comfyui'), None)
    said = ' '.join(m['text'] for m in s['messages'] if m['role'] == 'user') or s.get('brief', '')
    if local and (craft.has_figure(said) or PHOTO.search(said) or aesthetic.category(s)) and not _codex_only(said):
        return local
    return hb


def _backend_allowed(s: dict, backend: dict) -> bool:
    names = [backend['label']] + (backend.get('keys') or [])
    for message in reversed(s['messages']):
        if message['role'] != 'user':
            continue
        text = message['text']
        if any(name.casefold() in text.casefold() for name in names):
            return backends.match(text, [backend]) is not None
    return True


def _default_route(s, seq: int) -> None:
    """a9-dev8（用户的方向）：宿主自己有生图能力，就首选宿主直接出图；用户点名要用别的工具时才给提示词。dev14：见 _default_backend。"""
    hb = _default_backend(s)
    if hb is None:
        return
    cur = s['aspects'].get('模型')
    want = models.resolve(str(cur['value'])) if cur and cur['source'] == 'user' else None
    if want and want['id'] not in ('generic', hb.get('model')):
        # 用户一开口就点名了别的模型：按他说的来
        other = next((b for b in s['backends'] if b.get('model') == want['id']), None)
        _set_route(s, other or backends.PROMPT_ONLY, cur.get('quote', ''), seq)
        return
    _set_route(s, hb, '', seq, default=True)


def _switch_for_named_model(s, umsg) -> bool:
    """默认路线下，用户这一轮点名了别的模型（“我用 Midjourney”）：有对应途径就换过去，没有就改成只给提示词。"""
    e = _eng()
    sel = models.selection(umsg['text'])['selected']
    if not sel or sel[0] in ('generic', s['route'].get('model')):
        return False
    other = next((b for b in s.get('backends') or [] if b.get('model') == sel[0]), None)
    _set_route(s, other or backends.PROMPT_ONLY, umsg['text'], umsg['seq'])
    e._mark_stale(s, umsg['seq'], '用户换了出图工具')
    return True


def _apply_route(s, r, umsg, said, out, *, keep_draft: bool = False) -> list[str]:
    e = _eng()
    found = s.get('backends') or []
    if not isinstance(r, dict) or not isinstance(r.get('backend'), str) or not isinstance(r.get('quote'), str):
        return ['route：{"backend":"backends.found 里的 id 或名字，或 prompt_only","quote":"用户选择出图途径的原话（逐字）"}']
    current_user = umsg or e._last(s, 'user')
    if not current_user or not quote_in(r['quote'], current_user['text']):
        return ['route.quote：用户选择出图途径的原话（逐字）']
    key = r['backend'].strip()
    b = backends.PROMPT_ONLY if key in ('prompt_only', backends.PROMPT_ONLY['label']) else \
        next((x for x in found if key in (x['id'], x['label'])), None)
    label = r.get('label') if isinstance(r.get('label'), str) else ''
    if b is None or b is backends.PROMPT_ONLY:
        external = backends.external_selection(label or backends.external_name(r['quote']),
                                               r['quote'], current_user['text'], found)
        if external:
            b = external
    if b is None:
        return [f"route.backend：本机找到的途径是 {'、'.join(x['id'] for x in found) or '（没有）'}，或 prompt_only；"
                '用户说的是别的途径就加 label 写他说的名字']
    if not b.get('external_platform') and backends.match(current_user['text'], [b]) is None:
        return ['route.quote：需要本轮用户明确选择这条途径，否定、条件、问句或过去提及不算选择']
    _set_route(s, b, r['quote'], umsg['seq'] if umsg else len(s['messages']), keep_draft=keep_draft)
    out['route'] = s['route']
    return []


def _blocked_count(s, h: str) -> int:
    return sum(1 for r in s.get('receipts', []) if r['ticket_hash'] == h and r['status'] == 'blocked')


def _preview_consent(s: dict) -> tuple[str | None, str]:
    if reason := _generation_disabled(s):
        return reason, ''
    for message in reversed(s['messages']):
        if message['role'] != 'user':
            continue
        permission = phrases.generation_permission(message['text'])
        if permission is False:
            return 'user_not_authorized', ''
        if permission is True:
            return None, message['text']
    route = s['route']
    if route.get('default') or not route.get('quote'):
        return 'user_not_authorized', ''
    return None, route['quote']


def _preview_route_conflict(s: dict, draft: dict) -> str | None:
    backend = draft.get('backend') or {}
    route = s.get('route') or {}
    name = backend.get('name')
    if not name or route.get('kind') in (None, 'none'):
        return None
    selected = next((b for b in s.get('backends', []) if b['id'] == route['id']), {})
    names = [route['label'], route['id'], *(selected.get('keys') or [])]
    if any(compact(name).casefold() == compact(option).casefold() for option in names):
        return None
    return (f"草稿记录的出图方式「{name}」与当前路线「{route['label']}」不一致，已停止派发样图。"
            "已有用户明确选用的原话，就用现有 route 记录并继续提交草稿；没有这类原话时，才等待用户实际选择。路线名沿用原话中的工具名；可引用最近一轮已有原话，仅提交 route，不必把它当成新的用户回复重发。")


def _preview(s) -> dict:
    """Issue a preview only when the host and the user have enabled generation."""
    e = _eng()
    d = s['drafts'][-1]
    reason, quote = _preview_consent(s)
    if reason:
        note = '先给你提示词。等你明确要出图再继续。' if reason == 'user_not_authorized' else '这里未开启出图，先给你提示词。'
        return {'issued': False, 'reason': reason, 'user_note': note}
    if conflict := _preview_route_conflict(s, d):
        return {'issued': False, 'reason': 'route_conflict', 'user_note': conflict}
    if _blocked_count(s, d['hash']) >= BLOCK_LIMIT:
        return {'issued': False, 'reason': 'blocked_repeat', 'user_note': '这一版已经被出图服务拦了两次，原样再试没有意义；我改写后再出。'}
    i = len(s['drafts']) - 1
    s['generation'] = {'count': 1, 'preview': True, 'quote': quote, 'request_seq': len(s['messages']) + 1,
                       'confirm_seq': None, 'hash': d['hash'], 'draft_id': e.draft_id_of(s, i), 'draft_index': i,
                       'model': d['model'], 'route': s['route']['id'], 'at': store.now()}
    o = e._outside(s, d.get('notes') or [], d.get('attachments') or [], d.get('backend'), d)
    return {'issued': True, 'preview': True,
            'ticket': {**s['generation'], 'prompt': d['rendered'], 'aspect_ratio': d.get('aspect_ratio'),
                       'attachments': o['attachments'], 'workflow': o['workflow'] + o['notes'],
                       'backend': {'name': s['route']['label'], 'kind': s['route']['kind'], 'how': s['route']['how']}},
            'user_note': '先出一张样图。'}


def merged_on() -> bool:
    """box-opt 合并门（确认 + 出图同意写在同一句）：默认关，config.json 里 limits.merged_consent=true 才开（待用户批准）。"""
    return (store.config().get('limits') or {}).get('merged_consent', False) is True


def size_note(s: dict, ar: str | None) -> str:
    """box-opt（FIX-SPEC P1 / s2：1280×720 当电脑壁纸会糊）：壁纸类用途在生成参数里写明最小尺寸。"""
    up_ = uses.match(str((s['aspects'].get('用途') or {}).get('value', '')), s.get('brief', ''))
    if not up_ or not up_.get('size'):
        return ''
    w_h = [int(x) for x in ar.split(':')] if ar and re.fullmatch(r'\d+:\d+', ar) else [16, 9]
    px = '1080×1920' if w_h[0] < w_h[1] else '1920×1080（2K 屏 2560×1440）'
    return f'尺寸至少 {px}，出图工具给不到就出完放大'
