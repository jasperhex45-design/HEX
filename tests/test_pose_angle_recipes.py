"""本地摄影知识的完整性、安全边界与按需检索回归。"""
import json
import re
from pathlib import Path

import pytest

from hexagent import craft
from tools.preflight import run_checks


KNOWLEDGE_PATH = Path(craft.__file__).resolve().parent / 'knowledge' / 'pose_angle_recipes.json'
SOURCE_ROOT = Path('D:/hex/data/discovery_samples/github_refs')
ANGLE_FIELDS = {
    'id', 'name_en', 'name_zh', 'category', 'prompt_terms', 'visual_effect',
    'physical_anchors', 'avoid_reversal',
}
RECIPE_FIELDS = {'id', 'slug', 'name', 'category', 'principle', 'setup_steps', 'tip'}
POSE_FIELDS = {'id', 'class_cn', 'name_cn', 'name_en', 'desc_en', 'views'}
# 固定允许的来源身份，使数量相同的替换或混入也无法通过安全检查。
SAFE_IDS = (
    {f'P{i:03}' for i in range(1, 76) if i not in {23, 28, 57, 71}}
    | {f'U{i:03}' for i in range(1, 26)} | {'U035', 'U040'}
)
HIGH = re.compile(r'high[- ]angle|bird.?s?[- ]eye|top[- ]down|overhead', re.I)
LOW = re.compile(r'low[- ]angle|worm.?s?[- ]eye|ground[- ]level|low perspective', re.I)


def _text(value):
    return json.dumps(value, ensure_ascii=False)


def _normal(value):
    return re.sub(r'[^a-z0-9]+', '', value.casefold())


@pytest.fixture(autouse=True)
def fresh_pose_data():
    craft.pose_angle_data.cache_clear()
    yield
    craft.pose_angle_data.cache_clear()


def test_dictionary_schema_counts_and_licenses():
    assert KNOWLEDGE_PATH.is_file()
    data = json.loads(KNOWLEDGE_PATH.read_text(encoding='utf-8'))
    assert data['format'] == 'hexagent.pose_angle_recipes.v1'
    assert craft.pose_angle_data() == data
    licenses = _normal(_text(data['sources']))
    assert all(license_name in licenses for license_name in ('mit', 'ccby40', 'cc0'))
    assert len(data['camera_angles']) >= 30
    assert len(data['composition_recipes']) == 14
    assert len(data['safe_poses']) == 98
    for group, fields in (
        ('camera_angles', ANGLE_FIELDS),
        ('composition_recipes', RECIPE_FIELDS),
        ('safe_poses', POSE_FIELDS),
    ):
        rows = data[group]
        assert len({row['id'] for row in rows}) == len(rows), group
        assert all(fields <= row.keys() for row in rows), group
        assert all(all(row[key] for key in fields - {'tip'}) for row in rows), group
    angles = data['camera_angles']
    assert len({row['name_en'].casefold() for row in angles}) == len(angles)
    assert all(isinstance(row['prompt_terms'], list) for row in angles)
    assert all(isinstance(row['setup_steps'], list) for row in data['composition_recipes'])


def test_safe_poses_have_exact_whitelist_and_no_sensitive_content():
    poses = craft.pose_angle_data()['safe_poses']
    assert {row['id'] for row in poses} == SAFE_IDS
    serialized = _text(poses).casefold()
    for forbidden in ('suggestive', 'sexy', 'duo', 'nsfw', '性感', '挑逗', '诱惑', '色情', '胸线强调'):
        assert forbidden not in serialized, f'安全姿势混入禁用内容：{forbidden}'
    for row in poses:
        assert row.keys() == POSE_FIELDS
        assert row['views'].keys() == {'front', 'diag', 'side', 'above', 'below'}
        prefix = 'std_' if row['id'].startswith('P') else 'upper_'
        assert all(name is None or name.startswith(prefix + row['id'] + '_') for name in row['views'].values())


def test_every_high_and_low_angle_carries_direction_anchors():
    angles = craft.pose_angle_data()['camera_angles']
    high = [row for row in angles if HIGH.search(row['name_en'])]
    low = [row for row in angles if LOW.search(row['name_en'])]
    assert high and low
    for row in high:
        anchors = _text(row['physical_anchors'])
        avoid = _text(row['avoid_reversal'])
        assert all(term in anchors for term in ('发顶', '头饰顶部', '向下收缩肩线', '地面', '地板', '台阶')), row['id']
        assert all(term in avoid for term in ('禁写', '天花板', '穹顶', '高空', '仰拍')), row['id']
    for row in low:
        anchors = _text(row['physical_anchors'])
        assert all(term in anchors for term in ('鞋底', '下颌底面', '高空', '顶棚', '汇聚')), row['id']


