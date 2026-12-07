"""Universal installer regression using synthetic homes and memory only."""
import json
import sys
from pathlib import Path

import pytest

from hexagent import __version__, backends, cli, engine, export_prompt, installer, opening, store, typeset


@pytest.fixture(autouse=True)
def isolated_user(tmp_path, monkeypatch):
    user_home = tmp_path / 'synthetic-user'
    monkeypatch.setattr(store, '_safe_home', lambda: user_home)
    monkeypatch.setenv('USERPROFILE', str(user_home))
    monkeypatch.setenv('HOME', str(user_home))
    monkeypatch.setenv('HEX_HOME', str(tmp_path / 'hexhome'))
    monkeypatch.delenv('HEX_TRANSCRIPT', raising=False)
    return user_home


def _json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')


def _snapshot(root):
    return {str(p.relative_to(root)): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in root.rglob('*') if p.is_file()}


def _config_paths(home):
    return (home / '.claude.json', home / '.codex/config.toml', home / '.workbuddy/mcp_config.json')


def test_all_dry_run_plans_every_target_without_creating_files(tmp_path, isolated_user):
    before = _snapshot(tmp_path)
    out = installer.install('all', dry_run=True, home_override=isolated_user)
    assert out['ok'], out
    assert {a['target'] for a in out['planned']} == set(installer.CLIENTS)
    assert all(a['action'] and a['path'] for a in out['planned'])
    assert _snapshot(tmp_path) == before
    assert not isolated_user.exists()


def test_all_install_writes_complete_packages_and_prompt(isolated_user):
    out = installer.install('all', home_override=isolated_user)
    assert out['ok'], out
    plugin = isolated_user / '.gemini/config/plugins/hex-agent'
    metadata = _json(plugin / 'plugin.json')
    assert metadata['name'] == 'hex-agent'
    assert metadata['displayName'] == 'HEX 视觉创作助手'
    assert all(word in metadata['description'] for word in ('构图组合', '参考把关', '口味记忆', '自我迭代'))
    assert len(metadata['suggestedPrompts']) == 3
    assert all(isinstance(p, str) and p.strip() for p in metadata['suggestedPrompts'])
    skill_bytes = (Path(installer.__file__).resolve().parent / 'SKILL.md').read_bytes()
    for relative in ('skills/hex-agent/SKILL.md', 'agents/hex-producer.md', 'agents/hex-critic.md',
                     'rules/AGENTS.md', 'README.md'):
        assert (plugin / relative).is_file(), relative
    assert (plugin / 'skills/hex-agent/SKILL.md').read_bytes() == skill_bytes
    rules = (plugin / 'rules/AGENTS.md').read_text(encoding='utf-8')
    for term in ('hex_start', 'ask_tool', '模型', '提示词', 'ask_pack', 'review'):
        assert term in rules
    hhome = (isolated_user / '.hexagent').resolve()
    for config in (plugin / 'mcp_config.json', isolated_user / '.claude.json',
                   isolated_user / '.workbuddy/mcp_config.json'):
        server = _json(config)['mcpServers']['hex']
        assert server['command']
        assert isinstance(server['args'], list)
        assert server['env']['HEX_HOME'] == str(hhome)
    for relative in ('.claude/skills/hex-agent/SKILL.md', '.agents/skills/hex-agent/SKILL.md',
                     '.workbuddy/skills/hex-agent/SKILL.md'):
        assert (isolated_user / relative).read_bytes() == skill_bytes
    toml = (isolated_user / '.codex/config.toml').read_text(encoding='utf-8')
    assert toml.count('[mcp_servers.hex]') == toml.count('[mcp_servers.hex.env]') == 1
    prompt = hhome / 'exports/doubao-hex-prompt.md'
    assert prompt.is_file() and prompt.read_text(encoding='utf-8').strip()
    prompt_text = prompt.read_text(encoding='utf-8')
    assert '这次想用什么模型生图，还是直接给你提示词？' in prompt_text
    assert '默认 Seedream' not in prompt_text and '默认 **Seedream' not in prompt_text
    notes = '\n'.join(out.get('notes', []))
    assert '系统提示词' in notes and '8765' in notes and 'mcp_http_bridge.py' in notes


