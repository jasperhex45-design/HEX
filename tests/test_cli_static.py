"""命令行端到端 + 静态边界（不联网、不调用生成接口、不含本机服务）。"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(args, home, stdin=None, transcript=None):
    env = {**os.environ, 'HEX_HOME': str(home), 'PYTHONIOENCODING': 'utf-8'}
    if transcript:
        env['HEX_TRANSCRIPT'] = str(transcript)
    p = subprocess.run([sys.executable, '-m', 'hexagent', *args], cwd=ROOT, env=env, input=stdin,
                       capture_output=True, text=True, encoding='utf-8')
    return p.returncode, json.loads(p.stdout)


def test_cli_roundtrip_with_transcript(tmp_path):
    tr = tmp_path / 't.jsonl'
    code, out = run(['start', '--brief', '我用 Midjourney 做一张 1:1 的猫咪头像'], tmp_path / 'h', transcript=tr)
    assert code == 0 and out['understood']['模型']['value'] == 'midjourney'
    payload = {'brief': {'set': [{'aspect': '主体', 'value': '猫咪', 'source': 'user', 'quote': '猫咪头像'}], 'unclear': []},
               'draft': {'model': 'midjourney', 'aspect_ratio': '1:1',
                         'prompt': 'a ginger cat portrait, head and shoulders centered, soft window light from the left, warm cream background',
                         'decisions': [{'aspect': '光', 'what': '左侧窗光', 'source': 'hex', 'why': '头像需要柔和立体的脸部', 'at': 'soft window light from the left'},
                                       {'aspect': '色调', 'what': '橘猫配奶油色背景', 'source': 'hex', 'why': '暖色衬毛色', 'at': 'warm cream background'},
                                       {'aspect': '构图', 'what': '头肩居中', 'source': 'hex', 'why': '头像会被裁成圆形', 'at': 'head and shoulders centered'}]}}
    code, out = run(['turn'], tmp_path / 'h', stdin=json.dumps(payload, ensure_ascii=False), transcript=tr)
    assert code == 0 and '--ar 1:1' in out['user_text']
    code, out = run(['turn', '--json', '{"user":"确认"}'], tmp_path / 'h', transcript=tr)
    assert code == 0 and out['user_text'].startswith('已确认')
    code, out = run(['turn', '--json', '{"bogus":1}'], tmp_path / 'h', transcript=tr)
    assert code == 1 and out['errors']
    rows = [json.loads(x) for x in tr.read_text(encoding='utf-8').splitlines()]
    assert len(rows) == 4 and rows[-1]['output']['ok'] is False


def test_cli_taste_commands(tmp_path):
    code, out = run(['taste', 'list'], tmp_path / 'h')
    assert code == 0 and out['entries'] == []
    code, out = run(['taste', 'forget', 't-nope'], tmp_path / 'h')
    assert code == 1


SRC = list((ROOT / 'hexagent').glob('*.py'))


def test_core_has_no_network_or_generation_calls():
    banned = re.compile(r'^\s*(?:import|from)\s+(?:socket|urllib|http|requests|httpx|aiohttp|subprocess)\b', re.M)
    for p in SRC:
        assert not banned.search(p.read_text(encoding='utf-8')), p.name


def test_user_facing_texts_do_not_mention_local_services():
    from hexagent import render
    blob = ' '.join(v for k, v in vars(render).items() if isinstance(v, str))
    assert not re.search(r'8188|comfy|本机|本地模型', blob, re.I)


def test_package_privacy_scan():
    from hexagent.text import private_hits
    files = [p for p in SRC if p.name != 'text.py'] + list((ROOT / 'knowledge').rglob('*')) + [ROOT / 'SKILL.md', ROOT / 'README.md']
    for p in files:
        if p.is_file():  # text.py 里是检测规则本身，不扫
            text = p.read_text(encoding='utf-8')
            text = re.sub(r'me@example\.com|token=abc', '', text)  # 测试用的假数据
            text = '\n'.join(l for l in text.splitlines() if 're.compile(' not in l)  # 检测规则本身不算
            assert private_hits(text) == [], p
