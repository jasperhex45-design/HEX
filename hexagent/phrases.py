"""用户一句话属于哪一类：确认 / 委托 / 修改 / 含糊 / 出图请求 / 视频。

确认口径（保守）：
- 只有在提示词已经展示之后、用户另发的一条消息，才可能算确认；
- 消息必须是明确的确认说法（如「确认」「就用这个」「没问题，就这版」），
  不能带修改、否定或问句；
- 「你定吧」「都行」「嗯」「可以」「行」这类单独出现时不算确认——HEX 会请用户回「确认」。
"""
from __future__ import annotations

import re

from .text import compact, nfkc

DELEGATE = ('你定吧', '你定', '你来定', '帮我定', '你决定', '听你的', '按推荐', '随便', '都行', '都可以',
            '你看着办', '你来吧', '无所谓')
IMPATIENT = ('别问了', '别问', '不要问了', '少问', '直接出', '直接给', '赶紧', '别啰嗦', '快点')
REPLY_CLAUSES = re.compile(r'[，,。；;！!\n]')
CONFIRM_TAIL = re.compile(r'(?:不错|没问题|(?:不(?:用|必|需要)|没什么(?:需要|要))改(?:的|了)?)')
CONFIRM_HEAD = re.compile(r'(?:我)?(?:确认|确定)(?:了)?')
CONFIRM_EXACT = {compact(x) for x in (
    '确认', '确定', '确认了', '确定了', '我确认', '确认无误', '确认，就这版', '确认就这个', '就这个', '就这版',
    '就用这个', '就用这版', '用这版', '就这样', '就这样吧', '没问题', '没问题就这版', '没问题，就这样',
    '可以，就这版', '可以就这样', '可以，确认', '好，确认', '好的确认', '行，确认', 'ok确认', '定了', '就它了',
    'confirm', 'confirmed', 'lgtm')}
# dev11 N3：用户说某条“不用锁了”——这句话是解锁，不是新的纠正（不进锁定清单）
UNLOCK = re.compile(r'不用锁|不锁了|别锁|解锁|不用守|不用再守|不用保留|不必保留'
                    r'|(?:那条|这条|那个|这个|那块|这块).{0,4}(?:随便|放开|不用管|不管了|无所谓)|可以放开了?$|不用管了?$|不重要了?$')   # box-opt：常见的放开说法也算解锁（N3-3 建议）
# dev11 N3c：「…也行」这类只是放开的分句——和解锁分句放在一起时，整句仍算解锁
PERMIT = re.compile(r'(?:也行|也可以|都行|都可以|无所谓|随便|你看着办|你定|看着来|其他照旧|别的不变)(?:吧|了|啦)?$')   # dev11 N3d：加「随便/你看着办/你定/看着来/其他照旧/别的不变」

NEGATION = ('不', '没', '别', '算了', '先等', '等等', '还没', '再想想', 'not', "don't", 'no ')
MODIFY = ('但', '不过', '可是', '改', '换', '再', '加', '去掉', '删', '调', '亮一点', '暗一点', '重新', '而是',
          'but', 'change', 'instead')
QUESTION = ('?', '？', '吗', '呢', '是不是', '能不能', '可不可以', '要不要', '怎么', '什么')
AMBIGUOUS = {compact(x) for x in ('嗯', '嗯嗯', '还行', '还行吧', '可以', '行', '好', '好的', 'ok', 'okay', '也行',
                                  '差不多', '凑合', '看着还行', '挺好', '不错')}
