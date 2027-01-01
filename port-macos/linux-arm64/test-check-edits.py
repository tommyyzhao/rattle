#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Stop a fresh check at source open, after it has read all interfaces."""
import errno
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time


def writer(proc, path):
    deadline = time.monotonic() + 60
    while proc.poll() is None and time.monotonic() < deadline:
        try:
            return os.open(path, os.O_WRONLY | os.O_NONBLOCK)
        except OSError as error:
            if error.errno != errno.ENXIO:
                raise
        time.sleep(0.01)
    raise RuntimeError(("compiler did not open source", proc.poll()))


def exercise(kit, root, change, resize=None):
    files = ("core.rti", "std.rti", "core.rtc", "std.rtc")
    for name in files:
        shutil.copyfile(kit / name, root / name)
    cmd = [kit / "front", "mir", "--target", "aarch64-linux", "--library-crates",
           "core,os,access,heap,global,alloc,std", "--crate-name", "main",
           "--interface", "core.rti", "--interface", "std.rti",
           "--codegen-interface", "core.rtc", "--codegen-interface", "std.rtc",
           "--output", "/dev/null", "main.rt"]
    source = root / "main.rt"
    content = b"fn main() {}\n"
    os.mkfifo(source)
    proc = subprocess.Popen(cmd, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        with os.fdopen(writer(proc, source), "wb") as stream:
            # Reopening the source for verification must see identical bytes.
            source.unlink()
            source.write_bytes(content)
            if change:
                target = root / change
                stamp = target.stat()
                with target.open("r+b") as file:
                    pos = stamp.st_size // 2
                    if resize is not None:
                        file.truncate(resize)
                    else:
                        file.seek(pos)
                        altered = file.read(1)[0] ^ 1
                        file.seek(pos)
                        file.write(bytes([altered]))
                os.utime(target, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            stream.write(content)
        out, err = proc.communicate(timeout=60)
        if proc.returncode != (4 if change else 0) or (change and (change + " changed").encode() not in err):
            raise ValueError((change, proc.returncode, out, err[-500:]))
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


if __name__ == "__main__":
    kit = Path(sys.argv[1]).resolve()
    for change in (None, "core.rti", "std.rti", "core.rtc", "std.rtc"):
        with tempfile.TemporaryDirectory() as tmp:
            exercise(kit, Path(tmp), change)
        print("rejected edit to " + change if change else "accepted unchanged inputs")
    for length in (1, 1 << 30):
        with tempfile.TemporaryDirectory() as tmp:
            exercise(kit, Path(tmp), "std.rti", length)
        print(f"rejected resize of std.rti to {length} bytes")
