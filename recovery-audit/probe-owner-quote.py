"""Public CLI replay. Session/checks/confirmations are synthetic; negative quote is t1288u."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from pytest import MonkeyPatch

sys.path[:0] = [str(Path.cwd()), str(Path.cwd() / 'tests')]
from hexagent import store
from test_a9_dev6_loop import codex_home
from test_dev17_gate import checks, to_inspect

QUOTE = '哎，不好看啊。你的整体的hex优化更新好了吗？'
ARTIFACT = '/workspace/fulei-poster-20261119/out/fulei-poster-v15-preview.jpg'


def cli(payload):
    result = subprocess.run(
        [sys.executable, '-m', 'hexagent', 'turn', '--json', json.dumps(payload, ensure_ascii=False)],
        capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


for case in ('literal', 'literal_host_confirm', 'affirmative'):
    with tempfile.TemporaryDirectory() as directory, MonkeyPatch.context() as env:
        for key in os.environ.copy():
            if key.startswith('HEX_'):
                env.delenv(key)
        env.setenv('HEX_HOME', directory)
        home = Path(directory)
        codex_home.__wrapped__(home, env)
        to_inspect(home)
        shutil.copyfile(ARTIFACT, home / 'out' / 'v1.png')
        cli({'inspect': {'checks': checks(), 'verdict': 'show'}})
        quote = '确认' if case == 'affirmative' else QUOTE
        payload = {'user': quote}
        if case == 'literal_host_confirm':
            payload['intent'] = {'reply': 'confirm', 'quote': quote}
        reply = cli(payload)
        follow = None if case == 'affirmative' else cli({'user': '确认'})
        print(json.dumps({'case': case, 'quote': quote, 'first_reply': reply.get('user_reply_is'),
                          'first_next': reply['next']['do'],
                          'followup_reply': follow.get('user_reply_is') if follow else None,
                          'followup_next': follow['next']['do'] if follow else None,
                          'confirmed': bool(store.load_session()['confirmed'])}, ensure_ascii=False))
