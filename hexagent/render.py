"""给用户看的文字。宿主应原样转述 user_text，不改写、不删减。"""
from __future__ import annotations

import re

from . import visible

SRC_LABEL = {'user': '你说的', 'picked': '你选的', 'adopted': '你采用的', 'hex': 'HEX 定的', 'history': '按你以前的口味', 'ref': '来自参考', 'style': '来自你的风格卡'}

VIDEO_LINE = '目前只做图片提示词。要不要先为这个视频写一张关键帧（静帧）图片的提示词？'
AMBIGUOUS_LINE = '要用这一版的话，请单独回一句「确认」；想改哪里直接说。'
DELEGATE_LINE = '「{q}」我不当作确认。现在这一版就是我替你定的方案；没问题请单独回「确认」，想换方向也可以直接说。'
FOOTER_DRAFT = '没问题请单独回「确认」；想改哪里直接说。'
FOOTER_DRAFT_MERGED = '没问题回「确认」，要直接出图就说「确认，出N张」；想改哪里直接说。'   # box-opt：合并门打开时（默认关）
STALE_LINE = '上一版提示词已经不是你现在要的了（之后你改过需求），这句「确认」我先不算；我按你最新的要求出新一版，你看过再确认。'
GEN_SEPARATE_LINE = '提示词已确认。出图要单独说：确认之后，再发一句要出几张（比如“出1张”）。'
SCOPE_LINE = '记下了：这次的选择只用在这一次，不会记成你的长期口味（你说：「{quote}」）。以后想让我记住，直接说“以后都这样”就行。'
FORGOT_LINE = '已撤回这条口味：「{text}」（你说：「{quote}」）。如果撤错了，告诉我，可以恢复。'


def memory_question(items: list[dict]) -> str:
    lines = ['【要记住吗】我理解你以后的口味是：']
    for it in items:
        lines.append(f"- {it['text']}（依据你说的「{it['quote']}」）")
    lines.append('以后都按这个来吗？回“对”我就记下；不对的话告诉我怎么改，这次就不记。')
    return '\n'.join(lines)


def style_question(card: dict) -> str:
    lines = [f"【要存成风格卡吗】这次做成的方式可以存起来，下次相关的需求直接用。卡片「{card['name']}」会存：",]
    for g, items in card['facets'].items():
        if items:
            lines.append(f"- {g}：{'；'.join(items)}")
    if card.get('refs'):
        lines.append('- 用到的参考：' + '、'.join(r.get('title') or r['src'] for r in card['refs']) + '（只存文字描述，不存图片）')
    if card.get('when'):
        lines.append(f"- 适合：{card['when']}")
    lines.append('只存在你自己电脑上的风格库里，随时可以删。要存吗？回“对”我就存；不要的话说一声，这次就不存。')
    return '\n'.join(lines)


def forget_question(entries: list[dict]) -> str:
    lines = ['【要删掉吗】你以前确认过这条口味：']
    for e in entries:
        lines.append(f"- {e['text']}")
    lines.append('要把它从长期口味里删掉吗？回“对”我就删；不删也没关系，这次照你现在说的来。')
    return '\n'.join(lines)


def ask(qs: list[dict], say: str = '') -> str:
    lines = [say.strip()] if say.strip() else []
    for i, q in enumerate(qs, 1):
        lines.append(f"{i}）{q['q'].strip()}")
        opts = q.get('options') or []
        for j, o in enumerate(opts):
            lines.append(f"   {chr(65 + j)}. {o}")
        rec = q.get('recommend')
        if isinstance(rec, dict) and isinstance(rec.get('pick'), int) and 1 <= rec['pick'] <= len(opts):
            lines.append(f"   我倾向 {chr(64 + rec['pick'])}：{rec['why'].strip()}（你也可以选别的，或用自己的话说）")
    lines.append('可以只回答想答的，用自己的话说也行；没想好的我来定，并告诉你我定了什么。')
    return '\n'.join(lines)


# a7：只认真正的编号格式——参考 r+数字、口味 t-+6 位十六进制。旧写法 [rt]-?[0-9a-f]{1,6} 会把 red、read 这类英文词也删掉
_ID = r'(?:r\d{1,4}|t-[0-9a-f]{6})'
IDS = re.compile(r'\s*[（(](?:参考)?\s*(?:' + _ID + r'[、,，\s]*)+[）)]|(?<![A-Za-z0-9_-])' + _ID + r'(?![A-Za-z0-9_])')


def strip_ids(text: str) -> str:
    """用户不需要看到内部编号（r1、t-ab12cd）。"""
    return IDS.sub('', text).strip()


