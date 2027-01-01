# SPDX-License-Identifier: Apache-2.0
"""Synchronous, single-client developer checks. No MIR or proof is published."""
from pathlib import Path
import selectors
import subprocess
import tempfile
import time


def command(compiler, kit, output):
    return [compiler, "mir", "--target", "aarch64-linux", "--library-crates",
            "core,os,access,heap,global,alloc,std", "--crate-name", "main",
            "--interface", kit / "core.rti", "--interface", kit / "std.rti",
            "--output", output, "main.rt"]


class CheckSession:
    """Only change sources between replies. Restart when the toolchain changes."""

    def __init__(self, compiler, kit, root, *, max_checks=128):
        if max_checks < 1:
            raise ValueError("max_checks must be positive")
        self.max_checks = max_checks
        self.count = 0
        self.compiler = Path(compiler).resolve()
        self.kit = Path(kit).resolve()
        self.root = Path(root).resolve()
        self.proc = None

    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = tempfile.TemporaryFile()
        self.output = Path(self.tmp.name) / "unused.mir"
        return self

    def check(self, timeout=60):
        try:
            return self._request(timeout)
        except BaseException:
            # A late reply must never be attributed to a subsequent edit.
            self._stop(abort=True)
            raise

    def _request(self, timeout):
        # Bound the lifetime of the compiler's edit history and keep only
        # the current request's diagnostics. Inputs stay fixed during a check.
        if self.count == self.max_checks:
            self._stop()
        self.log.seek(0)
        self.log.truncate()
        if self.proc is None:
            cmd = command(self.compiler, self.kit, self.output) + ["--incremental"]
            self.proc = subprocess.Popen(cmd, cwd=self.root, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=self.log, bufsize=0)
        else:
            self.proc.stdin.write(b"\n")
        deadline = time.monotonic() + timeout
        line = bytearray()
        with selectors.DefaultSelector() as ready:
            ready.register(self.proc.stdout, selectors.EVENT_READ)
            while len(line) < 7 and not line.endswith(b"\n"):
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not ready.select(remaining):
                    raise TimeoutError("compiler did not answer")
                chunk = self.proc.stdout.read(7 - len(line))
                if not chunk:
                    break
                line.extend(chunk)
        self.log.seek(0)
        diagnostic = self.log.read()
        if line not in (b"ok\n", b"failed\n") or self.output.exists():
            raise RuntimeError((line, self.proc.poll(), diagnostic[-1200:]))
        self.count += 1
        return subprocess.CompletedProcess(self.proc.args, int(line == b"failed\n"), b"", diagnostic)

    def _stop(self, abort=False):
        proc, self.proc = self.proc, None
        self.count = 0
        if proc is None:
            return
        try:
            proc.stdin.close()
            if not abort and (proc.wait(timeout=20) or proc.stdout.read()):
                raise RuntimeError("unclean check session shutdown")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdout.close()

    def __exit__(self, kind, error, trace):
        try:
            self._stop(abort=kind is not None)
        finally:
            self.log.close()
            self.tmp.cleanup()
