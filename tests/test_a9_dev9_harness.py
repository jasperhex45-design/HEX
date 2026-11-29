"""a9-dev9：HEX 从“给建议”变成“派工单”（harness）。

来源：用户 2026-11-10——「接入 codex 之后总是会自由发挥，但发挥的不好。问题不是在于自由发挥，而是发挥的不好。
希望它能够自主去做一些判断、寻找资源，然后自我升级，带一些 harness 和 loop 的概念。」
大脑仍然是宿主（用户选的方案：HEX 指挥 Codex，不读密钥、不联网）；流程、标准、循环次数归 HEX。
"""
import json

import pytest

from conftest import look, ok, rejected   # noqa: F401
from hexagent import cli, engine, harness, lessons, mcp_server, store
from test_a9_dev6_loop import VIS, _draft, codex_home   # noqa: F401

W = '测试用：说明为什么这样做'
SC = [{'id': 'u1', 'at': '人物位于画面右侧', 'why': W}, {'id': 'u2', 'at': '中景', 'why': W},
      {'id': 'u3', 'at': '左侧留出竖向标题区', 'why': W}, {'id': 'u4', 'at': '深海军蓝与灰红色调', 'why': W},
      {'id': 'v', 'at': '海边黄昏', 'why': W}]
VISION = {'feeling': '安静里带一点倔强的孤独感', 'line': '黄昏海边的低位暖光里，人物站在画面右侧望向海',
          'explore': [{'what': '海面的反光'}], 'carrier': '人物'}
VIS2 = VIS + '，人物占画面三分之二'
SC_FIX = SC + [{'id': 'k1', 'at': '人物占画面三分之二', 'why': W}]   # dev11 N3：用户说“人物太小了”当轮进锁定清单，下一版要自检守住它
IDS = ['i-req', 'i-flaw', 'i-text', 'i-figtype',   # dev14：看图只查图里真会错的；复述提示词的 u/v/k、感觉、缩略图、干净不再查
       'p-head', 'p-hand', 'p-prop', 'p-light', 'i-action']   # box-opt 有意改动：人物图加比例自检项（过了也要写比较了什么）
P_NOTE = {'p-head': '全身约 7 头身，和腿长对得上', 'p-hand': '手掌长度约等于下巴到发际线（≈1 个脸长）', 'p-prop': '剑柄约 2 拳长，粗细和握拳的手对得上',
          'p-light': '人物投影朝右下，和左上 1 盏主光方向一致', 'i-action': '她回头看向镜头，动作读得出来',
          'i-figtype': '标题落在场景墙面，与人物相邻，字在墙前，没有印在头发或皮肤上'}


@pytest.fixture(autouse=True)
def harness_on(home, monkeypatch):
    monkeypatch.setenv('HEX_HARNESS', '1')


def poster(caps=('search', 'see'), vision=True, *, preview=False):
    brief = '做一张明日香的海报'
    if preview:
        brief += '，现在请出图'
        caps = (*caps, 'generate')
    out = engine.start(brief, list(caps), host='codex')
    if vision:
        ok({'vision': VISION})
    return out


def checks(bad=None, note='人物太小，只占画面四分之一'):
    why = {'effect': '第一眼看不到主角，海报远看不成立', 'fix': '人物放大到画面一半以上'}
    return [{'id': i, 'ok': i != bad, **({'note': note, **why} if i == bad else {'note': P_NOTE[i]} if i in P_NOTE else {})} for i in IDS]


def image_done(out):
    return ok({'outcome': {'ticket': out['generation']['ticket']['draft_id'], 'status': 'completed', 'evidence': 'host_observed',
                           'artifacts': [{'label': 'v.png'}]}})


# ---------------------------------------------------------------- 工单
def test_start_hands_out_one_order_and_a_short_contract(codex_home):
    out = poster(vision=False)
    o = out['order']
    assert o['step'] == out['next']['do'] and o['wait'] is False and o['goal'] and o['submit']
    assert 'say' not in out['next'] and o['how']                       # 具体做法只在工单里说一遍
    assert out['rules'] == harness.CONTRACT and len(out['rules']) <= 6


def test_order_says_when_to_stop_for_the_user(codex_home):
    poster()
    out = ok({'ask': [{'q': '想要哪种感觉？', 'aspect': '风格', 'options': ['热血', '安静'], 'why': '决定色调和构图'}]})
    assert out['order'] == {'step': 'wait', 'wait': True, 'goal': harness.STEPS['wait'][0]}


