"""Harness（a9-dev9）：HEX 掌握流程和循环，宿主只执行工单。

用户的方向（2026-11-10）：接进 Codex 之后它总是自由发挥，而且发挥得不好。问题不在自由，而在没人管质量。
所以换一种分工：
  - 以前：开工时给宿主 29 条规则 + 一份长说明，每轮给一句“建议”，宿主自己决定怎么做；
  - 现在：每次返回一张工单（order）——只有一件事、要交什么、交回来按什么标准验；宿主照单做完交回，HEX 验过再派下一张。
三个循环都在 HEX 手里：
  1. 出稿自检：每版草稿要对照这次的检查项逐条指出“提示词里哪一句做到了”，HEX 核对那一句真的在提示词里；
  2. 看图自检：样图出来先自己看一遍，不合格就自己改一版再给用户（有次数上限）；
  3. 经验：被改过的地方记进经验库，下次同类任务变成出稿前的检查项（见 lessons.py）。
HEX 仍然不联网、不读密钥、不看图：判断由宿主做，HEX 定标准、核对能核对的、控制次数。
HEX_HARNESS=0 回到 dev8 的“建议”模式（重放旧记录、旧测试用）。
"""
from __future__ import annotations

import os
from pathlib import Path
import re

from . import aesthetic, composer, craft, dissect, lessons, models, phrases, refs, store, uses, visual
from .text import bigrams, compact, empty_words, quote_in

WAITISH = ('wait', 'wait_or_redirect', 'deliver')
DRAFTISH = ('draft', 'revise', 'ask_or_draft', 'directions_or_draft', 'auto_redo')

CONTRACT = [
    '你是执行者，HEX 是调度：每次返回里的 order 是你现在唯一要做的事。照 order.goal 做，按 order.submit 交回 hex_turn，不要多做，也不要跳步。',
    '返回里有 user_text 就原样发给用户（不改写、不补充）。然后看 order：order.wait=true 就停下等用户；否则不用等用户，立刻做 order。',
    '用户每说一句话，下一次 hex_turn 的 user 字段逐字粘贴他的原话；这句话是什么意思由你判断，写进 intent。',
    '被退回（ok=false）：只改 errors 里说的地方，其余原样重交。这是 HEX 在验收，不要绕开，也不要自己另起一套做法。',
    '只写你真的做过的：没搜过不写搜过，没看图不写看过；自检里指的那一句必须真的在提示词里。',
    '字段怎么写不确定时再调用 hex_guide；order 里没让你做的事（多问问题、多给方案、贴提示词原文）一律不做。',
]

GENERIC_RUBRIC = ['视觉重点：第一眼看哪里，其余怎么让位', '主体：主体是什么、占多大、在画面哪里，为什么这样放']
IMAGE_EXTRA = [('i-req', '用户明说的要求，图里都做到了'), ('i-flaw', '没有明显瑕疵：多余或错乱的文字、畸形的手或结构、主体走样')]
FIGTYPE_CHECK = ('图文前后：每个字组能否一句话说出所在面、与人谁前谁后？大字印在头发或皮肤表面上直接失败（五官或脸部像素未改不能当作通过）。图字咬合不是默认，也不一律禁止前景字或人物旁的字；不要把标题缩成看不清的角标')

# box-opt（用户 2026-11-11：自检要具体比较手、头、道具的大小；明显比例错就是不过，不能写“未确定”）
P_CHECKS = ('p-head', 'p-hand', 'p-prop', 'p-light')
P_HOW = '——写出你实际拿来比较的两样东西和大小关系（例如“刀身约等于两个前臂长”“手掌比脸短一点”）；看不清写 unknown 并说明遮挡或证据缺口'
COMPARE = re.compile(r'≈|比|约|倍|差不多|相当|一样|等于|对得上|接近|超过|不到|大于|小于|分之|只有|头身|长度|高度|粗细|直径|朝|方向|[长短大小粗细]')
HEDGE = re.compile(r'未确定|不确定|无法判断|无法确认|难以判断|不好判断|不好说|看不清|看不出|待确认|待定')
TEXT_CHECK = '画面里的每一处文字都来自用户原话；用户没给的（品牌名、产品标签、日期、英文店名）一个都不加——编出来的字会被当成真信息'   # box-opt：o4 蜡烛标签、b2 BANSHAN COFFEE
# 观察真值独立于本轮修复预算；cannot_judge 保留为旧输入的 unknown 别名。
STATUS = ('pass', 'fail', 'unknown', 'cannot_judge')
NUMBERISH = re.compile(r'\d|[一二两三四五六七八九十半]|倍|≈|分之')
PERSPECTIVE_BASIS = re.compile(r'近大远小|离镜头|靠近镜头|贴近镜头|前景|广角|透视参照|比.{0,6}更近')
ACTION_CHECK = '主题动作一眼读得出来（看书 ≠ 打瞌睡，拔刀 ≠ 端着刀）：写出你看到的动作和眼神，机位景别和草稿写的一致吗'
SLEEPY = re.compile(r'闭(?:着|合|眼)|眯成一条线|打瞌睡|睡着|像在睡')
# box-opt（s1 复测：刀佩反了自检没查出来）：人物手持/佩戴道具时，朝向和挂法是必查项
GEAR = re.compile(r'刀|剑|枪|弓|盾|伞|书|杯|手机|相机|球拍|吉他|琴|麦克风|话筒|扇子|画笔|武器|katana|sword|umbrella|book|cup|phone', re.I)
SWORD = re.compile(r'刀|剑|katana|sword', re.I)
LEFTY = re.compile(r'左撇子|左手拔|左手持|右腰|反手|逆手')
GEAR_CHECK = ('道具的朝向和挂法：佩在身体哪一侧、刀鞘/刀刃/杯口/书页朝哪、哪只手握、手从哪个方向握——写出你看到的'
              '（例如“刀佩左腰、刃朝上、右手横过身体握柄、左手扶鞘口”“右手拿书、书页朝向她”），和常识、草稿写的一致吗')
GEAR_SIDE = re.compile(r'[左右]|双手|两手|两只手|\bleft\b|\bright\b|both hands', re.I)   # 审核 night2：「双手捧杯」、英文 note 写清了手，不该被拒
GEAR_HAND = re.compile(r'[左右双两]手|手|hand', re.I)
SWORD_WRONG = re.compile(r'(?:佩|挂|插|别)(?:在)?(?:身体)?右(?:侧|边)?腰|右腰(?:佩|挂|插)|刀鞘在右|左手(?:握|抓|拔)(?:住)?(?:刀)?柄'
                         r'|\bright hip\b|\bleft hand (?:on|grips?|gripping|holds?|holding) (?:the )?(?:hilt|grip|handle)', re.I)
GEAR_NEG = re.compile(r'不是|并非|并不|没有|没|不在|而非|而不是|\bnot\b|n\'t\b|\bnever\b', re.I)
OTHER_GEAR = re.compile(r'伞|杯|书|手机|相机|球拍|吉他|琴|麦克风|话筒|扇|画笔|umbrella|cup|book|phone', re.I)


def sword_wrong(note: str) -> bool:
    """审核 night2：按小句判——否定句（「不是佩在右腰」）、说的是别的道具的小句（「左手握柄撑伞」）不算刀挂错。"""
    for cl in re.split(r'[，,。；;、（）()!！?？]|\band\b|\bbut\b', note):
        if not SWORD_WRONG.search(cl) or GEAR_NEG.search(cl):
            continue
        if OTHER_GEAR.search(cl) and not SWORD.search(cl):
            continue
        return True
    return False


def subjective(it: dict) -> bool:
    return it['id'] == 'i-feel' or bool(re.search(r'口味|感觉', it.get('check', ''))) and not it['id'].startswith(('p-', 'i-', 'k'))


def _ratio_errors(cid: str, note: str) -> list[str]:
    """比例项写了数字时，按常识范围核一下（例如 拳宽 > 0.8 头宽、前臂 > 1.5 头长 就是错）。"""
    out = []
    for rx, lim, what in ((r'拳[头宽]*\s*[≈约为大概是]*\s*([0-9.]+)\s*(?:个)?头', 0.8, '拳宽超过 0.8 个头宽'),
                          (r'前臂[长]*\s*[≈约为大概是]*\s*([0-9.]+)\s*(?:个)?头', 1.5, '前臂超过 1.5 个头长'),
                          (r'手[掌]*[长]*\s*[≈约为大概是]*\s*([0-9.]+)\s*(?:个)?(?:头|脸)', 1.2, '手长超过 1.2 个脸长')):
        m = re.search(rx, note)
        if m:
            try:
                if float(m.group(1)) > lim:
                    out.append(what)
            except ValueError:
                pass
    return out


MAX_FIX = 3   # 一次最多改这么多处：改多了分不清哪一处起了作用，也容易把已经成立的部分改坏

# 参考分工（a9-dev10 第三阶段）：每张参考只负责一层，写明不借什么
REF_ROLES = ('身份', '构图', '色光', '材质', '媒介', '版式', '情绪')
REF_USES = ('inspiration', 'execution')

