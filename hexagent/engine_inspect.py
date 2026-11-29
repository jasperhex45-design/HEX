"""看图自检、经验收割、拒绝判定、修订方案与交付写出（从 engine.py 拆分 · dev21）。"""
from __future__ import annotations

import copy
import re

from . import aesthetic, harness, lessons, phrases, refs as refs_mod, render, store
from .text import compact, nfkc, quote_in


def _eng():
    from . import engine
    return engine


AUTO_REDO_LINE = '上一张我自己看了不满意，没拿给你，直接改了一版。问题在：'
INSPECT_SHOW_LINE = '这张我自己看还有不足：'
INSPECT_UNSURE_LINE = '我拿不准的是：{what}——你看一眼告诉我。'
INSPECT_PASS_LABEL = {'i-action': '动作', 'i-gear': '道具挂法', 'p-head': '头身', 'p-hand': '手', 'p-prop': '道具', 'p-light': '光向', 'i-text': '文字', 'i-feel': '感觉'}

GATE_LOST = '和同题参考并排比输了（左右各摆一次，赢 {votes}）'
GATE_BLOCKED = ('这一版的宿主投票没有过关：{problem}（宿主声明开独立会话，HEX 未独立认证），按规矩不拿给你看；'
                '自动重做的次数也用完了。我换个做法再出，或者你说想怎么改。')
GATE_PASS = '这张和 {n} 张同题参考并排比的宿主投票没输给参考（左右各摆一次，赢 {votes}）。宿主声明使用独立会话，HEX 未独立认证；是否合口味请你判断。'
GATE_UNVERIFIED = '这张没能和参考比完（{why}），不算过了参考这一关，你自己把把关。'
INSPECT_STUCK_LINE = '「{what}」连着两版都没改好，再重抽意义不大：'
INSPECT_STUCK_NEXT = '我换个做法再试（加一张参考图，或者重新安排构图）；你也可以直接说想怎么改。'


def _inspect_pass_line(res: dict) -> str:
    """box-opt（FIX-SPEC P0-3 / s1 复测）：全部通过时也告诉用户自己查了什么——挑 3 条写了实际观察（带数字）的，不是只说“画好了”。"""
    got = {c['id']: c for c in res.get('checks') or [] if c.get('ok') and c.get('note')}
    pick = [k for k in INSPECT_PASS_LABEL if k in got][:3]
    if not pick:
        return ''
    return '出图后我先自己对了一遍：\n' + '\n'.join(f"- {INSPECT_PASS_LABEL[k]}：{got[k]['note']}" for k in pick) + '\n你看看，哪里不对直接说，我接着改。'


def assume_line(d: dict) -> str:
    """box-opt（用户原则：尊重“别问了”，但关键假设要一句话说清）：「你说不用问，那我先按 X、Y、Z 来，不对随时说。」"""
    picks = [render.strip_ids(x['what']).strip('。；; ') for x in d.get('decisions') or [] if x.get('source') in ('hex', 'ref') and x.get('what')]
    picks = [re.split(r'[，,；;（(]', p)[0][:14] for p in picks if p][:3]   # 每条只取第一小句，免得一句话里塞进整段决定
    return f"你说不用问，那我先按{'、'.join(picks)}来，不对随时说。" if picks else ''


