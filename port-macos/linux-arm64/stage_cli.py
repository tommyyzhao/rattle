#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Add the native compiler's AnTT calls to a private staged optimizer tree."""
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

from build_host import shim_names
from bootstrap import TREE
from entry import method, words


def change(path, old, new):
    text = path.read_text()
    if text.count(old) != 1:
        raise ValueError(f"expected exactly one occurrence of {old!r} in {path}")
    path.write_text(text.replace(old, new))


def cli_entry(entry, src):
    # The kernel enters at the envp walk. Its NULL terminator clears X27.
    # The proof host supplies its own table and skips the walk (entry+72).
    scan = "    ldr x17, [x16], #8\n    cbnz x17, .Lenv"
    if entry.count(scan) != 1:
        raise ValueError("unexpected compiler entry sequence")
    entry = entry.replace(scan, scan.replace("x17", "x27"))
    routes = [("lseek", 8, 62), ("getdents64", 217, 61), ("readlinkat", 267, 78),
              ("ftruncate", 77, 46), ("flock", 73, 32), ("fsync", 74, 82), ("fdatasync", 75, 83),
              ("sched_getaffinity", 204, 123), ("nanosleep", 35, 101)]
    extra = "".join(f"    route {x}, {a}    // {name}\n" for name, x, a in routes)
    extra += (src / "cli-calls.S").read_text()
    # Keep the startup branch displacement pinned. The adjacent read and
    # write numbers both translate by +63, freeing four words for flock.
    pair = "    route 0, 63     // read\n    route 1, 64     // write"
    if entry.count(pair) != 1:
        raise ValueError("unexpected read/write routes")
    dispatch = """    cmp x8, #1
    b.hi 1f
    add x8, x8, #63
    b .Linvoke
1:"""
    return entry.replace(pair, extra + dispatch), routes