def directions(items: list[dict], say: str = '', refs: dict | None = None) -> str:
    refs = refs or {}
    lines = [say.strip()] if say.strip() else [f'我先给你 {len(items)} 个方向，差别主要在光、色和构图：']
    for i, d in enumerate(items, 1):
        lines.append(f"{i}）{d['name']}：{d['picture']}")
        lines.append(f"   光：{d['light']}；色：{d['color']}；构图：{d['composition']}")
        lines.append(f"   为什么适合：{strip_ids(d['fits'])}")
        used = [ref_name(refs[r]) for r in d.get('refs') or [] if r in refs]
        if used:
            lines.append('   参考：' + '；'.join(used))
    lines.append('选一个，或者说哪个接近但要改哪里；都不对也行，告诉我更接近什么感觉。')
    return '\n'.join(lines)


def refinement(d: dict, of_name: str, say: str = '', refs: dict | None = None) -> str:
    refs = refs or {}
    lines = [say.strip()] if say.strip() else [f'这是你选的「{of_name}」的细化方案（还不是提示词，也不算确认）：']
    lines.append(f"【细化方案】{d['name']}：{d['picture']}")
    lines.append(f"   光：{d['light']}")
    lines.append(f"   色：{d['color']}")
    lines.append(f"   构图：{d['composition']}")
    lines.append(f"   为什么这样细化：{strip_ids(d['fits'])}")
    used = [ref_name(refs[r]) for r in d.get('refs') or [] if r in refs]
    if used:
        lines.append('   参考：' + '；'.join(used))
    lines.append('哪里要改直接说；觉得可以，我就按这个写成提示词给你看。')
    return '\n'.join(lines)


def outside_lines(outside: dict | None) -> list[str]:
    """提示词之外的部分：明确标出“不要复制进生图工具”。没有内容时不输出任何行（旧对话的显示不变）。"""
    if not outside:
        return []
    lines = []
    if outside.get('backend'):
        b = outside['backend']
        lines.append(f"【出图方式】你说的「{b['quote']}」（HEX 不知道它底层用的是哪个模型，提示词按上面标的写法）")
    if outside.get('attachments'):
        lines.append('【参考附件】单独附上，不要粘进提示词（用途是宿主写的说明，HEX 不核实）：' if any(a.get('ref') for a in outside['attachments'])
                     else '【参考附件】单独附上，不要粘进提示词：')
        # a7：每条带上参考编号，宿主说明里写的“r1–r4”才对得上；a9-dev11：编号写成“参考1”，宿主说明里的 r1–r4 同样显示成“参考1–4”
        lines += [f"- {(visible.ref_label(a['ref']) + '：') if a.get('ref') else ''}{a['name']}：{visible.ref_words(a['use'])}"
                  + (f"（局限：{visible.ref_words(a['limits'])}）" if a.get('limits') else '') for a in outside['attachments']]
    items = []
    for w in outside.get('workflow') or []:
        stage = f"（{w['stage']}）" if w.get('stage') else ''
        if w.get('source') in ('user', 'picked') and w.get('quote'):
            items.append(f"- {w['kind']}：「{w['quote']}」（你说的）{stage}")
        elif 'text' in w:
            items.append(f"- {w['kind']}：{visible.ref_words(w['text'].strip())}（我的说明，不是你的原话）{stage}")   # a7：宿主说明原样显示，不删编号
        else:   # 旧格式（a5 写进工单的条目没有 source）：不再标“你说的”
            items.append(f"- {w['kind']}：「{w.get('quote', '')}」{stage}")
    items += [f"- {n['kind']}：{visible.ref_words(n['text'].strip())}{('（' + n['stage'] + '）') if n.get('stage') else ''}"
              for n in outside.get('notes') or []]
    if outside.get('attachment_reminder'):
        items.append('- ' + str(outside['attachment_reminder']))
    if items:
        lines.append(FLOW_HEAD)
        lines += items
    return lines


# box-opt（晨报待批准）：原来是「【流程与说明】不属于画面，不要复制进生图工具：」——普通客户读不懂“流程”；只是展示文字，不是护栏
FLOW_HEAD = '【给你的说明】下面这几条不是画面内容，不用复制到出图工具里：'


def review_line(rv: dict, verdict: str, reviewer: str) -> str:
    lines = [f"记下了这次的评价：{verdict}（{reviewer}说：「{rv['quote']}」）。"]
    if rv['kept']:
        lines.append('保留：' + '；'.join(x['what'] for x in rv['kept']))
    if rv['fix']:
        lines.append('要改：' + '；'.join(x['what'] for x in rv['fix']) + '。下一版草稿会逐条对照这些。')
    lines.append('HEX 没有看图，这只是把你的判断记下来，不是 HEX 的验收' + ('；这张图不是 HEX 工单出的' if rv['basis'] == 'untracked' else '') + '。')
    return '\n'.join(lines)


