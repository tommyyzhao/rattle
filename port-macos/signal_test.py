# SPDX-License-Identifier: Apache-2.0
"""Run the signals fixture's ready / TERM exchange under a single deadline."""
import os
import select
import signal
import subprocess
import time


def run_signals(command, cwd, expected, timeout=60):
    if not expected:
        raise ValueError("empty signal readiness fixture")
    deadline = time.monotonic() + timeout
    with subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        try:
            ready = b""
            while ready != expected:
                left = deadline - time.monotonic()
                if left <= 0 or not select.select([child.stdout], [], [], left)[0]:
                    raise ValueError(f"timeout waiting for readiness, got {ready!r}")
                part = os.read(child.stdout.fileno(), len(expected) - len(ready))
                ready += part
                if not part or not expected.startswith(ready):
                    raise ValueError(f"expected readiness {expected!r}, got {ready!r}")
            if child.poll() is not None:
                raise ValueError(f"exited before TERM with status {child.returncode}")
            child.send_signal(signal.SIGTERM)
            tail, err = child.communicate(timeout=max(0, deadline - time.monotonic()))
            # The program returns the signal number. Signal death would be -15.
            if child.returncode != 15 or tail or err:
                raise ValueError(f"after TERM: status {child.returncode}, "
                                 f"extra stdout {tail[:100]!r}, stderr {err[:100]!r}")
            return subprocess.CompletedProcess(command, child.returncode, ready, err)
        except subprocess.TimeoutExpired as exc:
            raise ValueError("timeout after TERM") from exc
        finally:
            if child.poll() is None:
                child.kill()