def _apply_inspect(s, ins, out) -> tuple[list[str], str]:
    if not s.get('harness'):
        return ['inspect：这个会话没有开自检循环'], ''
    if 'see' not in s['caps']:
        return ['inspect：你没有声明能看图（caps 里没有 see），不要写看图结论；直接把图给用户看'], ''
    gen = s.get('generation') or {}
    receipt = aesthetic.latest_ticket_receipt(s)
    if not receipt or receipt['status'] != 'completed':
        return ['inspect：先出图并用 outcome 记下 completed 的回执，再自检这张图'], ''
    image_sha = aesthetic.current_image_sha(s)
    previous = s.get('inspects', [])
    related = [(i, x) for i, x in enumerate(previous) if x['receipt'] == receipt['id']
               or image_sha and image_sha == (x.get('image_sha') or (x.get('gate') or {}).get('image_sha'))
               or not image_sha and x['receipt'] == receipt.get('supersedes')]
    if related and related[-1][1].get('image_sha') not in (None, image_sha):
        return ['inspect：回执对应的图像内容已改变，请先用新 outcome 记录修改后的图像'], ''
    g = None
    if related:
        # Supplemental observations reuse the recorded gate without accepting new votes.
        g = copy.deepcopy(related[-1][1].get('gate'))
    elif aesthetic.on(s):   # dev17：给用户看之前过关卡——gate.py 拼图，宿主每张开 3 个独立会话投票，HEX 自己数票
        ge, g = aesthetic.check_gate(ins.get('gate') if isinstance(ins, dict) else None, s)
        if ge:
            return ge, ''
    errs, res = harness.check_inspect(ins, harness.image_rubric(s),
                                      can_redo=gen.get('draft_index') == len(s['drafts']) - 1 and not s['confirmed'] and harness.redo_left(s))
    if errs:
        return errs, ''
    if related:
        if (errs := harness.check_inspect_supplement([x for _, x in related], res)):
            return errs, ''
        res['supplements'] = related[-1][0]
    visual = ins.get('visual_review')
    prior_visual = related[-1][1].get('visual_review') if related else None
    res['visual_review'] = refs_mod.current_visual_review(s['refs'], prior_visual)
    if visual is not None:
        refs = refs_mod.visual_sources(s['refs'])
        if (not isinstance(visual, dict) or not image_sha or visual.get('image_sha') != image_sha
                or any(not isinstance(visual.get(k), str) or not visual[k].strip()
                       for k in ('whole', 'detail', 'decision'))
                or ('ref' in visual and (not isinstance(visual['ref'], str) or visual['ref'] not in refs))):
            return ['inspect.visual_review：填写当前 image_sha、whole（整图关系）、detail（位置与所见）、'
                    'decision（影响哪项决定）；用到参考时填写可用的 ref id'], ''
        res['visual_review'] = {'status': 'host_declared', 'receipt': receipt['id'], 'image_sha': image_sha,
                                'verified_by_hex': False,
                                **{k: visual[k].strip() for k in ('whole', 'detail', 'decision')}}
        if 'ref' in visual:
            res['visual_review'].update(ref=visual['ref'], reference=refs[visual['ref']])
    lost = bool(g) and g['status'] == 'fail'
    if g:
        g.update(evidence_level='host_declared', verified_by_hex=False)
        res['gate'] = g
    if aesthetic.on(s) and isinstance(ins.get('fails_seen'), list) and ins['fails_seen']:   # dev15：手法卡里的常见错误只提醒，不退回
        s.setdefault('_fmt_warns', []).append('提醒（不拦）：图上有手法卡的常见错误：' + '、'.join(str(x)[:40] for x in ins['fails_seen'][:5]))
    if lost:   # 关卡失败和自检失败共用自动重做预算，这张不给用户看。
        gate_problem = g.get('why') or GATE_LOST.format(**g)
        res.update(verdict='redo', failed=res['failed'] + ['gate'], problems=res['problems'] + [gate_problem])
        # A failed gate also consumes one repair slot. Other observations remain recorded.
        res['selected_fixes'] = ['gate'] + res['selected_fixes'][:harness.MAX_FIX - 1]
        for c in res['checks']:
            c['fix_selected'] = c['id'] in res['selected_fixes']
        res['deferred'] = [c['id'] for c in res['checks'] if c['observed_status'] != 'pass' and not c['fix_selected']]
        res['repair_problems'] = [gate_problem] + res['repair_problems'][:harness.MAX_FIX - 1]
    res.update(harness.inspect_observation(res))
    unresolved = res['failed'] + res['blocking_unknown']
    stuck = harness.stuck(s, unresolved, gen['hash']) if res['verdict'] == 'redo' else []
    can_redo = res['verdict'] == 'redo' and gen.get('draft_index') == len(s['drafts']) - 1 and not s['confirmed'] \
        and harness.redo_left(s) and not stuck
    auto_cause = (ins.get('cause') if isinstance(ins, dict) and ins.get('cause') in ('prompt_drop', 'model_noncompliance')
                  else ('model_noncompliance' if stuck else ''))
    if res['verdict'] == 'redo' and auto_cause and res.get('problems') and not (s.get('memory_scope') or {}).get('session_only'):
        u_key, m_key = harness.task_key(s)
        for prob in res['problems'][:2]:
            s.setdefault('_pending_lessons', []).append((u_key, m_key, prob, s['id'], auto_cause, ''))
    poster = aesthetic.on(s) and aesthetic.category(s) == 'poster'
    missing_image = poster and not image_sha
    shown = not can_redo and not lost and not missing_image
    s.setdefault('inspects', []).append({**res, 'hash': gen['hash'], 'draft_id': gen.get('draft_id'), 'receipt': receipt['id'],
                                         'seq': len(s['messages']), 'auto_redo': can_redo, 'shown': shown,
                                         'image_sha': image_sha, 'declared_by': 'host', 'verified_by_hex': False,
                                         'evidence_level': 'host_declared', 'at': store.now()})
    out['inspect'] = {'verdict': res['verdict'], 'auto_redo': can_redo, 'problems': res['problems'], 'show_image': shown,
                      **{k: res[k] for k in ('observation', 'failed', 'unknown', 'blocking_unknown', 'selected_fixes', 'deferred')},
                      'declared_by': 'host', 'verified_by_hex': False, 'evidence_level': 'host_declared',
                      'visual_review': res['visual_review'],
                      **({'supplements': res['supplements']} if 'supplements' in res else {}),
                      **({'gate': g} if g else {}), **({'stuck': stuck} if stuck else {})}
    unsure = res.get('unsure') or []
    ask_eye = (INSPECT_UNSURE_LINE.format(what='；'.join(f"{u['check'].split('：')[0]}（{u['note']}）" for u in unsure))
               if unsure else '')
    if can_redo:
        return [], ''
    if lost:
        return [], GATE_BLOCKED.format(problem=gate_problem)
    if missing_image:
        return [], '这张海报缺少可绑定的整图文件，补记整图后再请你看。'
    head = (GATE_PASS.format(n=len(g['against']), votes=g['votes']) if g and g['status'] == 'pass'
            else GATE_UNVERIFIED.format(why=g['why']) if g and g['status'] == 'unverified' else '')
    head += '\n' if head else ''
    unreviewed_poster = poster and res['visual_review']['status'] == 'unreviewed'
    if unreviewed_poster:
        head += '这张海报尚未记录视觉审阅。你可以先看样图并提出修改。\n'
    if not res['problems']:
        checks_line = '' if unreviewed_poster else _inspect_pass_line(res)
        return [], (head + checks_line + ('\n' + ask_eye if ask_eye else '')).strip()
    if stuck:
        names = [c['check'].split('：')[0] for c in res['checks'] if c['id'] in stuck]
        return [], head + (INSPECT_STUCK_LINE.format(what='、'.join(names)) + '\n' + '\n'.join(f'- {p}' for p in res['problems'])
                    + '\n' + INSPECT_STUCK_NEXT + ('\n' + ask_eye if ask_eye else ''))
    # 不再自己重做（次数用完，或宿主判断可以给用户看）：把看到的不足如实告诉用户
    return [], head + INSPECT_SHOW_LINE + '\n' + '\n'.join(f'- {p}' for p in res['problems']) + '\n你先看看，要改我就接着改。' + ('\n' + ask_eye if ask_eye else '')


