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
    timeout = 900 if "--release" in command and Path(command[0]).name == "compile-native.sh" else 180
    result = subprocess.run(command, input=data, capture_output=True, timeout=timeout, check=True,
                            env=dict(os.environ, RATTLE_OBJECT_CACHE=str(cache)))
    elapsed = time.monotonic() - start
    if expected is not None and (result.stdout != expected or result.stderr):
        raise ValueError(f"unexpected result from {command}")
    return round(elapsed * 1000, 2)


def benchmark(args, name, work):
    data, expected = inputs(name)
    src = port / "examples" / name / ("guard.rt" if name == "rate" else "main.rt")
    paths = {"rust": args.refs / (name + "-rust") if args.refs else work / "rust"}
    builds = {}
    if not args.refs:
        if name == "rate":
            rs = src.with_name("reference.rs")
        else:
            for module in ("main", name):
                text = src.with_name(module + ".rt").read_text()
                (work / (module + ".rs")).write_text(
                    text.replace("#[derive(Drop)]\n", "").replace("#[unconfined]\n", ""))
            rs = work / "main.rs"
        builds["rust"] = timed(["rustc", "--edition=2024", "-O", "-C", "overflow-checks=yes",
                               "-C", "strip=symbols", rs, "-o", paths["rust"]])
    if args.previous:
        paths["previous"] = work / "previous"
        builds["previous"] = timed([args.previous / "compile.sh", "--release", src, paths["previous"]])
    hits = []
    if args.native:
        paths["native"] = work / "native"
        command = [args.kit / "compile-native.sh", *(["--release"] if args.release else []), src, paths["native"]]
        builds["native"] = timed(command)
        original = paths["native"].read_bytes()
        if not args.release:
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
    if not args.native or args.release:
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
    print(json.dumps(dict(name=name, native_release=args.release, build_ms=builds, hits_ms=hits, runs_ms=samples,
                          medians_ms={k: statistics.median(v) for k, v in samples.items()})), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("--native", action="store_true", help="measure the freestanding compiler")
    parser.add_argument("--previous", type=Path, help="linked kit to compare against")
    parser.add_argument("--refs", type=Path, help="use prebuilt Rust references and skip timing rustc")
    parser.add_argument("--release", action="store_true", help="measure whole-program optimization on the native kit")
    args = parser.parse_args()
    if args.release and not args.native:
        parser.error("--release requires --native")
    for name in ("rate", "term", "budget"):
        with tempfile.TemporaryDirectory(dir=".") as directory:
            benchmark(args, name, Path(directory).resolve())
