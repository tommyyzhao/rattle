# SPDX-License-Identifier: Apache-2.0
"""Expected signal terminations for tests run directly, without a shell."""
from pathlib import Path
import re
import signal

from differ_run import same_output
from edge_outcome import outcome


FIRST_PANICS = {f"first_programs/{name}/src/main.rt" for name in (
    "bowling_night", "dungeon_crawl", "grocery_receipt", "matrix_product", "meter_ring_buffer", "weekly_timesheet")}

# Mirror the individual program_test roots and outputs. A new test in one
# of these directories must not inherit permission to crash.
OVERFLOWS = {"language/futures/aborts/holds_itself.rt", "language/futures/aborts/long_chain.rt"}
ABORTS = {"main/never.rt", "panic/src/main.rt", "library/simd/past_the_end.rt",
          "programs/destructors/late/src/main.rt", "programs/keyed/nested/src/main.rt"}
SILENT = ABORTS | OVERFLOWS | {"library/process/hooks.rt", "dialect/polls/src/main.rs"}
MIXED = {f"library/integers/mixed_signs/{name}.rs" for name in (
    "add_signed_above", "add_signed_below", "add_unsigned_above",
    "sub_signed_above", "sub_signed_below", "sub_unsigned_below")}
SIMD = {f"library/simd/{name}.rt" for name in ("sum_overflows", "difference_overflows", "zero_divisor")}
SHORT = MIXED | SIMD | {"dialect/panics/generic.rt", "dialect/panics/late_poll.rt",
                        "library/integers/methods.rt", "library/io/vectored.rs", "library/parsing/radix.rt"}
EMPTY = OVERFLOWS | ABORTS | MIXED | SIMD | {f"dialect/panics/{name}.rt" for name in (
    "add", "divide", "divide_by_literal", "from_macro", "generic", "index", "index_by_path",
    "index_mut_by_path", "late_poll", "multiply", "range", "remainder", "shift", "signed_add",
    "signed_subtract", "subtract", "wide_shift", "wide_shift_back", "word_shift")}
REFERENCE = {f"language/reference/{name}/main.rt" for name in (
    "integers/divide_by_zero", "integers/divide_overflow", "integers/multiply", "integers/negation",
    "integers/overflow", "integers/remainder_by_zero", "integers/remainder_overflow", "integers/shift",
    "integers/shift_negative", "integers/shift_right", "integers/subtract", "results/expect_err",
    "results/unwrap", "strings/boundary", "vectors/index", "vectors/range", "vectors/remove")}
LIBRARY = {f"library/{name}" for name in (
    "formatting/expect.rt", "formatting/panics.rt", "formatting/unwrap.rt", "formatting/failed_impl.rt",
    "formatting/failed_print.rt", "integers/methods.rt", "io/vectored.rs", "parsing/radix.rt",
    "process/hooks.rt", "text/text.rt", "values/impls.rt")}
# Values are stdout paths relative to tests, or None for an empty stream.
TRAPS = dict.fromkeys(EMPTY)
TRAPS.update({p: str(Path(p).with_suffix(".stdout")) for p in REFERENCE | LIBRARY})
TRAPS.update({p: str(Path(p).parents[1] / "expected.txt") for p in FIRST_PANICS | {"dialect/polls/src/main.rs"}})


def agree(program, left, right, tests, *, optimizer=False):
    if not same_output(program, left, right):
        return False
    if program not in (TRAPS if optimizer else FIRST_PANICS):
        return left.returncode >= 0
    expected = -signal.SIGTRAP if program in OVERFLOWS else -signal.SIGILL
    if left.returncode != expected:
        return False
    fixture = TRAPS[program]
    if left.stdout != ((tests / fixture).read_bytes() if fixture else b""):
        return False
    if program in SILENT:
        return not left.stderr
    if program in SHORT:
        return bool(re.fullmatch(rb"panicked: [^\n]+\n", left.stderr))
    if program == "library/formatting/panics.rt":
        return bool(re.fullmatch(rb"thread 'main' panicked at [^\n]+:\d+:\d+:\n"
                                 rb"assertion `left == right` failed: 5 is odd\n  left: 1\n right: 0\n", left.stderr))
    try:
        outcome(left, "rattle", program)
    except ValueError:
        return False
    return True
