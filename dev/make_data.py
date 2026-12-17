"""Builds the DBC files, the CAN traces and the expected decodes.

    python dev/make_data.py            # needs cantools (pip install cantools)
    python dev/make_data.py --check    # rebuild in memory, fail if a committed file differs

The DBC files are written as text by this script, including the untidy parts
of real DBC files (multi-line comments that contain keywords, CRLF line
endings, attribute definitions, value tables, odd spacing). The expected
output for every trace is produced by cantools, an independent, widely used
DBC implementation, not by the reference solution; the reference solution has
to agree with it (scripts/run_local.py checks that).
"""

from __future__ import annotations

import json
import random
import struct
import sys
from pathlib import Path

import cantools

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "environment" / "app" / "examples"
HIDDEN = ROOT / "tests" / "data"


# --------------------------------------------------------------------------- bit layout


def motorola_bits(start: int, length: int) -> list[int]:
    """Absolute bit indices (byte*8 + bit) of a big-endian signal whose MSB is at `start`."""
    bits, b = [], start
    for _ in range(length):
        bits.append(b)
        b = b + 15 if b % 8 == 0 else b - 1
    return bits


def intel_bits(start: int, length: int) -> list[int]:
    return list(range(start, start + length))


def place(rng, used: set, nbytes: int, length: int, order: str):
    """Pick a start bit for a signal so that it fits and overlaps nothing in `used`."""
    for _ in range(400):
        if order == "intel":
            start = rng.randrange(0, nbytes * 8 - length + 1)
            bits = intel_bits(start, length)
        else:
            start = rng.randrange(0, nbytes * 8)
            bits = motorola_bits(start, length)
        if max(bits) >= nbytes * 8 or min(bits) < 0 or used & set(bits):
            continue
        return start, set(bits)
    return None


# --------------------------------------------------------------------------- DBC writing


class Sig:
    def __init__(self, name, start, length, order, signed, factor, offset, unit, mux=None,
                 is_mux=False, valtype=0, choices=None):
        self.name, self.start, self.length, self.order = name, start, length, order
        self.signed, self.factor, self.offset, self.unit = signed, factor, offset, unit
        self.mux, self.is_mux, self.valtype, self.choices = mux, is_mux, valtype, choices

    def line(self, rng) -> str:
        m = " M" if self.is_mux else (f" m{self.mux}" if self.mux is not None else "")
        o = "1" if self.order == "intel" else "0"
        sg = "-" if self.signed else "+"
        sp = rng.choice([" ", " ", "  "])
        return (f' SG_ {self.name}{m} :{sp}{self.start}|{self.length}@{o}{sg} ({self.factor:g},{self.offset:g}) '
                f'[0|0] "{self.unit}" Vector__XXX')


def make_message(rng, name, frame_id, extended, nbytes, nsig, mux_ids=None, floats=True):
    used: set = set()
    sigs = []
    k = 0
    if mux_ids:
        order = rng.choice(["intel", "motorola"])
        pos = place(rng, used, nbytes, 4, order)
        start, bits = pos
        used |= bits
        sigs.append(Sig(f"{name}_Mux", start, 4, order, False, 1, 0, "", is_mux=True))
    attempts = 0
    while len([s for s in sigs if not s.is_mux]) < nsig and attempts < 300:
        attempts += 1
        k += 1
        order = rng.choice(["intel", "motorola", "motorola"])
        valtype = 0
        if floats and rng.random() < 0.12:
            valtype = rng.choice([1, 2])
            length = 32 if valtype == 1 else 64
            if length > nbytes * 8:
                continue
        else:
            length = rng.choice([1, 2, 3, 4, 7, 8, 10, 12, 13, 16, 17, 20, 24, 31, 32, 40])
            if length > nbytes * 8:
                continue
        mux = rng.choice(mux_ids) if mux_ids and rng.random() < 0.6 else None
        u = set(used) if mux is None else {b for b in used if b in used_nonmux(sigs)}
        if mux is not None:
            u = set(used_nonmux(sigs)) | {b for s in sigs if s.mux == mux for b in s_bits(s)}
        pos = place(rng, u, nbytes, length, order)
        if pos is None:
            continue
        start, bits = pos
        if mux is None:
            # a non-multiplexed signal may not overlap any multiplexed one either
            if any(set(bits) & set(s_bits(s)) for s in sigs):
                continue
        used |= bits
        signed = valtype == 0 and length > 1 and rng.random() < 0.45
        factor, offset = rng.choice([(1, 0), (1, 0), (0.1, 0), (0.5, -40), (0.01, -327.68),
                                     (0.03125, 0), (2, 0), (0.001, 0), (1, -125), (0.4, 0)])
        if valtype:
            factor, offset = rng.choice([(1, 0), (1, 0), (0.1, 5)])
        unit = rng.choice(["", "km/h", "degC", "V", "A", "rpm", "%", "kPa", "Nm"])
        choices = None
        if valtype == 0 and length <= 4 and rng.random() < 0.5:
            names = ["Off", "On", "Error", "NotAvailable", "Init", "Run", "Fault", "Standby"]
            choices = {v: rng.choice(names) + str(v) for v in rng.sample(range(2 ** length), min(3, 2 ** length))}
        sigs.append(Sig(f"{name}_S{k}", start, length, order, signed, factor, offset, unit, mux=mux,
                        valtype=valtype, choices=choices))
    return dict(name=name, frame_id=frame_id, extended=extended, nbytes=nbytes, sigs=sigs)