# 去标签检查：这些效果要有场景里的来源（用户说过、vision 里写了、或者某条决定说明了它从哪来）
EFFECTS = [('雾/烟/霾', r'雾|烟雾|霾|haze|\bfog|\bmist|\bsmoke'),
           ('体积光/光束', r'体积光|丁达尔|光束|god ?rays?|volumetric|light shafts?|crepuscular'),
           ('镜头光晕', r'镜头光晕|眩光|lens flare|\bflares?\b'),
           ('浅景深/焦外虚化', r'浅景深|焦外|背景虚化|散景|bokeh|shallow (?:depth of field|focus)|depth of field'),
           ('轮廓光', r'轮廓光|边缘光|rim ?light'),
           ('霓虹', r'霓虹|\bneon'),
           ('胶片颗粒/光晕', r'胶片颗粒|颗粒感|film grain|halation'),
           ('相机/胶片型号', r'\bARRI\b|\bAlexa\b|Leica|Hasselblad|Kodak|Portra|Cinestill|\b\d{2,3} ?mm\b|\bf/\d')]

STEPS = {
    'understand': ('读懂用户这句话：已经说清的记下来，会改变画面但没说清的列出来', 'brief {set, unclear}'),
    # a9-dev11（N1）：替换 dev10 的 one_direction——第一版之前先问，最多两轮
    'ask_first': ('第一版之前先问：问清模型（用什么出图）和最影响画面的关键决定；一轮最多 3 问，选项写成看得见的差别，允许自由回答', 'ask'),
    'ask_range': ('风格范围还没有：问一轮（最多 3 问，给看得见差别的选项）；你已经能判断就直接给 2–4 个方向', 'ask 或 directions'),
    'ask_or_draft': ('还有会改变画面的缺口：能合理默认就直接出稿并披露；推不出来的合并成一轮问', 'ask 或 draft'),
    'research': ('按 research_plan 去找 2–4 个真正对得上需求的参考，每个写出拿得走的具体做法', 'refs'),
    'directions_or_draft': ('给 2–4 个看得见差别的方向让用户挑；用户已经说得很具体就直接出稿', 'directions 或 draft'),
    'wait_or_redirect': ('用户回应了方向：选了就记下并细化；都不要就换一批真正不同的', 'pick + directions（1 个）或 directions'),
    'draft': ('出一版草稿：按 model_card 的写法写提示词，并对照 rubric 逐条自检', 'draft（含 selfcheck）'),
    'revise': ('按用户最新的话出新一版草稿，并对照 rubric 逐条自检', 'draft（含 selfcheck）'),
    'answer': ('用户在提问：回答他；需要改稿再出新稿', 'say 或 draft'),
    'resolve': ('把 candidates 里还没归类的“不要…”归类：画面要求还是流程说法', 'brief.classify'),
    'generate_preview': ('用 generation.ticket 出一张样图（prompt 原样交给出图途径），出完记回执', 'outcome'),
    'record_outcome': ('工单已经发了：执行后记回执', 'outcome'),
    'retry_once_or_rework': ('样图被拦：原样再试一次；再被拦就改写或换途径', 'outcome 或 revision'),
    'rework_blocked': ('同一版被拦多次：不要再原样重试，按 help 改写成新的一版', 'revision，然后 draft'),
    'inspect': ('先别把图发给用户：自己看一遍这张样图，对照 image_rubric 逐项判断，决定给用户看还是自己先改一版', 'inspect {checks, verdict}'),
    'auto_redo': ('样图没过你自己的检查：针对 problems 直接改一版（不用问用户，也不用先给修改方案）', 'draft（含 selfcheck）'),
    'critique_research_plan': ('用户看过图、说了看法：按 steps 看图诊断、针对问题找参考、给修改方案', 'refs + revision'),
    'review_or_revise': ('用户在说效果：记下他的评价；要改就出新稿', 'review 或 draft'),
    'learn': ('用户在反馈效果：长期口味写进 learn；要改就出新稿', 'learn / review 或 draft'),
    'wait': ('把 user_text 原样发给用户，然后停下等他回复', ''),
    'deliver': ('把 user_text 原样发给用户，然后停下', ''),
}


def on() -> bool:
    return os.environ.get('HEX_HARNESS') != '0'


def task_key(s: dict) -> tuple[str, str]:
    """这次任务属于哪一类：（用途 id，模型 id）。经验按这个归类。"""
    a = s['aspects']
    val = lambda k: str((a.get(k) or {}).get('value', ''))
    u = uses.match(val('用途'), s['brief'])
    mid = val('模型') or (s.get('route') or {}).get('model') or ''
    card = models.resolve(mid) if mid else None
    return (u['id'] if u else 'any'), (card['id'] if card else 'generic')


CARRIERS = ('人物', '物件', '环境', '图形', '字体')
CINEMATIC = re.compile(r'电影|剧照|镜头感|大片|cinematic|film still', re.I)
CONCEPT_USES = ('poster', 'kv')
# 文化题材分级（来自 Culture Fragment Poster Engine 的做法）：神圣的经文、完整神像、法器默认不直接当装饰用
SACRED = re.compile(r'佛像|菩萨|观音|罗汉|唐卡|经文|经幡|梵文|藏文|咒|曼陀罗|坛城|法器|转经|神像|神龛|佛龛|清真寺|古兰经|十字架|圣经|圣像|'
                    r'祭祀|图腾|萨满|thangka|mandala|buddha|bodhisattva|scripture|mantra|deity|quran|crucifix|icon of', re.I)
SACRED_CHECK = ('文化元素：经文、完整神像、法器这类神圣元素没有被当装饰直接用——只借它的结构、节奏、色彩关系；'
                '确实要出现的，说清它是什么、在这里怎么用才得体')


def sacred(s: dict) -> bool:
    said = ' '.join(m['text'] for m in s['messages'] if m['role'] == 'user')
    v = s.get('vision') or {}
    return bool(SACRED.search(said + ' ' + v.get('line', '') + ' ' + v.get('moment', '')))


def vision_needs(s: dict) -> dict:
    """这次的 vision 除了基本三项，还要哪几项：海报/主视觉要说概念载体，电影感要说故事瞬间。"""
    a = s['aspects']
    val = lambda k: str((a.get(k) or {}).get('value', ''))
    said = ' '.join(m['text'] for m in s['messages'] if m['role'] == 'user')
    use = task_key(s)[0]
    return {'carrier': use in CONCEPT_USES, 'moment': bool(CINEMATIC.search(said + ' ' + val('风格')))}


VISION_SHAPE = ('vision：{"feeling":"看的人第一眼该有什么感觉（具体，不是“高级/好看”）",'
                '"line":"一句话视觉定位：用什么画面做到这个感觉",'
                '"lock":[{"what":"不能动的","quote":"用户原话"} 或 {"what":"…","why":"用户没说、但偏了代价大，先锁住"}],'
                '"vary":[{"what":"可以在范围内调的","range":"范围"}],"explore":[{"what":"放开发挥的（最多 2 项）"}],'
                '"carrier":"海报/主视觉：人物/物件/环境/图形/字体，哪个承担核心概念",'
                '"moment":"要电影感时：前因 → 当下的动作 → 接下来会发生什么"}')


USER_LOCK_CAP = 30   # dev11 N3（Q3）：用户原话的锁不限 5 条，只设安全上限
HEX_LOCK_MAX = 5     # 宿主/HEX 替用户锁的（写 why）仍是 5 条 × 60 字


