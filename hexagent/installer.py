"""多端本地安装与只读体检；只管理 HEX 条目，保留宿主的其余配置。"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

from . import __version__, export_prompt, store

CLIENTS = ('antigravity', 'claude', 'codex', 'workbuddy', 'doubao', 'dsh')
_PACKAGE = Path(__file__).resolve().parent
_RULES = """# HEX 常驻规则
- 用户提 hex / HEX 时，先调用 hex_start，brief 保留用户原话；有选择卡工具时传 ask_tool。
- 首轮必问：这次想用什么模型生图，还是直接给你提示词？已有明确选择则复用，不预设模型。
- 有 ask_pack 时优先弹选择卡，之后按 order 执行，不绕过用户确认。
- 出图或外部回图后记 review，从真实反馈沉淀口味记忆与自我迭代；不编造观察或用户接受。
"""
_AGENTS = {
    'hex-producer': '# HEX 执行出品人\n按 HEX order 推进需求、参考、提示词与工单，尊重用户确认；如实交付结果并记录 review。\n',
    'hex-critic': '# HEX 独立质检\n检查构图、光色、主体结构与参考一致性，记录真实观察；不代替用户确认，不虚报通过。\n',
}


def default_mcp_command(command: str = '', args: list[str] | None = None) -> tuple[str, list[str]]:
    if command:
        return command, list(args or [])
    if shutil.which('hexagent-mcp'):
        return 'hexagent-mcp', list(args or [])
    return sys.executable, list(args) if args is not None else ['-m', 'hexagent', 'mcp']


def _homes(hex_home: str, home_override: Path | None) -> tuple[Path, Path]:
    home = Path(home_override) if home_override is not None else store._safe_home()
    hhome = Path(hex_home) if hex_home else (home / '.hexagent' if home_override is not None else store.home())
    return home.resolve(), hhome.resolve()


def _server(hhome: Path, command: str, args: list[str] | None) -> dict:
    command, argv = default_mcp_command(command, args)
    env = {'HEX_HOME': str(hhome)}
    # 源码 checkout 的 -m 入口可能从任意宿主工作目录启动，需要动态提供模块所在目录。
    if command == sys.executable and argv[:3] == ['-m', 'hexagent', 'mcp'] \
            and not {'site-packages', 'dist-packages'}.intersection(_PACKAGE.parts):
        env['PYTHONPATH'] = str(_PACKAGE.parent)
    return {'command': command, 'args': argv, 'env': env}


def _json(path: Path) -> dict:
    if not path.exists():
        return {}
    obj = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(obj, dict):
        raise ValueError(f'{path} 应为 JSON 对象；请先修复，HEX 不会覆盖')
    return obj


def _dump(obj: dict) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def _json_merge(path: Path, server: dict, uninstall: bool) -> bytes | None:
    obj = _json(path)
    servers = obj.get('mcpServers', {})
    if not isinstance(servers, dict):
        raise ValueError(f'{path} 的 mcpServers 应为对象；请先修复，HEX 不会覆盖')
    if uninstall:
        if 'hex' not in servers:
            return None
        del servers['hex']
    else:
        if servers.get('hex') == server:
            return None
        servers['hex'] = server
    obj['mcpServers'] = servers
    return _dump(obj)


def _toml_lines(text: str) -> list[tuple[int, str, str]]:
    """只识别字符串之外的表头，避免把多行提示词里的 [mcp_servers.hex] 当配置。"""
    lines, offset, triple = [], 0, ''
    for line in text.splitlines(keepends=True):
        if not triple:
            m = re.match(r'^[ \t]*(\[\[?.*?\]\]?)[ \t]*(?:#.*)?(?:\r?\n)?$', line)
            lines.append((offset, line, m[1] if m else ''))
        i = 0
        while i < len(line):
            if triple:
                if triple == '"""' and line[i] == '\\':
                    i += 2
                    continue
                if line.startswith(triple, i):
                    i += 3
                    triple = ''
                else:
                    i += 1
            elif line[i] == '#':
                break
            elif line.startswith('"""', i) or line.startswith("'''", i):
                triple = line[i:i + 3]
                i += 3
            elif line[i] in ('"', "'"):
                quote = line[i]
                i += 1
                while i < len(line):
                    if line[i] == '\\' and quote == '"':
                        i += 2
                    elif line[i] == quote:
                        i += 1
                        break
                    else:
                        i += 1
            else:
                i += 1
        offset += len(line)
    return lines


