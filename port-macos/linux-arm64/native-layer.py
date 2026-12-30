#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prepare a private source tree for the experimental freestanding AArch64 backend."""
from pathlib import Path
import shutil
import subprocess
import argparse
import tempfile
from bootstrap import PORT, TREE, HERE, crates
from entry import method, words


def replace(path, before, after):
    text = path.read_text()
    if text.count(before) != 1:
        raise ValueError(f"{path}: expected exactly one occurrence of {before!r}")
    path.write_text(text.replace(before, after))


def relax_branches(backend):
    reloc = backend / "object/src/relocation.rt"
    replace(reloc, "impl<Target: Copy> Relocation<Target> {", """
impl<Target: Copy> Relocation<Target> {
    pub fn linux_apply(&self, bytes: &mut [u8], base: u64, target: u64) {
        self.apply(bytes, base, target);
        if matches!(self.field(), Field::Near) {
            let offset = self.offset();
            linux_relax(bytes, offset as usize, base + offset as u64, target);
        }
    }
""")
    with reloc.open("a") as out:
        out.write("\n" + (HERE / "relax.rt").read_text())
    replace(backend / "link/src/contents.rt", "relocation.apply(bytes, address,",
            "relocation.linux_apply(bytes, address,")
    replace(backend / "x86/assembler/src/assembler.rt", "jump.apply(&mut bytes, 0,",
            "jump.linux_apply(&mut bytes, 0,")


def optimizer(dest, manifest):
    # Opt in only for the larger compiler. The baseline seed can still build it.
    staged = dest / "port-macos/linux-arm64"
    replace(staged / "bootstrap.py", '"mir_library", "link_versions"]',
            '"mir_library", "link_versions", "objects", "backend", "o3_worker", "base", "driver"]')
    manifest["front"][1].extend(["objects", "backend", "o3_worker", "base", "driver"])


def enable_optimizer(backend, arguments, front):
    over = TREE / "compiler/backend/arm64/over/compiler/backend"
    for name in ("build/src", "codegen/src", "codegen/optimizing", "codegen/quick", "x86/encode/src", "x86/support/src"):
        shutil.copytree(over / name, backend / name, dirs_exist_ok=True)
    # X28 holds the syscall gate across function calls.
    replace(backend / "codegen/optimizing/x86/target/src/lib.rt",
            "0x003f_0000_e1ff_0000", "0x003f_0000_f1ff_0000")
    # X29 is reserved by this register allocator. Lower FlagM and LSE
    # before layout so lengths and local branch targets include all words.
    words = backend / "x86/encode/src/words.rt"
    replace(words, "self.put(0xD500_401F);", """self.put(0xD53B_421D);
        self.put(0xD263_03BD);
        self.put(0xD51B_421D);""")
    replace(words, "self.put(0xBA00_0400 | (bit + 63) % 64 << 15 | SPARE << 5 | 2);",
            "self.linux_flag(SPARE, bit, 1);")
    with words.open("a") as output:
        output.write("\n" + (HERE / "optimizer-armv8.rt").read_text())
    general = backend / "x86/encode/src/general.rt"
    replace(general, "w.put(0xBA00_0400 | 63 << 15 | n << 5 | 2);", "w.linux_flag(n, 0, 1);")
    replace(general, "w.put(0xBA00_0400 | (size - 1) << 15 | RIGHT << 5 | 1);",
            "w.linux_flag(RIGHT, size - 1, 0);")
    text = general.read_text()
    begin = text.index("fn sync(w: &mut Words,")
    end = text.index("fn operation(w: &mut Words,", begin)
    replace(general, text[begin:end], (HERE / "optimizer-sync.rt").read_text() + "\n")
    replace(arguments, "!matches!(arguments.level(), Level::Baseline) {\n            return Err(String::from(\"error: native object requires --baseline\"));",
            "!matches!(arguments.level(), Level::Baseline | Level::O3) {\n            return Err(String::from(\"error: expected --baseline or -O3\"));")
    replace(front, "        if let Some(path) = arguments.codegen_output {", """        if matches!(arguments.level(), cli::arguments::Level::O3) {
            return optimized(&arguments, &Pool::new(1));
        }
        if let Some(path) = arguments.codegen_output {""")
    with front.open("a") as output:
        output.write("\n" + (HERE / "optimize.rt").read_text())


