# SPDX-License-Identifier: Apache-2.0
"""Check the line-oriented I/O shared by the native replay examples."""
import select
import subprocess


def check_stream(binary, first, middle, last, expected):
    # Wait for a reply before sending the rest. A whole-batch reader would
    # deadlock here with an interactive caller waiting for the first result.
    with subprocess.Popen([binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as child:
        try:
            child.stdin.write(first + b"\r\n")
            child.stdin.flush()
            if not select.select([child.stdout], [], [], 10)[0]:
                raise TimeoutError(f"{binary.name} did not respond before EOF")
            # Cross several buffer boundaries. No size cap or final LF is required.
            out, err = child.communicate(middle.ljust(65537) + b"\r\n" + last, timeout=10)
        finally:
            if child.poll() is None:
                child.kill()
        if child.returncode or err or out != expected:
            raise ValueError(f"{binary.name} stream: exit {child.returncode}, stdout {out[:120]!r}, stderr {err[:120]!r}")
