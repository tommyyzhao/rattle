#!/bin/bash
# prove-all.sh: proves each crate that upstream has a theorem test for, the standard library and the arm64 backend's own, four at a time.
# A crate whose contracts rest on one that failed is skipped. It takes much of the disk: delete
# port-macos/build/proved/*.theorem.cache after.
cd "$(dirname "$0")"
names=$(python3 -c "
import sys,re,glob,os; sys.argv=['x','none']
__file__='prove.py'; exec(open('prove.py').read().split('order=[]')[0])
up=set()
for f in glob.glob('../../../compiler/**/BUILD.bazel',recursive=True)+glob.glob('../../../library/**/BUILD.bazel',recursive=True):
    for m in re.finditer(r'theorem_test\((.*?)\n\)',open(f).read(),re.S):
        c=re.search(r'crate = \"([^\"]*)\"',m[1])
        if c: up.add(c[1].split(':')[-1] if ':' in c[1] else c[1].split('/')[-1])
want=[n for n in C if n in up or n.startswith('arm64_') or n in ('core','os','access','heap','global','alloc','std','compiler_source','table_listings')]
print(' '.join(want))")
echo "$(echo $names | wc -w) crates"
python3 prove.py iface $names > /dev/null 2>&1 || echo "iface failed"
# CONTRACTS_LOG, if set, keeps the whole output, errors and all.
python3 prove.py contracts $names 2>&1 | tee "${CONTRACTS_LOG:-/dev/null}" | grep -v "exit 0" | cut -c1-200 | grep -Ev "^ |^$|^error|^found|^warning|^ *[0-9]* *[|]|^ *-->"
echo $names | tr ' ' '\n' | xargs -P 4 -I{} sh -c 'python3 prove.py theorem {} 2>&1 | head -1'
