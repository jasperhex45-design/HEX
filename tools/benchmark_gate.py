"""No-cost gate microbench using procedural images and isolated synthetic sessions.

Run with an unused --workdir. --capture enables in-memory phase timings when the
selected source supports them. No model, network, or running host is involved.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import sys
import time


def measure(name, operation, repetitions, capture):
    operation()
    samples, spans = [], []
    for _ in range(repetitions):
        started = time.perf_counter_ns()
        if capture:
            with capture() as records:
                operation()
            spans.append(records)
        else:
            operation()
        samples.append((time.perf_counter_ns() - started) / 1e6)
    return {'name': name, 'unit': 'ms', 'samples': samples,
            'median': statistics.median(samples), 'min': min(samples),
            'max': max(samples), 'spans': spans}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--source-sha', required=True)
    parser.add_argument('--source-label', default='working-copy')
    parser.add_argument('--workdir', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--capture', action='store_true')
    parser.add_argument('--repetitions', type=int, default=7)
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error('--repetitions must be positive')
    workdir = args.workdir.resolve()
    workdir.mkdir(parents=True, exist_ok=False)
    for name in ('temp', 'hex-home', 'user-home', 'codex-home'):
        (workdir / name).mkdir()
    os.environ.update(HEX_HOME=str(workdir / 'hex-home'), TEMP=str(workdir / 'temp'),
                      TMP=str(workdir / 'temp'), HOME=str(workdir / 'user-home'),
                      USERPROFILE=str(workdir / 'user-home'), CODEX_HOME=str(workdir / 'codex-home'),
                      HEX_NO_GEN='1', HEX_BACKENDS_SCAN='0', HEX_AESTHETIC='1',
                      HEX_HARNESS='1', PYTHONDONTWRITEBYTECODE='1')
    for name in ('HEX_ALLOW_GEN', 'HEX_TRANSCRIPT', 'HEX_LOOP', 'HEX_STRICT'):
        os.environ.pop(name, None)
    sys.path.insert(0, str(args.source.resolve()))
    from PIL import Image, ImageDraw, __version__ as pillow_version
    from hexagent import aesthetic, engine, gate, mcp_server, store
    capture = None
    if args.capture:
        from hexagent.performance import capture

    result = {'synthetic': True, 'baseline_sha': args.source_sha,
              'source_label': args.source_label,
              'capture_enabled': args.capture, 'generation_calls': 0,
              'environment': {'python': platform.python_version(), 'pillow': pillow_version,
                              'platform': platform.platform(), 'warmup': 1,
                              'repetitions': args.repetitions},
              'source_file_sha256': {
                  name: hashlib.sha256((args.source / 'hexagent' / name).read_bytes()).hexdigest()
                  for name in ('engine.py', 'harness.py', 'aesthetic.py', 'gate.py')},
              'measurements': [],
              'limits': ['Single Windows host with uncontrolled desktop load.',
                         'Procedural 1024x1536 images and synthetic session/receipt/votes.',
                         'Warm OS cache, in-process calls. No model, UI, or stdio latency.',
                         'Nested phase durations overlap and must not be added.',
                         'Instrumentation comparison only. No cache optimization.']}

    def record(name, operation):
        row = measure(name, operation, args.repetitions, capture)
        result['measurements'].append(row)
        print(json.dumps({'name': name, 'median_ms': row['median']}, ensure_ascii=False), flush=True)

    started = engine.start('合成审计海报，仅供无费用性能测量', caps=['see'], host='audit-synthetic')
    sid = started['session']
    baseline = store.load_session(sid)
    record('engine_status_no_image', lambda: engine.status(sid))
    for count in (20, 200, 2000):
        history = copy.deepcopy(baseline)
        history['messages'] = [{'role': 'user' if i % 2 == 0 else 'hex', 'seq': i + 1,
                                'text': '合成历史消息，只用于测量JSON开销。' * 5,
                                'kind': 'synthetic', 'at': '2026-11-17T00:00:00+08:00'}
                               for i in range(count)]
        store.save_session(history)
        record(f'engine_status_{count}_messages_no_image', lambda: engine.status(sid))
    store.save_session(baseline)

    assets = workdir / 'assets'
    assets.mkdir()
    for index in range(4):
        image = Image.new('RGB', (1024, 1536), (20 + index * 30, 40 + index * 10, 90))
        draw = ImageDraw.Draw(image)
        for j in range(48):
            x, y = (j * 139 + index * 27) % 1024, (j * 211 + index * 51) % 1536
            draw.rectangle((x, y, min(x + 127, 1023), min(y + 163, 1535)),
                           fill=((j * 23) % 255, (j * 47) % 255, (j * 83) % 255))
        image.save(assets / f'synthetic-{index}.png')
    candidate = str(assets / 'synthetic-0.png')
    benches = [str(assets / f'synthetic-{i}.png') for i in (1, 2, 3)]
    approved = store.home() / 'approved' / '海报'
    approved.mkdir(parents=True)
    (approved / 'synthetic-approved.png').write_bytes(Path(benches[2]).read_bytes())
    state = copy.deepcopy(baseline)
    state['generation'] = {'hash': 'synthetic-ticket', 'preview': True,
                           'draft_index': -1, 'draft_id': 'synthetic-draft'}
    state['receipts'] = [{'id': 'synthetic-receipt', 'ticket_hash': 'synthetic-ticket',
                          'status': 'completed', 'seq': len(state['messages']),
                          'artifacts': [{'path': candidate, 'label': 'synthetic candidate'}]}]
    state['vision'] = {'carrier': '场景', 'feeling': '合成审计', 'lock': []}
    store.save_session(state)
    order = engine.status(sid)['order']
    assert order['step'] == 'inspect' and order['gate']['status'] == 'ready'

    original_prepare, original_pair = gate.prepare, gate.pair
    counts = {'prepare': 0, 'pair': 0}

    def counted_prepare(*positional, **keywords):
        counts['prepare'] += 1
        return original_prepare(*positional, **keywords)

    def counted_pair(*positional, **keywords):
        counts['pair'] += 1
        return original_pair(*positional, **keywords)

    gate.prepare, gate.pair = counted_prepare, counted_pair
    try:
        for _ in range(2):
            engine.status(sid)
    finally:
        gate.prepare, gate.pair = original_prepare, original_pair
    result['repeat_status'] = {'calls': 2, **counts, 'input_content_unchanged': True}
    record('engine_status_same_image_1_benchmark', lambda: engine.status(sid))
    record('gate_prepare_3_benchmarks',
           lambda: gate.prepare(candidate, benches, str(workdir / 'max-pairs'), tag='synthetic-'))
    gate_order = aesthetic.gate_order(state)
    picks = {pair['id']: [pair['cand_side']] * gate.VOTES for pair in gate_order['_pairs']}
    record('check_gate_same_image_1_benchmark', lambda: aesthetic.check_gate(picks, state))
    record('mcp_serialize_status_with_image', lambda: json.dumps(mcp_server.handle({
        'jsonrpc': '2.0', 'id': 100, 'method': 'tools/call',
        'params': {'name': 'hex_status', 'arguments': {'session': sid}}}), ensure_ascii=False))
    result['prepared_pair_sha256'] = {
        pair['id']: hashlib.sha256(Path(pair['image']).read_bytes()).hexdigest()
        for pair in aesthetic.gate_order(state)['pairs']}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
