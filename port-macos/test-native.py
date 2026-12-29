#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the build cache without requiring a bootstrap compiler."""
from pathlib import Path
import os, subprocess, sys, tempfile, unittest

DRIVER = Path(__file__).resolve().with_name("native.py")
STUB = r'''#!/usr/bin/env python3
from pathlib import Path
import os, sys
args = sys.argv
if "--help" in args:
    if os.getenv("EDIT_DURING_HELP"):
        Path(__file__).with_name("libantt_link.dylib").write_bytes(b"other")
    print("--codegen-output")
    sys.exit()
step = args[1]
to = Path(args[args.index("--output") + 1])
if step == "link":
    to.write_bytes(b"partial")
    if os.getenv("BREAK_LINK"): sys.exit(1)
    to.write_bytes(Path(args[-1]).read_bytes())
    if os.getenv("EDIT_LINK_INPUT"):
        Path(args[-1]).write_bytes(b"other")
    if os.getenv("EDIT_CHECKER"):
        Path(__file__).with_name("libantt_link.dylib").write_bytes(b"second")
elif step == "interface":
    source = Path(args[args.index("--codegen-output") - 1])
    if os.getenv("EXPECT_ROOT") and str(source) != os.environ["EXPECT_ROOT"]:
        sys.exit("wrong source path: " + str(source))
    to.write_bytes(source.read_bytes())
    codegen = Path(args[args.index("--codegen-output") + 1])
    if os.getenv("BREAK_INTERFACE"):
        codegen.write_bytes(b"partial")
        sys.exit(1)
    codegen.write_bytes(b"cg:" + source.read_bytes())
    if os.getenv("EDIT_SOURCE"):
        old = source.stat()
        replacement = source.with_suffix(".new")
        replacement.write_bytes(b"other")
        os.utime(replacement, ns=(old.st_atime_ns, old.st_mtime_ns))
        replacement.replace(source)
else:
    source = Path(args[-1])
    to.write_bytes(source.read_bytes())
    if step == "bodies" and os.getenv("EMBED_LAUNCHER"):
        to.write_bytes(source.read_bytes() + source.with_name("launcher.hex").read_bytes())
    if step == "object" and os.getenv("EDIT_BODY"):
        old = source.stat()
        source.write_bytes(b"other")
        os.utime(source, ns=(old.st_atime_ns, old.st_mtime_ns))
if step == os.getenv("LATE_EDIT"):
    Path("src/main.rt").write_bytes(b"other")
'''

SCHEDULE = r'''#!/usr/bin/env python3
from pathlib import Path
import os, sys, time
args = sys.argv
if "--help" in args:
    if not os.getenv("SPLIT"): print("--codegen-output")
    sys.exit()
name = args[args.index("--crate-name") + 1]
step = args[1]
dest = Path(args[args.index("--output") + 1])
Path(name + "." + step).touch()
if step == "object" and name != "example" and os.getenv("STOP"):
    if name == "part0": sys.exit(1)
    time.sleep(0.4)
if name == "a" and step == ("codegen-interface" if os.getenv("SPLIT") else "interface"):
    for _ in range(300):
        if Path("c.interface").exists(): break
        time.sleep(0.01)
    else: sys.exit("independent crate blocked")
    Path("ready").touch()
if name == "b" and not Path("ready").exists(): sys.exit("dependency not ready")
dest.write_bytes(b"output")
if "--codegen-output" in args:
    Path(args[args.index("--codegen-output") + 1]).write_bytes(b"cg")
'''