def reclassify_question(recs: list[dict]) -> str:
    lines = ['【这些要移到提示词外面吗】下面这些话，之前被当成了画面要求；我理解它们其实是流程或说明，不是画面内容：']
    for r in recs:
        lines.append(f"- 「{r['quote']}」→ {r['kind_label']}")
    lines.append('对吗？回“对”我就把它们移出提示词（仍会照你的意思执行或标注）；不对的话告诉我，它们就留在提示词里。')
    return '\n'.join(lines)


def draft(card: dict, rendered: dict, model_line: str, decisions: list[dict], refs: dict, taste: dict, say: str = '',
          skipped: list[dict] | None = None, landed: list[dict] | None = None, outside: dict | None = None, merged: bool = False,
          visual_note: str = '') -> str:
    lines = [say.strip()] if say.strip() else []
    lines += ['【提示词】（通用写法）' if card['id'] == 'generic' else f"【提示词】（按 {card['label']} 的写法）", rendered['prompt']]
    if rendered.get('negative_prompt'):
        lines.append(f"【负面提示】{rendered['negative_prompt']}")
    if rendered.get('settings'):
        lines.append(f"【生成参数】{rendered['settings']}")
    lines.append(f'【模型】{model_line}')
    if visual_note:
        lines.append(visual_note)
    lines += outside_lines(outside)
    mine = [d for d in decisions if d['source'] in ('hex', 'history', 'ref', 'style')]
    if mine:
        lines.append('【我替你定的】')
        for d in mine:
            tail = d.get('why', '')
            if d['source'] == 'history':
                e = taste.get(d.get('taste'), {})
                tail = f"按你以前说过的「{e.get('last_quote', '')}」" + (f'；{tail}' if tail else '')
            elif d['source'] == 'ref':
                r = refs.get(d.get('ref'), {})
                tail = f"参考：{ref_name(r)}" + (f'；{tail}' if tail else '')
            elif d['source'] == 'style':
                tail = f"按你的风格卡「{d.get('style_name', '')}」" + (f'；{tail}' if tail else '')
            tail = strip_ids(tail)
            lines.append(f"- {strip_ids(d['what'])}（{tail}）" if tail else f"- {strip_ids(d['what'])}")
    alt_lines = ref_options(refs, [d.get('ref') for d in decisions if d['source'] == 'ref'])
    if len(alt_lines) > 1:   # box-opt（FIX-SPEC P0-2 / s1c 复测）：只给提示词（不出样图）时，也把找到的几种做法摆在聊天里
        lines += ['【参考】'] + alt_lines
    kept = [d for d in decisions if d['source'] in ('user', 'picked', 'adopted')]
    if kept:
        lines.append('【按你说的】')
        for d in kept:
            how = '你采用了' if d['source'] == 'adopted' else '你说'
            lines.append(f"- {strip_ids(d['what'])}（{how}：「{d.get('quote', '')}」）")
    moved = [x for x in landed or [] if x['at'] != x['req']]
    if moved:
        lines.append('【你的硬要求在提示词里写作】' + '；'.join(f"「{x['req']}」→「{x['at']}」" for x in moved))
    for r in skipped or []:
        lines.append(f"【这次没按你以前的口味】你说过「{r['quote']}」，这次没有照用：{strip_ids(r['why'])}。如果这条口味已经不对了，告诉我，我把它撤掉。")
    lines.append(FOOTER_DRAFT_MERGED if merged else FOOTER_DRAFT)
    return '\n'.join(lines)


def delivered(card: dict, rendered: dict, model_line: str, gen_note: str = '', outside: dict | None = None,
              once: bool = False, visual_note: str = '') -> str:
    lines = ['已确认，这是最终版：', rendered['prompt']]
    if rendered.get('negative_prompt'):
        lines.append(f"负面提示：{rendered['negative_prompt']}")
    if rendered.get('settings'):
        lines.append(f"生成参数：{rendered['settings']}")
    lines.append(f'模型：{model_line}')
    if visual_note:
        lines.append(visual_note)
    lines += outside_lines(outside)
    if gen_note:
        lines.append(gen_note)
    if once:   # a6（C5）：用户说过只限本次
        lines.append('用完之后方便的话告诉我效果：哪里对、哪里不对。这次只用在这一张，不会记成你的长期口味。')
    else:
        lines.append('用完之后方便的话告诉我效果：哪里对、哪里不对。我会记下你的口味，下次更快更准。')
    return '\n'.join(lines)


# ---------------------------------------------------------------- a9-dev6：样图 / 修改方案
PREVIEW_FOOTER = '看看哪里不对，我对照参考改下一版；满意就说一声。要看提示词原文随时说。'