def test_merge_idempotence_backups_and_uninstall_preserve_other_config(isolated_user):
    claude, codex, buddy = _config_paths(isolated_user)
    original_json = {'theme': '自定义', 'mcpServers': {'other': {'command': 'other', 'args': ['--keep']}},
                     'projects': {'synthetic': {'trust': True}}}
    _write_json(claude, original_json)
    _write_json(buddy, original_json)
    original_toml = ('model = "keep-model"\n# preserve this comment\n'
                     '[mcp_servers.other]\ncommand = "other"\nargs = ["--keep"]\n'
                     '[mcp_servers.other.env]\nKEEP = "yes"\n'
                     '[profiles.custom]\nmodel = "custom-model"\n')
    codex.parent.mkdir(parents=True, exist_ok=True)
    codex.write_text(original_toml, encoding='utf-8')
    originals = {p: p.read_bytes() for p in (claude, codex, buddy)}
    assert installer.install('all', home_override=isolated_user)['ok']
    for p, data in originals.items():
        assert p.with_name(p.name + '.hex-bak').read_bytes() == data
    for p in (claude, buddy):
        installed = _json(p)
        assert installed['theme'] == original_json['theme']
        assert installed['projects'] == original_json['projects']
        assert installed['mcpServers']['other'] == original_json['mcpServers']['other']
    assert original_toml in codex.read_text(encoding='utf-8')
    first = _snapshot(isolated_user)
    assert installer.install('all', home_override=isolated_user)['ok']
    assert _snapshot(isolated_user) == first
    data = isolated_user / '.hexagent/private-marker.json'
    _write_json(data, {'keep': True})
    assert installer.install('all', uninstall=True, dry_run=True, home_override=isolated_user)['ok']
    assert data.exists() and (isolated_user / '.claude/skills/hex-agent/SKILL.md').exists()
    assert installer.install('all', uninstall=True, home_override=isolated_user)['ok']
    assert _json(claude) == _json(buddy) == original_json
    assert codex.read_text(encoding='utf-8').strip() == original_toml.strip()
    assert _json(data) == {'keep': True}
    for relative in ('.gemini/config/plugins/hex-agent', '.claude/skills/hex-agent',
                     '.agents/skills/hex-agent', '.workbuddy/skills/hex-agent',
                     '.hexagent/exports/doubao-hex-prompt.md'):
        assert not (isolated_user / relative).exists(), relative
    assert installer.install('all', uninstall=True, home_override=isolated_user)['ok']


def test_antigravity_warns_about_legacy_entry_but_keeps_it(isolated_user):
    legacy = isolated_user / '.gemini/config/mcp_config.json'
    _write_json(legacy, {'mcpServers': {'hex': {'command': 'legacy'}, 'other': {'command': 'keep'}}})
    before = legacy.read_bytes()
    out = installer.install('antigravity', home_override=isolated_user)
    assert out['ok']
    assert '旧的散装全局配置' in '\n'.join(out['notes'])
    assert legacy.read_bytes() == before
    assert installer.install('antigravity', uninstall=True, home_override=isolated_user)['ok']
    assert legacy.read_bytes() == before


def test_doctor_is_readonly_reports_all_clients_and_memory(tmp_path, isolated_user):
    before = _snapshot(tmp_path)
    report = installer.doctor(home_override=isolated_user)
    assert report['ok'] and report['version'] == __version__
    assert report['python'] == sys.version.split()[0]
    assert isinstance(report['pillow'], bool)
    assert report['hex_home'] == str((isolated_user / '.hexagent').resolve())
    assert set(report['clients']) == set(installer.CLIENTS)
    assert all(not c['installed'] and not c['mcp_configured'] and not c['skill_installed']
               and isinstance(c['paths'], list) for c in report['clients'].values())
    assert report['memory'] == dict(tastes=0, styles=0, lessons=0, discoveries=0, sessions=0)
    assert _snapshot(tmp_path) == before
    assert installer.install('all', home_override=isolated_user)['ok']
    hhome = isolated_user / '.hexagent'
    for name, key, n in (('taste.json', 'entries', 2), ('styles.json', 'cards', 3),
                         ('lessons.json', 'lessons', 4), ('discovery.json', 'cards', 5)):
        _write_json(hhome / name, {key: [{'id': f'synthetic-{i}'} for i in range(n)]})
    for i in range(2):
        _write_json(hhome / f'sessions/hx-20261130-120000-000{i}.json', {'id': f'synthetic-{i}'})
    before = _snapshot(tmp_path)
    report = installer.doctor(home_override=isolated_user)
    assert all(c['installed'] for c in report['clients'].values())
    assert all(report['clients'][c]['mcp_configured'] for c in installer.CLIENTS if c != 'doubao')
    assert report['clients']['doubao']['mcp_configured'] is False
    assert report['memory'] == dict(tastes=2, styles=3, lessons=4, discoveries=5, sessions=2)
    assert _snapshot(tmp_path) == before
    (hhome / 'taste.json').write_text('{broken', encoding='utf-8')
    _write_json(hhome / 'styles.json', {'cards': 'invalid'})
    report = installer.doctor(home_override=isolated_user)
    assert report['ok'] and report['memory']['tastes'] == report['memory']['styles'] == 0