def s_bits(s):
    return motorola_bits(s.start, s.length) if s.order == "motorola" else intel_bits(s.start, s.length)


def used_nonmux(sigs):
    return {b for s in sigs if s.mux is None for b in s_bits(s)}


def dbc_text(rng, messages, j1939=False, crlf=False, decoy=True) -> str:
    out = ['VERSION ""', "", "", "NS_ : ", "\tNS_DESC_", "\tCM_", "\tBA_DEF_", "\tBA_", "\tVAL_",
           "\tBA_DEF_DEF_", "\tSIG_VALTYPE_", "", "BS_:", "", "BU_: ECU_A ECU_B GATEWAY", "",
           'VAL_TABLE_ YesNo 1 "Yes" 0 "No" ;', ""]
    for m in messages:
        dbc_id = m["frame_id"] | 0x80000000 if m["extended"] else m["frame_id"]
        out.append(f"BO_ {dbc_id} {m['name']}: {m['nbytes']} ECU_A")
        for s in m["sigs"]:
            out.append(s.line(rng))
        out.append("")
    out.append("")
    if decoy:
        # comments that span lines and contain DBC keywords; a line-by-line parser that does not
        # track quoted strings will see a message and signals that do not exist
        m0 = messages[0]
        dbc0 = m0["frame_id"] | 0x80000000 if m0["extended"] else m0["frame_id"]
        out.append(f'CM_ BO_ {dbc0} "Replaced in rev C. Old layout was:\n'
                   'BO_ 1234 OldFrame: 8 ECU_B\n SG_ OldSpeed : 0|16@1+ (0.1,0) [0|0] km/h ECU_A\n'
                   'Do not use.";')
        out.append('CM_ "Network for test rig 4.\n SG_ lines in this comment are notes, not signals.";')
    for m in messages:
        dbc_id = m["frame_id"] | 0x80000000 if m["extended"] else m["frame_id"]
        for s in m["sigs"]:
            if rng.random() < 0.2:
                out.append(f'CM_ SG_ {dbc_id} {s.name} "Source: {rng.choice(["ECU_A", "ECU_B"])}; see spec;\n rev 2";')
    out.append('BA_DEF_ BO_ "GenMsgCycleTime" INT 0 10000;')
    out.append('BA_DEF_  "ProtocolType" STRING ;')
    out.append('BA_DEF_DEF_ "GenMsgCycleTime" 100;')
    out.append('BA_DEF_DEF_  "ProtocolType" "";')
    out.append(f'BA_ "ProtocolType" "{"J1939" if j1939 else "StandardCAN"}";')
    for m in messages:
        dbc_id = m["frame_id"] | 0x80000000 if m["extended"] else m["frame_id"]
        out.append(f'BA_ "GenMsgCycleTime" BO_ {dbc_id} {rng.choice([10, 20, 100, 1000])};')
    for m in messages:
        dbc_id = m["frame_id"] | 0x80000000 if m["extended"] else m["frame_id"]
        for s in m["sigs"]:
            if s.choices:
                pairs = " ".join(f'{v} "{t}"' for v, t in sorted(s.choices.items(), reverse=True))
                out.append(f"VAL_ {dbc_id} {s.name} {pairs} ;")
    for m in messages:
        dbc_id = m["frame_id"] | 0x80000000 if m["extended"] else m["frame_id"]
        for s in m["sigs"]:
            if s.valtype:
                out.append(f"SIG_VALTYPE_ {dbc_id} {s.name} : {s.valtype};")
    text = "\n".join(out) + "\n"
    return text.replace("\n", "\r\n") if crlf else text


# --------------------------------------------------------------------------- traces


