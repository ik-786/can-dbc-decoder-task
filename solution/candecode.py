"""candecode: decode a candump trace with a DBC file.

    python candecode.py network.dbc trace.log > decoded.jsonl

Implements /app/docs/SPEC.md. Standard library only.
"""

from __future__ import annotations

import json
import math
import re
import struct
import sys


# --------------------------------------------------------------------------- DBC parsing


def tokenize(text: str):
    """Split DBC text into tokens. Quoted strings stay whole (they may span lines and contain
    keywords); everything else splits on whitespace and on the punctuation DBC uses."""
    tokens = []
    i, n = 0, len(text)
    punct = set(":;|@(),[]")
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
        elif c == '"':
            j = i + 1
            buf = []
            while j < n and text[j] != '"':
                if text[j] == "\\" and j + 1 < n:
                    buf.append(text[j + 1])
                    j += 2
                    continue
                buf.append(text[j])
                j += 1
            tokens.append(("str", "".join(buf)))
            i = j + 1
        elif c in punct:
            tokens.append(("p", c))
            i += 1
        else:
            j = i
            while j < n and not text[j].isspace() and text[j] not in punct and text[j] != '"':
                j += 1
            tokens.append(("w", text[i:j]))
            i = j
    return tokens


KEYWORDS = {"VERSION", "NS_", "BS_", "BU_", "BO_", "SG_", "CM_", "BA_DEF_", "BA_", "VAL_", "BA_DEF_DEF_",
            "SIG_VALTYPE_", "VAL_TABLE_", "EV_", "BO_TX_BU_", "SG_MUL_VAL_", "BA_DEF_REL_", "BA_REL_",
            "BA_DEF_DEF_REL_", "SIG_GROUP_", "SIGTYPE_REF_", "ENVVAR_DATA_", "SGTYPE_", "NS_DESC_"}


class Signal:
    def __init__(self, name, start, length, little, signed, factor, offset, mux_value, is_mux):
        self.name, self.start, self.length = name, start, length
        self.little, self.signed = little, signed
        self.factor, self.offset = factor, offset
        self.mux_value, self.is_mux = mux_value, is_mux
        self.valtype = 0
        self.choices: dict[int, str] = {}
        if little:
            self.bits = list(range(start, start + length))
        else:
            self.bits, b = [], start
            for _ in range(length):
                self.bits.append(b)
                b = b + 15 if b % 8 == 0 else b - 1
        self.last_byte = max(self.bits) // 8


class Message:
    def __init__(self, dbc_id, name, length):
        self.extended = bool(dbc_id & 0x80000000)
        self.frame_id = dbc_id & 0x1FFFFFFF
        self.name, self.length = name, length
        self.signals: list[Signal] = []


def number(tok: str) -> float:
    return float(tok)


def parse_dbc(text: str):
    toks = tokenize(text)
    messages, by_dbc_id = [], {}
    db_attrs = {}
    i = 0
    n = len(toks)
    current = None

    def at_statement(k):
        return toks[k][0] == "w" and toks[k][1] in KEYWORDS

    while i < n:
        kind, val = toks[i]
        if kind != "w":
            i += 1
            continue
        if val == "BO_" and i + 4 < n and toks[i + 2][0] == "w" and toks[i + 3] == ("p", ":"):
            dbc_id = int(toks[i + 1][1])
            msg = Message(dbc_id, toks[i + 2][1], int(toks[i + 4][1]))
            messages.append(msg)
            by_dbc_id[dbc_id] = msg
            current = msg
            i += 5
            continue
        if val == "SG_" and current is not None:
            j = i + 1
            name = toks[j][1]
            j += 1
            mux_value, is_mux = None, False
            if toks[j][0] == "w":
                ind = toks[j][1]
                if ind == "M":
                    is_mux = True
                elif re.fullmatch(r"m\d+M?", ind):
                    mux_value = int(re.match(r"m(\d+)", ind).group(1))
                    is_mux = ind.endswith("M")
                j += 1
            assert toks[j] == ("p", ":")
            start = int(toks[j + 1][1])
            assert toks[j + 2] == ("p", "|")
            # "<length>@<order><sign>" arrives as word "<length>", "@", word "<order><sign>"
            length = int(toks[j + 3][1])
            assert toks[j + 4] == ("p", "@")
            os_ = toks[j + 5][1]
            little = os_[0] == "1"
            signed = os_[1] == "-"
            assert toks[j + 6] == ("p", "(")
            factor = number(toks[j + 7][1])
            offset = number(toks[j + 9][1])
            current.signals.append(Signal(name, start, length, little, signed, factor, offset, mux_value, is_mux))
            # skip the rest of the definition: [min|max] "unit" receivers
            j += 11
            while j < n and not at_statement(j):
                j += 1
            i = j
            continue
        if val == "BA_" and i + 2 < n and toks[i + 1][0] == "str" and toks[i + 2][0] in ("str", "w") \
                and not (toks[i + 2][0] == "w" and toks[i + 2][1] in ("BO_", "SG_", "BU_", "EV_")):
            db_attrs[toks[i + 1][1]] = toks[i + 2][1]
            i += 3
            continue
        if val == "VAL_" and i + 2 < n and toks[i + 1][0] == "w" and toks[i + 1][1].lstrip("-").isdigit():
            dbc_id = int(toks[i + 1][1])
            sig_name = toks[i + 2][1]
            j = i + 3
            choices = {}
            while j + 1 < n and toks[j] != ("p", ";"):
                choices[int(float(toks[j][1]))] = toks[j + 1][1]
                j += 2
            msg = by_dbc_id.get(dbc_id)
            if msg:
                for s in msg.signals:
                    if s.name == sig_name:
                        s.choices = choices
            i = j + 1
            continue
        if val == "SIG_VALTYPE_" and i + 4 < n and toks[i + 1][1].isdigit():
            dbc_id = int(toks[i + 1][1])
            sig_name = toks[i + 2][1]
            vt = int(toks[i + 4][1])
            msg = by_dbc_id.get(dbc_id)
            if msg:
                for s in msg.signals:
                    if s.name == sig_name:
                        s.valtype = vt
            i += 5
            continue
        if val in KEYWORDS and val not in ("BO_", "SG_"):
            current = None if val not in ("SG_",) else current
        i += 1
    return messages, db_attrs.get("ProtocolType") == "J1939"


