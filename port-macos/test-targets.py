#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check unsupported-target diagnostics without linking or running target code."""
import os
from pathlib import Path
import subprocess
import tempfile


here = Path(__file__).resolve().parent
compiler = Path(os.environ.get("RATTLE", here / "build/rattle-a64")).resolve()
errors = here.parent / "rattle/tests/language/errors"
reference = (errors / "target.stderr").read_bytes()

with tempfile.TemporaryDirectory() as work:
    for target in ("x86_64-linux", "x86_64-windows", "aarch64-macos"):
        # The fixture declares no supported targets. No target-specific std is needed.
        result = subprocess.run(
            [compiler, "object", "--baseline", "--target", target, "--crate-name", "app",
             "--library-crates", "app", "--output", Path(work) / "app.o", "target.rt"],
            cwd=errors, capture_output=True, timeout=20)
        expected = reference.replace(b"x86_64-linux", target.encode())
        if result.returncode != 1 or result.stdout or result.stderr != expected:
            raise ValueError(f"{target}: expected rejection with matching guidance, "
                             f"got {result.returncode}, {result.stdout!r}, {result.stderr!r}")
        print(f"{target}: unsupported target and suggested addition matched")
