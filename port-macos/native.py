#!/usr/bin/env python3
"""native.py FOLDER MAIN [--image LIBRARY] [--extra NAME=ROOT,DEPENDENCY...] [-O3 [--proved]]: builds the crate MAIN of
seed/crates.txt, or one given with --extra, with build/rattle-a64's own generator, as upstream's
rattle/bootstrap/steps.sh does: an interface and an object for each crate, then a link. With --image, the program
calls the functions of that library, which macOS's loader finds where its header says. The executable is
FOLDER/MAIN. RATTLE names another compiler than build/rattle-a64, TARGET another target than aarch64-macos, and TREE other
sources than build/arm64/rattle. RATTLE_JOBS bounds concurrent compiler processes and the main crate's threads. A crate waits only for the interfaces of those
that it depends on. Crates supplied with --extra use the runtime checks and integer cast
semantics of rattle build. Seed crates retain the bootstrap compiler's settings.

Objects are built with --baseline, from source, unless -O3 is given: then each crate's bodies are optimized with
those of all the crates below it, and the code is that of `rattle build -O3`, which has no proof. --proved takes the
proved generator's, which is several times as large and slow.

What a step wrote into FOLDER in an earlier run is kept if the compiler, the options, all that the step reads and what it
wrote are still the same bytes, wherever FOLDER and TREE are. NAME.STEP.key has their hashes. A step reads the files that
its options name, and its crate's `src`."""
import argparse, hashlib, os, stat, subprocess, sys, tempfile, time
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from heapq import heappop, heappush
from threading import Lock
here = os.path.dirname(os.path.realpath(__file__))
compiler, tree = os.path.realpath(os.environ.get("RATTLE", f"{here}/build/rattle-a64")), os.path.realpath(os.environ.get("TREE", f"{here}/build/arm64/rattle"))
target = ["--target", os.environ.get("TARGET", "aarch64-macos")]
try:
    jobs = int(os.environ.get("RATTLE_JOBS", os.cpu_count() or 1))
    if jobs < 1: raise ValueError
except ValueError:
    sys.exit("RATTLE_JOBS must be a positive integer")
parser = argparse.ArgumentParser(allow_abbrev=False)
parser.add_argument("folder", type=os.path.realpath)
parser.add_argument("main")
parser.add_argument("--image", type=os.path.realpath)
parser.add_argument("-O3", action="store_true")
parser.add_argument("--proved", action="store_true")
parser.add_argument("--extra", action="append", default=[], metavar="NAME=ROOT,DEPENDENCY...")
parser.add_argument("--relative-roots", action="store_true",
                    help="pass --extra sources relative to TREE, including in file! and diagnostics")
settings = {
    "--feature": "CRATE/NAME",
    "--edition": "CRATE/YEAR",
    "--env": "CRATE/NAME=VALUE",
    "--no-debug-assertions": "CRATE",
}
for flag, form in settings.items():
    parser.add_argument(flag, action="append", default=[], metavar=form)
args = parser.parse_args()
out, main, image, optimized = args.folder, args.main, args.image, args.O3
generator = [] if args.proved else ["--unproved"]
crates = {line.split()[0]: line.split()[1:] for line in open(f"{here}/seed/crates.txt")}
application = {}
for extra in args.extra:
    name, _, rest = extra.partition("=")
    if not name or not rest or name in application:
        parser.error("expected a distinct --extra NAME=ROOT,DEPENDENCY... for each extra crate")
    root, *needs = rest.split(",")
    root = os.path.realpath(root)
    if args.relative_roots:
        root = os.path.relpath(root, tree)
    crates[name] = [root, *needs]
    application[name] = ["--checks", name, "--lossy-casts", name]

def closure(name, seen):
    for d in crates[name][1:]:
        if d not in seen: closure(d, seen)
    if name not in seen: seen.append(name)
    return seen
order = closure(main, [])
for flag, form in settings.items():
    for value in getattr(args, flag[2:].replace("-", "_")):
        name, sep, item = value.partition("/")
        if (flag == "--no-debug-assertions" and sep
                or flag != "--no-debug-assertions" and not item
                or flag == "--edition" and item not in ("2015", "2018", "2021", "2024")
                or flag == "--env" and ("=" not in item or item.startswith("="))):
            parser.error(f"expected {flag} {form}")
        if name not in application or name not in order:
            parser.error(f"{flag} requires an --extra crate in this build: {name}")
        application[name].extend([flag, value])
# Match bootstrap/steps.sh for explicit compiler identity inputs. Only the
# compiler's own cli crate reads them. Keep them in its source step keys.
if main == "rattle" and "cli" in order and "cli" not in application:
    for key in ("RATTLE_VERSION", "RATTLE_COMMIT"):
        if value := os.environ.get(key):
            application.setdefault("cli", []).extend(["--env", f"cli/{key}={value}"])