def frame_line(rng, t, bus, can_id, extended, data, fd):
    ids = f"{can_id:08X}" if extended else f"{can_id:03X}"
    if fd:
        return f"({t:.6f}) {bus} {ids}##{rng.choice('0123')}{data.hex().upper()}"
    return f"({t:.6f}) {bus} {ids}#{data.hex().upper()}"


def trace(rng, db_msgs, n, j1939=False, fd=False):
    lines = []
    t = 1700000000.0 + rng.random() * 1000
    for _ in range(n):
        t += rng.random() * 0.01
        bus = rng.choice(["can0", "can1"])
        r = rng.random()
        if r < 0.05:
            lines.append(f"({t:.6f}) {bus} {rng.randrange(0x800):03X}#R")  # remote frame
            continue
        if r < 0.08:
            lines.append(f"({t:.6f}) {bus} 20000080#0000000000000000")  # error frame (bit 29 set)
            continue
        if r < 0.10:
            # the id of the message described only inside a comment: not in the database
            lines.append(frame_line(rng, t, bus, 1234, False, bytes(rng.randrange(256) for _ in range(8)), False))
            continue
        if r < 0.15:
            ext = rng.random() < 0.5
            cid = rng.randrange(0x20000000 if ext else 0x800)
            lines.append(frame_line(rng, t, bus, cid, ext, bytes(rng.randrange(256) for _ in range(8)), False))
            continue
        m = rng.choice(db_msgs)
        cid = m["frame_id"]
        if j1939 and m["extended"] and rng.random() < 0.6:
            pf = (cid >> 16) & 0xFF
            cid = (cid & ~0xFF) | rng.randrange(256)                    # another source address
            cid = (cid & ~(0x7 << 26)) | (rng.randrange(8) << 26)        # another priority
            if pf < 240:
                cid = (cid & ~0xFF00) | (rng.randrange(256) << 8)        # PDU1: another destination
        nb = m["nbytes"]
        if rng.random() < 0.1:
            nb = rng.randrange(0, nb)                                    # short frame
        if fd and nb > 8:
            nb = min([x for x in (12, 16, 20, 24, 32, 48, 64) if x >= nb])
        data = bytes(rng.randrange(256) for _ in range(nb))
        lines.append(frame_line(rng, t, bus, cid, m["extended"], data, fd and m["nbytes"] > 8))
    lines.insert(rng.randrange(len(lines)), "# candump log, rig 4")
    lines.insert(rng.randrange(len(lines)), "")
    lines.insert(rng.randrange(len(lines)), "(garbled) can0 12G#00")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- expected output via cantools


def pgn_of(cid: int) -> int:
    pgn = (cid >> 8) & 0x3FFFF
    if ((pgn >> 8) & 0xFF) < 240:
        pgn &= 0x3FF00
    return pgn


def expected(dbc: str, log: str) -> str:
    db = cantools.database.load_string(dbc, database_format="dbc", strict=False)
    j1939 = db.dbc.attributes.get("ProtocolType") is not None and \
        db.dbc.attributes["ProtocolType"].value == "J1939"
    out = []
    for line in log.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            ts, bus, frame = line.split()
            t = float(ts.strip("()"))
        except ValueError:
            continue
        if "##" in frame:
            ids, payload = frame.split("##")
            payload = payload[1:]
        elif "#" in frame:
            ids, payload = frame.split("#")
        else:
            continue
        if payload.startswith("R"):
            continue
        try:
            cid = int(ids, 16)
            data = bytes.fromhex(payload)
        except ValueError:
            continue
        ext = len(ids) == 8
        if ext and cid & 0x20000000:
            continue
        msg = next((m for m in db.messages if m.frame_id == cid and m.is_extended_frame == ext), None)
        if msg is None and j1939 and ext:
            msg = next((m for m in db.messages if m.is_extended_frame and pgn_of(m.frame_id) == pgn_of(cid)), None)
        if msg is None:
            continue
        dec = decode_cantools(msg, data)
        out.append(json.dumps({"t": t, "bus": bus, "id": ids, "message": msg.name, "signals": dec}, sort_keys=True))
    return "\n".join(out) + ("\n" if out else "")


