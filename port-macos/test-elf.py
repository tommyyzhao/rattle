#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise elf.sh's failure and staging behavior without a Linux compiler."""
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest


class ElfSamples(unittest.TestCase):
    def test_staging(self):
        with tempfile.TemporaryDirectory() as folder:
            here = Path(folder) / "sample build"
            tree = here / "build/tree"
            out = here / "build/elf"
            out.mkdir(parents=True)
            samples = tree / "tests/first_programs"
            samples.mkdir(parents=True)
            for name in ("elf.sh", "check_elf.py"):
                shutil.copy(Path(__file__).with_name(name), here)
            compiler = here / "compiler"
            compiler.write_text('''#!/bin/bash
set -eu
[[ "$3" == --target && "$4" == x86_64-linux ]]
cp "$6" "$8"
if [[ -e "$6.fail" ]]; then exit 1; fi
''')
            compiler.chmod(0o755)
            command = ["bash", here / "elf.sh", compiler]
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
            for name in ("a", "b"):
                (samples / name).mkdir()
            old = out / "a"
            old.write_bytes(b"previous")
            valid = bytearray(64)
            valid[:7] = b"\x7fELF\x02\x01\x01"
            struct.pack_into("<HHIQ", valid, 16, 3, 62, 1, 4096)
            (tree / "a").write_bytes(valid)
            arm = valid.copy()
            struct.pack_into("<H", arm, 18, 183)
            for data in (None, b"\xcf\xfa\xed\xfe" + bytes(60), valid[:32], arm):
                if data is not None:
                    (tree / "b").write_bytes(data)
                result = subprocess.run(command, capture_output=True, timeout=10)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(list(out.iterdir()), [old])
                self.assertEqual(old.read_bytes(), b"previous")
            (tree / "b").write_bytes(valid)
            # A failing compiler can leave a plausible file behind.
            fail = tree / "b.fail"
            fail.touch()
            self.assertNotEqual(subprocess.run(command, capture_output=True, timeout=10).returncode, 0)
            self.assertEqual(old.read_bytes(), b"previous")
            self.assertFalse((out / "b").exists())
            fail.unlink()
            subprocess.run(command, check=True, timeout=10)
            for name in ("a", "b"):
                self.assertEqual((out / name).read_bytes(), valid)


if __name__ == "__main__":
    unittest.main()