def test_cli_install_and_doctor_are_structured_and_isolated(tmp_path, isolated_user, capsys):
    before = _snapshot(tmp_path)
    assert cli.main(['install', 'all', '--dry-run']) == 0
    out = json.loads(capsys.readouterr().out)
    assert out['ok'] and {p['target'] for p in out['planned']} == set(installer.CLIENTS)
    assert _snapshot(tmp_path) == before
    assert cli.main(['doctor']) == 0
    out = json.loads(capsys.readouterr().out)
    assert out['ok'] and out['version'] == __version__ and set(out['clients']) == set(installer.CLIENTS)
    assert out['hex_home'] == str((tmp_path / 'hexhome').resolve())
    custom = tmp_path / 'custom-memory'
    assert cli.main(['install', 'claude', '--command', 'synthetic-mcp', '--hex-home', str(custom)]) == 0
    assert json.loads(capsys.readouterr().out)['ok']
    server = _json(isolated_user / '.claude.json')['mcpServers']['hex']
    assert server['command'] == 'synthetic-mcp' and server['env']['HEX_HOME'] == str(custom.resolve())
    assert cli.main(['doctor', '--hex-home', str(custom)]) == 0
    assert json.loads(capsys.readouterr().out)['hex_home'] == str(custom.resolve())
    assert cli.main(['install', 'claude', '--uninstall']) == 0
    assert json.loads(capsys.readouterr().out)['ok']
    assert 'hex' not in _json(isolated_user / '.claude.json').get('mcpServers', {})


def test_single_default_generic_backend_asks_model_or_prompt_first_round(home, monkeypatch):
    monkeypatch.setenv('HEX_HARNESS', '1')
    _write_json(home / 'backends.json', [{'id': 'synthetic', 'label': 'Synthetic generator',
                                        'model': 'generic', 'kind': 'host_builtin'}])
    out = engine.start('黑猫手机壁纸，俯拍，硬光黑白摄影，无文字', [], host='synthetic')
    assert out['ok'] and out['route']['default'] and out['route']['model'] == 'generic'
    questions = out['next']['suggested_ask']
    q = next(q for q in questions if q['aspect'] == '模型')
    assert q['q'] == '这次想用什么模型生图，还是直接给你提示词？'
    assert q['why'] == '不同模型和本机/外部途径的提示词写法与交付方式完全不同，先定好用模型直出还是只要提示词'
    assert q['feeds'] == ['提示词写法', '出图路线'] and q['score'] == 16
    assert q['options'] == backends.options(out['backends']['found'], cap=4)


@pytest.mark.parametrize('harness,model,default', [(False, 'generic', True), (True, 'gpt-image', True),
                                                 (True, 'generic', False)])
def test_model_question_keeps_existing_exclusions(harness, model, default):
    s = {'aspects': {}, 'messages': [{'role': 'user', 'text': '黑猫手机壁纸'}],
         'harness': harness, 'route': {'model': model}, 'backends': []}
    assert not [q for _, q in opening.candidates(s, [], [], default, 1) if q['aspect'] == '模型']


def test_invalid_target_and_damaged_json_are_not_overwritten(tmp_path, isolated_user):
    assert installer.install('codex,claude', dry_run=True, home_override=isolated_user)['ok']
    before = _snapshot(tmp_path)
    bad = installer.install('unknown', home_override=isolated_user)
    assert bad['ok'] is False and bad['errors'] and _snapshot(tmp_path) == before
    config = isolated_user / '.claude.json'
    config.parent.mkdir(parents=True)
    config.write_text('{ damaged config', encoding='utf-8')
    before = _snapshot(tmp_path)
    out = installer.install('claude', home_override=isolated_user)
    assert out['ok'] is False and out['errors']
    assert _snapshot(tmp_path) == before


