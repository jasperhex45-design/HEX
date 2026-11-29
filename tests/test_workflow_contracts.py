"""Synthetic dev23 workflow regressions with the three production switches enabled."""
import copy
import json

import pytest
from PIL import Image

from hexagent import aesthetic, backends, contracts, dissect, engine, engine_advice, lessons, mcp_server, store, taste


BRIEF = '给模特做一套 蜘蛛侠 的格温cos 大片 妆造符合角色 衣着考究'
HOST = {'id': 'host:declared', 'label': '合成宿主自带生图', 'kind': 'host_builtin', 'model': 'generic', 'keys': ['自带生图']}
PROMPT = ('14mm low-angle full-body shot, diagonal composition with a foreshortened hand in the foreground, '
          'Spider-Gwen cosplay portrait, preserve her exact facial features from the reference image, '
          'tailored white and black suit, cyan pink accents, hard side light from a street lamp, textured concrete street')


@pytest.fixture
def production(home, monkeypatch):
    monkeypatch.setenv('HEX_HARNESS', '1')
    monkeypatch.setenv('HEX_AESTHETIC', '1')
    home.mkdir(parents=True, exist_ok=True)
    (home / 'config.json').write_text(json.dumps({'limits': {'gate_votes': False, 'soft_checks': True, 'lean_response': True}}), encoding='utf-8')
    monkeypatch.setattr(backends, 'detect', lambda *args, **kwargs: [copy.deepcopy(HOST)])
    return home


def vision():
    return {'feeling': '衣料与动作带来迎面逼近的张力', 'line': '街灯切开格温战衣，手掌前探形成大透视',
            'lock': [{'what': '格温角色妆造', 'quote': '妆造符合角色'}, {'what': '白色连帽战衣', 'quote': '不存在的用户原话'}],
            'vary': [{'what': '街灯方向'}], 'explore': [{'what': '手掌透视'}],
            'moment': '跃起之前 → 手掌撑住路面 → 下一刻跃过栏杆'}


def draft(bad=False):
    return {'model': 'generic', 'prompt': PROMPT, 'backend': {'name': 'FLOW', 'quote': 'A1: FLOW'},
            'decisions': [
                {'aspect': '光', 'what': '街灯从侧面照出硬边', 'source': 'hex', 'why': '让战衣轮廓与夜街分开', 'at': 'hard side light from a street lamp'},
                {'aspect': '色', 'what': '青粉作为白黑衣料上的点缀', 'source': 'ref', 'ref': 'r1', 'at': 'cyan pink accents'},
                {'aspect': '构图', 'what': '前景手掌与低机位对角构图', 'source': 'hex', 'why': '透视让动作向观者逼近',
                 'at': 'diagonal composition ... foreground' if bad else 'diagonal composition with a foreshortened hand in the foreground'}],
            'attachments': [], 'taste_skip': [{'taste': h['id'], 'why': '本轮先核对角色还原与动作骨架'}
                                               for group in taste.hints(BRIEF).values() for h in group]}


def text_ref(src='https://example.org/photography/gwen'):
    return {'src': src, 'found_by': 'host_search', 'query': 'Spider Gwen costume photography', 'seen': 'page_text',
            'why': '为格温角色服装收集背景资料', 'takeaways': ['白黑战衣与青粉点缀'], 'title': '服装文字资料'}