def check_vision(v, s: dict, said: str) -> tuple[list[str], dict]:
    """a9-dev10：出第一版之前，宿主先把对需求的理解写成 vision。HEX 核对引用、空话和必填项；判断由宿主做。"""
    if not isinstance(v, dict):
        return [VISION_SHAPE], {}
    errs = []
    txt = lambda k: v.get(k).strip() if isinstance(v.get(k), str) else ''
    for k, n, label in (('feeling', 6, '情绪目标'), ('line', 8, '一句话视觉定位')):
        if len(compact(txt(k))) < n:
            errs.append(f'vision.{k}：写清{label}（至少 {n} 个字）')
        elif (ew := empty_words(txt(k))) and len(compact(txt(k))) < 20:
            errs.append(f"vision.{k}：只有「{'、'.join(ew)}」这类空词——写成看得见的感觉或画面")
    lock, fmt_warns = [], []
    for i, x in enumerate(v.get('lock') or []):
        if not isinstance(x, dict) or len(compact(str(x.get('what', '')))) < 2:
            errs.append(f'vision.lock[{i}]：{{"what":"不能动的","quote":"用户原话"}} 或 {{"what":"…","why":"为什么先锁住"}}')
        elif isinstance(x.get('quote'), str) and x['quote'].strip():
            if any(y['by'] == 'user' and compact(y['quote']) == compact(x['quote']) for y in lock):
                continue   # dev11 N3e：宿主交了两条原话相同的锁，只留一条（不然 rubric 多一项）
            if not quote_in(x['quote'], said) and os.environ.get('HEX_STRICT') == '1':
                errs.append(f"vision.lock[{i}].quote：「{x['quote'][:20]}」不是用户说过的原话；用户没说的写 why")
            elif not quote_in(x['quote'], said):   # dev14（格式问题只提醒）：原话对不上就按“替用户锁的”记
                lock.append({'what': x['what'].strip()[:60], 'by': 'hex', 'why': f"宿主引的「{x['quote'].strip()[:30]}」不是用户原话"})
                fmt_warns.append(f"vision.lock[{i}].quote：「{x['quote'][:20]}」不是用户说过的原话，已按你替他锁的记（by=hex）")
            else:
                lock.append({'what': x['what'].strip(), 'by': 'user', 'quote': x['quote'].strip()})   # dev11 N3（Q3）：用户原话不截断
        elif len(compact(str(x.get('why', '')))) >= 4:
            lock.append({'what': x['what'].strip()[:60], 'by': 'hex', 'why': str(x['why']).strip()[:80]})
        else:
            errs.append(f'vision.lock[{i}]：用户说的写 quote（原话）；你替他锁的写 why（偏了代价为什么大）')
    if not isinstance(v.get('lock', []), list) or not isinstance(v.get('vary', []), list) or not isinstance(v.get('explore', []), list):
        errs.append('vision.lock / vary / explore：列表')
    vary = [{'what': str(x.get('what', '')).strip()[:60], 'range': str(x.get('range', '')).strip()[:60]}
            for x in (v.get('vary') or []) if isinstance(x, dict) and len(compact(str(x.get('what', '')))) >= 2]
    explore = [str(x.get('what', '')).strip()[:60] for x in (v.get('explore') or []) if isinstance(x, dict) and len(compact(str(x.get('what', '')))) >= 2]
    if len(explore) > 2:
        errs.append('vision.explore：一轮最多放开 2 项（多了改出来分不清是哪一项起的作用），其余先放进 vary')
    if len([x for x in lock if x['by'] == 'hex']) > HEX_LOCK_MAX:   # dev11 N3（Q3）：5 条上限只管替用户锁的，用户原话的锁另算
        errs.append('vision.lock：最多 5 项；锁得太多画面会僵，次要的放进 vary')
    unlock = []
    for i, x in enumerate(v.get('unlock') or []):   # dev11 N3：用户亲口说不用锁了（附原话），才去掉已记下的用户锁
        if not isinstance(x, dict) or not str(x.get('what', '')).strip() or not isinstance(x.get('quote'), str) or not quote_in(x['quote'], said):
            errs.append(f'vision.unlock[{i}]：{{"what":"要去掉的那条锁","quote":"用户说不用锁了的原话"}}——只有用户自己说了才能去掉')
        else:
            unlock.append(x['what'].strip())
    warns = _cap_user_locks(lock) + fmt_warns
    need = vision_needs(s)
    out = {'feeling': txt('feeling')[:120], 'line': txt('line')[:120], 'lock': lock, 'vary': vary, 'explore': explore,
           '_unlock': unlock, '_warnings': warns}   # _unlock/_warnings 由 engine 取走，不进会话
    if need['carrier']:
        if txt('carrier') not in CARRIERS:
            errs.append(f"vision.carrier：海报/主视觉先定由什么承担核心概念：{'/'.join(CARRIERS)}（再定比例和字图结构）")
        else:
            out['carrier'] = txt('carrier')
    if need['moment']:
        if len(compact(txt('moment'))) < 8:
            errs.append('vision.moment：要电影感，先定一个故事瞬间：前因 → 人物正在做的动作 → 接下来会发生什么（不靠“电影感”三个字）')
        else:
            out['moment'] = txt('moment')[:120]
    if aesthetic.on(s):   # dev14：先否掉最常见的拍法，再从用户收藏里借一个意外的点
        ce, c = aesthetic.check_concept(v, s.get('vision'), s)
        if ce and (store.config().get('limits') or {}).get('soft_checks') is True:
            out['_warnings'] += [f'建议（未阻塞）：{msg}' for msg in ce]
            if isinstance(v.get('concept'), str) and v['concept'].strip():
                out['concept'] = v['concept'].strip()[:80]
        else:
            errs += ce
            out.update(c)
    return errs, out


def _cap_user_locks(lock: list) -> list[str]:
    """dev11 N3（Q3）：用户原话的锁超过安全上限时只留前 30 条，多出的告诉宿主（不拒收、不对用户说）。"""
    user = [x for x in lock if x.get('by') == 'user']
    if len(user) <= USER_LOCK_CAP:
        return []
    extra = user[USER_LOCK_CAP:]
    lock[:] = [x for x in lock if not any(x is y for y in extra)]
    return [f"vision.lock：用户原话的锁最多 {USER_LOCK_CAP} 条（安全上限），这几条没记上：" + '、'.join(f"「{x['quote']}」" for x in extra)
            + '。把相近的合并成一条再交。']


def lock_correction(s: dict, text: str, seq: int) -> list[str]:
    """dev11 N3（Q3）：用户的纠正原话当轮进锁定清单（by=user，附原话）。还没有 vision 时先放进 pending_locks，宿主交 vision 时并入。
    不对用户说（Q6）；返回给宿主的提醒（超过安全上限时）。"""
    q = text.strip()
    if q and is_pure_unlock(q):   # dev11 N3c：只有整句都在解锁才跳过；「人物太小了，背景不用保留」照常入锁
        return _unlock_pending(s, q)   # dev11 N3b：还没有 vision 时，用户说某条不用锁了，就从 pending_locks 去掉那条（有 vision 后仍走 vision.unlock）；N3d：解开/并列都告诉宿主
    if not q:
        return []
    pool = s['vision']['lock'] if s.get('vision') else s.setdefault('pending_locks', [])
    if any(x.get('quote') == q for x in pool):
        return []
    warns = []
    if any(x.get('by') == 'user' and len(compact(q)) >= 2 and compact(q) in compact(x.get('quote', '')) for x in pool):
        return []   # box-opt（N3-4）：这句已经整段在一条用户锁里，不重复记（更长的新纠正照常另记一条，见 N3e「红色」/「人物要穿红色外套」）
    old = [x for x in pool if x.get('from') == 'correction' and contradicts(q, x['quote'])]
    for x in old:   # box-opt（N3-3）：同一处、方向相反的新纠正替换旧的（“背景再亮一点” → “背景太亮了，暗一点”）
        pool.remove(x)
    if old:
        warns.append('vision.lock：用户这句「' + q + '」和之前的纠正 ' + '、'.join(f"「{x['quote']}」" for x in old)
                     + ' 说的是同一处、方向相反，HEX 按新的替换了旧锁。')
    else:
        near = [x for x in pool if x.get('from') == 'correction' and same_spot(q, x['quote'])]
        if near:
            warns.append('vision.lock：用户这句「' + q + '」和之前的纠正 ' + '、'.join(f"「{x['quote']}」" for x in near)
                         + ' 可能说的是同一处；两条都留着。要是新的取代了旧的，下次交 vision 时在 unlock 里写旧的那条，quote 引他这句。')
    pool.append({'what': q, 'by': 'user', 'quote': q, 'seq': seq, 'from': 'correction'})
    return warns + _cap_user_locks(pool)


_DIR_PAIRS = ('亮暗', '大小', '多少', '高低', '近远', '冷暖', '浓淡', '宽窄', '粗细', '深浅', '强弱', '快慢', '重轻', '密疏', '满空')
_NOT_SUBJECT = set('太再更很一点些了的要不别把让往得还是也都就吧啊呢嘛儿过头') | set(''.join(_DIR_PAIRS))


def _subjects(text: str) -> set[str]:
    chunks = re.split('[' + re.escape(''.join(sorted(_NOT_SUBJECT))) + r'\s，,。.！!？?；;]+', text)
    return {c[i:i + 2] for c in chunks if len(c) >= 2 for i in range(len(c) - 1)}


def _direction(text: str) -> dict:
    """每组相反词上用户想往哪边走：“太亮了”= 想暗（-1），“亮一点”= 想亮（+1）。"""
    d = {}
    for pair in _DIR_PAIRS:
        n = 0
        for pole, ch in ((1, pair[0]), (-1, pair[1])):
            for m in re.finditer(ch, text):
                over = text[max(0, m.start() - 1):m.start()] == '太' or text[m.end():m.end() + 2] in ('过头', '过了')
                n += -pole if over else pole
        if n:
            d[pair] = 1 if n > 0 else -1
    return d


def contradicts(new: str, old: str) -> bool:
    """box-opt（N3-3）：新纠正和旧纠正说的是同一处（共有主体词）且方向相反（亮↔暗、大↔小…）。"""
    if not (_subjects(new) & _subjects(old)):
        return False
    a, b = _direction(new), _direction(old)
    return any(a[k] == -b[k] for k in a.keys() & b.keys())


def same_spot(new: str, old: str) -> bool:
    return bool(_subjects(new) & _subjects(old))


def _contains(a: str, b: str) -> bool:
    x, y = compact(a), compact(b)
    return len(x) >= 2 and len(y) >= 2 and (x in y or y in x)


def is_pure_unlock(text: str) -> bool:
    """dev11 N3c：整句都在解锁——每个分句要么带解锁词，要么只是「…也行」这类放开的话，且至少一个分句带解锁词。"""
    parts = [p for p in re.split(r'[，,；;。.！!？?\s]+', text) if p]
    return any(phrases.UNLOCK.search(p) for p in parts) and all(phrases.UNLOCK.search(p) or _only_permit(p) for p in parts)   # dev11 N3e：放开的分句里带新要求就不算放开


def _only_permit(p: str) -> bool:
    """dev11 N3e：放开的分句只剩「X 也行/你定」，X 最多 3 个字且不带新要求（「人物要大你定吧」「换成海边也行」不算）。"""
    m = phrases.PERMIT.search(p)
    if not m:
        return False
    rest = compact(p[:m.start()])
    hand_over = re.match(r'你看着办|你定|随便|看着来', m.group(0)) is not None   # box-opt（N3e 待办 1）：交给 HEX 定的说法不限主语长度
    return (hand_over or len(rest) <= 3) and not re.search(r'要|改|换|加|成|一定|必须|不要', rest)


