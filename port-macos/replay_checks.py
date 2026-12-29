# SPDX-License-Identifier: Apache-2.0
"""Build replay examples and check their line-oriented I/O."""
import os
from pathlib import Path
import select
import subprocess
import time


def builds(folder, rust, rattle):
    compiler = Path(__file__).with_name("compile.sh")
    for name, args in [
        ("rust", ["rustc", "--edition=2024", "-O", "-C", "overflow-checks=yes", rust, "-o"]),
        ("baseline", [compiler, "--proved", rattle]),
        ("optimized", [compiler, rattle]),
    ]:
        binary = folder / name
        subprocess.run([*args, binary], check=True, timeout=180)
        yield binary


def exchange(child, request, reply, timeout):
    # A long record can fill the pipe. Bound both the write and every partial
    # read by one deadline. No part of the next reply is due yet.
    deadline = time.monotonic() + timeout
    pending = memoryview(request)
    got = b""
    while pending or got != reply:
        readers, writers, _ = select.select(
            [child.stdout], [child.stdin] if pending else [], [], max(0, deadline - time.monotonic()))
        if not readers and not writers:
            raise TimeoutError(f"{child.args[0]}: incomplete reply before EOF: {got!r}")
        if readers:
            block = os.read(child.stdout.fileno(), len(reply) + 1)
            got += block
            if not block or not reply.startswith(got):
                raise ValueError(f"{child.args[0]}: got {got!r}, expected {reply!r}")
        if writers:
            pending = pending[os.write(child.stdin.fileno(), pending[:select.PIPE_BUF]):]


def check_stream(binary, first, middle, last, expected, *, timeout=10):
    one, two, final, end = expected.split(b"\n")
    if end:
        raise ValueError("expected three LF-terminated replies")
    with subprocess.Popen([binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, bufsize=0) as child:
        try:
            exchange(child, first + b"\r\n", one + b"\n", timeout)
            exchange(child, middle.ljust(65537) + b"\r\n", two + b"\n", timeout)
            out, err = child.communicate(last, timeout=timeout)
        finally:
            if child.poll() is None:
                child.kill()
        if child.returncode or err or out != final + b"\n":
            raise ValueError(f"{binary.name} stream: exit {child.returncode}, stdout {out[:120]!r}, stderr {err[:120]!r}")
