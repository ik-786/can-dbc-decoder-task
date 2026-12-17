"""Compares a decoded JSONL stream with the expected one."""

import json
import math

REL, ABS = 1e-9, 1e-12


def same_value(a, b) -> bool:
    if isinstance(a, str) or isinstance(b, str):
        return a == b
    if isinstance(a, bool) or isinstance(b, bool) or not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
        return False
    return math.isclose(float(a), float(b), rel_tol=REL, abs_tol=ABS)


def compare(expected: str, got: str):
    """Returns None if equal, else a message about the first difference."""
    want = [json.loads(x) for x in expected.splitlines() if x.strip()]
    try:
        have = [json.loads(x) for x in got.splitlines() if x.strip()]
    except json.JSONDecodeError as e:
        return f"output is not JSON lines: {e}"
    for k, (w, h) in enumerate(zip(want, have)):
        for key in ("bus", "id", "message"):
            if w[key] != h.get(key):
                return f"record {k + 1}: {key} {h.get(key)!r}, expected {w[key]!r} (frame t={w['t']})"
        if not same_value(w["t"], h.get("t")):
            return f"record {k + 1}: t {h.get('t')!r}, expected {w['t']!r}"
        ws, hs = w["signals"], h.get("signals", {})
        if set(ws) != set(hs):
            missing, extra = sorted(set(ws) - set(hs)), sorted(set(hs) - set(ws))
            return f"record {k + 1} ({w['message']}, t={w['t']}): missing signals {missing}, unexpected {extra}"
        for name in ws:
            if not same_value(ws[name], hs[name]):
                return f"record {k + 1} ({w['message']}, t={w['t']}): {name} = {hs[name]!r}, expected {ws[name]!r}"
    if len(want) != len(have):
        return f"{len(have)} decoded frames, expected {len(want)}"
    return None