def test_cos_workflow_merged_ask_external_delivery_and_untracked_review(production):
    td = taste.load()
    for text, tags in [('人像大透视', ['人像']), ('多变布光', ['写真']), ('高定服装', ['服装']), ('摄影参考白名单', ['时尚'])]:
        taste.learn(td, {'kind': 'prefer', 'text': text, 'quote': text, 'tags': tags}, 'synthetic-history', 'said')
    taste.save(td)
    started = mcp_server.call('hex_start', {'brief': BRIEF, 'caps': ['search', 'open', 'see', 'generate']})
    sid = started['session']
    s = store.load_session(sid)
    assert started['next']['do'] == 'understand'
    assert any(q['aspect'] == '构图' and '导演构图' in q['q'] and len(q['options']) >= 3 for q in started['next']['suggested_ask'])
    assert s['recipe_snapshots'] and dissect.dissect_brief(s)['category'] == 'film'
    assert {h['text'] for h in taste.hints(BRIEF)['personal']} == {'人像大透视', '多变布光', '高定服装', '摄影参考白名单'}
    first = engine.turn({'brief': {'set': [{'aspect': '主体', 'value': '格温cos', 'source': 'user', 'quote': '格温cos'}]},
                         'ask': [{'aspect': '模型', 'q': '这次用什么工具？', 'options': ['FLOW', '可灵网页版']},
                                 {'aspect': '用途', 'q': '用在什么地方？', 'options': ['社交平台', '手机壁纸']},
                                 {'aspect': '数量', 'q': '需要多少张图片？', 'options': ['3张套图', '1张']} ]}, sid)
    assert store.load_session(sid)['composition_prep']['status'] == 'host_skipped_composer'
    assert any('略过了构图组合器' in w for w in first['warnings'])
    for fake in ['https://petapixel.com (Spider-Gwen...)', 'https://a.com & https://b.com']:
        with pytest.raises(engine.Reject, match='单个可定位的真实链接'):
            engine.turn({'refs': [text_ref(fake)]}, sid)
    payload = {'user': 'A1: FLOW；A2: 社交平台；A3: 3张连贯套图', 'refs': [text_ref()], 'vision': vision(), 'draft': draft(bad=True)}
    with pytest.raises(engine.Reject) as exc:
        engine.turn(copy.deepcopy(payload), sid)
    assert any('核心审美决定必须落位' in e and '构图' in e for e in exc.value.errors)
    assert not store.load_session(sid)['drafts']
    payload['draft'] = draft()
    passed = engine.turn(payload, sid)
    s = store.load_session(sid)
    d = s['drafts'][-1]
    assert s['active_recipe']['snapshot_id'] == s['composition_prep']['snapshot_id']
    assert s['composition_prep']['source'] == d['composition_prep']['source'] == 'hex_default'
    assert d['visual_evidence']['status'] == 'text_background_only'
    assert '未核验真实参考图片' in passed['user_text']
    assert s['route']['kind'] == 'none' and s['route']['external_platform'] == 'FLOW' and s['route']['default'] is False
    assert s['route']['model'] == 'generic' and not passed.get('generation', {}).get('issued')
    assert '这些照你说的：格温角色妆造' in passed['user_text']
    assert '这些我先替你锁住：白色连帽战衣' in passed['user_text']
    assert any('套图' in w for w in passed['warnings'])
    assert any('人脸参考图一并附上' in w for w in passed['warnings'])
    assert any('只能作背景资料' in w for w in passed['warnings'])
    assert passed['delivery_state'] == 'awaiting_prompt_confirm'
    confirmed = engine.turn({'user': '确认'}, sid)
    assert confirmed['delivery_state'] == 'prompt_delivered_awaiting_external_image'
    assert '未核验真实参考图片' in confirmed['user_text'] and '人脸参考图一并附上' in confirmed['user_text']
    assert engine.status(sid)['delivery_state'] == 'prompt_delivered_awaiting_external_image'
    review = engine.turn({'user': 'FLOW 的图动作有了，但手掌透视不够强', 'review': {
        'receipt': None, 'basis': 'untracked', 'verdict': 'partial', 'reviewer': 'owner', 'cause': 'prompt_drop',
        'quote': '手掌透视不够强', 'fix': [{'what': '手掌透视不够强', 'quote': '手掌透视不够强'}]}}, sid)
    assert review['review']['basis'] == 'untracked' and review['delivery_state'] == 'drafting'
    assert any(e.get('cause') == 'prompt_drop' for e in lessons.load()['lessons'])