POINTER = set('那这条块个处了吧的也')


def lock_hits(ref: str, locks: list) -> list:
    """dev11 N3c：一句解锁的话、或宿主写的 unlock.what，对得上哪几条用户锁（vision 之前、之后同一个判断）。
    N3d：一个共同两字词就算对上太宽（「不要出现猫爪」会连「不要出现人」一起解开）——改成打分：
    去掉解锁词后和锁的原话/what 互相包含（至少 2 个字）= 1；否则 = 共同两字词数 / 解锁话的两字词数（去掉“那条/这块”这类指代），要过半。
    只返回最高分的那一组（同一原话只算一条）；多于一条是并列，由调用方处理。"""
    r = compact(phrases.UNLOCK.sub('', ref))
    key = {b for b in bigrams(r) if not set(b) & POINTER}
    best, out = 0.0, []
    for x in locks:
        q, w = compact(x['quote']), compact(x['what'])
        if len(r) >= 2 and (r in q or r in w):
            sc = 1.0                                   # 解锁话整段落在这条锁里
        elif len(q) >= 2 and q in r:
            sc = len(q) / len(r)                       # dev11 N3e：锁的原话只占解锁话的一部分——按占比算，短锁（「我家橘猫」）不再直接满分
        else:
            sc = len(key & (bigrams(q) | bigrams(w))) / len(key) if key else 0.0
        if sc <= 0.5 or sc < best:
            continue
        if sc > best:
            best, out = sc, []
        if not any(compact(y['quote']) == q for y in out):
            out.append(x)
    return out


def _quotes(xs: list) -> str:
    return '、'.join(f"「{x['quote']}」" for x in xs)


def _unlock_pending(s: dict, text: str) -> list[str]:
    """dev11 N3b：解锁的话和哪条待并入的纠正说的是同一件事，就去掉那条（N3c：判断统一用 lock_hits）。
    N3d：最高分并列时一条都不删，提醒宿主交 vision 后用 unlock 指明；真解开了也告诉宿主（只回给宿主）。"""
    if s.get('vision'):   # box-opt（N3e 待办 7）：交过 vision 之后的纯解锁话，也提醒宿主写 vision.unlock
        mine = [x for x in s['vision'].get('lock', []) if x.get('by') == 'user']
        hit = lock_hits(text, mine)
        if len(hit) == 1:
            return [f"vision.lock：用户说「{text}」，像是要解开 {_quotes(hit)}——下次交 vision 时在 unlock 里写上（what 写那条原句，quote 引他这句）；HEX 还没解开。"]
        return [f"vision.lock：用户说「{text}」想解锁，但对不上唯一一条用户锁（现有：{_quotes(mine) or '没有'}）；要解开就在下次 vision.unlock 里写明。"] if mine else []
    hit = lock_hits(text, s.get('pending_locks') or [])
    if not hit:   # dev11 N3e：vision 之前的解锁话一条都没对上，也告诉宿主（不对用户说）
        return [f"vision.lock：用户说「{text}」想解锁，但没对上待并入的纠正" + (f"（现有：{_quotes(s['pending_locks'])}）" if s.get('pending_locks') else '（现在没有待并入的纠正）')
                + '；交 vision 时按他的意思处理，需要的话用 vision.unlock 写明。']
    if len(hit) > 1:
        return [f"vision.lock：用户说「{text}」，同时对上了 {_quotes(hit)}，HEX 没解开任何一条；交 vision 之后用 vision.unlock 写明是哪一条（what 写那条的原句，附他这句原话）。"]
    s['pending_locks'] = [x for x in s['pending_locks'] if not any(x is h for h in hit)]
    return [f"vision.lock：已解开用户锁：{_quotes(hit)}"] if hit else []


def keep_user_locks(s: dict, v: dict, unlock: list[str]) -> tuple[list[str], list[str]]:
    """dev11 N3（Q7）：宿主重交 vision 时漏了已记下的用户锁（含纠正），自动补回并提醒宿主，不拒收；
    用户亲口说不用锁了（vision.unlock 附原话）的才去掉。返回 (errors, warnings)。
    N3c：unlock.what 按 lock_hits 匹配（不要求逐字相同）；一条都对不上就拒收并列出现有用户锁的原话；刚解锁的不再补回。"""
    pending = s.get('pending_locks', [])
    old = [x for x in (s.get('vision') or {}).get('lock', []) if x.get('by') == 'user'] + pending
    pool = old + [x for x in v['lock'] if x.get('by') == 'user']
    gone, errs = [], []
    for u in unlock:
        hit = lock_hits(u, pool)
        if not hit:
            now = list(dict.fromkeys(x['quote'] for x in pool))
            errs.append(f"vision.unlock：「{u}」对不上任何一条用户锁；现有用户锁的原话：" + ('、'.join(f"「{q}」" for q in now) or '（没有）')
                        + '。what 写成其中一条里的词或原句。')
        elif len(hit) > 1:   # dev11 N3d：最高分并列——不猜，拒收并列出候选，让宿主写明是哪一条
            errs.append(f"vision.unlock：「{u}」同时对上了 {_quotes(hit)}；what 写成其中一条的原句。")
        gone += hit
    if errs:
        return errs, []   # 不改会话：整轮按拒收处理
    s.pop('pending_locks', None)
    gone_q = {x['quote'] for x in gone}
    v['lock'][:] = [x for x in v['lock'] if not (x.get('by') == 'user' and x['quote'] in gone_q)]
    have = [x['quote'] for x in v['lock'] if x.get('by') == 'user']
    back = []
    for x in old:
        # box-opt（N3-4，审核二号 A 修正）：只在旧锁原话整段落在宿主交的那条里才算同一条；宿主只引了半句时，整句照样补回并提醒（Q7）
        if x['quote'] in gone_q or any(x['quote'] == h or compact(x['quote']) in compact(h) for h in have):
            continue
        v['lock'].append(x)
        have.append(x['quote'])
        back.append(x)
    early = [x for x in back if any(x is p for p in pending)]   # dev11 N3b：vision 之前的纠正是“并入”，不是宿主漏了
    back = [x for x in back if not any(x is p for p in pending)]
    warns = [f"vision.lock：这次漏了用户的锁 " + '、'.join(f"「{x['quote']}」" for x in back)
             + '，HEX 已自动补回；下一版自检要守住它。用户自己说不用锁了，才在 vision.unlock 里写上（附他的原话）。'] if back else []
    warns += [f"vision.lock：用户在你交 vision 之前说的纠正 " + '、'.join(f"「{x['quote']}」" for x in early)
              + '，HEX 已并入 lock；下一版自检要守住它。'] if early else []
    gone_u = list({x['quote']: x for x in gone}.values())
    warns += [f"vision.lock：已解开用户锁：{_quotes(gone_u)}"] if gone_u else []   # dev11 N3d：每次真解开都告诉宿主，解错了能发现
    return [], warns + _cap_user_locks(v['lock'])


def vision_text(v: dict) -> str:
    """给用户看的复述：一句话说清理解，一句话说清守什么、放开什么。"""
    lines = [f"我理解的是：{v['line']}——想让人一看就觉得{v['feeling'].rstrip('。')}。"]
    free = '、'.join(v['explore'])
    user_items = [x['what'] for x in v['lock'] if x.get('by') == 'user']
    hex_items = [x['what'] for x in v['lock'] if x.get('by') != 'user']
    for label, items in (('这些照你说的', user_items), ('这些我先替你锁住', hex_items)):
        keep = '、'.join(items[:5]) + (f'等 {len(items)} 条' if len(items) > 5 else '')
        if keep:
            lines.append(f'{label}：{keep}。')
    if free:
        lines.append(f'这些我来发挥：{free}。')
    lines += aesthetic.concept_lines(v)   # dev14：主意 + 否掉的常见做法 + 借来的意外（没有 concept 时不加）
    return '\n'.join(lines)


def rubric(s: dict, ldata: dict | None = None) -> list[dict]:
    """这一版草稿出稿前要自检的几项：这类用途靠什么成立 + vision（定位、锁定项）+ 经验库里用户同意必查的地方。"""
    a = s['aspects']
    val = lambda k: str((a.get(k) or {}).get('value', ''))
    up = uses.match(val('用途'), s['brief'])
    # a9-dev10：检查项问“你怎么做、为什么”，不规定答案（一主一辅、主体占一半这类做法只是常见做法）
    items = [{'id': f'u{i + 1}', 'check': m} for i, m in enumerate((up.get('checks') or up['must'] if up else GENERIC_RUBRIC)[:4])]
    use, model = task_key(s)
    proven, _ = lessons.for_task(ldata if ldata is not None else lessons.load(), use, model)
    items += [{'id': e['id'], 'check': f"这类图以前常被改的地方（用户同意以后都先查）：{e['text']}"} for e in proven[:2]]
    v = s.get('vision')
    if v:
        items.append({'id': 'v', 'check': f"视觉定位：提示词里哪一句最直接地落实「{v['line']}」"})
        items += [{'id': f'k{i + 1}', 'check': (f"守住用户的纠正（原话）：{x['what']}" if x.get('from') == 'correction' else f"守住：{x['what']}"),
                   'why': False} for i, x in enumerate(v['lock'])]   # dev11 N3：纠正写明是纠正，免得把“人物太小了”读成要保持
    if sacred(s):
        items.append({'id': 'c', 'check': SACRED_CHECK})
    return items


