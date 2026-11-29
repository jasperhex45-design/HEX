"""dev22：审美机制（分流/非摄影守卫/闭源去偏/电影与产品手法）+ 搜索参考物理质检/dHash/否定隔离 + 五分法学习归因与结构化风格卡。"""
import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

from hexagent import aesthetic, dissect, engine, export_prompt, harness, lessons, mcp_server, models, refs, research, store, styles, taste, visual

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import library_ingest  # noqa: E402


def _make_img(path: Path, size=(900, 600), kind='gradient', color=(40, 80, 140)):
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new('RGB', size, color)
    draw = ImageDraw.Draw(im)
    if kind == 'gradient':
        for x in range(0, size[0], max(1, size[0] // 24)):
            v = min(255, int(255 * x / max(1, size[0])))
            draw.rectangle([x, 0, size[0], size[1]], fill=(v, (v // 2 + color[1]) % 255, (255 - v) % 255))
    elif kind == 'stripes':
        w_step = max(1, size[0] // 9)
        for idx, x in enumerate(range(0, size[0], w_step)):
            c = (240, 240, 240) if idx % 2 == 0 else (15, 15, 15)
            draw.rectangle([x, 0, x + w_step, size[1]], fill=c)
    im.save(path)
    return str(path)


# ---------------------------------------------------------------- 1. 审美包新规则与分品类手法无碰撞
def test_default_aesthetic_and_playbook_film_product_without_collision():
    pack = dissect.load_aesthetic()
    assert pack['realism_split']['everyday_light'] and pack['realism_split']['light_as_hero']
    assert len(pack['anti_copy_rules']) >= 3
    assert pack['medium_rules']['non_photo_keywords'] and pack['medium_rules']['non_photo_order']

    poster_menu = aesthetic.menu('poster')['techniques']
    assert 'P1' in poster_menu
    assert not any(k.startswith(('S', 'F')) for k in poster_menu)

    film_menu = aesthetic.menu('film')['techniques']
    product_menu = aesthetic.menu('product')['techniques']
    auto_menu = aesthetic.menu('automotive')['techniques']
    assert {'F1', 'F2', 'F3', 'F4'} <= set(film_menu)
    assert {'S1', 'S2', 'S3', 'S4'} <= set(product_menu)
    assert {'A1', 'A2', 'A3', 'A4'} <= set(auto_menu)
    assert dissect.classify_category('拍一组保时捷 911 粗野建筑光影大片', '汽车摄影') == 'automotive'


# ---------------------------------------------------------------- 2. 闭源反偏置 + 非摄影媒介守卫
def test_closed_source_anti_bias_and_non_photo_medium_guard(home, monkeypatch):
    monkeypatch.setenv('HEX_HARNESS', '1')
    monkeypatch.setenv('HEX_AESTHETIC', '1')
    for mid in ('gpt-image', 'midjourney', 'seedream', 'nano-banana'):
        card = models.cards()[mid]
        assert (card.get('craft') or {}).get('anti_bias'), mid

    s_film = engine.start('用 Seedream 做电影雨夜对峙分镜', ['search', 'see'], host='codex')
    dis = dissect.dissect_brief(store.load_session(s_film['session']), model_id='seedream')
    assert dis['model_anti_bias'] and dis['active_core_rules_limit'] == '3-5'
    assert 'F1' in dis['category_playbook']['techniques']

    s_ink = engine.start('用 GPT Image 画一张宋代水墨孤舟，不要相机质感', ['see'], host='codex')
    r = engine.turn({'user': '你定吧，别问了'}, s_ink['session'])
    order = r['order']
    assert '禁止强加相机型号' in order['prompt_order']
    assert '一段场景描述' in order['prompt_order'] and '不写百分比' in order['prompt_order']
    assert '水墨' in order['medium_guard']
    assert order['model_anti_bias']


# ---------------------------------------------------------------- 3. 参考图物理尺寸与 dHash 近似查重
def test_visual_inspect_ref_image_and_dhash_near_duplicates(tmp_path):
    big = _make_img(tmp_path / 'big.jpg', size=(960, 640), kind='gradient')
    dup = _make_img(tmp_path / 'dup.png', size=(960, 640), kind='gradient')
    diff = _make_img(tmp_path / 'diff.jpg', size=(960, 640), kind='stripes')
    small = _make_img(tmp_path / 'small.jpg', size=(400, 300), kind='gradient')
    wide = _make_img(tmp_path / 'wide.jpg', size=(1200, 120), kind='gradient')

    r_big = visual.inspect_ref_image(big)
    r_dup = visual.inspect_ref_image(dup)
    r_diff = visual.inspect_ref_image(diff)
    r_small = visual.inspect_ref_image(small)
    r_wide = visual.inspect_ref_image(wide)

    assert r_big['ok'] and not r_big['issues'] and len(r_big['dhash']) == 16
    assert 'low_res' in r_small['issues']
    assert 'extreme_aspect' in r_wide['issues']

    pairs = visual.find_near_duplicates([r_big, r_dup, r_diff])
    assert len(pairs) == 1
    assert {pairs[0]['a'], pairs[0]['b']} == {big, dup}


# ---------------------------------------------------------------- 4. 参考黑名单 / 残留泄漏预警 / 共识模式
def test_refs_quality_warnings_residue_leaks_and_consensus_mode(tmp_path):
    small = _make_img(tmp_path / 'thumb.jpg', size=(320, 240), kind='gradient')
    small2 = _make_img(tmp_path / 'thumb_copy.jpg', size=(320, 240), kind='gradient')
    board = [
        {'id': 'r1', 'src': 'https://www.shutterstock.com/image-123', 'status': 'candidate', 'source_residue': ['欧式十字护手']},
        {'id': 'r2', 'src': small, 'status': 'adopted', 'source_residue': ['红色披风']},
        {'id': 'r3', 'src': small2, 'status': 'candidate'},
    ]
    recs, warns = refs.quality_warnings(board)
    assert len(recs) == 2
    assert any('shutterstock' in w for w in warns)
    assert any('偏低' in w for w in warns)
    assert any('dHash' in w for w in warns)

    # 残留检查：正面误带入报警，写入排除否定句时不误报
    assert any('红色披风' in w for w in refs.residue_warnings(board, '黑衣剑客披着红色披风站在月下。'))
    assert not refs.residue_warnings(board, '黑衣剑客手持长刀。画面中不出现红色披风与欧式十字护手。')

    # consensus 模式允许同 role 多图共存，默认 role_based 仍拦截
    assert not harness.ref_overlaps([
        {'id': 'r1', 'role': '色光', 'use': 'inspiration', 'mode': 'consensus'},
        {'id': 'r2', 'role': '色光', 'use': 'inspiration', 'mode': 'consensus'},
    ])
    assert harness.ref_overlaps([
        {'id': 'r1', 'role': '色光', 'use': 'inspiration'},
        {'id': 'r2', 'role': '色光', 'use': 'inspiration'},
    ])


# ---------------------------------------------------------------- 5. 本地库否定词隔离 + 精选卡元数据 + 只读审计
def test_scan_library_negation_curated_meta_and_audit_library(home):
    lib = home / 'library' / 'film'
    p_rain = Path(_make_img(lib / 'rain_neon_street.jpg', size=(900, 600), kind='gradient'))
    p_good = Path(_make_img(lib / 'good_temple_courtyard.jpg', size=(900, 600), kind='stripes'))
    real_sha = hashlib.sha256(p_good.read_bytes()).hexdigest()
    p_good.with_suffix('.meta.json').write_text(json.dumps({
        'seen_via': 'view_image',
        'dominant_decision': '门框暗部遮挡构图',
        'transfer_conditions': '保留前景阴影遮挡',
        'do_not_transfer': '不借原图人物服装',
        'source_sha256': 'wrong-sha-for-audit-test',
    }, ensure_ascii=False), encoding='utf-8')
    _make_img(lib / 'tiny_bad.jpg', size=(200, 200), kind='gradient')

    hits = dissect.scan_library('film', '古寺 不要雨夜 不要rain')
    names = [h['name'] for h in hits]
    assert 'good_temple_courtyard.jpg' in names
    assert 'rain_neon_street.jpg' not in names
    good_hit = next(h for h in hits if h['name'] == 'good_temple_courtyard.jpg')
    assert good_hit['curated'] is True and good_hit['dominant_decision'] == '门框暗部遮挡构图'

    audit_mcp = mcp_server.call('hex_style', {'action': 'library_audit'})
    assert audit_mcp['ok'] and audit_mcp['total'] == 3 and audit_mcp['curated_count'] == 1
    assert any('tiny_bad.jpg' in x['path'] for x in audit_mcp['low_res'])
    assert any(x['actual'] == real_sha for x in audit_mcp['sha_mismatch'])

    proc = subprocess.run(
        [sys.executable, '-m', 'hexagent', 'aesthetic', 'audit-library'],
        cwd=ROOT, env={**__import__('os').environ, 'HEX_HOME': str(home), 'PYTHONIOENCODING': 'utf-8'},
        capture_output=True, text=True, encoding='utf-8',
    )
    assert proc.returncode == 0 and json.loads(proc.stdout)['total'] == 3


# ---------------------------------------------------------------- 6. 五分法归因与范围化 review
def test_five_cause_failure_routing_and_review_scoped_keep(home):
    r_gap = lessons.record_failure('海报', 'seedream', '缺瑞士国际主义网格真参考', 's-1', cause='library_gap', query='swiss poster')
    assert r_gap['ok'] and r_gap['routed'] == 'gaps'

    r_mod = lessons.record_failure('海报', 'seedream', '未写物理承载面导致大字悬浮', 's-1', cause='model_noncompliance')
    assert r_mod['ok'] and r_mod['routed'] == 'lessons'

    r_pref = lessons.record_failure('海报', 'seedream', '不要太亮', 's-1', cause='user_preference')
    assert r_pref['ok'] and r_pref['routed'] == 'taste_requires_user_confirm'
    assert not (home / 'taste.json').exists()

    listing = lessons.listing()
    assert len(listing['gaps']) == 1 and len(listing['lessons']) == 1

    # 会话里通过 review 记录 kept 与 model_noncompliance fix
    res = engine.start('用 Seedream 做一张茶饮海报，标题「桂花乌龙」', ['see'], host='codex')
    sid = res['session']
    out = engine.turn({
        'user': '字挺好的，但茶汤太淡像豆浆',
        'review': {
            'receipt': None, 'basis': 'untracked', 'verdict': 'partial',
            'quote': '字挺好的，但茶汤太淡像豆浆', 'reviewer': 'owner',
            'kept': [{'what': '标题字体排版保留', 'quote': '字挺好的'}],
            'fix': [{'what': '加深茶汤琥珀浓度', 'quote': '茶汤太淡像豆浆'}],
            'cause': 'model_noncompliance',
        },
    }, sid)
    assert out['ok']
    sess = store.load_session(sid)
    assert sess['scoped_keep'][0]['what'] == '标题字体排版保留'
    assert any('加深茶汤琥珀浓度' in x['text'] for x in lessons.listing()['lessons'])


# ---------------------------------------------------------------- 7. 风格卡结构化语法与旧卡向后兼容
def test_upgraded_style_card_schema_and_backward_compat(home):
    # 先写一张旧版兼容风格卡，确保 hints 正常读取不崩
    old_card = {
        'id': 's-old111', 'name': '旧胶片风', 'status': 'active',
        'tags': ['胶片'], 'when': '街拍', 'facets': {'光': ['侧逆光'], '色': ['冷青'], '构图': ['三分线']},
    }
    styles.save({'version': 1, 'cards': [old_card]})
    assert styles.hints('胶片 街拍')[0]['id'] == 's-old111'

    s = {'id': 'hx-test1', 'brief': '水墨孤舟海报', 'aspects': {}, 'refs': [
        {'id': 'r1', 'status': 'adopted', 'role': '媒介', 'not_take': '不借原图印章', 'source_residue': ['原图红印']},
    ]}
    d = {
        'model': 'seedream',
        'rendered': {'prompt': '生宣纸墨分五色孤舟留白。'},
        'decisions': [{'aspect': '构图', 'what': '右上大面积留白占六成', 'source': 'hex'}],
    }
    card = styles.build_card(s, {'name': '生宣留白派', 'tags': ['水墨'], 'when': '东方意境', 'series_lock': {'ink': '焦墨+纸白'}},
                             d, {'光': [], '色': ['墨分五色'], '构图': ['留白六成']}, [], ['水墨'], 'd0-abc')
    assert card['primary_medium'] == '水墨'
    assert card['transfer_scope']['do_not_transfer'] and '原图红印' in card['source_residue']
    assert card['series_lock'] == {'ink': '焦墨+纸白'}
    styles.add(card)
    hint = next(h for h in styles.hints('生宣留白派 水墨') if h['id'] == card['id'])
    assert hint['primary_medium'] == '水墨' and hint['core_rules']


# ---------------------------------------------------------------- 8. 豆包直连导出融入用户口味且严守 <=2500 字上限
def test_export_prompt_respects_user_taste_and_2500_char_cap(home):
    p_empty = export_prompt.render_chat_prompt('doubao')
    assert len(p_empty) <= 2500

    taste.save({'version': 1, 'entries': [
        {
            'id': 't-demo01', 'kind': 'prefer', 'text': '偏好冷色调低饱和留白，主角偏一侧不居中',
            'status': 'active', 'tags': ['构图'],
            'evidence': [{'quote': '以后都喜欢冷色调低饱和留白', 'how': 'said', 'strength': 1.0, 'at': store.now()}],
        },
        {
            'id': 't-demo02', 'kind': 'avoid', 'text': '忌全图暖黄滤镜和网红磨皮皮肤',
            'status': 'active', 'tags': [],
            'evidence': [{'quote': '不要暖黄滤镜和磨皮', 'how': 'said', 'strength': 1.0, 'at': store.now()}],
        },
    ]})
    p_taste = export_prompt.render_chat_prompt('doubao')
    assert len(p_taste) <= 2500
    assert '冷色调低饱和留白' in p_taste and '个人口味' in p_taste


# ---------------------------------------------------------------- 9. 红队反例与否定边界修复
def test_redteam_background_keyword_does_not_hijack_medium_or_category(home):
    brief = '用 GPT Image 拍一张电影感街头纪实摄影照片，背景有一幅水墨画海报'
    res = engine.start(brief, ['search', 'see'], host='codex')
    s = store.load_session(res['session'])
    assert dissect.detect_medium(s)['primary'] == 'photo'
    assert dissect.classify_category(brief) == 'film'

    cleaned, negs = dissect._extract_negations('不要雨夜霓虹街拍')
    assert '街拍' in cleaned
    assert '雨夜' in negs and '霓虹' in negs


# ---------------------------------------------------------------- 10. lean_response 大幅压缩单轮 JSON 体积
def test_lean_response_slashes_turn_payload_under_3500_chars(home, monkeypatch):
    monkeypatch.setenv('HEX_HARNESS', '1')
    monkeypatch.setenv('HEX_AESTHETIC', '1')
    brief = '用 GPT Image 拍一张电影感街头纪实摄影照片，背景有一幅水墨画海报'

    s1 = engine.start(brief, ['search', 'open', 'see', 'generate'], host='codex')
    full_r2 = engine.turn({'user': '你定吧，别问了'}, s1['session'])
    full_len = len(json.dumps(full_r2, ensure_ascii=False))
    assert full_len > 12000

    monkeypatch.setenv('HEX_LEAN', '1')
    s2 = engine.start(brief, ['search', 'open', 'see', 'generate'], host='codex')
    lean_r2 = engine.turn({'user': '你定吧，别问了'}, s2['session'])
    lean_len = len(json.dumps(lean_r2, ensure_ascii=False))
    assert lean_len <= 3500
    assert 'research_plan' in lean_r2['next'] and lean_r2['order']['step'] == 'research'


# ---------------------------------------------------------------- 11. 全链路真实闭合（scoped_keep / historical_gaps / hybrid preserve / stuck auto-lesson）
def test_closed_loops_scoped_keep_gaps_hybrid_and_stuck(home, tmp_path, monkeypatch):
    monkeypatch.setenv('HEX_HARNESS', '1')
    monkeypatch.setenv('HEX_AESTHETIC', '1')
    # historical_gaps 进入 research_plan
    lessons.record_failure('海报', 'seedream', '缺瑞士留白网格真实案例', 's-old', cause='library_gap', query='swiss')

    img = _make_img(tmp_path / 'ref.jpg', size=(900, 600), kind='gradient')
    res = engine.start('用 Seedream 做一张音乐节海报，标题「声浪」', ['search', 'see', 'generate'], host='codex')
    sid = res['session']
    r2 = engine.turn({'user': '你定吧，别问了'}, sid)
    assert '缺瑞士留白网格真实案例' in (r2['next'].get('research_plan') or {}).get('historical_gaps', [])

    # hybrid preserve 未落入 prompt 时在 fusion_report 中预警；release 不预警
    s_snap = store.load_session(sid)
    s_snap['refs'].append({
        'id': 'r1', 'src': img, 'status': 'adopted', 'takeaways': ['左三分构图'],
        'hybrid_decisions': [
            {'item': '左三分线斜向排版', 'scope': 'preserve'},
            {'item': '旧日落配色', 'scope': 'release'},
        ],
    })
    _, f_warns = research.fusion_report(
        s_snap,
        [{'aspect': '构图', 'what': '斜构图', 'source': 'ref', 'ref': 'r1', 'at': '斜向构图'}],
        '斜向构图音乐节海报，「声浪」标题',
        lambda w, f, a=None: (a or w) in f,
    )
    assert any('左三分线斜向排版' in w for w in f_warns)
    assert not any('旧日落配色' in w for w in f_warns)

    # scoped_keep 在后续 review -> order -> draft 检查中真实消费
    engine.turn({
        'user': '副标题保留不变，就是背景太乱',
        'review': {
            'receipt': None, 'basis': 'untracked', 'verdict': 'partial',
            'quote': '副标题保留不变，就是背景太乱', 'reviewer': 'owner',
            'kept': [{'what': '副标题字体排版保留', 'quote': '副标题保留不变'}],
            'fix': [{'what': '清理背景杂物', 'quote': '背景太乱'}],
            'cause': 'prompt_drop',
        },
    }, sid)
    s_cur = store.load_session(sid)
    sc = [{'id': c['id'], 'at': '声浪', 'why': '在最终提示词中清晰落地'} for c in harness.rubric(s_cur)] + [
        {'id': 'v', 'at': '声浪', 'why': '海浪与白色粗体文字对照'},
        {'id': 'k1', 'at': '声浪', 'why': '守住声浪标题文字'},
    ]
    draft_res = engine.turn({
        'user': '直接重改一版',
        'vision': {
            'feeling': '干净克制中有视觉冲击力',
            'line': '冷灰暗墙前海浪与白色粗体巨字形成明暗对撞',
            'lock': [{'what': '标题声浪', 'quote': '声浪'}],
            'vary': [{'what': '海浪构图', 'range': '左到中'}],
            'explore': [],
            'carrier': '字体',
            'concept': '用黑白强对比与粗体裁切建立海报第一眼锚点',
            'twist': {'from': 'none', 'take': '用潮湿黑色礁石暗墙替代平坦灰底'},
            'technique': {'id': 'P1', 'why': '让声浪音乐节主标题靠巨字裁切形成视觉焦点'},
        },
        'draft': {
            'model': 'seedream',
            'prompt': '清理背景杂物后的干净暗墙海浪画面，中间放中文文字「声浪」。',
            'decisions': [
                {'aspect': '光', 'what': '右上冷侧光', 'source': 'hex', 'why': '突出金属与墙面质感', 'at': '暗墙'},
                {'aspect': '色', 'what': '冷灰蓝配白', 'source': 'hex', 'why': '干净克制留出对比', 'at': '干净'},
                {'aspect': '构图', 'what': '中央单主体', 'source': 'hex', 'why': '强聚焦突出海报标题', 'at': '画面'},
            ],
            'selfcheck': sc,
        },
    }, sid)
    assert any('副标题字体排版保留' in w for w in draft_res.get('warnings') or [])

    # inspect.stuck 自动记入 lessons.json（即使没传 cause）
    sess = store.load_session(sid)
    cur_hash = sess['drafts'][-1]['hash']
    sess['inspects'].append({'hash': 'prev-draft-hash', 'failed': ['i-text'], 'blocking_unknown': [], 'receipt': 'o0'})
    sess['receipts'].append({'id': 'o1', 'ticket_hash': cur_hash, 'status': 'completed', 'seq': 99, 'artifacts': [{'label': 'v2', 'path': img}]})
    sess['generation'] = {'hash': cur_hash, 'draft_index': len(sess['drafts']) - 1, 'preview': True}
    store.save_session(sess)
    # 触发同项二次失败
    ins_checks = [{'id': c['id'], 'observed_status': 'fail' if c['id'] == 'i-text' else 'pass',
                   'note': '标题文字依然歪斜糊脸', 'effect': '看不清字', 'fix': '移到干净暗墙'}
                  if c['id'] == 'i-text' else
                  {'id': c['id'], 'observed_status': 'pass',
                   'note': f"{c['check'].split('：')[0]}（{idx}）：画面主体占比约一比四、暗墙清晰对照"}
                  for idx, c in enumerate(harness.image_rubric(sess), 1)]
    ins_out = engine.turn({'inspect': {'verdict': 'redo', 'checks': ins_checks}}, sid)
    assert ins_out['ok'] and ins_out['inspect'].get('stuck')
    assert any('歪斜' in x['text'] or '糊脸' in x['text'] for x in lessons.listing()['lessons'])


# ---------------------------------------------------------------- 12. visual.prepare_ref_image（参考预处理）
def test_visual_prepare_ref_image_preserves_source(tmp_path):
    src = Path(_make_img(tmp_path / 'raw.png', size=(400, 300), kind='stripes'))
    src_sha = hashlib.sha256(src.read_bytes()).hexdigest()
    out_blur = tmp_path / 'clean' / 'blur.png'
    r1 = visual.prepare_ref_image(str(src), str(out_blur), mode='blur', erase=[(0, 0, 80, 80)], size=(200, 200))
    assert r1['ok'] and r1['width'] == 200 and r1['height'] == 200 and out_blur.is_file()
    assert hashlib.sha256(src.read_bytes()).hexdigest() == src_sha

    # 默认不允许覆盖已有输出或原图
    assert not visual.prepare_ref_image(str(src), str(src), mode='copy')['ok']
    assert not visual.prepare_ref_image(str(src), str(out_blur), mode='silhouette')['ok']


# ---------------------------------------------------------------- 13. tools/library_ingest.py 清洗入库
def test_library_ingest_filters_ai_lowres_dups_and_writes_meta(tmp_path):
    pin_dir = tmp_path / 'pinterest_export'
    dest_dir = tmp_path / 'hex_lib'
    _make_img(pin_dir / 'pins' / '海报' / 'good_poster.jpg', size=(1000, 1200), kind='gradient')
    _make_img(pin_dir / 'pins' / '海报' / 'dup_poster.jpg', size=(900, 1080), kind='gradient')
    _make_img(pin_dir / 'pins' / '人像' / 'low_thumb.jpg', size=(500, 400), kind='stripes')
    _make_img(pin_dir / 'pins' / '动漫' / 'ai_slop.jpg', size=(1000, 1000), kind='stripes')

    with open(pin_dir / 'pins.tsv', 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f, delimiter='\t')
        w.writerow(['board', 'file', 'size', 'pin_url', 'description', 'source_link', 'found_via'])
        w.writerow(['海报', 'pins/海报/good_poster.jpg', 'originals', 'https://pinterest.com/pin/1', 'Swiss exhibition', '', 'test'])
        w.writerow(['海报', 'pins/海报/dup_poster.jpg', 'originals', 'https://pinterest.com/pin/2', 'Swiss copy', '', 'test'])
        w.writerow(['人像', 'pins/人像/low_thumb.jpg', 'originals', 'https://pinterest.com/pin/3', 'Film still', '', 'test'])
        w.writerow(['动漫', 'pins/动漫/ai_slop.jpg', 'originals', 'https://pinterest.com/pin/4', 'ai generated Midjourney', '', 'test'])

    rep = library_ingest.ingest_pinterest(str(pin_dir), str(dest_dir), min_long_edge=800)
    assert rep['ok'] and rep['ingested'] == 1
    assert rep['by_category'] == {'poster': 1}
    assert rep['skipped_ai'] == 1 and rep['skipped_low_res'] == 1 and rep['skipped_dup'] == 1
    assert (dest_dir / 'pins.tsv').is_file()
    assert (dest_dir / 'poster' / '海报_good_poster.meta.json').is_file()


def test_library_ingest_incremental_dedup_and_unsorted_routing(tmp_path):
    assert library_ingest.map_board_to_category('平面设计') == 'poster'
    assert library_ingest.map_board_to_category('未整理', description='Porsche 911 sunset') == 'automotive'
    assert library_ingest.map_board_to_category('未整理的点子', description='cinematic film still portrait') == 'film'

    pin_dir = tmp_path / 'pinterest_export'
    dest_dir = tmp_path / 'hex_lib'
    _make_img(pin_dir / 'pins' / '人像' / 'film_01.jpg', size=(1000, 1400), kind='gradient')
    with open(pin_dir / 'pins.tsv', 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f, delimiter='\t')
        w.writerow(['board', 'file', 'size', 'pin_url', 'description', 'source_link', 'found_via'])
        w.writerow(['人像', 'pins/人像/film_01.jpg', 'originals', 'https://www.pinterest.com/pin/9001/', 'film frame', '', 'test'])

    r1 = library_ingest.ingest_pinterest(str(pin_dir), str(dest_dir), min_long_edge=800)
    assert r1['ok'] and r1['ingested'] == 1
    before_files = sorted(str(p.relative_to(dest_dir)) for p in dest_dir.rglob('*') if p.is_file())

    # 同一导出目录再次入库应被现有 pin_url 索引拦截，零新增
    r2 = library_ingest.ingest_pinterest(str(pin_dir), str(dest_dir), min_long_edge=800)
    assert r2['ok'] and r2['ingested'] == 0 and r2['skipped_existing'] == 1
    after_files = sorted(str(p.relative_to(dest_dir)) for p in dest_dir.rglob('*') if p.is_file())
    assert before_files == after_files

    # 换新 pin_url 但原图完全一致时，仍会被 SHA256/dHash 拦截
    with open(pin_dir / 'pins.tsv', 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f, delimiter='\t')
        w.writerow(['board', 'file', 'size', 'pin_url', 'description', 'source_link', 'found_via'])
        w.writerow(['人像', 'pins/人像/film_01.jpg', 'originals', 'https://www.pinterest.com/pin/9002/', 'dup img', '', 'test'])
    r3 = library_ingest.ingest_pinterest(str(pin_dir), str(dest_dir), min_long_edge=800)
    assert r3['ok'] and r3['ingested'] == 0 and r3['skipped_dup'] == 1


def test_library_ingest_manifest_offline_fetcher(tmp_path):
    cands = library_ingest.pinimg_candidate_urls('https://i.pinimg.com/564x/aa/bb/cc.jpg')
    assert cands == [
        'https://i.pinimg.com/originals/aa/bb/cc.jpg',
        'https://i.pinimg.com/1200x/aa/bb/cc.jpg',
        'https://i.pinimg.com/736x/aa/bb/cc.jpg',
        'https://i.pinimg.com/564x/aa/bb/cc.jpg',
    ]
    assert len(library_ingest.pinimg_candidate_urls('https://i.pinimg.com/736x/aa/bb/cc.jpg')) == 3

    # 预置一条已入库图与 pins.tsv 记录，确认增量同步保留旧记录并跳过已有 pin
    dest_dir = tmp_path / 'hex_lib'
    seed_src = Path(_make_img(tmp_path / 'seed' / 'old.jpg', size=(900, 900), kind='stripes'))
    (dest_dir / 'poster').mkdir(parents=True, exist_ok=True)
    seed_img = dest_dir / 'poster' / '海报_old.jpg'
    seed_img.write_bytes(seed_src.read_bytes())
    (dest_dir / 'poster' / '海报_old.meta.json').write_text(json.dumps({
        'source_sha256': 'seedsha', 'pin_url': 'https://www.pinterest.com/pin/111/',
        'width': 900, 'height': 900, 'dhash': '0000000000000000',
    }), encoding='utf-8')
    (dest_dir / 'pins.tsv').write_text('board\tfile\tcategory\tsha256\n海报\tposter/海报_old.jpg\tposter\tseedsha\n', encoding='utf-8')

    hi_bytes = Path(_make_img(tmp_path / 'stub' / 'hi.jpg', size=(1100, 1400), kind='gradient')).read_bytes()
    lo_bytes = Path(_make_img(tmp_path / 'stub' / 'lo.jpg', size=(500, 400), kind='stripes')).read_bytes()

    def _stub_fetch(url: str) -> bytes:
        if url == 'https://i.pinimg.com/1200x/aa/bb/ok.jpg':
            return hi_bytes
        if 'low.jpg' in url:
            return lo_bytes
        raise RuntimeError(f'404: {url}')

    manifest = tmp_path / 'web_sync.tsv'
    with open(manifest, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f, delimiter='\t')
        w.writerow(['board', 'pin_url', 'img_url', 'description', 'source_link'])
        w.writerow(['未整理的点子', 'https://www.pinterest.com/pin/222/', 'https://i.pinimg.com/564x/aa/bb/ok.jpg', 'cinematic film portrait', ''])
        w.writerow(['海报', 'https://www.pinterest.com/pin/111/', 'https://i.pinimg.com/564x/aa/bb/dup.jpg', 'already exists', ''])
        w.writerow(['动漫', 'https://www.pinterest.com/pin/333/', 'https://i.pinimg.com/564x/aa/bb/ai.jpg', 'midjourney render', ''])
        w.writerow(['人像', 'https://www.pinterest.com/pin/444/', 'https://i.pinimg.com/originals/aa/bb/low.jpg', 'tiny thumb', ''])
        w.writerow(['汽车', 'https://www.pinterest.com/pin/555/', 'https://i.pinimg.com/564x/aa/bb/miss.jpg', 'broken link', ''])

    rep = library_ingest.ingest_manifest(str(manifest), str(dest_dir), min_long_edge=800, fetcher=_stub_fetch)
    assert rep['ok'] and rep['ingested'] == 1
    assert rep['by_category'] == {'film': 1}
    assert rep['skipped_existing'] == 1 and rep['skipped_ai'] == 1
    assert rep['skipped_low_res'] == 1 and rep['skipped_download'] == 1
    meta_file = dest_dir / 'film' / '未整理的点子_222.meta.json'
    assert meta_file.is_file()
    assert json.loads(meta_file.read_text(encoding='utf-8'))['seen_via'] == 'pinterest_web_sync'
    tsv_text = (dest_dir / 'pins.tsv').read_text(encoding='utf-8')
    assert 'poster/海报_old.jpg' in tsv_text and 'film/未整理的点子_222.jpg' in tsv_text


# ---------------------------------------------------------------- 14. playbook 去模型依赖 & 2x2 视觉锚板闭环
def test_playbook_cleaned_and_direct_anchor_board(home, monkeypatch):
    from hexagent import engine_advice

    pb = dissect._default_playbook()
    techs = pb['techniques']
    assert set(techs) == {f'{prefix}{i}' for prefix, count in
                          (('P', 8), ('E', 8), ('F', 5), ('S', 4), ('A', 4))
                          for i in range(1, count + 1)}
    raw_pb = json.dumps(pb, ensure_ascii=False)
    assert '/workspace/' not in raw_pb
    for tid, t in techs.items():
        gen_txt = t.get('gen', '')
        assert 'Krea' not in gen_txt and 'Qwen' not in gen_txt, f'{tid} still hardcodes local model'

    lib = home / 'library' / 'poster'
    for idx in range(1, 5):
        _make_img(lib / f'p{idx}.jpg', size=(960, 1200), kind='gradient' if idx % 2 else 'stripes')
    (lib / 'p2.meta.json').write_text(json.dumps({
        'anchor': True,
        'board': '平面设计',
        'dominant_decision': '奶白底红色极简圆焦点',
    }, ensure_ascii=False), encoding='utf-8')

    hits_cat = dissect.scan_library('poster', '')
    assert len(hits_cat) == 4 and hits_cat[0]['name'] == 'p2.jpg' and hits_cat[0].get('anchor') is True
    hits_board = dissect.scan_library('', '平面设计')
    assert hits_board and hits_board[0]['name'] == 'p2.jpg'

    b1 = dissect.library_board('poster')
    assert b1['ok'] and b1['count'] == 4 and b1['cached'] is False
    assert Path(b1['board_path']).is_file() and '_boards' in b1['board_path']
    b2 = dissect.library_board('poster')
    assert b2['ok'] and b2['cached'] is True

    aud = dissect.audit_library()
    assert aud['ok'] and aud['total'] == 4

    monkeypatch.setenv('HEX_LEAN', '1')
    started = engine.start('帮我做一张极简展览海报', ['search', 'open', 'see'], host='codex')
    sess = store.load_session(started['session'])
    dis = dissect.dissect_brief(sess)
    assert dis.get('anchor_board') == str(home / 'library' / '_boards' / 'poster.jpg')

    lean = engine_advice._compact_report({
        'next': {'research_plan': {'dissect': dis, 'facets': []}},
    })
    assert lean['next']['research_plan']['dissect'].get('anchor_board') == dis['anchor_board']

    mcp_res = mcp_server.call('hex_style', {'action': 'library_board', 'category': 'poster'})
    assert mcp_res['ok'] and mcp_res['board_path'] == str(home / 'library' / '_boards' / 'poster.jpg')
