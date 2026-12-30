#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run linked code proofs, then require failures for independent faults."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
FAULTS = (
    ("wrong sum", (("0xAB110000", "0xEB110000"),)),
    ("spill outside the frame", (("0xF81D80A0", "0xF81000A0"), ("0xF85D80A0", "0xF85000A0"))),
    ("return to the wrong address", (("0x100000D0", "0x100000F0"),)),
)


def check(checker, project, fault=None, theorem="optimized_result"):
    result = subprocess.run([checker, "check", "--no-cache", "src"], cwd=project,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=240)
    if not fault:
        if (result.returncode or "0 not," not in result.stdout or "0 with holes" not in result.stdout
                or re.search(r"\b[1-9][0-9]* (?:rejected|with holes)", result.stdout)):
            raise RuntimeError(result.stdout[-1800:])
        print("linked proof accepted")
    else:
        diagnostics = [line for line in result.stdout.splitlines() if line.startswith("src/Linked.antt:")]
        if result.returncode != 1 or not any(f"in `{theorem}`" in line for line in diagnostics):
            raise RuntimeError(f"{fault}: expected a failed optimized result proof\n{result.stdout[-1800:]}")
        print(f"rejected {fault}")


def main(checker):
    # Keep relative dependency mounts valid. Every mutation starts from
    # the original linked image and leaves the checkout unchanged.
    with tempfile.TemporaryDirectory(dir=HERE.parent) as tmp:
        project = Path(tmp)
        shutil.copy(HERE / "antt-project.json", project)
        shutil.copytree(HERE / "src", project / "src")
        check(checker, project)
        image = project / "src/Image.antt"
        original = image.read_text()
        for fault, changes in FAULTS:
            text = original
            for old, new in changes:
                if old not in text:
                    raise ValueError(f"{fault}: expected {old} in the current image")
                text = text.replace(old, new)
            image.write_text(text)
            check(checker, project, fault)
        image.write_text(original)
        release = project / "src/ReleaseImage.antt"
        text = release.read_text()
        if text.count("0x8B0600E7") != 1:
            raise ValueError("expected one ADD in the O3 image")
        release.write_text(text.replace("0x8B0600E7", "0xCB0600E7"))
        check(checker, project, "wrong O3 sum", "release_result")
        release.write_text(text)
        words = project / "src/WordImage.antt"
        original = words.read_text()
        for fault, before, after, theorem in (
                ("add instead of subtract", "0xCB0600E7", "0x8B0600E7", "difference_result"),
                ("square instead of product", "0x9B067CE7", "0x9B077CE7", "product_result"),
                ("reversed unsigned selection", "0x9A8730C7", "0x9A8720C7", "larger_result")):
            if original.count(before) != 1:
                raise ValueError(f"expected one {before} in the O3 arithmetic image")
            words.write_text(original.replace(before, after))
            check(checker, project, fault, theorem)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checker", type=Path)
    main(parser.parse_args().checker.resolve())
