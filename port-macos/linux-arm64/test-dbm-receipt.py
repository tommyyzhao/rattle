#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""A failing process or incomplete report cannot stand in for a rejected proof."""
from pathlib import Path
import runpy
import subprocess
from unittest.mock import patch

driver = runpy.run_path(str(Path(__file__).with_name("verify-dbm-witness.py")))
names = ["checked_add_pos_safe", "checked_add_neg_safe", "signed_diff_telescope", "signed_neg_cycle_unsat"]


def failed(code, summary):
    results = [subprocess.CompletedProcess([], code, f"src/Validated.antt:1:1: error: in `{name}`\n" + summary)
               for name in names]
    with patch("subprocess.run", side_effect=results):
        try:
            driver["controls"](Path("/unused"))
        except ValueError:
            return
    raise AssertionError(f"false rejection credited for exit {code}")


for code in (3, 2, -9, 0, 1):
    failed(code, "")
print("limit, error, signal, inconsistent success and incomplete refusal excluded")

# Simulate an indirect dependency changing without editing the user's tree.
project = driver["LEAVES"]["PROJECT"]
read = Path.read_bytes
checker = Path(__file__)
original = driver["proof_inputs"](checker)
dep = (project / "../../src/Lib.antt").resolve()
with patch.object(Path, "read_bytes", lambda p: read(p) + (b"\n" if p == dep else b"")):
    if driver["proof_inputs"](checker) == original:
        raise AssertionError("unbound Arm64 model")
manifest = dep.parents[1] / "antt-project.json"
with patch.object(Path, "read_bytes", lambda p: read(p).replace(b'"nat"', b'"other"') if p == manifest else read(p)):
    try:
        driver["proof_inputs"](checker)
    except ValueError as error:
        if "native extensions" not in str(error):
            raise
    else:
        raise AssertionError("unexpected native extension accepted")
print("model edit and alternate native extension detected")

refused = ("src/Validated.antt: 17 declaration(s) admitted, 1 rejected, 0 with holes\n"
           "antt-project.json: 1 library checked together: 19 module(s), 1 with errors, "
           "226 declaration(s) admitted, 1 not, in 1.00 s\n")
for code in (0, 2, 3, -9):
    failed(code, refused)
failed(1, refused.replace("1 not,", "2 not,"))
failed(1, refused + refused)
failed(1, refused.replace("0 with holes", "1 with holes"))
accepted = ("src/Validated.antt: 18 declaration(s) admitted, 0 rejected, 0 with holes\n"
            "antt-project.json: 1 library checked together: 19 module(s), "
            "227 declaration(s) admitted, 0 not, in 1.00 s\n")
for output in (accepted + accepted, accepted.replace("0 not,", "10 not,"),
               accepted.replace("227 declaration", "1 declaration")):
    with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, output)):
        try:
            driver["LEAVES"]["check_module"](checker, driver["MODULE"], 18)
        except ValueError:
            continue
        raise AssertionError("accepted inconsistent summary")
print("duplicate, mismatched, incomplete and contradictory reports rejected")
