"""Design-scope delegate after ask_first must unblock the host and must not become user_confirm.

Public CLI only. After a first-round ask is already out, a later user authorization
to keep designing (not a questionnaire answer, not a draft confirmation) is recorded
with intent.reply=delegate and consent=no. HEX should set delegated, leave confirmed
empty, and move off wait/ask_first. Host design choices are source=hex, not forged
user picks.

This documents an existing turn API; it does not add a new protocol layer.
"""
import json, os, subprocess, sys
from pathlib import Path

ROOT = Path(os.environ.get('HEX_AGENT_ROOT', str(Path(__file__).resolve().parents[1])))
PY = sys.executable

# Fragments as later cited from t1286u; ellipses included so the test uses the booked wording.
USER_AUTH = ("HEX ask_first的两问是普通可自主设计决定，用户t1286u原话"
             "‘不要…某些奇怪原因…停下来等我确认…设计就是要大胆’已授权。")
QUOTE = "不要…某些奇怪原因…停下来等我确认…设计就是要大胆"


def _env(home):
    e = {k: v for k, v in os.environ.items() if not k.startswith('HEX_')}
    e.update({'HEX_AESTHETIC': '0', 'HEX_NO_GEN': '1', 'HEX_NO_ADAPTER': '1',
              'HEX_HOME': str(home), 'HOME': str(home), 'USERPROFILE': str(home),
              'CODEX_HOME': str(home / '.codex-none'), 'PYTHONIOENCODING': 'utf-8'})
    return e


class Cli:
    def __init__(self, home):
        self.home = home

    def __call__(self, *argv):
        p = subprocess.run([PY, '-m', 'hexagent', *argv], cwd=ROOT, env=_env(self.home),
                           capture_output=True, text=True, encoding='utf-8')
        assert p.returncode == 0, p.stderr or p.stdout
        return json.loads(p.stdout)

    def start(self, brief, caps='see'):
        return self('start', '--brief', brief, '--caps', caps)

    def turn(self, payload):
        return self('turn', '--json', json.dumps(payload, ensure_ascii=False))


def test_ask_first_then_design_delegate_does_not_confirm(tmp_path):
    cli = Cli(tmp_path)
    start = cli.start('做一张文舒民线下见面会海报。标题赴擂。画幅3:4。')
    assert start['ok'] is True
    assert (start.get('next') or {}).get('do') == 'understand'

    understood = cli.turn({
        'brief': {'set': [
            {'aspect': '用途', 'value': '线下见面会海报', 'source': 'user', 'quote': '线下见面会海报'},
            {'aspect': '主体', 'value': '文舒民', 'source': 'user', 'quote': '文舒民'},
            {'aspect': '画幅', 'value': '3:4', 'source': 'user', 'quote': '画幅3:4'},
            {'aspect': '模型', 'value': 'Seedream', 'source': 'hex', 'why': '本场已在用的出图路径，先记下来好写提示词'},
        ], 'unclear': []}
    })
    assert understood['ok'] is True
    assert (understood.get('order') or {}).get('step') == 'ask_first'

    asked = cli.turn({'ask': [
        {'aspect': '风格', 'q': '场面气质更靠近哪一种？',
         'options': ['暖室内侧光', '冷建筑硬边', '舞台脚光'],
         'why': '决定扩出的墙面色温'},
        {'aspect': '构图', 'q': '人物怎么安放？',
         'options': ['中景偏右下', '接近满高', '人物很小'],
         'why': '决定标题承载面'},
    ]})
    assert asked['ok'] is True
    assert (asked.get('order') or {}).get('wait') is True

    nxt = cli.turn({
        'user': USER_AUTH,
        'intent': {'reply': 'delegate', 'consent': 'no', 'quote': QUOTE},
        'brief': {'set': [
            {'aspect': '风格', 'value': '暖室内侧光，墙面承字', 'source': 'hex',
             'why': '与原照光线连续，是宿主设计选择，不是用户点选'},
            {'aspect': '构图', 'value': '中景偏右下，上方留标题空间', 'source': 'hex',
             'why': '给标题真实承载面，是宿主设计选择，不是用户点选'},
        ]}
    })
    assert nxt['ok'] is True, nxt.get('errors')
    assert nxt.get('errors') in (None, [],)

    step = (nxt.get('order') or {}).get('step')
    assert step not in ('wait', 'ask_first', 'ask', 'ask_range', 'ask_or_draft')
    assert (nxt.get('order') or {}).get('wait') is not True
    assert nxt.get('confirmed') in (None, False, {}) or not nxt.get('confirmed')

    # persisted session flags: delegated, confirm still empty
    sessions = list((tmp_path / 'sessions').glob('hx-*.json'))
    assert sessions, 'session file missing'
    state = json.loads(sessions[0].read_text(encoding='utf-8'))
    rec = state.get('session') if isinstance(state.get('session'), dict) else state
    assert rec.get('delegated') is True
    assert not rec.get('confirmed')
    # user wording actually booked
    blob = json.dumps(rec, ensure_ascii=False)
    assert QUOTE in blob
    assert 'user_confirm' not in json.dumps(nxt, ensure_ascii=False)
