#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise strict builds across checkout roots and test Linux journal locking."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
EXAMPLES = HERE.parent / "examples/replay"


def check(kit, root):
    compiler = kit / "compile-native.sh"
    for name, source in (("dbm_witness", HERE), ("replay", EXAMPLES), ("journal", EXAMPLES)):
        copies = []
        for directory in ("short", "longer-checkout"):
            work = root / directory
            work.mkdir(exist_ok=True)
            if name == "journal":
                shutil.copy(EXAMPLES / "replay.rt", work)
            shutil.copy(source / (name + ".rt"), work)
            subprocess.run([compiler, "--strict", name + ".rt", name], cwd=work,
                           check=True, timeout=180)
            copies.append(work / name)
        if copies[0].read_bytes() != copies[1].read_bytes():
            raise ValueError(f"{name}: build depends on checkout root")
        suite = HERE / "test-dbm-witness.py" if source == HERE else source / f"test_{name}.py"
        subprocess.run([sys.executable, "-B", suite, copies[0]], check=True, timeout=300)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(sys.argv[1]).resolve(), Path(tmp))
