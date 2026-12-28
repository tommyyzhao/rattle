#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check signed incremental executables after edits. Run compile.sh once to populate build/std."""
import os
from pathlib import Path
import select
import subprocess
import tempfile

here = Path(__file__).resolve().parent
compiler = Path(os.environ.get("RATTLE", here / "build/rattle-a64")).resolve()
std = here / "build/std"
crates = "core,os,access,global,alloc,heap,std"
original = (here / "examples/replay/replay.rt").read_text()
changed = original.replace('println!("completed")', 'println!("done")')
broken = changed.replace('println!("done")', 'println!(123)')
sample = b"S1S2S3\nS1F2\nC1\n"


def run(folder, flags):
    src = folder / "replay.rt"
    exe = folder / "replay"
    clean = folder / "clean"
    args = [compiler, "build", "--unproved", "--target", "aarch64-macos", *flags,
            "--threads", "2", "--library-crates", crates, "--crate-name", "replay"]
    inputs = [f"{name}={std}/{name}.rti" for name in crates.split(",")]
    inputs.append(f"replay={src},{crates}")
    command = [*args, "--incremental", "--output", exe, *inputs]
    if flags == ["--baseline"] and "RATTLE" not in os.environ:
        command = [here / "compile.sh", "--incremental", src, exe]
    src.write_text(original)
    with tempfile.TemporaryFile() as errors, subprocess.Popen(
        command,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
    ) as daemon:
        try:
            for i, source in enumerate([original, None, changed, broken, changed, original]):
                if i:
                    if source is not None:
                        src.write_text(source)
                    daemon.stdin.write(b"\n")
                    daemon.stdin.flush()
                assert select.select([daemon.stdout], [], [], 30)[0], "build timed out"
                status = daemon.stdout.readline()
                if source == broken:
                    assert status == b"failed\n" and not exe.exists(), status
                    continue
                assert status == b"ok\n", status
                subprocess.run(["codesign", "-v", exe], check=True)
                subprocess.run([*args, "--output", clean, *inputs], check=True, timeout=30, stderr=errors)
                expected = subprocess.check_output([clean], input=sample, timeout=10)
                assert expected.splitlines()[0] == (b"done" if source == changed else b"completed")
                assert subprocess.check_output([exe], input=sample, timeout=10) == expected
            daemon.stdin.close()
            assert daemon.wait(timeout=10) == 0
            assert not list(folder.glob("*.partial"))
        except BaseException:
            daemon.kill()
            daemon.wait()
            errors.seek(0)
            print(errors.read().decode(errors="replace"))
            raise


if __name__ == "__main__":
    for flags in (["--baseline"], []):
        with tempfile.TemporaryDirectory() as tmp:
            run(Path(tmp), flags)
        print(f"{flags or 'default'} incremental edits, failure, repair and revert passed")
