"""HEX 本机可选 ComfyUI 渲染与显存管家（tools/hex_render.py）。

设计原则（通用兼容优先 + 个人定制解耦）：
1. 通用兼容：hexagent/ 核心包保持 100% 平台无关（同等服务 Seedream / Nano Banana / MJ / GPT Image 等闭源模型）；
   本脚本仅作为本机 ComfyUI 可选执行器，所有路径支持环境变量（HEX_COMFY_URL / HEX_COMFY_DIR），
   且默认管线不写死任何私有 LoRA，缺失节点或 LoRA 时自动优雅降级。
2. LookDev 动态路由（--lookdev auto|clean|film|eastern）：
   - clean   ：极净商业/现代工业/海报底图/产品/建筑车，零强制胶片滤镜 LoRA
   - film    ：胶片剧照/复古叙事，按需加载胶片 LoRA
   - eastern ：东方意境/水墨，按需加载国风 LoRA
   - 个人自定义 LoRA 配方独立存放在 HEX_HOME/render_profiles.json，与源码彻底解耦。
3. 像素级参考图迁移（--ref-image / --ref-strength）：
   - 自动检测本机是否安装 Krea2StyleTransfer 节点，已安装则上传参考图走原生像素风格迁移，未安装则降级纯文生图。
4. 海报图字咬合自动前景遮罩（fg-mask 子命令 / --auto-fg-mask）：
   - 自动检测本机 RMBG 节点，抠出透明前景 PNG 传入 tools/typeset_poster.py --fg-mask。
5. 显存管家：支持 --free-after、status、free-vram 与 shutdown。
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hexagent import visual

COMFY_HOST = os.environ.get('HEX_COMFY_HOST', '127.0.0.1')
COMFY_PORT = int(os.environ.get('HEX_COMFY_PORT', '8188'))
COMFY_URL = (os.environ.get('HEX_COMFY_URL') or f'http://{COMFY_HOST}:{COMFY_PORT}').rstrip('/')
COMFY_DIR = Path(os.environ.get('HEX_COMFY_DIR') or r'D:\Comfy-Desktop\ComfyUI-Installs\ComfyUI\ComfyUI')
COMFY_PY = COMFY_DIR / '.venv' / 'Scripts' / 'python.exe'
TYPESET_SCRIPT = ROOT / 'tools' / 'typeset_poster.py'

ASPECT_SIZES: dict[str, tuple[int, int]] = {
    '1:1': (1152, 1152),
    '3:4': (1024, 1360),
    '4:3': (1360, 1024),
    '2:3': (960, 1440),
    '3:2': (1440, 960),
    '9:16': (864, 1536),
    '16:9': (1536, 864),
    '21:9': (1664, 704),
}

DEFAULT_NEG = (
    'text, letters, numbers, typography, watermark, signature, logo overlay, '
    'brutalist concrete wall, raw concrete architecture, concrete pavilion, grey cement wall, rough concrete background, '
    'worst quality, blurry, lowres, deformed anatomy, extra limbs, jpeg artifacts'
)

_EASTERN_CUES = ('水墨', '国画', '宋画', '写意', '工笔', '宣纸', '敦煌', '墨分五色', 'ink wash', 'xieyi', 'gongbi')
_FILM_CUES = ('胶片', '银盐', '颗粒', '电影剧照', '35mm', 'kodak', 'halation', '黑柔', '复古', 'analog film', 'film grain', 'film still')


def _hex_home() -> Path:
    return Path(os.environ.get('HEX_HOME') or r'D:\hex\data')


def load_render_profiles(path: str | Path = '') -> dict[str, list[dict[str, Any]]]:
    """读取可选外部 LoRA 定制配方（HEX_HOME/render_profiles.json）；不存在则返回空字典（纯通用基线）。"""
    p = Path(path) if path else (_hex_home() / 'render_profiles.json')
    if not p.is_file():
        return {}
    try:
        raw = json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    profs = raw.get('profiles', raw) if isinstance(raw, dict) else {}
    if not isinstance(profs, dict):
        return {}
    out: dict[str, list[dict[str, Any]]] = {}
    for key, items in profs.items():
        if isinstance(items, list):
            cleaned = []
            for item in items:
                if isinstance(item, dict) and str(item.get('lora') or '').strip():
                    cleaned.append({'lora': str(item['lora']).strip(), 'strength': float(item.get('strength', 0.5))})
            out[str(key)] = cleaned
    return out


def lora_exists(lora_rel: str, comfy_dir: Path | None = None) -> bool:
    """检查 LoRA 文件是否存在于本机 ComfyUI models/loras 下；不存在则跳过不崩溃。"""
    base = (comfy_dir or COMFY_DIR) / 'models' / 'loras'
    if not base.is_dir():
        return False
    norm = str(lora_rel).replace('\\', '/')
    return (base / norm).is_file()


def resolve_profile_loras(profile_key: str, profiles: dict[str, list[dict[str, Any]]] | None = None,
                          *, check_disk: bool = True, comfy_dir: Path | None = None) -> list[dict[str, Any]]:
    profs = load_render_profiles() if profiles is None else profiles
    out = []
    for item in profs.get(profile_key) or []:
        if not check_disk or lora_exists(item['lora'], comfy_dir=comfy_dir):
            out.append(item)
    return out


def choose_lookdev(prompt: str, requested: str = 'auto') -> str:
    req = (requested or 'auto').strip().lower()
    if req in ('clean', 'film', 'eastern'):
        return req
    p = (prompt or '').lower()
    if any(k in p for k in _EASTERN_CUES):
        return 'eastern'
    if any(k in p for k in _FILM_CUES):
        return 'film'
    return 'clean'


def is_comfy_online(timeout: float = 2.5) -> bool:
    try:
        with urllib.request.urlopen(f'{COMFY_URL}/system_stats', timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def has_comfy_node(class_type: str, timeout: float = 3.0) -> bool:
    try:
        qs = urllib.parse.quote(class_type, safe='')
        with urllib.request.urlopen(f'{COMFY_URL}/object_info/{qs}', timeout=timeout) as r:
            data = json.loads(r.read().decode('utf-8'))
            return isinstance(data, dict) and class_type in data
    except Exception:
        return False


def upload_image_to_comfy(img_path: str | Path) -> str:
    """将本地参考图/底图上传至 ComfyUI /upload/image，返回 LoadImage 可用的文件名。"""
    p = Path(img_path)
    if not p.is_file():
        raise FileNotFoundError(f'待上传图片不存在：{p}')
    boundary = f'----HexBoundary{uuid.uuid4().hex}'
    mime = mimetypes.guess_type(p.name)[0] or 'application/octet-stream'
    body = b''.join([
        f'--{boundary}\r\n'.encode('utf-8'),
        f'Content-Disposition: form-data; name="image"; filename="{p.name}"\r\n'.encode('utf-8'),
        f'Content-Type: {mime}\r\n\r\n'.encode('utf-8'),
        p.read_bytes(),
        b'\r\n',
        f'--{boundary}\r\n'.encode('utf-8'),
        b'Content-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n',
        f'--{boundary}--\r\n'.encode('utf-8'),
    ])
    req = urllib.request.Request(
        f'{COMFY_URL}/upload/image',
        data=body,
        headers={'Content-Type': f'multipart/form-data; boundary={boundary}'},
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        resp = json.loads(r.read().decode('utf-8'))
    sub = str(resp.get('subfolder') or '').strip()
    name = str(resp.get('name') or p.name)
    return f'{sub}/{name}' if sub else name


def ensure_comfy_online(wait_seconds: int = 60) -> dict[str, Any]:
    if is_comfy_online():
        return {'ok': True, 'started_now': False, 'url': COMFY_URL}
    if not COMFY_PY.is_file() or not (COMFY_DIR / 'main.py').is_file():
        return {'ok': False, 'reason': f'未找到本机 ComfyUI 安装目录：{COMFY_DIR}'}

    creationflags = 0
    if os.name == 'nt':
        creationflags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, 'CREATE_NO_WINDOW', 0)

    log_dir = _hex_home() / 'logs'
    log_dir.mkdir(parents=True, exist_ok=True)
    log_fp = open(log_dir / 'comfy_autostart.log', 'a', encoding='utf-8')

    subprocess.Popen(
        [str(COMFY_PY), 'main.py', '--listen', COMFY_HOST, '--port', str(COMFY_PORT)],
        cwd=str(COMFY_DIR),
        stdout=log_fp,
        stderr=log_fp,
        creationflags=creationflags,
    )
    t0 = time.time()
    while time.time() - t0 < wait_seconds:
        if is_comfy_online(timeout=2.0):
            return {'ok': True, 'started_now': True, 'url': COMFY_URL, 'boot_sec': round(time.time() - t0, 1)}
        time.sleep(1.5)
    return {'ok': False, 'reason': f'ComfyUI 启动超过 {wait_seconds}s 仍未响应'}


def free_vram() -> dict[str, Any]:
    if not is_comfy_online():
        return {'ok': True, 'online': False, 'note': 'ComfyUI 未运行，显存已空'}
    payload = json.dumps({'unload_models': True, 'free_memory': True}).encode('utf-8')
    req = urllib.request.Request(f'{COMFY_URL}/free', data=payload, headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return {'ok': r.status == 200, 'online': True, 'action': 'unloaded_models_and_freed_vram'}
    except Exception as exc:
        return {'ok': False, 'online': True, 'reason': str(exc)}


def shutdown_comfy() -> dict[str, Any]:
    free_res = free_vram()
    killed = []
    if os.name == 'nt':
        ps_cmd = (
            f"Get-NetTCPConnection -LocalPort {COMFY_PORT} -State Listen -ErrorAction SilentlyContinue | "
            "Select-Object -ExpandProperty OwningProcess -Unique | "
            "ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue; Write-Output $_ }"
        )
        proc = subprocess.run(['powershell', '-NoProfile', '-Command', ps_cmd], capture_output=True, text=True, timeout=15)
        killed = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip().isdigit()]
    time.sleep(0.8)
    return {'ok': not is_comfy_online(timeout=1.5), 'killed_pids': killed, 'free_step': free_res}


def choose_auto_model(prompt: str) -> str:
    p = (prompt or '').lower()
    qwen_cues = ('纯白棚拍', '白底棚拍', '电商白底', 'qwen', 'studio white backdrop')
    if any(k in p for k in qwen_cues):
        return 'qwen21'
    return 'moss_krea2'


def _chain_loras(graph: dict[str, Any], model_ref: list[Any], loras: list[dict[str, Any]], start_id: int) -> list[Any]:
    cur = model_ref
    nid = start_id
    for item in loras:
        graph[str(nid)] = {
            'class_type': 'LoraLoaderModelOnly',
            'inputs': {'model': cur, 'lora_name': item['lora'], 'strength_model': float(item.get('strength', 0.5))},
        }
        cur = [str(nid), 0]
        nid += 1
    return cur


def _attach_krea2_style_transfer(
    graph: dict[str, Any],
    model_ref: list[Any],
    vae_ref: list[Any],
    clip_ref: list[Any],
    latent_ref: list[Any],
    ref_image_name: str,
    ref_strength: float = 0.75,
    start_id: int = 900,
) -> list[Any]:
    """挂载本地原生 ComfyUI-Krea2-StyleTransfer 像素级风格参考迁移节点。"""
    n_load = str(start_id)
    n_ref = str(start_id + 1)
    n_cond = str(start_id + 2)
    n_xfer = str(start_id + 3)
    graph[n_load] = {'class_type': 'LoadImage', 'inputs': {'image': ref_image_name}}
    graph[n_ref] = {
        'class_type': 'Krea2StyleReference',
        'inputs': {
            'vae': vae_ref, 'target_latent': latent_ref, 'reference_image': [n_load, 0],
            'fit': 'crop', 'upscale_method': 'lanczos',
        },
    }
    graph[n_cond] = {'class_type': 'CLIPTextEncode', 'inputs': {'clip': clip_ref, 'text': ''}}
    mode = 'recommended' if abs(float(ref_strength) - 1.0) < 1e-6 else 'custom'
    graph[n_xfer] = {
        'class_type': 'Krea2StyleTransfer',
        'inputs': {
            'model': model_ref,
            'reference_latent': [n_ref, 0],
            'ref_conditioning': [n_cond, 0],
            'mode': mode,
            'style_strength': max(0.0, min(2.0, float(ref_strength))),
            'value_adain_strength': 0.65,
            'ref_value_mix': 1.0,
            'ref_k_strength': 1.06,
            'rf_mode': 'flowturbo_pc',
            'gamma': 0.5,
            'beta': 2.5,
            'high_scale_start': 1.04,
            'high_scale_end': 0.0,
            'low_scale_start': 1.0,
            'low_scale_end': 1.10,
            'adain_strength': 0.85,
            'blocks': '7-27',
        },
    }
    return [n_xfer, 0]


def _build_qwen21_graph(prompt: str, neg: str, w: int, h: int, seed: int, steps: int) -> dict[str, Any]:
    return {
        '468': {'class_type': 'UNETLoader', 'inputs': {'unet_name': 'qwen_image_2.1_int8_convrot.safetensors', 'weight_dtype': 'default'}},
        '476': {'class_type': 'ModelAttentionBackend', 'inputs': {'model': ['468', 0], 'attention': 'comfy kitchen attention'}},
        '470': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': 'qwen3vl_8b_int8_convrot.safetensors', 'type': 'qwen_image', 'device': 'default'}},
        '471': {'class_type': 'VAELoader', 'inputs': {'vae_name': 'qwen_image_2.1_vae_bf16.safetensors'}},
        '469': {'class_type': 'TextEncodeQwenImage21', 'inputs': {
            'clip': ['470', 0], 'prompt': prompt, 'negative_prompt': neg, 'resolution': 1024,
        }},
        '472': {'class_type': 'EmptyLatentImage', 'inputs': {'width': w, 'height': h, 'batch_size': 1}},
        '474': {'class_type': 'KSampler', 'inputs': {
            'model': ['476', 0], 'positive': ['469', 0], 'negative': ['469', 1], 'latent_image': ['472', 0],
            'seed': seed, 'steps': steps, 'cfg': 1.0, 'sampler_name': 'euler', 'scheduler': 'simple', 'denoise': 1.0,
        }},
        '473': {'class_type': 'VAEDecode', 'inputs': {'samples': ['474', 0], 'vae': ['471', 0]}},
        '477': {'class_type': 'SaveImage', 'inputs': {'images': ['473', 0], 'filename_prefix': 'HEX_Qwen21'}},
    }


def _build_moss_graph(prompt: str, neg: str, w: int, h: int, seed: int, steps: int,
                      *, loras: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    graph: dict[str, Any] = {
        '28': {'class_type': 'UNETLoader', 'inputs': {'unet_name': 'moss_image_sft_int8_convrot.safetensors', 'weight_dtype': 'default'}},
        '30': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': 'qwen3.5_9b_int8_convrot.safetensors', 'type': 'moss_image', 'device': 'default'}},
        '32': {'class_type': 'VAELoader', 'inputs': {'vae_name': 'flux2-vae.safetensors'}},
        '29': {'class_type': 'CLIPTextEncode', 'inputs': {'clip': ['30', 0], 'text': prompt}},
        '36': {'class_type': 'CLIPTextEncode', 'inputs': {'clip': ['30', 0], 'text': neg}},
        '35': {'class_type': 'EmptyFlux2LatentImage', 'inputs': {'width': w, 'height': h, 'batch_size': 1}},
        '37': {'class_type': 'VAEDecode', 'inputs': {'samples': ['31', 0], 'vae': ['32', 0]}},
        '9': {'class_type': 'SaveImage', 'inputs': {'images': ['37', 0], 'filename_prefix': 'HEX_MOSS'}},
    }
    m_ref = _chain_loras(graph, ['28', 0], loras or [], start_id=800)
    graph['38'] = {'class_type': 'SkipLayerGuidanceDiTSimple', 'inputs': {
        'model': m_ref, 'double_layers': '', 'single_layers': '22', 'start_percent': 0.0, 'end_percent': 0.5,
    }}
    graph['31'] = {'class_type': 'KSampler', 'inputs': {
        'model': ['38', 0], 'positive': ['29', 0], 'negative': ['36', 0], 'latent_image': ['35', 0],
        'seed': seed, 'steps': steps, 'cfg': 3.0, 'sampler_name': 'er_sde', 'scheduler': 'simple', 'denoise': 1.0,
    }}
    return graph


def _build_krea2_graph(prompt: str, w: int, h: int, seed: int, steps: int = 8,
                       *, loras: list[dict[str, Any]] | None = None,
                       ref_image_name: str = '', ref_strength: float = 0.75) -> dict[str, Any]:
    graph: dict[str, Any] = {
        '269': {'class_type': 'UNETLoader', 'inputs': {'unet_name': 'krea2_turbo_int8_convrot.safetensors', 'weight_dtype': 'default'}},
        '270': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': 'qwen3vl_4b_fp8_scaled.safetensors', 'type': 'krea2', 'device': 'default'}},
        '271': {'class_type': 'VAELoader', 'inputs': {'vae_name': 'Qwen_image_vae.safetensors'}},
        '75': {'class_type': 'CLIPTextEncode', 'inputs': {'clip': ['270', 0], 'text': prompt}},
        '66': {'class_type': 'ConditioningZeroOut', 'inputs': {'conditioning': ['75', 0]}},
        '22': {'class_type': 'EmptySD3LatentImage', 'inputs': {'width': w, 'height': h, 'batch_size': 1}},
        '277': {'class_type': 'VAEDecode', 'inputs': {'samples': ['276', 0], 'vae': ['271', 0]}},
        '9': {'class_type': 'SaveImage', 'inputs': {'images': ['277', 0], 'filename_prefix': 'HEX_Krea2'}},
    }
    m_ref = _chain_loras(graph, ['269', 0], loras or [], start_id=820)
    if ref_image_name:
        m_ref = _attach_krea2_style_transfer(
            graph, m_ref, ['271', 0], ['270', 0], ['22', 0],
            ref_image_name=ref_image_name, ref_strength=ref_strength, start_id=900,
        )
    graph['276'] = {'class_type': 'KSamplerAdvanced', 'inputs': {
        'model': m_ref, 'positive': ['75', 0], 'negative': ['66', 0], 'latent_image': ['22', 0],
        'add_noise': 'enable', 'noise_seed': seed, 'steps': steps, 'cfg': 1.0,
        'sampler_name': 'euler', 'scheduler': 'beta', 'start_at_step': 0, 'end_at_step': 99,
        'return_with_leftover_noise': 'disable',
    }}
    return graph


def _moss_merge_inputs() -> dict[str, Any]:
    fields = [
        'm_video_embedder', 'm_text_proj', 'm_text_block0', 'm_text_block1', 'm_time', 'm_shared',
        *(f'm_L{i:02d}' for i in range(42)), 'm_final_norm', 'm_final_linear', 'm_head',
    ]
    d: dict[str, Any] = {
        'base_model': ['397', 0], 'sft_model': ['28', 0],
        'preset': 'Balanced', 'strength': 1.0, 'merge_info': '',
    }
    for f in fields:
        d[f] = 0.0
    return d


def _build_moss_krea2_graph(
    prompt: str, neg: str, w: int, h: int, seed: int,
    moss_steps: int = 35, krea_steps: int = 8, start_at_step: int = 5, scale_by: float = 1.0,
    *, moss_loras: list[dict[str, Any]] | None = None,
    krea_loras: list[dict[str, Any]] | None = None,
    ref_image_name: str = '', ref_strength: float = 0.75,
) -> dict[str, Any]:
    """Pass 1: MOSS SFT+Base Balanced Merge（LoRA 按 LookDev 动态加载，clean 默认 0 胶片滤镜）
       Pass 2: Krea 2 Turbo 同分辨率微反差精修（可选挂载 Krea2StyleTransfer 像素风格参考）"""
    graph: dict[str, Any] = {
        '28': {'class_type': 'UNETLoader', 'inputs': {'unet_name': 'moss_image_sft_int8_convrot.safetensors', 'weight_dtype': 'default'}},
        '397': {'class_type': 'UNETLoader', 'inputs': {'unet_name': 'moss_image_base_int8_convrot.safetensors', 'weight_dtype': 'default'}},
        '396': {'class_type': 'MOSSMergePreset', 'inputs': _moss_merge_inputs()},
        '30': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': 'qwen3.5_9b_int8_convrot.safetensors', 'type': 'moss_image', 'device': 'default'}},
        '32': {'class_type': 'VAELoader', 'inputs': {'vae_name': 'flux2-vae.safetensors'}},
        '29': {'class_type': 'CLIPTextEncode', 'inputs': {'clip': ['30', 0], 'text': prompt}},
        '36': {'class_type': 'CLIPTextEncode', 'inputs': {'clip': ['30', 0], 'text': neg}},
        '35': {'class_type': 'EmptyFlux2LatentImage', 'inputs': {'width': w, 'height': h, 'batch_size': 1}},
        '37': {'class_type': 'VAEDecode', 'inputs': {'samples': ['31', 0], 'vae': ['32', 0]}},
        # Pass 2: Krea 2 Turbo refine
        '269': {'class_type': 'UNETLoader', 'inputs': {'unet_name': 'krea2_turbo_int8_convrot.safetensors', 'weight_dtype': 'default'}},
        '270': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': 'qwen3vl_4b_fp8_scaled.safetensors', 'type': 'krea2', 'device': 'default'}},
        '271': {'class_type': 'VAELoader', 'inputs': {'vae_name': 'Qwen_image_vae.safetensors'}},
        '75': {'class_type': 'CLIPTextEncode', 'inputs': {'clip': ['270', 0], 'text': prompt}},
        '66': {'class_type': 'ConditioningZeroOut', 'inputs': {'conditioning': ['75', 0]}},
        '77': {'class_type': 'VAEEncode', 'inputs': {'pixels': ['37', 0], 'vae': ['271', 0]}},
        '275': {'class_type': 'LatentUpscaleBy', 'inputs': {'samples': ['77', 0], 'upscale_method': 'bicubic', 'scale_by': scale_by}},
        '277': {'class_type': 'VAEDecode', 'inputs': {'samples': ['276', 0], 'vae': ['271', 0]}},
        '9': {'class_type': 'SaveImage', 'inputs': {'images': ['277', 0], 'filename_prefix': 'HEX_MOSS_Krea2'}},
    }
    m1 = _chain_loras(graph, ['396', 0], moss_loras or [], start_id=800)
    graph['38'] = {'class_type': 'SkipLayerGuidanceDiTSimple', 'inputs': {
        'model': m1, 'double_layers': '', 'single_layers': '22', 'start_percent': 0.0, 'end_percent': 0.5,
    }}
    graph['31'] = {'class_type': 'KSampler', 'inputs': {
        'model': ['38', 0], 'positive': ['29', 0], 'negative': ['36', 0], 'latent_image': ['35', 0],
        'seed': seed, 'steps': moss_steps, 'cfg': 3.0, 'sampler_name': 'er_sde', 'scheduler': 'simple', 'denoise': 1.0,
    }}
    m2 = _chain_loras(graph, ['269', 0], krea_loras or [], start_id=820)
    if ref_image_name:
        m2 = _attach_krea2_style_transfer(
            graph, m2, ['271', 0], ['270', 0], ['275', 0],
            ref_image_name=ref_image_name, ref_strength=ref_strength, start_id=900,
        )
    graph['276'] = {'class_type': 'KSamplerAdvanced', 'inputs': {
        'model': m2, 'positive': ['75', 0], 'negative': ['66', 0], 'latent_image': ['275', 0],
        'add_noise': 'enable', 'noise_seed': seed + 77, 'steps': krea_steps, 'cfg': 1.0,
        'sampler_name': 'euler', 'scheduler': 'beta', 'start_at_step': start_at_step, 'end_at_step': 99,
        'return_with_leftover_noise': 'disable',
    }}
    return graph


def _build_rmbg_graph(image_name: str, model_name: str = 'RMBG-2.0') -> dict[str, Any]:
    return {
        '1': {'class_type': 'LoadImage', 'inputs': {'image': image_name}},
        '2': {'class_type': 'RMBG', 'inputs': {
            'image': ['1', 0], 'model': model_name,
            'sensitivity': 1.0, 'process_res': 1024, 'mask_blur': 0, 'mask_offset': 0,
            'invert_output': False, 'refine_foreground': False,
            'background': 'Alpha', 'background_color': '#222222',
        }},
        '3': {'class_type': 'SaveImage', 'inputs': {'images': ['2', 0], 'filename_prefix': 'HEX_FGMask'}},
    }


def _submit_and_download(graph: dict[str, Any], out_path: Path, timeout_sec: int = 420) -> dict[str, Any]:
    t0 = time.time()
    body = json.dumps({'prompt': graph}).encode('utf-8')
    req = urllib.request.Request(f'{COMFY_URL}/prompt', data=body, headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            pid = json.loads(r.read().decode('utf-8'))['prompt_id']
    except urllib.error.HTTPError as exc:
        return {'ok': False, 'reason': f'HTTP {exc.code}: {exc.read().decode("utf-8", errors="replace")[:300]}'}

    while time.time() - t0 < timeout_sec:
        with urllib.request.urlopen(f'{COMFY_URL}/history/{pid}', timeout=10) as r:
            hist = json.loads(r.read().decode('utf-8'))
        if pid in hist:
            entry = hist[pid]
            st = entry.get('status', {})
            if st.get('status_str') == 'error':
                return {'ok': False, 'reason': json.dumps(st, ensure_ascii=False)[:350]}
            for _, out in entry.get('outputs', {}).items():
                imgs = out.get('images') or []
                if imgs:
                    img0 = imgs[0]
                    qs = urllib.parse.urlencode({
                        'filename': img0['filename'],
                        'subfolder': img0.get('subfolder', ''),
                        'type': img0.get('type', 'output'),
                    })
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    with urllib.request.urlopen(f'{COMFY_URL}/view?{qs}', timeout=20) as ir:
                        out_path.write_bytes(ir.read())
                    return {'ok': True, 'path': str(out_path), 'elapsed_sec': round(time.time() - t0, 1)}
        time.sleep(2.0)
    return {'ok': False, 'reason': f'渲染等待超时（>{timeout_sec}s）'}


def generate_fg_mask(base_img: str | Path, out_mask: str | Path, model_name: str = 'RMBG-2.0') -> dict[str, Any]:
    """用本机 ComfyUI RMBG 节点抠出透明前景 PNG，供海报 P5 图字咬合使用；节点缺失时优雅跳过。"""
    if not has_comfy_node('RMBG'):
        return {'ok': False, 'skipped': True, 'reason': '本机 ComfyUI 未安装 RMBG 节点，跳过自动前景抠图'}
    uploaded = upload_image_to_comfy(base_img)
    graph = _build_rmbg_graph(uploaded, model_name=model_name)
    res = _submit_and_download(graph, Path(out_mask), timeout_sec=180)
    return {**res, 'node': 'RMBG', 'rmbg_model': model_name}


def run_single(
    model: str, prompt: str, neg: str, aspect: str, out_path: Path, seed: int, steps: int | None = None,
    *, lookdev: str = 'auto', ref_image: str = '', ref_strength: float = 0.75,
) -> dict[str, Any]:
    w, h = ASPECT_SIZES.get(aspect, (1024, 1360))
    eff_lookdev = choose_lookdev(prompt, lookdev)
    profiles = load_render_profiles()
    moss_loras = resolve_profile_loras(f'moss_{eff_lookdev}', profiles)
    krea_loras = resolve_profile_loras(f'krea2_{eff_lookdev}', profiles) or resolve_profile_loras('krea2_refine', profiles)

    ref_name = ''
    ref_note = 'none'
    if ref_image and Path(ref_image).is_file():
        if model in ('krea2', 'moss_krea2') and has_comfy_node('Krea2StyleTransfer'):
            ref_name = upload_image_to_comfy(ref_image)
            ref_note = f'Krea2StyleTransfer({ref_strength})'
        else:
            ref_note = 'skipped_node_or_model_unsupported'

    if model == 'qwen21':
        graph = _build_qwen21_graph(prompt, neg, w, h, seed, steps or 28)
    elif model == 'moss':
        graph = _build_moss_graph(prompt, neg, w, h, seed, steps or 25, loras=moss_loras)
    elif model == 'krea2':
        graph = _build_krea2_graph(
            prompt, w, h, seed, steps or 8, loras=krea_loras,
            ref_image_name=ref_name, ref_strength=ref_strength,
        )
    elif model == 'moss_krea2':
        graph = _build_moss_krea2_graph(
            prompt, neg, w, h, seed, moss_steps=steps or 35,
            moss_loras=moss_loras, krea_loras=krea_loras,
            ref_image_name=ref_name, ref_strength=ref_strength,
        )
    else:
        return {'ok': False, 'reason': f'未知本地模型：{model}'}

    res = _submit_and_download(graph, out_path)
    if not res.get('ok'):
        return {**res, 'model': model, 'lookdev': eff_lookdev}
    return {
        **res,
        'model': model,
        'lookdev': eff_lookdev,
        'width': w,
        'height': h,
        'moss_loras': [x['lora'] for x in moss_loras] if model in ('moss', 'moss_krea2') else [],
        'krea_loras': [x['lora'] for x in krea_loras] if model in ('krea2', 'moss_krea2') else [],
        'ref_transfer': ref_note,
    }


def apply_html_typeset(base_img: str, html_file: str, out_img: str, *, fg_mask: str = '') -> dict[str, Any]:
    cmd = [sys.executable, str(TYPESET_SCRIPT), '--base', base_img, '--html-file', html_file, '--out', out_img]
    if fg_mask and os.path.isfile(fg_mask):
        cmd += ['--fg-mask', fg_mask]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=40)
    if proc.returncode == 0:
        try:
            return json.loads(proc.stdout.strip().splitlines()[-1])
        except Exception:
            return {'ok': Path(out_img).is_file(), 'path': out_img}
    return {'ok': False, 'reason': proc.stderr.strip()[:240] or proc.stdout.strip()[:240]}


def main() -> int:
    ap = argparse.ArgumentParser(description='HEX 本机可选 ComfyUI 渲染与显存管家')
    sub = ap.add_subparsers(dest='cmd', required=True)

    sub.add_parser('status', help='检查本机 ComfyUI 在线状态与可选扩展节点')
    sub.add_parser('free-vram', help='卸载 ComfyUI 已加载模型并释放显存（保留服务进程）')
    sub.add_parser('shutdown', help='卸载模型并彻底关闭本机 ComfyUI 进程释放全部显存')

    fp = sub.add_parser('fg-mask', help='用本机 RMBG 节点为海报底图生成透明前景遮罩 PNG')
    fp.add_argument('--image', required=True)
    fp.add_argument('--out', required=True)
    fp.add_argument('--rmbg-model', default='RMBG-2.0')

    gp = sub.add_parser('generate', help='按需拉起 ComfyUI 生成单稿或 A/B 双稿')
    gp.add_argument('--model', default='ab', choices=['auto', 'moss_krea2', 'krea2', 'moss', 'qwen21', 'ab', 'ab_qwen'])
    gp.add_argument('--lookdev', default='auto', choices=['auto', 'clean', 'film', 'eastern'],
                    help='按 3 轴画质动态路由 LoRA：clean 零强制胶片滤镜 / film 胶片剧照 / eastern 东方意境')
    gp.add_argument('--prompt', required=True, help='画面提示词（英文或中文）')
    gp.add_argument('--prompt-b', default='', help='ab 模式下可选给 B 稿单独指定不同取向提示词')
    gp.add_argument('--neg', default=DEFAULT_NEG)
    gp.add_argument('--aspect', default='3:4', choices=list(ASPECT_SIZES.keys()))
    gp.add_argument('--out-dir', required=True)
    gp.add_argument('--seed', type=int, default=20261124)
    gp.add_argument('--ref-image', default='', help='可选：像素级风格参考图路径（自动调用 Krea2StyleTransfer）')
    gp.add_argument('--ref-strength', type=float, default=0.75, help='参考图风格迁移强度（0.0–2.0，默认 0.75）')
    gp.add_argument('--html-a', default='', help='可选：叠加在 A 稿上的自由定制 HTML/CSS/SVG 文件')
    gp.add_argument('--html-b', default='', help='可选：叠加在 B 稿上的自由定制 HTML/CSS/SVG 文件')
    gp.add_argument('--auto-fg-mask', action='store_true', help='排版前自动调用 RMBG 抠前景遮罩用于图字咬合')
    gp.add_argument('--free-after', action='store_true', help='生成完毕后立刻卸载模型释放显存')

    args = ap.parse_args()
    if args.cmd == 'status':
        online = is_comfy_online()
        print(json.dumps({
            'ok': True, 'online': online, 'url': COMFY_URL,
            'profiles_loaded': sorted(load_render_profiles().keys()),
            'capabilities': {
                'krea2_style_transfer': has_comfy_node('Krea2StyleTransfer') if online else None,
                'rmbg': has_comfy_node('RMBG') if online else None,
            },
        }, ensure_ascii=False))
        return 0
    if args.cmd == 'free-vram':
        res = free_vram()
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res.get('ok') else 1
    if args.cmd == 'shutdown':
        res = shutdown_comfy()
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res.get('ok') else 1

    boot = ensure_comfy_online()
    if not boot.get('ok'):
        print(json.dumps(boot, ensure_ascii=False))
        return 1

    if args.cmd == 'fg-mask':
        res = generate_fg_mask(args.image, args.out, model_name=args.rmbg_model)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get('ok') else 1

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    mode = args.model
    if mode == 'auto':
        mode = choose_auto_model(args.prompt)

    def _maybe_typeset(rec: dict[str, Any], html_file: str, tag: str) -> None:
        if not (rec.get('ok') and html_file):
            return
        fg_path = ''
        if args.auto_fg_mask:
            mres = generate_fg_mask(rec['path'], out_dir / f'{tag}_fg_mask.png')
            if mres.get('ok'):
                fg_path = mres['path']
                rec['fg_mask_path'] = fg_path
        tres = apply_html_typeset(rec['path'], html_file, str(out_dir / f'{tag}_final.png'), fg_mask=fg_path)
        if tres.get('ok'):
            rec['final_path'] = tres['path']

    results: list[dict[str, Any]] = []
    if mode in ('ab', 'ab_qwen'):
        m_a, m_b = ('moss_krea2', 'krea2') if mode == 'ab' else ('qwen21', 'moss')
        cap_a = '候选 A（MOSS + Krea 2 二采 · 按 LookDev 动态定调）' if mode == 'ab' else '候选 A（Qwen 2.1 · 克制丝绒暗部与棚拍质感）'
        cap_b = '候选 B（Krea 2 直出 · 自然摄影微反差）' if mode == 'ab' else '候选 B（MOSS · 戏剧光束与锐利对比张力）'

        ra = run_single(
            m_a, args.prompt, args.neg, args.aspect, out_dir / f'cand_A_{m_a}_raw.png', args.seed,
            lookdev=args.lookdev, ref_image=args.ref_image, ref_strength=args.ref_strength,
        )
        _maybe_typeset(ra, args.html_a, f'cand_A_{m_a}')
        results.append(ra)

        pb = args.prompt_b.strip() or args.prompt
        rb = run_single(
            m_b, pb, args.neg, args.aspect, out_dir / f'cand_B_{m_b}_raw.png', args.seed + 1,
            lookdev=args.lookdev, ref_image=args.ref_image, ref_strength=args.ref_strength,
        )
        _maybe_typeset(rb, args.html_b, f'cand_B_{m_b}')
        results.append(rb)
    else:
        cap_a = cap_b = ''
        r1 = run_single(
            mode, args.prompt, args.neg, args.aspect, out_dir / f'cand_{mode}_raw.png', args.seed,
            lookdev=args.lookdev, ref_image=args.ref_image, ref_strength=args.ref_strength,
        )
        _maybe_typeset(r1, args.html_a, f'cand_{mode}')
        results.append(r1)

    board_path = None
    ok_items = [r for r in results if r.get('ok')]
    if len(ok_items) >= 2:
        b_file = out_dir / 'express_AB_board.jpg'
        visual.build_reference_board([
            {'label': 'A', 'caption': cap_a or ok_items[0]['model'], 'path': ok_items[0].get('final_path') or ok_items[0]['path']},
            {'label': 'B', 'caption': cap_b or ok_items[1]['model'], 'path': ok_items[1].get('final_path') or ok_items[1]['path']},
        ], str(b_file))
        board_path = str(b_file)

    vram_state = free_vram() if args.free_after else None
    summary = {
        'ok': all(r.get('ok') for r in results),
        'boot': boot,
        'results': results,
        'ab_board': board_path,
        'vram_freed': vram_state,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
