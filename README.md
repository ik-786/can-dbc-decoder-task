# can-dbc-decoder-task

[![CI](https://github.com/ik-786/can-dbc-decoder-task/actions/workflows/ci.yml/badge.svg)](https://github.com/ik-786/can-dbc-decoder-task/actions/workflows/ci.yml)
![python](https://img.shields.io/badge/python-3.11-blue) ![format](https://img.shields.io/badge/format-Terminal--Bench%20%2F%20Harbor-lightgrey) ![license](https://img.shields.io/badge/license-MIT-lightgrey)

An agent benchmark task in the [Terminal-Bench](https://www.tbench.ai/) / Harbor format, from automotive
electrical engineering: write a CAN bus decoder that turns raw candump traces into physical signal
values using a DBC network description, with the standard library only.

The agent gets a specification (`environment/app/docs/SPEC.md`), one example network with its trace and
expected output, and no DBC library. Its decoder is run on 6 hidden networks, about 4600 decoded frames in all.
The expected output does not come from the reference solution: it is produced by
[cantools](https://github.com/cantools/cantools), an independent and widely used DBC implementation.
One wrong bit position, sign, PGN rule or multiplexer anywhere scores 0.

## Why it is hard

DBC looks like a simple text format and CAN decoding like simple bit shifting. The details are where
decoders, written by people or by models, usually go wrong:

- **Motorola bit numbering.** For a big-endian signal the DBC start bit is the most significant bit,
  and the bits run downwards inside a byte and then jump to bit 7 of the next byte (the "sawtooth").
  Reading the start bit as the least significant bit, or walking the bits in a straight line, gives
  plausible numbers that are wrong.
- **Multiplexing.** A multiplexed signal exists only when the multiplexer has its value, and only if the
  multiplexer itself was received.
- **J1939.** On a J1939 network a frame matches a message by its parameter group number, not its full
  29-bit identifier: priority and source address are ignored, and for PDU1 messages (PDU format below
  240) so is the destination address. Most frames in the J1939 traces carry a different source address
  or priority from the DBC.
- **Identifier type.** A standard frame `0x123` and an extended frame `0x00000123` are different
  messages, and the hidden networks contain such a pair.
- **Short frames.** A frame shorter than its message carries only the signals that fit; padding with
  zeros invents values.
- **Floats, signs and names.** `SIG_VALTYPE_` turns a signal into an IEEE single or double, signed
  signals are two's complement over their own length, and `VAL_` replaces some raw values with names.
- **Real DBC files.** Multi-line comments that contain `BO_` and `SG_` lines, CRLF line endings,
  attribute definitions, value tables and irregular spacing. A line-by-line parser decodes a message
  that exists only inside a comment, and the traces contain frames with its identifier.

## How it is graded

![How the task is graded](docs/grading.svg)

[`tests/test_outputs.py`](tests/test_outputs.py) runs `/app/candecode.py` on each hidden network through
[`tests/sandbox.py`](tests/sandbox.py): Python starts without site-packages, and every module imported
must come from the standard library, so a DBC library copied into `/app` cannot do the work. The output
is compared record by record with the expected JSON lines ([`tests/compare.py`](tests/compare.py)):
same frames in the same order, same message, bus and identifier, the same set of signals, strings
equal and numbers equal to a relative 1e-9.

[`dev/make_data.py`](dev/make_data.py) writes the DBC files as text (so they can be as untidy as real
ones), generates the traces from fixed seeds and decodes them with cantools. CI rebuilds everything and
fails if a byte changes.

## Hidden networks

| network | what it exercises |
|---|---|
| `powertrain_mixed` | 15 messages, standard and extended identifiers, a standard/extended twin pair, value tables |
| `canfd_battery` | CAN FD frames up to 64 bytes, signals across the 8-byte boundary, singles and doubles, a NaN |
| `j1939_truck` | a J1939 network: PDU1 and PDU2 messages matched by PGN across priorities, sources and destinations |
| `crlf_chassis` | CRLF line endings, six multiplexed messages |
| `dense_motorola` | 16 tightly packed messages, mostly big-endian, 1200 frames |
| `j1939_fd_mixed` | J1939 and CAN FD together, floats, multiplexing |

All networks have multi-line comments with fake definitions, remote and error frames, unknown
identifiers, garbled lines and frames shorter than their message.

## Validation

`python scripts/run_local.py --all` runs the verifier on the reference decoder, on no decoder and on 11
wrong decoders, each the reference with one edit ([`validation/wrong_decoders.py`](validation/wrong_decoders.py)).
The reference agrees with cantools on every frame of every network and scores 1; no decoder and every
wrong decoder score 0.

| mistake | hidden networks it fails |
|---|---|
| `motorola_start_is_lsb`: big-endian start bit read as the LSB | 6 of 6 |
| `motorola_linear_bits`: big-endian bits walked in a straight line | 6 of 6 |
| `no_sign_extension` | 6 of 6 |
| `floats_as_integers`: ignores `SIG_VALTYPE_` | 4 of 6 |
| `line_based_parser`: keywords inside comments become definitions | 6 of 6 |
| `no_j1939_pgn_match`: J1939 frames matched on the full identifier | 2 of 6 |
| `pgn_keeps_destination`: destination address left in PDU1 PGNs | 2 of 6 |
| `ignores_frame_format`: standard and extended identifiers mixed up | 4 of 6 |
| `pads_short_frames`: short frames padded with zeros | 6 of 6 |
| `ignores_multiplexing` | 6 of 6 |
| `ignores_value_tables` | 6 of 6 |

The two J1939 rules can only be caught by the two J1939 networks, which is where they apply.

## Layout

```text
instruction.md               the task statement the agent sees
task.toml                    metadata and time limits
environment/Dockerfile       python:3.11-slim with pytest
environment/app/docs/SPEC.md the specification
environment/app/examples/    a DBC file, a trace and the expected output
solution/candecode.py        reference decoder (oracle), standard library only
solution/solve.sh            installs it as /app/candecode.py
tests/test.sh                runs the verifier, writes /logs/verifier/reward.txt (1 = pass)
tests/test_outputs.py        runs the decoder on each hidden network
tests/compare.py             record-by-record comparison
tests/sandbox.py             standard library only, no site-packages
tests/data/                  hidden DBC files, traces and expected output
validation/wrong_decoders.py the wrong decoders, as exact edits of the reference
dev/make_data.py             builds the networks, traces and expected output (needs cantools)
scripts/run_local.py         runs the task without Docker
```

## Running it

With Docker:

```bash
docker build -t task-env environment
# reference decoder, expect 1
docker run --rm -v "$PWD/tests:/tests" -v "$PWD/solution:/solution" task-env \
  bash -c "bash /solution/solve.sh && bash /tests/test.sh; cat /logs/verifier/reward.txt"
# no decoder, expect 0
docker run --rm -v "$PWD/tests:/tests" task-env bash -c "bash /tests/test.sh; cat /logs/verifier/reward.txt"
```

Without Docker (Python 3.11 and pytest), from the repository root:

```bash
python scripts/run_local.py --oracle
python scripts/run_local.py --solution my_decoder.py
python scripts/run_local.py --all
python scripts/run_local.py --matrix
```

## Notes

- The hidden networks and the reference decoder are public in this repository, so the task suits
  demonstration and agent development, not contamination-free evaluation. For a private benchmark, keep
  `tests/data/`, `solution/` and `validation/` out of any public copy.
- All networks are synthetic. The specification follows the DBC format as Vector tools write it and the
  J1939 PGN rules of SAE J1939-21; where the format leaves a choice open (for example which message wins
  when several share a PGN), the specification fixes it.

## Related

- [bit-exact-cfd-speedup](https://github.com/ik-786/bit-exact-cfd-speedup): make a Navier-Stokes solver
  4.5x faster with bit-identical output.
- [fortran-fatigue-port](https://github.com/ik-786/fortran-fatigue-port): port a 1990s Fortran fatigue
  program to Python, matching its reports character for character.
- [water-network-sim-repair](https://github.com/ik-786/water-network-sim-repair): repair a water network
  simulator with 11 regime-specific defects.

## License

MIT
