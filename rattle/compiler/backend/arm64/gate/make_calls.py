# SPDX-License-Identifier: Apache-2.0
# Lists the calls of the LLVM port's runtime by Linux's number: make_calls.py > calls.inc
# `gate.c` tells apart those that share a number.
import os, re
here = os.path.dirname(os.path.abspath(__file__))
has = set(re.findall(r"^CALL\((\w+)", open(here + "/../../../../../port-macos/rattle-arm64/src/runtime.c").read(), re.M))
numbers = {}
for name, number in re.findall(r'\("(\w+)",\s*([\d_]+),', open(here + "/../../runtime/src/calls.rt").read()):
    if name in has: numbers.setdefault(int(number), []).append(name)
apart = {16, 45, 54, 55, 72, 288}
for number, names in sorted(numbers.items()):
    if number in apart: continue
    assert len(names) == 1, names
    print(f"[{number}] = (call *)rattle_sys_{names[0]},")
