#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Experiment on a disposable Linux CLI tree. Elide encoding only for /dev/null."""
import argparse
from pathlib import Path

MARKER = "    let mir = match session.check(pool) {"
CHECK = """    // The developer driver requests no artifact. Keep the full check
    // and validate dependency layouts before reporting any result.
    if arguments.output == "/dev/null" {
        let outcome = session.check(pool);
        check_layouts(arguments, &session)?;
        let answer = match &outcome {
            Ok(_) => Ok(()),
            Err(errors) => Err(render::errors(&session, errors)),
        };
        // As in finish(), this one-shot process exits after this command.
        std::mem::forget((session, outcome));
        return answer;
    }
"""


def stage(tree):
    steps = tree / "rattle/compiler/cli/src/steps.rt"
    text = steps.read_text()
    if text.count(MARKER) != 1 or CHECK in text:
        raise ValueError("unexpected MIR driver or already staged")
    steps.write_text(text.replace(MARKER, CHECK + MARKER))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    stage(parser.parse_args().tree)
