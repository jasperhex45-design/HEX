"""审核二号 night2 R37 探针：宿主猜的用途（source=hex）不算知道，也不拿来认用途。"""
import pytest
from tests.test_boxopt_flow import _first_round, S4


@pytest.mark.parametrize('guess', ['手机壁纸', '海报', '书籍封面', '头像', '欣赏用的场景插画'])
def test_host_guessed_use_still_asks_use(tmp_path, guess):
    asp, _ = _first_round(tmp_path, S4, [{'aspect': '主体', 'value': '女孩在咖啡馆窗边看书', 'source': 'user', 'quote': '女孩在咖啡馆窗边看书'},
                                        {'aspect': '用途', 'value': guess, 'source': 'hex', 'why': '用户没指定用途'}])
    assert '用途' in asp, (guess, asp)
    assert '包装' not in asp and '画面文字' not in asp, (guess, asp)   # 猜「海报」不该连带多问海报题
