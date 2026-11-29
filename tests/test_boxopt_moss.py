"""box-opt：MOSS 模型卡 + 工单上的可选 backend_hints（只在接入层 hosts.py/mcp_server.py；未验证）。"""
from hexagent import hosts, models


def test_moss_card_loads_and_is_marked_unverified():
    c = models.cards()['moss-image']
    assert c['backend_hints']['prompt_enhancer'] == 'off' and c['backend_hints']['status'] == 'unverified'
    assert '未在本机验证' in c['note']


def test_backend_hints_attach_only_to_moss_tickets():
    out = {'generation': {'ticket': {'model': 'moss-image', 'prompt': 'x'}}, 'other': {'ticket': {'model': 'flux'}}}
    hosts.backend_hints(out)
    assert out['generation']['ticket']['backend_hints']['prompt_enhancer'] == 'off'
    assert 'backend_hints' not in out['other']['ticket']
    hosts.backend_hints(None)   # 不是 dict 不报错


def test_mcp_tells_host_to_route_hex_requests_through_hex_start():
    from hexagent import mcp_server
    d = [t for t in mcp_server.TOOLS if t['name'] == 'hex_start'][0]['description']
    assert '先调用它' in d and '不要自己直接出图' in d


def test_comfy_workflow_names_map_to_model_cards():
    from hexagent import backends
    assert backends.workflow_model(['krea2_turbo_int8_convrot.json']) == 'krea2'
    assert backends.workflow_model([r'workflows\MOSS\moss-small-test.workflow.json']) == 'moss-image'
    assert backends.workflow_model(['qwen_image_t2i.json']) == 'qwen-image'
    assert backends.workflow_model(['sdxl_base.json']) is None
    for mid in ('krea2', 'moss-image', 'qwen-image'):
        assert mid in models.cards()


def test_user_naming_local_models_selects_the_card():
    assert models.named('本地的，用 Krea2 吧')[0] == 'krea2'
    assert models.named('本地的，用 Moss。')[0] == 'moss-image'
    assert models.named('用千问2.1')[0] == 'qwen-image'


def test_wallpaper_default_resolution():
    from hexagent import uses
    assert '1920×1080' in uses.match('电脑壁纸', '')['size']