@pytest.mark.parametrize('brief, source', [
    ('贴地超广角仰拍，拍模特街头大片', 'user_locked'),
    ('拍一张时尚人像，你定吧，别问了', 'hex_default'),
    ('海报纯排字，标题春日，只要文字排版', 'not_applicable'),
])
def test_quick_composition_sources_and_draft_without_research(production, brief, source):
    st = engine.start(brief, ['see'])
    d = draft()
    d.pop('backend')
    d['decisions'][1] = {'aspect': '色', 'what': '青粉点缀', 'source': 'hex', 'why': '点缀色拉开衣料层次', 'at': 'cyan pink accents'}
    v = vision()
    v['lock'] = []
    v['carrier'] = '字体'
    out = engine.turn({'brief': {'set': [{'aspect': '主体', 'value': '画面主体', 'source': 'hex', 'why': 'synthetic 三开关路径验证'}]},
                       'vision': v, 'draft': d}, st['session'])
    s = store.load_session(st['session'])
    assert out['ok'] and s['composition_prep']['source'] == source
    assert s['drafts'][-1]['composition_prep']['source'] == source
    if source != 'not_applicable':
        assert s['recipe_snapshots'] and s['active_recipe']


def test_lean_report_preserves_every_check_id(production):
    rep = {'next': {'do': 'inspect'}, 'understood': {f'field-{i}': {'value': '明确需求' * 35, 'meaning': '解释' * 150} for i in range(50)},
           'order': {'step': 'inspect', 'how': '说明' * 500,
                     'rubric': [{'id': f'u{i}', 'check': '必查项目说明' * 45} for i in range(10)],
                     'image_rubric': [{'id': f'p{i}', 'check': '图像检查项目' * 50} for i in range(12)]}}
    compacted = engine_advice._compact_report(rep)
    assert len(json.dumps(compacted, ensure_ascii=False)) <= 3450
    assert [r['id'] for r in compacted['order']['rubric']] == [f'u{i}' for i in range(10)]
    assert [r['id'] for r in compacted['order']['image_rubric']] == [f'p{i}' for i in range(12)]


def main_ref(path):
    return {'src': str(path), 'seen': 'image', 'seen_px': 1200, 'main': True, 'found_by': 'operator', 'why': '核对人物侧光和构图',
            'takeaways': ['侧光切开暗部'], 'tier': 'A', 'author': '合成摄影作者',
            'extract': {'idea': '侧光和前景手掌制造迎面张力', 'composition': {'subject_pos': '人物偏右，手掌在左前景'}, 'medium': '实拍摄影'}}


def test_main_ref_real_pixels_and_image_evidence(production, tmp_path):
    st = engine.start('拍一张街头时尚人像', ['see'])
    for name, size, valid in [('thumbnail.png', (400, 600), False), ('full.png', (800, 1200), True)]:
        p = tmp_path / name
        Image.new('RGB', size, '#775544').save(p)
        if not valid:
            with pytest.raises(engine.Reject, match='实际长边'):
                engine.turn({'refs': [main_ref(p)]}, st['session'])
        else:
            assert engine.turn({'refs': [main_ref(p)]}, st['session'])['ok']
    d = draft()
    d.pop('backend')
    out = engine.turn({'vision': vision(), 'draft': d}, st['session'])
    assert out['ok'] and store.load_session(st['session'])['drafts'][-1]['visual_evidence']['status'] == 'image_verified'
    assert '未核验真实参考图片' not in out['user_text']


def test_invalid_model_collects_decisions_and_taste_gaps_in_one_rejection(production):
    st = engine.start('拍一张时尚人像', [])
    with pytest.raises(engine.Reject) as exc:
        engine.turn({'vision': vision(), 'draft': {'model': 'unknown-invalid-model', 'prompt': PROMPT,
                                                    'taste_skip': [{'taste': 'synthetic-no-reason'}]}}, st['session'])
    errors = '\n'.join(exc.value.errors)
    assert 'draft.model' in errors and 'draft.decisions' in errors and 'draft.taste_skip' in errors


@pytest.mark.parametrize('aspect', ['光', '色', '构图', '机位', '景别', '材质与构图'])
def test_core_decision_landing_is_hard_even_in_soft_mode(production, aspect):
    st = engine.start('拍一张时尚人像', ['see'])
    d = draft()
    d.pop('backend')
    d['decisions'][1] = {'aspect': '色', 'what': '青粉点缀', 'source': 'hex', 'why': '点缀分出衣料层次', 'at': 'cyan pink accents'}
    d['decisions'].append({'aspect': aspect, 'what': '不在正文中的决定', 'source': 'hex', 'why': '用于核对核心决定硬门禁', 'at': 'missing exact passage'})
    with pytest.raises(engine.Reject, match='核心审美决定必须落位'):
        engine.turn({'vision': vision(), 'draft': d}, st['session'])


