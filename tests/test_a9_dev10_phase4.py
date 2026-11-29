"""a9-dev10 第四阶段：模型卡按 2026-11-10 的资料更新；文化题材分级；对照评测工具。"""
import json
import struct
import zlib
from pathlib import Path

import pytest

from conftest import ok
from hexagent import engine, harness, models, store

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def harness_on(home, monkeypatch):
    monkeypatch.setenv('HEX_HARNESS', '1')


# ---------------------------------------------------------------- 模型卡
def test_updated_cards_say_what_is_current_and_cite_it():
    cards = models.cards()
    for mid in ('gpt-image', 'midjourney', 'seedream', 'nano-banana', 'flux'):
        c = cards[mid]
        assert c['current'], mid
        new = [f for f in c['facts'] if f['checked'] == '2026-11-10']
        assert new and all(f['source'].startswith('https://') and f['status'] in ('official', 'secondary') for f in new), mid
    assert not any('gpt-image-1' in f['claim'] for f in cards['gpt-image']['facts'])           # 旧版本的尺寸说法已经替换
    assert any('分开读' in f['claim'] and f['status'] == 'official' for f in cards['midjourney']['facts'])
    assert any(f['status'] == 'official' and '不支持负面提示' in f['claim'] for f in cards['flux']['facts'])


def test_model_card_handed_to_the_host_carries_what_is_current():
    engine.start('帮我画一只猫，用 Midjourney', [])
    ok({'brief': {'set': [{'aspect': '主体', 'value': '猫', 'source': 'user', 'quote': '一只猫'}]}})
    mc = engine.status().get('model_card')
    assert mc and mc['model'] == 'midjourney' and any('V8.2' in x for x in mc['current'])


# ---------------------------------------------------------------- 文化题材
def test_sacred_subjects_add_a_culture_check():
    engine.start('做一张藏地文化展的主视觉，用唐卡的色彩，要现代克制', [])
    ids = [x['id'] for x in harness.rubric(store.load_session())]
    assert 'c' in ids and '神圣' in harness.SACRED_CHECK


def test_ordinary_subjects_do_not():
    engine.start('帮我画一只猫', [])
    assert 'c' not in [x['id'] for x in harness.rubric(store.load_session())]


def test_aesthetics_has_the_culture_section():
    md = (ROOT / 'hexagent' / 'knowledge' / 'aesthetics.md').read_text(encoding='utf-8')
    assert '## 16. 文化题材' in md and '商业海报' in md


# ---------------------------------------------------------------- 对照评测工具
def _png(path: Path, rgb):
    raw = b''.join(b'\x00' + bytes(rgb) * 2 for _ in range(2))
    chunk = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 2, 2, 8, 2, 0, 0, 0))
                     + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


def test_cases_file_is_complete():
    cases = json.loads((ROOT / 'eval' / 'cases.json').read_text(encoding='utf-8'))['cases']
    assert len(cases) == 8 and len({c['id'] for c in cases}) == 8
    assert all(c['first'] and c['hard'] and c['watch'] for c in cases)


def test_blind_sheet_and_summary(tmp_path):
    import sys
    sys.path.insert(0, str(ROOT / 'tools'))
    import eval_sheet
    runs = tmp_path / 'runs'
    _png(runs / 'c4-car' / 'dev8' / '1.png', (200, 0, 0))
    _png(runs / 'c4-car' / 'dev10' / '1.png', (0, 0, 200))
    _png(runs / 'c1-still' / 'dev8' / '1.png', (0, 200, 0))          # 只有一个版本：跳过
    key = eval_sheet.build(runs, tmp_path / 'out', seed=1)
    assert list(key) == ['c4-car'] and set(key['c4-car'].values()) == {'dev8', 'dev10'}
    page = (tmp_path / 'out' / 'sheet.html').read_text(encoding='utf-8')
    assert page.count('data:image/png;base64,') == 2 and 'dev8' not in page and 'dev10' not in page   # 盲评页里看不出版本
    win = next(s for s, v in key['c4-car'].items() if v == 'dev10')
    t = eval_sheet.summarize(key, {'c4-car': {'pick': win, 'hard': {win: [0, 1, 2], 'A' if win == 'B' else 'B': [1]}}})
    assert t['dev10'] == {'wins': 1, 'ties': 0, 'hard_passed': 3, 'cases': 1} and t['dev8']['hard_passed'] == 1
