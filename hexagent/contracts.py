"""跨阶段的构图准备、草稿依据和交付状态契约；不执行宿主动作。"""
from __future__ import annotations

import re
from pathlib import Path

from . import aesthetic, backends, composer, dissect, hosts, opening, refs, uses, visual
from .text import compact, quote_in


def _user_text(s: dict) -> str:
    return '\n'.join(str(m.get('text') or '') for m in s.get('messages', []) if m.get('role') == 'user') or s.get('brief', '')


def _applicable(s: dict) -> bool:
    text = _user_text(s)
    use = str((s.get('aspects', {}).get('用途') or {}).get('value', ''))
    up = uses.match(use, text)
    category = dissect.classify_category(text, use)
    if category == 'poster':
        return False
    if composer.is_figure_brief(text):
        return True
    return (up or {}).get('id') not in opening.TEXT_USES and category in ('film', 'product')


def _freeze(s: dict, cap: int = 4) -> None:
    if not s.get('recipe_snapshots') and _applicable(s):
        comp = composer.compose_directions(s.get('brief', ''), aspects=s.get('aspects') or {}, max_options=cap, include_auto=True)
        composer.record_offered_recipes(s, comp)


def prepare_opening_ask(s: dict, advise_res: dict, cap: int) -> dict:
    if not (s.get('harness') and s.get('ask_turns', 0) == 0) or any(s.get(k) for k in ('drafts', 'direction_batches', 'picked', 'delegated', 'video')):
        return advise_res
    if not advise_res.get('suggested_ask'):
        aspects = s.get('aspects') or {}
        gaps = advise_res.get('gaps') or []
        base = hosts.suggested_ask(gaps, advise_res.get('model_options'), '风格' in aspects, s.get('brief', ''),
                                   subject=str((aspects.get('主体') or {}).get('value', '')),
                                   use=str((aspects.get('用途') or {}).get('value', '')), max_options=cap)
        suggested = opening.plan(s, gaps, base, bool((s.get('route') or {}).get('default')), len(s.get('backends') or []), max_options=cap)
        if suggested:
            key, prof, _ = hosts.resolve_effective(s.get('host', ''), s.get('ask_tool'))
            advise_res.update(suggested_ask=suggested, ask_rule=opening.ASK_RULE,
                              ask_how={'host': key, 'mode': prof['mode'], 'verified': prof['verified'],
                                       'say': '同轮提交 brief + ask；按 suggested_ask 一次问齐，使用 ask_pack 返回的原生选择卡或文字。'})
    _freeze(s, cap)
    return advise_res


def _user_locked(s: dict) -> bool:
    text = _user_text(s)
    aspects = {k: a for k, a in (s.get('aspects') or {}).items()
               if a.get('source') in ('user', 'picked') and quote_in(str(a.get('quote') or ''), text)}
    return composer.detect_locked_composition(text, aspects)['locked']


def audit_ask_composition(s: dict, qs: list) -> list[str]:
    if not s.get('harness') or s.get('drafts') or s.get('ask_turns', 0) > 1:
        return []
    _freeze(s)
    asked = [q.get('aspect', '') for q in qs]
    status = ('not_applicable' if not _applicable(s) else 'user_locked' if _user_locked(s) else
              'offered_to_user' if any(any(k in a for k in ('构图', '景别', '机位', '风格')) for a in asked) else 'host_skipped_composer')
    s['composition_prep'] = {'status': status, 'snapshot_id': ((s.get('recipe_snapshots') or [{}])[-1]).get('snapshot_id', ''),
                             'asked_aspects': asked}
    return (['首轮提问略过了构图组合器（构图/景别/机位/风格）；已保留组合器快照，起草前会落入配方，按 HEX 默认安排而非用户选择记录。']
            if status == 'host_skipped_composer' else [])


def _picked_recipe(s: dict) -> bool:
    if s.get('picked'):
        return True
    snap = (s.get('recipe_snapshots') or [{}])[-1]
    msgs = [m.get('text', '') for m in s.get('messages', []) if m.get('role') == 'user']
    cursor = snap.get('user_msg_count')
    for text in msgs[cursor if isinstance(cursor, int) else len(msgs):]:
        hit, clause_idx, clauses = composer._match_recipe_in_text(text, snap.get('recipes') or [])
        if hit:
            clause = clauses[clause_idx] if clause_idx >= 0 else text
            explicit = (quote_in(hit.get('id', ''), text) or quote_in(hit.get('option', ''), text)
                        or composer._EXPLICIT_ORDINAL_RX.search(clause) or composer._STANDALONE_ORDINAL_RX.fullmatch(clause))
            if hit.get('origin') != 'hex_auto' and hit.get('id') != 'rcp-auto' or explicit:
                return True
    return False


