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


def exchange(child, request, reply, timeout, *, final=False):
    # Drain both pipes while writing a record that may exceed pipe capacity.
    deadline = time.monotonic() + timeout
    pending = memoryview(request)
    got = b""
    streams = [child.stdout, child.stderr]
    while streams or pending:
        if final and not pending and not child.stdin.closed:
            child.stdin.close()
        remaining = deadline - time.monotonic()
        readers, writers, _ = select.select(streams, [child.stdin] if pending else [], [], max(0, remaining))
        if not (readers or writers) or time.monotonic() >= deadline:
            raise TimeoutError(f"{child.args[0]}: incomplete exchange: {got!r}")
        for stream in readers:
            block = os.read(stream.fileno(), 1 if stream is child.stderr else len(reply) - len(got) + 1)
            if not block:
                streams.remove(stream)
                if stream is child.stdout and (not final or got != reply):
                    raise ValueError(f"{child.args[0]}: early EOF after {got!r}")
            elif stream is child.stderr:
                raise ValueError(f"{child.args[0]}: unexpected stderr")
            elif pending:
                raise ValueError(f"{child.args[0]}: reply before request complete")
            else:
                got += block
                if not reply.startswith(got):
                    raise ValueError(f"{child.args[0]}: got {got!r}, expected {reply!r}")
        if writers:
            pending = pending[os.write(child.stdin.fileno(), pending[:select.PIPE_BUF]):]
        if not final and got == reply:
            return
    if child.wait(timeout=max(0, deadline - time.monotonic())):
        raise ValueError(f"{child.args[0]}: exit {child.returncode}")


def check_stream(binary, first, middle, last, expected, *, timeout=10):
    one, two, final, end = expected.split(b"\n")
    if end:
        raise ValueError("expected three LF-terminated replies")
    with subprocess.Popen([binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, bufsize=0) as child:
        try:
            exchange(child, first + b"\r\n", one + b"\n", timeout)
            exchange(child, middle.ljust(65537) + b"\r\n", two + b"\n", timeout)
            exchange(child, last, final + b"\n", timeout, final=True)
        finally:
            if child.poll() is None:
                child.kill()
