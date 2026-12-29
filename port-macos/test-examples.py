# SPDX-License-Identifier: Apache-2.0
"""Build and run the native example oracles on Apple Silicon."""
from pathlib import Path
import subprocess
import sys
import tempfile

PORT = Path(__file__).resolve().parent
CASES = [
    ("search", "count_lines", "count"),
    ("gtfs", "gtfs_join", "gtfs"),
    ("gtfs", "transfers", "transfers"),
    ("inference", "linear", "linear"),
    ("replay", "replay", "replay"),
    ("replay", "journal", "journal"),
]


def run(*args):
    subprocess.run(args, cwd=PORT, check=True)


def main():
    if not __debug__:
        sys.exit("The example oracles need Python assertions enabled")
    examples = PORT / "examples"
    pipeline = examples / "replay/test_pipeline.py"
    # CI records these directories as manual. Don't silently skip a new test.
    covered = {examples / folder / f"test_{test}.py" for folder, _, test in CASES}
    missing = set(examples.glob("*/test_*.py")) - covered - {pipeline}
    if missing:
        sys.exit(f"Add these tests to the example runner: {sorted(map(str, missing))}")
    with tempfile.TemporaryDirectory() as tmp:
        for folder, program, test in CASES:
            source = examples / folder / f"{program}.rt"
            binary = Path(tmp) / program
            run("./compile.sh", source, binary)
            binaries = [binary]
            if program == "linear":
                baseline = Path(tmp) / "linear-base"
                run("./compile.sh", "--proved", source, baseline)
                binaries.append(baseline)
            run(sys.executable, "-B", source.with_name(f"test_{test}.py"), *binaries)
    # The restart test builds its own workers with both generators.
    run(sys.executable, "-B", pipeline)


if __name__ == "__main__":
    main()
