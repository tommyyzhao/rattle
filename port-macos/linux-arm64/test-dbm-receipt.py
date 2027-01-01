#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""A failing process or incomplete report cannot stand in for a rejected proof."""
from pathlib import Path
import runpy
import subprocess
import tempfile
from unittest.mock import patch

driver = runpy.run_path(str(Path(__file__).with_name("verify-dbm-witness.py")))
names = ["checked_add_pos_safe", "checked_add_neg_safe", "signed_diff_telescope", "signed_neg_cycle_unsat"]


def failed(code, summary):
    results = [subprocess.CompletedProcess([], code, f"src/Validated.antt:1:1: NoProofFound: in `{name}`: mismatch\n" + summary)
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

# Failure to launch or finish must escape the mutation harness intact.
with tempfile.TemporaryDirectory() as directory:
    missing = Path(directory).resolve() / "missing-antt"
    try:
        driver["controls"](missing)
    except FileNotFoundError as error:
        if Path(error.filename) != missing:
            raise
    else:
        raise AssertionError("missing checker credited as a refusal")

timeout = subprocess.TimeoutExpired(["antt", "check"], 240)
with patch("subprocess.run", side_effect=timeout):
    try:
        driver["controls"](missing)
    except subprocess.TimeoutExpired as error:
        if error is not timeout:
            raise
    else:
        raise AssertionError("checker timeout credited as a refusal")
print("missing checker and timeout propagated")

# Simulate an indirect dependency changing without editing the user's tree.
project = driver["LEAVES"]["PROJECT"]
read = Path.read_bytes
checker = Path(__file__)
original = driver["proof_inputs"](checker)
policy = checker.with_name("validate-leaves.py").resolve()
with patch.object(Path, "read_bytes", lambda p: read(p) + (b"\n" if p.resolve() == policy else b"")):
    if driver["proof_inputs"](checker) == original:
        raise AssertionError("unbound refusal policy")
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


def attribution(diagnostic, should_pass):
    with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 1, diagnostic + refused)):
        try:
            driver["LEAVES"]["expect_rejection"](checker, driver["MODULE"], 18, "wanted")
        except ValueError:
            if should_pass:
                raise
        else:
            if not should_pass:
                raise AssertionError(f"misattributed rejection: {diagnostic}")


primary = "src/Validated.antt:12:7: NoProofFound: in `wanted`: mismatch\n"
other = primary.replace("wanted", "other")
attribution(primary, True)
attribution("x" * 3000 + "\n" + primary, True)
attribution("src/Validated.antt:12:7: TypeMismatch: bad value (in `wanted`)\n", True)
attribution(primary.replace("Validated", "Other"), False)
attribution(primary.replace("NoProofFound", "note"), False)
attribution(primary.replace("NoProofFound", "ResourceLimit"), False)
attribution(other + primary, False)
attribution(other + "  while in `wanted`\n", False)
attribution(other.replace("mismatch", "mismatch (in `wanted`)"), False)
print("primary diagnostic attribution controls passed")

# Boolean branch tests alone cannot distinguish UXTB from a wider extension.
BYTE_COMPARE = """from Arm64.Decode use decode, decode_more
from Arm64.Richer use decode_richer
from Arm64.Execute use Machine, execute
from Arm64.State use reg
from Prim.Native.Nat use ℕ, ◌%◌
from native.Bool use eqb
from std.Option use none, some
from std.Path use refl, ◌≡◌

pub cmp : (s : Machine) →
    elim (decode 0x6B21029F) [
      none ↦ (some s ≡ none)
      | some i ↦ (execute i s).registers.z ≡ eqb (reg s.registers 20 % 4294967296) (reg s.registers 1 % 256)
    ]
unfolding decode decode_more decode_richer
cmp s = grind_qf

pub no_sp : decode 0x6B2103FF ≡ none
unfolding decode decode_more decode_richer
no_sp = refl

pub no_shift : decode 0x6B21069F ≡ none
unfolding decode decode_more decode_richer
no_shift = refl
"""

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checker", type=Path, help="also check the ARM64 UXTB model")
    args = parser.parse_args()
    if args.checker:
        driver["LEAVES"]["check_module"](args.checker.resolve(), BYTE_COMPARE, 3)
        print("arbitrary byte comparison and excluded SP/shift forms passed")
