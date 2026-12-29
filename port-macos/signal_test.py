# SPDX-License-Identifier: Apache-2.0
"""Run the signals fixture's ready / TERM exchange under a single deadline."""
import os
import select
import signal
import subprocess
import time


class _Output:
    """Count every unexpected byte, retaining only the end for diagnostics."""

    def __init__(self):
        self.size = 0
        self.tail = b""

    def add(self, data):
        self.size += len(data)
        self.tail = (self.tail + data)[-100:]

    def __str__(self):
        return f"{self.size} bytes ending in {self.tail!r}"


def run_signals(command, cwd, expected, timeout=60):
    if not expected:
        raise ValueError("empty signal readiness fixture")
    deadline = time.monotonic() + timeout
    with subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        try:
            ready = b""
            out, err = _Output(), _Output()
            streams = [child.stdout, child.stderr]
            # A child can fill stderr before it prints the marker. Drain both
            # pipes throughout, including while the TERM handler exits.
            while streams:
                left = deadline - time.monotonic()
                readable = select.select(streams, [], [], left)[0] if left > 0 else []
                if not readable:
                    if ready == expected:
                        raise ValueError("timeout after TERM")
                    raise ValueError(f"timeout waiting for readiness, got {ready!r}")
                for stream in readable:
                    part = os.read(stream.fileno(), 16384)
                    if not part:
                        streams.remove(stream)
                    if stream is child.stderr:
                        err.add(part)
                    elif ready == expected:
                        out.add(part)
                    else:
                        need = len(expected) - len(ready)
                        ready += part[:need]
                        if not part or not expected.startswith(ready):
                            raise ValueError(f"expected readiness {expected!r}, got {ready!r}")
                        if ready == expected:
                            out.add(part[need:])
                            if child.poll() is not None:
                                raise ValueError(f"exited before TERM with status {child.returncode}")
                            child.send_signal(signal.SIGTERM)
            child.wait(timeout=max(0, deadline - time.monotonic()))
            # The program returns the signal number. Signal death would be -15.
            if child.returncode != 15 or out.size or err.size:
                raise ValueError(f"after TERM: status {child.returncode}, "
                                 f"extra stdout {out}, stderr {err}")
            return subprocess.CompletedProcess(command, child.returncode, ready, b"")
        except subprocess.TimeoutExpired as exc:
            raise ValueError("timeout after TERM") from exc
        finally:
            if child.poll() is None:
                child.kill()