# --------------------------------------------------------------------------- decoding


def raw_value(sig: Signal, data: bytes) -> int:
    v = 0
    if sig.little:
        for k, b in enumerate(sig.bits):
            v |= ((data[b // 8] >> (b % 8)) & 1) << k
    else:
        for b in sig.bits:  # MSB first
            v = (v << 1) | ((data[b // 8] >> (b % 8)) & 1)
    return v


def physical(sig: Signal, data: bytes):
    raw = raw_value(sig, data)
    if sig.valtype == 1:
        x = struct.unpack("<f", raw.to_bytes(4, "little"))[0]
    elif sig.valtype == 2:
        x = struct.unpack("<d", raw.to_bytes(8, "little"))[0]
    else:
        if sig.signed and raw & (1 << (sig.length - 1)):
            raw -= 1 << sig.length
        if raw in sig.choices:
            return sig.choices[raw]
        if sig.factor == int(sig.factor) and sig.offset == int(sig.offset):
            return raw * int(sig.factor) + int(sig.offset)
        return raw * sig.factor + sig.offset
    x = x * sig.factor + sig.offset
    if math.isnan(x):
        return "NaN"
    if math.isinf(x):
        return "Infinity" if x > 0 else "-Infinity"
    return x


def decode(msg: Message, data: bytes) -> dict:
    nbytes = len(data)
    out = {}
    mux_sig = next((s for s in msg.signals if s.is_mux), None)
    mux_val = None
    if mux_sig is not None and mux_sig.last_byte < nbytes:
        mux_val = raw_value(mux_sig, data)
    for s in msg.signals:
        if s.last_byte >= nbytes:
            continue
        if s.mux_value is not None and s.mux_value != mux_val:
            continue
        out[s.name] = physical(s, data)
    return out


def pgn_of(cid: int) -> int:
    pgn = (cid >> 8) & 0x3FFFF
    if ((pgn >> 8) & 0xFF) < 240:
        pgn &= 0x3FF00
    return pgn


FRAME = re.compile(r"^\(([0-9.]+)\)\s+(\S+)\s+([0-9A-Fa-f]+)(##?)(.*)$")


def main() -> int:
    with open(sys.argv[1], "rb") as f:
        dbc = f.read().decode("latin-1")
    messages, j1939 = parse_dbc(dbc)
    exact = {}
    for m in messages:
        exact.setdefault((m.frame_id, m.extended), m)
    out = sys.stdout
    with open(sys.argv[2]) as f:
        for line in f:
            mt = FRAME.match(line.strip())
            if not mt:
                continue
            ts, bus, ids, sep, payload = mt.groups()
            if len(ids) not in (3, 8):
                continue
            if sep == "##":
                payload = payload[1:]
            if payload.startswith(("R", "r")):
                continue
            try:
                data = bytes.fromhex(payload)
            except ValueError:
                continue
            cid = int(ids, 16)
            ext = len(ids) == 8
            if ext and cid & 0x20000000:
                continue
            msg = exact.get((cid, ext))
            if msg is None and j1939 and ext:
                msg = next((m for m in messages if m.extended and pgn_of(m.frame_id) == pgn_of(cid)), None)
            if msg is None:
                continue
            rec = {"t": float(ts), "bus": bus, "id": ids, "message": msg.name, "signals": decode(msg, data)}
            out.write(json.dumps(rec, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