def _harvest(s) -> list[dict]:
    """a9-dev9：用户点头的那一刻，把这次被改过的地方记进经验库（用户说过只限本次的不记）。
    a9-dev10：改了以后用户点头了，这条修改才算有效；同一条在两个会话里都有效，返回给调用方去问用户要不要当必查项。"""
    if not s.get('harness') or (s.get('memory_scope') or {}).get('session_only'):
        return []
    gen = s.get('generation') or {}
    current = [x for x in s.get('inspects', []) if x['hash'] == gen.get('hash')]
    if current and harness.inspect_observation(current[-1])['observation'] != 'pass':
        return []
    ld = lessons.load()
    use, model = harness.task_key(s)
    done = s.get('harvested') or {'revisions': 0, 'drafts': 0}
    texts = [c['what'] for r in s.get('revisions', [])[done['revisions']:] for c in r['changes']]
    texts += [p for d in s['drafts'][done['drafts']:] for p in (d.get('auto_redo') or [])]
    prop = []
    for x in texts:
        e = lessons.note(ld, use, model, x, s['id'])
        if e and e.get('status') == 'proposed' and e not in prop:
            prop.append(e)
    if not s.get('harvested'):
        lessons.run(ld, use, model, len(s['drafts']) - 1)
    s['harvested'] = {'revisions': len(s.get('revisions', [])), 'drafts': len(s['drafts'])}
    return prop if lessons.save(ld) else []


