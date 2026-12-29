#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the compiler and AnTT image actually installed by the native Mac builds."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def check(compiler, artifact):
    library = compiler.with_name("libantt_link.dylib")
    before = digest(compiler), digest(library)
    if before[1] != digest(artifact):
        raise ValueError(f"{library} differs from {artifact}")

    # The native linker emits dyld imports even when there is no nlist symbol table.
    env = {k: v for k, v in os.environ.items() if not k.startswith("DYLD_")}

    def info(option, file):
        return subprocess.check_output(["/usr/bin/dyld_info", "-arch", "arm64", option, file],
                                       text=True, env=env, timeout=30)

    imports = set(re.findall(r"^\s*0x[\da-fA-F]+\s+(\S+)\s+\(from libantt_link\)$",
                             info("-imports", compiler), re.MULTILINE))
    if not imports:
        raise ValueError(f"no AnTT imports found in {compiler}")
    exports = set(re.findall(r"^\s*0x[\da-fA-F]+\s+(\S+)", info("-exports", library), re.MULTILINE))
    if imports - exports:
        raise ValueError(f"{library} lacks " + ", ".join(sorted(imports - exports)))

    run = subprocess.run([compiler, "--version"], env=dict(env, DYLD_PRINT_LIBRARIES="1"),
                         text=True, capture_output=True, timeout=30)
    if run.returncode or not run.stdout.startswith("rattle "):
        raise ValueError(f"{compiler} --version (status {run.returncode}): {run.stdout} {run.stderr[-1024:]}")
    loaded = [Path(line.split("> ", 1)[1]) for line in run.stderr.splitlines()
              if line.startswith("dyld[") and "> " in line and line.endswith("/" + library.name)]
    if len(loaded) != 1 or not library.samefile(loaded[0]):
        raise ValueError(f"expected dyld to load {library}, observed {loaded}")
    if (digest(compiler), digest(library)) != before:
        raise ValueError("installed compiler or checker changed during validation")
    print(f"{compiler}: {len(imports)} AnTT imports checked, compiler {before[0]}, checker {before[1]}",
          file=sys.stderr)


def install(compiler, artifact, source):
    """Replace a single-writer build's final pair, rolling back ordinary failures."""
    library = compiler.with_name("libantt_link.dylib")
    stage = Path(tempfile.mkdtemp(prefix=".install-", dir=compiler.parent))
    recovering = False
    try:
        shutil.copy2(source, stage / compiler.name)
        shutil.copy2(artifact, stage / library.name)
        check(stage / compiler.name, artifact)
        backups = {}
        for path in (library, compiler):
            if path.is_symlink() or path.exists():
                backup = stage / (path.name + ".old")
                os.link(path, backup, follow_symlinks=False)
                backups[path] = backup
        replaced = []
        try:
            for path in (library, compiler):
                os.replace(stage / path.name, path)
                replaced.append(path)
            check(compiler, artifact)
        except BaseException:
            recovering = True
            for path in reversed(replaced):
                if path in backups:
                    os.replace(backups[path], path)
                else:
                    path.unlink()
            recovering = False
            raise
    finally:
        if recovering:
            print(f"native pair recovery failed, check backups in {stage}", file=sys.stderr)
        else:
            shutil.rmtree(stage)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("--install-from", type=Path)
    args = parser.parse_args()
    try:
        if args.install_from:
            install(args.compiler.absolute(), args.artifact, args.install_from)
        else:
            check(args.compiler.absolute(), args.artifact)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"native compiler check failed: {error}")
