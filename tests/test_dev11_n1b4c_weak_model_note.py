"""dev11 N1B4c：只有“像产品名的英文词”这一条证据时，模型备注是弱的（weak）——草稿不说「不需要你再提供」，
而是可见地说一句可纠正的话（N3d 起：「你提到的「名字」我当作画面参照；出图模型还没定…」）。另：「用 X 跑/出/生成」算在说模型（强）。
先写、在 dev11-snap-N1B4b 上跑一遍记下改前状态（标 control 的是对照）。只走公开入口（CLI）。"""
import pytest

from test_dev11_n1b4_ask_first_model import Cli, _draft, _round
from test_dev11_n1b4b_rework import _asked_style_and_model


def _draft_after(cli):
    o = _round(cli, '情绪', '看到这张图时想让人有什么感觉？', ['安静放松', '俏皮热闹'], '安静放松')
    assert o['order']['step'] == 'draft', o['order']
    d = _draft(cli, o)
    assert d['ok'], d.get('errors')
    return d['user_text']


@pytest.mark.parametrize('answer,name', [('要像 Cinema4D 渲染那种质感', 'Cinema4D'), ('像 IKEA 广告', 'IKEA')])
def test_n1b4c_product_name_only_is_a_weak_note_and_draft_says_so(tmp_path, answer, name):
    cli = Cli(tmp_path)
    o = _asked_style_and_model(cli, answer)
    mn = o.get('model_note') or {}
    assert mn.get('weak') is True and mn.get('quote') == answer, mn
    t = _draft_after(cli)
    assert '不需要你再提供' not in t, t
    assert f'你提到的「{name}」我当作画面参照；出图模型还没定，提示词先按通用写法——你用哪个模型告诉我，我按它的写法改' in t, t


@pytest.mark.parametrize('answer', ['我想用 SD 跑', '用 foo 出图就行'])
def test_n1b4c_use_x_to_run_is_strong_model_talk(tmp_path, answer):
    cli = Cli(tmp_path)
    o = _asked_style_and_model(cli, answer)
    mn = o.get('model_note') or {}
    assert mn.get('quote') == answer and not mn.get('weak'), mn
    t = _draft_after(cli)
    assert '不需要你再提供' in t and '我当作画面参照' not in t, t


@pytest.mark.parametrize('answer', ['我本地有个叫 MossDiffusion 的模型，先用它吧', '我电脑上装了 ComfyUI 这个工具'])
def test_n1b4c_control_product_name_with_model_words_stays_strong(tmp_path, answer):
    cli = Cli(tmp_path)
    o = _asked_style_and_model(cli, answer)
    mn = o.get('model_note') or {}
    assert mn.get('quote') == answer and not mn.get('weak'), mn
    t = _draft_after(cli)
    assert '不需要你再提供' in t and '我当作画面参照' not in t, t


def test_n1b4c_control_style_only_still_no_note(tmp_path):
    cli = Cli(tmp_path)
    o = _asked_style_and_model(cli, '暗调、暖一点')
    assert 'model_note' not in o
