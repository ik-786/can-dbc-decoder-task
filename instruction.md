# Decode CAN bus traces with a DBC file

Write `/app/candecode.py`, a decoder for automotive CAN and CAN FD traces:

```
python /app/candecode.py network.dbc trace.log > decoded.jsonl
```

It reads a network description in DBC format and a trace in candump log format, and writes one JSON
line per decoded frame. `/app/docs/SPEC.md` defines exactly which frames are decoded, how each signal's
value is computed and what the output looks like. `/app/examples` holds a DBC file, a trace and the
expected output for them.

Your decoder will be run on other DBC files and traces that you have not seen: classic CAN and CAN FD,
standard and extended identifiers, J1939 networks, multiplexed messages, little- and big-endian,
signed, scaled and floating-point signals, named values, frames shorter than their message, and DBC
files written the way real tools write them. Every decoded value must be right.

Use a single file and only the Python 3.11 standard library. During grading the decoder runs without
site-packages, and every module it imports must come from the standard library.