def test_long_prompt_composition_and_visual_evidence_layers(production):
    s = {'harness': 1, 'brief': '3张连贯人像套图', 'messages': [], 'refs': [], 'aspects': {}, 'composition_prep': {'source': 'hex_default'}}
    body = ('tailored detailed costume ' * 60) + '14mm low-angle shot with diagonal composition'
    good = [{'aspect': '构图', 'what': '对角', 'at': 'diagonal composition'}]
    errs, warns, meta = contracts.check_draft_contracts(s, {'prompt': body}, body, good, {})
    assert not errs and any('前移' in w for w in warns)
    assert meta['visual_evidence']['status'] == 'experience_only'
    assert '未核验真实参考图片' in meta['visual_note']
    s['refs'] = [{'id': 'r1', 'src': 'https://example.org/full.jpg', 'seen': 'image', 'anti': True}]
    assert contracts.check_draft_contracts(s, {'prompt': body}, body, good, {})[2]['visual_evidence']['status'] == 'experience_only'


def test_delivery_state_tracks_current_ticket_and_review(production, monkeypatch):
    s = {'drafts': [{'intent_seq': 4}], 'generation': {'hash': 'ticket-1'}, 'receipts': [], 'route': {'kind': 'host_builtin'}}
    assert contracts.delivery_state(s) == 'preview_pending'
    s['receipts'] = [{'id': 'o1', 'ticket_hash': 'ticket-1', 'status': 'completed'}]
    monkeypatch.setattr(aesthetic, 'receipt_inspection', lambda *args: None)
    assert contracts.delivery_state(s) == 'awaiting_inspect'
    monkeypatch.setattr(aesthetic, 'receipt_inspection', lambda *args: {'verdict': 'show', 'shown': True})
    assert contracts.delivery_state(s) == 'awaiting_user_review'
    s['reviews'] = [{'seq': 5, 'verdict': 'pass', 'receipt': 'o1'}]
    assert contracts.delivery_state(s) == 'reviewed_complete'


@pytest.mark.parametrize('src', ['missing.png', 'refs/missing.jpg', r'C:\synthetic-missing\ref.webp'])
def test_nonexistent_local_reference_never_counts_as_visual_evidence(production, src):
    assert contracts._image_evidence({'src': src, 'seen': 'image'}) is False


def test_partial_main_reference_update_cannot_bypass_pixel_gate(production, tmp_path):
    st = engine.start('拍一张时尚人像', ['see'])
    full, small = tmp_path / 'main.png', tmp_path / 'tiny.png'
    Image.new('RGB', (800, 900), '#334455').save(full)
    Image.new('RGB', (64, 64), '#334455').save(small)
    engine.turn({'refs': [main_ref(full)]}, st['session'])
    with pytest.raises(engine.Reject, match='实际长边'):
        engine.turn({'refs': [{'id': 'r1', 'local_path': str(small)}]}, st['session'])
    assert 'local_path' not in store.load_session(st['session'])['refs'][0]


@pytest.mark.parametrize('reply, expected', [('你定吧，别问了', 'hex_default'), ('之前是仰拍，今天你定', 'hex_default'), ('第二个', 'user_picked')])
def test_composition_source_after_opening_preserves_actual_user_choice(production, reply, expected):
    st = engine.start('拍一张时尚人像大片', ['see'])
    s = store.load_session(st['session'])
    assert s['recipe_snapshots']
    s['messages'].append({'role': 'user', 'text': reply, 'seq': 2})
    s['delegated'] = '你定' in reply
    assert contracts.prepare_draft_composition(s)['source'] == expected


