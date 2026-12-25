# SPDX-License-Identifier: Apache-2.0
"""verdict.py FILE.rt: proves a program on the arm64 tree and runs its verdict, which writes the executable.
It needs the standard library's contracts (prove.py contracts std), and proves its crates' theorems if they are missing.
Writes into OUT (default port-macos/build/proved), with the executable named as the file is."""
import os, sys
here = os.path.dirname(os.path.realpath(__file__)); os.chdir(here)
src, = sys.argv[1:]; name = os.path.basename(src).removesuffix('.rt')
sys.path.insert(0, here); sys.argv = ['prove.py', 'none']; __file__ = here + '/prove.py'
exec(open('prove.py').read().split('order=[]')[0])
C[name] = [os.path.realpath(src), 'core', 'os', 'access', 'heap', 'global', 'alloc', 'std']
ck = ['--checked-logic', out + '/logic']
def cons(n): return [w for d in closure(n) for w in ('--contracts', f'{out}/{d}.contracts')]
o = f'{out}/{name}'
for k in ('interface', 'codegen-interface'):
    if run(name, k, [*ifs(name), C[name][0]], f'{o}.{k}'): sys.exit(1)
if run(name, 'contracts', ['--threads', '12', *ck, *L, *ifs(name), *cons(name), '--untracked', C[name][0]], f'{o}.contracts'): sys.exit(1)
if run(name, 'theorem', ['--threads', '12', *ck, *L, *ifs(name), *cons(name), '--contracts', f'{o}.contracts', '--untracked', C[name][0]], f'{o}.theorem'): sys.exit(1)
theorems = [f'{out}/{d}.theorem' for d in closure(name) + [name]]
for d in closure(name):
    if not os.path.exists(f'{out}/{d}.theorem') and run(d, 'theorem', ['--threads', '12', *ck, *L, *ifs(d), *cons(d), '--contracts', f'{out}/{d}.contracts', *unproved(d), *antt('T', d, [('proofs', '')]), '--untracked', C[d][0]], f'{out}/{d}.theorem'): sys.exit(1)
sys.exit(run(name, 'verdict', ['--threads', '12', '--baseline', *ck, *L, *theorems], f'{o}'))
