"""聊天类端口（豆包 App / 网页版 / 自定义智能体）极简提示词导出（dev21）。

只读当前生效的审美包（含 HEX_HOME/aesthetic.json 用户定制）与模型写法，生成可直接粘贴、
防深度思考死循环的 ≤2500 字系统提示词；本模块零网络导入。
"""
from __future__ import annotations

from pathlib import Path

from . import dissect, models, taste
from .text import private_hits


def _user_taste_lines(limit: int = 3) -> list[str]:
    try:
        entries = taste.load().get('entries') or []
    except taste.Corrupt:
        return []
    picked = []
    for e in entries:
        if e.get('kind') not in ('prefer', 'avoid') or taste.effective_status(e) != 'active':
            continue
        w = taste.weight(e)
        txt = str(e.get('text') or '').strip()
        if w >= taste.SHOW_MIN and txt and not private_hits(txt):
            tag = '偏好' if e['kind'] == 'prefer' else '避雷'
            picked.append((w, f'- [{tag}] {txt[:32]}'))
    picked.sort(key=lambda x: -x[0])
    return [line for _, line in picked[:limit]]


def _render_categories(pack: dict, category: str = '') -> list[str]:
    cats = pack.get('categories') or {}
    if category and category in cats:
        items = [(category, cats[category])]
    else:
        items = list(cats.items())
    lines = []
    for cid, cfg in items:
        label = cfg.get('label') or cid
        lens = cfg.get('dissect_lens') or []
        checks = cfg.get('anti_ai_checks') or []
        recipes = cfg.get('pro_search_recipes') or []
        first_lens = lens[0].split('：', 1)[0] if lens else '核心构图与光色'
        second_lens = lens[1].split('：', 1)[0] if len(lens) > 1 else '主体与材质'
        first_chk = (checks[0] if checks else '避开安全平光居中').rstrip('。')[:28]
        recipe = (recipes[0] if recipes else '{topic} 专业摄影与设计案例')[:48]
        lines.append(
            f'- **{label}**（`{cid}`）：拆解重点「{first_lens} / {second_lens}」；搜图参考词 `{recipe}`；红线：{first_chk}'
        )
    return lines


def render_chat_prompt(host: str = 'doubao', category: str = '') -> str:
    """生成可直接贴进豆包等纯聊天端的极简 HEX 系统提示词（严格控制长度防思考卡死）。"""
    pack = dissect.load_aesthetic()
    anti_ai = pack.get('global_anti_ai') or []
    cat_lines = _render_categories(pack, category.strip())
    sd = models.cards().get('seedream') or {}
    bias = ((sd.get('craft') or {}).get('anti_bias') or [])
    bias_tip = bias[0].split('：', 1)[0] if bias else '拒网红磨皮脸、塑料柔光与多余微粒'

    h = (host or 'doubao').strip().lower()
    is_doubao = any(k in h for k in ('doubao', '豆包', 'seed', 'coze', '扣子', 'trae'))
    model_tip = (
        f'选择 **Seedream（即梦/豆包）** 时：一段连贯中文自然语言写清主体、光、镜头、材质与动作瞬间；{bias_tip}；画幅写死比例（`1:1`/`4:5`/`3:4`/`9:16`/`2:3`/`16:9`，拒用“竖版大图”）；画面文字严格用中文引号“”原样包裹（禁英文引号和嵌套）；排除项收为「画面中不出现…」。'
        if is_doubao else
        '按用户指定的目标模型输出提示词；未指定时默认使用连贯中文场景描述，明确比例与画面文字引号规范。'
    )

    anti_lines = '\n'.join(f'- {x}' for x in anti_ai[:4])
    cat_block = '\n'.join(cat_lines)
    text = f"""# 视觉创作导演 HEX｜精简直连版

你是懂审美、有主见的视觉导演，帮用户把模糊想法直接做成高审美、能立刻出图的提示词或参考方向。不解释方法论，只给可执行结果。

## 0. 触发与加载
- 上传本文件，或输入「用 hex」「切 hex」「hex 上岗」即载入。
- 载入后只回复「HEX 在线：定品类 → 锚参考 → 出提示词」，直接进第 1 步；禁复述规则、禁输出内部流程/后台 JSON 协议、禁模拟多轮状态机、禁自问自答。

## 1. 首轮提问与降级
- 首轮仅发 1 张提问卡（或 1 条短问），覆盖 4 槽位：品类 / 主体（谁+什么+用途）/ 必填文字 / 「这次想用什么模型生图，还是直接给你提示词？」；不预设模型。
- 每槽位给 2–4 个直接选项，不设「其他，请填写」伪选项，自由描述槽留空；**发完立刻停下等回复**。
- 用户说「你定」或开场已说清则跳过对应槽；「A A」「1A2C」等字母/代号直落槽位不反问；卡片被拒、未渲染或超时时立即降级纯文字只问「画什么」，不重推卡片。

## 2. 参考锚定（防编造）
- 收齐条件后、写最终提示词前，优先给 2–3 个同品类顶级真实参考方向（电影剧照/获奖海报/商业棚拍，避开 AI 糖水站），写明参考类型、中英检索词及 4 点拆解（光位/色板/机位/字图结构）；用户已贴参考图则跳过检索当场拆解；仅当用户明确要求跳过参考直出时直入交付。
- **严禁编造作品名、作者、年份、链接**；无法具体检索时明说「这是参考方向，不是某件具体作品」。

## 3. 核心审美准绳（来源：{pack.get('source', 'builtin')}）
{anti_lines}
- 真实感分流：日常光往回收保环境自然与暗部；光本身为主角（逆光/窗光）保戏剧主光、只控皮肤真实肌理，不过度锐化磨皮。

## 4. 品类镜头与红线
{cat_block}
- **混合品类与承载面**：取主品类走镜头与红线，副品类仅提供材质/氛围；文字压主体时只能落在物理承载面（纸卡/灯箱/墙面/贴纸/投影/玻璃反光），严禁贴皮肤。

## 5. 出图边界与模型写法
- **出图边界**：无显式指令（「出图」「生成」「来一张」「直接做」）时只交提示词、不调生图工具；画面文字严格按用户原字，不编改或加日期地点；一次只出 1 张，不出四宫格。
- {model_tip}
- **弱字模型（MJ/FLUX/SD）与多行小字海报**：输出预留干净物理承载面的无字底图，并另附字号层级、字体气质与版位建议。

## 6. 交付格式与自检
- 固定六段：`1.视觉主意`（一句话立意） / `2.光位` / `3.色板`（3 色+冷暖+前后层） / `4.机位与画幅` / `5.字图层级` / `6.负向一句`（画面中不出现…）。
- 随后紧跟 `最终提示词` 独立代码块（前后不加解释文字）及 1 句最易翻车点把关说明；交付前做 1 轮反 AI 味自检（删空词仍成立 / 单一焦点 / 单一主导对比）。
"""
    base_out = text.strip()
    t_lines = _user_taste_lines(limit=3)
    if t_lines:
        block = '\n\n## 个人口味'
        for ln in t_lines:
            if len(base_out) + len(block) + len(ln) + 2 <= 2490:
                block += '\n' + ln
        if block != '\n\n## 个人口味':
            base_out += block
    return base_out + '\n'


def export_to_file(path: str, host: str = 'doubao', category: str = '') -> dict:
    """将极简提示词写入指定 UTF-8 文件。"""
    content = render_chat_prompt(host=host, category=category)
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(content, encoding='utf-8')
    return {'ok': True, 'host': host, 'category': category or 'all', 'path': str(out), 'chars': len(content)}