os.makedirs(out, exist_ok=True)
failed, ran = [], []

def file_hash(path):
    with open(path, "rb") as file: return hashlib.file_digest(file, "sha256").hexdigest()

def stamp(it):
    return (it.st_dev, it.st_ino, it.st_size, it.st_mtime_ns, it.st_ctime_ns)

class Sources:
    """Keep the first source snapshot across a crate's parallel steps and link."""
    def __init__(self):
        self.lock = Lock()
        self.snapshot = None
        self.changed = False

    @staticmethod
    def scan(path):
        # A module directory can itself be a symlink. Track only ancestors
        # so two different module paths may still share a directory.
        files, ancestors = [], set()
        def visit(folder, info):
            identity = (info.st_dev, info.st_ino)
            if identity in ancestors:
                raise ValueError(f"source directory cycle at {folder}")
            ancestors.add(identity)
            with os.scandir(folder) as entries:
                for entry in entries:
                    item = entry.stat()
                    if stat.S_ISDIR(item.st_mode):
                        visit(entry.path, item)
                    else:
                        files.append((entry.path, stamp(item)))
            ancestors.remove(identity)
        visit(path, os.stat(path))
        return sorted(files)

    def digest(self, path):
        with self.lock:
            snapshot = self.scan(path)
            if snapshot != self.snapshot:
                if self.snapshot is not None:
                    self.changed = True
                rows = [(os.path.relpath(f, path), file_hash(f)) for f, _ in snapshot]
                self.value = hashlib.sha256(repr(rows).encode()).hexdigest()
                self.path = path
                self.snapshot = snapshot
            return self.value

    def unchanged(self):
        return not self.changed and self.snapshot is not None and self.scan(self.path) == self.snapshot

# Only this invocation shares digests. In particular, an output verified by
# its producer is usually an input to several later steps.
digests = {}

def input_hash(path, *, optional=False, refresh=False, sources=None):
    try:
        it = os.stat(path)
    except (OSError, ValueError):
        if optional: return None
        raise
    if stat.S_ISDIR(it.st_mode): return (sources or Sources()).digest(path)
    key = stamp(it)
    if not refresh:
        cached = digests.get(path)
        if cached and cached[0] == key: return cached[1]
    digest = file_hash(path)
    digests[path] = key, digest
    return digest

def compiler_identity():
    # The native compiler loads this checker via @executable_path. It is
    # independent of any --image library linked into the output program.
    checker = os.path.join(os.path.dirname(compiler), "libantt_link.dylib")
    try:
        checker_hash = input_hash(checker)
    except FileNotFoundError:
        checker_hash = None  # Standalone compiler.
    return input_hash(compiler), checker_hash

def run(name, step, *options, codegen=None, sources=None):
    """With `codegen`, the step writes that file too."""
    to, root = f"{out}/{name}.{step}", crates[name][0]
    key, made = f"{to}.key", [to, *([codegen] if codegen else [])]
    if step == "link":
        # The linker writes a staging file. Validate the installed executable,
        # never a leftover staging file from an interrupted link.
        made = [f"{out}/{name}"]
    reads = [os.path.join(tree, os.path.dirname(o) if o == root else o) for o in options]
    # Source steps default to proof assumptions. Extra crates have no verdict.
    # Include the flags in the key without treating crate names as input paths.
    mode = application.get(name, []) if sources is not None else []
    words = [target, mode + [o.replace(out, "") for o in options], bool(codegen)]
    def inputs(scan=None):
        files = [digest for p in reads if (digest := input_hash(p, optional=True, sources=scan)) is not None]
        return hashlib.sha256(repr([words, compiler_identity(), files]).encode()).hexdigest()
    def outputs(): return "".join("\n" + input_hash(f, refresh=True) for f in made)
    def changed(what):
        print(f"{name} {step}: inputs changed during build ({what}), retry", file=sys.stderr)
        failed.append((name, step))
    def check_sources():
        # A source may have changed after its last compile, including on
        # a cache hit. Do this after workers finish, before publishing.
        for crate, scan in source_sets.items():
            if not scan.unchanged():
                changed(crate)
                return False
        if compiler_identity() != initial_compiler:
            changed("compiler or checker")
            return False
        return True
    before = inputs(sources)
    if all(map(os.path.isfile, [key, *made])) and not any(os.path.islink(f) for f in made) and open(key).read() == before + outputs():
        if step == "link": check_sources()
        return
    # Without its key first, so that a run which stops here leaves nothing that the next one would keep.
    if os.path.exists(key): os.remove(key)
    ran.append(to)
    def compile_step(output, *extra):
        result = subprocess.run([compiler, step, "--library-crates", "core,os,access,heap,global,alloc,std",
            "--crate-name", name, "--output", output, *target, *mode, *options, *extra], cwd=tree, capture_output=True, text=True)
        if result.returncode or result.stderr.strip():
            print(f"{name} {step}: exit {result.returncode}\n{result.stderr[-2000:]}", flush=True)
        if result.returncode:
            failed.append((name, step))
            return False
        # Re-read source bytes independently of the initial shared scan.
        if inputs() != before:
            changed("step inputs")
            return False
        return True
    if codegen:
        # A compiler failure must leave both installed interfaces intact.
        # If interrupted between renames, the missing key forces a retry.
        with tempfile.TemporaryDirectory(dir=out) as stage:
            interface, rtc = f"{stage}/{name}.interface", f"{stage}/{name}.rtc"
            if not compile_step(interface, "--codegen-output", rtc): return
            os.replace(interface, to)
            os.replace(rtc, codegen)
    elif not compile_step(to):
        return
    if step == "link":
        if not check_sources(): return
        os.chmod(to, 0o755)
        os.replace(to, made[0])
    with open(key, "w") as file: file.write(before + outputs())

