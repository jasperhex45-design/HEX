"""Synthetic dev23 regressions for complete action checklists and honest rendering."""
from __future__ import annotations

import json

import pytest

from hexagent import engine, engine_advice, harness, render, store


@pytest.mark.parametrize('step', ['research', 'draft', 'inspect'])
@pytest.mark.parametrize('count', [8, 12])
def test_lean_keeps_every_required_check_id_under_budget(step, count):
    rubric = [{'id': f'p-{i}', 'check': '核对完整画面要求与当前用户原话：' + '具体观察与处理方法' * 30}
              for i in range(count)]
    image_rubric = [{'id': f'i-{i}', 'check': '检查真实成图里的结构和光影：' + '位置和真实观察证据' * 30}
                    for i in range(count)]
    report = {
        'understood': {f'要素{i}': {'value': '较长的画面要求与具体细节' * 30,
                                   'source': 'user', 'quote': '用户原话' * 30,
                                   'meaning': '宿主理解' * 30}
                       for i in range(30)},
        'classification': {f'要素{i}': {'domain': 'visual', 'origin': 'user'} for i in range(30)},
        'next': {'do': step},
        'order': {'step': step, 'goal': '完成本阶段检查', 'submit': 'selfcheck',
                  'rubric': rubric, 'image_rubric': image_rubric,
                  'how': '可压缩的重复说明' * 100,
                  'pass_when': ['可压缩的通过说明' * 100] * 4,
                  'vision': {'how': '可压缩的理解说明' * 100}},
        'styles_note': '次要说明' * 100,
        'version': 'synthetic-dev23',
    }

    lean = engine_advice._compact_report(report)

    assert len(json.dumps(lean, ensure_ascii=False)) <= 3450
    assert [x['id'] for x in lean['order']['rubric']] == [f'p-{i}' for i in range(count)]
    assert [x['id'] for x in lean['order']['image_rubric']] == [f'i-{i}' for i in range(count)]
    assert all(x['check'] for key in ('rubric', 'image_rubric') for x in lean['order'][key])


def test_vision_recap_keeps_user_locks_separate_from_host_defaults():
    text = harness.vision_text({
        'line': '格温街头摄影', 'feeling': '张力', 'explore': ['布光'],
        'lock': [{'what': '妆造符合角色', 'by': 'user'},
                 {'what': '先用冷暖对照', 'by': 'hex'}, {'what': '默认竖幅'}],
    })
    assert '这些照你说的：妆造符合角色。' in text
    assert '这些我先替你锁住：先用冷暖对照、默认竖幅。' in text


def test_research_order_carries_true_image_screening(home, monkeypatch):
    monkeypatch.setenv('HEX_HARNESS', '1')
    started = engine.start('synthetic 拍一组时尚人像', ['search', 'open', 'see'])
    session = store.load_session(started['session'])

    checks = harness.order(session, {'do': 'research'})['pass_when']

    screening = next(x for x in checks if '0.5秒视觉钩子' in x)
    assert all(x in screening for x in ('真实光源与暗部', '破除居中站桩', '对齐本题构图目标', '纯网页文字'))


def test_draft_render_discloses_visual_gap_and_missing_attachment():
    prompt = 'low-angle portrait from the reference image'
    text = render.draft(
        {'id': 'generic'}, {'prompt': prompt}, '通用写法', [], {}, {},
        visual_note='【参考状态】本版未核验真实参考图片（凭构图库与经验起稿）。',
        outside={'attachment_reminder': '提示词引用了人物参考图，生成时记得把对应人脸参考图一并附上'},
    )
    assert '【参考状态】本版未核验真实参考图片' in text
    assert '【给你的说明】' in text
    assert text.index('对应人脸参考图一并附上') > text.index('【给你的说明】')
    assert prompt in text

