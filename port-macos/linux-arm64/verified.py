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


def derive(source, linked, *, exact=False, compact=False):
    combined = prepare(source)
    if compact:
        if not exact:
            raise ValueError("compact proofs require exact source binding")
        (name, term), = LEAVES["functions"](combined.decode()).items()
        key = f"{CRATE}::{name}".encode()
        location = IMAGES["standalone_leaf"](linked)
        leaf, functions = LEAVES["generate_at"](combined, linked, {key: term}, {key: location})
    else:
        leaf, functions = LEAVES["generate"](CRATE, combined, linked)
    images, program, declarations = IMAGES["generate"](
        CRATE, combined, linked, unique=True, source=source if exact else None, standalone=compact)
    if functions != 1 or len(images) != 1 or declarations != 1:
        raise ValueError("expected one linked function and one executable")
    stamp = f"-- Pure source SHA256 {sha256(source).hexdigest()}\n"
    files = {"function.rt": source, "program": next(iter(images.values())),
             "Leaf.antt": (stamp + leaf).encode(), "Program.antt": (stamp + program).encode()}
    if not compact:
        files["linked.elf"] = linked
    return files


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


def checked_leaf(files, name, term, compact_location):
    """Keep saved certificates stable. Check extra claims on each build and replay."""
    program = files["program"]
    module = LEAVES["LOAD_IMPORTS"] + files["Leaf.antt"].decode()
    count = 2
    if "linked.elf" in files:
        linked = files["linked.elf"]
        key = f"{CRATE}::{name}".encode()
        pc, code = LEAVES["symbols"](linked, {key: None})[key]
        module += LEAVES["loaded_proof"](0, term, pc, code, linked)
        count += 1
        # Both complete program templates place the leaf immediately
        # before BRK, the write adapter, completion and short-read exit.
        import write_image
        tail = 1 + len(write_image.WRITE) + len(write_image.DONE) + len(IMAGES["FAIL"])
        pc = IMAGES["BASE"] + len(program) - 4 * (tail + len(code))
    else:
        pc, code = compact_location(program)
    module += LEAVES["loaded_proof"](0, term, pc, code, program,
                                    base=IMAGES["BASE"], label="delivered")
    return module, count + 1


def leaf_module(files):
    (name, term), = LEAVES["functions"](prepare(files["function.rt"]).decode()).items()
    return checked_leaf(files, name, term, IMAGES["standalone_leaf"])


def program_module(files, intro, *, nested=False):
    import write_image
    module = "from std.Option use Option, some, none\n" + files["Program.antt"].decode()
    return module + write_image.host_frame(files["program"], IMAGES["HEADER"], intro, nested=nested), 2


def machine_modules(files, *, exact=False, prefix=""):
    program = prefix + "Program"
    import write_image
    (name, term), = LEAVES["functions"](prepare(files["function.rt"]).decode()).items()
    _, intro, _ = write_image.execution(files["program"], IMAGES["HEADER"], IMAGES["ENTRY"], term, True)
    modules = {prefix + "Leaf": leaf_module(files),
               program: program_module(files, intro)}
    if not exact:
        return modules
    # Turn the theorem about stored bytes into a theorem about the number
    # a little-endian consumer reads from the actual write buffer.
    imports = IMAGES["READ_IMPORTS"] + write_image.IMPORTS
    imports += f"from IntegerFlags.{program} use stdout_{name}\n"
    imports += "from IntegerFlags.Write use decoded\nfrom std.Path use ◌∙◌\n"
    proof = LEAVES["with_literals"](imports, [term]) + f"""
pub observed : (s : Machine) (payload : Bytes) →
  {intro}
  load 8 buffer u.bytes ≡ result
unfolding trace emit load stored extent decode decode_more decode_richer value
observed s payload =
  let a = input payload 0 in
  let b = input payload 8 in
  let proof = stdout_{name} s payload in
  let bound : wrap (value a b {term}) ≡ value a b {term} =
    grind_qf only (zero-bit_or a, zero-bit_or b{LEAVES["bit_facts"](term)}) in
  decoded proof.4.5 ∙ bound
"""
    modules[prefix + "Observed"] = (proof, 1)
    return modules