class Cache(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        compiler = self.root / "compiler"
        compiler.write_text(STUB)
        compiler.chmod(0o755)
        self.env = dict(os.environ, RATTLE=str(compiler), TREE=str(self.root), RATTLE_JOBS="1")
        self.src = self.root / "src/main.rt"
        self.src.parent.mkdir()
        self.src.write_text("first")
        self.exe = self.root / "out/example"

    def build(self, steps=None, **env):
        result = subprocess.run([sys.executable, DRIVER, "out", "example", "-O3",
            "--extra", f"example={self.src}"], cwd=self.root, env={**self.env, **env},
            capture_output=True, text=True)
        if steps is None:
            self.assertNotEqual(result.returncode, 0)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f", {steps} steps,", result.stdout)
        return result

    def test_directory_aliases_and_cycle(self):
        shared = self.root / "shared"
        shared.mkdir()
        (shared / "mod.rt").write_text("module")
        for alias in ("a", "b"):
            (self.src.parent / alias).symlink_to(shared, target_is_directory=True)
        self.build(4)
        self.build(0)
        loop = shared / "loop"
        loop.symlink_to(self.src.parent, target_is_directory=True)
        self.assertIn("source directory cycle", self.build().stderr)
        self.assertEqual(self.exe.read_bytes(), b"first")
        loop.unlink()
        self.build(0)

    def test_invalid_crate_options_do_not_publish(self):
        self.build(4)
        for options in (["--feature", "typo/on"], ["--feature", "example"],
                        ["--no-debug-assertions", "example/off"], ["--edition", "example/2022"],
                        ["--env", "example/EMPTY"], ["--unknown", "example"]):
            with self.subTest(options=options):
                result = subprocess.run([sys.executable, DRIVER, "out", "example", "-O3",
                    "--extra", f"example={self.src}", *options], cwd=self.root, env=self.env,
                    capture_output=True, text=True)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(options[0], result.stderr)
                self.assertEqual(self.exe.read_bytes(), b"first")
        self.build(0)

    def test_crate_name_is_not_an_input_directory(self):
        # A matching directory under TREE must not be mistaken for an input
        # when the flag value happens to be a crate name.
        (self.root / "example").mkdir()
        command = [sys.executable, DRIVER, "out", "example", "--extra", f"example={self.src}",
                   "--no-debug-assertions", "example"]
        for steps in (3, 0):
            result = subprocess.run(command, cwd=self.root, env=self.env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f", {steps} steps,", result.stdout)
            (self.root / "example/note").write_text("unrelated")

    def test_failed_second_interface_write(self):
        self.build(4)
        out = self.exe.parent
        before = set(out.iterdir())
        self.src.write_text("second")
        self.build(BREAK_INTERFACE="yes")
        key = out / "example.interface.key"
        self.assertEqual(set(out.iterdir()), before - {key})
        self.assertEqual((out / "example.interface").read_bytes(), b"first")
        self.assertEqual((out / "example.codegen-interface").read_bytes(), b"cg:first")
        self.build(4)
        self.assertEqual((out / "example.interface").read_bytes(), b"second")
        self.assertEqual((out / "example.codegen-interface").read_bytes(), b"cg:second")
        self.build(0)

    def test_relative_roots_are_opt_in_and_part_of_the_cache_key(self):
        tree = self.root / "layer"
        tree.mkdir()
        command = [sys.executable, DRIVER, "out", "example", "-O3", "--extra", "example=src/main.rt"]
        for relative, steps in [(False, 4), (True, 2), (True, 0), (False, 2)]:
            with self.subTest(relative=relative, steps=steps):
                expected = "../src/main.rt" if relative else str(self.src.resolve())
                result = subprocess.run(command + (["--relative-roots"] if relative else []),
                                        cwd=self.root, env=dict(self.env, TREE=str(tree), EXPECT_ROOT=expected),
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f", {steps} steps,", result.stdout)
                self.assertEqual(self.exe.read_bytes(), b"first")

    def test_replaced_launcher_updates_embedded_bytes(self):
        launcher = self.root / "launcher.hex"
        launcher.write_bytes(b"first")
        (self.src.parent / launcher.name).symlink_to(launcher)
        self.build(4, EMBED_LAUNCHER="yes")
        self.assertEqual(self.exe.read_bytes(), b"firstfirst")
        self.build(0, EMBED_LAUNCHER="yes")
        old = launcher.stat()
        candidate = launcher.with_suffix(".new")
        candidate.write_bytes(b"other")
        os.utime(candidate, ns=(old.st_atime_ns, old.st_mtime_ns))
        candidate.replace(launcher)
        self.build(4, EMBED_LAUNCHER="yes")
        self.assertEqual(self.exe.read_bytes(), b"firstother")
        self.build(0, EMBED_LAUNCHER="yes")

    def test_compiler_checker_is_a_step_input(self):
        checker = self.root / "libantt_link.dylib"
        self.build(4)
        checker.write_bytes(b"first")
        self.build(4)
        self.build(0)
        old = checker.stat()
        checker.write_bytes(b"other")
        os.utime(checker, ns=(old.st_atime_ns, old.st_mtime_ns))
        self.build(4)
        self.build(0)
        checker.unlink()
        self.build(4)

    def test_checker_change_during_probe(self):
        result = self.build(EDIT_DURING_HELP="yes")
        self.assertIn("changed during --help", result.stderr)
        self.assertFalse(self.exe.exists())
        self.build(4)
        self.build(0)

    def test_checker_change_during_link_keeps_installed_program(self):
        (self.root / "libantt_link.dylib").write_bytes(b"first")
        self.build(4)
        self.src.write_text("again")
        result = self.build(EDIT_CHECKER="yes")
        self.assertIn("inputs changed", result.stderr)
        self.assertEqual(self.exe.read_bytes(), b"first")
        self.build(4)
        self.assertEqual(self.exe.read_bytes(), b"again")
        self.build(0)

    def test_installed_image(self):
        self.build(4)
        self.build(0)
        self.exe.chmod(0o644)
        self.build(0)
        self.assertTrue(os.access(self.exe, os.X_OK))
        self.exe.write_text("damage")
        self.build(1)
        self.assertEqual(self.exe.read_text(), "first")
        self.exe.unlink()
        self.build(1)
        self.src.write_text("second")
        self.build(BREAK_LINK="yes")
        self.assertEqual(self.exe.read_text(), "first")
        self.build(1)
        self.assertEqual(self.exe.read_text(), "second")
        self.build(0)

    def schedule(self, folder, crates, **settings):
        (self.root / "compiler").write_text(SCHEDULE)
        args = [sys.executable, DRIVER, folder, "example", "-O3"]
        for name, deps in crates.items():
            args += ["--extra", f"{name}={self.src}" + "".join("," + dep for dep in deps)]
        return subprocess.run(args, cwd=self.root, env={**self.env, **settings},
                              capture_output=True, text=True, timeout=20)

    def test_waiting_consumers_leave_a_slot_for_independent_work(self):
        for split, jobs in (("", "2"), ("yes", "3")):
            for marker in ("ready", "c.interface"):
                (self.root / marker).unlink(missing_ok=True)
            result = self.schedule("out" + jobs, {"a": [], "b": ["a"], "c": [], "example": ["b", "c"]},
                                   RATTLE_JOBS=jobs, SPLIT=split)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((self.root / "ready").exists())

    def test_failed_object_stops_queued_work_and_preserves_the_executable(self):
        parts = {f"part{i}": [] for i in range(10)}
        self.exe.parent.mkdir()
        self.exe.write_bytes(b"installed")
        result = self.schedule("out", {**parts, "example": list(parts)}, RATTLE_JOBS="3", STOP="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("part0 object: exit 1", result.stdout)
        self.assertFalse((self.root / "part9.object").exists())
        self.assertFalse((self.exe.parent / "part0.object.key").exists())
        self.assertFalse((self.root / "example.link").exists())
        self.assertEqual(self.exe.read_bytes(), b"installed")

    def test_two_workers_cover_odd_and_even_queues(self):
        for count in (4, 5):
            names = [f'part{i}' for i in range(count)]
            args = [sys.executable, DRIVER, f"out{count}", "example", "-O3"]
            for name in names:
                args += ["--extra", f"{name}={self.src}"]
            args += ["--extra", f"example={self.src}," + ",".join(names)]
            for steps in (3 * (count + 1) + 1, 0):
                result = subprocess.run(args, cwd=self.root, env={**self.env, "RATTLE_JOBS": "2"},
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(f", {steps} steps,", result.stdout)
                for name in names:
                    self.assertTrue((self.root / f"out{count}/{name}.object").is_file())

    def test_body_changed_during_object(self):
        # The object saw the original bytes. A concurrent same-size edit
        # with restored mtime must still prevent publication of its key.
        result = self.build(EDIT_BODY="yes")
        self.assertIn("inputs changed", result.stderr)
        self.assertFalse((self.root / "out/example.object.key").exists())
        self.assertFalse(self.exe.exists())
        self.build(3)
        self.assertEqual(self.exe.read_text(), "first")
        self.build(0)

    def test_source_replaced_between_steps(self):
        # With one worker, interface reads "first" and bodies reads "other".
        # The replacement has the same length and modification time.
        result = self.build(EDIT_SOURCE="yes")
        self.assertIn("inputs changed", result.stderr)
        self.assertFalse((self.root / "out/example.interface.key").exists())
        self.assertFalse(self.exe.exists())
        self.build(4)
        self.assertEqual((self.root / "out/example.interface").read_text(), "other")
        self.assertEqual(self.exe.read_text(), "other")
        self.build(0)

    def test_edit_after_source_steps(self):
        for step in ("object", "link"):
            with self.subTest(step=step):
                self.src.write_text("first")
                self.build(4)
                self.src.write_text("again")
                result = self.build(LATE_EDIT=step)
                self.assertIn("inputs changed", result.stderr)
                self.assertEqual(self.exe.read_text(), "first")
                self.assertFalse((self.exe.parent / "example.link.key").exists())
                self.build(4)
                self.assertEqual(self.exe.read_text(), "other")
                self.build(0)

    def test_object_changed_inside_link(self):
        self.build(4)
        self.src.write_text("again")
        result = self.build(EDIT_LINK_INPUT="yes")
        self.assertIn("inputs changed", result.stderr)
        self.assertEqual(self.exe.read_text(), "first")
        self.assertFalse((self.exe.parent / "example.link.key").exists())
        self.build(2)
        self.assertEqual(self.exe.read_text(), "again")
        self.build(0)

    def test_edit_before_cached_link(self):
        self.build(4)
        # Rebuild the same object bytes, so the link itself is a cache hit.
        (self.exe.parent / "example.object.key").unlink()
        result = self.build(LATE_EDIT="object")
        self.assertIn("inputs changed", result.stderr)
        self.assertEqual(self.exe.read_text(), "first")
        self.build(4)
        self.assertEqual(self.exe.read_text(), "other")
        self.build(0)

    def test_restored_body(self):
        self.build(4)
        body = self.root / "out/example.bodies"
        old = body.stat()
        body.write_bytes(b"other")
        os.utime(body, ns=(old.st_atime_ns, old.st_mtime_ns))
        self.build(1)
        self.assertEqual(body.read_text(), "first")
        self.build(0)
        body.unlink()
        self.build(1)
        self.build(0)

    def test_link_does_not_keep_symlink(self):
        self.build(4)
        saved = self.root / "saved"
        self.exe.rename(saved)
        self.exe.symlink_to(saved)
        self.build(1)
        self.assertFalse(self.exe.is_symlink())
        self.assertEqual(self.exe.read_bytes(), saved.read_bytes())
        self.build(0)

    def test_invalid_budget(self):
        for jobs in ("0", "-1", "bad"):
            self.build(RATTLE_JOBS=jobs)
        self.assertFalse(self.exe.exists())

if __name__ == "__main__":
    unittest.main()