def test_draft_order_carries_the_rubric_for_this_use(codex_home):
    poster()
    out = ok({'user': '你定吧，别问了'})
    o = out['order']
    # box-opt 有意改动（待批准，单独补丁）：「别问了」只是不要再问——能搜就先自己找一次参考（同一轮可以接着交 draft，所以自检项照给）
    assert o['step'] == 'research' and [x['id'] for x in o['rubric']] == ['u1', 'u2', 'u3', 'u4', 'v']
    assert any('层级' in x['check'] for x in o['rubric']) and out['model_card']['model'] == 'gpt-image'
    assert not any('一主色一强调色' in x['check'] for x in o['rubric'])   # a9-dev10：问做法，不规定答案


def test_old_mode_has_no_order(codex_home, monkeypatch, preview_enabled):
    monkeypatch.setenv('HEX_HARNESS', '0')
    out = poster(vision=False, preview=True)
    assert 'order' not in out and out['next']['say'] and out['rules'] == engine.HOST_RULES
    assert ok({'draft': _draft()})['generation']['issued']            # 不要求 selfcheck


# ---------------------------------------------------------------- 循环 1：出稿自检
def test_draft_needs_a_selfcheck_against_the_rubric(codex_home, preview_enabled):
    poster(preview=True)
    err = rejected({'draft': _draft()})
    assert 'draft.selfcheck' in err and 'u1＝' in err
    assert '少了 u4' in rejected({'draft': _draft(selfcheck=SC[:3])})
    assert ok({'draft': _draft(selfcheck=SC)})['generation']['issued']
    assert [x['id'] for x in store.load_session()['drafts'][-1]['selfcheck']] == ['u1', 'u2', 'u3', 'u4', 'v']


def test_selfcheck_evidence_must_really_be_in_the_prompt(codex_home, preview_enabled):
    poster(preview=True)
    fake = SC[:3] + [{'id': 'u4', 'at': '一主色一强调色', 'why': W}] + SC[4:]            # 把检查项抄一遍，提示词里并没有这句
    assert '不在提示词里' in rejected({'draft': _draft(selfcheck=fake)})
    out = ok({'draft': _draft(selfcheck=SC[:3] + [{'id': 'u4', 'skip': '用户要求黑白，这次没有强调色'}] + SC[4:])})
    assert out['generation']['issued'] and store.load_session()['drafts'][-1]['selfcheck'][3]['skip']


# ---------------------------------------------------------------- 循环 2：看图自检，不合格自己重做一次
def test_inspect_then_auto_redo_once_then_show_the_user(codex_home, preview_enabled):
    poster(preview=True)
    out = ok({'draft': _draft(selfcheck=SC)})
    assert out['order']['step'] == 'generate_preview' and '先别把图发给用户' in out['order']['how']
    out = image_done(out)
    assert out['order']['step'] == 'inspect' and [x['id'] for x in out['order']['image_rubric']] == IDS
    assert 'user_text' not in out
    out = ok({'inspect': {'checks': checks('i-req'), 'verdict': 'redo'}})
    assert out['inspect']['auto_redo'] is True and out['order']['step'] == 'auto_redo' and out['order']['problems']
    assert 'user_text' not in out                                        # 用户没被打扰
    out = ok({'draft': _draft(VIS2, selfcheck=SC)})
    assert out['user_text'].startswith(engine.AUTO_REDO_LINE) and '人物太小' in out['user_text'] and out['generation']['issued']
    out = image_done(out)
    assert out['order']['step'] == 'inspect'
    out = ok({'inspect': {'checks': checks('i-flaw', '左手有六根手指'), 'verdict': 'redo'}})
    assert out['inspect']['auto_redo'] is False                          # 这一轮自己重做的次数用完了
    assert out['user_text'].startswith(engine.INSPECT_SHOW_LINE) and '六根手指' in out['user_text']
    assert out['order']['wait'] is True and '样图' in out['order']['goal']
    out = ok({'user': '确认'})
    assert out['delivery'] and out['user_reply_is'] == 'confirm'


def test_inspect_passes_straight_to_the_user(codex_home, preview_enabled):
    poster(preview=True)
    image_done(ok({'draft': _draft(selfcheck=SC)}))
    out = ok({'inspect': {'checks': checks(), 'verdict': 'show'}})
    # box-opt 有意改动（FIX-SPEC P0-3）：全部通过也要告诉用户自己查了什么（带数字的观察），不再只发图
    assert out['user_text'].startswith('出图后我先自己对了一遍') and out['order']['wait'] is True and '样图' in out['order']['goal']
    assert store.load_session()['inspects'][-1]['verified_by_hex'] is False


def test_inspect_is_checked(codex_home, preview_enabled):
    poster(preview=True)
    assert 'inspect：先出图' in rejected({'inspect': {'checks': checks(), 'verdict': 'show'}})
    image_done(ok({'draft': _draft(selfcheck=SC)}))
    assert '少了 i-flaw' in rejected({'inspect': {'checks': checks()[:1], 'verdict': 'show'}})
    assert 'note' in rejected({'inspect': {'checks': checks('i-req', ''), 'verdict': 'redo'}})
    assert 'verdict' in rejected({'inspect': {'checks': checks(), 'verdict': 'redo'}})