def figure(s: dict) -> bool:
    """box-opt：画面里有人物（或拟人的手、头）——比例自检项只对这种图加。"""
    vision = s.get('vision') or {}
    if vision.get('carrier') == '人物':
        return True
    if vision.get('line'):
        return craft.has_figure(vision['line'])
    said = ' '.join(m['text'] for m in s.get('messages', []) if m['role'] == 'user') or s.get('brief', '')
    return craft.has_figure(said + ' ' + str((s['aspects'].get('主体') or {}).get('value', '')))


def p_checks() -> list[dict]:
    got = {x['id']: x['check'] for x in craft.data().get('anatomy_checks', [])}
    return [{'id': i, 'check': '比例：' + got[i] + P_HOW} for i in P_CHECKS if i in got]


def image_rubric(s: dict, ldata: dict | None = None) -> list[dict]:
    """dev14：出图后只查图里真的会错的（用户明说的要求、瑕疵、文字、比例、动作、道具）和用户同意必查的；
    复述提示词的项（视觉定位、守住…、用途检查、第一眼感觉、缩略图、干净）不再查——好不好看交给和认可图的并排比（inspect.vs）。"""
    use, model = task_key(s)
    proven, _ = lessons.for_task(ldata if ldata is not None else lessons.load(), use, model)
    items = [{'id': e['id'], 'check': f"这类图以前常被改的地方（用户同意以后都先查）：{e['text']}"} for e in proven[:2]]
    up = uses.match(str((s['aspects'].get('用途') or {}).get('value', '')), s.get('brief', ''))
    text = [{'id': 'i-text', 'check': TEXT_CHECK}] if up and up['id'] in ('product', 'poster', 'cover', 'kv') else []
    figtype = ([{'id': 'i-figtype', 'check': FIGTYPE_CHECK}] if up and up['id'] == 'poster' else [])
    return items + [{'id': i, 'check': c} for i, c in IMAGE_EXTRA] + text + figtype \
        + ([{**x, 'stylized': stylized(s)} for x in p_checks()] + [{'id': 'i-action', 'check': ACTION_CHECK}] + gear_items(s) if figure(s) else [])

STYLIZED = re.compile(r'Q版|q版|chibi|二头身|三头身|大头(?!照|贴)|夸张(?:的)?(?:比例|画风|风格|变形)|(?:比例|画风|风格)夸张|卡通|漫画风|萌系|搞笑', re.I)
NOT_STYLIZED = re.compile(r'(?:不要|不想要|别|不|非|没有|无)(?:太|那么|搞得|做成|画成|弄成)?(?:Q版|q版|chibi|二头身|三头身|大头|夸张|卡通|漫画风|萌系|搞笑)', re.I)   # 审核 night2：「不要卡通/别太夸张」不是卡通


def stylized(s: dict) -> bool:
    said = ' '.join(m['text'] for m in s.get('messages', []) if m['role'] == 'user') or s.get('brief', '')
    return bool(STYLIZED.search(NOT_STYLIZED.sub('', said + ' ' + str((s['aspects'].get('风格') or {}).get('value', '')))))


def gear_items(s: dict) -> list[dict]:
    """box-opt：人物图里有手持/佩戴道具时加 i-gear（朝向、挂法、哪只手）。刀剑默认佩左腰、右手拔，用户说了左撇子等除外。"""
    said = ' '.join(m['text'] for m in s.get('messages', []) if m['role'] == 'user') or s.get('brief', '')
    v = s.get('vision') or {}
    seen = said + ' ' + str((s['aspects'].get('主体') or {}).get('value', '')) + ' ' + str(v.get('line', '')) + ' ' + str(v.get('moment', ''))
    if not GEAR.search(seen):
        return []
    return [{'id': 'i-gear', 'check': GEAR_CHECK, 'sword': bool(SWORD.search(seen)) and not LEFTY.search(said)}]


def check_self(sc, items: list[dict], prompt_text: str) -> tuple[list[str], list[dict]]:
    """核对草稿的自检：每个检查项要么指出提示词里做到它的那一句（HEX 核对这句真的在），要么说明这次为什么不适用。"""
    shape = ('draft.selfcheck：[{"id":"检查项 id","at":"提示词里落实它的原文片段","why":"为什么这样做"}]；这次确实不适用的写 '
             '{"id":"…","skip":"为什么不适用"}。要查的项：' + '；'.join(f"{x['id']}＝{x['check']}" for x in items))
    if not isinstance(sc, list) or not all(isinstance(x, dict) and isinstance(x.get('id'), str) for x in sc):
        return [shape], []
    got = {x['id']: x for x in sc}
    errs, clean = [], []
    for it in items:
        x = got.get(it['id'])
        if x is None:
            errs.append(f"draft.selfcheck：少了 {it['id']}（{it['check']}）")
        elif isinstance(x.get('skip'), str) and len(compact(x['skip'])) >= 4:
            clean.append({'id': it['id'], 'check': it['check'], 'skip': x['skip'].strip()[:120]})
        elif isinstance(x.get('at'), str) and quote_in(x['at'], prompt_text):
            if it.get('why', True) and not (isinstance(x.get('why'), str) and len(compact(x['why'])) >= 4):
                errs.append(f"draft.selfcheck[{it['id']}].why：说清你为什么这样做（{it['check']}）")
            else:
                clean.append({'id': it['id'], 'check': it['check'], 'at': x['at'].strip()[:160],
                              **({'why': x['why'].strip()[:160]} if isinstance(x.get('why'), str) else {})})
        elif isinstance(x.get('at'), str):
            errs.append(f"draft.selfcheck[{it['id']}].at：「{x['at'][:40]}」不在提示词里。{it['check']}——"
                        f"先把它写进提示词，再把那一句原样填进 at；这次确实不适用就写 skip + 理由")
        else:
            errs.append(f"draft.selfcheck[{it['id']}]：写 at（提示词里做到「{it['check']}」的原文片段）或 skip（为什么不适用）")
    return ([shape] if errs and not got else errs), clean