def interfaces(name):
    return [w for d in crates[name][1:] for w in ("--interface", f"{out}/{d}.interface", "--codegen-interface", f"{out}/{d}.codegen-interface")]

# One `interface` step can write both interfaces. An older seed doesn't know the option, and takes a step for each.
initial_compiler = compiler_identity()
usage = subprocess.run([compiler, "--help"], capture_output=True, text=True)
if compiler_identity() != initial_compiler:
    sys.exit("compiler or checker changed during --help, retry")
writes_both = "--codegen-output" in usage.stdout + usage.stderr

def source_step(name, step):
    run(name, step, *interfaces(name), *(["--baseline"] if step == "object" else []), crates[name][0],
        sources=source_sets[name], codegen=f"{out}/{name}.codegen-interface" if step == "interface" and writes_both else None)

def build_sources(pool):
    # Waiting for a dependency must not take a compiler slot. Prefer the
    # original postorder among ready steps, including on single-worker builds.
    headers = ["interface"] if writes_both else ["interface", "codegen-interface"]
    steps = [*headers, "bodies" if optimized else "object"]
    waiting, consumers, ready, running = {}, {name: [] for name in order}, [], {}
    def release(index):
        for rank in range(len(steps)):
            heappush(ready, (index, rank))
    for index, name in enumerate(order):
        deps = crates[name][1:]
        waiting[index] = len(deps) * len(headers)
        for dep in deps:
            consumers[dep].append(index)
        if not deps:
            release(index)
    while ready or running:
        while ready and len(running) < jobs and not failed:
            index, rank = heappop(ready)
            name, step = order[index], steps[rank]
            running[pool.submit(source_step, name, step)] = name, step
        if not running:
            break
        finished, _ = wait(running, return_when=FIRST_COMPLETED)
        for future in finished:
            future.result()
            name, step = running.pop(future)
            if step in headers:
                for index in consumers[name]:
                    waiting[index] -= 1
                    if not waiting[index]:
                        release(index)

started = time.time()
source_sets = {name: Sources() for name in order}
with ThreadPoolExecutor(jobs) as pool:
    build_sources(pool)
if optimized and not failed:
    def optimize(index):
        if failed: return
        name = order[index]
        threads = ["--threads", str(jobs)] if name == main else []
        needs = set(closure(name, []))
        run(name, "object", "-O3", *generator, *threads, f"{out}/{name}.bodies", *[f"{out}/{d}.bodies" for d in order[:index] if d in needs])
    # The largest first, so that none is left to run alone at the end.
    by_size = sorted(range(len(order)), key=lambda index: (order[index] != main, -os.path.getsize(f"{out}/{order[index]}.bodies")))
    # The main crate reads the entire dependency graph. When a budget is
    # requested it can use all workers, so do not overlap it with other crates.
    if "RATTLE_JOBS" in os.environ:
        optimize(by_size.pop(0))
    if not failed and jobs == 2 and "RATTLE_JOBS" in os.environ:
        # Pair the largest remaining crate with small ones. Fixed pairs
        # would leave one worker idle until the larger job finished.
        pending = deque(by_size)
        def drain(take):
            while not failed:
                try:
                    index = take()
                except IndexError:
                    return
                optimize(index)
        with ThreadPoolExecutor(jobs) as pool:
            list(pool.map(drain, (pending.popleft, pending.pop)))
    elif not failed:
        with ThreadPoolExecutor(jobs) as pool: list(pool.map(optimize, by_size))
if failed: sys.exit(f"{len(failed)} steps failed")
run(main, "link", "--unproved", *(["--image", image] if image else []), *[f"{out}/{n}.object" for n in order])
if failed: sys.exit("the link failed")
if not os.access(f"{out}/{main}", os.X_OK): os.chmod(f"{out}/{main}", 0o755)
print(f"{len(order)} crates, {len(ran)} steps, {time.time() - started:.1f} s", flush=True)
