# SPDX-License-Identifier: Apache-2.0
"""verdict.py FILE.rt: proves a program on the arm64 tree and runs its verdict, which writes the executable.
It needs the standard library's contracts (prove.py contracts std), and proves its crates' theorems if they are missing.
Writes into OUT (default port-macos/build/proved), with the executable named as the file is."""
import os, sys
src, = sys.argv[1:]
here = os.path.dirname(os.path.realpath(__file__))
os.chdir(here)
sys.path.insert(0, here)
from prove import C, L, ck, closure, cons, ifs, out, run, theorem, threads

name = os.path.basename(src).removesuffix('.rt')
C[name] = [os.path.realpath(src), 'core', 'os', 'access', 'heap', 'global', 'alloc', 'std']
common = ['--threads', threads, *ck, *L]
o = f'{out}/{name}'
for k in ('interface', 'codegen-interface'):
    if run(name, k, [*ifs(name), C[name][0]], f'{o}.{k}'): sys.exit(1)
if run(name, 'contracts', [*common, *ifs(name), *cons(name), '--untracked', C[name][0]], f'{o}.contracts'): sys.exit(1)
if run(name, 'theorem', [*common, *ifs(name), *cons(name), '--contracts', f'{o}.contracts', '--untracked', C[name][0]], f'{o}.theorem'): sys.exit(1)
theorems = [f'{out}/{d}.theorem' for d in closure(name) + [name]]
for d in closure(name):
    if not os.path.isfile(f'{out}/{d}.theorem') and theorem(d): sys.exit(1)
sys.exit(run(name, 'verdict', [*common, '--baseline', *theorems], o))