def record_review_learning(s: dict, rv: dict, lists: dict) -> dict | None:
    """分维度验收沉淀与五分法失败归因（kept 写范围保护，技术/缺口暂存至整轮校验通过后再统一落盘，绝不在被 Reject 轮提前写盘）。"""
    if (s.get('memory_scope') or {}).get('session_only'):
        return None
    seq = len(s.get('messages') or [])
    for k in lists.get('kept') or []:
        s.setdefault('scoped_keep', []).append({'what': k['what'].strip(), 'quote': k['quote'], 'seq': seq})
    cause = rv.get('cause')
    if cause not in lessons.CAUSES or not lists.get('fix'):
        return None
    u_key, m_key = harness.task_key(s)
    pending = s.setdefault('_pending_lessons', [])
    for fx in lists['fix'][:3]:
        pending.append((u_key, m_key, fx['what'], s['id'], cause, s.get('brief', '')[:60]))
    return {'queued': len(lists['fix'][:3]), 'cause': cause}


def flush_pending_lessons(s: dict) -> None:
    """仅在整轮 turn 全部校验通过后提交本轮暂存的失败归因；session_only 严格不写长期经验库。"""
    items = s.pop('_pending_lessons', None) or []
    if not items or (s.get('memory_scope') or {}).get('session_only'):
        return
    for u_key, m_key, what, sid, cause, query in items:
        lessons.record_failure(u_key, m_key, what, sid, cause=cause, query=query)


def scoped_keep_warnings(s: dict, prompt: str) -> list[str]:
    """核对上轮用户局部认可的 scoped_keep 要素，新稿若明显缺失则发出非阻塞预警。"""
    keeps = s.get('scoped_keep') or []
    if not keeps or not prompt:
        return []
    cp = compact(prompt)
    warns: list[str] = []
    for k in keeps[-5:]:
        what = str(k.get('what', '')).strip()
        core = compact(re.sub(r'保留|不变|很好|不错|挺好|喜欢|继续|保持', '', what))
        if len(core) < 2:
            continue
        grams = [core[i:i + 2] for i in range(len(core) - 1)]
        if not any(g in cp for g in grams):
            warns.append(f'局部保留预警：此前用户认可保留的「{what}」在新稿中未见对应元素，注意别改丢已成立部分')
    return warns


def _direct_image_rejection(text: str) -> bool:
    # A standalone rejection remains actionable when a separate sentence asks a question.
    return bool(re.match(r'^\s*(?:(?:哎|唉|嗯)[，,、\s]+)?不好看[啊呀哇]?\s*(?:[。.!！]|$)', nfkc(text)))


def _image_feedback(text: str) -> bool:
    return _direct_image_rejection(text) or bool(re.search(r'这[张幅]图|不够好看|(?:画面|构图|人物|主体|背景|光线|颜色|色彩|比例|留白)'
                          r'[^，。！？,!?]{0,8}(?:太|过于|不够|偏)[^，。！？,!?]+', text)
                and not phrases.authorization_block(text, changes=False))


