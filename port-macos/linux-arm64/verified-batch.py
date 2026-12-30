#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check core once, then prove and build independent exact-source programs."""
import argparse
from pathlib import Path
import re
import runpy
import tempfile

import verified_call
from host_id import compiler_id
from verified import (CRATE, HERE, LEAVES, build, machine_modules, prepare, publish,
                      read_compact, word_candidate)


def inputs(paths, reader):
    sources = {}
    for path in paths:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9-]*\.rt", path.name) or path.stem in sources:
            raise ValueError("expected distinct simple .rt filenames")
        sources[path.stem] = reader(path.read_bytes())
    if not sources:
        raise ValueError("no input programs")
    return sources


def compact_input(source):
    # Route only by the original source. Both parsers consume the entire
    # declaration sequence before a compiler or candidate is consulted.
    raw = re.sub(r"\A(?://[^\n]*\n)*", "", source.decode()).strip()
    first = LEAVES["FUNCTION"].match(raw)
    if first and raw[first.end():].strip():
        helper, name, _, _, _, combined, _ = verified_call.parse(source)
        return source, combined, (name, helper)
    return source, prepare(source), None


def compact_batch(checker, kit, paths, destination, *, replay=False):
    """Validate the final ELFs in one checker process, without the Rattle proof host."""
    sources = inputs(paths, compact_input)
    if replay:
        if destination.is_symlink() or {p.name for p in destination.iterdir()} != sources.keys():
            raise ValueError("unexpected compact batch contents")
    elif destination.exists() or destination.is_symlink():
        raise ValueError("choose a new output directory")
    with tempfile.TemporaryDirectory(dir=None if replay else destination.parent) as tmp:
        work = Path(tmp).resolve()
        modules = {}
        pending = {}
        for i, (name, (source, combined, call)) in enumerate(sources.items()):
            if replay:
                files = (verified_call.read_bundle(source, destination / name, compact=True)
                         if call else read_compact(source, destination / name))
            else:
                case = work / str(i)
                case.mkdir()
                path = case / f"{CRATE}.rt"
                path.write_bytes(combined)
                candidate = case / "candidate"
                files = (verified_call.call_candidate(kit, path, candidate, source, *call)
                         if call else word_candidate(kit, path, candidate, source, combined))
                pending[name] = ({k: files[k] for k in ("program", "function.rt")}, candidate)
            modules.update(verified_call.machine_modules(files, prefix=f"Case{i}") if call
                           else machine_modules(files, exact=True, prefix=f"Case{i}"))
        LEAVES["check_modules"](checker, modules)
        if not replay:
            # Publish immutable snapshots only after the entire batch passes.
            outputs = work / "outputs"
            outputs.mkdir()
            for name, (files, candidate) in pending.items():
                publish(files, outputs / name, candidate)
            if destination.exists() or destination.is_symlink():
                raise ValueError("choose a new output directory")
            outputs.rename(destination)
    print(f"checked {len(sources)} compact programs in one machine proof run")


def batch(checker, kit, paths, destination, *, native_link=False):
    if destination.exists() or destination.is_symlink():
        raise ValueError("choose a new output directory")
    def leaf(source):
        prepare(source)
        return source

    sources = inputs(paths, leaf)
    compiler = (kit / "rattle-host").resolve()
    identity = compiler_id(compiler)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp).resolve()
        checks = work / "checks"
        checks.mkdir()
        runpy.run_path(str(HERE / "prove-witness.py"))["prove"](
            compiler, HERE.parents[1] / "rattle", checks, "aarch64-linux", pure=sources.values())
        outputs = work / "outputs"
        outputs.mkdir()
        digests = {}
        for name, source in sources.items():
            if compiler_id(compiler) != identity:
                raise ValueError("compiler changed after source checking")
            digests[name] = build(checker, kit, source, outputs / name, exact=True, native_link=native_link)
            print(f"checked {name} SHA256 {digests[name]}", flush=True)
        if compiler_id(compiler) != identity:
            raise ValueError("compiler changed during batch")
        outputs.rename(destination)
        return digests


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("sources", nargs="+", type=Path)
    parser.add_argument("--checker", type=Path, default=HERE.parents[1] / "antt-linux")
    parser.add_argument("--kit", type=Path, default=Path("rattle-linux-cli"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--compact-machine", action="store_true",
                      help="build and prove compact ELFs with exact source binding, without Rattle core proofs")
    mode.add_argument("--check-compact", action="store_true",
                      help="replay compact machine proofs from the supplied original sources and outputs")
    mode.add_argument("--native-link", action="store_true", help="require direct Rattle ELF emission")
    args = parser.parse_args()
    if args.compact_machine or args.check_compact:
        compact_batch(args.checker.resolve(), args.kit.resolve(), args.sources, args.directory,
                      replay=args.check_compact)
    else:
        batch(args.checker.resolve(), args.kit.resolve(), args.sources, args.directory, native_link=args.native_link)