def check_inspect(ins, items: list[dict], can_redo: bool = False) -> tuple[list[str], dict]:
    shape = ('inspect：{"checks":[{"id":"检查项 id","observed_status":"pass / fail / unknown","note":"图里具体看到什么或为什么看不清",'
             '"effect":"失败如何妨碍目的","fix":"最小改法","fix_selected":true}],"verdict":"show 或 redo"}。'
             '兼容旧 status=pass/fail/cannot_judge 和 ok:true/false。全部失败和未知照实保留；fix_selected 只选本轮要修的项，最多 3 项。'
             '要看的项：' + '；'.join(f"{x['id']}＝{x['check']}" for x in items))
    if not isinstance(ins, dict) or not isinstance(ins.get('checks'), list) or ins.get('verdict') not in ('show', 'redo') \
            or not all(isinstance(c, dict) and isinstance(c.get('id'), str) for c in ins['checks']):
        return [shape], {}
    got = {}
    for raw in ins['checks']:
        statuses = []
        for field in ('observed_status', 'status'):
            if field in raw:
                if raw[field] not in STATUS:
                    return [shape], {}
                statuses.append('unknown' if raw[field] == 'cannot_judge' else raw[field])
        if 'ok' in raw:
            if raw['ok'] is None and statuses and set(statuses) == {'unknown'}:
                pass
            elif not isinstance(raw['ok'], bool):
                return [shape], {}
            else:
                statuses.append('pass' if raw['ok'] else 'fail')
        if not statuses:
            return [shape], {}
        if len(set(statuses)) != 1:
            return [f"inspect.checks[{raw['id']}]：观察状态字段冲突，请按实际观察统一填写"], {}
        if raw['id'] in got:
            return [f"inspect.checks：重复检查项 {raw['id']}"], {}
        if 'fix_selected' in raw and not isinstance(raw['fix_selected'], bool):
            return [f"inspect.checks[{raw['id']}].fix_selected：布尔值"], {}
        status = statuses[0]
        got[raw['id']] = {**raw, 'observed_status': status, 'ok': None if status == 'unknown' else status == 'pass',
                          '_requires_note': 'observed_status' in raw}
    errs, checks, unsure = [], [], []
    for it in items:
        c = got.get(it['id'])
        note = c.get('note') if isinstance(c, dict) and isinstance(c.get('note'), str) else ''
        if c is None:
            errs.append(f"inspect.checks：少了 {it['id']}（{it['check']}）")
        elif c['observed_status'] == 'unknown':
            if len(compact(note)) < 4:
                errs.append(f"inspect.checks[{it['id']}].note：unknown 要写为什么判不了，例如遮挡、画面不可见或需要用户判断")
            else:
                clean = {'id': it['id'], 'check': it['check'], 'observed_status': 'unknown', 'ok': None,
                         'note': note.strip()[:160], 'blocking': not subjective(it),
                         **{k: c[k].strip()[:160] for k in ('effect', 'fix') if isinstance(c.get(k), str) and c[k].strip()}}
                checks.append(clean)
                unsure.append(clean)
        elif c['_requires_note'] and len(compact(note)) < 4:
            errs.append(f"inspect.checks[{it['id']}].note：写这一项在图里实际看到的证据")
        elif HEDGE.search(note):
            errs.append(f"inspect.checks[{it['id']}].note：「{note[:30]}」——证据不足写 observed_status: unknown，并说明为什么判不了")
        elif it['id'].startswith('p-') and len(compact(note)) >= 6 and not NUMBERISH.search(note):
            errs.append(f"inspect.checks[{it['id']}].note：比例要写成数字（例如“拳宽≈0.5 头宽、刀柄≈2 拳”），不能只写“正常”——回去再看一眼图、量了再写，不要只改措辞")
        elif it['id'].startswith('p-') and c['ok'] and '透视' in note and not PERSPECTIVE_BASIS.search(note):
            errs.append(f"inspect.checks[{it['id']}]：说“可能是透视”要写出透视依据（哪个东西离镜头更近、近大远小的参照）；说不出依据就判 fail")
        elif it['id'].startswith('p-') and c['ok'] and not it.get('stylized') and (bad_r := _ratio_errors(it['id'], note)):   # 审核二号 C-2：Q 版/夸张画风不套写实上限
            errs.append(f"inspect.checks[{it['id']}]：你写的数字已经超出常识（{'、'.join(bad_r)}）——这是比例错误，判 fail")
        elif it['id'] == 'i-gear' and not (GEAR_SIDE.search(note) and GEAR_HAND.search(note)):
            errs.append("inspect.checks[i-gear].note：写清道具在哪一侧（左/右）、哪只手怎么握，例如“刀佩左腰、刃朝上、右手横过身体握柄”")
        elif it['id'] == 'i-gear' and c['ok'] and it.get('sword') and sword_wrong(note):
            errs.append("inspect.checks[i-gear]：刀/剑常规佩在左腰、右手横过身体拔（用户没说左撇子或特殊拔法）——你写的是佩右腰或左手握柄，这是挂法错误，判 fail")
        elif it['id'] == 'i-action' and c['ok'] and SLEEPY.search(note):
            errs.append("inspect.checks[i-action]：note 里写了闭眼/像在睡，和主题动作对不上——自相矛盾，判 fail")
        elif not c['ok'] and not (isinstance(c.get('note'), str) and len(compact(c['note'])) >= 4):
            errs.append(f"inspect.checks[{it['id']}].note：没做到时写清图里具体看到什么（不是“不够好”）")
        elif it['id'].startswith('p-') and not (isinstance(c.get('note'), str) and COMPARE.search(c['note']) and len(compact(c['note'])) >= 6):
            errs.append(f"inspect.checks[{it['id']}].note：比例项不管过没过都要写你比较了什么{P_HOW}")
        elif not c['ok'] and not all(isinstance(c.get(k), str) and len(compact(c[k])) >= 4 for k in ('effect', 'fix')):
            errs.append(f"inspect.checks[{it['id']}]：没做到的项写完整一条判断——note（看到什么）→ effect（造成什么、"
                        f"为什么妨碍目的）→ fix（最小的改法）。先想清楚它是否真的妨碍目的，不妨碍就算做到")
        else:
            checks.append({'id': it['id'], 'check': it['check'], 'observed_status': c['observed_status'], 'ok': c['ok'],
                           **{k: c[k].strip()[:160] for k in ('note', 'effect', 'fix') if isinstance(c.get(k), str) and c[k].strip()}})
    bad = [c for c in checks if c['observed_status'] == 'fail']
    blocking_unknown = [c['id'] for c in unsure if c['blocking']]
    unresolved = [c for c in checks if c['observed_status'] == 'fail' or c['id'] in blocking_unknown]
    explicit = any('fix_selected' in c for c in got.values())
    selected = [c['id'] for c in checks if got[c['id']].get('fix_selected') is True] if explicit else \
        [c['id'] for c in unresolved[:MAX_FIX]] if ins['verdict'] == 'redo' else []
    if any(c['observed_status'] == 'pass' and c['id'] in selected for c in checks):
        errs.append('inspect.checks.fix_selected：已通过的项无需选择修复')
    if len(selected) > MAX_FIX:
        errs.append(f'inspect.checks.fix_selected：一次最多选 {MAX_FIX} 项修复，其余 fail/unknown 仍照实保留')
    if ins['verdict'] == 'redo' and unresolved and not selected:
        errs.append('inspect.checks.fix_selected：redo 至少选一项本轮要处理的失败或未知')
    for c in checks:
        c['fix_selected'] = c['id'] in selected
    notes = [compact(c['note']) for c in checks if c.get('note') and len(compact(c['note'])) >= 4]
    dup = sorted({n for n in notes if notes.count(n) > 1})
    if not errs and dup:
        errs.append(f"inspect.checks：好几项写了同一句 note（「{dup[0][:30]}」）——每一项写这一项自己在图里看到的")
    if not errs and can_redo and ins['verdict'] == 'show' and any(c['id'].startswith('p-') or c['id'] == 'i-gear' for c in bad):
        errs.append('inspect.verdict：比例或道具挂法明显出错（' + '、'.join(c['id'] for c in bad if c['id'].startswith('p-') or c['id'] == 'i-gear')
                    + '）不能先给用户看——写 redo，fix 写清怎么改')
    if not errs and can_redo and ins['verdict'] == 'show' and blocking_unknown:
        errs.append('inspect.verdict：结构观察仍是 unknown（' + '、'.join(blocking_unknown) + '），先写 redo 补足观察或修复')
    if not errs and ins['verdict'] == 'redo' and not unresolved:
        errs.append('inspect.verdict：每一项都做到了就写 show；要 redo 得指出哪一项没做到')
    problem = lambda c: f"{c['check'].split('：')[0]}：{c['note']}" + (f" → {c['fix']}" if c.get('fix') else '')
    return errs, {'checks': checks, 'verdict': ins['verdict'], 'unsure': unsure,
                  'problems': [problem(c) for c in bad], 'repair_problems': [problem(c) for c in checks if c['id'] in selected],
                  'failed': [c['id'] for c in bad], 'unknown': [c['id'] for c in unsure], 'blocking_unknown': blocking_unknown,
                  'selected_fixes': selected, 'deferred': [c['id'] for c in checks if c['observed_status'] != 'pass' and c['id'] not in selected],
                  'kept': [c['check'].split('：')[0] for c in checks if c['ok']]}


def stuck(s: dict, failed: list[str], h: str) -> list[str]:
    """同一项在上一版的图里也没过：连着两版没改好，再重抽意义不大（有限探索：没进步就换路）。"""
    prev = [x for x in s.get('inspects', []) if x['hash'] != h]
    unresolved = prev[-1].get('failed', []) + prev[-1].get('blocking_unknown', []) if prev else []
    return [i for i in failed if i in unresolved]


def inspect_observation(ins: dict) -> dict:
    """Project new and legacy inspect records without rewriting their stored observations."""
    failed = list(ins.get('failed') or [])
    unknown = {c['id']: c for c in ins.get('unsure') or []}
    for c in ins.get('checks') or []:
        status = c.get('observed_status', c.get('status'))
        if status in ('unknown', 'cannot_judge'):
            unknown[c['id']] = c
        elif status == 'fail' or c.get('ok') is False:
            failed.append(c['id'])
    blocking = set(ins.get('blocking_unknown') or [])
    blocking.update(cid for cid, c in unknown.items() if not subjective(c))
    status = 'fail' if failed else 'unknown' if unknown or ins.get('unknown') else 'pass'
    return {'observation': status, 'blocking_unknown': sorted(blocking)}


def check_inspect_supplement(previous: list[dict], result: dict) -> list[str]:
    """A new view may resolve unknowns, while all earlier definite observations stay intact."""
    old = {c['id']: c for c in (previous[-1].get('checks') or []) + (previous[-1].get('unsure') or [])}
    unknown = set(previous[-1].get('unknown') or [])
    unknown.update(c['id'] for c in previous[-1].get('unsure') or [])
    unknown.update(cid for cid, c in old.items() if c.get('observed_status', c.get('status')) in ('unknown', 'cannot_judge'))
    if not unknown:
        return ['inspect：这张图已经自检过，结论不改；修改图像后用新回执保留新的观察']
    current = {c['id']: c for c in result['checks']}
    for prior in previous:
        for c in prior.get('checks') or []:
            status = c.get('observed_status', c.get('status'))
            if status is None and isinstance(c.get('ok'), bool):
                status = 'pass' if c['ok'] else 'fail'
            if status in ('pass', 'fail') and (c['id'] not in current or current[c['id']]['observed_status'] != status):
                return [f"inspect：已有 {c['id']}={status} 结论不改，补看只补充 unknown 的观察"]
    changed = False
    for cid in unknown:
        c = current.get(cid)
        if c is None:
            return [f'inspect：补充观察时仍须保留未知项 {cid}']
        new_note = compact(c.get('note') or '')
        old_note = compact((old.get(cid) or {}).get('note') or '')
        if new_note != old_note:
            changed = True
        elif c['observed_status'] != 'unknown':
            return [f'inspect：{cid} 从 unknown 作出新判断时，note 要写新增观察']
    return [] if changed else ['inspect：补看 unknown 后请写新增观察，原样重交不会增加证据']