def _toml_headers(text: str) -> list[tuple[int, str]]:
    return [(offset, header) for offset, _, header in _toml_lines(text) if header]


def _hex_table(header: str) -> bool:
    name = r'(?:hex|"hex"|\x27hex\x27)'
    root = r'(?:mcp_servers|"mcp_servers"|\x27mcp_servers\x27)'
    env = r'(?:env|"env"|\x27env\x27)'
    return bool(re.fullmatch(r'\[\s*' + root + r'\s*\.\s*' + name + r'(?:\s*\.\s*' + env + r')?\s*\]', header))


def _toml_merge(text: str, server: dict, uninstall: bool) -> str:
    section = ''
    root = r'(?:mcp_servers|"mcp_servers"|\x27mcp_servers\x27)'
    name = r'(?:hex|"hex"|\x27hex\x27)'
    for _, line, header in _toml_lines(text):
        if header:
            section = header
        if ((not section and re.match(r'^\s*' + root + r'\s*(?:=|\.)', line))
                or (re.fullmatch(r'\[\s*' + root + r'\s*\]', section)
                    and re.match(r'^\s*' + name + r'\s*(?:=|\.)', line))
                or re.fullmatch(r'\[\[\s*' + root + r'\s*\.\s*' + name + r'\s*\]\]', header)):
            raise ValueError('Codex TOML 使用内联表、点键或数组表定义 MCP；请先转换为标准 '
                             '[mcp_servers.hex] / [mcp_servers.hex.env] sections 后重试，原文件未修改')
    headers = _toml_headers(text)
    spans = [(pos, headers[i + 1][0] if i + 1 < len(headers) else len(text))
             for i, (pos, header) in enumerate(headers) if _hex_table(header)]
    for start, end in reversed(spans):
        text = text[:start] + text[end:]
    if uninstall:
        return text
    block = '[mcp_servers.hex]\ncommand = ' + json.dumps(server['command'], ensure_ascii=False)
    block += '\nargs = ' + json.dumps(server['args'], ensure_ascii=False) + '\n\n[mcp_servers.hex.env]\n'
    block += ''.join(f'{key} = {json.dumps(value, ensure_ascii=False)}\n' for key, value in server['env'].items())
    return text + ('' if not text or text.endswith('\n\n') else '\n' if text.endswith('\n') else '\n\n') + block


def _yaml_patch_merge(text: str, server: dict, uninstall: bool) -> str:
    cleaned = re.sub(r'(?:^|\n)[ \t]*# hex-agent-begin\b.*?# hex-agent-end[ \t]*(?=\n|$)', '\n', text, flags=re.S)
    cleaned = cleaned.strip('\r\n')
    if uninstall:
        return (cleaned + '\n') if cleaned else ''
    args_lines = ''.join(f'        - {json.dumps(str(a), ensure_ascii=False)}\n' for a in server['args'])
    env_lines = ''.join(f'        {k}: {json.dumps(str(v), ensure_ascii=False)}\n' for k, v in server['env'].items())
    block = (
        '# hex-agent-begin\n'
        '- insert:\n'
        '    id: mcp-hex\n'
        "    name: '@deepseek-ai/dsh-mcp-client'\n"
        '    config:\n'
        '      serverName: hex\n'
        '      transport: stdio\n'
        f"      command: {json.dumps(str(server['command']), ensure_ascii=False)}\n"
        f'      args:\n{args_lines}'
        f'      env:\n{env_lines}'
        '# hex-agent-end\n'
    )
    return (cleaned + '\n\n' + block) if cleaned else block