def test_local_sources_are_fully_and_faithfully_absorbed():
    paths = [SOURCE_ROOT / name for name in (
        'xoxxel_camera_prompts/camera-prompt-EN.md', 'slay_guides.json', 'shisei_catalog.json',
    )]
    if not all(path.is_file() for path in paths):
        pytest.skip('源数据未随包分发；本机有下载件时核对来源完整性')
    data = craft.pose_angle_data()
    camera_text = paths[0].read_text(encoding='utf-8')
    headings = re.findall(r'^##\s+\d+\s*[-.]\s*(.+)$', camera_text, flags=re.M)
    assert len(headings) >= 30
    angle_terms = _normal(_text([
        [row['name_en'], row['prompt_terms']] for row in data['camera_angles']
    ]))
    for heading in headings:
        for alias in heading.split('/'):
            assert _normal(alias.strip()) in angle_terms, alias
    original_recipes = json.loads(paths[1].read_text(encoding='utf-8'))['guides']
    recipes = {row['slug']: row for row in data['composition_recipes']}
    assert recipes.keys() == {row['slug'] for row in original_recipes}
    for source in original_recipes:
        row = recipes[source['slug']]
        assert row['setup_steps'] == source['steps'], source['slug']
        for key in ('id', 'name', 'category', 'principle', 'tip'):
            assert row[key] == source[key], (source['slug'], key)
    # 先过滤来源身份与分级，后续只投影和比较允许吸收的通用动作。
    safe_sources = [
        row for row in json.loads(paths[2].read_text(encoding='utf-8'))
        if row.get('series') in ('std', 'upper') and row.get('rating') == 'general'
    ]
    assert len(safe_sources) == 98
    poses = {row['id']: row for row in data['safe_poses']}
    assert poses.keys() == {row['id'] for row in safe_sources}
    for source in safe_sources:
        expected = {key: source[key] for key in POSE_FIELDS}
        if source['id'] in ('U035', 'U040'):
            expected['class_cn'] = '上半身手势'
        assert poses[source['id']] == expected, source['id']


@pytest.mark.parametrize('query', ['俯拍特写', 'high angle close-up', 'TOP-DOWN portrait'])
def test_high_angle_lookup_keeps_ground_and_crown_anchors(query):
    hits = craft.lookup_pose_angles(query)
    high = [row for row in hits['angles'] if HIGH.search(row['name_en'])]
    assert high
    assert not any(LOW.search(row['name_en']) for row in hits['angles'])
    assert high[0]['prompt_terms']
    assert '发顶' in _text(high[0]['physical_anchors'])
    assert '地面' in _text(high[0]['physical_anchors'])


@pytest.mark.parametrize('query', ['大透视低仰拍', "worm's-eye view"])
def test_low_angle_lookup_returns_upward_perspective(query):
    hits = craft.lookup_pose_angles(query)
    assert hits['angles'] and LOW.search(hits['angles'][0]['name_en'])
    assert not any(HIGH.search(row['name_en']) for row in hits['angles'])
    anchors = _text(hits['angles'][0]['physical_anchors'])
    assert '鞋底' in anchors and '下颌底面' in anchors and '高空' in anchors


def test_combined_direction_and_lens_request_prioritizes_both_intents():
    hits = craft.lookup_pose_angles('大透视低仰拍', limit_angles=1)
    assert hits['angles'][0]['category'] == 'low_angle'
    assert 'wide' in _text(hits['angles'][0]['prompt_terms']).casefold()
    assert craft.lookup_pose_angles('俯拍特写', limit_angles=1)['angles'][0]['category'] == 'high_angle'


def test_english_camera_phrases_do_not_match_isolated_generic_words():
    assert [row['id'] for row in craft.lookup_pose_angles('eye-level shot')['angles']] == ['eye-level']
    for query in ("worm's-eye view", 'low-angle wide-angle'):
        assert craft.lookup_pose_angles(query)['recipes'] == []


@pytest.mark.parametrize('query', ['咖啡低仰拍', 'low angle food photography'])
def test_recipes_never_reverse_an_explicit_camera_direction(query):
    hits = craft.lookup_pose_angles(query)
    assert hits['angles'][0]['category'] == 'low_angle'
    assert hits['recipes'] == []
    guide = craft.guide(query, step='draft')['pose_angle_hits']
    assert 'recipes' not in guide


