"""dev23 synthetic：参考来源格式、真实本地图尺寸与人物题材口味召回。"""
import pytest
from PIL import Image

from hexagent import aesthetic, dissect, models, refs, store, taste


def _ref(src):
    return {'src': src, 'found_by': 'operator', 'seen': 'image',
            'why': '参考人物的侧逆光', 'takeaways': ['侧逆光勾勒轮廓']}


@pytest.mark.parametrize('src', [
    'https://petapixel.com (Spider-Gwen...)',
    'https://a.com & https://b.com',
    'https://a.com和https://b.com',
    'https://a.com/shot 这里是人物参考的长篇说明',
    'https://a.com(Spider-Gwen...)',
])
def test_ref_rejects_concatenated_or_annotated_urls(src):
    errors = refs.validate(_ref(src), {'see'}, 0, {})
    assert any('单个可定位的真实链接' in e for e in errors)


@pytest.mark.parametrize('src', [
    'https://example.com/works?name=portrait&size=large',
    'https://example.com/Photo_(Title)',
    r'C:\Users\artist name\pictures\photo 01.png',
    '摄影作品：窗边人像',
    '用户图片:街头半身参考',
])
def test_ref_keeps_real_url_and_local_source_forms(src):
    assert not refs.validate(_ref(src), {'see'}, 0, {})


def _main_ref(path):
    return {**_ref('摄影作品'), 'local_path': str(path), 'main': True,
            'seen_px': 1920, 'tier': 'A', 'author': '真实摄影师',
            'extract': {'idea': '一束侧光分出人物与背景',
                        'composition': {'subject_pos': '人物偏左半身'},
                        'medium': '实拍摄影'}}


@pytest.mark.parametrize('size, accepted', [((799, 600), False), ((800, 600), True), ((600, 1000), True)])
def test_main_reference_verifies_actual_pixels(tmp_path, size, accepted):
    path = tmp_path / 'portrait.png'
    Image.new('RGB', size, (60, 40, 30)).save(path)
    errors, _ = aesthetic.check_pro_ref(_main_ref(path), 0, {'see'})
    assert bool(errors) is not accepted
    if not accepted:
        assert any('799px < 800px' in e for e in errors)


def test_main_reference_rejects_undecodable_file(tmp_path):
    path = tmp_path / 'broken.png'
    path.write_bytes(b'synthetic invalid image')
    errors, _ = aesthetic.check_pro_ref(_main_ref(path), 0, {'see'})
    assert any('可解码读取' in e for e in errors)


def test_figure_without_category_keywords_falls_back_to_film(home):
    dissect.save_user_aesthetic({'categories': {
        'film': {'keywords': []}, 'graphic_art': {'keywords': []},
    }}, replace=True)
    assert dissect.classify_category('一位女士站在空旷台阶上') == 'film'
    assert dissect.classify_category('三角形与圆形抽象几何构成') == 'graphic_art'


@pytest.mark.parametrize('brief, expected', [
    ('给模特做一套 蜘蛛侠 的格温cos 大片 妆造符合角色 衣着考究', 'film'),
    ('宋代水墨孤舟留白意境图', 'graphic_art'),
    ('纯排字展览海报', 'poster'),
    ('抽象几何平面构成', 'graphic_art'),
])
def test_category_recognizes_cos_without_changing_graphic_art(brief, expected):
    assert dissect.classify_category(brief) == expected


def test_cos_portrait_recalls_synonym_tagged_tastes(home):
    samples = [('人像大透视', ['人像']), ('多变布光', ['写真']),
               ('高定服装', ['服装']), ('摄影参考白名单', ['时尚']),
               ('低机位透视', ['构图']), ('保留真实暗部', ['光影'])]
    entries = [{'id': f't-{i}', 'kind': 'prefer', 'text': text, 'tags': tags,
                'status': 'active', 'evidence': [{'strength': 1.0, 'at': store.now(), 'how': 'said'}]}
               for i, (text, tags) in enumerate(samples)]
    taste.save({'version': 1, 'entries': entries})
    hints = taste.hints('格温cos 大片，妆造与衣着考究，贴地广角仰拍，侧逆光', limit=10)
    assert {h['text'] for h in hints['personal']} == {text for text, _ in samples}
    assert not taste.hints('纯几何图形')['personal']


def test_nano_aliases_resolve_and_flow_is_unknown():
    for name in ('nano 2.1', 'nano2.1', 'nano banana 2.1'):
        assert models.resolve(name)['id'] == 'nano-banana'
    assert models.resolve('FLOW') is None
