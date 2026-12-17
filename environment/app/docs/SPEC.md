# candecode specification

```
python /app/candecode.py <network.dbc> <trace.log> > decoded.jsonl
```

Reads a DBC file and a candump trace and writes one JSON object per decoded frame, in trace order, to
standard output. Exit status 0.

## 1. Trace (candump log format)

One frame per line:

```
(1700000473.126057) can0 123#11223344AABBCCDD          classic CAN, standard identifier
(1700000473.135983) can1 18FEF100#1122334455667788     classic CAN, extended identifier
(1700000473.143551) can0 0CF00400##3<up to 64 bytes>   CAN FD; the hex digit after ## is a flags field
(1700000473.151122) can1 2A0#R                         remote frame
```

- The identifier is hexadecimal: exactly 3 digits for a standard (11-bit) identifier, exactly 8 for an
  extended (29-bit) one. A standard and an extended identifier with the same number are different
  identifiers.
- An 8-digit identifier with bit 29 (`0x20000000`) set is an error frame.
- Data is hexadecimal, two digits per byte, 0 to 64 bytes.
- Skip remote frames, error frames, blank lines, lines starting with `#`, and any line that does not
  have this form.

## 2. DBC

The DBC format as written by Vector CANdb++. Everything outside the definitions below must be
tolerated and ignored, including statements this specification does not mention. Line endings may be
LF or CRLF. Quoted strings may span lines and may contain any text, including DBC keywords; text inside
a string is never a definition.

- `BO_ <id> <name>: <length> <sender>` defines a message. If bit 31 of `<id>` is set
  (`id >= 0x80000000`), the message uses the extended identifier `id & 0x1FFFFFFF`; otherwise the
  standard identifier `id`.
- `SG_ <name> [<mux>] : <start>|<length>@<order><sign> (<factor>,<offset>) [<min>|<max>] "<unit>" <receivers>`
  defines a signal of the message above it. `<order>` is `1` for little-endian (Intel) and `0` for
  big-endian (Motorola); `<sign>` is `+` unsigned or `-` signed (two's complement). `<mux>` is `M` for
  the message's multiplexer signal or `m<k>` for a signal present only when the multiplexer's raw value
  is `k`. `<min>`, `<max>`, unit and receivers do not affect decoding.
- `VAL_ <id> <signal> <value> "<text>" ... ;` names raw values of a signal.
- `SIG_VALTYPE_ <id> <signal> : <t>;` with `t = 1` makes the signal an IEEE 754 single (32 bits) and
  `t = 2` a double (64 bits).
- `BA_ "ProtocolType" "J1939";` (a database attribute) makes the network a J1939 network.

### Bit numbering

Bits of a frame are numbered `8 * byte + bit`, with bit 0 the least significant bit of a byte.

- **Little-endian**: `<start>` is the signal's least significant bit; bit k of the raw value is frame
  bit `start + k`.
- **Big-endian**: `<start>` is the signal's most significant bit. The next less significant bit is
  the next lower bit number within the same byte; after bit 0 of a byte comes bit 7 of the next byte
  (bit number `b + 15` when `b % 8 == 0`, `b - 1` otherwise).

## 3. Matching a frame to a message

1. A message whose identifier and identifier type (standard or extended) equal the frame's.
2. Otherwise, on a J1939 network, for an extended frame: the first message in the file whose
   identifier is extended and has the same PGN. The PGN of an identifier `id` is
   `(id >> 8) & 0x3FFFF`; if its PDU format `(PGN >> 8) & 0xFF` is below 240, the low 8 bits
   (the destination address) are cleared. Priority and source address are never part of the PGN.
3. Otherwise the frame is not decoded and produces no output.

## 4. Decoding

- A signal is decoded only if all of its bits lie within the bytes the frame carries. A frame may be
  shorter or longer than the message's DBC length.
- A multiplexed signal (`m<k>`) is decoded only if the multiplexer signal is decoded and its raw value
  is `k`. If no signal uses the multiplexer's value, only the other signals are decoded.
- The raw value of an integer signal is unsigned, or two's complement over its length if signed. If
  `VAL_` names that raw value, the signal's value is the name (a string). Otherwise it is
  `raw * factor + offset`.
- A float signal's raw bits are the IEEE 754 value; its value is `x * factor + offset`. A result that is
  not a number is written as the string `"NaN"`, infinities as `"Infinity"` and `"-Infinity"`.

## 5. Output

One line of JSON per decoded frame:

```json
{"t": 1700000473.126057, "bus": "can0", "id": "14A56953", "message": "EngineSpeed", "signals": {"Rpm": 1798, "Mode": "Run1"}}
```

`t` is the timestamp as a number, `bus` the interface name, `id` the identifier exactly as written in
the trace, `message` the message name, `signals` every decoded signal by name. Key order and
whitespace do not matter. Numbers are compared with a relative tolerance of 1e-9 (absolute 1e-12), so
an integer and an equal floating-point number are the same value.