def prepare_draft_composition(s: dict) -> dict:
    if not s.get('harness'):
        return {}
    prep = dict(s.get('composition_prep') or {})
    if not _applicable(s):
        # A later text-only revision must not retain the previous photographic recipe.
        s.pop('active_recipe', None)
        prep.update(source='not_applicable', recipe_id='', angle_id='', shot_id='', light_id='', snapshot_id='')
    else:
        _freeze(s)
        source = 'user_picked' if _picked_recipe(s) else 'user_locked' if _user_locked(s) else 'hex_default'
        recipe = composer.resolve_active_recipe(s) or {}
        prep.update(source=source, recipe_id=recipe.get('id', ''), snapshot_id=recipe.get('snapshot_id', ''),
                    **{k: recipe.get(k, '') for k in ('angle_id', 'shot_id', 'light_id')})
    s['composition_prep'] = prep
    return prep


def _image_evidence(r: dict) -> bool:
    if r.get('seen') != 'image' or not refs.valid_url_src(str(r.get('src', ''))):
        return False
    src = str(r.get('src') or '')
    local = next((str(r[k]) for k in ('local_path', 'path') if r.get(k)), '')
    local = local or (src if not re.search(r'https?://', src, re.I) and Path(src).is_file() else '')
    if local:
        try:
            info = visual.inspect_ref_image(local)
        except (OSError, ValueError):
            return False
        return info.get('pillow') is True and info.get('long_edge', 0) >= 800
    if not re.match(r'https?://', src, re.I) and (re.match(r'^(?:[A-Za-z]:[\\/]|[./\\])', src)
                                                 or Path(src).suffix.casefold() in ('.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp', '.tiff')):
        return False
    return bool(src.strip())


def check_draft_contracts(s: dict, draft_dict: dict, final_prompt: str, decisions: list, card: dict) -> tuple[list[str], list[str], dict]:
    if not s.get('harness'):
        return [], [], {}
    from .engine import aesthetic_groups

    errs, warns = [], []
    prep = s.get('composition_prep') or prepare_draft_composition(s)
    if aesthetic.on(s):
        for i, d in enumerate(decisions):
            aspect = d.get('aspect', '')
            if (aspect in ('光', '色', '构图', '机位', '景别') or aesthetic_groups(aspect)) and d.get('landed') is False:
                errs.append(f"draft.decisions[{i}]：「{aspect}：{d.get('what', '')}」没有落在最终提示词里；核心审美决定必须落位，"
                            '请用 at 写最终提示词里的连续原文片段，不要拼接引文或用省略号替代。')
        if prep.get('source') != 'not_applicable' and not any('构图' in aesthetic_groups(d.get('aspect', '')) for d in decisions):
            errs.append('draft.decisions 缺少构图决定：单独写明机位、景别或构图骨架，并用 at 引用最终提示词里的连续原文片段。')
    active = [r for r in s.get('refs', []) if r.get('status') != 'rejected' and not r.get('anti') and r.get('role') != 'anti' and r.get('mode') != 'anti']
    images = [r.get('id') for r in active if _image_evidence(r)]
    background = [r for r in active if r.get('seen', 'none') in ('page_text', 'none')]
    evidence = {'status': 'image_verified' if images else 'text_background_only' if background else 'experience_only', 'image_refs': images}
    ref_by_id = {r.get('id'): r for r in active}
    for d in decisions:
        r = ref_by_id.get(d.get('ref')) if d.get('source') == 'ref' else None
        if r and r.get('seen') != 'image':
            warns.append(f"参考 {r.get('id')} 仅读网页文字未看真图，只能作背景资料，不能充当视觉构图拆解依据。")
    meta = {'composition_prep': dict(prep), 'visual_evidence': evidence}
    if aesthetic.on(s) and not images:
        basis = '仅参考网页文字/凭构图库与经验起稿' if background else '凭构图库与经验起稿'
        meta['visual_note'] = f'【参考状态】本版未核验真实参考图片（{basis}），如需先看实拍参考定方向告诉我。'
    body = draft_dict.get('prompt') if isinstance(draft_dict.get('prompt'), str) else final_prompt
    words = re.findall(r'\S+', body)
    if prep.get('source') != 'not_applicable' and len(words) > 120 and sum(bool(re.search('[A-Za-z]', w)) for w in words) > len(words) / 2:
        camera = re.search(r'\b(?:\d+(?:\.\d+)?\s*mm|angle|shot|wide|close[- ]up|framing|composition|perspective|low[- ]angle|high[- ]angle|camera)\b', body, re.I)
        if camera and len(body[:camera.start()].split()) > len(words) / 2:
            warns.append('机位与构图骨架首次出现在长英文提示词后半段：建议前移，避免服化道堆砌稀释构图权重。')
    if re.search(r'reference\s+image|from\s+the\s+reference|preserve\s+(?:her|his|their)\s+exact\s+facial|参考图|锁脸', body, re.I) and not draft_dict.get('attachments'):
        meta['attachment_reminder'] = '提示词引用了人物参考图，生成时记得把对应人脸参考图一并附上。'
        warns.append(meta['attachment_reminder'])
    request = _user_text(s) + ' ' + ' '.join(str(a.get('value', '')) for a in (s.get('aspects') or {}).values())
    if re.search(r'(?:[2-9]|[1-9]\d+|[二三四五六七八九十两])\s*张|多张|套图', request) and not re.search(r'第\s*[\d一二三四五六七八九十]+\s*[张幅幕]|(?:shot|frame|image)\s*[1-9]|分镜|\b[1-9]\s*/\s*[2-9]', body, re.I):
        warns.append('用户需要多张连贯套图，本稿目前仅覆盖第 1 张：请补齐其余机位分镜，或说明这是第 1/N 张。')
    return errs, warns, meta