def test_command_selection_and_windows_toml_strings(isolated_user, monkeypatch):
    monkeypatch.setattr(installer.shutil, 'which', lambda command: 'synthetic-found')
    assert installer.default_mcp_command() == ('hexagent-mcp', [])
    assert installer.default_mcp_command('custom', ['--custom']) == ('custom', ['--custom'])
    monkeypatch.setattr(installer.shutil, 'which', lambda command: None)
    assert installer.default_mcp_command() == (sys.executable, ['-m', 'hexagent', 'mcp'])
    command = r'C:\Program Files\Synthetic\python.exe'
    args = ['-m', 'hexagent', 'mcp', '"quoted"', r'C:\synthetic\中文']
    out = installer.install('codex', command=command, args=args, home_override=isolated_user)
    assert out['ok'], out
    text = (isolated_user / '.codex/config.toml').read_text(encoding='utf-8')
    assert f'command = {json.dumps(command, ensure_ascii=False)}' in text
    assert json.dumps(args, ensure_ascii=False) in text


def test_codex_replaces_only_hex_sections_in_the_middle(isolated_user):
    config = isolated_user / '.codex/config.toml'
    config.parent.mkdir(parents=True)
    prefix = 'model = "keep"\n# global comment\n'
    other = '[mcp_servers.other]\ncommand = "keep-other"\n'
    suffix = '[mcp_servers.hex-extra]\ncommand = "keep-extra"\n'
    config.write_text(prefix + '[mcp_servers.hex]\ncommand = "stale"\n' + other
                      + '[mcp_servers.hex.env]\nSTALE = "remove"\n' + suffix, encoding='utf-8')
    assert installer.install('codex', command='fresh', home_override=isolated_user)['ok']
    text = config.read_text(encoding='utf-8')
    assert prefix in text and other in text and suffix in text
    assert 'stale' not in text and 'STALE' not in text
    assert text.count('[mcp_servers.hex]') == text.count('[mcp_servers.hex.env]') == 1
    assert installer.install('codex', uninstall=True, home_override=isolated_user)['ok']
    text = config.read_text(encoding='utf-8')
    assert '[mcp_servers.hex]' not in text and '[mcp_servers.hex.env]' not in text
    assert prefix in text and other in text and suffix in text


def test_codex_preserves_multiline_fake_headers_and_replaces_quoted_hex(isolated_user):
    config = isolated_user / '.codex/config.toml'
    config.parent.mkdir(parents=True)
    prefix = ('model = "keep-model"\n'
              'developer_instructions = """\n'
              '[mcp_servers.hex]\ncommand = "keep-in-string"\n'
              '"""\n'
              "literal = '''\n[mcp_servers.hex.env]\nKEEP = 'yes'\n'''\n")
    other = '[mcp_servers.other]\ncommand = "keep-other"\n'
    config.write_text(prefix + '[mcp_servers."hex"] # synthetic quoted header\ncommand = "stale-command"\n'
                      + '["mcp_servers".\'hex\'."env"]\nSTALE = "remove"\n' + other, encoding='utf-8')
    assert installer.install('codex', command='fresh-command', home_override=isolated_user)['ok']
    text = config.read_text(encoding='utf-8')
    assert prefix in text and other in text
    assert 'stale-command' not in text and 'STALE' not in text
    assert installer.doctor(home_override=isolated_user)['clients']['codex']['mcp_configured']
    assert installer.install('codex', uninstall=True, home_override=isolated_user)['ok']
    assert config.read_text(encoding='utf-8').strip() == (prefix + other).strip()


@pytest.mark.parametrize('text', ['[mcp_servers.hex]\n', '[mcp_servers.hex]\ncommand = "unterminated\n',
                                 '[mcp_servers.hex]\ncommand = 123\n',
                                 '[mcp_servers.hex.env]\nHEX_HOME = "synthetic"\n'])
def test_doctor_does_not_call_empty_or_damaged_toml_configured(isolated_user, text):
    config = isolated_user / '.codex/config.toml'
    config.parent.mkdir(parents=True)
    config.write_text(text, encoding='utf-8')
    before = _snapshot(isolated_user)
    report = installer.doctor(home_override=isolated_user)
    assert report['ok'] and not report['clients']['codex']['mcp_configured']
    assert not report['clients']['codex']['installed']
    assert _snapshot(isolated_user) == before


@pytest.mark.parametrize('text', [
    '[mcp_servers]\nhex = { command = "old" }\n',
    'mcp_servers = { other = { command = "keep" } }\n',
    'mcp_servers.hex.command = "old"\n',
])
@pytest.mark.parametrize('uninstall', [False, True])
@pytest.mark.parametrize('dry_run', [False, True])
def test_nonsection_toml_mcp_layouts_fail_without_writes(isolated_user, text, uninstall, dry_run):
    config = isolated_user / '.codex/config.toml'
    config.parent.mkdir(parents=True)
    config.write_text(text, encoding='utf-8')
    before = _snapshot(isolated_user)
    out = installer.install('codex', uninstall=uninstall, dry_run=dry_run, home_override=isolated_user)
    assert out['ok'] is False and out['errors']
    assert _snapshot(isolated_user) == before
    assert not (isolated_user / '.agents/skills/hex-agent').exists()