def compact_image(source, directory):
    if directory.is_symlink() or {p.name for p in directory.iterdir()} != {"function.rt", "program"}:
        raise ValueError("unexpected compact bundle contents")
    if any(p.is_symlink() or not p.is_file() for p in directory.iterdir()):
        raise ValueError("expected regular files")
    if (directory / "function.rt").read_bytes() != source:
        raise ValueError("function.rt differs from supplied source")
    return (directory / "program").read_bytes()


def read_compact(source, directory):
    return derive(source, compact_image(source, directory), exact=True, compact=True)


def verify(checker, source, directory, *, exact=False, compact=False):
    if compact:
        exact = True
        expected = read_compact(source, directory)
    else:
        expected = read_bundle(source, directory, exact=exact)
    # Only regenerated proof text reaches AnTT. Neither executable runs.
    LEAVES["check_modules"](checker, machine_modules(expected, exact=exact))
    return sha256(expected["program"]).hexdigest()


def publish(files, destination, candidate=None):
    """Atomically publish a fresh copy of the immutable proof inputs."""
    if candidate is not None and (candidate.is_symlink() or not candidate.is_file()
                                  or candidate.stat().st_mode & 0o111
                                  or candidate.read_bytes() != files["program"]):
        raise ValueError("native word image changed during proof")
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        bundle = Path(tmp) / "result"
        bundle.mkdir()
        for name, data in files.items():
            file = bundle / name
            with file.open("xb") as output:
                output.write(data)
            file.chmod(0o755 if name == "program" else 0o644)
        if destination.exists() or destination.is_symlink():
            raise ValueError("choose a new output directory")
        bundle.rename(destination)
    return sha256(files["program"]).hexdigest()


def word_candidate(kit, path, program, source, combined, expected=None):
    # Compact mode proves the actual symbol inside the final image.
    # Full mode also requires agreement with a separate ordinary PIE.
    entry, = LEAVES["functions"](combined.decode())
    subprocess.run([kit / "compile-native.sh", "--word-entry", entry, path, program], check=True)
    if program.is_symlink() or not program.is_file() or program.stat().st_mode & 0o111:
        raise ValueError("native word image differs in type or is executable")
    snapshot = program.read_bytes()
    if expected is None:
        expected = derive(source, snapshot, exact=True, compact=True)
    if snapshot != expected["program"]:
        raise ValueError("native word image differs from the ordinary linked function")
    expected["program"] = snapshot
    return expected


def build(checker, kit, source, destination, *, prove_source=False, exact=False, native_link=False, compact=False):
    if destination.exists() or destination.is_symlink():
        raise ValueError("choose a new output directory")
    if compact:
        exact = native_link = True
    if native_link and not exact:
        raise ValueError("native linking requires exact source binding")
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
        program = None
        if not compact:
            linked = work / "linked"
            subprocess.run([kit / "compile-native.sh", "--strict", path, linked], check=True)
            expected = derive(source, linked.read_bytes(), exact=exact)
        if native_link:
            program = work / "candidate"
            expected = word_candidate(kit, path, program, source, combined, None if compact else expected)
        LEAVES["check_modules"](checker, machine_modules(expected, exact=exact))
        if prove_source and identify(compiler) != before:
            raise ValueError("compiler changed between source and executable checks")
        if compact:
            expected = {k: expected[k] for k in ("program", "function.rt")}
        return publish(expected, destination, program)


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
    parser.add_argument("--native-link", action="store_true",
                        help="require the Rattle linker to emit the final ELF, with exact source binding")
    parser.add_argument("--compact", action="store_true",
                        help="prove the standalone ELF and exact source alone, without a reference PIE")
    args = parser.parse_args()
    if args.compact and args.native_link:
        parser.error("choose either --compact or --native-link")
    if args.native_link and args.command != "build":
        parser.error("--native-link is a build option, replay with check --exact-source")
    if args.prove_source and args.command != "build":
        parser.error("--prove-source requires build and a source checker kit")
    source = args.source.read_bytes()
    checker = args.checker.resolve()
    if args.command == "build":
        digest = build(checker, args.kit.resolve(), source, args.directory,
                       prove_source=args.prove_source, exact=args.exact_source or args.native_link,
                       native_link=args.native_link, compact=args.compact)
    else:
        digest = verify(checker, source, args.directory, exact=args.exact_source, compact=args.compact)
    print(f"checked program SHA256 {digest}")
