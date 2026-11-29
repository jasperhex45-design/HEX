"""dev14（用户 2026-11-12 15:16 批准）/ dev15（16:25 批准）：方向（手法库选一种手法 + 用户收藏里借一个意外）→ 专业主参考（光源/机位/媒介/点缀色）
→ 一段场景描述的提示词（不写百分比）→ 出图后过关卡（dev17 起见 test_dev17_gate.py）。
只在自检循环里生效；这里打开 HEX_AESTHETIC（旧用例在 conftest 里关着）。"""
import pytest

from conftest import look, ok, rejected
from hexagent import engine, store
from test_a9_dev6_loop import VIS, codex_home   # noqa: F401
from test_a9_dev9_harness import SC, VISION, checks, image_done

CONCEPT = {'concept': '整片海是冷的灰蓝，只有她的红围巾是暖的',
           'technique': {'id': 'P5', 'why': '明日香的身影挡住标题一角，人和字咬在一起'}, 'twist': {'from': 'pins/海报/a.jpg', 'take': '人物只占画面一角，大片留白'}}
PROMPT = '整片海是冷的灰蓝，只有她的红围巾是暖的。' + VIS
EXTRACT = {'idea': '冷灰的大环境里一小块暖红', 'light': {'source': '阴天的天光', 'direction': '左后方低位侧逆光，偏软'},
           'composition': {'subject_pos': '右三分线，占画高 1/2'}, 'lens_angle': '平视略低，50mm', 'medium': '胶片颗粒，柔和高光',
           'accent': '红围巾', 'typography': '左侧竖排标题，细宋体，和海平线对齐'}
MAIN = {'id': 'm1', 'src': 'https://film-grab.com/2016/01/carol/', 'title': 'Carol（2015）剧照', 'found_by': 'host_search', 'query': 'Carol film still',
        'seen': 'image', 'seen_px': 1920, 'author': 'Todd Haynes / Edward Lachman', 'tier': 'A', 'main': True,
        'why': '对应「海报」的冷暖主次', 'takeaways': ['冷灰环境里一小块暖红'], 'role': '色光', 'use': 'inspiration', 'not_take': '不借人物和服装',
        'extract': EXTRACT}


@pytest.fixture(autouse=True)
def on(home, monkeypatch):
    monkeypatch.setenv('HEX_HARNESS', '1')
    monkeypatch.setenv('HEX_AESTHETIC', '1')
    lib = home / 'library'
    (lib / 'pins' / '海报').mkdir(parents=True)
    (lib / 'pins' / '海报' / 'a.jpg').write_bytes(b'x')
    (lib / 'pins.tsv').write_text('board\tfile\n海报\tpins/海报/a.jpg\n', encoding='utf-8')


def start(caps=('search', 'open', 'see'), *, preview=False):
    brief = '做一张明日香的海报'
    if preview:
        brief += '，现在请出图'
        caps = (*caps, 'generate')
    return engine.start(brief, list(caps), host='codex')


def _draft(prompt=PROMPT, **kw):
    return {'model': 'gpt-image', 'prompt': prompt, 'decisions': look('低位暖光', '深海军蓝与灰红', '人物位于画面右侧'), 'selfcheck': SC, **kw}


# ---------------------------------------------------------------- 1) 方向
def test_direction_picks_a_playbook_technique_and_borrows_from_the_library(codex_home):
    start()
    assert 'vision.concept' in rejected({'vision': VISION})
    assert 'vision.technique' in rejected({'vision': {**VISION, 'concept': CONCEPT['concept']}})
    assert '可选：P1' in rejected({'vision': {**VISION, **CONCEPT, 'technique': {'id': 'E3', 'why': '明日香站在枝头下'}}})   # 东方手法不能用在海报
    assert '说到这次的主题' in rejected({'vision': {**VISION, **CONCEPT, 'technique': {'id': 'P5', 'why': '人物挡住标题一角，更有层次'}}})
    assert 'vision.twist' in rejected({'vision': {**VISION, **CONCEPT, 'twist': {'from': 'pins/海报/nope.jpg', 'take': '留白'}}})
    t = ok({'vision': {**VISION, **CONCEPT}})['user_text']
    assert '这次用的手法是「图字咬合」' in t and '来自你收藏的 a.jpg' in t
    ok({'vision': {**VISION, 'feeling': '安静里带一点倔强的孤独感，再冷一点'}})   # 改 vision 不重写主意：沿用
    assert store.load_session()['vision']['twist']['from'] == 'pins/海报/a.jpg'


def test_order_shows_the_library_and_the_scene_paragraph(codex_home):
    start()
    o = ok({'user': '你定吧，别问了'})['order']
    assert 'P5' in o['vision']['playbook']['techniques'] and 'technique' in o['vision'] and '1 张图' in o['library']
    assert '一段场景描述' in o['prompt_order'] and '不写百分比' in o['prompt_order']


