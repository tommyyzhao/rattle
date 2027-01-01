#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare fresh MIR and diagnostics with and without stored dependency layouts."""
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def cases():
    source = runpy.run_path(str(HERE / "bench-edits.py"))["source"]
    for count in (1, 100, 500):
        for split in (True, False):
            for value in (3, None):
                main, helper = source("rattle", count, value, split)
                files = {"main.rt": main}
                if split:
                    files["steps.rt"] = helper
                yield (count, split, value), files, value is not None
    for script in ("bench-words.py", "invoice_workload.py", "fanout_workload.py"):
        workload = runpy.run_path(str(HERE / script))
        for case, *args, error in workload["edits"](1):
            yield (script, case), workload["sources"]("rattle", *args), error is None


def compare(kit):
    base = [kit / "front", "mir", "--target", "aarch64-linux", "--library-crates",
            "core,os,access,heap,global,alloc,std", "--crate-name", "main",
            "--interface", kit / "core.rti", "--interface", kit / "std.rti",
            "--output"]
    layouts = ["--codegen-interface", kit / "core.rtc", "--codegen-interface", kit / "std.rtc"]
    total = 0
    for label, files, success in cases():
        with tempfile.TemporaryDirectory() as tmp:
            for name, body in files.items():
                (Path(tmp) / name).write_text(body)
            output = Path(tmp) / "check.mir"
            results = []
            for target, extra in (("check.mir", []), ("check.mir", layouts), ("/dev/null", layouts)):
                output.unlink(missing_ok=True)
                p = subprocess.run([*base, target, *extra, "main.rt"], cwd=tmp,
                                   capture_output=True, timeout=90)
                if p.returncode != int(not success) or output.exists() != (success and target == "check.mir"):
                    raise ValueError((label, extra, p.returncode, p.stderr[-500:]))
                results.append((p.stdout, p.stderr, output.read_bytes() if output.exists() else None))
            if results[0][:2] != results[2][:2]:
                raise ValueError(f"{label}: diagnostics differ on discarded output")
            if results[0] != results[1]:
                raise ValueError(f"{label}: diagnostics or MIR differ with stored layouts")
            total += 1
    print(f"{total} fresh MIR and diagnostic comparisons passed")


if __name__ == "__main__":
    compare(Path(sys.argv[1]).resolve())
