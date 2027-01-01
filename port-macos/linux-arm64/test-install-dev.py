#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise developer installation from a standalone Linux ARM64 kit."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def exercise(source, root):
    def install(name, *options, env=None):
        dest = root / name
        subprocess.run([sys.executable, HERE / "install-cli.py", "--standalone",
                        *options, source, source, dest], check=True, env=env)
        return dest

    native = install("native")
    if subprocess.check_output([native / "dev-check", "--probe"]) != b"rattle-dev-check-v1\n":
        raise ValueError("expected a working static helper")
    shell = install("shell", "--no-dev-check")
    for kit in (native, shell):
        subprocess.run([sys.executable, HERE / "test-dev.py", kit], check=True)

    # A failed linker can leave a partial executable. Never publish it.
    stub = root / "bin"
    stub.mkdir()
    cc = stub / "cc"
    cc.write_text("""#!/bin/sh
while [ "$#" -gt 1 ]; do shift; done
echo incomplete > "$1"
chmod +x "$1"
exit 1
""")
    cc.chmod(0o755)
    fallback = install("fallback", env=dict(os.environ, PATH=f"{stub}:{os.environ['PATH']}"))
    for kit in (shell, fallback):
        if (kit / "dev-check").exists():
            raise ValueError(f"unexpected helper in {kit}")
    print("native, shell-only and failed-link fallback passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        exercise(args.kit.resolve(), Path(tmp))