def stage(dest, reference, optimize=False, cli=False):
    dest.mkdir()
    compiler = dest / "rattle/compiler"
    backend = compiler / "backend"
    port = dest / "port-macos"
    for name in ("linux-arm64", "seed", "rattle-arm64"):
        shutil.copytree(PORT / name, port / name, ignore=shutil.ignore_patterns("target", "__pycache__"))
    manifest = crates()
    if optimize or cli:
        optimizer(dest, manifest)
    needed = set(manifest["front"][1])
    if cli:
        needed.add("rattle")
    seen = set()
    while needed:
        name = needed.pop()
        seen.add(name)
        path, deps = manifest[name]
        needed.update(set(deps) - seen)
        root = Path(path)
        if root.parts[0] != "build":
            shutil.copytree(TREE / root.parent, dest / "rattle" / root.parent, dirs_exist_ok=True)
    for crate in ("x86/assembler", "link", "codegen/baseline"):
        src = Path(crate) / "src"
        shutil.copytree(TREE / "compiler/backend/arm64/over/compiler/backend" / src,
                        backend / src, dirs_exist_ok=True)
    if not reference:
        relax_branches(backend)
    elf = backend / "link/src/elf.rt"
    replace(elf, "EM_X86_64", "EM_AARCH64")
    replace(elf, "R_X86_64_RELATIVE", "R_AARCH64_RELATIVE")
    replace(elf, "let page = PAGE_BYTES;", "let page = SECTION_PAGE_BYTES;")
    replace(elf, "0, text, sizes.align()", "0, text, sizes.align().max(page)")
    with (backend / "link/src/elf/format.rt").open("a") as constants:
        constants.write("\npub const EM_AARCH64: u16 = 183;\npub const R_AARCH64_RELATIVE: u64 = 1027;\n")
    # X16 holds no virtual register. Expand before labels are measured.
    encode = backend / "x86/assembler/src/encode.rt"
    source = encode.read_text()
    if not reference:
        # Retain the fixed-size reference encoder and its contract. This
        # experiment changes only non-relocatable immediate materializations.
        if source.count("constant(out, ") != 6:
            raise ValueError("unexpected constant sites")
        source = source.replace("constant(out, ", "linux_constant(out, ")
        source += "\n" + (HERE / "constant.rt").read_text()
    start = source.index("        Locked(LockedOp::Swap,")
    end = source.index("        ToXmm(", start)
    source = source[:start] + """        Locked(op, width, to, r) => {
            address(out, to);
            linux_locked(out, op, width, number(r));
        }

""" + source[end:] + "\n" + (HERE / "exclusive.rt").read_text()
    invert = "word(out, 0xD500_401F);"
    if source.count(invert) != 3:
        raise ValueError("unexpected FlagM sites")
    encode.write_text(source.replace(invert, """word(out, 0xD53B_4210);
            word(out, 0xD263_0210);
            word(out, 0xD51B_4210);"""))
    with tempfile.TemporaryDirectory() as tmp:
        obj = Path(tmp) / "entry.o"
        subprocess.run(["clang", "-target", "aarch64-linux-gnu", "-c",
                        HERE / "entry.S", "-o", obj], check=True)
        entry = method(words(obj.read_bytes()))
        # The ordinary Linux runtime embeds a literal x86 overflow
        # reporter. The ARM64 assembler cannot translate a byte array.
        subprocess.run(["clang", "-target", "aarch64-linux-gnu", "-c",
                        HERE / "overflow.S", "-o", obj], check=True)
        report = words(obj.read_bytes())
    runtime = backend / "runtime/src"
    replace(runtime / "lib.rt", "0xcc, 0x0f, 0x0b", "0x20, 0, 0x20, 0xd4, 0, 0, 0, 0")
    (runtime / "overflow.rt").write_text(
        "// SPDX-License-Identifier: Apache-2.0\n// Generated from linux-arm64/overflow.S.\n"
        "use object::Code;\npub fn reporting() -> Code {\n    let mut bytes = Vec::new();\n"
        + "".join(f"    bytes.extend_from_slice(&0x{word:08X}u32.to_le_bytes());\n" for word in report)
        + "    Code::new(bytes, Vec::new())\n}\n")
    replace(backend / "x86/assembler/src/assembler.rt", "impl Assembler {", "impl Assembler {\n" + entry)
    # A region is mapped and unmapped whole. Heap mapping units are
    # 512 KiB. Use a 16 KiB multiple for thread regions on both kernels.
    pages = backend / "runtime/src/pages.rt"
    replace(pages, "Imm(4095)", "Imm(16383)")
    for op in ("Shr", "Shl"):
        replace(pages, f"ShiftOp::{op}, Rsi, 12", f"ShiftOp::{op}, Rsi, 14")
    launch = backend / "runtime/src/launch.rt"
    replace(launch, "BYTES_ABOVE_PATH: i32 = 9216", "BYTES_ABOVE_PATH: i32 = 33792")
    replace(launch, "Alu(Add, Rbx, Imm(4096))", "Alu(Add, Rbx, Imm(16384))")
    thread = backend / "runtime/src/thread.rt"
    replace(thread, "    asm.emit(Mov(Rbx, Reg(Rsp)));\n    launch::find_top",
            "    asm.linux_entry();\n    asm.emit(Mov(Rbx, Reg(Rsp)));\n    launch::find_top")
    replace(thread, "if has_clock {", "if false && has_clock {")
    replace(backend / "runtime/src/lib.rt", "if number == linux::SYS_CLOCK_GETTIME {",
            "if false && number == linux::SYS_CLOCK_GETTIME {")
    arguments = compiler / "cli/src/arguments.rt"
    replace(arguments, "    fn may_read(", "    pub(crate) fn may_read(")
    replace(arguments, "arguments.codegen_output.is_some() && !matches!(arguments.step, Step::Interface)",
            "arguments.codegen_output.is_some() && !matches!(arguments.step, Step::Interface | Step::Object)")
    replace(arguments, "        arguments.check_image()?;", """        arguments.check_image()?;
        if !matches!(arguments.target, BuildTarget::Arm64Linux) || arguments.image.is_some() {
            return Err(String::from("error: expected --target aarch64-linux without an image"));
        }
        if matches!(arguments.step, Step::Object) && !matches!(arguments.level(), Level::Baseline) {
            return Err(String::from("error: native object requires --baseline"));
        }""")
    steps = compiler / "cli/src/steps.rt"
    with steps.open("a") as out:
        out.write("\n" + (HERE / "bundle.rt").read_text())
    replace(steps, "    let needed = stored::load_reached(&inputs, main, pool)?;",
            "    let needed = stored::load_reached(&inputs, main, pool)?;\n    linux_calls(&needed, pool)?;")
    replace(arguments,
            "&& !matches!(self.step, Step::Interface | Step::CodegenInterface | Step::Bodies)",
            "&& !matches!(self.step, Step::Interface | Step::CodegenInterface | Step::Bodies | Step::Object | Step::Link)")
    replace(port / "linux-arm64/front.rt", "    let arguments = Arguments::parse(words)?;", """
    let arguments = Arguments::parse(words)?;
    if matches!(arguments.step, Step::Object) {
        disk::remove_old_output(arguments.output)?;
        if let Some(path) = arguments.codegen_output {
            return steps::linux_bundle(&arguments, &Pool::new(1), path);
        }
        return steps::object(&arguments, &Pool::new(1));
    }
    if matches!(arguments.step, Step::Link) && arguments.is_unproved {
        disk::remove_old_output(arguments.output)?;
        return steps::link(&arguments, &Pool::new(1));
    }""")
    if optimize or cli:
        enable_optimizer(backend, arguments, port / "linux-arm64/front.rt")
    if cli:
        import stage_cli
        stage_cli.stage(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--reference", action="store_true",
                        help="retain four-word constants and indirect branch templates")
    parser.add_argument("--optimizer", action="store_true", help="include the experimental O3 generator")
    parser.add_argument("--cli", action="store_true", help="include O3 and the AnTT-hosted compiler")
    args = parser.parse_args()
    stage(args.destination, args.reference, args.optimizer, args.cli)