def lint_effects(prompt: str, said: str, decisions: list, v: dict | None) -> list[str]:
    """去标签检查：雾、体积光、光晕、浅景深、轮廓光、霓虹、颗粒、相机型号要有来源；没有来源的提醒删掉或说明。"""
    basis = ' '.join([said] + [' '.join(str(d.get(k, '')) for k in ('what', 'at', 'why', 'quote')) for d in decisions or [] if isinstance(d, dict)]
                     + [str((v or {}).get(k, '')) for k in ('line', 'moment', 'feeling')])
    out = []
    for label, rx in EFFECTS:
        if re.search(rx, prompt, re.I) and not re.search(rx, basis, re.I):
            out.append(label)
    if not out:
        return []
    return [f"draft.prompt 里的「{'、'.join(out)}」没有来源：删掉“电影感”这类标签后画面要仍然成立。"
            f"这些效果要么删掉，要么在 decisions 里写一条说明它从场景里哪来（光源、天气、空气里的介质、镜头位置）"]


def check_ref_role(r: dict, i: int) -> list[str]:
    """参考分工：这张参考负责哪一层、是灵感还是执行、不借什么。反例（anti）只要写清为什么不要。"""
    if r.get('anti') is True:
        return []
    errs = []
    if r.get('role') not in REF_ROLES:
        errs.append(f"refs[{i}].role：这张参考负责哪一层：{'/'.join(REF_ROLES)}（一张只负责一层；反例写 anti: true）")
    if r.get('use') not in REF_USES:
        errs.append(f'refs[{i}].use：inspiration（只借感觉，成品不会长得像它）或 execution（成品会接近它）')
    if not (isinstance(r.get('not_take'), str) and len(compact(r['not_take'])) >= 2):
        errs.append(f'refs[{i}].not_take：不借它的什么（例如“不借人物和服装”“不借文字”）——免得把别的人、物、字带进画面')
    return errs


def ref_overlaps(refs: list[dict]) -> list[str]:
    seen, out = {}, []
    for r in refs:
        if r.get('anti') or r.get('status') == 'rejected' or not r.get('role') or r.get('mode') == 'consensus':
            continue
        k = (r['role'], r.get('use'))
        if k in seen:
            out.append(f"参考 {seen[k]} 和 {r['id']} 都负责「{r['role']}」：留更有说服力的那张，另一张换一层负责或标成反例（若走情绪板共识，写 mode=\"consensus\"）")
        seen.setdefault(k, r['id'])
    return out


def redo_left(s: dict) -> bool:
    """自己重做的次数：用户每说一次话之后，最多自己改 N 版（默认 1），免得一直烧用户的出图额度。"""
    last_user = max((m['seq'] for m in s['messages'] if m['role'] == 'user'), default=0)
    used = sum(1 for d in s['drafts'] if d.get('auto_redo') and d.get('intent_seq', 0) >= last_user)
    return used < store.limit('max_auto_redo', 1)


def pending_redo(s: dict) -> dict | None:
    """当前这张样图自检没过、还在等宿主改：返回那次自检。"""
    gen = s.get('generation') or {}
    receipt = aesthetic.latest_ticket_receipt(s)
    if not receipt or receipt['status'] != 'completed':
        return None
    inspection = aesthetic.receipt_inspection(s, receipt)
    if inspection and inspection.get('auto_redo') and gen.get('draft_index') == len(s['drafts']) - 1 \
            and not s['confirmed'] and redo_left(s):
        return inspection
    return None


SCENE_ORDER = ('最终提示词只写一段场景描述：一个具体的瞬间（谁在哪、正在做什么）→ 一个主光，写出它的实物光源（窗、路灯、车灯…）和方向 '
               '→ 镜头/胶片（焦段、机位、胶片或相机质感）→ 一个点缀色。不写百分比和颜色面积，不贴用户原话（把他的话翻成画面），'
               '不写正确性清单和否定句；硬要求翻成画面里的样子写进去。')
NON_PHOTO_SCENE_ORDER = ('最终提示词只写一段场景描述：一个具体的瞬间（谁在哪、正在做什么）→ 视点与空间构图（正交/平视/俯瞰与负空间占比） '
                         '→ 真实物理媒介与笔触/纸面/肌理（禁止强加相机型号与摄影景深）→ 明暗与一个点缀色。不写百分比和颜色面积，不贴用户原话，'
                         '硬要求翻成画面里的样子写进去。')


def _aesthetic_order(s: dict, do: str, o: dict) -> None:
    """dev14/15/22：方向 → 专业主参考 → 媒介守卫 + 去偏补丁 + 手法卡 → 出图后按维度与漂移分流自检。"""
    cat, tech = aesthetic.category(s), (s.get('vision') or {}).get('technique')
    medium = dissect.detect_medium(s)
    if 'vision' in o:
        o['vision']['concept'] = aesthetic.CONCEPT_SHAPE
        if cat:   # dev15：先从手法库挑一种手法
            o['vision']['technique'] = aesthetic.TECH_SHAPE
            o['vision']['playbook'] = aesthetic.menu(cat)
        if (lib := aesthetic.library_note()):
            o['library'] = lib
    if do == 'research':
        o['pass_when'] = o.get('pass_when', []) + [
            '主参考（main: true）只用专业作品：' + '；'.join(f'{k}＝{v}' for k, v in aesthetic.TIERS.items()),
            aesthetic.PRO_SHAPE, aesthetic.EXTRACT_SHAPE]
    if do in DRAFTISH + ('research', 'auto_redo'):
        card = models.resolve(str((s['aspects'].get('模型') or {}).get('value', ''))) or {}
        if tech:   # dev15：选中的手法卡原样放在场景描述之前；本机出图时按卡片的 gen 换模型写法（Qwen）
            o['technique'] = aesthetic.card(tech['id'])
            if (s.get('route') or {}).get('kind') == 'comfyui' and o['technique'].get('gen', '').startswith('Qwen'):
                card = models.resolve('qwen-image') or card
        if cat == 'poster':
            text_lines = len([k for k in s.get('aspects') or {} if k.startswith('画面文字')]) or 1
            strat = dissect.poster_text_strategy(card.get('id', ''), text_lines)
            o['poster_text_strategy'] = strat
            o['typeset'] = (f"【文字策略：{strat['label']}】{strat['reason']} "
                            '复杂/多行文字或弱字模型仍由程序排：模型只出无字底图，不写任何字。底图提示词按选定结构用摄影语言写清场景承载面和字与人的关系：'
                            '标题落在能承担其体量的面上、与人物相邻或叠前皆可，不要默认侧栏，也不要把头发、皮肤或手套皮面当大标题的主要文字区；'
                            '仅当手法是图字咬合，才写清相遇的那一段遮挡边。信息型任务才写清信息区的位置和底色。再用 fonts 里的真字体按结构排标题，用 PIL 或 SVG 合成')
            o['fonts'] = aesthetic.fonts()
        lang = '英文' if card.get('language') == 'en' else '用户的语言'
        base_order = NON_PHOTO_SCENE_ORDER if medium.get('primary') == 'non_photo' else SCENE_ORDER
        o['prompt_order'] = ('先照 technique 卡定构图、字和颜色，再写：' if tech else '') + base_order + f"用{lang}写，{(card.get('craft') or {}).get('words', '60–120 个词（中文 80–150 字）')}" + (
            f"，按 {card['label']} 的写法：{card['craft']['skeleton']}" if (card.get('craft') or {}).get('skeleton') else '')
        if medium.get('primary') == 'non_photo':
            o['medium_guard'] = f"非摄影主媒介（{medium.get('label')}，来源：{medium.get('authority')}）生效：提示词只激活 3–5 条核心视觉规则，严禁强套摄影机位或胶片词。"
        if (bias := (card.get('craft') or {}).get('anti_bias')):
            o['model_anti_bias'] = bias
    if do == 'inspect' and tech and (fails := aesthetic.technique(tech['id']).get('fails')):   # dev15 的提醒原样保留（以前挂在 vs 里）
        o['technique_fails'] = fails
        o['pass_when'] = o.get('pass_when', []) + ['inspect.fails_seen：technique_fails 里图上真出现的（只提醒，不退回）']
    if do == 'inspect' and (g := aesthetic.gate_order(s)):   # dev17：出图后、给用户看之前过关卡
        o['gate'] = {k: v for k, v in g.items() if not k.startswith('_')}
        if g['status'] == 'ready':
            o['pass_when'] = o.get('pass_when', []) + ['gate：' + aesthetic.GATE_HOW]

