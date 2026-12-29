#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""check-o3.py [SUBSTRING] [SHARD/SHARDS]: builds each test program with the generator that is proved and with -O3,
which isn't, runs both, and compares their output and how they end. It needs build/rattle-a64, and no other machine."""
import argparse, glob, os, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import o3_shards
from signal_test import run_signals
here = os.path.dirname(os.path.realpath(__file__)); tests = os.path.realpath(f"{here}/../rattle/tests")
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--allow-skipped", action="store_true")
parser.add_argument("--source-tree", action="store_true", help="bind shard receipts to the complete source directories")
mode = parser.add_mutually_exclusive_group()
mode.add_argument("--record", type=Path, metavar="DIR")
mode.add_argument("--verify", nargs=2, metavar=("DIR", "COUNT"))
parser.add_argument("filters", nargs="*")
args = parser.parse_intermixed_args()
allow_skipped = args.allow_skipped
if (args.record or args.verify) and allow_skipped:
    parser.error("diagnostic runs cannot record or verify shards")
if args.source_tree and not (args.record or args.verify):
    parser.error("--source-tree requires --record or --verify")
selectors = [a for a in args.filters if re.fullmatch(r"\d+/\d+", a)]
substrings = [a for a in args.filters if a not in selectors]
if len(selectors) > 1 or (args.verify and selectors) or len(substrings) > 1:
    parser.error("expected one optional substring and at most one shard selector")
want = substrings[0] if substrings else ""
shard, shards = map(int, (selectors[0] if selectors else "0/1").split("/"))
if shards < 1 or not (0 <= shard < shards):
    sys.exit(f"invalid shard {shard}/{shards}")
def discover():
    kinds = ("library", "language", "programs", "dialect", "panic", "main", "first_programs", "random")
    return sorted(f for kind in kinds for f in glob.glob(f"{tests}/{kind}/**/*.r[ts]", recursive=True)
                  if want in f and ".windows." not in f
                  and re.search(r"^(pub )?(total )?fn main\(\)", Path(f).read_text(errors="replace"), re.M))


inventory = discover()
roots = inventory[shard::shards]
if not roots:
    sys.exit(f"no matching test programs (want={want!r}, shard={shard}/{shards})")


def current_plan(count):
    return o3_shards.plan(Path(here), tests, inventory, want, count, source_tree=args.source_tree)


if args.verify:
    try:
        folder, count = args.verify
        o3_shards.verify(Path(folder), current_plan(int(count)))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"cannot verify shards: {error}")
    print(f"{len(inventory)} programs agreed across {count} shards")
    sys.exit(0)
# What differs from one run to the next, whatever the generator.
VARIES = re.compile(rb"0x[0-9a-f]{6,}|\d+(\.\d+)?(ns|us|ms|s)\b")
# Two threads of it print with no lock, so its bytes come in any order.
IN_ANY_ORDER = "programs/printers/src/main.rt"
SIGNALS = "programs/linux/signals/src/main.rt"

def one(root):
    with tempfile.TemporaryDirectory() as to:
        ends = []
        for level in ("--proved", None):
            exe = f"{to}/{level}"
            b = subprocess.run([f"{here}/compile.sh", *([level] if level else []), root, exe], capture_output=True, text=True, env=ENV)
            if b.returncode: return "skipped" if not ends else "DIFFERS", (b.stderr.strip().splitlines() or ["?"])[0]
            os.makedirs(f"{exe}.d")
            try:
                if os.path.relpath(root, tests) == SIGNALS:
                    # The declared test waits for TERM after printing its readiness line.
                    with open(os.path.join(tests, "programs/linux/signals/output"), "rb") as f:
                        r = run_signals([exe, f"{exe}.d"], f"{exe}.d", f.read())
                else:
                    r = subprocess.run([exe], capture_output=True, stdin=subprocess.DEVNULL, timeout=60, cwd=f"{exe}.d")
            except ValueError as error:
                return "DIFFERS", f"{level or '-O3'}: {error}"
            except subprocess.TimeoutExpired: return "skipped" if not ends else "DIFFERS", "takes over a minute"
            text = bytes(sorted(r.stdout)) if root.endswith(IN_ANY_ORDER) else VARIES.sub(b"", r.stdout)
            ends.append((r.returncode, text, VARIES.sub(b"", r.stderr)))
        return ("same", "") if ends[0] == ends[1] else ("DIFFERS", f"{ends[0][0]} {ends[0][1][-200:]!r} | {ends[1][0]} {ends[1][1][-200:]!r}")

# The library, once. After that no build looks for changes to it, and each has one thread, as there is one build for each
# processor already.
with tempfile.TemporaryDirectory() as to:
    b = subprocess.run([f"{here}/compile.sh", f"{tests}/first_programs/bowling_night/src/main.rt", f"{to}/first"], capture_output=True, text=True)
    if b.returncode: sys.exit(b.stderr.strip()[-2000:] or "compile.sh failed")
ENV = {**os.environ, "THREADS": "1", "IS_FRESH": "1"}
if args.record:
    try:
        run = current_plan(shards)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"cannot plan shards: {error}")
with ThreadPoolExecutor(os.cpu_count()) as pool: results = list(pool.map(one, roots))
for root, (kind, why) in zip(roots, results):
    if kind != "same": print(kind, os.path.relpath(root, tests), why[:400])
counts = {k: sum(r[0] == k for r in results) for k in ("same", "DIFFERS", "skipped")}
print(counts)
if counts["skipped"] and allow_skipped:
    print("DIAGNOSTIC_ONLY: skipped programs present (--allow-skipped)", file=sys.stderr)
if args.record and counts["same"] == len(roots):
    try:
        if inventory != discover() or run != current_plan(shards):
            sys.exit("build or programs changed during shard")
        o3_shards.record(args.record, run, shard, [(os.path.relpath(root, tests), kind)
                                                 for root, (kind, _) in zip(roots, results)])
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"cannot record shard: {error}")
sys.exit(bool(counts["DIFFERS"] or (counts["skipped"] and not allow_skipped)))