def test_host_that_cannot_see_is_not_asked_to_inspect(codex_home, preview_enabled):
    poster(caps=('search',), preview=True)
    out = image_done(ok({'draft': _draft(selfcheck=SC)}))
    assert out['order']['wait'] is True and '样图' in out['order']['goal']
    assert '没有声明能看图' in rejected({'inspect': {'checks': checks(), 'verdict': 'show'}})


def test_user_feedback_after_the_image_goes_back_to_the_normal_loop(codex_home, preview_enabled):
    poster(preview=True)
    image_done(ok({'draft': _draft(selfcheck=SC)}))
    out = ok({'user': '人物太小了'})                                      # 宿主没自检就把图给了用户：不卡住
    assert out['order']['step'] == 'critique_research_plan'


# ---------------------------------------------------------------- 循环 3：经验
def _one_session_with_a_fix(codex_home, fix='人物放大到占画面三分之二'):
    poster(preview=True)
    image_done(ok({'draft': _draft(selfcheck=SC)}))
    ok({'inspect': {'checks': checks(), 'verdict': 'show'}})
    ok({'user': '人物太小了'})
    ok({'revision': {'problems': [{'what': '人物只占画面四分之一，第一眼看不到'}],
                     'changes': [{'what': fix, 'why': '海报远看先看大形状'}]}})
    sc = [x for x in store.load_session() and engine.status()['order']['rubric']]
    out = ok({'draft': _draft(VIS2, selfcheck=[{'id': x['id'], 'at': dict((s['id'], s['at']) for s in SC).get(x['id'], '人物占画面三分之二'),
                                                'why': W} for x in sc])})
    image_done(out)
    ok({'inspect': {'checks': [{'id': x['id'], 'ok': True, **({'note': P_NOTE[x['id']]} if x['id'] in P_NOTE else {})} for x in engine.status()['order']['image_rubric']], 'verdict': 'show'}})
    assert ok({'user': '确认'})['delivery']


def test_fixes_are_harvested_when_the_user_confirms(codex_home, preview_enabled):
    _one_session_with_a_fix(codex_home)
    d = lessons.load()
    assert [(e['use'], e['models'], e['n']) for e in d['lessons']] == [('poster', ['gpt-image'], 1)]
    assert d['runs']['poster|gpt-image'] == {'sessions': 1, 'first_pass': 0, 'rounds': 1}
    poster()
    out = ok({'user': '你定吧，别问了'})
    assert out['order']['lessons'] == ['人物放大到占画面三分之二'] and len(out['order']['rubric']) == 5   # 只出现过一次：提示，不强制


def _offered_after_two_sessions(codex_home):
    """a9-dev10：同一处在两个会话里改过、改完用户都点了头，HEX 先问用户“以后都先查吗”，同意才升成必查项。"""
    _one_session_with_a_fix(codex_home)
    poster(preview=True)
    image_done(ok({'draft': _draft(selfcheck=SC)}))
    ok({'inspect': {'checks': checks(), 'verdict': 'show'}})
    ok({'user': '人物太小了'})
    ok({'revision': {'problems': [{'what': '人物只占画面四分之一，第一眼看不到'}],
                     'changes': [{'what': '人物放大，占到画面三分之二', 'why': '海报远看先看大形状'}]}})
    out = ok({'draft': _draft(VIS2, selfcheck=SC_FIX)})
    image_done(out)
    ok({'inspect': {'checks': [{'id': x['id'], 'ok': True, **({'note': P_NOTE[x['id']]} if x['id'] in P_NOTE else {})} for x in engine.status()['order']['image_rubric']], 'verdict': 'show'}})   # dev11 N3：含 k1
    out = ok({'user': '确认'})
    e = lessons.load()['lessons']
    assert len(e) == 1 and e[0]['n'] == 2 and e[0]['status'] == 'proposed'
    assert '【以后要先查吗】' in out['user_text'] and '人物放大' in out['user_text']
    poster()
    assert len(ok({'user': '你定吧，别问了'})['order']['rubric']) == 5          # 还没同意：只当提示（4 项用途 + 视觉定位）
    return e[0]['id']


def test_a_fix_seen_in_two_sessions_is_offered_before_it_becomes_a_check(codex_home, preview_enabled):
    _offered_after_two_sessions(codex_home)


def _answer_in_the_asking_session(reply):
    sid = [p.stem for p in (store.home() / 'sessions').glob('*.json') if (store.load_session(p.stem) or {}).get('pending_lesson')]
    assert len(sid) == 1
    return engine.turn({'user': reply}, sid[0])