def test_sitting_search_follows_the_action_instead_of_broad_source_classification():
    poses = craft.lookup_pose_angles('坐姿', limit_poses=98)['poses']
    assert poses and 'P007' not in {row['id'] for row in poses}
    assert 'P007' in {row['id'] for row in craft.lookup_pose_angles('俯卧')['poses']}


def test_steps_sitting_returns_applicable_portrait_recipe_and_pose():
    hits = craft.lookup_pose_angles('台阶坐姿')
    assert hits['recipes'] and hits['recipes'][0]['category'] == 'Portrait'
    assert hits['poses']
    assert '坐' in hits['poses'][0]['class_cn'] or 'sitting' in hits['poses'][0]['name_en'].casefold()
    assert hits['poses'][0]['id'] in SAFE_IDS


def test_travel_and_category_context_retrieve_travel_recipe():
    for query, category in (('旅拍', ''), ('', 'travel')):
        hits = craft.lookup_pose_angles(query, category=category)
        assert hits['recipes']
        assert hits['recipes'][0]['slug'] == 'travel-shot'


def test_limits_empty_inputs_and_unrelated_requests():
    for query in ('', '数据库迁移字段索引'):
        assert craft.lookup_pose_angles(query) == {'angles': [], 'recipes': [], 'poses': []}
    limited = craft.lookup_pose_angles('俯拍特写 台阶坐姿 旅拍', limit_angles=1, limit_recipes=1, limit_poses=1)
    assert all(len(rows) <= 1 for rows in limited.values())
    for limit in (0, -1):
        assert craft.lookup_pose_angles(
            '俯拍特写 台阶坐姿 旅拍', limit_angles=limit, limit_recipes=limit, limit_poses=limit,
        ) == {'angles': [], 'recipes': [], 'poses': []}


def test_lookup_results_do_not_mutate_cached_knowledge():
    first = craft.lookup_pose_angles('俯拍特写')
    assert first['angles']
    expected = craft.lookup_pose_angles('俯拍特写')
    first['angles'][0]['name_en'] = 'changed by caller'
    first['angles'][0]['prompt_terms'].append('changed by caller')
    assert craft.lookup_pose_angles('俯拍特写') == expected


@pytest.mark.parametrize('step', ['draft', 'revise', 'research', 'directions_or_draft', 'auto_redo'])
def test_guide_surfaces_bounded_actionable_hits_without_feeling_words(step):
    report = craft.guide('俯拍特写 台阶坐姿', step=step)
    assert report and report['pose_angle_hits']
    hits = report['pose_angle_hits']
    assert 1 <= sum(len(rows) for rows in hits.values()) <= 3
    assert all(len(rows) <= 2 for rows in hits.values())
    assert hits['angles'] and hits['angles'][0]['prompt_terms']
    assert hits['angles'][0]['physical_anchors'] and hits['angles'][0]['avoid_reversal']
    assert '发顶' in _text(hits['angles'][0]['physical_anchors'])
    assert '地面' in _text(hits['angles'][0]['physical_anchors'])
    assert hits['recipes'] and hits['recipes'][0]['setup_steps']
    assert hits['poses'] and hits['poses'][0]['desc_en']
    assert all('views' not in row for row in hits['poses'])
    assert len(_text(hits)) < 5000


def test_guide_does_not_add_hits_for_unrelated_or_unrequested_steps():
    assert 'pose_angle_hits' not in (craft.guide('数据库迁移字段索引', step='draft') or {})
    for step in ('ask_first', 'inspect', ''):
        assert 'pose_angle_hits' not in (craft.guide('俯拍特写', step=step) or {})


@pytest.mark.parametrize('contents', [
    None, '{broken', '[]', '{}', '{"format":"wrong"}',
    _text({'format': 'hexagent.pose_angle_recipes.v1', 'camera_angles': [{}],
           'composition_recipes': [], 'safe_poses': []}),
    _text({'format': 'hexagent.pose_angle_recipes.v1', 'camera_angles': [None],
           'composition_recipes': [], 'safe_poses': []}),
])
def test_missing_or_malformed_dictionary_fails_closed(tmp_path, monkeypatch, contents):
    path = tmp_path / 'synthetic-pose-angle-recipes.json'
    if contents is not None:
        path.write_text(contents, encoding='utf-8')
    monkeypatch.setattr(craft, 'POSE_ANGLE_PATH', path)
    assert craft.pose_angle_data() == {}
    assert craft.lookup_pose_angles('俯拍特写') == {'angles': [], 'recipes': [], 'poses': []}


def test_preflight_preserves_core_guards():
    report = run_checks()
    assert report['ok'], report['errors']
    assert report['engine_lines'] <= 2195
