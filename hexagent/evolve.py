"""离线读取 HEX 已保存的轨迹，所有计数和建议只属于当前扫描范围。"""
from __future__ import annotations

from collections import Counter, defaultdict
import json
from pathlib import Path
import re

from . import __version__, lessons, store, taste
from .engine import _section
from .text import compact


def _read(path, shape, corrupt, fields=()):
    try:
        value = json.loads(path.read_text(encoding='utf-8-sig'))
        if isinstance(value, shape) and all(value.get(key) is None or isinstance(value[key], kind)
                                            for key, kind in fields):
            return value
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError):
        pass
    corrupt.append(path)
    return None


def _rows(values):
    return [row for row in values if isinstance(row, dict)] if isinstance(values, list) else []


def _rank(counts, limit):
    return sorted(counts, key=lambda key: (-counts[key], key))[:limit]


def _rejections(folder, corrupt):
    counts, examples, events = Counter(), {}, 0
    for path in sorted(folder.glob('*.json')):
        for event in _rows(_read(path, list, corrupt)):
            events += 1
            seen = set()
            errors = event.get('errors')
            for error in errors if isinstance(errors, list) else []:
                if not isinstance(error, str) or not error.strip():
                    continue
                prefix = re.split('[：:]', error.strip(), maxsplit=1)[0]
                pattern = re.sub(r'「[^」]*」|“[^”]*”', '…', prefix)
                pattern = re.sub(r'\[\d+\]', '[]', ' '.join(pattern.split()))
                key = (_section(error), pattern[:100])
                seen.add(key)
                examples.setdefault(key, error)
            counts.update(seen)
    return events, [dict(section=k[0], pattern=k[1], count=counts[k], example=examples[k])
                    for k in _rank(counts, 8)]


def _workflow(sessions):
    counts = dict.fromkeys(('total_sessions', 'with_draft', 'confirmed', 'with_inspect', 'with_review',
                            'skipped_composer_sessions', 'text_only_ref_sessions',
                            'unlanded_decision_drafts', 'empty_selfcheck_drafts'), 0)
    for s in sessions:
        drafts, refs = _rows(s.get('drafts')), _rows(s.get('refs'))
        counts['total_sessions'] += 1
        counts['with_draft'] += bool(drafts)
        counts['confirmed'] += bool(s.get('confirmed'))
        counts['with_inspect'] += bool(s.get('inspects'))
        counts['with_review'] += bool(s.get('reviews'))
        skipped = (s.get('composition_prep') or {}).get('status') == 'host_skipped_composer'
        counts['skipped_composer_sessions'] += bool(drafts) and (
            skipped or not (s.get('recipe_snapshots') or s.get('active_recipe')))
        counts['text_only_ref_sessions'] += bool(refs) and all(r.get('seen') != 'image' for r in refs)
        for draft in drafts:
            counts['unlanded_decision_drafts'] += any(d.get('landed') is False for d in _rows(draft.get('decisions')))
            counts['empty_selfcheck_drafts'] += s.get('harness') == 1 and draft.get('selfcheck') == []
    counts['skipped_composer_ratio'] = counts['skipped_composer_sessions'] / (counts['with_draft'] or 1)
    return counts


def _canon_model(name: str) -> str:
    s = (name or 'unknown').strip()
    return s.lower() if s.isascii() else s


