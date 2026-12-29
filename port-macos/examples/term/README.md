# Evaluating a bounded expression

Run `python3 test-term.py` from `port-macos` with a native compiler in
`build/rattle-a64` and `rustc` on the path. The test compares the same
[evaluator](term.rt) compiled three ways against a Python reference that
uses the original expression trees and unbounded integer arithmetic.
The Rust build omits the Rattle-specific attribute on the [I/O adapter](main.rt).
This is a synthetic execution fixture. It has no AnTT proof.

For independent replay, run `python3 test-term.py --emit-corpus > term.tsv`
from the same directory. This requires only Python. Each of the 144,291
rows is one input, a tab, the expected output and a newline. Preserve the
empty input case. The SHA-256 of the file is
`825622e6e670d53d94afc3761b0940bcdbbd734f487a052e03d312b3e3a3fd4c`.
The exhaustive portion covers all trees of one through seven nodes over
the literals i32 minimum, −1, 0, 1 and i32 maximum at budgets 0 through 8.

The native test also runs nine cases outside the replay file. Two select
literals at indices 4,096 and 8,190 after skipping a deep branch. The third
rejects 8,192 separate roots. Three full trees place the root at index
8,191 and exercise both addition operands and all three conditional operands
at their highest possible indices. Each tree returns a value at depth three
and reports exhaustion at depth two. These extra cases leave the published
file and its digest unchanged.

Each line starts with a depth budget from 0 through 32 and a postfix
expression of at most 8,192 tokens. A decimal literal must fit in an i32.
`a b +` adds with overflow checking. `c z n ?` evaluates `c`, then evaluates
only `z` if the result is zero or only `n` otherwise.

| Line | Output | Reason |
|---|---|---|
| `2 0 7 2147483647 1 + ?` | `7` | The overflowing branch is skipped. |
| `3 1 7 2147483647 1 + ?` | `overflow` | The same branch is selected. |
| `1 2 3 +` | `exhausted` | The root takes one level and each child needs another. |
| `0 2 +` | `invalid` | Missing operands are rejected before evaluation. |

Parsing validates even the unselected branch. It stores nodes in a flat
array and removes each operand from the stack as it builds a parent. This
prevents cycles and shared subtrees, so a visited node is evaluated once.
The parser checks the node count before assigning each index. Counts use
`usize` and indices use `u16` because even the last index is at most 8,191.
If the input limit changes, check that the index type still covers it.
Addition reports the first error from left to right. The depth budget is
per path. The adapter processes one UTF-8 line at a time, reusing its buffer.
It accepts LF, CRLF and a final line without a newline. The longest line
determines input buffer size, with no byte cap. An input error on a later
line can occur after earlier results have been printed.