def test_technique_card_goes_in_before_the_scene_and_exemplars_are_compared(codex_home, home, preview_enabled):
    ex = home / 'library' / 'playbook' / 'poster' / 'P5-图字咬合'
    ex.mkdir(parents=True)
    (ex / 'A.jpg').write_bytes(b'x')
    start(preview=True)
    ok({'vision': {**VISION, **CONCEPT}})
    ok({'refs': [MAIN]})
    o = ok({'user': '你定吧，别问了'})['order']
    assert o['technique']['name'] == '图字咬合' and o['technique']['exemplars'][0].endswith('A.jpg'), o['step']
    assert o['prompt_order'].startswith('先照 technique 卡') and '程序排' in o['typeset']
    o = image_done(ok({'draft': _draft()}))['order']
    assert o['gate']['status'] == 'unverified'   # 有范例做标杆，但回执没给图的本机路径：拼不了，记“未验证”（dev17 关卡的用例在 test_dev17_gate.py）


def test_without_aesthetic_the_old_flow_is_unchanged(codex_home, monkeypatch):
    monkeypatch.setenv('HEX_AESTHETIC', '0')
    start()
    out = ok({'vision': VISION})
    assert '主意' not in out['user_text'] and 'prompt_order' not in out['order']


# ---------------------------------------------------------------- 2) 专业主参考 + 拆解（不算颜色面积）
@pytest.mark.parametrize('bad, msg', [
    ({'src': 'https://www.design006.com/detail-12345', 'title': '奶茶海报模板'}, 'design006'),
    ({'seen': 'page_text'}, '真的打开看过图'),
    ({'seen_px': 400}, 'seen_px'),
    ({'author': ''}, 'author'),
    ({'tier': 'C'}, 'traced_to'),
    ({'extract': None}, 'extract'),
    ({'extract': {**EXTRACT, 'medium': ''}}, 'medium'),
    ({'extract': {**EXTRACT, 'composition': {}}}, 'subject_pos'),
    ({'extract': {**EXTRACT, 'typography': ''}}, 'typography'),   # 海报要拆字
])
def test_main_ref_must_be_pro_seen_and_extracted(codex_home, bad, msg):
    start()
    ok({'vision': {**VISION, **CONCEPT}})
    assert msg in rejected({'refs': [{**MAIN, **bad}]})


@pytest.mark.parametrize("extract", [
    EXTRACT,
    {
        'idea': '每条记录从相同位置开始，便于扫描',
        'composition': {'subject_pos': '左侧对齐的条目，横线分隔'},
        'medium': '静态网页目录',
        'typography': '规格与样张层级分明',
    },
], ids=["photographic", "nonphotographic"])
def test_good_main_ref_passes_and_stock_alt_only_warns(codex_home, extract):
    start()
    ok({'vision': {**VISION, **CONCEPT}})
    alt = {**MAIN, 'id': 'a1', 'main': False, 'alt': True, 'src': 'https://unsplash.com/photos/abc', 'role': '构图'}
    alt.pop('extract')
    assert any('unsplash' in w for w in ok({'refs': [{**MAIN, 'extract': extract}, alt]}).get('warnings', []))
    assert store.load_session()['refs'][0]['extract'] == extract


# ---------------------------------------------------------------- 3) 提示词：一段场景描述
def test_prompt_has_no_percentages_and_pasted_quotes_only_warn(codex_home):
    engine.start('做一张明日香的海报，海边那种冷冷的安静感觉', ['search', 'open', 'see'], host='codex')
    ok({'vision': {**VISION, **CONCEPT}})
    ok({'refs': [MAIN]})
    assert '百分比' in rejected({'draft': _draft(prompt=PROMPT + '，灰蓝占 60%')})
    out = ok({'draft': _draft(prompt=PROMPT + '，海边那种冷冷的安静感觉')})
    assert any('原样贴了用户的话' in w for w in out['warnings'])


# ---------------------------------------------------------------- 4) 没有同题标杆就不比
def test_no_approved_image_means_no_comparison(codex_home, tmp_path, preview_enabled):
    from PIL import Image

    start(preview=True)
    ok({'vision': {**VISION, **CONCEPT}})
    draft = ok({'draft': _draft()})
    image = tmp_path / 'synthetic.png'
    Image.new('RGB', (32, 48), 'gray').save(image)
    out = ok({'outcome': {'ticket': draft['generation']['ticket']['draft_id'], 'status': 'completed',
                          'evidence': 'host_observed',
                          'artifacts': [{'label': 'synthetic color block', 'path': str(image)}]}})
    assert 'gate' not in out['order']
    assert ok({'inspect': {'checks': checks(), 'verdict': 'show'}})['inspect']['show_image']
