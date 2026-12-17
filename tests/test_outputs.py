"""Verifier for the CAN decoding task.

Runs /app/candecode.py on DBC files and traces the agent has not seen and
compares its JSON lines with the decode produced by cantools, an independent
DBC implementation (dev/make_data.py). Numbers must agree to a relative 1e-9.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from compare import compare  # noqa: E402

APP = Path(os.environ.get("APP_DIR", "/app"))
DECODER = APP / "candecode.py"
DATA = sorted((HERE / "data").glob("*.dbc"))


@pytest.mark.parametrize("dbc", DATA, ids=[d.stem for d in DATA])
def test_decode(dbc, tmp_path):
    assert DECODER.exists(), "/app/candecode.py does not exist"
    proc = subprocess.run([sys.executable, "-I", "-S", str(HERE / "sandbox.py"), str(DECODER), str(dbc),
                           str(dbc.with_suffix(".log"))], capture_output=True, text=True, timeout=120,
                          cwd=tmp_path)
    assert proc.returncode == 0, f"candecode.py exited with {proc.returncode}: {proc.stderr[-1500:]}"
    problem = compare(dbc.with_suffix(".jsonl").read_text(), proc.stdout)
    assert problem is None, problem


def test_data_present():
    assert len(DATA) >= 6
