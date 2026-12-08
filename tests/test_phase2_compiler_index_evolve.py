"""阶段二 synthetic 回归：合成图、合成草稿，HEX_HOME 由 home fixture 隔离。"""
import json
import sys

import pytest

from hexagent import cli, compiler, dissect, evolve, library_index, store, text


@pytest.mark.parametrize('model', ['seedream', 'krea2', 'midjourney', 'sdxl', 'moss-image',
                                   'flux', 'nano-banana', 'gpt-image', 'qwen-image', 'generic'])
def test_compile_models(model):
    zh = model in {'seedream', 'qwen-image', 'gpt-image', 'generic'}
    values = ['蓝衣', '侧光', '俯拍'] if zh else ['blue coat', 'side light', 'overhead frame']
    decisions = [dict(aspect=a, what=v) for a, v in zip(['色', '光', '机位'], values)]
    kwargs = dict(subject='行人' if zh else 'walker', decisions=decisions, text_overlay=[' A·冬 '],
                  ratio='3:4', avoid=['水印' if zh else 'watermark'])
    out = compiler.compile_prompt(model, **kwargs)
    assert compiler.compile_prompt(model, **kwargs) == out
    assert out['model'] == model and out['language'] == ('zh' if zh else 'en')
    assert out['ok'] and out['missing_core'] == []
    prompt = out['prompt']
    assert prompt.startswith(values[2]) and prompt.index(values[1]) < prompt.index(values[0])
    assert [d['at'] for d in out['decisions']] == values
    assert all(text.compact(d['at']) in text.compact(prompt) for d in out['decisions'])
    assert all('at' not in d for d in decisions)
    if zh:
        assert '“ A·冬 ”' in prompt and '3:4' in prompt and '画面中不出现' in prompt
    if model == 'midjourney':
        assert prompt.endswith('--ar 3:4 --no watermark')
    if model in {'sdxl', 'moss-image'}:
        assert out['negative_prompt'] == 'watermark' and 'watermark' not in prompt
    if model in {'krea2', 'flux'}:
        assert 'watermark' not in prompt and not out['negative_prompt']
    if model == 'krea2':
        assert any('文字' in w for w in out['warnings'])


def test_compile_cli(capsys):
    args = ['compile', '--model', 'MJ', '--subject', 'runner', '--ratio', '3:4',
            '--decisions', json.dumps([dict(aspect='光', what='逆光', at='backlight')]),
            '--text', 'A', 'B', '--avoid', 'blur', '--avoid', 'logo']
    assert cli.main(args) == 0
    row = json.loads(capsys.readouterr().out)
    assert row['model'] == 'midjourney' and row['missing_core'] == ['色', '构图']
    assert 'backlight' in row['prompt'] and row['prompt'].endswith('--ar 3:4 --no blur, logo')
    assert cli.main(['compile', '--model', 'flux', '--decisions', '{}']) == 1
    assert not json.loads(capsys.readouterr().out)['ok']


def test_core_requires_individual_concrete_decisions():
    rows = [dict(aspect='光色构图', what='窗边柔光'), dict(aspect='光', what='随便')]
    out = compiler.compile_prompt('seedream', decisions=rows)
    assert out['missing_core'] == ['光', '色', '构图']
    assert all(d['at'] in out['prompt'] for d in out['decisions'])


@pytest.fixture
def library(home):
    from PIL import Image
    root = home / 'library'
    folder = root / 'test'
    folder.mkdir(parents=True)
    red = Image.new('RGB', (120, 200), (12, 5, 3))
    red.paste((255, 95, 15), (0, 0, 35, 200))
    red.save(folder / 'a.png')
    Image.new('RGB', (200, 120), (165, 205, 245)).save(folder / 'b.png')
    for skip in ('_boards', '_quarantine', '.private'):
        (folder / skip).mkdir()
        red.save(folder / skip / 'ignored.jpg')
    return root