class _Plan:
    def __init__(self, roots: tuple[Path, Path]):
        self.roots = roots
        self.actions: list[dict] = []
        self.operations: list[tuple[str, Path, bytes | None]] = []

    def check(self, path: Path) -> None:
        resolved = path.resolve()
        if not any(resolved.is_relative_to(root) and resolved != root for root in self.roots):
            raise ValueError(f'拒绝操作安装目录以外的路径：{path}')
        # 包括指向根内的链接：卸载目录时也不能跟随链接删除其他位置。
        for parent in (path, *path.parents):
            if parent in self.roots:
                break
            if parent.is_symlink() or (hasattr(parent, 'is_junction') and parent.is_junction()):
                raise ValueError(f'拒绝操作链接路径：{parent}')

    def add(self, target: str, action: str, path: Path, data: bytes | None = None) -> None:
        self.check(path)
        self.actions.append({'target': target, 'action': action, 'path': str(path)})
        self.operations.append((action, path, data))

    def write(self, target: str, path: Path, data: bytes, backup: bool = False) -> None:
        self.check(path)
        if path.exists():
            old = path.read_bytes()
            if old == data:
                return
            if backup:
                bak = path.with_name(path.name + '.hex-bak')
                n = 0
                while bak.exists():
                    self.check(bak)
                    if bak.read_bytes() == old:
                        break
                    n += 1
                    bak = path.with_name(path.name + f'.hex-bak.{n}')
                else:
                    self.add(target, 'backup', bak, old)
        self.add(target, 'write', path, data)

    def remove(self, target: str, path: Path) -> None:
        self.check(path)
        if self.roots[1].is_relative_to(path.resolve()):
            raise ValueError(f'HEX_HOME 位于待卸载目录内，拒绝删除以保留数据：{path}')
        if path.exists():
            self.add(target, 'remove', path)

    def apply(self) -> None:
        for action, path, data in self.operations:
            self.check(path)
            if action == 'remove':
                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                # 备份必须在修改原配置之前完成；新备份不覆盖已有文件。
                if action == 'backup':
                    with path.open('xb') as stream:
                        stream.write(data)
                else:
                    temporary = None
                    try:
                        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + '.', delete=False) as stream:
                            temporary = Path(stream.name)
                            stream.write(data)
                        os.replace(temporary, path)
                    finally:
                        if temporary is not None and temporary.exists():
                            temporary.unlink()


def _layout(home: Path, hhome: Path) -> dict:
    plugin = home / '.gemini/config/plugins/hex-agent'
    return {
        'antigravity': (plugin / 'mcp_config.json', plugin / 'skills/hex-agent/SKILL.md', plugin),
        'claude': (home / '.claude.json', home / '.claude/skills/hex-agent/SKILL.md', home / '.claude/skills/hex-agent'),
        'codex': (home / '.codex/config.toml', home / '.agents/skills/hex-agent/SKILL.md', home / '.agents/skills/hex-agent'),
        'workbuddy': (home / '.workbuddy/mcp_config.json', home / '.workbuddy/skills/hex-agent/SKILL.md', home / '.workbuddy/skills/hex-agent'),
        'doubao': (None, hhome / 'exports/doubao-hex-prompt.md', hhome / 'exports/doubao-hex-prompt.md'),
        'dsh': (home / '.dsh/profiles/default/cordis.patch.yml', home / '.dsh/skills/hex-agent/SKILL.md', home / '.dsh/skills/hex-agent'),
    }


def _doubao_prompt(hhome: Path) -> bytes:
    # 导出器读取当前 HEX_HOME 的口味与审美；覆盖参数必须约束这些读取，退出时恢复环境。
    previous = os.environ.get('HEX_HOME')
    os.environ['HEX_HOME'] = str(hhome)
    try:
        return export_prompt.render_chat_prompt('doubao').encode('utf-8')
    finally:
        if previous is None:
            os.environ.pop('HEX_HOME', None)
        else:
            os.environ['HEX_HOME'] = previous


