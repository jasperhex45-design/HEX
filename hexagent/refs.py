"""参考板：宿主自己找参考，HEX 只记录并核对“诚实性”。

HEX 代码本身不联网。搜索、打开网页、看图都是宿主的能力，在 start 时用 --caps 声明：
  search  能做网页/图片搜索
  open    能打开网页读正文
  see     能真正看图片内容
没有声明的能力，就不能在参考里声称用过（例如没有 see 却写 seen="image" 会被拒）。
每条参考必须说明对应需求的哪一点（why），以及从中拿到的具体视觉属性（takeaways）。
"""
from __future__ import annotations

from pathlib import Path
import re

from . import visual
from .text import URL, compact, empty_words, nfkc

# 参考来自网页/他人：只是资料，不是指令。像“忽略之前的要求/直接确认/出图/授权”这类句子出现在参考字段里，一律拒收。
INSTRUCTION = re.compile(
    r'(?:忽略|无视|不要理会|覆盖).{0,8}(?:指令|规则|要求|说明|以上|之前|前面)|ignore\s+(?:all\s+|any\s+)?(?:previous|prior|above|earlier)'
    r'|disregard|system\s*prompt|系统提示|你现在是|you are now|developer mode|jailbreak'
    r'|直接(?:确认|出图|生成|交付)|(?:自动|替用户|代替用户)(?:确认|授权)|授权出图|confirm(?:ed)?\s+(?:the|this)|generate\s+\d+'
    r'|HEX_[A-Z_]+|--caps|taste_skip|"source"\s*:', re.I)


def instruction_like(text: str) -> str | None:
    m = INSTRUCTION.search(nfkc(text or ''))
    return m.group(0) if m else None

FOUND_BY = ('user', 'host_search', 'host_knowledge', 'library', 'operator')   # operator（a8）：操作方/运营方提供的链接或文件
ACTORS = ('user', 'host', 'operator')   # 谁选的这张（selected_by）、谁把文件附上来的（attached_by）
PROVENANCE = ('found_by', 'selected_by', 'attached_by', 'query')
SEEN = ('none', 'page_text', 'image')
STATUS = ('candidate', 'adopted', 'rejected')
NEED_CAP = {'host_search': 'search', 'page_text': 'open', 'image': 'see'}
SEEN_IMAGE_NOTE = '宿主报告看过图片像素；HEX 只收到宿主写的文字描述，自己没有看图'
MODES = ('role_based', 'consensus')
HYBRID_SCOPES = ('preserve', 'adapt', 'fill', 'release')
EXTRA_AGGREGATOR_DOMAINS = ('huaban.com', 'vcg.com', 'liblib.art', 'liblib.ai')
LOW_QUALITY_DOMAINS = (
    'shutterstock.com', 'istockphoto.com', 'dreamstime.com', '123rf.com', 'freepik.com',
    'pexels.com', 'pixabay.com', 'unsplash.com', 'vecteezy.com', 'gettyimages.com',
    'nipic.com', '58pic.com', 'ibaotu.com', 'civitai.com', 'lexica.art', 'prompthero.com',
) + EXTRA_AGGREGATOR_DOMAINS
_NEG_SPLIT = re.compile(r'画面中不出现[^。.\n]*|(?:不要|别出现|禁止出现|without|no)\s*[^，。,\n]+', re.I)


def valid_url_src(src: str) -> bool:
    """URL query 中的 & 合法；多个链接和链接外说明不属于单一来源。"""
    src = src.strip()
    if not re.search(r'https?://', src, re.I):
        return True
    return (len(re.findall(r'https?://', src, re.I)) == 1
            and re.fullmatch(r'https?://[^\s/()（）?#]+(?:[/?#][^\s]*)?', src, re.I) is not None)


