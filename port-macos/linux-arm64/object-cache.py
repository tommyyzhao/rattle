#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Cache one object per application and pipeline in a trusted, private directory."""
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import tempfile


def fingerprint(paths, tools, options):
    # Hash the actual MIR (including dependencies) after rechecking the
    # source. Never infer a hit from timestamps or filenames of source files.
    h = hashlib.sha256()
    h.update(repr(options).encode())
    for path in paths:
        with open(path, "rb") as f:
            digest = hashlib.sha256()
            while block := f.read(256 * 1024):
                digest.update(block)
            h.update(digest.digest())
    for tool in tools:
        s = os.stat(tool)
        h.update(repr((os.path.realpath(tool), s.st_dev, s.st_ino, s.st_size,
                       s.st_mtime_ns, s.st_ctime_ns)).encode())
    return h.digest()


def restore(entry, target, key):
    try:
        with open(entry, "rb") as f:
            if f.read(32) != key:
                return False
            checksum = f.read(32)
            data = f.read()
    except FileNotFoundError:
        return False
    if not data or hashlib.sha256(key + data).digest() != checksum:
        return False
    with open(target, "wb") as out:
        out.write(data)
    return True


def publish(entry, target, key):
    with open(target, "rb") as f:
        data = f.read()
    with tempfile.NamedTemporaryFile(dir=os.path.dirname(entry), delete=False) as tmp:
        try:
            tmp.write(key + hashlib.sha256(key + data).digest() + data)
            tmp.close()
            os.replace(tmp.name, entry)
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)


def toolchain(env):
    # Include the actual shared LLVM libraries. Workers use different
    # libLLVM builds behind the same names in their warm directories.
    paths = []
    for tool in ("bash", "opt", "llc"):
        path = shutil.which(tool)
        if not path:
            sys.exit(f"{tool} must be on PATH")
        paths.append(path)
        result = subprocess.run(["ldd", path], env=env, capture_output=True, text=True)
        if result.returncode or "=> not found" in result.stdout:
            sys.exit(f"cannot identify shared libraries for {path}")
        for line in result.stdout.splitlines():
            lib = line.split("=> ", 1)[-1].rsplit(" (", 1)[0].strip()
            if os.path.isabs(lib):
                paths.append(lib)
    return list(dict.fromkeys(paths))


def main(directory, kit, tmp, name, passes, *mir):
    os.makedirs(directory, mode=0o700, exist_ok=True)
    stem = hashlib.sha256(repr((name, passes)).encode()).hexdigest()
    entry = os.path.join(directory, stem + ".rco")
    translator = os.path.join(kit, "rattle-arm64")
    if not os.access(translator, os.X_OK):
        sys.exit("rattle-arm64 must be executable")
    env = {"PATH": os.environ["PATH"], "LC_ALL": "C"}
    if "LD_LIBRARY_PATH" in os.environ:
        env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]
    tools = toolchain(env)
    backend = os.path.join(kit, "backend.sh")
    paths = [__file__, backend, translator]
    options = (name, passes, env)
    key = fingerprint([*paths, *mir], tools, options)
    obj = os.path.join(tmp, "app.o")
    # compile.sh owns a private temporary directory throughout the build.
    if restore(entry, obj, key):
        return
    with tempfile.TemporaryDirectory(dir=tmp) as work:
        # Check the bytes the translator actually reads. Checking the
        # original paths again would miss a change followed by a revert.
        copies = [shutil.copyfile(src, os.path.join(work, f"{i}.rtb"))
                  for i, src in enumerate(mir)]
        if key != fingerprint([*paths, *copies], tools, options):
            sys.exit("compiler inputs changed during snapshot, retry")
        status = subprocess.run(["bash", backend, kit, work, name, passes, *copies], env=env).returncode
        if status:
            sys.exit(status if status > 0 else 1)
        if key != fingerprint([*paths, *mir], toolchain(env), options):
            sys.exit("compiler inputs changed during translation, retry")
        built = os.path.join(work, "app.o")
        publish(entry, built, key)
        os.replace(built, obj)


def native(mode, directory, kit, tmp, name, *mir):
    # Only the optimizer is cached. The compiler always resolves the sources
    # to MIR first, then rechecks the resulting object at link time.
    os.makedirs(directory, mode=0o700, exist_ok=True)
    frontend = os.path.join(kit, "front")
    flags = ["object", "--target", "aarch64-linux", "--library-crates",
             "core,os,access,heap,global,alloc,std", "--crate-name", name, "-O3"]
    if mode == "--release":
        flags.append("--whole-program")
    elif mode != "--separate":
        sys.exit("expected --release or --separate")
    stamp = hashlib.sha256(repr(flags).encode()).hexdigest()
    entry = os.path.join(directory, stamp + ".native")
    target = os.path.join(tmp, "app.object")
    # A hosted compiler resolves its paired ELF beside the actual executable,
    # even when the kit's front is a symlink to rattle-host.
    image = os.path.join(os.path.dirname(os.path.realpath(frontend)), "rattle-compiler.elf")
    # In direct mode front already resolves to that image.
    paired = [image] if os.path.isfile(image) and not os.path.samefile(frontend, image) else []
    inputs = [frontend, *paired, *mir]
    key = fingerprint([__file__, *inputs], [], flags)
    with tempfile.TemporaryDirectory(dir=tmp) as work:
        payload = os.path.join(work, "cached")
        if restore(entry, payload, key):
            with open(payload, "rb") as f:
                size, = struct.unpack("<Q", f.read(8))
                sys.stderr.buffer.write(f.read(size))
                with open(target, "wb") as obj:
                    shutil.copyfileobj(f, obj)
            return
        # Compile immutable local copies. A dependency could otherwise
        # change between lookup and use, then revert before publication.
        tool = shutil.copy(frontend, os.path.join(work, "front"))
        images = [shutil.copyfile(path, os.path.join(work, "rattle-compiler.elf")) for path in paired]
        copies = [shutil.copyfile(src, os.path.join(work, f"{i}.rtb"))
                  for i, src in enumerate(mir)]
        if key != fingerprint([__file__, tool, *images, *copies], [], flags):
            sys.exit("compiler inputs changed during snapshot, retry")
        result = subprocess.run([tool, *flags, "--output", target, *copies], stderr=subprocess.PIPE)
        sys.stderr.buffer.write(result.stderr)
        if result.returncode:
            sys.exit(result.returncode if result.returncode > 0 else 1)
        if key != fingerprint([__file__, *inputs], [], flags):
            sys.exit("compiler inputs changed during optimization, retry")
        with open(payload, "wb") as f, open(target, "rb") as obj:
            f.write(struct.pack("<Q", len(result.stderr)))
            f.write(result.stderr)
            shutil.copyfileobj(obj, f)
        publish(entry, payload, key)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--native"]:
        native(*sys.argv[2:])
    else:
        main(*sys.argv[1:])