def _model_stats(sessions, ledger):
    def bucket():
        return dict(drafts=0, confirmed=0, revisions=0, reviews_fail_or_partial=0, top_causes=Counter())

    stats = defaultdict(bucket)
    # 经验库存的是去重后的会话列表，不能把累计 n 复制给每个模型。
    session_models = {}
    for s in sessions:
        drafts = _rows(s.get('drafts'))
        route = s.get('route') or {}
        models, by_id, by_hash = [], {}, {}
        aliases = defaultdict(set)
        for d in drafts:
            raw_model = d.get('model') or 'unknown'
            platform = route.get('external_platform') if route.get('seq', 0) <= d.get('intent_seq', 0) else None
            model = raw_model
            if raw_model in ('unknown', 'generic'):
                model = (d.get('backend') or {}).get('name') or platform or raw_model
            model = _canon_model(model)
            aliases[raw_model].add(model)
            aliases[model].add(model)
            models.append(model)
            stats[model]['drafts'] += 1
            if d.get('draft_id'):
                by_id[d['draft_id']] = model
            if d.get('hash'):
                by_hash[d['hash']] = model
        if s.get('id'):
            session_models[s['id']] = aliases

        def at_seq(seq):
            for d, model in zip(reversed(drafts), reversed(models)):
                if d.get('intent_seq', 0) <= seq:
                    return model
            if route.get('seq', 0) <= seq:
                return _canon_model(route.get('external_platform') or route.get('model') or 'unknown')
            return 'unknown'

        receipts = {}
        for r in _rows(s.get('receipts')):
            backend = r.get('backend') or {}
            model = by_id.get(r.get('draft_id')) or by_hash.get(r.get('ticket_hash'))
            if not model or model in ('generic', 'unknown'):
                actual = backend.get('model')
                model = (actual if actual not in ('unknown', 'generic') else None) or backend.get('name') or model
            receipts[r.get('id')] = _canon_model(model) if model else at_seq(r.get('seq', 0))
        conf = s.get('confirmed') or {}
        if conf:
            index = conf.get('draft') if isinstance(conf, dict) else None
            model = models[index] if type(index) is int and 0 <= index < len(models) else None
            if isinstance(conf, dict):
                model = by_id.get(conf.get('draft_id')) or by_hash.get(conf.get('hash')) or model
            stats[model or at_seq(float('inf'))]['confirmed'] += 1
        for rv in _rows(s.get('reviews')):
            if rv.get('verdict') in ('fail', 'partial'):
                model = receipts.get(rv.get('receipt')) or at_seq(rv.get('seq', float('inf')))
                stats[model]['reviews_fail_or_partial'] += 1
        for revision in _rows(s.get('revisions')):
            model = at_seq(revision.get('image_seq', revision.get('seq', float('inf'))))
            stats[model]['revisions'] += 1

    for entry in _rows(ledger.get('lessons')) + _rows(ledger.get('gaps')):
        cause = entry.get('cause')
        if not cause:
            continue
        for sid in set(entry.get('sessions') or []):
            aliases = session_models.get(sid, {})
            # gaps 只存来源会话，只有该会话对应唯一模型时才能归因。
            raw_models = entry.get('models') or aliases.keys()
            matches = {name for raw in raw_models for name in aliases.get(raw, ())}
            if len(matches) == 1:
                stats[next(iter(matches))]['top_causes'][cause] += 1
    for row in stats.values():
        counts = row['top_causes']
        row['top_causes'] = [dict(cause=k, count=counts[k]) for k in _rank(counts, 5)]
    return dict(sorted(stats.items()))


def _memory(sessions, entries, ledger, discoveries, styles):
    active = [t for t in _rows(entries) if taste.effective_status(t) == 'active']
    skips, used = Counter(), set()
    for session in sessions:
        for draft in _rows(session.get('drafts')):
            used.update(draft.get('taste_ids') or [])
            skips.update({r['taste'] for r in _rows(draft.get('taste_skip')) if r.get('taste')})
    learned = _rows(ledger.get('lessons'))
    slips = ledger.get('slips') or {}
    counts = {k: v['n'] for k, v in slips.items() if isinstance(v, dict) and isinstance(v.get('n'), int)}
    items = [{'id': t['id'], 'text': t.get('text', ''), 'count': skips[t['id']]} for t in active
             if t.get('id') and skips[t['id']] >= 2]
    return dict(active_tastes=len(active),
                global_untagged_tastes=[{'id': t.get('id'), 'text': t.get('text', '')} for t in active if t.get('tags') == []],
                frequently_skipped_tastes=sorted(items, key=lambda t: (-t['count'], t['id'])),
                unused_tastes=sum(t.get('id') not in used for t in active),
                lessons_total=len(learned), lessons_active=sum(e.get('status', 'active') in lessons.LIVE for e in learned),
                lessons_proven=sum(e.get('status') == 'proven' for e in learned),
                top_slips=[dict(section=k, count=counts[k], example=slips[k].get('last', '')) for k in _rank(counts, 5)],
                discovery_cards=len(_rows(discoveries)), styles_cards=len(_rows(styles)))