def decode_cantools(msg, data):
    """cantools decode, padded so that truncated frames keep the signals they fully contain."""
    full = data + bytes(max(0, msg.length - len(data)))
    vals = msg.decode(full[:max(msg.length, len(data))], decode_choices=True, scaling=True,
                      allow_truncated=True, allow_excess=True, allow_unknown_mux=True)
    keep = {}
    for s in msg.signals:
        if s.name not in vals:
            continue
        bits = motorola_bits(s.start, s.length) if s.byte_order == "big_endian" else intel_bits(s.start, s.length)
        if max(bits) >= len(data) * 8:
            continue
        v = vals[s.name]
        if hasattr(v, "name"):
            v = v.name
        elif isinstance(v, float) and v != v:
            v = "NaN"
        elif isinstance(v, float) and v in (float("inf"), float("-inf")):
            v = "Infinity" if v > 0 else "-Infinity"
        keep[s.name] = v
    # a multiplexed signal is only valid if the multiplexer itself was received
    for s in msg.signals:
        if s.multiplexer_ids and s.name in keep:
            mux = next(x for x in msg.signals if x.is_multiplexer)
            if mux.name not in keep:
                del keep[s.name]
    return keep


# --------------------------------------------------------------------------- decks


def network(seed, n_std, n_ext, fd=False, j1939=False, crlf=False):
    rng = random.Random(seed)
    msgs, used_ids = [], set()
    for k in range(n_std + n_ext):
        ext = k >= n_std
        while True:
            if ext and j1939:
                pf = rng.choice([0xF0 + rng.randrange(16), rng.randrange(0xEF)])
                cid = (rng.choice([3, 6]) << 26) | (pf << 16) | (rng.randrange(256) << 8) | rng.randrange(256)
                if pf >= 240:
                    cid = (cid & ~0xFF00) | (rng.randrange(256) << 8)
            else:
                cid = rng.randrange(0x20000000) if ext else rng.randrange(0x800)
            key = (pgn_of(cid) if ext and j1939 else cid, ext)
            if key not in used_ids:
                used_ids.add(key)
                break
        nbytes = rng.choice([12, 16, 24, 32, 48, 64]) if fd and rng.random() < 0.5 else rng.choice([2, 4, 6, 8, 8, 8])
        nsig = rng.randint(2, min(10, nbytes * 2))
        mux_ids = sorted(rng.sample(range(16), rng.randint(2, 4))) if rng.random() < 0.3 and nbytes >= 4 else None
        msgs.append(make_message(rng, f"{'J' if ext and j1939 else 'M'}{k:02d}_{rng.choice(['Engine', 'Brake', 'Body', 'Battery', 'Motor', 'Steer', 'Door', 'HVAC'])}",
                                 cid, ext, nbytes, nsig, mux_ids))
    # a standard and an extended frame with the same numeric id are different messages
    if n_std and n_ext and not j1939:
        twin = dict(msgs[-1])
        twin = make_message(rng, "M99_TwinStd", msgs[-1]["frame_id"] & 0x7FF, False, 8, 4)
        if (twin["frame_id"], False) not in used_ids:
            msgs.append(twin)
            dupe = make_message(rng, "M98_TwinExt", twin["frame_id"], True, 8, 4)
            msgs.append(dupe)
    return rng, msgs, dbc_text(rng, msgs, j1939=j1939, crlf=crlf)


DECKS = {
    # name: (seed, standard msgs, extended msgs, fd, j1939, crlf, frames)
    "example_body": (1, 4, 1, False, False, False, 120),
    "powertrain_mixed": (11, 9, 4, False, False, False, 900),
    "canfd_battery": (12, 3, 5, True, False, False, 800),
    "j1939_truck": (13, 0, 10, False, True, False, 900),
    "crlf_chassis": (14, 7, 3, False, False, True, 700),
    "dense_motorola": (15, 12, 2, False, False, False, 1200),
    "j1939_fd_mixed": (16, 3, 8, True, True, False, 900),
}


def build(name):
    seed, ns, ne, fd, j, crlf, nframes = DECKS[name]
    rng, msgs, dbc = network(seed, ns, ne, fd, j, crlf)
    log = trace(rng, msgs, nframes, j1939=j, fd=fd)
    return dbc, log, expected(dbc, log)


def main() -> int:
    check = "--check" in sys.argv
    stale = []
    for name in DECKS:
        folder = EXAMPLES if name.startswith("example") else HIDDEN
        folder.mkdir(parents=True, exist_ok=True)
        dbc, log, exp = build(name)
        for suffix, text in ((".dbc", dbc), (".log", log), (".jsonl", exp)):
            path = folder / f"{name}{suffix}"
            if check:
                if not path.exists() or path.read_bytes() != text.encode():
                    stale.append(path.name)
            else:
                path.write_bytes(text.encode())
        print(f"{name}: {len(exp.splitlines())} decoded frames")
    if stale:
        print("out of date:", ", ".join(stale))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
