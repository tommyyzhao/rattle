#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Regression tests for proof orchestration, independent of a built compiler."""
import hashlib, os, struct, subprocess, tempfile, unittest
from pathlib import Path
import logic

class Driver(unittest.TestCase):
    def test_streamed_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "lib"
            folder.mkdir()
            for files in ({}, {"z.antt": b"", "a.antt": b"abc\0" * 40000, "é.antt": b"xyz"}):
                for name, data in files.items():
                    (folder / name).write_bytes(data)
                (folder / "ignored").write_bytes(b"ignore")
                names = sorted(files, key=str.encode)
                data = b"".join(files[n] + b"\0" for n in names)
                expected = hashlib.sha256(struct.pack("<Q", len(data)) + data).hexdigest()
                self.assertEqual(logic.line(tmp, "lib", "lib"), f"lib {expected} {' '.join(names)}\n")

    def test_failure_propagation(self):
        with tempfile.TemporaryDirectory() as tmp:
            driver = Path(tmp) / "python3"
            driver.write_text("""#!/bin/bash
if [[ $1 == -c ]]; then echo 'alpha beta'; exit 0; fi
if [[ $2 == "$FAIL" ]]; then echo "failure $2"; exit 1; fi
if [[ $2 == theorems ]]; then
    echo "alpha theorem exit 0"
    if [[ $FAIL == late ]]; then exit 2; fi
fi
exit 0
""")
            driver.chmod(0o755)
            for fail in ("none", "iface", "contracts", "theorems", "late"):
                env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"], FAIL=fail, RATTLE_JOBS="2")
                env.pop("CONTRACTS_LOG", None)
                result = subprocess.run(["bash", Path(__file__).with_name("prove-all.sh")], env=env, capture_output=True)
                self.assertEqual(result.returncode == 0, fail == "none", (fail, result.stderr))

if __name__ == "__main__":
    unittest.main()