@pytest.mark.parametrize('later', ['FLOW不要了', '不用FLOW', 'FLOW可以吗？', '只要提示词'])
def test_reconciliation_cannot_revive_superseded_external_selection(production, later):
    st = engine.start('用FLOW拍一张时尚人像', ['generate'])
    s = store.load_session(st['session'])
    before = copy.deepcopy(s['route'])
    s['messages'].append({'seq': 2, 'role': 'user', 'text': later})
    contracts.reconcile_external_route(s, {'backend': {'name': 'FLOW', 'quote': '用FLOW'}})
    assert s['route'] == before


def test_delivery_state_rejects_old_same_hash_ticket_and_unshown_inspection(production, monkeypatch):
    s = {'drafts': [{'draft_id': 'd2', 'hash': 'same', 'intent_seq': 19}],
         'generation': {'draft_id': 'd2', 'hash': 'same', 'request_seq': 20}, 'route': {'kind': 'host_builtin'},
         'receipts': [{'id': 'old', 'draft_id': 'd1', 'ticket_hash': 'same', 'request_seq': 10, 'status': 'completed'}],
         'reviews': [{'receipt': 'old', 'seq': 21, 'verdict': 'pass'}]}
    assert contracts.delivery_state(s) == 'preview_pending'
    s['receipts'].append({'id': 'new', 'draft_id': 'd2', 'ticket_hash': 'same', 'request_seq': 20, 'status': 'completed'})
    monkeypatch.setattr(aesthetic, 'receipt_inspection', lambda *args: {'shown': False, 'verdict': 'redo'})
    assert contracts.delivery_state(s) == 'awaiting_inspect'


def test_missing_composition_decision_is_hard_and_early_camera_is_allowed(production):
    s = {'harness': 1, 'brief': '人像', 'composition_prep': {'source': 'hex_default'}}
    prompt = '14mm low-angle shot ' + 'tailored detailed costume ' * 60
    errs, warns, _ = contracts.check_draft_contracts(s, {'prompt': prompt}, prompt, [{'aspect': '光', 'landed': True}], {})
    assert any('缺少构图决定' in e for e in errs)
    assert not any('前移' in w for w in warns)


@pytest.mark.parametrize('brief, expected', [('拍10张人像', True), ('拍11张人像', True), ('拍1张人像', False)])
def test_series_count_warning_includes_double_digit_counts(production, brief, expected):
    s = {'harness': 1, 'brief': brief, 'composition_prep': {'source': 'hex_default'}}
    _, warns, _ = contracts.check_draft_contracts(s, {'prompt': PROMPT}, PROMPT, [{'aspect': '构图'}], {})
    assert any('连贯套图' in w for w in warns) is expected


def test_prompt_only_switch_retains_attachment_and_visual_disclosure(production):
    st = engine.start('拍一张时尚人像', ['see', 'generate'])
    d = draft()
    d.pop('backend')
    d['decisions'][1] = {'aspect': '色', 'what': '青粉点缀', 'source': 'hex', 'why': '点缀分出衣料层次', 'at': 'cyan pink accents'}
    engine.turn({'vision': vision(), 'draft': d}, st['session'])
    switched = engine.turn({'user': '只要提示词'}, st['session'])
    assert '未核验真实参考图片' in switched['user_text'] and '人脸参考图一并附上' in switched['user_text']


@pytest.mark.parametrize('answer_format', ['{}', '第{}个'])
def test_explicit_auto_option_is_still_a_user_pick(production, answer_format):
    st = engine.start('拍一张时尚人像', ['see'])
    s = store.load_session(st['session'])
    recipes = s['recipe_snapshots'][-1]['recipes']
    index = next(i for i, r in enumerate(recipes, 1) if r.get('id') == 'rcp-auto')
    s['messages'].append({'seq': 2, 'role': 'user', 'text': answer_format.format(index)})
    assert contracts.prepare_draft_composition(s)['source'] == 'user_picked'
    assert s['active_recipe']['id'] == 'rcp-auto'


def test_stale_previously_approved_external_draft_is_not_complete(production):
    s = {'drafts': [{'intent_seq': 4, 'stale': True}], 'route': {'kind': 'none'},
         'reviews': [{'seq': 5, 'basis': 'untracked', 'verdict': 'pass'}]}
    assert contracts.delivery_state(s) == 'drafting'
