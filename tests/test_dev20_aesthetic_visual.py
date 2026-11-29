"""dev20：可替换审美包、按品类拆解、双阶段视觉拼图（参考联系图 + 成图对比板）及轻量单轮自审。"""
import json
from pathlib import Path

from PIL import Image
import pytest

from conftest import ok
from hexagent import aesthetic, cli, dissect, engine, mcp_server, visual


def _make_img(path: Path, color, size=(320, 400)) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', size, color).save(path)
    return str(path)


# ---------------------------------------------------------------- 1. 内置默认审美包 + 可替换机制
def test_default_aesthetic_has_four_categories_and_can_merge_replace_reset(home):
    eff = dissect.load_aesthetic()
    assert eff['source'] == 'builtin'
    assert set(eff['categories']) >= {'poster', 'film', 'graphic_art', 'product'}

    # 局部合并覆盖（比如添加自定义参考库目录 & 修改 poster 自查红线）
    extra_dir = str(home / 'my_posters')
    res = dissect.save_user_aesthetic({'library_dirs': [extra_dir], 'categories': {'poster': {'anti_ai_checks': ['自定义海报检查']}}})
    assert res['ok'] and res['source'] == 'user_merged'
    merged = dissect.load_aesthetic()
    assert merged['library_dirs'] == [extra_dir]
    assert merged['categories']['poster']['anti_ai_checks'] == ['自定义海报检查']
    assert 'film' in merged['categories']

    # 整包替换
    res2 = dissect.save_user_aesthetic({
        'global_anti_ai': ['只留我自己的原则'],
        'categories': {'editorial': {'label': '杂志排版', 'keywords': ['杂志'], 'pro_search_recipes': [], 'dissect_lens': [], 'anti_ai_checks': [], 'prompt_rules': []}},
    }, replace=True)
    assert res2['ok'] and res2['source'] == 'user_replaced'
    rep = dissect.load_aesthetic()
    assert list(rep['categories']) == ['editorial'] and rep['global_anti_ai'] == ['只留我自己的原则']

    # 重置回内置默认
    rst = dissect.reset_user_aesthetic()
    assert rst['ok'] and rst['reset'] is True and dissect.load_aesthetic()['source'] == 'builtin'


# ---------------------------------------------------------------- 2. 品类识别与海报文字分流
@pytest.mark.parametrize('text,use,expected', [
    ('做一张音乐节海报', '海报', 'poster'),
    ('雨夜古寺武士对峙电影分镜', '短片分镜', 'film'),
    ('无线蓝牙耳机棚拍', '电商主图', 'product'),
    ('宋代水墨孤舟留白意境图', '壁纸', 'graphic_art'),
])
def test_category_classification(text, use, expected):
    assert dissect.classify_category(text, use) == expected


def test_poster_text_strategy_splits_by_model_and_lines():
    s1 = dissect.poster_text_strategy('seedream', text_lines=1)
    assert s1['mode'] == 'direct_with_layout'
    s2 = dissect.poster_text_strategy('seedream', text_lines=4)
    assert s2['mode'] == 'clean_plate_then_typeset'
    s3 = dissect.poster_text_strategy('midjourney', text_lines=1)
    assert s3['mode'] == 'clean_plate_then_typeset'


# ---------------------------------------------------------------- 3. Pillow 视觉拼图生成
def test_visual_reference_board_and_review_board(tmp_path):
    r1 = _make_img(tmp_path / 'refs' / 'r1.png', (180, 40, 40))
    r2 = _make_img(tmp_path / 'refs' / 'r2.jpg', (40, 90, 180))
    r3 = _make_img(tmp_path / 'refs' / 'r3.png', (50, 140, 90))
    gen = _make_img(tmp_path / 'out' / 'gen.png', (200, 180, 120), size=(600, 800))

    board_out = str(tmp_path / 'boards' / 'ref_board.jpg')
    res_ref = visual.build_reference_board([
        {'path': r1, 'label': 'A', 'caption': '红黑剪影构图'},
        {'path': r2, 'label': 'B', 'caption': '冷蓝极简留白'},
        {'path': r3, 'label': 'C', 'caption': '低机位仰拍'},
    ], board_out)
    assert res_ref['ok'] and res_ref['count'] == 3 and Path(board_out).is_file()
    with Image.open(board_out) as im:
        assert im.width > 500 and im.height > 500

    rev_out = str(tmp_path / 'boards' / 'rev_board.jpg')
    res_rev = visual.build_review_board(gen, r1, out_path=rev_out)
    assert res_rev['ok'] and res_rev['has_ref'] is True and res_rev['crop_count'] == 2 and Path(rev_out).is_file()
    with Image.open(rev_out) as im:
        assert im.width > 500 and im.height > 800