def stage(root):
    compiler = root / "rattle/compiler"
    cli = compiler / "cli"
    port = root / "port-macos"
    src = port / "linux-arm64"
    logic = runpy.run_path(str(TREE / "compiler/backend/arm64/logic.py"))
    hashes = logic["built"](str(TREE), required=True)
    (port / "seed/generated/build/compiler/proving/logic-hashes/src/lib.rt").write_text(hashes)
    adapters = compiler / "backend/abi/ffi/adapters/src"
    shutil.copytree(TREE / "compiler/backend/arm64/over/compiler/backend/abi/ffi/adapters/src",
                    adapters, dirs_exist_ok=True)
    # Linux AAPCS64 gives even short integer stack arguments a full word.
    change(adapters / "classes.rt", "(self.size, self.align.max(1))",
           "(self.size.saturating_add(7) & !7, self.align.max(8))")
    # Keep both the host query and the default build target native.
    change(cli / "src/host.rt", '"x86_64-linux"', '"aarch64-linux"')
    options = cli / "src/arguments.rt"
    change(options, 'target: BuildTarget::X64Linux,', 'target: BuildTarget::Arm64Linux,')
    change(options, 'BuildTarget::X64Linux\n    }', 'BuildTarget::Arm64Linux\n    }')
    change(options, '["x86_64-linux", "x86_64-windows", "aarch64-macos", "aarch64-linux"]',
           '["aarch64-linux"]')
    change(options, "        arguments.check_image()?;", """        arguments.check_image()?;
        if matches!(arguments.step, Step::Build) {
            if arguments.is_incremental || arguments.fuel.is_some() {
                return Err(String::from("error: incremental and dev builds are not supported on Linux ARM64"));
            }
            if arguments.level.is_none() {
                arguments.level = Some(Level::Baseline);
            }
            if !matches!(arguments.level(), Level::Baseline | Level::O3) {
                return Err(String::from("error: use --baseline or -O3 on Linux ARM64"));
            }
        }""")
    # Keep O3 on the same reachable-object and syscall checks as baseline.
    change(cli / "rattle/src/build.rt", "if arguments.is_windows {\n                link_optimized(",
           "if arguments.is_windows || arguments.target.name() == \"aarch64-linux\" {\n                link_optimized(")
    # The object linker consumes full bodies, including declarations that
    # bodies_in_program omits for the separate streaming linker.
    change(cli / "rattle/src/build/jobs.rt", "    if is_windows {\n        // O3 compiles",
           "    if is_windows || matches!(level, Level::O3) {\n        // O3 compiles")
    # In an AnTT-hosted compiler X27 holds the table and X28 the syscall gate.
    change(compiler / "backend/codegen/optimizing/x86/target/src/lib.rt",
           "0x003f_0000_f1ff_0000", "0x003f_0000_f9ff_0000")
    change(options, "|| arguments.image.is_some() {\n            return Err(String::from(\"error: expected --target aarch64-linux without an image",
           "|| (arguments.image.is_some() && !matches!(arguments.step, Step::Link)) {\n            return Err(String::from(\"error: expected --target aarch64-linux and only link takes an image")
    change(options, "aarch64-linux supports only interface, codegen-interface and bodies",
           "unsupported aarch64-linux compiler step")
    change(options, "Step::Bodies | Step::Object | Step::Link)",
           "Step::Bodies | Step::Object | Step::Link | Step::Logic | Step::Contracts | Step::Theorem | Step::Typing | Step::Expand | Step::Lint | Step::Mir | Step::Shims | Step::Export | Step::Interpret | Step::Build | Step::TestList | Step::ContractList | Step::Imports)")
    # Extra file operations reached by the compiler and the proof driver.
    entry = (src / "entry.S").read_text()
    entry, routes = cli_entry(entry, src)
    with tempfile.TemporaryDirectory() as tmp:
        assembly = Path(tmp) / "entry.S"
        assembly.write_text(entry)
        obj = Path(tmp) / "entry.o"
        subprocess.run(["clang", "-target", "aarch64-linux-gnu", "-c", assembly, "-o", obj], check=True)
        assembler = compiler / "backend/x86/assembler/src/assembler.rt"
        text = assembler.read_text()
        start = text.index("    // Generated from entry.S by entry.py.")
        end = text.index("\n    }", start) + 6
        change(assembler, text[start:end], method(words(obj.read_bytes())))
    steps = cli / "src/steps.rt"
    change(steps, '"clock_gettime" | "exit_group"', '"clock_gettime" | "exit_group" | "lstat" | "readlink" | "mkdir"' +
           "".join(f' | "{name}"' for name, _, _ in routes))
    change(steps, "    for name in runtime::system_call_names() {",
           '    let mut missing = String::new();\n    for name in runtime::system_call_names() {')
    message = 'return Err(format!("error: no system call {name} on native Linux ARM64"));'
    steps.write_text(steps.read_text().replace(message, 'missing.push_str(&format!(" {name}"));'))
    text = steps.read_text()
    if not text.rstrip().endswith("Ok(())\n}"):
        raise ValueError("unexpected syscall gate")
    steps.write_text(text.rstrip().removesuffix("Ok(())\n}") + 'if missing.is_empty() { Ok(()) } else { Err(format!("error: unsupported calls:{missing}")) }\n}\n')

    change(options, "    pub image: Option<&'a str>,",
           "    pub word_entry: Option<&'a str>,\n    pub image: Option<&'a str>,")
    change(options, "            image: None,", "            word_entry: None,\n            image: None,")
    change(options, '            "--image" => self.image = Some(value),', """            "--word-entry" => {
                if self.word_entry.is_some() || value.is_empty() || value.contains("::") {
                    return Err(String::from("error: expected one local --word-entry name"));
                }
                self.word_entry = Some(value);
            }
            "--image" => self.image = Some(value),""")
    change(options, "  --image FILE", """  --word-entry NAME[,HELPER] emit an unchecked two-u64 ELF as data for independent validation
  --image FILE""")
    change(options, "        arguments.check_image()?;", """        arguments.check_image()?;
        if arguments.word_entry.is_some() && (!matches!(arguments.step, Step::Build)
            || !arguments.is_unproved || !arguments.refuses_fallback || arguments.has_debug_info
            || !matches!(arguments.level, Some(Level::O3)) || arguments.is_whole_program) {
            return Err(String::from("error: --word-entry requires build --unproved -O3 --no-fallback without -g or --whole-program"));
        }""")
    change(steps, "    linux_calls(&needed, pool)?;", """    linux_calls(&needed, pool)?;
    if let Some(name) = arguments.word_entry {
        return linux_words(arguments, &needed, name);
    }""")
    with steps.open("a") as out:
        out.write("\n" + (src / "link-words.rt").read_text())

    change(steps, "return link_hosted(arguments, path,", "return linux_antt(arguments, path,")
    names = shim_names()
    (src / "shims.txt").write_text(names)
    code = (src / "link-antt.rt").read_text()
    if code.count("__ANTT_HOST_ABI__") != 1:
        raise ValueError("missing AnTT table")
    with steps.open("a") as out:
        out.write("\n" + code.replace("__ANTT_HOST_ABI__", names))

    change(cli / "src/lib.rt", "Level::Baseline => steps::object(arguments, pool),",
           """Level::Baseline => match arguments.codegen_output {
                Some(path) => steps::linux_bundle(arguments, pool, path),
                None => steps::object(arguments, pool),
            },""")
    # Rust's thread state belongs to the initial host thread. No raw clone
    # thread may call Foreign. Keep the CLI on that thread with a single lane.
    main = cli / "rattle/src/main.rt"
    text = main.read_text()
    start = text.index("    // This thread takes a share")
    end = text.index("\n}\n", start)
    change(main, text[start:end], "    cli::finish(run())")
    change(main, "use std::thread::Builder;\n", "")
    change(main, "    let arguments = Arguments::parse(&words)?;", """    let mut arguments = Arguments::parse(&words)?;
    if arguments.threads.unwrap_or(1) != 1 {
        return Err(String::from("error: the AnTT host requires one thread"));
    }
    arguments.threads = Some(1);""")
