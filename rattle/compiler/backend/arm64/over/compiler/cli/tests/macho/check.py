#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""check.py: has `macho.rt` write programs that call macOS's library, and has macOS itself run them.

A small assembly program is laid out as the linker does it. Some have more code, constants, zeros or functions, since a
file's parts move with those. Each has to start, print, change a variable, find its other memory zero, and get an error
number from macOS. `codesign` has to accept each, which is not enough: it says nothing about whether a file starts."""
import os, re, struct, subprocess, sys, tempfile
here = os.path.dirname(os.path.realpath(__file__)); compiler = os.path.realpath(f"{here}/../../.."); repo = os.path.realpath(f"{here}/" + "../" * 9)
P = 0x4000
SOURCE = """.text
.p2align 2
.space {before}
_start:
  sub sp, sp, #32
  stp x29, x30, [sp]
  adrp x16, table@PAGE
  add x16, x16, table@PAGEOFF
  ldr x16, [x16, #{write}]
  mov x0, #1
  adr x1, text
  mov x2, #3
  blr x16
  adrp x17, data@PAGE
  add x17, x17, data@PAGEOFF
  ldr x9, [x17]
  add x9, x9, #1
  str x9, [x17]
  cmp x9, #42
  b.ne 1f
  adrp x17, zeros@PAGE
  add x17, x17, zeros@PAGEOFF
  ldur x9, [x17, #-8]
  cbnz x9, 1f
  adrp x16, table@PAGE
  add x16, x16, table@PAGEOFF
  ldr x16, [x16, #{close}]
  mov x0, #-1
  blr x16
  cmn w0, #1
  b.ne 1f
  adrp x16, table@PAGE
  add x16, x16, table@PAGEOFF
  ldr x16, [x16, #{error}]
  blr x16
  ldr w0, [x0]
  b 2f
1: mov x0, #99
2: ldp x29, x30, [sp]
  add sp, sp, #32
  ret
text: .ascii "ok\\n"
.space {after}
.data
data: .quad 41
table: .quad 0
zeros: .quad 0
"""
MANY = ["read", "write", "close", "openat", "fstat", "lseek", "pread", "pwrite", "poll", "kqueue", "kevent", "socket", "bind", "listen", "accept", "connect", "mmap", "munmap", "__error"]
# Bytes before the code and after it, bytes of constants, bytes of zeros, functions, and the signature's name.
CASES = [(0, 0, 9, 0, ["write", "close", "__error"], "a"), (0, 0, 0, 1, ["__error", "close", "write"], "a-longer-name.with_dots"),
         (4096, 70000, P, 5 * P, MANY, "m"), (65536, 4, P + 1, 3, MANY, "edge"), (4, 900000, 200000, 1 << 30, MANY, "large")]
pages = lambda n: (n + P - 1) // P * P

def assemble(folder, case):
    before, after, constants, zeros, imports, name = case; at = {n: 8 * i for i, n in enumerate(imports)}
    open(f"{folder}/p.S", "w").write(SOURCE.format(before=before, after=after, write=at["write"], close=at["close"], error=at["__error"]))
    subprocess.run(["clang", "-c", f"{folder}/p.S", "-o", f"{folder}/p.o"], check=True); o = open(f"{folder}/p.o", "rb").read(); at = 32
    for _ in range(struct.unpack_from("<I", o, 16)[0]):
        kind, size = struct.unpack_from("<II", o, at)
        if kind == 0x19: section = struct.unpack_from("<QQIIII", o, at + 72 + 32)
        if kind == 2: symbols = struct.unpack_from("<IIII", o, at + 8)
        at += size
    code = bytearray(o[section[2]:section[2] + section[1]]); names = []
    for k in range(symbols[1]):
        n = struct.unpack_from("<I", o, symbols[0] + 16 * k)[0]; names.append(o[symbols[2] + n:o.index(b"\0", symbols[2] + n)].decode())
    text = pages(max(constants, 1)); data = text + pages(len(code)); size = 8 + zeros; table = data + pages(size)
    for k in range(section[5]):
        a, i = struct.unpack_from("<II", o, section[4] + 8 * k); target = {"data": data, "table": table, "zeros": table}[names[i & 0xFFFFFF]]
        word = struct.unpack_from("<I", code, a)[0]; far = target // 4096 - (text + a) // 4096
        word |= (far & 3) << 29 | (far >> 2 & 0x7FFFF) << 5 if i >> 28 == 3 else target % 4096 << 10
        struct.pack_into("<I", code, a, word)
    return code, text + before, size

inner = lambda f: "\n".join(l for l in open(f"{compiler}/{f}").read().splitlines() if not l.startswith("//!"))
wrong = 0
with tempfile.TemporaryDirectory() as folder:
    program = f"#![dialect(Rust)]\nmod macho {{\n{inner('cli/src/mac/macho.rt')}\n}}\nmod sha256 {{\n{inner('cli/src/mac/sha256.rt')}\n}}\nuse macho::{{Image, Segment}};\nfn main() {{\n"
    for i, case in enumerate(CASES):
        code, entry, size = assemble(folder, case); open(f"{folder}/code{i}", "wb").write(code); names = ", ".join(f'"{n}"' for n in case[4])
        program += f"""    let code = std::fs::read("{folder}/code{i}").unwrap();
    let constants = vec![7u8; {case[2]}];
    let image = Image {{ constants: Segment {{ bytes: &constants, size: {case[2]} }}, code: Segment {{ bytes: &code, size: code.len() as u64 }},
        variables: Segment {{ bytes: &41u64.to_le_bytes(), size: {size} }}, entry: {entry}, imports: &[{names}], library: None, foreign: &[], name: "{case[5]}" }};
    std::fs::write("{folder}/out{i}", &macho::write(&image).unwrap()).unwrap();\n"""
    open(f"{folder}/w.rt", "w").write(program + "}\n")
    subprocess.run([f"{repo}/port-macos/compile.sh", f"{folder}/w.rt", f"{folder}/w"], check=True, stderr=subprocess.PIPE); subprocess.run([f"{folder}/w"], check=True)
    for i, case in enumerate(CASES):
        out = f"{folder}/out{i}"; os.chmod(out, 0o755); ran = subprocess.run([out], capture_output=True)
        signed = subprocess.run(["codesign", "-v", "--strict", out], capture_output=True, text=True)
        if (ran.returncode, ran.stdout) != (9, b"ok\n") or signed.returncode: wrong += 1; print(case[:4], case[5], ran, signed.stderr)
print(f"{len(CASES)} programs, {wrong} wrong"); sys.exit(bool(wrong))
