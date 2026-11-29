from pathlib import Path

from hexagent import cli, mcp_server


ROOT = Path(__file__).resolve().parents[1]


def test_source_and_installed_full_guides_stay_identical():
    assert (ROOT / 'SKILL.md').read_bytes() == (ROOT / 'hexagent/SKILL.md').read_bytes()


def test_mcp_start_description_carries_current_first_question_contract():
    description = next(tool['description'] for tool in mcp_server.TOOLS if tool['name'] == 'hex_start')
    assert 'ask_first' in description
    assert 'route.default' in description
    assert '不用再问用户用哪个出图' not in description


def test_short_guide_preserves_observation_and_fix_budget(monkeypatch):
    monkeypatch.setenv('HEX_HARNESS', '1')
    guide = cli.guide_text()
    assert 'observed_status' in guide
    assert 'fix_selected' in guide
    assert 'host_declared' in guide