def reconcile_external_route(s: dict, draft: dict) -> None:
    if not (s.get('route') or {}).get('default'):
        return
    backend = draft.get('backend')
    if not isinstance(backend, dict):
        return
    msg = next((m for m in reversed(s.get('messages', [])) if m.get('role') == 'user' and quote_in(str(backend.get('quote') or ''), m.get('text', ''))), None)
    if not msg:
        return
    later = [m for m in s.get('messages', []) if m.get('role') == 'user' and m.get('seq', 0) > msg.get('seq', 0)]
    for m in later:
        if (compact(backend.get('name', '')).casefold() in compact(m.get('text', '')).casefold()
                or backends.match(m.get('text', ''), s.get('backends') or [])):
            return
    b = backends.external_selection(backend.get('name', ''), backend.get('quote', ''), msg['text'], s.get('backends') or [])
    if b:
        from .engine_route import _set_route
        _set_route(s, b, backend['quote'], msg.get('seq', len(s.get('messages', []))), keep_draft=True)


def delivery_state(s: dict) -> str:
    drafts = s.get('drafts') or []
    if not drafts:
        return 'drafting'
    d = drafts[-1]
    if d.get('stale'):
        return 'drafting'
    gen = s.get('generation') or {}
    current_ticket = bool(gen and (not d.get('draft_id') or gen.get('draft_id') == d['draft_id'])
                          and (not d.get('hash') or gen.get('hash') == d['hash']))
    receipt = aesthetic.latest_ticket_receipt(s) if current_ticket else None
    reviews = [r for r in s.get('reviews', []) if r.get('seq', 0) >= d.get('intent_seq', 0)
               and ((r.get('basis') == 'untracked' and (s.get('route') or {}).get('kind') in (None, 'none'))
                    or (receipt and r.get('receipt') == receipt['id']))]
    if reviews:
        return 'reviewed_complete' if reviews[-1].get('verdict') == 'pass' else 'drafting'
    if current_ticket and receipt and receipt.get('status') == 'completed':
        inspection = aesthetic.receipt_inspection(s, receipt)
        return 'awaiting_user_review' if inspection and inspection.get('shown') else 'awaiting_inspect'
    if current_ticket and (not receipt or receipt.get('status') == 'blocked'):
        return 'preview_pending'
    if s.get('confirmed') and (s.get('route') or {}).get('kind') in (None, 'none'):
        return 'prompt_delivered_awaiting_external_image'
    return 'awaiting_prompt_confirm'
