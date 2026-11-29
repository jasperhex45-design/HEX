import pytest

from hexagent import engine


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv('HEX_HOME', str(tmp_path / 'hexhome'))
    monkeypatch.delenv('HEX_ALLOW_GEN', raising=False)
    # a5：测试不受外部环境的出图总开关影响（需要它的测试自己 setenv）；之前在 HEX_NO_GEN=1 的环境里有 3 项会失败
    monkeypatch.delenv('HEX_NO_GEN', raising=False)
    # a9-dev6：不扫本机的出图途径（测试要可重复；需要的测试自己 setenv 或写 backends.json）
    monkeypatch.setenv('HEX_BACKENDS_SCAN', '0')
    monkeypatch.delenv('HEX_LOOP', raising=False)   # 重放工具会设 HEX_LOOP=0，别漏到别的测试里
    monkeypatch.delenv('HEX_STRICT', raising=False)   # 同上：重放工具会设 HEX_STRICT=1
    monkeypatch.setenv('HEX_HARNESS', '0')   # a9-dev9：旧测试按 dev8 的“建议”模式跑；工单/自检的测试自己打开
    monkeypatch.setenv('HEX_AESTHETIC', '0')   # R42：旧的自检用例按 R41 以前的流程跑；审美关卡（主意/专业主参考/并排比）的用例自己打开
    monkeypatch.delenv('HEX_VISIBLE_GATE', raising=False)   # a9-dev11：重放工具会设 HEX_VISIBLE_GATE=0，别漏到别的测试里
    return tmp_path / 'hexhome'


@pytest.fixture
def preview_enabled(monkeypatch):
    """Synthetic preview execution context for tests that exercise its downstream protocol."""
    monkeypatch.setenv('HEX_ALLOW_GEN', '1')


def ok(payload):
    out = engine.turn(payload)
    assert out['ok']
    return out


def rejected(payload) -> str:
    with pytest.raises(engine.Reject) as e:
        engine.turn(payload)
    return '\n'.join(e.value.errors)


EARBUDS = '我用 Midjourney，白色无线耳机产品静物，纯白背景，顶部留出放标题的位置，不要出现任何文字和logo，4:5'


def earbud_draft(**over):
    d = {'model': 'midjourney', 'aspect_ratio': '4:5', 'avoid': ['text', 'logo'],
         'prompt': 'white true wireless earbuds beside their open charging case, product still life on a pure white seamless '
                   'background, subjects in the lower half with clean empty space across the top third, one large softbox '
                   'from upper left, soft gradient highlights on glossy white plastic, faint contact shadow',
         'decisions': [
             {'aspect': '主体', 'what': '白色无线耳机', 'source': 'user', 'quote': '白色无线耳机', 'at': 'white true wireless earbuds'},
             {'aspect': '背景色', 'what': '纯白无缝背景', 'source': 'user', 'quote': '纯白背景', 'at': 'pure white seamless'},
             {'aspect': '构图', 'what': '上方三分之一留空', 'source': 'user', 'quote': '顶部留出放标题的位置', 'at': 'empty space across the top third'},
             {'aspect': '排除', 'what': '--no text, logo', 'source': 'user', 'quote': '不要出现任何文字和logo', 'at': '--no text, logo'},
             {'aspect': '光', 'what': '左上方一个大柔光箱、渐变高光、接触阴影', 'source': 'hex', 'why': '白产品放白底要靠高光和阴影分出轮廓',
              'at': 'one large softbox from upper left'}]}
    d.update(over)
    return d


def look(light='左侧窗光', color='暖棕和奶白', comp='主体居中'):
    """草稿必须写清光、色、构图三项决定：测试里用这三条 HEX 决定补齐。"""
    return [{'aspect': '光', 'what': light, 'source': 'hex', 'why': '测试用：光的决定'},
            {'aspect': '色调', 'what': color, 'source': 'hex', 'why': '测试用：色的决定'},
            {'aspect': '构图', 'what': comp, 'source': 'hex', 'why': '测试用：构图决定'}]


def remember(item, reply='对'):
    """学长期口味：先提交 learn（HEX 会问用户“以后都按这个来吗？”），再由用户肯定，才真正记下。"""
    out = ok({'learn': [item]})
    assert out['pending_memory'] and '【要记住吗】' in out['user_text']
    out = ok({'user': reply})
    return out['learned'][0]['id']


# ---------------------------------------------------------------- a7：标出会调用口味库管理接口的测试
# 独立复测指出：套件里有些测试会在“一次性的合成数据目录”上调用 taste 管理接口（restore/forget/purge/edit、迁移写入、MCP 管理开关）。
# 它们从不碰真实用户状态；但测试方如果要求“完全不跑管理类测试”，可以用  -m "not synthetic_admin"  排除。
import inspect as _inspect
import re as _re

_ADMIN = _re.compile(r"taste\.(restore|forget|purge|edit|migrate_apply)\(|'--apply'|HEX_MCP_ADMIN|\['taste', '(forget|purge|edit|restore)'"
                     r"|'action': '(forget|purge|edit|restore)'")


def pytest_configure(config):
    config.addinivalue_line('markers', 'synthetic_admin: 在一次性的合成数据目录上调用口味库管理接口（不碰真实状态）')


def admin_record_stems() -> set:
    """a8：独立复测发现，只扫测试源码会漏掉“重放的记录里含管理调用”的测试（v4 的 s3 记录里有 migrate --apply）。
    这里扫描所有记录：含 migrate --apply、taste forget/purge/edit/restore、MCP hex_taste 的这几种动作（包括被拒的尝试）的记录，
    凡是测试源码里引用了它的文件名，都标 synthetic_admin。"""
    import json as _json
    from pathlib import Path as _P
    stems = set()
    for f in sorted((_P(__file__).resolve().parents[1] / 'records').rglob('*.jsonl')):
        for line in f.read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            r = _json.loads(line)
            a = r.get('argv') or []
            act = (r.get('input') or {}).get('action') if isinstance(r.get('input'), dict) else None
            if (a[:1] == ['migrate'] and '--apply' in a) or (a[:1] == ['taste'] and len(a) > 1 and a[1] in ('forget', 'purge', 'edit', 'restore')) \
                    or (a[:2] == ['mcp', 'hex_taste'] and act in ('forget', 'purge', 'edit', 'restore')):
                stems.add(f.stem)
                break
    return stems


_ADMIN_STEMS = admin_record_stems()


def pytest_collection_modifyitems(config, items):
    for it in items:
        fn = getattr(it, 'function', None)
        try:
            src = _inspect.getsource(fn) if fn else ''
        except (OSError, TypeError):
            src = ''
        mod = ''
        try:
            mod = _inspect.getsource(_inspect.getmodule(fn)) if fn else ''
        except (OSError, TypeError):
            pass
        # 测试函数里直接调用管理接口；或者测试（或它所在文件的常量，例如 ORDER 列表）引用了含管理调用的记录
        refs_admin_record = any(f"'{st}'" in src or f'{st}.jsonl' in src or
                                (f"'{st}'" in mod and 'replay' in src) for st in _ADMIN_STEMS)
        if _ADMIN.search(src) or refs_admin_record:
            it.add_marker('synthetic_admin')