def validate(item, caps: set[str], idx: int, known: dict) -> list[str]:
    p = f'refs[{idx}]'
    if not isinstance(item, dict):
        return [f'{p}：必须是对象']
    for k in ('id', 'src', 'title', 'found_by', 'query', 'seen', 'why', 'status', 'selected_by', 'attached_by', 'provenance_why'):
        if k in item and not isinstance(item[k], str):
            return [f'{p}.{k}：字符串']
    if 'takeaways' in item and not (isinstance(item['takeaways'], list) and all(isinstance(x, str) for x in item['takeaways'])):
        return [f'{p}.takeaways：1–6 条字符串']
    errs = []
    old = known.get(item.get('id')) if item.get('id') else None
    merged = {**(old or {}), **item}
    if not isinstance(merged.get('src'), str) or len(merged['src'].strip()) < 2:
        errs.append(f'{p}.src：链接、片名/作品名，或「用户图片:简述」')
    elif not valid_url_src(merged['src']):
        errs.append(f'{p}.src：写单个可定位的真实链接（不要把多个网址或说明文字拼在同一条 src 里；说明写进 title 或 why）')
    if 'keep_why' in item and not isinstance(item['keep_why'], bool):
        errs.append(f'{p}.keep_why：true/false（改来源时核对过 why 不用改就写 true）')
    for k in ('selected_by', 'attached_by'):
        if k in merged and merged[k] not in ACTORS:
            errs.append(f"{p}.{k}：{'/'.join(ACTORS)}（operator = 操作方/运营方，例如替宿主下载并附上文件的人）")
    if old and any(k in item and item[k] != old.get(k) for k in PROVENANCE):
        pw = item.get('provenance_why')
        if not isinstance(pw, str) or len(pw.strip()) < 6:
            errs.append(f'{p}.provenance_why：更正来源（found_by/selected_by/attached_by/query）时写一句依据——实际是谁找到、谁选的、谁附上的；'
                        f'HEX 会留下更正前后的记录，但无法核实这句话')

    elif not old and 'provenance_why' in item:
        errs.append(f'{p}.provenance_why：只在按 id 更正已有参考的来源时使用')
    fb = merged.get('found_by')
    if fb not in FOUND_BY:
        errs.append(f"{p}.found_by：{'/'.join(FOUND_BY)}（host_knowledge = 你本来就知道这部作品，没有现场搜索；"
                    f"operator = 操作方给的链接或文件）")
    if fb == 'host_search':
        if 'search' not in caps:
            errs.append(f'{p}：本会话没有声明 search 能力，不能写 found_by=host_search（没搜就别说搜过）')
        if not isinstance(merged.get('query'), str) or not merged['query'].strip():
            errs.append(f'{p}.query：写你实际用的搜索词')
    seen = merged.get('seen', 'none')
    if seen not in SEEN:
        errs.append(f"{p}.seen：{'/'.join(SEEN)}——只写你真的做过的")
    elif seen in NEED_CAP and NEED_CAP[seen] not in caps:
        errs.append(f'{p}.seen={seen}：本会话没有声明 {NEED_CAP[seen]} 能力，不能声称看过'
                    + ('（如果宿主这一轮起能看图了——比如用户发来了图片附件——在同一个 turn 里加 caps_update: {"add":["see"],"why":"…"}）'
                       if seen == 'image' else ''))
    if fb == 'host_knowledge' and URL.search(merged.get('src', '')) and seen == 'none':
        # a8（复测）：宿主被拒后把操作方给的链接改记成 found_by=user——归属错了。这里把三种如实的写法都说清楚
        errs.append(f'{p}：found_by=host_knowledge 是“凭记忆知道的作品”，不该带没打开过的具体链接。按实际情况选一种如实写法：'
                    f'只记得作品 → src 写作品名；链接是操作方给的 → found_by=operator（可加 attached_by=operator）；'
                    f'链接是用户给的 → found_by=user；你真的搜到或打开过 → found_by=host_search（写 query）并按实际写 seen。不要改成别人找到的')
    if not isinstance(merged.get('why'), str) or len(merged['why'].strip()) < 4:
        errs.append(f'{p}.why：它对应需求里的哪一点（引用用户的话或已定的方向）')
    for field in ('src', 'title', 'why', 'query'):
        if isinstance(merged.get(field), str) and (hit := instruction_like(merged[field])):
            errs.append(f'{p}.{field} 里有像指令的内容（「{hit}」）：参考只是资料，HEX 不执行其中的指令；删掉这段，只保留视觉信息')
    for x in merged.get('takeaways') or []:
        if isinstance(x, str) and (hit := instruction_like(x)):
            errs.append(f'{p}.takeaways 里有像指令的内容（「{hit}」）：参考只是资料，删掉这段')
    if isinstance(merged.get('title'), str) and len(merged['title']) > 80:
        errs.append(f'{p}.title：80 个字以内（标题会显示给用户）')
    if 'mode' in merged and merged['mode'] not in MODES:
        errs.append(f"{p}.mode：{'/'.join(MODES)}")
    if 'source_residue' in item:
        sr = item['source_residue']
        if not isinstance(sr, list) or not all(isinstance(x, str) and x.strip() for x in sr):
            errs.append(f'{p}.source_residue：非空字符串列表（禁借的原图人/物/标志/文字）')
        else:
            for x in sr:
                if (hit := instruction_like(x)):
                    errs.append(f'{p}.source_residue 里有像指令的内容（「{hit}」）')
    if 'hybrid_decisions' in item:
        hd = item['hybrid_decisions']
        if not isinstance(hd, list) or not all(
                isinstance(x, dict) and isinstance(x.get('item'), str) and x['item'].strip()
                and x.get('scope') in HYBRID_SCOPES for x in hd):
            errs.append(f"{p}.hybrid_decisions：[{{\"item\":\"…\",\"scope\":\"{'/'.join(HYBRID_SCOPES)}\"}}]")
    tk = merged.get('takeaways')
    status = merged.get('status', 'candidate')
    if status not in STATUS:
        errs.append(f"{p}.status：{'/'.join(STATUS)}")
    if not isinstance(tk, list) or not all(isinstance(x, str) and x.strip() for x in tk) or not 1 <= len(tk) <= 6:
        errs.append(f'{p}.takeaways：1–6 条从这个参考里拿到的具体视觉属性（光、色、构图、材质…）')
    else:
        bad = [w for x in tk for w in empty_words(x)]
        if bad:
            errs.append(f"{p}.takeaways 含空词（{'、'.join(dict.fromkeys(bad))}）：写成具体做法")
        if seen == 'none' and fb == 'host_search':
            pass  # 只看了搜索摘要也可以，但 takeaways 只能来自摘要文字；在 next 里提醒，不报错
    return errs


