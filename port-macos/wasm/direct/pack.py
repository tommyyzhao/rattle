# SPDX-License-Identifier: Apache-2.0
"""Flatten only the definitions needed by the single-file AnTT Wasm checker."""
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]


def template(flags, native):
    def part(path, start, end=None):
        s = path.read_text()
        return s[s.index(start):s.index(end) if end else None].strip()

    model = (ROOT / 'formal/Wasm.antt').read_text()
    imports = model[model.index('from Prim.'):model.index('pub data Slot')]
    imports = imports.replace('from native.Bool use eqb, ltb\n', '')
    imports = imports.replace('use Bool,', 'use false, true, Bool,').replace('use List,', 'use ◌++◌, List,')
    imports = imports.replace('use bit_and,', 'use Ordering, compare, zero, suc, ◌/◌, bit_and,')
    # The Wasm checker pack ships std only. Keep the native boolean comparisons
    # verbatim, renaming the less-or-equal helper to avoid the LEB encoder.
    comparisons = part(native / 'Bool.antt', 'abbrev pub leb :', 'pub leb-eq-true_iff').replace('leb ', 'le_bool ')
    return '\n\n'.join([
        '-- Copyright 2026 Anthropic PBC\n-- SPDX-License-Identifier: Apache-2.0',
        imports, part(native / 'Compare.antt', 'abbrev pub is_eq :'), comparisons,
        part(flags / 'Translation.antt', 'pub data Expr', '-- Load exactly'),
        model[model.index('pub data Slot'):],
        part(flags / 'Source.antt', 'abbrev Bytes', '-- The postcondition'),
        part(ROOT / 'direct/Format.antt', 'unfoldable pub size :'),
    ]) + '\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--flags', type=Path, default=REPO / 'rattle/compiler/backend/arm64/model/tests/flags/src')
    parser.add_argument('--native', type=Path, default=REPO / 'antt/lib/native/src')
    args = parser.parse_args()
    with args.output.open('x') as file:
        file.write(template(args.flags, args.native))
