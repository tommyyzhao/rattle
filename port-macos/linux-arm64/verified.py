#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compile one pure Rattle function to a proof-carrying Linux ARM64 program."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import runpy
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
IMAGES = runpy.run_path(str(HERE / "exit-image.py"))
LEAVES = IMAGES["V"]
CRATE = "verified"
FILES = {"program", "function.rt", "linked.elf", "Leaf.antt", "Program.antt"}


def prepare(source):
    text = source.decode()
    decl = re.sub(r"\A(?://[^\n]*\n)*", "", text).strip()
    match = LEAVES["FUNCTION"].fullmatch(decl)
    if not match:
        raise ValueError("expected one #[inline(never)] public two-argument u64 function")
    name = match[1]
    # The optimizer must retain the named function and see two dynamic
    # inputs. This private driver is never used in the delivered program.
    driver = f"""
#[unconfined]
fn main() {{
    let mut args = std::env::try_args().unwrap();
    args.next();
    let a: u64 = args.next().unwrap().parse().unwrap();
    let b: u64 = args.next().unwrap().parse().unwrap();
    println!("{{}}", {name}(a, b));
}}
"""
    combined = text + driver
    if list(IMAGES["contracts"](combined)) != [name]:
        raise ValueError("expected one supported contract")
    return combined.encode()


def derive(source, linked, *, exact=False):
    combined = prepare(source)
    leaf, functions = LEAVES["generate"](CRATE, combined, linked)
    images, program, declarations = IMAGES["generate"](
        CRATE, combined, linked, unique=True, source=source if exact else None)
    if functions != 1 or len(images) != 1 or declarations != 1:
        raise ValueError("expected one linked function and one executable")
    stamp = f"-- Pure source SHA256 {sha256(source).hexdigest()}\n"
    return {"function.rt": source, "linked.elf": linked, "program": next(iter(images.values())),
            "Leaf.antt": (stamp + leaf).encode(), "Program.antt": (stamp + program).encode()}


def read_bundle(source, directory, *, exact=False):
    if directory.is_symlink() or {p.name for p in directory.iterdir()} != FILES:
        raise ValueError("unexpected bundle contents")
    for name in FILES:
        path = directory / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"expected a regular file for {name}")
    expected = derive(source, (directory / "linked.elf").read_bytes(), exact=exact)
    for name, data in expected.items():
        if (directory / name).read_bytes() != data:
            raise ValueError(f"{name} differs from regenerated bundle")
    return expected


def verify(checker, source, directory, *, exact=False):
    expected = read_bundle(source, directory, exact=exact)
    # Only regenerated proof text reaches AnTT. Neither executable runs.
    LEAVES["check_modules"](checker, {"Leaf": (expected["Leaf.antt"].decode(), 2),
                                      "Program": (expected["Program.antt"].decode(), 1)})
    return sha256(expected["program"]).hexdigest()


def build(checker, kit, source, destination, *, prove_source=False, exact=False):
    if destination.exists() or destination.is_symlink():
        raise ValueError("choose a new output directory")
    combined = prepare(source)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp)
        if prove_source:
            compiler = (kit / "rattle-host").resolve()
            identify = runpy.run_path(str(HERE / "host_id.py"))["compiler_id"]
            before = identify(compiler)
            checks = work / "checks"
            checks.mkdir()
            runpy.run_path(str(HERE / "prove-witness.py"))["prove"](
                compiler, HERE.parents[1] / "rattle", checks.resolve(), "aarch64-linux", pure=source)
        path = work / f"{CRATE}.rt"
        path.write_bytes(combined)
        linked = work / "linked"
        subprocess.run([kit / "compile-native.sh", "--strict", path, linked], check=True)
        bundle = work / "result"
        bundle.mkdir()
        for name, data in derive(source, linked.read_bytes(), exact=exact).items():
            file = bundle / name
            file.write_bytes(data)
            file.chmod(0o755 if name == "program" else 0o644)
        digest = verify(checker, source, bundle, exact=exact)
        if prove_source and identify(compiler) != before:
            raise ValueError("compiler changed between source and executable checks")
        bundle.rename(destination)
        return digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "check"))
    parser.add_argument("source", type=Path, help="original pure Rattle function")
    parser.add_argument("directory", type=Path, help="bundle directory")
    parser.add_argument("--checker", type=Path, default=HERE.parents[1] / "antt-linux")
    parser.add_argument("--kit", type=Path, default=Path("rattle-linux-cli"))
    parser.add_argument("--prove-source", action="store_true",
                        help="also check the pure declaration with Rattle's native source prover before building")
    parser.add_argument("--exact-source", action="store_true",
                        help="require a proof of the canonical declaration's complete UTF-8 bytes")
    args = parser.parse_args()
    if args.prove_source and args.command != "build":
        parser.error("--prove-source requires build and a source checker kit")
    source = args.source.read_bytes()
    checker = args.checker.resolve()
    if args.command == "build":
        digest = build(checker, args.kit.resolve(), source, args.directory,
                       prove_source=args.prove_source, exact=args.exact_source)
    else:
        digest = verify(checker, source, args.directory, exact=args.exact_source)
    print(f"checked program SHA256 {digest}")
