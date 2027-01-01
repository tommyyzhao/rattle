#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Enable the developer-only check loop on a disposable Linux rebuild tree."""
import argparse
from pathlib import Path


def stage(tree):
    cli = tree / "rattle/compiler/cli/src"
    arguments = cli / "arguments.rt"
    steps = cli / "steps.rt"
    changes = {}
    for path, replacements in (
        (arguments, [
            ("self.is_incremental && !matches!(self.step, Step::Build)",
             "self.is_incremental && !matches!(self.step, Step::Build) && !(matches!(self.step, Step::Mir) && !self.watches)"),
            ("only `build` takes `--incremental` or `--watch`", "expected mir --incremental for a check session"),
        ]),
        (steps, [
            ("        Mode::OneShot,\n", "        if arguments.is_incremental { Mode::Incremental } else { Mode::OneShot },\n"),
            ("    let mir = match session.check(pool) {", """    if arguments.is_incremental {
        return check_session(arguments, pool, session);
    }
    let mir = match session.check(pool) {"""),
        ]),
    ):
        text = path.read_text()
        for old, new in replacements:
            if text.count(old) != 1:
                raise ValueError(f"unexpected {path}: {old}")
            text = text.replace(old, new)
        changes[path] = text
    changes[steps] += Path(__file__).with_name("check-session.rt").read_text()
    for path, text in changes.items():
        path.write_text(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    stage(parser.parse_args().tree)