def install(target: str = 'all', *, hex_home: str = '', command: str = '', args: list[str] | None = None,
            dry_run: bool = False, uninstall: bool = False, home_override: Path | None = None) -> dict:
    targets = list(CLIENTS) if target == 'all' else list(dict.fromkeys(target.split(',')))
    if not targets or any(t not in CLIENTS for t in targets):
        return {'ok': False, 'errors': [f'非法 target：{target}；应为 all 或 {", ".join(CLIENTS)}']}
    home, hhome = _homes(hex_home, home_override)
    plan, notes = _Plan((home, hhome)), []
    result = {'ok': True, 'targets': targets, 'hex_home': str(hhome), 'dry_run': dry_run,
              'uninstall': uninstall, 'planned': plan.actions, 'notes': notes}
    try:
        server = _server(hhome, command, args)
        layout = _layout(home, hhome)
        for client in targets:
            config, skill, owned = layout[client]
            if client == 'doubao':
                if uninstall:
                    plan.remove(client, owned)
                else:
                    # dry-run 也列出导出动作，但不读取用户记忆、更不创建文件。
                    if dry_run:
                        plan.add(client, 'write', skill)
                    else:
                        plan.write(client, skill, _doubao_prompt(hhome))
                    notes.extend(['豆包纯聊天端：复制 ' + str(skill) + ' 的内容作为系统提示词。',
                                  '豆包桌面端 / Coze 支持 HTTP MCP 时，可运行 python tools/mcp_http_bridge.py --port 8765 接入。'])
                continue
            if client == 'antigravity':
                if uninstall:
                    plan.remove(client, owned)
                    continue
                legacy = home / '.gemini/config/mcp_config.json'
                plan.check(legacy)
                try:
                    if 'hex' in (_json(legacy).get('mcpServers') or {}):
                        notes.append('检测到旧的散装全局配置，确认插件生效后可按需移除旧条目避免重复')
                except (ValueError, OSError):
                    notes.append('旧的全局 MCP 配置无法读取，已保留原文件。')
                plugin = {'name': 'hex-agent', 'displayName': 'HEX 视觉创作助手',
                          'description': '构图组合、参考把关、口味记忆与自我迭代，帮你把创意做成满意的视觉作品。',
                          'suggestedPrompts': ['用 HEX 帮我做一张有张力的海报', '用 HEX 分析这张参考图，给我三个创作方向',
                                               '用 HEX 优化这张图，并记住我喜欢的光色']}
                plan.write(client, owned / 'plugin.json', _dump(plugin), backup=True)
                data = _json_merge(config, server, False)
                if data is not None:
                    plan.write(client, config, data, backup=True)
                for name, fallback in _AGENTS.items():
                    source = _PACKAGE.parent / 'docs/agents' / (name + '.md')
                    content = source.read_bytes() if source.is_file() else fallback.encode('utf-8')
                    plan.write(client, owned / 'agents' / (name + '.md'), content)
                plan.write(client, owned / 'rules/AGENTS.md', _RULES.encode('utf-8'))
                plan.write(client, owned / 'README.md', ('# HEX 视觉创作助手\n\n重载 Antigravity 插件后说「用 HEX 做张海报」。\n'
                           '先选出图模型或只要提示词，再按选择卡与工单推进；回图后用 review 记录反馈。\n'
                           '运行 hexagent doctor 可体检；hexagent install antigravity --uninstall 仅移除插件，保留记忆数据。\n').encode('utf-8'))
            else:
                plan.check(config)
                if client == 'codex':
                    text = config.read_bytes().decode('utf-8-sig') if config.exists() else ''
                    merged = _toml_merge(text, server, uninstall)
                    data = merged.encode('utf-8') if merged != text else None
                elif client == 'dsh':
                    text = config.read_bytes().decode('utf-8-sig') if config.exists() else ''
                    merged = _yaml_patch_merge(text, server, uninstall)
                    data = merged.encode('utf-8') if merged != text else None
                    if not uninstall:
                        notes.append('DeepSeek Harness（dsh）：已写入 Cordis MCP 补丁（mcp__hex__hex_*）与 Skill；若使用其他 profile，可复制 cordis.patch.yml 到对应 profile 目录。')
                else:
                    data = _json_merge(config, server, uninstall)
                if data is not None:
                    plan.write(client, config, data, backup=True)
            if uninstall:
                plan.remove(client, owned)
            else:
                plan.write(client, skill, (_PACKAGE / 'SKILL.md').read_bytes())
        if not dry_run:
            plan.apply()
    except (OSError, ValueError, RuntimeError) as exc:
        result.update(ok=False, errors=[str(exc)])
    return result