def _candidates(sessions, entries, ledger, diagnostics):
    active = {compact(t['text']) for t in _rows(entries)
              if isinstance(t.get('text'), str) and taste.effective_status(t) == 'active'}
    occurrences = defaultdict(set)
    labels = {}

    def observe(aspect, text, sid):
        if not isinstance(aspect, str) or not isinstance(text, str):
            return
        key = (compact(aspect), compact(text))
        if key[1] and key[1] not in active:
            occurrences[key].add(sid)
            labels.setdefault(key, (aspect.strip(), text.strip()))

    for s in sessions:
        sid = s.get('id')
        if not isinstance(sid, str) or not sid or any(r.get('verdict') == 'fail' for r in _rows(s.get('reviews'))):
            continue
        for draft in _rows(s.get('drafts')):
            for d in _rows(draft.get('decisions')):
                if d.get('landed') is not False:
                    observe(d.get('aspect', ''), d.get('what') or d.get('text'), sid)
            prep = draft.get('composition_prep')
            if isinstance(prep, dict) and prep.get('recipe_id'):
                # 同一候选编号在不同快照中可代表不同配方，按实际机位、景别、光型聚合。
                axes = [prep.get(k) for k in ('angle_id', 'shot_id', 'light_id')]
                if all(isinstance(v, str) and v for v in axes):
                    observe('配方', ' / '.join(axes), sid)
    implicit = [dict(aspect=labels[k][0], text=labels[k][1], sessions=sorted(ids), count=len(ids))
                for k, ids in sorted(occurrences.items(), key=lambda item: (-len(item[1]), item[0]))
                if len(ids) >= 2]
    promotions = [dict(id=e.get('id'), text=e.get('text', ''), n=e['n'], target_status='proven')
                  for e in _rows(ledger.get('lessons')) if e.get('status') == 'active'
                  and type(e.get('n')) is int and e['n'] >= 2]
    actions = {'prompt_drop': '逐项对照决定与最终提示词中的 at 片段',
               'model_noncompliance': '把遗漏的画面约束前置，用同一输入复核模型执行情况',
               'retrieval_miss': '核对召回参考的画面属性与草稿描述是否一致',
               'library_gap': '核对缺少参考依据的决定，再补全画面描述',
               'user_preference': '核对用户原话后再改写对应提示词'}
    guards = []
    for model, stats in diagnostics.items():
        causes = stats['top_causes']
        if stats['reviews_fail_or_partial'] >= 2 and causes:
            guards.append(dict(model=model, reviews_fail_or_partial=stats['reviews_fail_or_partial'],
                               top_causes=causes, suggestion='；'.join(
                                   f"{c['cause']}：{actions.get(c['cause'], '重放该问题对应的草稿并核对提示词')}"
                                   for c in causes)))
    return dict(implicit_taste_candidates=implicit, lesson_promotion_candidates=promotions,
                model_guard_candidates=guards)


def _proposals(health, hotspots, memory, corrupt):
    proposals = []

    def add(priority, area, title, evidence, action):
        proposals.append(dict(priority=priority, area=area, title=title, evidence=evidence, action=action))

    if corrupt:
        examples = '、'.join(str(p) for p in corrupt[:3])
        add('P0', 'storage', '核对损坏文件', f'{len(corrupt)} 个文件无法读取或解析（{examples}）',
            '从备份比对原文件，再重新运行诊断。')
    for key, priority, title, unit, action in (
        ('unlanded_decision_drafts', 'P0', '核对未落地的决定', '份草稿', '逐条对照决定与提示词，补齐缺失的画面描述。'),
        ('empty_selfcheck_drafts', 'P0', '补做草稿自检', '份草稿', '请宿主在交稿时逐项填写自检结果。'),
        ('skipped_composer_sessions', 'P1', '核对组合器使用', '个会话', '复查这些会话是否需要在草稿前提交组合方向。'),
        ('text_only_ref_sessions', 'P1', '核验参考图', '个会话', '打开主参考原图，记录实际看到的构图和光线。'),
    ):
        if health[key]:
            add(priority, key, title, f'{health[key]} {unit}', action)
    if hotspots:
        h = hotspots[0]
        add('P1', 'rejections', '复查最高频拒收项', f"{h['pattern']}（{h['count']} 次）",
            f"对照 {h['section']} 的输入要求重放一条被拒请求。")
    for t in memory['frequently_skipped_tastes']:
        add('P2', 'taste', '复核反复跳过的口味', f"{t['id']}「{t['text']}」被 {t['count']} 份草稿跳过",
            '与用户核对适用场景，再决定是否加限定标签或精简。')
    return sorted(proposals, key=lambda p: p['priority'])


