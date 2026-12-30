#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare cold compilation, cache misses, repeated builds and runtime on Linux ARM64."""
import argparse
import json
import os
from pathlib import Path
import runpy
import statistics
import subprocess
import sys
import tempfile
import time

port = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(port))


def inputs(name):
    suite = runpy.run_path(str(port / f"test-{name}.py"))
    if name == "rate":
        data, expected = bytearray(), bytearray()
        scale = suite["SCALE"]
        for n, d, limit in suite["cases"]():
            data.extend(f"{n} {d} {limit}\n".encode())
            expected.append(2 if d == 0 or limit > scale else int(n * scale <= d * limit))
        return bytes(data), bytes(expected)
    if name == "term":
        rows, answers, _ = suite["corpus"]()
        extra, more = zip(*suite["index_cases"]())
        return ("\n".join(rows + extra) + "\n").encode(), "".join(f"{v}\n" for v in answers + more).encode()
    data, answers = suite["corpus"]()
    more, extra = suite["corpus"](suite["width_histories"])
    return data + more, answers + extra


def timed(command, data=None, expected=None, cache=""):
    start = time.monotonic()
    timeout = 900 if Path(command[0]).name == "compile-native.sh" else 180
    result = subprocess.run(command, input=data, capture_output=True, timeout=timeout,
                            env=dict(os.environ, RATTLE_OBJECT_CACHE=str(cache)))
    elapsed = time.monotonic() - start
    if result.returncode:
        raise RuntimeError(f"{command} failed: {result.stderr[-1600:]!r}")
    if expected is not None and (result.stdout != expected or result.stderr):
        raise ValueError(f"unexpected result from {command}")
    return round(elapsed * 1000, 2)


def benchmark(args, name, work):
    data, expected = inputs(name)
    src = port / "examples" / name / ("guard.rt" if name == "rate" else "main.rt")
    paths = {"rust": args.refs / (name + "-rust") if args.refs else work / "rust"}
    builds = {}
    trials = {}
    compilers = {}
    if not args.refs:
        if name == "rate":
            rs = src.with_name("reference.rs")
        else:
            for module in ("main", name):
                text = src.with_name(module + ".rt").read_text()
                (work / (module + ".rs")).write_text(
                    text.replace("#[derive(Drop)]\n", "").replace("#[unconfined]\n", ""))
            rs = work / "main.rs"
        target = ["--target", "aarch64-unknown-linux-musl", "-C", "linker=rust-lld"] if args.rust_musl else []
        compilers["rust"] = ["rustc", *target, "--edition=2024", "-O", "-C", "overflow-checks=yes",
                             "-C", "strip=symbols", rs, "-o", paths["rust"]]
        builds["rust"] = timed(compilers["rust"])
    if args.previous:
        paths["previous"] = work / "previous"
        builds["previous"] = timed([args.previous / "compile.sh", "--release", src, paths["previous"]])
    hits = []
    if args.native:
        paths["native"] = work / "native"
        options = [f"--{mode}" for mode in ("release", "separate", "mixed", "strict") if getattr(args, mode)]
        command = [args.kit / "compile-native.sh", *options, src, paths["native"]]
        compilers["native"] = command
        builds["native"] = timed(command)
        original = paths["native"].read_bytes()
        if args.compare_native:
            paths["previous"] = work / "previous"
            compilers["previous"] = [args.compare_native / "compile-native.sh",
                                     *options, src, paths["previous"]]
            builds["previous"] = timed(compilers["previous"])
            if paths["previous"].read_bytes() != original:
                raise ValueError(f"{name}: compiler builds gave different application bytes")
        # Rotate the first compiler each round. Each invocation gets a
        # fresh process and absent output, with the object cache disabled.
        trials = {key: [builds[key]] for key in compilers}
        order = list(compilers)
        for _ in range(1, args.build_trials):
            order = order[1:] + order[:1]
            for key in order:
                paths[key].unlink()
                trials[key].append(timed(compilers[key]))
                if key != "rust" and paths[key].read_bytes() != original:
                    raise ValueError(f"{name}: {key} produced different application bytes")
        for key, values in trials.items():
            builds[key] = statistics.median(values)
        if not options or args.mixed:
            for i in range(2):
                builds[f"native_repeat_{i+1}"] = timed(command)
                if paths["native"].read_bytes() != original:
                    raise ValueError("repeat build changed the native executable")
    else:
        paths["quick"] = work / "quick"
        builds["quick"] = timed([args.kit / "compile.sh", src, paths["quick"]])
        paths["release"] = work / "release"
        command = [args.kit / "compile.sh", "--release", src, paths["release"]]
        builds["release"] = timed(command)
    if (not args.native or args.release or args.separate) and not args.skip_cache:
        target = paths["native" if args.native else "release"]
        cache = work / "cache"
        original = target.read_bytes()
        builds["miss"] = timed(command, cache=cache)
        if target.read_bytes() != original:
            raise ValueError("cache miss changed the executable")
        for i in range(5):
            hits.append(timed(command, cache=cache))
            if target.read_bytes() != original:
                raise ValueError("cache hit changed the executable")
    samples = {k: [] for k in paths}
    for i in range(6):
        for mode in list(paths)[::1 if i % 2 == 0 else -1]:
            samples[mode].append(timed([paths[mode]], data, expected))
    print(json.dumps(dict(name=name, native_release=args.release, separate=args.separate, mixed=args.mixed, strict=args.strict,
                          rust_musl=args.rust_musl, compared_native=bool(args.compare_native),
                          build_ms=builds, build_samples_ms=trials, hits_ms=hits, runs_ms=samples,
                          medians_ms={k: statistics.median(v) for k, v in samples.items()})), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("--build-trials", type=int, default=1,
                        help="rotate native and Rust builds, reporting the median and raw samples")
    parser.add_argument("--native", action="store_true", help="measure the Linux ARM64 compiler")
    reference = parser.add_mutually_exclusive_group()
    reference.add_argument("--previous", type=Path, help="linked kit to compare against")
    reference.add_argument("--compare-native", type=Path,
                           help="time the same build mode with another native kit and require identical bytes")
    parser.add_argument("--refs", type=Path, help="use prebuilt Rust references and skip timing rustc")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--release", action="store_true", help="measure whole-program optimization on the native kit")
    modes.add_argument("--separate", action="store_true", help="use prepared optimized library objects")
    modes.add_argument("--strict", action="store_true", help="use the CLI with -O3 --no-fallback on the application")
    modes.add_argument("--mixed", action="store_true", help="compile only the application at baseline")
    parser.add_argument("--rust-musl", action="store_true", help="build Rust references as in references.sh")
    parser.add_argument("--skip-cache", action="store_true", help="omit cache miss and hit timings")
    args = parser.parse_args()
    if (args.release or args.separate or args.mixed or args.strict) and not args.native:
        parser.error("--release, --separate, --mixed and --strict require --native")
    if args.build_trials < 1 or (args.build_trials > 1 and (not args.native or args.previous)):
        parser.error("use positive --build-trials with --native and without --previous")
    if args.compare_native and not args.native:
        parser.error("--compare-native requires --native")
    if args.refs and args.rust_musl:
        parser.error("choose prebuilt references or compile them with --rust-musl")
    for name in ("rate", "term", "budget"):
        with tempfile.TemporaryDirectory(dir=".") as directory:
            benchmark(args, name, Path(directory).resolve())
