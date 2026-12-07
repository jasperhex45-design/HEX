"""HEX 自动化发版与变更前置门禁（dev21）：预防已知共性 Bug、部署漂移与架构回流。

用法：
  python tools/preflight.py [--check-installed] [--json]
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BANNED_CORE_IMPORTS = re.compile(r'^\s*(?:import|from)\s+(?:socket|urllib|http|requests|httpx|aiohttp|subprocess)\b', re.M)
MAX_ENGINE_LINES = 2200
MAX_DOUBAO_PROMPT_CHARS = 2800


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_checks(check_installed: bool = False) -> dict:
    errors: list[str] = []
    warnings: list[str] = []

    # 1. 版本一致性
    init_text = (ROOT / 'hexagent' / '__init__.py').read_text(encoding='utf-8')
    pyproj_text = (ROOT / 'pyproject.toml').read_text(encoding='utf-8')
    readme_text = (ROOT / 'README.md').read_text(encoding='utf-8')
    m_init = re.search(r"__version__\s*=\s*['\"]([^'\"]+)['\"]", init_text)
    m_pyp = re.search(r'^version\s*=\s*"([^"]+)"', pyproj_text, re.M)
    ver_init = m_init.group(1) if m_init else ''
    ver_pyp = m_pyp.group(1) if m_pyp else ''
    if not ver_init or ver_init != ver_pyp:
        errors.append(f'version_mismatch: __init__={ver_init!r} pyproject={ver_pyp!r}')
    elif ver_init not in readme_text and ver_init.replace('.dev', '-dev') not in readme_text:
        errors.append(f'version_missing_in_readme: {ver_init}')

    # 2. SKILL.md 同步一致性
    root_skill = ROOT / 'SKILL.md'
    pkg_skill = ROOT / 'hexagent' / 'SKILL.md'
    if not root_skill.is_file() or not pkg_skill.is_file():
        errors.append('missing_skill_file')
    elif _sha(root_skill) != _sha(pkg_skill):
        errors.append('skill_desync: SKILL.md 与 hexagent/SKILL.md 字节不一致')

    if check_installed:
        home = Path.home()
        for label, p in (
            ('workbuddy', home / '.workbuddy' / 'skills' / 'hex-agent' / 'SKILL.md'),
            ('agents', home / '.agents' / 'skills' / 'hex-agent' / 'SKILL.md'),
            ('antigravity', home / '.gemini' / 'config' / 'skills' / 'hex-agent' / 'SKILL.md'),
            *((('dsh', home / '.dsh' / 'skills' / 'hex-agent' / 'SKILL.md'),) if (home / '.dsh').exists() else ()),
        ):
            if p.is_file():
                if _sha(p) != _sha(root_skill):
                    errors.append(f'installed_skill_desync: {label} ({p}) 与源码 SKILL.md 不一致')
            else:
                warnings.append(f'installed_skill_not_found: {label} ({p})')

    # 3. hexagent/*.py 静态安全边界：零网络/子进程导入，且除 store.py 外不裸用 Path.home()
    core_files = sorted((ROOT / 'hexagent').glob('*.py'))
    for p in core_files:
        txt = p.read_text(encoding='utf-8')
        if BANNED_CORE_IMPORTS.search(txt):
            errors.append(f'banned_import_in_core: {p.name}')
        if p.name != 'store.py' and 'Path.home()' in txt:
            errors.append(f'bare_path_home: {p.name} 应通过 store._safe_home()/store.home() 获取路径')

    # 4. Python 3.10 AST 语法门禁
    for p in core_files + sorted((ROOT / 'tools').glob('*.py')):
        try:
            ast.parse(p.read_text(encoding='utf-8'), filename=str(p), feature_version=(3, 10))
        except SyntaxError as exc:
            errors.append(f'py310_syntax_error: {p.name}:{exc.lineno}: {exc.msg}')

    # 5. engine.py 防回流膨胀门禁
    eng_lines = len((ROOT / 'hexagent' / 'engine.py').read_text(encoding='utf-8').splitlines())
    if eng_lines > MAX_ENGINE_LINES:
        errors.append(f'engine_bloat: engine.py 当前 {eng_lines} 行，超过上限 {MAX_ENGINE_LINES}')

    # 6. MCP 精确 6 工具与豆包极简提示词导出检查
    try:
        from hexagent import export_prompt, mcp_server
        tool_names = {t['name'] for t in mcp_server.TOOLS}
        expected = {'hex_start', 'hex_turn', 'hex_status', 'hex_taste', 'hex_style', 'hex_guide'}
        if tool_names != expected:
            errors.append(f'mcp_tools_drift: got={sorted(tool_names)}')
        dp = export_prompt.render_chat_prompt('doubao')
        if len(dp) > MAX_DOUBAO_PROMPT_CHARS:
            errors.append(f'doubao_prompt_too_long: {len(dp)} > {MAX_DOUBAO_PROMPT_CHARS}')
        if '停下' not in dp or 'AI' not in dp:
            errors.append('doubao_prompt_missing_core_rules')
    except Exception as exc:  # noqa: BLE001
        errors.append(f'runtime_import_failed: {type(exc).__name__}: {exc}')

    # 7. 规则一致性、防死知识、防私有路径泄漏与反向触发词门禁（dev23）
    skill_text = root_skill.read_text(encoding='utf-8') if root_skill.is_file() else ''
    if 'Qwen 2.1` + `MOSS' in skill_text or 'Qwen 2.1（' in skill_text:
        errors.append('skill_render_route_drift: SKILL.md 仍残留旧默认 Qwen 2.1 + MOSS，应与 hex_render.py 主力 MOSS + Krea 2 双采对齐')
    for bad_tok in (r'D:\hex', r'C:\Users\1', 'run_shanqiao.py'):
        if bad_tok in skill_text:
            errors.append(f'personal_path_leak_in_skill: 通用 SKILL.md 不应包含本机私有路径或专属脚本（{bad_tok}）')
    craft_path = ROOT / 'hexagent' / 'knowledge' / 'craft.json'
    if craft_path.is_file():
        craft_txt = craft_path.read_text(encoding='utf-8')
        if '不看镜头' in craft_txt:
            errors.append('knowledge_negative_gaze_cue: craft.json 含“不看镜头”反向触发词，应改为具体画外视线与微动作描写')
    try:
        from hexagent import craft as _craft
        g_photo = _craft.grammar('photo', 'film')
        for req_key in ('selection_protocol', 'camera_angles', 'focal_lengths', 'candid_pose_bank', 'wardrobe_craft'):
            if not g_photo.get(req_key):
                errors.append(f'dead_aesthetic_knowledge: visual_grammar.json 的 {req_key} 未被 craft.grammar() 透传到运行时')
        if '12_18mm' not in (g_photo.get('focal_lengths') or {}):
            errors.append('missing_foreshortening_focal: craft.grammar() 缺少 12_18mm 超广角大透视焦段')
        if len(_craft.recommend_lighting('时尚高定特写', limit=3)) < 2:
            errors.append('lighting_router_broken: craft.recommend_lighting() 需返回至少 2 套不同光型')
        from hexagent import composer as _composer
        comp_chk = _composer.compose_directions('时尚人像写真', category='film', max_options=4)
        if len((comp_chk.get('question') or {}).get('options') or []) < 3:
            errors.append('composer_options_too_few: composer.compose_directions() 需返回至少 3 套导演组合选项')
        neg_chk = _composer.compose_directions('不要俯拍，拍一组时尚人像写真', category='film', max_options=3)
        if any(r.get('angle_id') in ('high_angle', 'top_down_90') for r in (neg_chk.get('recipes') or [])):
            errors.append('composer_negation_leak: “不要俯拍”仍生成了俯拍机位配方')
        if (neg_chk.get('recipes') or [{}])[-1].get('id') != 'rcp-auto':
            errors.append('composer_auto_dropped_at_3: max_options=3 时丢失自主安排出口 rcp-auto')
        from hexagent import contracts as _contracts, dissect as _dissect, refs as _refs
        if _dissect.classify_category('给模特做一套蜘蛛侠格温cos大片妆造符合角色') != 'film':
            errors.append('cos_portrait_misclassified: cos 人像大片未归入 film 品类')
        if _refs.valid_url_src('https://a.com & https://b.com') or _refs.valid_url_src('https://a.com (note)'):
            errors.append('composite_url_not_blocked: refs.valid_url_src 未拦截拼接假链接')
        if not callable(getattr(_contracts, 'check_draft_contracts', None)):
            errors.append('contracts_missing: hexagent.contracts 缺少 check_draft_contracts')
        if _composer.is_figure_brief('拍个 model 3 汽车广告', 'automotive'):
            errors.append('composer_vehicle_as_figure: “model 3 汽车广告”被误判为人物题材')
        if _composer.is_figure_brief('拍个 model 3 汽车广告，不要人物', 'automotive'):
            errors.append('composer_negated_figure_leak: “不要人物”被反向误判为人物题材')
    except Exception as exc:  # noqa: BLE001
        errors.append(f'aesthetic_runtime_check_failed: {type(exc).__name__}: {exc}')

    return {
        'ok': not errors,
        'version': ver_init,
        'engine_lines': eng_lines,
        'errors': errors,
        'warnings': warnings,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='HEX 变更前置与部署一致性检查')
    ap.add_argument('--check-installed', action='store_true', help='同时校验本机多端已安装的 SKILL.md 哈希')
    ap.add_argument('--json', action='store_true', help='输出完整 JSON 报告')
    args = ap.parse_args(argv)
    rep = run_checks(check_installed=args.check_installed)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