GEN_REQ = re.compile(r'(?:出|生成|画|来|做)\s*([1-9一二两三四五])\s*张')
CN_NUM = {'一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5}
# 「动画角色」「二维动画风格」「动画里的人物」说的是画风/出处，不是要做视频
_ANIME_LOOK = r'(?!角色|人物|形象|风格|画风|质感|感|式|版|插画|海报|截图|片里|片中|里|中|的(?:角色|人物|风格|画风|感觉|质感))'
VIDEO = re.compile(r'视频|短片|动画' + _ANIME_LOOK + r'|分镜|mv\b|video|animation(?!\s*(?:style|character|look))|运镜', re.I)
VIDEO_NOT = re.compile(r'视频封面|视频缩略图|封面图|缩略图|thumbnail', re.I)
# 用户说明要的是静图：HEX 自己解除视频判断，不用再绕“关键帧”
NOT_VIDEO = re.compile(r'(?:不是|不要|不做|不用|别做|并非)(?:视频|动画|短片)', re.I)
STILL = re.compile(r'静态|静图|静帧|关键帧|单帧|一张图|单张|海报|图片|插画|壁纸|\bstill\b|poster', re.I)


def _has(text: str, words) -> str | None:
    low = nfkc(text).casefold()
    return next((w for w in words if w in low), None)


def is_delegate(text: str) -> bool:
    return bool(_has(text, DELEGATE) or _has(text, IMPATIENT))


def is_global_delegate(text: str) -> bool:
    """整体委托（不再追问）：说了“别问了/直接出”，或这句话基本只有“你定吧/随便”。
    「温暖一点的日系插画，模型你定吧」只是把模型这一项交给 HEX，不算整体委托。"""
    if _has(text, IMPATIENT):
        return True
    c = compact(text)
    hit = next((compact(w) for w in DELEGATE if compact(w) in c), None)
    if not hit:
        return False
    rest = c.replace(hit, '')
    for filler in ('吧', '啊', '呀', '好看', '一张', '来', '的', '风景', '图', '就行', '都'):
        rest = rest.replace(filler, '')
    return len(rest) <= 4


def classify_after_draft(text: str, merged: bool = False) -> str:
    """提示词展示之后，用户这条消息是什么：confirm / delegate / ambiguous / revise / question。"""
    text = nfkc(text)
    # A condition on a separately named generation request does not qualify the preceding assent.
    parts = re.split(r'[，,。；;！!\n]', text, maxsplit=1)
    if len(parts) == 2:
        head, tail = parts
        condition, *action = re.split(r'(?:就|才|再)(?=\s*(?:出|画|生成|来))', tail, maxsplit=1)
        if action and compact(head) in CONFIRM_EXACT and not _has(head, QUESTION) and ACTION_CONDITION.search(condition) \
                and GEN_GO.fullmatch(action[0]) and not re.search(r'[，,。；;！!\n]', condition):
            text = head
    clauses = [part.strip() for part in REPLY_CLAUSES.split(text) if part.strip()]
    if len(clauses) > 1:
        head, *tails = clauses
        if ((CONFIRM_HEAD.fullmatch(head) or compact(head) in CONFIRM_EXACT)
                and all(CONFIRM_TAIL.fullmatch(tail.rstrip('.')) for tail in tails)):
            return 'confirm'
    c = compact(text)
    if _has(text, QUESTION):
        return 'question'
    if c in CONFIRM_EXACT:
        return 'confirm'
    if c in AMBIGUOUS:
        return 'ambiguous'
    if _has(text, CHANGE_REQ):
        return 'revise'
    if is_delegate(text):
        return 'delegate'
    # 「确认，出1张」也是确认提示词；张数另由 generation_count 判定，确认 ≠ 出图授权
    if c.startswith(('确认', '确定')) and not _has(text, NEGATION) and not _has(text, MODIFY):
        return 'ambiguous' if authorization_block(text) or DEFER.search(text) else 'confirm'
    if merged and consent_count(text) is not None:   # box-opt：合并门打开时（默认关），「行，出吧」「就这样，出2张」= 点头 + 出图
        return 'confirm'
    return 'revise'


# box-opt（用户 2026-11-11：确认和出图同意合并成一句；FIX-SPEC P0-1 合并门，待用户批准）：
# 「确认/行/好/就这样」+「出N张 / 出吧」写在同一句里 = 确认这一版 + 同意出图。确认门照旧：必须有点头的话，单说「出吧」不算。
# 审核二号 E：默认关（limits.merged_consent=true 才开，待用户批准）；点头只认明确的确认词；结尾可带标点；有推迟/要等别人的话一律不合并
END = r'[。.！!~～\s]*$'
GEN_GO = re.compile(r'(?:[，,。.\s]*)(?:那就|就)?(?:出图|出|画|生成)(?:吧|啦|呀)?' + END + r'|(?:[，,。.\s]*)(?:那就|就)?(?:出|画|生成|来)\s*([1-9一二两三四五])\s*张(?:吧|图)?' + END)
NOD = CONFIRM_EXACT | {compact(x) for x in ('行', '好', '好的', 'ok', '可以')}
DEFER = re.compile(r'明天|后天|改天|下次|回头|晚点|晚些|晚一点|等会|等一会|等等|待会|一会儿|过会|之后|以后|先别|等.{0,10}(?:看完|看过|看了|确认|同意|回复|点头|说|定)')


def consent_count(text: str) -> int | None:
    """同一句里“点头 + 要出几张”：返回张数（「出吧」= 1 张）；不是这种说法返回 None。"""
    t = nfkc(text).strip()
    m = GEN_GO.search(t)
    if not m or m.start() == 0:
        return None
    head = compact(t[:m.start()])
    if DEFER.search(t):
        return None
    if not head or head not in NOD \
            or _has(t[:m.start()], NEGATION) or _has(t[:m.start()], MODIFY) or _has(t[:m.start()], QUESTION):
        return None
    g = m.group(1)
    return 1 if not g else (int(g) if g.isdigit() else CN_NUM.get(g))


def generation_count(text: str) -> int | None:
    t = nfkc(text)
    m = GEN_REQ.search(t)
    if not m:
        return None
    if selection_context_blocked(t) or ACTION_PAST.search(t) or DEFER.search(t):
        return None
    before = re.split(r'[，,。；;！!\n]', t[:m.start()])[-1]
    after = re.split(r'[，,。；;！!\n]', t[m.end():])[0]
    if authorization_block(before + m.group() + after, changes=False):
        return None
    g = m.group(1)
    return int(g) if g.isdigit() else CN_NUM.get(g)


def generation_permission(text: str) -> bool | None:
    """Explicit pause/resume of generation, separate from choosing its backend."""
    t = nfkc(text)
    # A report includes comma continuations within its sentence. Keep a question
    # mark with its sentence so a separate refusal after it stays effective.
    sentences = re.split(r'[。!]|\.(?=\s|$)|(?<=\?)', t)
    statements = [clause for sentence in sentences if not ACTION_REPORT.search(sentence)
                  for clause in REPLY_CLAUSES.split(sentence)
                  if not _has(clause, QUESTION) and not ACTION_PAST.search(clause)]
    if any(re.search(r'(?:先|只)(?:讨论|聊|研究|做方案|给方案)|先不出', c) for c in statements):
        return False
    related = [c for c in statements
               if re.search(r'生成|出图|生图|出吧|画吧|出一张|\b(?:generate|render)\b', c, re.I) or GEN_REQ.search(c)]
    if not related:
        return None
    if ACTION_CONDITION.search(t) or DEFER.search(t) or any(ACTION_NO.search(c) for c in related):
        return False
    # Capability questions do not change consent. A design request such as “做一张海报”
    # does not authorize a preview via a backend selected by default.
    if _has(t, QUESTION):
        return None
    affirmative = any((m := GEN_REQ.search(c)) and not m.group().startswith('做')
                      or re.search(r'(?:开始|直接|现在|可以|请).{0,4}(?:生成|出图|生图)|出(?:图)?吧|画吧', c)
                      for c in related)
    return True if affirmative else None


def is_video(text: str) -> bool:
    t = nfkc(text)
    return bool(VIDEO.search(t)) and not VIDEO_NOT.search(t) and not NOT_VIDEO.search(t)


def is_still_claim(text: str) -> bool:
    """用户说明要的是静图（「这是静态海报」「不是视频」）。"""
    t = nfkc(text)
    return bool(NOT_VIDEO.search(t) or (STILL.search(t) and not is_video(t)))


# ---- a9-dev8：意图由宿主判断（turn 的 intent），关键词只在危险方向兜底
# 危险方向 = 把不是确认的话当成确认 / 把不是同意的话当成同意。反方向（宿主说“不是确认”）一律听宿主的。
HARD_NO = ('不行', '不对', '不要', '不好', '不是', '不确认', '不满意', '别', '算了', '先等', '等等', '等一下', '还没', '再想想', '没想好',
           "don't", 'not ')
CHANGE_REQ = ('但', '不过', '可是', '改成', '换成', '改一下', '换一下', '再亮', '再暗', '再大', '再小', '加上', '加个', '去掉', '删掉',
              '重新', '而是', 'but', 'change', 'instead')
INTENT_REPLY = ('confirm', 'revise', 'question', 'unsure', 'delegate')
INTENT_MEDIA = ('still', 'video')
INTENT_CONSENT = ('yes', 'no')

# Action authorization uses the whole utterance for consent/generation and the
# relevant clause for a named backend. A positive prefix cannot erase a qualifier.
ACTION_NO = re.compile(r'不要|不用|不想|不能|不可以|不必|不保存|不存|不记|不生成|不出|不画|不选|不行|不对|不是|别|勿|禁止|算了|\b(?:no|not|never)\b|don[’\']t', re.I)
ACTION_CONDITION = re.compile(r'如果|假如|要是|除非|才(?:能|可以|用|生成|出)|等.{0,20}再|\b(?:if|unless|when)\b', re.I)
ACTION_PAST = re.compile(r'之前|以前|曾经|原来|原先|用过|过去|\b(?:previously|used to)\b', re.I)
ACTION_REPORT = re.compile(r'他说|她说|别人说|参考.{0,4}(?:写|说)|引用|例如|比如|\b(?:example|said)\b', re.I)


def authorization_block(text: str, *, changes: bool = True, past: bool = True) -> str | None:
    """Return a visible qualifier that prevents treating text as present consent."""
    t = nfkc(text)
    for rx in (ACTION_NO, ACTION_CONDITION, ACTION_REPORT):
        if hit := rx.search(t):
            return hit.group()
    if _has(t, QUESTION):
        return 'question'
    if past and (hit := ACTION_PAST.search(t)):
        return hit.group()
    if changes and (hit := _has(t, CHANGE_REQ)):
        return hit
    return None


def selection_affirmed(text: str, name: str) -> bool:
    """A bare option or a current affirmative use/selection, in its own clause."""
    t = nfkc(text).casefold()
    if _has(t, QUESTION) or ACTION_CONDITION.search(t):
        return False
    target = nfkc(name).casefold()
    # Quoted prose cannot select a tool. Keep quoted tool names as operands.
    unquoted = re.sub(r'“[^”]*(?:”|$)|「[^」]*(?:」|$)|『[^』]*(?:』|$)|《[^》]*(?:》|$)|"[^"]*(?:"|$)',
                      lambda m: m[0] if m[0][1:-1] == target else ' ', t)
    # A report governs its sentence, including comma, colon and line-break continuations.
    mentions = [clause for sentence in re.split(r'[。！!]', unquoted) if not ACTION_REPORT.search(sentence)
                for clause in re.split(r'[，,；;\n]|(?:不过|但是|但)|\bbut\b', sentence)
                if target and target in clause]
    # A refusal about the named tool cannot be read as an affirmative “用”.
    if any(ACTION_NO.search(clause) or re.search(r'不(?:再)?(?:使用|调用)', clause)
           for clause in mentions):
        return False
    for clause in mentions:
        if ACTION_PAST.search(clause):
            continue
        before, _, after = clause.partition(target)
        if not compact(before + after) or re.search(r'(?:用|选|选择|要|这次|这回|现在|use|choose)\s*$', before) \
                or (re.search(r'用.{0,10}$', before) and re.search(r'出图|生成|出一', after)):
            return True
        # Locality and cost may qualify a tool without being permission by themselves.
        if (re.search(r'(?:已批准|已授权|明确授权|请|这次|现在)\s*(?:使用|选用|选择|用)\s*'
                      r'(?:本地\s*(?:免费的?\s*)?|免费的?\s*)$', before)
                and not DEFER.search(t) and generation_permission(t) is not False):
            return True
    return False


def selection_context_blocked(text: str) -> bool:
    return bool(_has(text, QUESTION) or ACTION_CONDITION.search(text) or ACTION_REPORT.search(text))


def confirm_veto(text: str) -> str | None:
    """宿主说“用户确认了”，但这句话里有明显的否定、修改或疑问：返回撞上的词（HEX 就不当它是确认）。"""
    t = nfkc(text).casefold().replace('特别', '')
    if deferred := DEFER.search(t):
        return deferred.group()
    return authorization_block(t) or next((w for w in HARD_NO + CHANGE_REQ + ('?', '？', '吗') if w in t), None)


# ---- 记忆确认：HEX 问“以后都按这个来吗？”之后，用户的回答
MEM_YES = ('对', '是', '没错', '可以', '好', '记', '行', '嗯', '当然', 'ok', 'yes', '要')
MEM_NO = ('不对', '不是', '不要记', '别记', '不用记', '算了', '错了', '不行', '不需要', '不太对')
MEM_ACTION_NO = re.compile(r'(?:不要|不用|不想|不能|不必|不|别|勿)\s*(?:保存|存|记|删|撤|移|升级)|\b(?:no|not|never)\b|don[’\']t', re.I)
MEM_DEFER = re.compile(r'明天|后天|改天|下次|回头|晚点|晚些|晚一点|等会|待会|一会儿|过会'
                       r'|(?:以后|之后).{0,8}(?:再|保存|存|记|删|撤)|等.{0,20}(?:再|确认|同意|忙完)', re.I)


def memory_veto(text: str) -> bool:
    return bool(MEM_ACTION_NO.search(nfkc(text)) or MEM_DEFER.search(nfkc(text)) or ACTION_CONDITION.search(nfkc(text))
                or ACTION_REPORT.search(nfkc(text)) or _has(text, QUESTION)
                or _has(text, ('但', '不过', '可是', '改成', '换成', '修改', 'but', 'change', 'instead')))


def memory_reply(text: str) -> str:
    """'yes' / 'no' / 'other'。只有明确肯定才算记下；拿不准就不记（保守）。"""
    c = compact(text)
    low = nfkc(text).casefold()
    if any(w in low for w in MEM_NO) or c.startswith(('不', '别', 'no')) or MEM_ACTION_NO.search(low):
        return 'no'
    if memory_veto(text):
        return 'other'
    if c and c.startswith(MEM_YES) and not _has(text, QUESTION):
        return 'yes'
    return 'other'


# ---- 撤回口味：这句话里要有撤回的意思
WITHDRAW = re.compile(r'删|去掉|撤|忘了|忘掉|别再按|不要再按|不再按|作废|取消|不对了|不准了|已经不喜欢|不喜欢了|不用记|别记|forget|remove|delete', re.I)


def is_withdrawal(text: str) -> bool:
    return bool(WITHDRAW.search(nfkc(text)))


# ---- 视频 → 关键帧：用户同意先写一张静图
KEYFRAME_VALUE = re.compile(r'关键帧|静帧|静图|单帧|图片|海报|keyframe|still', re.I)
KEYFRAME_YES = re.compile(r'关键帧|静帧|静图|静态|海报|图片|不是视频|单帧|先写|好|可以|行|要|对|ok|yes', re.I)
VIDEO_PROMPT = re.compile(r'视频|\d+\s*秒|运镜|镜头(?:推进|拉远|移动|跟随|摇)|推镜|拉镜|转场|分镜|video|\bseconds?\b|camera (?:push|pull|pan|dolly|tracks?)|timelapse', re.I)


def agrees_keyframe(text: str) -> bool:
    return bool(KEYFRAME_YES.search(nfkc(text))) and not _has(text, ('不要', '不用', '别', '算了', '不写'))
