#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""check.py ANTT: compares the words of `src/macos.rt` with what clang makes of the same assembly.

`macos::routine` and `macos::call` are proved to write these constants in this order (`specs/Macos.antt`), so this
checks what they write: each program's routine, for each function of the table, and each call of the runtime's own.
Run it in the laid out logic/macos/calls, whose table says how each function is called."""
import os, re, struct, subprocess, sys, tempfile
here = os.path.dirname(os.path.realpath(__file__)); antt = os.path.abspath(sys.argv[1])
source = open(f"{here}/../../src/macos.rt").read()
def const(name):
    body = re.search(rf"const {name}: &\[u32\] = &\[(.*?)\];", source, re.S)[1]
    return [int(w.replace("_", ""), 16) for w in re.findall(r"0x[0-9A-Fa-f_]+", re.sub(r"//[^\n]*", "", body))]
W = {n: const(n) for n in "SAVE ARGUMENTS RESTORE IF_FAILED READ_ERROR SIGN_EXTEND NEGATE_STATUS ENTER AFTER_TWO AFTER_THREE ZERO_EXTEND LEAVE".split()}
# `LoadAddress(R11)` of the table, as the assembler writes it, with its distance still 0, then the slot's load and the
# call, whose words `call_slot` has.
last = re.search(r"raw\(asm, &\[(0x[0-9A-F_]+) \+ slot \* 1024, (0x[0-9A-F_]+)\]\)", source)
table_call = lambda slot: [0x1000_00B0, 0x9800_0071, 0x8B11_020B, 0x1400_0002, 0,
                           int(last[1].replace("_", ""), 16) + slot * 1024, int(last[2].replace("_", ""), 16)]
reads_error = lambda: W["IF_FAILED"] + table_call(0) + W["READ_ERROR"]
text = " ".join(subprocess.run([antt, "nf", "--whole", "src/Calls.antt", "rows"], capture_output=True, text=True, check=True).stdout.split())
rows = [(re.match(r'"(\w+)"', r)[1], re.search(r'symbol = "(\w+)"', r)[1], re.search(r"fixed = (?:none|some (\d+))", r)[1],
         re.search(r"result = [\w.]*\b(\w+);", r)[1]) for r in re.split(r"record \{name = ", text)[1:]]
if len(rows) < 60: sys.exit(f"read only {len(rows)} rows")
ANSWER = {"wide": "Long", "small": "Int", "zero": "Int", "unsigned": "Unsigned"}
calls = open(f"{here}/../../src/macos/calls.rt").read()
slot_of = {name: int(slot) for name, slot in re.findall(r'\("(\w+)", (\d+), \d+, Answer::\w+\)', calls)}
HOSTS = dict(re.findall(r"Host::(\w+) => \((\d+), Kind::(\w+)\)", source) and
             [(h, (int(s), k)) for h, s, k in re.findall(r"Host::(\w+) => \((\d+), Kind::(\w+)\)", source)])

# What `routine` and `call` write, from the constants, in their order.
def ours_routine(slot, fixed, answer):
    words = W["ENTER"] + {"2": W["AFTER_TWO"], "3": W["AFTER_THREE"]}.get(fixed, []) + table_call(slot)
    words += {"Long": reads_error(), "Int": W["SIGN_EXTEND"] + reads_error(), "Unsigned": W["ZERO_EXTEND"]}[answer]
    return words + W["LEAVE"]
def ours_host(slot, kind):
    answer = {"Wide": reads_error(), "Narrow": W["SIGN_EXTEND"] + reads_error(), "Status": W["NEGATE_STATUS"], "Ignored": []}[kind]
    return W["SAVE"] + W["ARGUMENTS"] + table_call(slot) + answer + W["RESTORE"]

# The same in assembly, as clang reads it.
call = lambda n: f"adr x16, 3f\nldrsw x17, 2f\nadd x11, x16, x17\nb 3f\n2: .word 0\n3:\nldr x16, [x11, #{8 * n}]\nblr x16\n"
error = "cmn x0, #1\nb.ne 1f\n" + call(0) + "ldrsw x0, [x0]\nneg x0, x0\n1:\n"
def their_routine(slot, fixed, answer):
    text = "str x16, [sp, #-96]!\nstr x3, [sp, #32]\nstr x4, [sp, #40]\nstr x5, [sp, #48]\nstr x12, [sp, #56]\nstr x13, [sp, #64]\nstr x14, [sp, #72]\nstr x15, [sp, #80]\n"
    text += "mov x3, x1\nmov x0, x7\nmov x1, x6\nmov x4, x8\nmov x5, x9\n"
    text += {"2": "str x2, [sp]\nstr x3, [sp, #8]\n", "3": "str x3, [sp]\nstr x4, [sp, #8]\n"}.get(fixed, "") + call(slot)
    text += {"Long": error, "Int": "sxtw x0, w0\n" + error, "Unsigned": "mov w0, w0\n"}[answer]
    return text + "ldr x3, [sp, #32]\nldr x4, [sp, #40]\nldr x5, [sp, #48]\nldr x12, [sp, #56]\nldr x13, [sp, #64]\nldr x14, [sp, #72]\nldr x15, [sp, #80]\nldr x16, [sp], #96\nldr x30, [x4], #8\nret\n"
def their_host(slot, kind):
    text = "str x2, [sp, #-128]!\nstr x3, [sp, #8]\nstr x4, [sp, #16]\nstr x5, [sp, #24]\nstr x6, [sp, #32]\nstr x7, [sp, #40]\nstr x8, [sp, #48]\nstr x9, [sp, #56]\nstr x10, [sp, #64]\nstr x12, [sp, #72]\nstr x13, [sp, #80]\nstr x14, [sp, #88]\nstr x15, [sp, #96]\nstr x30, [sp, #104]\nmrs x16, nzcv\nstr x16, [sp, #112]\n"
    text += "mov x0, x7\nmov x1, x6\nmov x3, x10\nmov x4, x8\nmov x5, x9\n" + call(slot)
    text += {"Wide": error, "Narrow": "sxtw x0, w0\n" + error, "Status": "sxtw x0, w0\nneg x0, x0\n", "Ignored": ""}[kind]
    return text + "ldr x16, [sp, #112]\nmsr nzcv, x16\nldr x3, [sp, #8]\nldr x4, [sp, #16]\nldr x5, [sp, #24]\nldr x6, [sp, #32]\nldr x7, [sp, #40]\nldr x8, [sp, #48]\nldr x9, [sp, #56]\nldr x10, [sp, #64]\nldr x12, [sp, #72]\nldr x13, [sp, #80]\nldr x14, [sp, #88]\nldr x15, [sp, #96]\nldr x30, [sp, #104]\nldr x2, [sp], #128\n"

cases = [(f"{n}", ours_routine(slot_of[n], f, ANSWER[r]), their_routine(slot_of[n], f, ANSWER[r])) for n, _, f, r in rows]
cases += [(f"Host::{h}", ours_host(s, k), their_host(s, k)) for h, (s, k) in HOSTS.items()]
with tempfile.TemporaryDirectory() as folder:
    open(f"{folder}/w.s", "w").write(".text\n" + "".join(t + "udf #0xffff\n" for _, _, t in cases) + ".data\ntable: .quad 0\n")
    subprocess.run(["clang", "-c", f"{folder}/w.s", "-o", f"{folder}/w.o"], check=True)
    data = open(f"{folder}/w.o", "rb").read(); at = 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        kind, size = struct.unpack_from("<II", data, at)
        if kind == 0x19: start, length = struct.unpack_from("<I", data, at + 72 + 48)[0], struct.unpack_from("<Q", data, at + 72 + 40)[0]
        at += size
code = list(struct.unpack_from(f"<{length // 4}I", data, start)); theirs = [[]]
for word in code: theirs.append([]) if word == 0xFFFF else theirs[-1].append(word)
wrong = 0
for (name, ours, _), want in zip(cases, theirs):
    if ours != want: wrong += 1; print(name, [(i, hex(a), hex(b)) for i, (a, b) in enumerate(zip(ours, want)) if a != b][:4], len(ours), len(want))
print(f"{len(rows)} routines and {len(HOSTS)} of the runtime's calls, {sum(map(len, theirs))} words, {wrong} wrong")
sys.exit(bool(wrong or len(HOSTS) != 14 or len(slot_of) != len(rows)))
