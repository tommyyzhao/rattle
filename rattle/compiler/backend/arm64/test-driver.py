#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Regression tests for proof orchestration, independent of a built compiler."""
import hashlib, os, struct, subprocess, sys, tempfile, unittest
from contextlib import contextmanager
from pathlib import Path
import logic

class Driver(unittest.TestCase):
    @contextmanager
    def fixture(self):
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
if "EXPECTED_THREADS" in os.environ:
    assert sys.argv[sys.argv.index("--threads") + 1] == os.environ["EXPECTED_THREADS"], sys.argv
library = Path(sys.argv[-1]).name in ("lib.rt", "lib.rs")
if sys.argv[1] == "theorem" and library and "--then-typing" not in sys.argv:
    sys.exit("library theorem requires --then-typing")
if os.environ["FAIL"] == "edit":
    Path("library/core/src/lib.rt").write_bytes(b"updated")
elif sys.argv[1] == os.environ["FAIL"]:
    out.write_bytes(b"partial")
    sys.exit(1)
if sys.argv[1] == "typing" and Path(sys.argv[-1]).read_bytes() != b"untyped":
    sys.exit("expected staged library theorem")
out.write_bytes(b"untyped" if "--then-typing" in sys.argv else b"complete")
""")
            compiler.chmod(0o755)
            os.utime(compiler, (1, 1))
            out = root / "proof outputs"
            script = """import layer, os, runpy, sys
layer.lay_out = lambda: os.environ["TREE"]
if "TEST_QUOTA" in os.environ:
    import builtins, concurrent.futures, io
    real_open = builtins.open
    builtins.open = lambda path, *a, **kw: (io.StringIO(os.environ["TEST_QUOTA"])
        if path == "/sys/fs/cgroup/cpu.max" else real_open(path, *a, **kw))
    os.process_cpu_count = lambda: 16
    os.sched_getaffinity = lambda pid: set(range(8))
    class Pool(concurrent.futures.ThreadPoolExecutor):
        def __init__(self, workers):
            assert workers == int(os.environ["EXPECTED_JOBS"]), workers
            super().__init__(workers)
    concurrent.futures.ThreadPoolExecutor = Pool
