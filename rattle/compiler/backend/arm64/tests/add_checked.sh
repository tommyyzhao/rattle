#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Has a compiler with this backend compile `add_checked`, and runs its code on this Mac for every input that its
# contract allows: add_checked.sh COMPILER. It also checks that the words are those that the theorem is about.
set -euo pipefail
compiler=$(realpath "$1"); cd "$(dirname "$0")"; t=$(mktemp -d); trap 'rm -r "$t"' EXIT
"$compiler" object --baseline --crate-name demo --output "$t/demo.o" proved_demo.rt
python3 - "$t" <<'P'
import re, struct, sys
t = sys.argv[1]; b = open(t + "/demo.o", "rb").read(); i = b.index(bytes.fromhex("85801ff8"))
words = struct.unpack("<41I", b[i:i + struct.unpack("<I", b[i - 4:i])[0]])
text = open("../theory/lemmas/AddChecked.antt").read()
listed = re.search(r"add_checked_words distance = \[(.*?)\]", text, re.S)[1].split(",")
if [w.strip() for w in listed] != ["distance" if k == 18 else f"0x{w:08X}" for k, w in enumerate(words)]:
    sys.exit("other words")
print("the compiler writes the words that the theorem is about")
open(t + "/code.s", "w").write(".globl _add_checked\n.p2align 4\n_add_checked:\n" + "".join(f".long {w:#x}\n" for w in words))
P
clang -O1 -o "$t/run" add_checked.c "$t/code.s"; "$t/run"
if [[ -n ${ARM64_WORDS_DIR:-} ]]; then cp "$t/code.s" "$ARM64_WORDS_DIR/add_checked.s"; fi
