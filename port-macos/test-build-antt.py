#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the checker build driver on macOS with a small local Rust dependency."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parent


@unittest.skipUnless(sys.platform == "darwin", "requires the macOS linker")
class BuildChecker(unittest.TestCase):
    def test_locked_path_dependency(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            driver = root / "build-antt.py"
            shutil.copyfile(HERE / driver.name, driver)
            crate = root / "antt-link"
            dep = root / "dependency"
            (dep / "src").mkdir(parents=True)
            (crate / "src").mkdir(parents=True)
            (crate / "facade").symlink_to("../dependency", target_is_directory=True)
            shutil.copyfile(HERE / "antt-link/rust-toolchain.toml", crate / "rust-toolchain.toml")
            (crate / "Cargo.toml").write_text(
                '[package]\nname = "antt-link"\nversion = "0.1.0"\nedition = "2024"\n'
                '[lib]\ncrate-type = ["staticlib"]\n[dependencies]\nfacade = { path = "facade" }\n'
                '[workspace]\nexclude = ["facade"]\n')
            (dep / "Cargo.toml").write_text(
                '[package]\nname = "facade"\nversion = "0.1.0"\nedition = "2024"\n[workspace]\n')
            # Exercise the C preprocessor that supplies mimalloc's version date.
            (dep / "clock.c").write_text('__DATE__ " " __TIME__\n')
            (dep / "build.rs").write_text(
                'fn main() {\n'
                '    let out = std::process::Command::new("clang")\n'
                '        .args(["-E", "-P", "clock.c"]).output().unwrap();\n'
                '    assert!(out.status.success());\n'
                '    assert_eq!(String::from_utf8(out.stdout).unwrap().trim(),\n'
                '               r#""Jan  1 1970" " " "00:00:00""#);\n'
                '}\n')
            (crate / "src/lib.rs").write_text(
                '#[unsafe(no_mangle)] pub extern "C" fn sample(x: i32) -> i32 { facade::sample(x) }\n')
            source = dep / "src/lib.rs"
            source.write_text('#[inline(never)] pub fn sample(x: i32) -> i32 { x + file!().len() as i32 }\n')
            target = root / "custom output"
            env = dict(os.environ, CARGO_NET_OFFLINE="true", CARGO_TARGET_DIR=str(target))
            subprocess.run(["cargo", "generate-lockfile"], cwd=crate, env=env, check=True)
            old = crate / "target/release/libantt_link.dylib"
            old.parent.mkdir(parents=True)
            old.write_bytes(b"stale")

            def build():
                return Path(subprocess.check_output([sys.executable, driver], env=env, text=True).strip())

            first = build()
            self.assertTrue(first.is_relative_to(target))
            self.assertEqual(build(), first)
            original = first.read_bytes()
            self.assertNotIn(bytes(root), original)
            # A different checkout path and a fresh Cargo directory, including
            # the copied path dependency and the stale default library.
            other = root / "a second checkout"
            shutil.copytree(crate, other / "antt-link", symlinks=True)
            shutil.copytree(dep, other / "dependency")
            shutil.copyfile(driver, other / driver.name)
            independent = dict(env, CARGO_TARGET_DIR=str(other / "empty target"),
                               SOURCE_DATE_EPOCH="86400")
            path = subprocess.check_output([sys.executable, other / driver.name], env=independent, text=True)
            rebuilt = Path(path.strip())
            self.assertTrue(rebuilt.is_relative_to(other))
            self.assertEqual(rebuilt.read_bytes(), original)
            source.write_text("pub fn sample(x: i32) -> i32 { x + 22 }\n")
            self.assertNotEqual(build().read_bytes(), original)
            self.assertEqual(old.read_bytes(), b"stale")
            (crate / "Cargo.lock").unlink()
            result = subprocess.run([sys.executable, driver], env=env, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"--locked", result.stderr)
            self.assertEqual(result.stdout, b"")
            self.assertFalse((crate / "Cargo.lock").exists())


if __name__ == "__main__":
    unittest.main()