def test_adopted_lesson_becomes_a_rubric_item(codex_home, preview_enabled):
    lid = _offered_after_two_sessions(codex_home)
    assert _answer_in_the_asking_session('可以')['lesson_adopted'] == [lid]
    poster()
    rb = ok({'user': '你定吧，别问了'})['order']['rubric']
    assert len(rb) == 6 and rb[4]['id'] == lid and '用户同意' in rb[4]['check']
    assert f'少了 {lid}' in rejected({'draft': _draft(selfcheck=SC)})
    ok({'draft': _draft(VIS2, selfcheck=SC + [{'id': lid, 'at': '人物占画面三分之二', 'why': W}])})


def test_declined_lesson_is_dropped(codex_home, preview_enabled):
    lid = _offered_after_two_sessions(codex_home)
    out = _answer_in_the_asking_session('不用')
    assert out['lesson_declined'] == [lid] and lessons.load()['lessons'][0]['status'] == 'declined'
    poster()
    o = ok({'user': '你定吧，别问了'})['order']
    assert len(o['rubric']) == 5 and 'lessons' not in o


def test_selfcheck_needs_a_reason(codex_home):
    poster()
    no_why = [{k: v for k, v in x.items() if k != 'why'} for x in SC]
    assert 'why：说清你为什么这样做' in rejected({'draft': _draft(selfcheck=no_why)})


def test_poster_knowledge_no_longer_prescribes_one_answer():
    from pathlib import Path
    from hexagent import uses
    p = uses.match('海报')
    assert all('一主色一强调色' not in c for c in p['checks']) and len(p['checks']) == 4
    md = (Path(cli.__file__).parent / 'knowledge' / 'aesthetics.md').read_text(encoding='utf-8')
    for absolute in ('定一个主色、一个强调色，其余是中性色。颜色越多越难', '留白是给文字的，不是剩下的', '比完整居中更有张力', '海报主体通常占画面 1/2–2/3'):
        assert absolute not in md, absolute


def test_session_only_sessions_teach_nothing(codex_home, preview_enabled):
    poster(preview=True)
    ok({'user': '这次的选择只限这次，别记成长期口味', 'memory_scope': {'session_only': True, 'quote': '只限这次'}})
    image_done(ok({'draft': _draft(selfcheck=SC)}))
    ok({'inspect': {'checks': checks(), 'verdict': 'show'}})
    ok({'user': '确认'})
    assert lessons.load()['runs'] == {}


def test_repeated_rejections_show_up_as_a_watch_note(codex_home):
    poster()
    bad = {'brief': {'set': [{'aspect': '用途', 'value': '封面', 'source': 'hex'}]}}
    rejected(bad)
    rejected(bad)
    o = engine.status()['order']
    assert o['step'] == 'understand' and '被退回过 2 次' in o['watch']


def test_corrupt_lessons_file_is_ignored_and_not_overwritten(codex_home, home, preview_enabled):
    home.mkdir(parents=True, exist_ok=True)
    (home / 'lessons.json').write_text('{oops', encoding='utf-8')
    poster(preview=True)
    assert ok({'draft': _draft(selfcheck=SC)})['generation']['issued']
    assert (home / 'lessons.json').read_text(encoding='utf-8') == '{oops'


def test_lessons_can_be_listed_and_removed(codex_home, capsys, preview_enabled):
    _one_session_with_a_fix(codex_home)
    lid = lessons.listing()['lessons'][0]['id']
    assert cli.main(['lessons', 'list']) == 0 and lid in capsys.readouterr().out
    assert cli.main(['lessons', 'forget', lid]) == 0
    assert lessons.listing()['lessons'] == []


# ---------------------------------------------------------------- 自主步数有上限
def test_too_many_steps_without_the_user_ends_in_a_report(codex_home, home):
    home.mkdir(parents=True, exist_ok=True)
    (home / 'config.json').write_text(json.dumps({'limits': {'max_auto_steps': 2}}), encoding='utf-8')
    poster(vision=False)
    ok({'brief': {'set': [{'aspect': '用途', 'value': '海报', 'source': 'user', 'quote': '海报'}]}})
    out = ok({'brief': {'set': [{'aspect': '主体', 'value': '明日香', 'source': 'user', 'quote': '明日香'}]}})
    assert out['order']['step'] == 'report' and out['order']['wait'] is True
    out = ok({'user': '继续'})
    assert out['order']['step'] != 'report'


# ---------------------------------------------------------------- 说明变短
def test_guide_is_short_by_default_and_full_on_request():
    short, full = cli.guide_text(), cli.guide_text(True)
    assert 'order' in short and len(short) < len(full) / 4
    assert mcp_server.call('hex_guide', {})['guide'] == short and mcp_server.call('hex_guide', {'full': True})['guide'] == full


def test_guide_file_is_shipped():
    from pathlib import Path
    assert '"GUIDE.md"' in (Path(__file__).resolve().parents[1] / 'pyproject.toml').read_text(encoding='utf-8')
