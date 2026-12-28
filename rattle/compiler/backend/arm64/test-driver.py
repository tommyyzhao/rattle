#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Regression tests for proof orchestration, independent of a built compiler."""
import hashlib, os, struct, subprocess, sys, tempfile, unittest
from pathlib import Path
import logic

class Driver(unittest.TestCase):
    def test_partial_proof_outputs(self):
        # Use the real driver and crate graph, but no compiler or generated tree.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            core = root / "library/core"
            core.mkdir(parents=True)
            (core / "BUILD.bazel").touch()
            compiler = root / "compiler"
            compiler.write_text("""#!/usr/bin/env python3
import os, sys
from pathlib import Path
out = Path(sys.argv[sys.argv.index("--output") + 1])
if sys.argv[1] == os.environ["FAIL"]:
    out.write_bytes(b"partial")
    sys.exit(1)
out.write_bytes(b"complete")
""")
            compiler.chmod(0o755)
            os.utime(compiler, (1, 1))
            out = root / "proof outputs"
            script = """import layer, os, runpy
layer.lay_out = lambda: os.environ["TREE"]
runpy.run_path("prove.py", run_name="__main__")
"""
            def invoke(step, fail=""):
                env = dict(os.environ, RATTLE=str(compiler), TREE=tmp, OUT=str(out),
                           TARGET="aarch64-macos", FAIL=fail, RATTLE_JOBS="1")
                result = subprocess.run([sys.executable, "-c", script, step, "core"],
                                        cwd=Path(__file__).parent, env=env, capture_output=True)
                self.assertEqual(result.returncode, int(bool(fail)), result)
                if fail:
                    self.assertIn(f"core {fail} exit 1".encode(), result.stdout)

            with self.subTest(step="contracts"):
                invoke("contracts", "contracts")
                invoke("contracts")
                self.assertEqual((out / "core.contracts").read_bytes(), b"complete")
            for fail in ("theorem", "typing"):
                with self.subTest(step=fail):
                    (out / "core.theorem").write_bytes(b"old")
                    invoke("theorem", fail)
                    self.assertFalse((out / "core.theorem").exists())
            invoke("theorem")
            self.assertEqual((out / "core.theorem").read_bytes(), b"complete")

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