def order(s: dict, nxt: dict, *, preview: dict | None = None) -> dict:
    """把“下一步建议”变成一张工单。"""
    do = nxt.get('do', 'wait')
    last = s['messages'][-1] if s['messages'] else None
    waiting = do in ('wait', 'deliver') or (do == 'wait_or_redirect' and bool(last) and last['role'] == 'hex')
    if not waiting and s.get('auto_steps', 0) >= store.limit('max_auto_steps', 12):
        return {'step': 'report', 'wait': True, 'goal': '你已经连续自己做了很多步：用 say 把现在做到哪、卡在哪如实告诉用户，然后停下等他',
                'submit': 'say'}
    goal, submit = STEPS.get(do, (nxt.get('say', ''), ''))
    o = {'step': do, 'wait': waiting, 'goal': goal}
    if waiting:
        if preview:
            o['goal'] = '把样图发给用户（有 user_text 就一起原样发），然后停下，等他说满意或哪里不对'
            o['image'] = preview['image']
            o['visual_review'] = preview['visual_review']
            if preview['visual_review']['status'] == 'unreviewed':
                o['goal'] += '。如实说明宿主视觉审阅尚未记录'
        return o
    o['submit'] = submit
    if nxt.get('say'):
        o['how'] = nxt['say']
    if not s.get('vision') and do in DRAFTISH + ('research',):
        # a9-dev10：出第一版之前先把理解写成 vision；可以和这一步同一轮交
        o['submit'] = 'vision + ' + submit
        o['vision'] = {'shape': VISION_SHAPE, 'needs': [k for k, on in vision_needs(s).items() if on],
                       'how': '先把用户的话想透：给谁看、在哪看、看完要怎样、形容词背后想要的印象。能推出来的就别问。'
                              '用户明说的写进 lock（附原话）；用户没说、但偏了代价大的（角色服装、产品结构、品牌色）也先锁，写 why；'
                              '剩下的分成 vary（范围内调）和 explore（最多 2 项，真正放开做）。HEX 会把 line 和 lock 复述给用户。'}
    ld = lessons.load()
    if do in DRAFTISH + ('research',):   # box-opt：找参考这一步可以同一轮接着交 draft，自检项一起给
        o['rubric'] = rubric(s, ld)
        o['pass_when'] = ['selfcheck 覆盖 rubric 的每一项：at 填提示词里落实它的那一句（HEX 会核对这句真的在），why 说清为什么这样做',
                          '删掉“电影感/大片/相机型号”这类标签后画面仍然成立；雾、逆光、浅景深、光晕要有场景里的来源',
                          'rubric 问的是你的做法，不规定答案：撞色、居中、中等比例都可以，说得出意图就行', '用户的硬要求都落在提示词里']
        _, recent = lessons.for_task(ld, *task_key(s))
        if recent:
            o['lessons'] = [e['text'] for e in recent]
            o['lessons_note'] = '同类任务上次被改过的地方（只出现过一次，参考着避开，不强制）'
    if do in ('draft', 'revise', 'auto_redo', 'critique_research_plan') and s.get('scoped_keep'):
        o['scoped_keep'] = [x['what'] for x in s['scoped_keep'][-5:]]
        o['scoped_keep_note'] = '用户此前明确认可并要求保留的局部要素：本版提示词不得改坏或丢掉。'
    if do == 'ask_first' and '主体' in (s.get('aspects') or {}) and '用途' in (s.get('aspects') or {}):
        o['reference_first_hint'] = '主体和用途已明确：只问模型等硬决定，不要再拿抽象风格/构图文字追问，尽快进入找参考拼图环节（refs 自动拼成参考联系图让用户用眼睛挑）。'
    if do == 'inspect':
        receipt = aesthetic.latest_ticket_receipt(s)
        img_path = aesthetic.current_image(s)
        dis_info = dissect.dissect_brief(s)
        main_ref = next(
            (cand for r in reversed(s.get('refs') or []) if r.get('status') != 'rejected' and not r.get('anti')
             for cand in (r.get('local_path'), r.get('path'), r.get('src'))
             if isinstance(cand, str) and Path(cand).is_file()),
            None,
        )
        board_res = None
        if img_path:
            sha = aesthetic.current_image_sha(s) or 'cur'
            board_path = str(store.home() / 'boards' / s['id'] / f'review-{sha[:8]}.jpg')
            board_res = visual.build_review_board(img_path, main_ref, out_path=board_path)
            if board_res.get('ok'):
                o['review_board'] = board_res
        o['dissect_audit'] = {
            'category': dis_info['category'],
            'category_label': dis_info['category_label'],
            'anti_ai_checks': dis_info['anti_ai_checks'],
            'dissect_lens': dis_info['dissect_lens'],
            'realism_split': dis_info.get('realism_split') or {},
            'anti_copy_rules': dis_info.get('anti_copy_rules') or [],
        }
        o['drift_triage'] = (
            '1. 先排除合理适配（Valid Adaptation，因新主题/用户要求导致的差异）写入保留项；'
            '2. 仅将 ≤3 项真漂移（Actual Drift：medium_drift / source_residue / role_drift / model_noncompliance）送修；'
            '局部瑕疵用「只改 X + 原样保留 Y」或单轴微调（机位/瞬间/光源/调度/空间/材质/天气），结构拓扑失败回 vision/draft 重建。'
        )
        o['visual_review'] = {
            'receipt': receipt['id'] if receipt else None,
            'image': img_path,
            'image_sha': aesthetic.current_image_sha(s),
            'review_board': board_res['path'] if (board_res and board_res.get('ok')) else None,
            'references': [{'id': ref, 'src': src} for ref, src in refs.visual_sources(s['refs']).items()],
            'how': ('先打开 review_board（参考 vs 成图 + 100% 局部放大对比板）做 1 轮高审美自查（对照 dissect_audit.anti_ai_checks 去默认 AI 味并查品类硬伤），'
                    if (board_res and board_res.get('ok')) else '打开当前整图，再放大决定成败的局部并复看相关参考。')
                   + '提交 inspect.visual_review 的 image_sha、whole、detail（位置及所见）、decision（据此保留或改变什么）和 ref（实际用到参考时）。'
                   '无法看图就省略 visual_review，HEX 记为未审阅。逐项检查和票数只作为各自的证据。',
        }
        o['image_rubric'] = image_rubric(s, ld)
        o['pass_when'] = ['逐项写 observed_status=pass/fail/unknown 与 note 观察证据；旧 status 和 ok 仍可读。unknown 写遮挡或证据缺口，不能记成通过',
                          '失败写 note（看到什么）→ effect（造成什么、为什么妨碍目的）→ fix（最小改法）；可选 cause 标五分法归因（library_gap/retrieval_miss/prompt_drop/model_noncompliance/user_preference）',
                          '先判断问题是否真的妨碍这张图的目的：不妨碍就算做到（主体小但认得出、空间感正是重点，就不用放大）',
                          f'fix_selected 一次最多选 {MAX_FIX} 项；其余失败或未知照实保留，省略选择时自动按顺序选前三项；结构 unknown 尚有重做额度时先 redo']
    if do in ('research', 'draft', 'revise', 'auto_redo', 'inspect', 'critique_research_plan'):
        rec = composer.resolve_active_recipe(s)
        if rec:
            o['shot_recipe'] = rec
    if do in ('critique_research_plan', 'auto_redo', 'revise'):
        o['single_axis_remix'] = ('机位', '瞬间', '光源', '调度', '空间', '材质', '天气')
        o['failure_causes'] = lessons.CAUSES
        if do == 'auto_redo':
            rmx = composer.auto_redo_remix_plan(o.get('shot_recipe'), nxt.get('problems') or [], nxt.get('keep') or [])
        else:
            last_u = next((m.get('text', '') for m in reversed(s.get('messages') or []) if m.get('role') == 'user'), '')
            rmx = composer.single_axis_remix_plan(o.get('shot_recipe'), str(last_u))
        if rmx:
            o['remix_lock'] = rmx
    if do == 'auto_redo':
        o['problems'] = nxt.get('problems', [])
        if nxt.get('keep'):
            o['keep'] = nxt['keep']
            o['keep_note'] = '这些在上一张里已经成立：只改 problems 说的地方，其余尽量原样保留'
    if do == 'critique_research_plan':
        if aesthetic.category(s) == 'poster':
            o['compare'] = ('打开上一张整图、关键局部与参考。比较实际承载面、字与主体在何处交接及谁遮谁、信息读序。'
                            '承载面与层序相同时，换字号、字形或方案名仍是同一结构。'
                            '在 revision.changes 写明参考的哪一处支持改变哪一个空间关系；无法看到就明确告知。')
            if (receipt := aesthetic.latest_ticket_receipt(s)):
                o['candidate'] = {'receipt': receipt['id'], 'artifacts': receipt['artifacts']}
        o['pass_when'] = ['revision.changes 一次最多 3 条，每条写 what（改法）和 why', 'revision.keep 写用户已经认可、不能改坏的部分：'
                          'what + at（当前提示词里的原文片段）；下一版 HEX 会核对这些片段还在']
    if do == 'research':
        o['pass_when'] = ['找真图看4点：0.5秒视觉钩子、真实光源与暗部、破除居中站桩、对齐本题构图目标；没真图别拿纯网页文字充数',
                          '每个参考都写了 why（对上需求的哪一点）和 takeaways（拿得走的具体做法）', '只写真的搜过、打开过、看过的',
                          f"每张参考只负责一层（role：{'/'.join(REF_ROLES)}），写明 use（inspiration 灵感 / execution 执行）和 not_take（不借什么）",
                          '可以加一两张反例（anti: true + why），说清不要什么',
                          '文化题材：分清原始材料（真实的建筑、器物、传统作品）和商业再设计；商业海报只学方法，不当文化依据',
                          '先用 vision.feeling 过滤：参考给人的感觉对不上它，再好看也不要']
    if aesthetic.on(s):
        _aesthetic_order(s, do, o)
    sec = (submit.split(' ')[0].split('（')[0] if submit else '')
    sl = ld['slips'].get(sec)
    if sl and sl['n'] >= 2:
        o['watch'] = f"这一步你之前被退回过 {sl['n']} 次，最近一次：{sl['last']}"
    return o