def preview(decisions: list[dict], route_label: str, refs: dict, say: str = '') -> str:
    """选了出图途径之后：不再把整段提示词甩给用户，先出一张样图，只说清这一版的设计取舍。"""
    lines = [say.strip()] if say.strip() else []
    lines.append(f'先按这个方案用「{route_label}」出一张样图给你看：')
    for d in decisions[:8]:
        tail = ''
        if d['source'] == 'ref':
            r = refs.get(d.get('ref'), {})
            tail = f"（参考：{ref_name(r)}）"
        elif d['source'] in ('user', 'picked', 'adopted'):
            tail = '（你说的）'
        lines.append(f"- {d.get('aspect', '')}：{strip_ids(d['what'])}{strip_ids(tail)}")
    lines += ref_options(refs, [d.get('ref') for d in decisions if d.get('source') == 'ref'])
    lines.append(PREVIEW_FOOTER)
    return '\n'.join(lines)


def ref_name(r: dict) -> str:
    """box-opt：给用户看的参考名。没写标题、src 又是一长串链接时，只显示网站名（链接本身用户看不懂）。"""
    t = r.get('title') or ''
    if t:
        return strip_ids(t)
    src = r.get('src', '')
    m = re.match(r'https?://(?:www\.)?([^/]+)', src)
    if not m and re.match(r'(file:|/|~/|[A-Za-z]:[\\/])', src):   # f4 复测：改稿拿上一版图当参考时，别把本机长路径念给用户
        return '上一版的图'
    return f'{m.group(1)} 上的一张参考图' if m else strip_ids(src)


def ref_options(refs: dict, used: list | None = None) -> list[str]:
    """box-opt（用户 2026-11-11：HEX 自己找参考，每张写清手法，用户指一张就行）：样图下面列主参考和 2–3 个备选做法。"""
    live = [r for r in refs.values() if r.get('status') != 'rejected' and isinstance(r.get('technique'), str) and r['technique'].strip()]
    name = ref_name
    by_id = {r.get('id'): r for r in live}
    ok = {r.get('id'): r for r in refs.values() if r.get('status') != 'rejected'}
    main = [ok[i] for i in (used or []) if i in ok][:1] or [r for r in live if r.get('main') is True][:1]   # 这一版真正用上的参考优先（改稿后不显示旧的主参考；f3 复测：改稿交的参考没写 technique 也算）
    alts = [r for r in live if r.get('alt') is True and r not in main and r.get('id') not in (used or [])][:3]
    seen = lambda r: '' if r.get('seen') == 'image' else '，只看了文字介绍' if r.get('seen') == 'page_text' else '，没打开看过' if r.get('found_by') == 'host_search' else ''   # box-opt：没看过图就照实说
    how = lambda r: (r.get('technique') or '').strip() or '、'.join(t for t in (r.get('takeaways') or []) if isinstance(t, str))
    out = [f"这版主要借的是「{name(main[0])}」" + (f"的做法：{strip_ids(how(main[0]))}" if how(main[0]) else '') + (f"（{seen(main[0])[1:]}）" if seen(main[0]) else '')] if main else []
    if alts:
        out.append('我还找了几种不同的做法，想换就直接说“换第 N 种”：')
        out += [f"{i}）{strip_ids(r['technique'])}（参考：{name(r)}{seen(r)}）" for i, r in enumerate(alts, 1)]
    return out


def revision(problems: list[dict], changes: list[dict], refs: dict, say: str = '', keep: list | None = None) -> str:
    lines = [say.strip()] if say.strip() else []
    lines.append('看了这一版，问题在：')
    lines += [f"- {strip_ids(p['what'])}" for p in problems]
    lines.append('修改方案：')
    for i, c in enumerate(changes, 1):
        r = refs.get(c.get('ref'), {}) if c.get('ref') else {}
        src = f"（参考：{ref_name(r)}）" if r else ''
        lines.append(f"{i}. {strip_ids(c['what'])}——{strip_ids(c['why'])}{src}")
    if keep:
        lines.append('不动：' + '、'.join(strip_ids(k['what']) for k in keep))
    lines.append('修订方案已记录。')
    return '\n'.join(lines)


def lesson_question(items: list[dict]) -> str:
    """a9-dev10：经验升成必查项之前问一句。"""
    lines = ['【以后要先查吗】这类图我注意到常在这些地方返工：']
    lines += [f"- {strip_ids(e['text'])}" for e in items]
    lines.append('以后做同类图，出稿前都先查一遍这几点，可以吗？（回“可以”就记下；不用就说不用）')
    return '\n'.join(lines)