# ---------------------------------------------------------------- 4. 本地参考库扫描
def test_scan_library_reads_default_and_custom_dirs(home, tmp_path):
    _make_img(home / 'library' / 'poster' / 'swiss_01.jpg', (20, 20, 20))
    custom = tmp_path / 'ext_refs'
    _make_img(custom / 'film' / 'blade_runner_light.png', (40, 60, 80))
    dissect.save_user_aesthetic({'library_dirs': [str(custom)]})

    hits_film = dissect.scan_library('film', 'light')
    assert hits_film and hits_film[0]['name'] == 'blade_runner_light.png'
    hits_poster = dissect.scan_library('poster', 'swiss')
    assert hits_poster and hits_poster[0]['name'] == 'swiss_01.jpg'


# ---------------------------------------------------------------- 5 & 6. 完整双阶段闭环 + soft_checks + gate_votes=false
def test_reference_first_and_inspect_boards_with_soft_checks_and_skip_gate(home, tmp_path, monkeypatch, preview_enabled):
    monkeypatch.setenv('HEX_HARNESS', '1')
    monkeypatch.setenv('HEX_AESTHETIC', '1')
    home.mkdir(parents=True, exist_ok=True)
    (home / 'config.json').write_text(json.dumps({'limits': {'gate_votes': False, 'soft_checks': True}}), encoding='utf-8')
    (home / 'backends.json').write_text(json.dumps([
        {'id': 'seedream-test', 'label': 'Seedream', 'kind': 'api', 'model': 'seedream', 'keys': ['seedream']},
    ]), encoding='utf-8')

    # 同题标杆存在，但 gate_votes=false 应跳过 3 票盲选
    _make_img(home / 'approved' / '海报' / 'old_good.png', (10, 10, 10))
    r1 = _make_img(tmp_path / 'r1.png', (220, 60, 60))
    r2 = _make_img(tmp_path / 'r2.png', (30, 30, 80))
    gen = _make_img(tmp_path / 'gen.png', (200, 100, 50), size=(640, 800))

    engine.start('用 Seedream 做一张音乐节海报，标题「声浪」，3:4', ['search', 'see', 'generate'], host='Antigravity', ask_tool='ask_question')
    ok({'brief': {'set': [
        {'aspect': '主体', 'value': '音乐节现场剪影', 'source': 'user', 'quote': '音乐节'},
        {'aspect': '用途', 'value': '海报', 'source': 'user', 'quote': '海报'},
        {'aspect': '模型', 'value': 'Seedream', 'source': 'user', 'quote': 'Seedream'},
        {'aspect': '画幅', 'value': '3:4', 'source': 'user', 'quote': '3:4'},
    ], 'unclear': []}})

    # soft_checks=true：提交 2 张本地参考图（故意不填 role/use/not_take），不阻塞且自动拼联系图
    ref_out = ok({'refs': [
        {'src': r1, 'found_by': 'user', 'seen': 'image', 'why': '音乐节剪影高对比参考', 'takeaways': ['大红暗黑强对比']},
        {'src': r2, 'found_by': 'user', 'seen': 'image', 'why': '冷蓝留白字图参考', 'takeaways': ['大面积暗蓝留白放主标题']},
    ]})
    assert ref_out.get('reference_board', {}).get('ok') is True
    assert Path(ref_out['reference_board']['path']).is_file()

    # research_plan 包含 dissect
    rp = ref_out['next'].get('research_plan') or {}
    if rp:
        assert rp['dissect']['category'] == 'poster'

    # soft_checks=true：vision 省略 concept/twist 时提醒而不阻塞
    vis_out = ok({'vision': {
        'feeling': '声浪撞进黑夜的燥热冲撞感',
        'line': '大红暗场里剪影人潮托起巨大「声浪」白字',
        'lock': [{'what': '标题声浪', 'quote': '标题「声浪」'}],
        'vary': [{'what': '配色冷暖'}],
        'explore': [{'what': '字体切边'}],
        'carrier': '字体',
        'technique': {'id': 'P1', 'why': '音乐节海报需要巨字「声浪」强冲击力'},
    }})
    assert vis_out['ok']

    # 出草稿并带样图工单
    dr_out = ok({'draft': {
        'model': 'seedream', 'aspect_ratio': '3:4',
        'prompt': '音乐节海报，巨型粗体白色汉字“声浪”横跨暗红夜场上方，逆光乐队与观众剪影占据下方三分之一，强烈红黑明暗对比',
        'decisions': [
            {'aspect': '光', 'what': '逆光舞台强光', 'source': 'hex', 'why': '拉出剪影轮廓', 'at': '逆光乐队与观众剪影'},
            {'aspect': '色', 'what': '暗红夜场与白字高对比', 'source': 'ref', 'ref': 'r1', 'why': '延续参考1的高对比冲击', 'at': '强烈红黑明暗对比'},
            {'aspect': '构图', 'what': '巨字在上、剪影在下三分之一', 'source': 'hex', 'why': '留出清晰字图层级', 'at': '占据下方三分之一'},
        ],
        'selfcheck': [
            {'id': 'u1', 'at': '巨型粗体白色汉字“声浪”', 'why': '用户指定主标题'},
            {'id': 'u2', 'at': '3:4', 'skip': '画幅参数里已写 3:4'},
        ],
    }})
    assert dr_out['ok'] and dr_out.get('generation', {}).get('ticket')
    tid = dr_out['generation']['ticket']['draft_id']

    out_res = ok({'outcome': {'ticket': tid, 'status': 'completed', 'evidence': 'host_observed', 'artifacts': [{'label': 'v1.png', 'path': gen}]}})
    order = out_res['order']
    assert order['step'] == 'inspect'
    assert 'gate' not in order   # gate_votes=false 已跳过 3 票盲选
    assert order.get('review_board', {}).get('ok') is True and Path(order['review_board']['path']).is_file()
    assert order['dissect_audit']['category'] == 'poster' and order['dissect_audit']['anti_ai_checks']