def _last_image_seq(s) -> float | None:
    """已允许展示的当前样图、正式结果或用户明确反馈的未登记图。"""
    e = _eng()
    current = aesthetic.latest_ticket_receipt(s)
    preview = (s.get('generation') or {}).get('preview')
    seqs = [float(r['seq']) for r in s.get('receipts', [])
            if r['status'] == 'completed' and ('confirm_seq' not in r or r['confirm_seq'] is not None)
            and not (preview and r is current)]
    if preview and e._shown_image(s, historical=True):
        inspection = aesthetic.receipt_inspection(s, current)
        shown_seq = max(inspection['seq'], current['seq']) if inspection else current['seq']
        stale = s['drafts'][-1].get('stale')
        if not stale or shown_seq < stale['seq']:
            seqs.append(float(shown_seq))
    elif (preview and current and current['status'] == 'completed'
          and e._current_image_ticket(s, historical=True) and not aesthetic.receipt_inspection(s, current)):
        stale = s['drafts'][-1].get('stale') or {}
        # 用户评价可作为修改方案的依据，样图展示仍由 _shown_image 判断。
        if any(m['role'] == 'user' and m.get('draft_reply') == 'revise'
               and current['seq'] < m['seq'] == stale.get('seq')
               and _image_feedback(m['text'])
               for m in s['messages']):
            seqs.append(float(current['seq']))
    if preview and current and e._current_image_ticket(s, historical=True) and any(
            r['receipt'] == current['id'] and r['reviewer'] == 'owner' and r['verdict'] in ('fail', 'partial')
            and r['seq'] > current['seq'] for r in s.get('reviews', [])):
        seqs.append(float(current['seq']))
    seqs += [v['seq'] - 0.5 for v in s.get('reviews', []) if v.get('basis') == 'untracked']
    return max(seqs) if seqs else None


def _iteration_state(s) -> dict | None:
    """出过图、用户也说了看法之后，下一版之前必须：看图诊断 → 针对问题找/复看参考 → 修改方案给用户看 → 用户点头。"""
    e = _eng()
    if not s.get('loop'):
        return None
    img = _last_image_seq(s)
    if img is None:
        return None
    fb = [m for m in s['messages'] if m['role'] == 'user' and m['seq'] > img]
    if not fb:
        return None
    if s['confirmed'] and s['confirmed']['seq'] > img:
        return None
    rv = (s.get('reviews') or [None])[-1]
    if rv and rv['seq'] > img and rv['verdict'] == 'pass' and not (s['drafts'] and s['drafts'][-1].get('stale')):
        return None
    if any(d.get('intent_seq', 0) >= fb[0]['seq'] and not d.get('stale') for d in s['drafts'][-1:]) and \
            any(x['seq'] > img for x in s.get('revisions', [])):
        return None   # 这一轮已经按方案出过新稿
    revs = [x for x in s.get('revisions', []) if x['seq'] > img]
    if not revs:
        return {'stage': 'plan', 'image_seq': img}
    agreed = [m for m in s['messages'] if m['role'] == 'user' and m['seq'] > revs[-1]['seq']]
    # 选了能出图的途径：方案发出去就直接按方案出下一版，用户看图再说，不用先点头
    return {'stage': 'draft' if agreed or e._gen_route(s) else 'wait', 'image_seq': img, 'revision': revs[-1]}