def analyze(*, hex_home: str = '', recent: int = 50) -> dict:
    """最近窗口按会话文件名倒序，拒收事件与记忆库读取全部保留记录。"""
    root = Path(hex_home) if hex_home else store.home()
    corrupt = []
    paths = sorted((root / 'sessions').glob('*.json'), reverse=True)[:max(0, recent)]
    session_fields = (('route', dict), ('composition_prep', dict), ('refs', list), ('drafts', list),
                      ('inspects', list), ('reviews', list), ('receipts', list), ('revisions', list))
    sessions = [s for p in paths if (s := _read(p, dict, corrupt, session_fields)) is not None]
    events, hotspots = _rejections(root / 'rejected', corrupt)
    bank_fields = {'lessons': (('lessons', list), ('slips', dict), ('gaps', list)), 'taste': (('entries', list),),
                   'discovery': (('cards', list),), 'styles': (('cards', list),)}
    banks = {k: _read(root / (k + '.json'), dict, corrupt, fields) or {} for k, fields in bank_fields.items()}
    health = _workflow(sessions)
    memory = _memory(sessions, banks['taste'].get('entries'), banks['lessons'],
                     banks['discovery'].get('cards'), banks['styles'].get('cards'))
    diagnostics = _model_stats(sessions, banks['lessons'])
    return dict(ok=True, version=__version__, hex_home=str(root),
                scanned=dict(sessions=len(sessions), rejected_events=events, corrupt_files=len(corrupt)),
                workflow_health=health, rejection_hotspots=hotspots,
                model_diagnostics=diagnostics,
                evolution_candidates=_candidates(sessions, banks['taste'].get('entries'), banks['lessons'], diagnostics),
                memory_hygiene=memory, proposals=_proposals(health, hotspots, memory, [p.relative_to(root) for p in corrupt]))


def render_markdown(report: dict) -> str:
    s, h, m = report['scanned'], report['workflow_health'], report['memory_hygiene']
    lines = ['# HEX 离线体检', '',
             f"已读取 {s['sessions']} 个会话、{s['rejected_events']} 条拒收事件，跳过 {s['corrupt_files']} 个损坏文件。",
             '', '## 工作流', '',
             f"有草稿 {h['with_draft']} 个，已确认 {h['confirmed']} 个，有检查 {h['with_inspect']} 个，有评价 {h['with_review']} 个。",
             f"有草稿的会话中，{h['skipped_composer_sessions']} 个跳过组合器（{h['skipped_composer_ratio']:.1%}）。"
             f"仅文字参考 {h['text_only_ref_sessions']} 个会话，决定未落地 {h['unlanded_decision_drafts']} 份草稿，空自检 {h['empty_selfcheck_drafts']} 份草稿。"]
    if report['rejection_hotspots']:
        lines.extend(['', '## 拒收热点', ''])
        lines.extend(f"- {r['section']} · {r['pattern']}（{r['count']} 次）" for r in report['rejection_hotspots'])
    if report['model_diagnostics']:
        lines.extend(['', '## 模型与平台', ''])
        for name, row in report['model_diagnostics'].items():
            lines.append(f"- {name}：{row['drafts']} 份草稿，{row['confirmed']} 次确认，{row['revisions']} 次修改，"
                         f"{row['reviews_fail_or_partial']} 次未通过或部分通过。")
    lines.extend(['', '## 记忆库', '',
                  f"有效口味 {m['active_tastes']} 条，其中无标签 {len(m['global_untagged_tastes'])} 条，"
                  f"扫描草稿中未复用 {m['unused_tastes']} 条。",
                  f"经验 {m['lessons_total']} 条，仍有效 {m['lessons_active']} 条，已验证 {m['lessons_proven']} 条。"
                  f"灵感卡 {m['discovery_cards']} 张，风格卡 {m['styles_cards']} 张。", '', '## 优化建议', ''])
    for p in report['proposals']:
        lines.append(f"- **{p['priority']} {p['title']}**（{p['evidence']}）。{p['action']}")
    if not report['proposals']:
        lines.append('本次扫描未发现需要处理的问题。')
    lines.extend(['', '## 进化候选（待你确认）', ''])
    candidates = report.get('evolution_candidates', {})
    for c in candidates.get('implicit_taste_candidates', []):
        lines.append(f"- 口味 · {c['aspect']} · {c['text']}（{c['count']} 个会话：{'、'.join(c['sessions'])}）")
    for c in candidates.get('lesson_promotion_candidates', []):
        lines.append(f"- 经验 · {c['id']} · {c['text']}（{c['n']} 次，可核验转为 proven）")
    for c in candidates.get('model_guard_candidates', []):
        lines.append(f"- 模型 · {c['model']}（{c['reviews_fail_or_partial']} 次差评或部分通过）· {c['suggestion']}")
    if not any(candidates.values()):
        lines.append('本次扫描没有符合条件的候选。')
    return '\n'.join(lines)