# ---------------------------------------------------------------- 7. MCP hex_style 与 CLI aesthetic 入口
def test_mcp_hex_style_and_cli_aesthetic(home, monkeypatch):
    _make_img(home / 'library' / 'film' / 'noir_01.jpg', (30, 30, 30))
    r1 = mcp_server.call('hex_style', {'action': 'aesthetic_show'})
    assert r1['ok'] and 'poster' in r1['categories']
    r2 = mcp_server.call('hex_style', {'action': 'library_scan', 'category': 'film'})
    assert r2['ok'] and len(r2['items']) == 1 and r2['items'][0]['name'] == 'noir_01.jpg'

    # 默认禁止模型直接改审美包
    r3 = mcp_server.call('hex_style', {'action': 'aesthetic_set', 'patch': {'global_anti_ai': ['test']}})
    assert not r3['ok']

    # 开启管理权限或走 CLI 可改可重置
    monkeypatch.setenv('HEX_MCP_ADMIN', '1')
    r4 = mcp_server.call('hex_style', {'action': 'aesthetic_set', 'patch': {'global_anti_ai': ['我的审美']}})
    assert r4['ok'] and dissect.load_aesthetic()['global_anti_ai'] == ['我的审美']
    r5 = mcp_server.call('hex_style', {'action': 'aesthetic_reset'})
    assert r5['ok'] and dissect.load_aesthetic()['source'] == 'builtin'
