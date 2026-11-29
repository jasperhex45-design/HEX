"""dev23: synthetic regressions for aesthetic derivation and manifest curation."""
import csv
import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from hexagent import aesthetic, dissect, visual
from tools import library_curate, library_ingest


TECHNIQUES = {
    *('P%d' % i for i in range(1, 9)),
    *('E%d' % i for i in range(1, 9)),
    *('F%d' % i for i in range(1, 6)),
    *('S%d' % i for i in range(1, 5)),
    *('A%d' % i for i in range(1, 5)),
}


def _image(path: Path, color=(30, 80, 130)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new('RGB', (900, 600), color)
    ImageDraw.Draw(im).polygon([(25, 40), (720, 90), (180, 500)], fill=(220, 170, 60))
    im.save(path)
    return path


def _meta(path: Path, data: dict) -> None:
    path.with_suffix('.meta.json').write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')


def _read_meta(path: Path) -> dict:
    return json.loads(path.with_suffix('.meta.json').read_text(encoding='utf-8'))


@pytest.mark.parametrize(('category', 'brief'), [
    ('poster', '美术馆展览海报'),
    ('film', '电影雨夜对峙剧照'),
    ('graphic_art', '宋代水墨孤舟插画'),
    ('product', '腕表产品静物'),
    ('automotive', '保时捷跑车汽车摄影'),
])
def test_derivation_and_award_rationale_reach_brief(home, category, brief):
    pack = json.loads(dissect.DEFAULT_FILE.read_text(encoding='utf-8'))
    assert pack['concept_derivation']
    assert set(pack['categories']) == {'poster', 'film', 'graphic_art', 'product', 'automotive'}
    assert all(c['award_rationale_archetypes'] for c in pack['categories'].values())
    out = dissect.dissect_brief({'brief': brief})
    assert out['category'] == category
    assert out['concept_derivation'] == pack['concept_derivation']
    assert out['award_rationale_archetypes'] == pack['categories'][category]['award_rationale_archetypes']
    for tid, card in out.get('category_playbook', {}).get('techniques', {}).items():
        assert card['rationale'] == aesthetic.technique(tid)['rationale']
        assert card['rationale'].strip()
        assert {'name', 'when', 'layout'} <= card.keys()


def test_all_29_cards_expose_reasoning_and_optional_fields(home):
    assert set(aesthetic.playbook()['techniques']) == TECHNIQUES
    assert len(TECHNIQUES) == 29
    for tid in TECHNIQUES:
        source = aesthetic.technique(tid)
        card = aesthetic.card(tid)
        assert source['rationale'].strip() and source['refs'].strip()
        assert card['rationale'] == source['rationale']
        assert {'name', 'layout', 'colour', 'fails', 'gen', 'exemplars'} <= card.keys()
    for tid in ('F1', 'S1', 'A1'):
        card = aesthetic.card(tid)
        assert card['light'] == aesthetic.technique(tid)['light']
        assert card['do_not_confuse_with'] == aesthetic.technique(tid)['do_not_confuse_with']
    assert aesthetic.category({'brief': '展览海报'}) == 'poster'
    assert aesthetic.category({'brief': '宋代水墨孤舟'}) == 'eastern'
    assert aesthetic.category({'brief': '腕表产品静物'}) is None


@pytest.mark.parametrize('text', [
    '贵气红金箔岩彩中式插画-LoRA-想退休的CKM-Lib',
    '中式AIGC海报', '中式LoRA', '海报AI_generated参考', '水墨stable-diffusion',
])
def test_ingest_filters_cjk_adjacent_ai_tags(text):
    assert library_ingest.AI_TAG_RX.search(text)


@pytest.mark.parametrize('text', ['floral architecture', '日常人像', 'vanilla', 'aigc123', 'prelora'])
def test_ingest_preserves_untagged_words(text):
    assert not library_ingest.AI_TAG_RX.search(text)


def test_architecture_keywords_do_not_misclassify_product():
    assert library_ingest.map_board_to_category('未整理的点子', description='architecture industrial') != 'product'
    assert library_ingest.map_board_to_category('未整理', description='Porsche architecture') == 'automotive'
    assert library_ingest.map_board_to_category('产品') == 'product'


def test_audit_detects_pollution_without_curator_warning_false_positives(home):
    lib = home / 'library'
    ai_name = _image(lib / 'graphic_art' / '贵气红金箔岩彩中式插画-LoRA-想退休的CKM-Lib.png')
    ai_title = _image(lib / 'poster' / 'generated.png')
    _meta(ai_title, {'title': '中式AIGC海报'})
    warning = _image(lib / 'poster' / 'real.png')
    _meta(warning, {
        'status': 'curated', 'dominant_decision': '窄束侧光',
        'design_rationale': '拒绝AIGC感，不追随Midjourney模板',
        'transfer_conditions': '不用LoRA预设', 'do_not_transfer': 'AI-generated造型不要迁移',
    })
    spam = _image(lib / 'poster' / 'spam.png')
    _meta(spam, {'dominant_decision': '  #design  '})
    _image(lib / 'playbook' / 'poster' / 'P1-巨字裁切' / '01_copy.png')
    _image(lib / '_quarantine' / 'old.png')
    _image(lib / '_boards' / 'poster.jpg')
    audit = dissect.audit_library()
    assert audit['total'] == 4
    assert set(audit['ai_suspects']) == {str(ai_name), str(ai_title)}
    assert audit['spam_captions'] == [str(spam)]
    assert audit['curated_count'] == 1


def test_scan_exposes_curated_fields_and_skips_quarantined(home):
    lib = home / 'library' / 'poster'
    selected = _image(lib / 'selected.png')
    expected = {
        'dominant_decision': '巨字压迫画框', 'design_rationale': '用负空间构成视觉张力',
        'transfer_conditions': '短标题', 'do_not_transfer': '原作标志',
        'technique_id': 'P1', 'author_or_award': 'Synthetic artist',
        'lookdev_axes': {'light': 'hard'},
    }
    _meta(selected, {'status': 'curated', 'anchor': True, **expected})
    rejected = _image(lib / 'rejected.png')
    _meta(rejected, {'status': 'quarantined', 'dominant_decision': '巨字压迫画框'})
    hits = dissect.scan_library('poster', '负空间', limit=30)
    assert [h['name'] for h in hits] == ['selected.png']
    assert hits[0]['anchor'] and hits[0]['curated']
    assert all(hits[0][key] == value for key, value in expected.items())
    assert dissect.scan_library('', 'Synthetic artist')[0]['name'] == selected.name
    assert dissect.scan_library('', 'P1')[0]['name'] == selected.name


def test_spam_board_caption_falls_back_to_filename(home, monkeypatch):
    first = _image(home / 'library' / 'poster' / 'clean.png')
    _meta(first, {'dominant_decision': '#design'})
    _image(first.parent / 'other.png')
    captured = []

    def render(items, out_path):
        captured.extend(items)
        return {'ok': True}

    monkeypatch.setattr(visual, 'build_reference_board', render)
    assert dissect.library_board('poster', force=True)['ok']
    caption = next(item['caption'] for item in captured if item['path'] == str(first))
    assert caption == 'clean'


def _curation_fixture(home):
    lib = home / 'library'
    bad = _image(lib / 'graphic_art' / 'bad.png')
    _meta(bad, {'source_link': 'https://example.test/original', 'dominant_decision': 'old'})
    car = _image(lib / 'product' / 'car.png', color=(130, 60, 30))
    _meta(car, {'category': 'product', 'board': '汽车', 'pin_url': 'https://example.test/pin/car'})
    art = _image(lib / 'poster' / 'art.png')
    provenance = {
        'source_sha256': hashlib.sha256(art.read_bytes()).hexdigest(),
        'width': 900, 'height': 600, 'long_edge': 900, 'dhash': visual.inspect_ref_image(str(art))['dhash'],
        'pin_url': 'https://example.test/pin/art', 'source_link': 'https://example.test/art', 'board': '海报',
    }
    # A fuzzy product match must not keep stale boards for an empty category.
    _meta(art, {**provenance, 'title': 'product campaign'})
    spam = _image(lib / 'poster' / 'spam.png')
    _meta(spam, {'dominant_decision': 'send a DM on Instagram', 'title': 'keep this title'})
    raw = _image(lib / 'film' / 'raw_filename.png')
    _meta(raw, {'dominant_decision': raw.stem})
    board = lib / '_boards'
    board.mkdir()
    (board / 'product.jpg').write_bytes(b'stale board')
    (board / 'product.sig').write_text('stale', encoding='utf-8')
    with (lib / 'pins.tsv').open('w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=['board', 'file', 'category', 'custom'], delimiter='\t')
        writer.writeheader()
        for path, category in ((bad, 'graphic_art'), (car, 'product'), (art, 'poster'), (lib / 'gone.png', 'film')):
            writer.writerow({'board': 'Synthetic', 'file': path.relative_to(lib).as_posix(),
                             'category': category, 'custom': 'keep'})
    card = {
        'rel_path': 'poster/art.png', 'anchor': True,
        'dominant_decision': '巨字出血裁切', 'interpretation': 'HEX 视觉拆解：短词构成体块，利用视觉完形',
        'attribution': 'Verified synthetic poster', 'origin_confidence': 'verified',
        'transfer_conditions': '短标题', 'do_not_transfer': '原标志',
        'technique_id': 'P1', 'lookdev_axes': {'light': 'hard'},
    }
    manifest = {
        'quarantine': [{'rel_path': 'graphic_art/bad.png', 'reason': 'synthetic pollution'}],
        'reclassify': [{'from_rel': 'product/car.png', 'to_category': 'automotive', 'reason': 'synthetic car'}],
        'curated_cards': [card], 'spam_patterns': [r'send\s+a\s+dm\s+on'],
        'playbook_exemplars': {aesthetic.technique('P1')['refs']: ['poster/art.png', 'automotive/car.png']},
    }
    mpath = lib / 'curated_manifest.json'
    mpath.write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')
    return lib, mpath, provenance, card


def _snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob('*') if p.is_file()}


def test_apply_manifest_end_to_end_and_idempotent(home):
    lib, mpath, provenance, card = _curation_fixture(home)
    before_manifest = mpath.read_bytes()
    report = library_curate.apply_manifest(lib, mpath)
    assert report['ok']
    assert report['quarantined'] == 1 and report['reclassified'] == 1
    assert report['curated_updated'] == 1 and report['spam_cleaned'] == 2
    assert report['exemplars_copied'] == 2
    assert not (lib / 'graphic_art' / 'bad.png').exists()
    quarantined = lib / '_quarantine' / 'graphic_art' / 'bad.png'
    assert quarantined.is_file()
    assert _read_meta(quarantined)['status'] == 'quarantined'
    assert _read_meta(quarantined)['quarantine_reason'] == 'synthetic pollution'
    assert _read_meta(quarantined)['source_link'] == 'https://example.test/original'
    assert not (lib / 'product' / 'car.png').exists()
    moved = lib / 'automotive' / 'car.png'
    assert moved.is_file() and _read_meta(moved)['category'] == 'automotive'
    art_meta = _read_meta(lib / 'poster' / 'art.png')
    assert art_meta['status'] == 'curated' and art_meta['seen_via'] == 'view_image' and art_meta['anchor']
    assert all(art_meta[key] == value for key, value in provenance.items())
    assert all(art_meta[key] == value for key, value in card.items() if key != 'rel_path')
    assert art_meta['title'] == 'product campaign'
    assert _read_meta(lib / 'poster' / 'spam.png')['dominant_decision'] == ''
    assert _read_meta(lib / 'poster' / 'spam.png')['title'] == 'keep this title'
    assert _read_meta(lib / 'film' / 'raw_filename.png')['dominant_decision'] == ''
    assert dissect.audit_library()['curated_count'] == 1
    exemplars = [Path(p) for p in aesthetic.exemplars('P1')]
    assert [p.name for p in exemplars] == ['01_art.png', '02_car.png']
    assert exemplars[0].read_bytes() == (lib / 'poster' / 'art.png').read_bytes()
    assert exemplars[1].read_bytes() == moved.read_bytes()
    assert dissect.audit_library()['total'] == 4
    with (lib / 'pins.tsv').open(encoding='utf-8', newline='') as f:
        rows = list(csv.DictReader(f, delimiter='\t'))
    assert {r['file'].replace('\\', '/') for r in rows} == {'poster/art.png', 'automotive/car.png'}
    assert next(r for r in rows if r['category'] == 'automotive')['custom'] == 'keep'
    assert any(hit['name'] == 'art.png' for hit in dissect.scan_library('product'))
    assert not (lib / '_boards' / 'product.jpg').exists()
    assert not (lib / '_boards' / 'product.sig').exists()
    assert (lib / '_boards' / 'poster.jpg').is_file()
    assert mpath.read_bytes() == before_manifest
    snapshot = _snapshot(lib)
    again = library_curate.apply_manifest(lib, mpath)
    assert again['ok'] and again['quarantined'] == again['reclassified'] == again['spam_cleaned'] == 0
    assert again['exemplars_copied'] == 0
    assert _snapshot(lib) == snapshot


def test_apply_manifest_dry_run_does_not_write(home):
    lib, mpath, _, _ = _curation_fixture(home)
    snapshot = _snapshot(home)
    assert library_curate.apply_manifest(lib, mpath, dry_run=True)['ok']
    assert _snapshot(home) == snapshot


def test_explicit_library_rebuilds_only_requested_library(home, tmp_path):
    lib, mpath, _, _ = _curation_fixture(tmp_path / 'other_home')
    original_home = _snapshot(home) if home.exists() else {}
    assert library_curate.apply_manifest(str(lib), str(mpath))['ok']
    assert (lib / '_boards' / 'poster.jpg').is_file()
    assert (lib / 'automotive' / 'car.png').is_file()
    assert (_snapshot(home) if home.exists() else {}) == original_home


def test_curated_card_fills_missing_image_identity(home):
    lib = home / 'library'
    img = _image(lib / 'poster' / 'new.png')
    mpath = lib / 'curated_manifest.json'
    mpath.write_text(json.dumps({'curated_cards': [{
        'rel_path': 'poster/new.png', 'dominant_decision': '侧光', 'design_rationale': '显出体积',
    }]}), encoding='utf-8')
    assert library_curate.apply_manifest()['ok']
    info = visual.inspect_ref_image(str(img))
    meta = _read_meta(img)
    assert meta['source_sha256'] == info['sha256']
    for key in ('width', 'height', 'long_edge', 'dhash'):
        assert meta[key] == info[key]
    assert meta['anchor'] is False


def test_spam_cleanup_includes_active_orphan_sidecars(home):
    lib = home / 'library'
    sidecars = {
        'poster/orphan.png': {'dominant_decision': '#design', 'source_link': 'keep'},
        'film/raw_caption.png': {'dominant_decision': 'raw_caption'},
        'poster/curated.png': {'status': 'curated', 'dominant_decision': '#design'},
        '_quarantine/orphan.png': {'dominant_decision': '#design'},
        '_boards/orphan.png': {'dominant_decision': '#design'},
        'playbook/poster/orphan.png': {'dominant_decision': '#design'},
    }
    for rel, meta in sidecars.items():
        img = lib / rel
        img.parent.mkdir(parents=True, exist_ok=True)
        _meta(img, meta)
        assert not img.exists()
    manifest = lib / 'curated_manifest.json'
    manifest.write_text(json.dumps({'spam_patterns': ['^#design$']}), encoding='utf-8')
    before = _snapshot(lib)
    assert library_curate.apply_manifest(dry_run=True)['ok']
    assert _snapshot(lib) == before
    report = library_curate.apply_manifest()
    assert report['ok'] and report['spam_cleaned'] == 2
    assert _read_meta(lib / 'poster' / 'orphan.png') == {'dominant_decision': '', 'source_link': 'keep'}
    assert _read_meta(lib / 'film' / 'raw_caption.png')['dominant_decision'] == ''
    for rel, meta in sidecars.items():
        if rel not in ('poster/orphan.png', 'film/raw_caption.png'):
            assert _read_meta(lib / rel) == meta
    snapshot = _snapshot(lib)
    assert library_curate.apply_manifest()['spam_cleaned'] == 0
    assert _snapshot(lib) == snapshot


def test_scan_library_diversity_and_query_outranks_anchor(home):
    lib = home / 'library' / 'poster'
    p1_a = _image(lib / 'p1_a.png')
    p1_b = _image(lib / 'p1_b.png')
    p4_q = _image(lib / 'p4_swiss.png')
    p5_c = _image(lib / 'p5_kinetic.png')
    _meta(p1_a, {'status': 'curated', 'anchor': True, 'technique_id': 'P1', 'dominant_decision': '巨字裁切A'})
    _meta(p1_b, {'status': 'curated', 'anchor': True, 'technique_id': 'P1', 'dominant_decision': '巨字裁切B'})
    _meta(p4_q, {'status': 'curated', 'anchor': False, 'technique_id': 'P4', 'dominant_decision': '瑞士网格留白'})
    _meta(p5_c, {'status': 'curated', 'anchor': False, 'technique_id': 'P5', 'dominant_decision': '高张力穿插咬合'})

    # Empty query should cover distinct techniques rather than stacking duplicate P1 anchors first.
    broad = dissect.scan_library('poster', '', limit=3)
    assert len({h['technique_id'] for h in broad}) == 3

    # Query token match (+3) must outrank an unrelated static anchor (+1).
    queried = dissect.scan_library('poster', '瑞士网格', limit=4)
    assert queried[0]['name'] == 'p4_swiss.png'


def test_suspect_ai_origin_demoted_and_stale_exemplars_cleaned(home):
    lib = home / 'library'
    real_img = _image(lib / 'automotive' / 'real_car.png')
    cgi_img = _image(lib / 'automotive' / 'cgi_car.png')
    _meta(cgi_img, {'status': 'curated', 'anchor': True, 'author_or_award': 'unverified guess', 'design_rationale': 'old'})
    ref_dir = aesthetic.technique('A3')['refs']
    manifest = {
        'curated_cards': [
            {
                'rel_path': 'automotive/real_car.png', 'anchor': False, 'technique_id': 'A3',
                'attribution': 'Verified Photographer', 'origin_confidence': 'verified',
                'dominant_decision': '实拍贴轮追拍', 'interpretation': 'HEX 视觉拆解：慢门追拍',
            },
            {
                'rel_path': 'automotive/cgi_car.png', 'anchor': True, 'technique_id': 'A3',
                'attribution': '', 'origin_confidence': 'ai_or_cgi_suspect',
                'dominant_decision': '疑似CGI构图', 'interpretation': 'HEX 视觉拆解：仅借构图',
            },
        ],
        'playbook_exemplars': {ref_dir: ['automotive/cgi_car.png']},
    }
    mpath = lib / 'curated_manifest.json'
    mpath.write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')
    assert library_curate.apply_manifest(lib, mpath)['ok']
    cgi_meta = _read_meta(cgi_img)
    assert cgi_meta['anchor'] is False
    assert 'author_or_award' not in cgi_meta and 'design_rationale' not in cgi_meta
    assert cgi_meta['attribution'] == '' and cgi_meta['origin_confidence'] == 'ai_or_cgi_suspect'

    hits = dissect.scan_library('automotive', '', limit=5)
    assert hits[0]['name'] == 'real_car.png'
    assert hits[-1]['name'] == 'cgi_car.png' and 'anchor' not in hits[-1]

    # Swap exemplar to real_car.png and verify stale cgi_car exemplar is removed.
    manifest['playbook_exemplars'][ref_dir] = ['automotive/real_car.png']
    mpath.write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')
    rep = library_curate.apply_manifest(lib, mpath)
    assert rep['ok'] and rep['exemplars_removed'] == 1
    assert [Path(p).name for p in aesthetic.exemplars('A3')] == ['01_real_car.png']


def test_hex_render_lookdev_profiles_style_transfer_and_rmbg(tmp_path):
    from tools import hex_render

    assert hex_render.choose_lookdev('保时捷 911 极简暖米灰建筑商业广告') == 'clean'
    assert hex_render.choose_lookdev('35mm 胶片电影剧照，黑柔光渗') == 'film'
    assert hex_render.choose_lookdev('宋代水墨孤舟留白') == 'eastern'
    assert hex_render.choose_lookdev('宋代水墨', 'clean') == 'clean'

    # External profiles gracefully skip missing LoRAs so other machines never crash.
    fake_comfy = tmp_path / 'ComfyUI'
    present = fake_comfy / 'models' / 'loras' / 'MJ3' / 'ok.safetensors'
    present.parent.mkdir(parents=True, exist_ok=True)
    present.write_bytes(b'x')
    prof_file = tmp_path / 'render_profiles.json'
    prof_file.write_text(json.dumps({
        'profiles': {
            'moss_film': [
                {'lora': 'MJ3\\ok.safetensors', 'strength': 0.6},
                {'lora': 'MJ3\\missing.safetensors', 'strength': 0.5},
            ],
        }
    }), encoding='utf-8')
    profs = hex_render.load_render_profiles(prof_file)
    resolved = hex_render.resolve_profile_loras('moss_film', profs, check_disk=True, comfy_dir=fake_comfy)
    assert resolved == [{'lora': 'MJ3\\ok.safetensors', 'strength': 0.6}]

    # Clean moss_krea2 graph has zero hardcoded LoRAs; ref_image wires Krea2StyleTransfer.
    clean_g = hex_render._build_moss_krea2_graph('Porsche 911', 'bad', 1024, 1360, 42)
    assert not any(n['class_type'] == 'LoraLoaderModelOnly' for n in clean_g.values())
    assert not any(n['class_type'] == 'Krea2StyleTransfer' for n in clean_g.values())

    ref_g = hex_render._build_krea2_graph('Porsche 911', 1024, 1360, 42, ref_image_name='ref.png', ref_strength=0.75)
    assert any(n['class_type'] == 'Krea2StyleReference' for n in ref_g.values())
    xfer = next(n for n in ref_g.values() if n['class_type'] == 'Krea2StyleTransfer')
    assert xfer['inputs']['mode'] == 'custom' and xfer['inputs']['style_strength'] == 0.75

    rmbg_g = hex_render._build_rmbg_graph('base.png')
    assert rmbg_g['2']['class_type'] == 'RMBG' and rmbg_g['2']['inputs']['background'] == 'Alpha'


def test_visual_grammar_wired_into_craft_and_dissect(home):
    from hexagent import craft, engine, store
    photo_g = craft.grammar('photo', 'film')
    assert {'worm_eye_low', 'high_angle', 'top_down_90', 'oblique_wall_skim'} <= set(photo_g['camera_angles'])
    assert {'ECU', 'CU_MCU', 'MFS_FS', 'EWS_WS'} <= set(photo_g['shot_sizes'])
    assert '24_28mm' in photo_g['focal_lengths']
    assert 'motivated_gobo_shadow' in photo_g['photo_techniques']
    assert {'anonymous_partial_crop', 'shadow_as_protagonist', 'bold_foreground_swallow',
            'window_glass_double_world'} <= set(photo_g['signature_photo_moves'])
    assert photo_g['selection_protocol']['golden_ratio']

    non_photo_g = craft.grammar('non_photo', 'graphic_art')
    assert 'camera_angles' not in non_photo_g and 'design_techniques' in non_photo_g
    assert 'signature_design_moves' in non_photo_g

    s = engine.start('我准备做一套女性的时尚拍摄图 古风一点 真实拍摄的感觉', ['see'], host='codex')
    dis = dissect.dissect_brief(store.load_session(s['session']))
    assert dis['visual_grammar']['camera_angles'] and dis['visual_grammar']['signature_photo_moves']
    assert len(dis['recommended_skill_combos']) >= 2
    assert any(c['id'] in ('intimate_soul_closeup', 'commanding_editorial_power', 'vast_oceanic_stillness')
               for c in dis['recommended_skill_combos'])



