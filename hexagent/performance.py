"""Opt-in, in-memory phase timings. Records contain no user text or paths.

Only code inside capture() is measured. Callers decide whether to save records.
Nested spans overlap, so their durations must not be added together.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter_ns


_records: ContextVar[list[dict] | None] = ContextVar('hex_performance', default=None)
_SPANS = frozenset({'aesthetic.identify', 'gate.prepare', 'gate.normalize',
                    'gate.resize', 'gate.compose', 'gate.write', 'gate.tally'})


@contextmanager
def capture(enabled: bool = True):
    """Collect timings for this context only, restoring the previous collector."""
    records = []
    previous = _records.set(records if enabled else None)
    try:
        yield records
    finally:
        _records.reset(previous)


@contextmanager
def span(name: str):
    records = _records.get()
    if records is None:
        yield
        return
    if name not in _SPANS:
        raise ValueError('Unsupported performance span')
    started = perf_counter_ns()
    succeeded = False
    try:
        yield
        succeeded = True
    finally:
        records.append({'span': name, 'elapsed_ms': (perf_counter_ns() - started) / 1e6,
                        'ok': succeeded})