def _apply_revision(s, rv, say) -> tuple[list[str], list[str], str]:
    e = _eng()
    img = _last_image_seq(s)
    if img is None:
        return ['revision：修改方案是看过出图结果之后用的（先用 outcome 记回执；不是 HEX 工单出的图，用 review 写 basis: "untracked"）'], [], ''
    shape = ('revision：{"problems":[{"what":"看图发现的具体问题（层级/焦点/比例/色彩/留白…）"}],'
             '"changes":[{"what":"具体改法","why":"为什么这样改能解决","ref":"支撑它的参考 id（这一轮找来或复看的）"}]}')
    if not isinstance(rv, dict):
        return [shape], [], ''
    probs, chs = rv.get('problems'), rv.get('changes')
    errs, warns = [], []
    if not isinstance(probs, list) or not 1 <= len(probs) <= 5 or not all(
            isinstance(p, dict) and isinstance(p.get('what'), str) and len(p['what'].strip()) >= 4 for p in probs):
        errs.append('revision.problems：1–5 条，每条写清看图发现的具体问题（不是“不够好看”）')
    if not isinstance(chs, list) or not 1 <= len(chs) <= 6 or not all(
            isinstance(c, dict) and isinstance(c.get('what'), str) and len(c['what'].strip()) >= 4
            and isinstance(c.get('why'), str) and len(c['why'].strip()) >= 4 for c in chs):
        errs.append('revision.changes：1–6 条，每条有 what（具体改法）和 why（为什么能解决）')
    if errs:
        return [shape] + errs, [], ''
    keep = rv.get('keep') or []
    if s.get('harness'):
        if len(chs) > harness.MAX_FIX:
            errs.append(f'revision.changes：一次最多改 {harness.MAX_FIX} 处——挑最妨碍目的的，其余下一轮再说')
        cur = ' '.join(str(v) for v in s['drafts'][-1]['rendered'].values()) if s['drafts'] else ''
        if not isinstance(keep, list) or not all(isinstance(k, dict) and isinstance(k.get('what'), str) and len(compact(k['what'])) >= 2
                                                 and isinstance(k.get('at'), str) for k in keep):
            errs.append('revision.keep：[{"what":"已经成立、不能改坏的部分","at":"当前提示词里的原文片段"}]')
            keep = []
        else:
            errs += [f"revision.keep[{i}].at：「{k['at'][:30]}」不在当前提示词里" for i, k in enumerate(keep) if not quote_in(k['at'], cur)]
    if errs:
        return errs, [], ''
    refs = {r['id']: r for r in s['refs']}
    bad = [c['ref'] for c in chs if c.get('ref') is not None and c['ref'] not in refs]
    if bad:
        errs.append(f"revision.changes[].ref：没有这些参考 {'、'.join(map(str, bad))}（先写进 refs）")
    fresh = [c for c in chs if c.get('ref') in refs and refs[c['ref']].get('touched_seq', 0) > img and refs[c['ref']].get('takeaways')]
    if not fresh:
        e._soft(errs, warns, 'revision：每一轮都要针对这张图的问题去找参考（或重新看一遍已有参考并写出新的 takeaways），'
                '至少一条改法要引用这一轮找来/复看过的参考（refs 和 revision 可以同一轮提交）')
    if any(e.LEAK.search(x) or e.PROMISE.search(x) for c in chs for x in (c['what'], c['why'])):
        errs.append('revision：不能有文件/路径/内部词，也不能承诺画面效果')
    elif me := e._machine_err(s, 'revision.changes', *[x for c in chs for x in (c['what'], c['why'])]):
        errs.append(me)
    if errs:
        return errs, warns, ''
    s.setdefault('revisions', []).append({'seq': len(s['messages']) + 1, 'image_seq': img,
                                          'problems': [p['what'].strip() for p in probs],
                                          'changes': [{k: c[k] for k in ('what', 'why', 'ref') if c.get(k)} for c in chs],
                                          **({'keep': [{'what': k['what'].strip()[:60], 'at': k['at'].strip()[:160]} for k in keep]} if keep else {})})
    return [], warns, render.revision(probs, chs, refs, say, keep=keep)


def _write_delivery(s, d) -> str:
    e = _eng()
    p = store.home() / 'deliveries' / f"{s['id']}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"# HEX 交付 {s['id']}", '', f"- 需求原话：{s['brief']}", f"- 确认原话：{s['confirmed']['quote']}",
             f"- 模型：{d['model_line']}", '', '## 提示词', '', d['rendered']['prompt'], '']
    if d['rendered'].get('negative_prompt'):
        lines += [f"负面提示：{d['rendered']['negative_prompt']}", '']
    lines += ['## 决定与来源', ''] + [f"- [{render.SRC_LABEL.get(x['source'], x['source'])}] {x['what']}" for x in d['decisions']]
    o = e._outside(s, d.get('notes') or [], d.get('attachments') or [], d.get('backend'), d)
    extra = render.outside_lines(o)
    if extra:
        lines += ['', '## 提示词之外（不要复制进生图工具）', ''] + extra
    used = [r for r in s['refs'] if r.get('status') == 'adopted']
    if used:
        lines += ['', '## 用到的参考（内部对照）', ''] + [f"- {r.get('title') or r['src']}（{r['found_by']}，seen={r['seen']}）：{'；'.join(r['takeaways'])}" for r in used]
    p.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return str(p)
