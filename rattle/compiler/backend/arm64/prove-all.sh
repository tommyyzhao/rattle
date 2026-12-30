#!/bin/bash
# prove-all.sh: proves each crate that upstream has a theorem test for, the standard library and the arm64 backend's own, up to four at a time by default.
# A crate whose contracts rest on one that failed is skipped. It takes much of the disk: delete
# port-macos/build/proved/*.theorem.cache after.
set -eo pipefail
cd "$(dirname "$0")"
jobs=${RATTLE_JOBS-4}
[[ $jobs =~ ^[1-9][0-9]*$ ]] || { echo "RATTLE_JOBS must be a positive integer" >&2; exit 2; }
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
[ -n "$names" ] || { echo "no proof targets" >&2; exit 1; }
echo "$(echo $names | wc -w) crates"
python3 prove.py iface $names | awk '!/ iface exit 0/ && !/ (interface|codegen-interface) exit 0/'
# Record failure even when the summary filter itself succeeds.
status=0
python3 prove.py contracts $names 2>&1 | tee "${CONTRACTS_LOG:-/dev/null}" | awk '/ contracts (exit [^0]|skipped)/ {print substr($0,1,200)}' || status=1
# Preserve crashes and nonzero exits, including failures after the first
# status line. One driver shares the source layout across theorem workers.
python3 prove.py theorems $names || status=1
exit "$status"