runpy.run_path(sys.argv.pop(1), run_name="__main__")
"""
            def invoke(step, fail="", **settings):
                env = dict(os.environ, RATTLE=str(compiler), TREE=tmp, OUT=str(out),
                           TARGET="aarch64-macos", FAIL=fail)
                for option in ("RATTLE_JOBS", "RATTLE_PROOF_THREADS", "EXPECTED_THREADS",
                               "TEST_QUOTA", "EXPECTED_JOBS"):
                    env.pop(option, None)
                env.update(settings)
                args = ["verdict.py", str(root / "demo.rt")] if step == "verdict" else ["prove.py", step, "core"]
                result = subprocess.run([sys.executable, "-c", script, *args],
                                        cwd=Path(__file__).parent, env=env, capture_output=True)
                self.assertEqual(result.returncode, int(bool(fail)), result)
                if fail == "edit":
                    self.assertIn(b"inputs changed during compilation", result.stdout)
                elif fail:
                    self.assertIn(f"core {fail} exit 1".encode(), result.stdout)

                return result.stdout
            yield core, out, invoke

    def test_verdict_recovers_typed_libraries(self):
        with self.fixture() as (core, out, invoke):
            libraries = ("core", "os", "access", "heap", "global", "alloc", "std")
            out.mkdir()
            for name in libraries:
                folder = core.parent / name
                folder.mkdir(exist_ok=True)
                (folder / "BUILD.bazel").touch()
                (out / f"{name}.contracts").touch()

            cold = invoke("verdict")
            for name in libraries:
                self.assertIn(f"{name} typing exit 0".encode(), cold)
                self.assertEqual((out / f"{name}.theorem").read_bytes(), b"complete")
            self.assertIn(b"demo verdict exit 0", cold)
            self.assertNotIn(b" typing exit ", invoke("verdict"))

            missing = out / "core.theorem"
            missing.unlink()
            self.assertNotIn(b"demo verdict exit", invoke("verdict", "typing"))
            self.assertFalse(missing.exists())
            repair = invoke("verdict")
            self.assertEqual(repair.count(b" typing exit "), 1)
            self.assertIn(b"core typing exit 0", repair)
            self.assertIn(b"demo verdict exit 0", repair)

    def test_contract_input_changes(self):
        with self.fixture() as (core, out, invoke):
            files = [core / name for name in ("src/lib.rt", "specs/A.antt", "lemmas/B.antt",
                                               "proofs/Impls/C.antt", "proofs/Other.antt")]
            for path in files:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"a")
                os.utime(path, (1, 1))
            rebuilt = b"core contracts exit 0"
            self.assertIn(rebuilt, invoke("contracts"))
            self.assertEqual(invoke("contracts"), b"")
            for path in files:
                with self.subTest(file=path.relative_to(core)):
                    (out / "core.theorem").touch()
                    path.write_bytes(b"b")
                    os.utime(path, (1, 1))
                    self.assertIn(rebuilt, invoke("contracts"))
                    self.assertFalse((out / "core.theorem").exists())
                    self.assertEqual(invoke("contracts"), b"")
            files[1].unlink()
            self.assertIn(rebuilt, invoke("contracts"))
            (out / "core.contracts.inputs").unlink()
            self.assertIn(rebuilt, invoke("contracts"))

    def test_checker_and_contract_identity(self):
        with self.fixture() as (core, out, invoke):
            checker = core.parent.parent / "libantt_link.dylib"
            contract = out / "core.contracts"
            theorem = out / "core.theorem"
            def rebuild():
                theorem.touch()
                self.assertIn(b"core contracts exit 0", invoke("contracts"))
                self.assertFalse(theorem.exists())
                self.assertEqual(invoke("contracts"), b"")
            invoke("contracts")
            for content in (b"first", b"other"):
                checker.write_bytes(content)
                os.utime(checker, (1, 1))
                rebuild()
            checker.unlink()
            rebuild()
            contract.write_bytes(b"tampered")
            rebuild()
            self.assertEqual(contract.read_bytes(), b"complete")

    def test_parallel_thread_budget(self):
        with self.fixture() as (_, out, invoke):
            invoke("contracts", RATTLE_JOBS="2", EXPECTED_THREADS="1")
            invoke("theorems", EXPECTED_THREADS="1")
            invoke("theorems", RATTLE_JOBS="2", RATTLE_PROOF_THREADS="3", EXPECTED_THREADS="3")

    def test_cpu_quota(self):
        with self.fixture() as (_, out, invoke):
            invoke("contracts", TEST_QUOTA="100000 100000", EXPECTED_THREADS="1")
            for quota, jobs in (("50000 100000", "1"), ("200000 100000", "2"), ("max 100000", "4")):
                invoke("theorems", TEST_QUOTA=quota, EXPECTED_JOBS=jobs, EXPECTED_THREADS="1")
            invoke("theorems", TEST_QUOTA="100000 100000", RATTLE_JOBS="2", EXPECTED_JOBS="2")

    def test_edit_during_contracts(self):
        with self.fixture() as (core, out, invoke):
            (core / "src").mkdir()
            (core / "src/lib.rt").write_bytes(b"initial")
            invoke("contracts", "edit")
            self.assertFalse((out / "core.contracts").exists())
            self.assertFalse((out / "core.contracts.inputs").exists())
            self.assertIn(b"core contracts exit 0", invoke("contracts"))

    def test_partial_proof_outputs(self):
        with self.fixture() as (_, out, invoke):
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

    def test_required_logic(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "lib"
            def required():
                return logic.line(tmp, "example", "lib", required=True)

            # Partial layouts for application builds still accept missing logic.
            missing = logic.line(tmp, "example", "lib")
            with self.assertRaises(FileNotFoundError):
                required()
            folder.symlink_to("missing")
            with self.assertRaises(FileNotFoundError):
                required()
            folder.unlink()
            folder.mkdir()
            (folder / "README").touch()
            self.assertEqual(logic.line(tmp, "example", "lib"), missing)
            with self.assertRaisesRegex(ValueError, "no .antt files for example"):
                required()
            source = folder / "Lib.antt"
            source.write_bytes(b"first")
            before = required()
            self.assertEqual(before, logic.line(tmp, "example", "lib"))
            source.write_bytes(b"second")
            self.assertNotEqual(required(), before)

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