def test_index_reuse_search_and_cli(library, capsys, monkeypatch):
    from PIL import Image
    query = '暗调 高反差 红橙 竖版'
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in library.rglob('*.png')}
    assert not dissect.scan_library(query=query)
    ordinary = dissect.scan_library(query='test')
    assert cli.main(['index-library', '--library-dir', str(library)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report['ok'] and report['total'] == report['indexed'] == 2
    rows = library_index.load_index()
    a, b = rows['test/a.png'], rows['test/b.png']
    assert (a['width'], a['height'], a['aspect'], a['ratio']) == (120, 200, 'portrait', 0.6)
    assert (a['temperature'], a['brightness'], a['contrast'], a['color_tags']) == ('warm', 'dark', 'high', ['红橙'])
    assert (b['aspect'], b['temperature'], b['brightness'], b['contrast'], b['color_tags']) == (
        'landscape', 'cool', 'bright', 'soft', ['钴蓝'])
    assert a['category'] == 'test'
    with monkeypatch.context() as mp:
        mp.setattr(Image, 'open', lambda *args: pytest.fail('重复解码'))
        second = library_index.build_index()
        assert second['reused'] == 2 and second['indexed'] == 0
        hit = dissect.scan_library(query=query)[0]
        assert hit['name'] == 'a.png' and hit['visual_profile']['brightness'] == 'dark'
    assert all((p.read_bytes(), p.stat().st_mtime_ns) == identity for p, identity in before.items())
    Image.new('RGB', (20, 20), 'white').save(library / 'test' / 'a.png')
    assert not dissect.scan_library(query='暗调')
    changed = library_index.build_index()
    assert (changed['reused'], changed['indexed']) == (1, 1)
    assert library_index.load_index()['test/a.png']['color_tags'] == ['黑白']
    (library / 'index.json').write_bytes(b'corrupt')
    assert library_index.load_index() == {}
    assert not dissect.scan_library(query=query)
    assert not any('visual_profile' in row for row in dissect.scan_library(query='test'))
    assert [r['score'] for r in ordinary] == [r['score'] for r in dissect.scan_library(query='test')]


def test_index_without_pillow(library, monkeypatch):
    from PIL import Image
    for name in ('other.jpg', 'other.webp'):
        Image.new('RGB', (35, 10), 'red').save(library / name)
    with monkeypatch.context() as mp:
        mp.setitem(sys.modules, 'PIL', None)
        assert library_index.build_index()['indexed'] == 4
        rows = library_index.load_index()
        row = rows['test/a.png']
        assert row['width'] == 120 and row['color_tags'] == []
        assert rows['other.jpg']['ratio'] == rows['other.webp']['ratio'] == 3.5
    assert library_index.build_index()['indexed'] == 4
    assert library_index.build_index(max_side=32)['indexed'] == 4


def test_rotated_jpeg_and_oversize_file(library, monkeypatch):
    from PIL import Image
    exif = Image.Exif()
    exif[274] = 6
    Image.new('RGB', (16, 8)).save(library / 'rotated.jpg', exif=exif)
    monkeypatch.setattr(Image, 'MAX_IMAGE_PIXELS', 1000)
    result = library_index.build_index()
    assert result['skipped'] == 2 and result['indexed'] == 1
    entry = library_index.load_index()['rotated.jpg']
    assert (entry['width'], entry['height'], entry['aspect']) == (8, 16, 'portrait')


def test_corrupt_index_does_not_propagate(library):
    library_index.build_index()
    path = library / 'index.json'
    data = json.loads(path.read_bytes())
    del data['entries'][0]['width']
    path.write_text(json.dumps(data), encoding='utf-8')
    assert library_index.build_index()['reused'] == 1
    path.write_bytes(b'[' * 2000 + b']' * 2000)
    assert library_index.load_index() == {}
    assert library_index.build_index()['indexed'] == 2


def test_evolution_candidates_are_readonly(home):
    known = '留白在左'
    recipe = dict(recipe_id='rcp-1', angle_id='side', shot_id='wide', light_id='rim')
    decisions = [dict(aspect='构图', what=known), dict(aspect='光', what='左侧窗光'),
                 dict(aspect='光', what='未落位', landed=False)]
    for sid, verdict in [('one', 'partial'), ('two', 'partial'), ('three', 'fail')]:
        draft = dict(model='krea2', decisions=decisions + [dict(aspect='色', what=sid)],
                     composition_prep=recipe)
        store.write_json(home / 'sessions' / (sid + '.json'), dict(
            id=sid, drafts=[draft, draft], reviews=[dict(verdict=verdict)]))
    store.write_json(home / 'taste.json', dict(entries=[dict(id='t', text=known, status='active')]))
    lesson = dict(id='l', text='检查轮廓', status='active', n=2, models=['krea2'],
                  sessions=['one', 'two'], cause='prompt_drop')
    store.write_json(home / 'lessons.json', dict(lessons=[lesson, dict(lesson, id='b', status='proven'),
                                                          dict(lesson, id='c', n=1)]))

    def snapshot():
        return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in home.rglob('*') if p.is_file()}

    before = snapshot()
    report = evolve.analyze()
    candidates = report['evolution_candidates']
    implicit = candidates['implicit_taste_candidates']
    assert {c['text'] for c in implicit} == {'左侧窗光', 'side / wide / rim'}
    assert all(c['sessions'] == ['one', 'two'] and c['count'] == 2 for c in implicit)
    assert [c['id'] for c in candidates['lesson_promotion_candidates']] == ['l']
    guard, = candidates['model_guard_candidates']
    assert guard['model'] == 'krea2' and guard['reviews_fail_or_partial'] == 3
    assert 'prompt_drop' in guard['suggestion']
    rendered = evolve.render_markdown(report)
    assert all(s in rendered for s in ('## 进化候选（待你确认）', '左侧窗光', '检查轮廓', 'prompt_drop'))
    assert not evolve.analyze(recent=1)['evolution_candidates']['implicit_taste_candidates']
    assert before == snapshot()
    empty = evolve.analyze(hex_home=str(home / 'absent'))
    assert not any(empty['evolution_candidates'].values()) and not (home / 'absent').exists()