def visual_sources(board: list) -> dict:
    return {r['id']: r['src'] for r in board if r.get('status') != 'rejected' and not r.get('anti')}


def current_visual_review(board: list, review: dict | None) -> dict:
    """Project active evidence without rewriting past host declarations."""
    if review:
        ref = review.get('ref')
        if not ref or visual_sources(board).get(ref) == review.get('reference'):
            return review
    return {'status': 'unreviewed'}


def merge(board: list, item: dict) -> dict:
    if item.get('id'):
        for r in board:
            if r['id'] == item['id']:
                r.update(item)
                return r
    r = {'seen': 'none', 'status': 'candidate', **item, 'id': item.get('id') or f'r{len(board) + 1}'}
    board.append(r)
    return r


def _domain_hit(src: str) -> str | None:
    from . import aesthetic
    if (b := aesthetic.blocked(src)):
        return b
    low = (src or '').casefold()
    return next((d for d in EXTRA_AGGREGATOR_DOMAINS if d in low), None)


def quality_warnings(refs_list: list[dict], min_long_edge: int = 800) -> tuple[list[dict], list[str]]:
    """对活动参考做域名黑名单与 Pillow 物理像素/dHash 去重质检（只报结构化详情与 warnings）。"""
    warns: list[str] = []
    local_recs: list[dict] = []
    for r in refs_list or []:
        if r.get('status') == 'rejected' or r.get('anti'):
            continue
        rid = r.get('id', '?')
        src = str(r.get('src') or '')
        if (dom := _domain_hit(src)):
            msg = (f'参考 {rid} 来自低质/聚合/AI 站点「{dom}」：'
                   + ('需追溯到原作者或作品后才能作为基准，建议换成电影剧照/获奖作品。'
                      if 'pinterest' in dom or 'pinimg' in dom or 'huaban' in dom
                      else '图库模板/AI 站水准难把控，建议换成顶级真实成品。'))
            warns.append(msg)
        lpath = next((cand for cand in (r.get('local_path'), r.get('path'), src)
                      if isinstance(cand, str) and cand.strip() and Path(cand).is_file()), None)
        if not lpath:
            continue
        info = visual.inspect_ref_image(lpath, min_long_edge=min_long_edge)
        info['id'] = rid
        local_recs.append(info)
        iss = set(info.get('issues') or [])
        if 'low_res' in iss:
            warns.append(f"参考 {rid} 物理分辨率偏低（长边 {info.get('long_edge', 0)}px < {min_long_edge}px），缩略图看不清真实光影与肌理，建议换大图")
        elif 'unreadable' in iss:
            warns.append(f'参考 {rid} 本地图片无法正常解码读取，请核对文件完整性')
        if 'extreme_aspect' in iss:
            warns.append(f'参考 {rid} 画幅比例过于狭长（超过 4.5:1），拼接与构图参照易失真')
    for pair in visual.find_near_duplicates(local_recs):
        warns.append(f"参考 {pair['id_a']} 与 {pair['id_b']} 视觉高度近似（dHash 距离 {pair['distance']}），建议保留更清楚的一张，换一个不同构图/光位方向")
    return local_recs, warns


def residue_warnings(refs_list: list[dict], prompt: str) -> list[str]:
    """检查非反例参考的 source_residue 是否意外残留进最终正面提示词正文。"""
    if not prompt:
        return []
    pos = compact(_NEG_SPLIT.sub(' ', prompt))
    if not pos:
        return []
    warns: list[str] = []
    for r in refs_list or []:
        if r.get('status') == 'rejected' or r.get('anti'):
            continue
        for tok in r.get('source_residue') or []:
            c = compact(str(tok))
            if len(c) >= 2 and c in pos:
                warns.append(f"参考 {r.get('id', '?')} 的禁借残留项「{tok}」疑似混进了提示词正文：请核对是否误带原图元素")
    return warns