def test_export_uses_override_memory_without_mutating_environment(tmp_path, isolated_user, monkeypatch):
    outside = tmp_path / 'unrelated-memory'
    monkeypatch.setenv('HEX_HOME', str(outside))
    seen = []
    def render(host):
        seen.append((host, store.home().resolve()))
        return 'synthetic export'
    monkeypatch.setattr(export_prompt, 'render_chat_prompt', render)
    assert installer.install('doubao', home_override=isolated_user)['ok']
    assert seen == [('doubao', (isolated_user / '.hexagent').resolve())]
    assert store.home() == outside and not outside.exists()


@pytest.mark.parametrize('client,relative', [('claude', '.claude.json'),
                                          ('workbuddy', '.workbuddy/mcp_config.json'),
                                          ('antigravity', '.gemini/config/plugins/hex-agent/mcp_config.json')])
@pytest.mark.parametrize('command', ['', '  ', 123])
def test_doctor_rejects_empty_or_nonstring_json_commands(isolated_user, client, relative, command):
    _write_json(isolated_user / relative, {'mcpServers': {'hex': {'command': command}}})
    assert installer.doctor(home_override=isolated_user)['clients'][client]['mcp_configured'] is False


def test_uninstall_preserves_hex_home_inside_plugin(isolated_user):
    plugin = isolated_user / '.gemini/config/plugins/hex-agent'
    data = plugin / 'private-data'
    assert installer.install('antigravity', hex_home=str(data), home_override=isolated_user)['ok']
    _write_json(data / 'marker.json', {'keep': True})
    before = _snapshot(isolated_user)
    out = installer.install('antigravity', hex_home=str(data), uninstall=True, home_override=isolated_user)
    assert not out['ok'] and out['errors']
    assert _snapshot(isolated_user) == before


def test_typeset_fonts_use_safe_home_when_hex_home_is_unset(isolated_user, monkeypatch):
    monkeypatch.delenv('HEX_HOME')
    expected = isolated_user / '.hexagent/fonts'
    assert not expected.exists()
    assert typeset.fonts_dir() == expected
    assert expected.is_dir() and list(expected.iterdir()) == []


def test_dsh_cordis_patch_install_preserve_and_uninstall(isolated_user):
    from hexagent import hosts

    key, prof = hosts.resolve('deepseekharness')
    assert key == 'dsh' and 'dsh-mcp-client' in prof['note']
    assert hosts.resolve('dsh')[0] == 'dsh'

    patch = isolated_user / '.dsh/profiles/default/cordis.patch.yml'
    patch.parent.mkdir(parents=True, exist_ok=True)
    existing = "- insert:\n    id: mcp-other\n    name: '@deepseek-ai/dsh-mcp-client'\n    config:\n      serverName: other\n"
    patch.write_text(existing, encoding='utf-8')

    dry = installer.install('dsh', dry_run=True, home_override=isolated_user)
    assert dry['ok'] and patch.read_text(encoding='utf-8') == existing

    out = installer.install('dsh', home_override=isolated_user)
    assert out['ok'], out
    text = patch.read_text(encoding='utf-8')
    assert 'id: mcp-other' in text and 'id: mcp-hex' in text and '@deepseek-ai/dsh-mcp-client' in text
    assert (patch.with_name('cordis.patch.yml.hex-bak')).is_file()
    skill = isolated_user / '.dsh/skills/hex-agent/SKILL.md'
    assert skill.read_bytes() == (Path(installer.__file__).resolve().parent / 'SKILL.md').read_bytes()

    doc = installer.doctor(home_override=isolated_user)
    assert doc['clients']['dsh']['installed'] and doc['clients']['dsh']['mcp_configured']

    # Idempotent reinstall + clean uninstall preserving existing patch
    assert installer.install('dsh', home_override=isolated_user)['ok']
    assert patch.read_text(encoding='utf-8').count('id: mcp-hex') == 1
    assert installer.install('dsh', uninstall=True, home_override=isolated_user)['ok']
    after = patch.read_text(encoding='utf-8')
    assert 'id: mcp-other' in after and 'id: mcp-hex' not in after
    assert not skill.exists()
