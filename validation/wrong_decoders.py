"""Plausible but wrong decoders, each one edit away from the reference solution.

Each is what a careful implementation that misses one rule of the DBC format or
of the specification produces. scripts/run_local.py builds every variant from
solution/candecode.py and requires it to score 0.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class WrongDecoder:
    name: str
    fixed: str
    broken: str
    what: str


WRONG_DECODERS = [
    WrongDecoder("motorola_start_is_lsb",
                 """            self.bits, b = [], start
            for _ in range(length):
                self.bits.append(b)
                b = b + 15 if b % 8 == 0 else b - 1""",
                 """            lsb_first, b = [], start
            for _ in range(length):
                lsb_first.append(b)
                b = b - 15 if b % 8 == 7 else b + 1
            self.bits = lsb_first[::-1]""",
                 "reads the start bit of a big-endian signal as its least significant bit"),
    WrongDecoder("motorola_linear_bits",
                 "                b = b + 15 if b % 8 == 0 else b - 1",
                 "                b = b - 1",
                 "walks big-endian bits downwards in a straight line instead of the DBC sawtooth"),
    WrongDecoder("no_sign_extension",
                 "        if sig.signed and raw & (1 << (sig.length - 1)):",
                 "        if False:",
                 "ignores the sign of signed signals"),
    WrongDecoder("floats_as_integers",
                 "        if msg:\n                for s in msg.signals:\n                    if s.name == sig_name:\n                        s.valtype = vt",
                 "        if False:\n                pass",
                 "ignores SIG_VALTYPE_ and decodes float signals as integers"),
    WrongDecoder("line_based_parser",
                 "    toks = tokenize(text)\n",
                 "    toks = [t for line in text.splitlines() for t in tokenize(line.replace('\"', ' '))]\n",
                 "parses line by line, so keywords inside multi-line comments become definitions"),
    WrongDecoder("no_j1939_pgn_match",
                 "            if msg is None and j1939 and ext:",
                 "            if False:",
                 "matches J1939 frames only on the full 29-bit identifier"),
    WrongDecoder("pgn_keeps_destination",
                 "    if ((pgn >> 8) & 0xFF) < 240:\n        pgn &= 0x3FF00\n",
                 "",
                 "keeps the destination address in the PGN of PDU1 frames"),
    WrongDecoder("ignores_frame_format",
                 "        exact.setdefault((m.frame_id, m.extended), m)",
                 "        exact.setdefault((m.frame_id, True), m)\n        exact.setdefault((m.frame_id, False), m)",
                 "treats a standard and an extended frame with the same number as the same message"),
    WrongDecoder("pads_short_frames",
                 "    nbytes = len(data)\n",
                 "    data = data + bytes(max(0, msg.length - len(data)))\n    nbytes = len(data)\n",
                 "pads short frames with zeros and decodes every signal"),
    WrongDecoder("ignores_multiplexing",
                 "        if s.mux_value is not None and s.mux_value != mux_val:\n            continue\n",
                 "",
                 "decodes every multiplexed signal whatever the multiplexer says"),
    WrongDecoder("ignores_value_tables",
                 "        if raw in sig.choices:\n            return sig.choices[raw]\n",
                 "",
                 "outputs raw numbers where VAL_ defines a name"),
]


def apply(source: str, decoders) -> str:
    for d in decoders:
        n = source.count(d.fixed)
        if n != 1:
            raise ValueError(f"{d.name}: expected exactly one match, found {n}")
        source = source.replace(d.fixed, d.broken)
    return source
