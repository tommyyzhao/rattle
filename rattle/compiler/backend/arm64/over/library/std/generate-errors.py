#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""generate-errors.py [--check]: writes src/third_party/llvm_libc/error_texts.rt with macOS's texts for its error numbers.

They are what its C library's `strerror` gives, which clang compiles a program to ask. Linux's file is LLVM libc's, for
Linux's numbers. With --check it only says whether the file is the same."""
import os, subprocess, sys, tempfile
here = os.path.dirname(os.path.realpath(__file__))
target = f"{here}/src/third_party/llvm_libc/error_texts.rt"
program = r'''#include <errno.h>
#include <stdio.h>
#include <string.h>
int main(void) {
  for (int i = 0; i <= ELAST; i++) printf("%s\n", strerror(i));
  return 0;
}
'''
with tempfile.TemporaryDirectory() as folder:
    open(f"{folder}/texts.c", "w").write(program)
    subprocess.run(["clang", "-o", f"{folder}/texts", f"{folder}/texts.c"], check=True)
    texts = subprocess.run([f"{folder}/texts"], capture_output=True, text=True, check=True).stdout.splitlines()
if len(texts) < 100 or any('"' in t or "\\" in t for t in texts): sys.exit("strerror gave something unexpected")
lines = "\n".join(f'        {n} => Some("{text}"),' for n, text in enumerate(texts))
wanted = f'''// SPDX-License-Identifier: Apache-2.0

//! The text of each of macOS's error numbers, as its C library's `strerror` gives it. `generate-errors.py` wrote this
//! file, which keeps the path of Linux's, from LLVM libc.

/// What comes before a number that has no text, as `strerror` writes it.
pub(crate) const UNKNOWN_ERROR: &str = "Unknown error:";

pub(crate) fn error_text(code: i32) -> Option<&'static str> {{
    match code {{
{lines}
        _ => None,
    }}
}}

/// A print that fails panics with one of these. Each is whole, since joining it then would allocate.
macro_rules! failed_print_text {{
    (EIO) => {{ "failed printing to stdout: {texts[5]}" }};
    (EAGAIN) => {{ "failed printing to stdout: {texts[35]}" }};
    (ENOSPC) => {{ "failed printing to stdout: {texts[28]}" }};
    (EPIPE) => {{ "failed printing to stdout: {texts[32]}" }};
}}

pub(crate) use failed_print_text;
'''
old = open(target).read() if os.path.exists(target) else ""
if "--check" in sys.argv:
    print(f"{len(texts)} texts, " + ("the same" if old == wanted else "DIFFERENT")); sys.exit(old != wanted)
open(target, "w").write(wanted); print(f"wrote {len(texts)} texts to {target}")
