"""Opt-in timings must preserve image bytes, exceptions and privacy boundaries."""
import hashlib
import json
from pathlib import Path

from PIL import Image
import pytest

from hexagent import gate, performance


def images(tmp_path):
    candidate, benchmark = tmp_path / 'private-candidate.png', tmp_path / 'private-benchmark.png'
    Image.new('RGB', (64, 96), 'red').save(candidate)
    Image.new('RGB', (64, 96), 'blue').save(benchmark)
    return str(candidate), str(benchmark)


def test_capture_is_opt_in_and_cannot_change_rendered_bytes(tmp_path, capsys):
    candidate, benchmark = images(tmp_path)
    with performance.capture(enabled=False) as disabled:
        ordinary = gate.prepare(candidate, [benchmark], str(tmp_path / 'ordinary'), tag='fixed-')
    with performance.capture() as captured:
        measured = gate.prepare(candidate, [benchmark], str(tmp_path / 'measured'), tag='fixed-')
    assert disabled == []
    assert [p['id'] for p in ordinary] == [p['id'] for p in measured]
    for left, right in zip(ordinary, measured):
        assert hashlib.sha256(Path(left['image']).read_bytes()).digest() == hashlib.sha256(Path(right['image']).read_bytes()).digest()
    assert captured and all(set(r) == {'span', 'elapsed_ms', 'ok'} for r in captured)
    assert all(r['ok'] and r['elapsed_ms'] >= 0 for r in captured)
    names = {r['span'] for r in captured}
    assert {'gate.prepare', 'gate.normalize', 'gate.resize', 'gate.compose', 'gate.write'} <= names
    assert 'private-' not in json.dumps(captured) and str(tmp_path) not in json.dumps(captured)
    assert capsys.readouterr() == ('', '')


def test_capture_preserves_failure_and_restores_disabled_context(tmp_path):
    candidate, benchmark = images(tmp_path)
    private_missing = str(tmp_path / 'private-secret-missing.png')
    with performance.capture() as captured:
        with pytest.raises(FileNotFoundError):
            gate.prepare(private_missing, [benchmark], str(tmp_path / 'missing'))
    snapshot = list(captured)
    assert any(r['ok'] is False for r in captured)
    assert 'private-' not in json.dumps(captured)
    gate.prepare(candidate, [benchmark], str(tmp_path / 'after-error'))
    assert captured == snapshot


def test_nested_capture_has_its_own_records_and_restores_parent():
    with performance.capture() as outer:
        with performance.span('gate.prepare'):
            with performance.capture() as inner:
                with performance.span('gate.write'):
                    pass
        with performance.capture(enabled=False) as disabled:
            with performance.span('gate.write'):
                pass
    assert [r['span'] for r in outer] == ['gate.prepare']
    assert [r['span'] for r in inner] == ['gate.write']
    assert disabled == []


def test_capture_rejects_private_or_unrecognized_labels():
    with performance.capture() as captured:
        with pytest.raises(ValueError, match='Unsupported performance span'):
            with performance.span('private-path-or-user-text'):
                pass
    assert captured == []