def _configured(config: Path, client: str) -> bool:
    try:
        if client == 'codex':
            text = config.read_text(encoding='utf-8-sig')
            headers = _toml_headers(text)
            for i, (pos, header) in enumerate(headers):
                if not _hex_table(header) or re.search(r'\.\s*(?:env|"env"|\x27env\x27)\s*\]', header):
                    continue
                end = headers[i + 1][0] if i + 1 < len(headers) else len(text)
                for _, line, _ in _toml_lines(text[pos:end]):
                    match = re.match(r'''^[ \t]*command[ \t]*=[ \t]*("(?:[^"\\\r\n]|\\.)*"|'[^'\r\n]*')[ \t]*(?:#.*)?\s*$''', line)
                    if match:
                        value = match[1]
                        command = json.loads(value) if value.startswith('"') else value[1:-1]
                        if isinstance(command, str) and command.strip():
                            return True
            return False
        if client == 'dsh':
            text = config.read_text(encoding='utf-8-sig')
            return 'id: mcp-hex' in text and '@deepseek-ai/dsh-mcp-client' in text and bool(re.search(r'^\s*command:\s*\S+', text, re.M))
        server = (_json(config).get('mcpServers') or {}).get('hex')
        command = server.get('command') if isinstance(server, dict) else None
        return isinstance(command, str) and bool(command.strip())
    except (OSError, ValueError, AttributeError):
        return False


def doctor(*, hex_home: str = '', home_override: Path | None = None) -> dict:
    home, hhome = _homes(hex_home, home_override)
    try:
        import PIL  # noqa: F401
        pillow = True
    except ImportError:
        pillow = False
    memory = {}
    for label, filename, key in (('tastes', 'taste.json', 'entries'), ('styles', 'styles.json', 'cards'),
                                 ('lessons', 'lessons.json', 'lessons'), ('discoveries', 'discovery.json', 'cards')):
        data = store.read_json(hhome / filename, {})
        rows = data.get(key) if isinstance(data, dict) else None
        memory[label] = len(rows) if isinstance(rows, list) else 0
    try:
        memory['sessions'] = sum(p.is_file() for p in (hhome / 'sessions').glob('*.json'))
    except OSError:
        memory['sessions'] = 0
    clients = {}
    for client, (config, skill, owned) in _layout(home, hhome).items():
        configured = _configured(config, client) if config is not None else False
        skill_installed = skill.is_file()
        installed = skill_installed and (configured if config is not None else True)
        if client == 'antigravity':
            installed = installed and (owned / 'plugin.json').is_file()
        clients[client] = {'installed': bool(installed), 'mcp_configured': configured,
                           'skill_installed': skill_installed,
                           'paths': [str(p) for p in (config, skill) if p is not None]}
    return {'ok': True, 'version': __version__, 'python': sys.version.split()[0], 'pillow': pillow,
            'hex_home': str(hhome), 'memory': memory, 'clients': clients}
