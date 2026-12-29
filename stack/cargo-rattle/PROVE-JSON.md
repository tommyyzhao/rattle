# `cargo rattle prove --message-format json`

`cargo rattle prove` prints each open proof goal as text for a person. With `--message-format json` (Cargo's
word for it) it prints the same goals as data: one JSON object per line on standard output, for an editor or
a script. The status lines (`Proving ...`) stay on standard error, as they do in Cargo.

```console
$ cargo rattle prove --message-format json > goals.jsonl
```

Every line has `reason` and `version`. `version` is `1`. A reader skips a line whose `reason` it does not
know, and refuses a `version` that it does not know. This fork adds an optional `provenance` object to
goals and unfolding suggestions in version 1. Readers should ignore unknown fields. Treat missing
provenance as unknown, including on older version 1 streams.

| `reason` | One line for | When |
|---|---|---|
| `goal` | a goal that is not proved | each open goal that the compiler printed |
| `unfold-suggestion` | a verified `unfolding` + `grind` suggestion | after the `goal` lines, for each open goal closed by unfolding one of the top 3 crate specs (`--no-unfold` omits it; `--unfold-seconds` sets the total time budget) |
| `error` | any other error or warning of a step | each one that is not about goals |
| `prove-finished` | the end | always the last line, whatever way `prove` ended |

## A `goal` line

| Field | Holds |
|---|---|
| `id` | The line's number among the `goal` and `error` lines of this run, from 0 |
| `kind`, `severity`, `code` | `"goal"`, `"error"` and `"rattle.open-goal"` |
| `status` | `"open"`: the crate has no tactic or no answer for it. `"refused"`: the tactic ran and did not prove it. `"timed_out"`: the tactic stopped at a limit of its own (its notes say so) |
| `crate` | The crate that the goal is in |
| `declaration` | The function. `declaration_at` is its `line` and `column` |
| `name` | The goal's name, such as `overflow_add-result`. `proofs/` answers it as `FUNCTION-NAME` |
| `message` | What the goal says |
| `file`, `line`, `column` | Where it comes from. `file` is relative to the folder of `Rattle.json`. `line` is the compiler's own. `column` is the first character on that line that is not a blank, from 1, in characters: the compiler prints no column of a goal. Without a line, the place is the function's |
| `facts` | What may be used, in the order printed, each with `name`, `text` and `given` (a `given` line of the compiler). A fact that the compiler says is `no longer known` is not in the list of a later goal |
| `notes` | The lines that the compiler printed under the goal, such as a tactic's reason and the values that break the goal, without their `--` |
| `paste` | The texts that the compiler says to put into `proofs/`, each with `purpose` (`"answer"`, `"default_tactic"`, `"invariants"`, `"other"`), `file` (as the compiler names it: `"proofs/"` stands for any file there) and `text`. An `answer` is only on the goal that it answers |
| `broken_by` | `null`, or the values that the tactic printed for this goal, in the user's names, and what `prove` knows of them (below). `--no-values` leaves it `null` |
| `provenance` | How the driver inferred the status, extracted values and observed any replay (below) |

On a goal, `provenance.status` is `text_heading` for an unanswered goal, `text_limit_words` for
a limit phrase in a tactic note, or `text_fallback` for the remaining refusals. These are inferences
from compiler output. A phrase such as “gave up” cannot establish a resource type or a limit value.
`provenance.values` is `text_notes` when the driver extracted values, including when it later ran them.
`provenance.replay` is `unproved_run` only when the driver reports a run. Each is null when absent.

The names `id`, `kind`, `severity`, `code`, `declaration` and `message` are those of an entry in
[the diagnostic index](../../rfcs/0000-diagnostic-index.md), so that a producer inside the compiler can fill the
same entries one day. This is not that document: it has no `schema`, and a place is a line and a column, not bytes.
The compiler prints goals only as text, and this reads that text. Lines of it that no field holds (a note on
what a loop's invariant is until `Invariants.antt` gives it) are not in the line: run without the flag to see them.

An `unfold-suggestion` line is emitted after the `goal` lines of a failed `theorem` step (so editors see goals
immediately before unfolding probes run), one line per goal closed by unfolding one of the top 3 `unfoldable pub`
specs of the crate. It has `goal_id` (the `id` of the preceding `goal` line), `crate`, `declaration`, `name`,
`spec` (the spec function unfolded), `module` (its AnTT module), `file` (`"proofs/Lib.antt"`), and `text`
(the block appended by this probe).
`requires_goal_ids` lists, in application order, the goal IDs of all earlier suggestions
included in this probe's copy of the same crate's file. Start with the original file and
apply those blocks once, then this block. For each append, remove all trailing CR and LF
characters from the current text, preserving internal line endings. If any text remains,
append two LF characters before the block. Use the block's UTF-8 bytes as given. Later blocks can
reuse earlier imports and declarations. This list describes the checked context, which may
include more than the minimum needed. An empty list means no earlier blocks were used.
Older producers can omit the field, in which case the prerequisites are unknown.
The `provenance.probe` field distinguishes two kinds of evidence.

- `exit_zero` requires a successful theorem step with a fresh, nonempty theorem file.
- `remaining_goals_text` means the step still failed, but the target declaration and goal
  were absent from a report containing only other open goals. The reported error count
  must match the number of diagnostic blocks. One block can list several goals.
  A missing count or a truncated report prevents this suggestion.

For a library the probe preserves `--then-typing` when checking its own contracts.
The probe does not run the subsequent typing step. Apply the suggestion and run
`cargo rattle prove` again to check the whole change. Neither kind of suggestion
changes the original run's verdict.
The driver omits a suggestion if the crate, declaration and goal name do not identify exactly
one goal in the current compiler step. Omitted blocks do not enter later JSON probes.
Goal IDs remain unique across the whole run.

### Binding a suggestion to a proof step and file

Use `cargo rattle prove --message-format json --diagnostic-context` for
the following additional version 1 fields. This option requires project
proof steps and cannot be used with `--check-kit`.

* Each `goal`, `error` and `unfold-suggestion` has an `invocation` object.
  Its `step` is a one-based ordinal in this run, including silent steps
  and kit rechecks. The `command` is the compiler step, such as `theorem`.
  The boolean `tests` records whether the driver passed `--tests`. Both
  diagnostic streams share the same invocation. Probes inherit the
  invocation of the original failed step.
* Every suggestion has `base_sha256`, the lowercase SHA-256 of the exact
  bytes of the original snapshot of `proofs/Lib.antt`, or null if the
  file was absent. An empty file has its own digest. An unreadable or
  invalid UTF-8 base yields no suggestion. The `probe_sha256` digest covers
  the full UTF-8 file written for that probe, including earlier blocks.
* Once a step starts, `prove-finished` includes `unfold_suggestions`, the
  number of emitted suggestions. Zero can mean no search, no closing
  probe or no unambiguous link. An absent field means unknown.
* The same terminal line includes `step_settings`, also saved in the
  successful proof record. This version 1 object lists the main driver
  steps reached in order, including silent steps and library rechecks.
  It excludes auxiliary probes. A missing report means unknown.

For `step_settings.version == 1`, check that `started` equals the length of
`steps`, the one-based `step` ordinals are consecutive, and `completed`
equals the number of completed rows. `started` counts entries into the
driver's step handler, including preparation. `wall_seconds_per_step` is
the configured timeout for each compiler process. The list ends at the
last step reached, including when a proof fails or is interrupted.

Each row carries the same `step`, `command` and `tests` as an invocation,
plus `scope` (`recipe` or `project`) and `crate` (project crate name or
null for recipe entries). Its `state` records how far it got.

| State | Evidence |
| --- | --- |
| `preparing` | The driver entered the step. Argument arrays and `returncode` are null. |
| `attempted` | The driver attempted execution. Process launch or termination is unconfirmed. `returncode` is null. |
| `returned` | The compiler returned the recorded `returncode`. Even zero can be followed by a missing output or a refused diagnostic report. |
| `completed` | The process returned zero and the driver's step checks passed. Later steps or final checks can still fail. |

`threads_args` and `step_limit_args` list the numeric argument tokens
following `--threads` and `--step-limit` in the final command, as decimal
strings in order. A missing or nonnumeric value gives a null element.
An empty array means the flag was absent. A recipe can supply its own
arguments, and the driver can append a limit. Retain repeated values.
These fields describe requested settings. They do not measure resource
use or establish which limit caused a failure.

Require a terminal line and check the counts before using a suggestion.
Match the invocation, crate, declaration and name to the preceding goal
with that ID. Require the earlier suggestion IDs for the same invocation
in exactly the order listed. Check the original file against the base,
reconstruct each probe as described above and compare the digest before
offering an edit. Recheck after editing. These fields describe one file
and one run. They cannot establish that other proof inputs are unchanged.

An `error` line has `id`, `kind` (`"error"`), `severity` (`"error"` or `"warning"`), `code` (or `null`), `crate`,
`message` (the first line), `file`, `line` and `column` (or `null`), and `rendered`, the compiler's whole text for it.
For project steps, `crate` names the crate being checked. A dependency's bodies step names
that dependency, and a whole-program verdict names the program being judged.
Text that is not in an `error:` or `warning:` block, such as `found 1 error`, goes to standard error.

## `broken_by`

A refused goal often carries values at which everything known holds and the goal fails (`grind_qf` and `omega`
print them). `broken_by` is those values under the user's names, with one sentence for a person. It is `null` for a
goal with no values (the default tactic prints none for many goals about lists), for one that a tactic gave up on,
and with `--no-values`.

| Field | Holds |
|---|---|
| `how` | `"ran"`: only with `--run-values`; the function was built with `rattle build --unproved` and run on the values, and `ran` says what came back. `"fits"`: the values fit everything that is known at this point, nothing more. It is a hint that the code is wrong there, or that an invariant or a `requires` is missing, and never a counterexample: a weak loop invariant gives values that the program never reaches |
| `function`, `place`, `what` | The function, `file:line` of the goal, and what the goal asks, in words |
| `values` | Each with `name` (as the contract names it: `a`, `balance.old`, `x.new`, `v.len()`, `now.i` for a loop's state, a bare name for what a step made), `value` (a number as text), `prover` (the prover's own term) and `group` (`"arg"`, `"loop"` or `"step"`). Within a goal, use `prover` as the key. Distinct terms may share a display name, even within a group. |
| `caveat` | `null`, or what the tactic itself says makes the values a weaker claim (it left out facts, or did not read some) |
| `claim` | For a goal that is only about the arguments (an overflow, a bound): `claim`, the goal in the user's names, and `numbers`, with the values put in. Only when it computes to false |
| `ran` | `null`, or the run: `call` (`midpoint(2147483648, 2147483648)`), `outcome` (`"returned"`, `"panicked"`, `"ended"`), `returned` (what it printed, or `null`), `after` (a `&mut` parameter as the call left it), `clause` (the `ensures` clause that the goal is about), `holds` (`true` or `false` if `prove` could compute the clause on the run, else `null`), `expected` (for `result ≡ E`, the value of `E`) and `numbers` (the clause with the numbers put in) |
| `text` | The sentence that `prove` prints under the place of the function |

A run is made only for a goal of an `ensures` clause, of a plain `pub fn` at the top of a library crate whose
parameters are whole numbers, bools and `&mut` of them, with a value for each, and whose `requires` is computed true
on them. The build checks each index, sum, division and shift as it runs, so on numbers that make a sum overflow
`outcome` is `"panicked"`, and `returned`, `clause` and `holds` are `null`.
When `holds` is `true` the values are no run of the program: the facts lack something that the code never does.

Replay requires an explicit value for each input in the tactic notes. A scalar uses `known.args.x` and
a mutable argument uses `known.args.x.old`. Its `.new` value describes the post-state. A blanket zero
default cannot establish which parameters the tactic considered. Conflicting bindings, unreadable
argument values, extra arguments and unexpected projections prevent replay. Identical repetitions
are harmless. The reader omits conflicting terms from `values`. When no named values remain,
`broken_by` is null. The original notes remain available on the goal.

## The last line

This fork adds an optional `resource_limit` object in version 1. For a driver wall timeout it gives
`source: "driver"`, `cause: "wall"`, `unit: "seconds"` and the configured `limit` for one step.
For a compiler limit (exit 3), the existing verdict remains `"refused"`. The object gives
`source: "compiler"`, `cause: "unknown"`, and null `unit` and `limit`. The compiler exit alone
cannot say which budget ran out. `used` is null in both cases. A goal's text or the time
budget for optional unfolding suggestions cannot produce a terminal resource attribution.

An AnTT step exhaustion can also reach the driver as compiler exit 1.
For example, the native theorem step can reject a valid identity function
under `--step-limit 1` with a completed, empty lint report. By default the driver
reports `"refused"` with status 101 and no typed `resource_limit`. Absence
of this field does not rule out exhaustion. Do not infer a cause or usage
from the requested limit or parse a diagnostic to fill this gap. A task
can have a lower active ceiling, and a multi-step charge can fail before
the completed step count reaches that ceiling.

Use `cargo rattle prove --resource-json --message-format json` with a matching
compiler and checker to request direct AnTT observations. On a project
theorem exit of 1, the driver reads a fresh `OUTPUT.resources.json` from
`rattle theorem --resource-json`. The refusal still has status 101.
The final line's optional `theorem_resources` object has version 1, `crate`
and `tests`. A missing, invalid, oversized (over 1 MiB) or mismatched report
has `status` set to `unavailable`. A crash or a driver timeout never uses it.

Valid reports have scope `direct-theorem-errors`, the final `error_count`
and an ordered `limits` array. Each entry gives a zero-based `error_index`
in the compiler's final error list before rendering. This is independent
of the output lines and goal IDs. The `cause` is one of `steps`, `toil`,
`memory-limit`, `rows`, `stack`, `ids`, `term-arena`, `memory` or `unknown`.
`limit` is the checker's bound for that resource, `steps` counts completed
steps and `bytes` is the checker's byte figure, distinct from process RSS.
Each figure is an unsigned 64-bit integer or null when unavailable.

When every final error is a direct step exhaustion, `resource_limit`
also gives `source` as `compiler`, `cause` and `unit` as `steps`, and the
common `limit` if all agree. Otherwise the bound is null. Only a single
finding supplies `used` (completed steps). Multiple tasks keep their
individual usage in the array and `used` is null. Mixed errors keep their
individual observations. No text matching is involved. An empty list covers
only direct errors from the final theorem check. Earlier failures, retries,
rewritten errors, other proof steps and host resource usage are outside
this scope.

Use `cargo rattle prove --tactic-json --message-format json` for refusals
where a tactic stopped at its own ceiling. A matching compiler and checker
are required. The driver requests `rattle theorem --tactic-json` on project
theorems and reads a fresh `OUTPUT.tactics.json` only on exit 1. The
`prove-finished` verdict remains `refused` with exit status 101. This
option can be used alongside `--resource-json` and cannot be combined
with `--check-kit`.

The optional `theorem_tactics` object uses the same version 1 header,
scope, error numbering, size limit and unavailable status as
`theorem_resources`. Its ordered `tactics` array replaces `limits`.
Each entry identifies one direct, unreclassified checker finding.

    {"error_index":0,"cause":"tactic-ceiling","unit":"steps","reported_ceiling":2,"effective_limit":null,"used":null}

`reported_ceiling` is the unsigned 64-bit step count named by the
selected diagnostic. An enclosing allowance can constrain the work,
and a retry can retain a finding from a different attempt. The checker
does not attribute effective allowance or actual usage to this finding,
so both fields stay null. These entries never populate `resource_limit`.
An empty array says nothing about recovered failures or nested findings.
If both reports validate but disagree on error count or assign both
causes to one error index, the driver marks both unavailable.

The compiler displays at most 100 theorem errors. Both reports cover the
full list, including findings beyond that cutoff. A write failure appears
after the original proof diagnostics and their count. The compiler still
attempts the other requested report. The driver can use a valid report
when its companion is unavailable. Matching counts alone cannot establish
that two reports came from the same run. Use a separate output directory
for each concurrent run.

When a compiler step dies by signal or exits with a status of 128 or higher,
the driver reports `"failed"` with `exit_status` 102. The optional version 1
field `compiler_returncode` preserves the child's return code. On Linux,
`-9` means SIGKILL and `137` means a numeric exit. Neither establishes which
resource, if any, ran out. There is no `resource_limit` for a crash.
Earlier builds labeled driver status 102 as `"refused"` and omitted the child
code. Treat that combination as a failed run with unknown child status.
An ordinary child exit of 102 follows the usual refusal path with driver status 101.

`verdict` is `"proved"`, `"refused"` (a step failed: goals or errors came before), `"timed_out"` (a step ran for
more than an hour) or `"failed"` (`prove` could not start or was stopped: `message` says why). `exit_status` is
the status of `cargo rattle prove`. `goals` and `errors` count the lines above. Nothing is proved unless the verdict
is `"proved"`. A stream with no `prove-finished` line was cut off.
`alone` names the libraries that were proved and that no proved program uses. Some
checks run only on a whole program, so a yes says less of those libraries. The key
is present only when there is such a library. `--check-kit` prints no JSON.

### Validation performed by the proof driver

A successful `prove-finished` report and the saved proof record carry the same
`proof_validation` object. When `status --json` reads that record, the object
describes the **last proof**, even if the files have since changed. Read the
current coverage separately. A missing object means unknown. Older records
remain readable. Consumers must check `version` before interpreting the fields.

| Version 1 field | Meaning |
| --- | --- |
| `version` | Integer 1 |
| `compiler`, `kit_files` | Each is `byte-hash` for a fresh comparison of file contents or `prior-seal` for a previous check accepted using file metadata. The compiler can use its seal while the listed payload files are hashed again. The driver always reads and hashes `KIT.json`. |
| `end_check` | `metadata-match` means the final compiler and kit metadata matched the initial inventory. This check does not reread every byte. |
| `library` | `prebuilt` uses the checked files in the kit. `replayed` means the library and logic recipe completed during this run. |
| `step_cache`, `reused_steps` | `enabled` or `disabled` for the project step cache, and the number of steps that restored cached files. An enabled cache can have zero hits. |
| `threads` | Driver thread setting for steps that take `--threads`. Individual steps may use fewer threads. |
| `step_limit` | Explicit driver kernel step budget, or `null` when the driver supplied none. A recipe can still specify its own limit. |
| `wall_seconds_per_step` | Driver timeout in seconds for one compiler process. |

Both `--no-cache` and `--recheck` read the compiler and kit payload bytes
and disable the project step cache. Only `--recheck` also replays the recipe.
This information alone cannot establish hermetic execution, memory limits,
or absence of changes that were reversed between checks.

### Environment observations in project bodies

The [language server](../lsp/README.md#open-proof-goals) accepts at most
8 MiB across all stdout events. The driver combines the requested reports
from multiple crates into one final event and escapes non-ASCII names.
Even individually valid reports can exceed the editor limit in aggregate.
Capture the full stream and exit status separately for large observation
runs. A failed run may have no saved proof record.

Use `cargo rattle prove --observe-body-env --message-format json` with a
compiler supporting `bodies --body-env-json`. This adds `body_env` to
`prove-finished` and, on success, to the proof record. Without the option
the field is absent. The flag leaves the proof cache policy unchanged.
It cannot be combined with `--check-kit`.

In version 1, `programs` maps each selected binary to its dependency order,
including the binary. For each name look in `project` or `kit_unobserved`.
The latter lists library crates supplied by the proof kit, even with
`--recheck`. A shared project dependency runs once. Before the driver
finishes preparing the project these inventories can be empty.

Each project entry has a `status` indicating what happened to its bodies step.

* `not-run` covers unvisited crates and standalone libraries without a program.
* `unavailable` means the step started but its evidence could not be used.
  Missing, malformed, duplicate-key, mismatched or oversized reports (over
  8 MiB per invocation) stop the requested run. A failed step contributes
  no report even if it wrote a file.
* `observed` and `incomplete` include the compiler's [version 1 report](../../rattle/docs/CONTRACTS-JSON.md#observed-environment-lookups-during-a-bodies-step)
  under `report`. Preserve repeated names and absent optional lookups.
  `incomplete` means truncation or unresolved ownership. The retained
  observations still count. The report contains names and presence flags
  only. This proof path targets `x86_64-linux` with test bodies erased.

The driver clears old outputs under the proof lock. It compares
`inputs_sha256` before and after each observed step, covering compiler
and kit identities, the step environment, ordered arguments, snapshot
source inventory and direct interfaces. Paths in arguments can differ
across checkouts. It checks `bodies_sha256` against the project bodies
before and after each program verdict. These checks assume a trusted
compiler and private output directory. They cannot detect a transient
change restored between reads.

`whole_program` is always false. An empty observation says nothing about
file reads, discarded expansions, proof phases or unobserved crates.
Use these reports as positive evidence of lookups. They cannot establish
purity, confinement, totality or a hermetic verdict of record.

### File includes in project bodies

Use `cargo rattle prove --observe-body-files --message-format json` with
a compiler supporting `bodies --body-files-json`. This adds `body_files`
to `prove-finished` and to the successful proof record. It uses the same
version 1 project entries, program order, unobserved kit list, statuses
and 8 MiB per-report limit as `body_env`. The option leaves cache policy
unchanged and cannot be used with `--check-kit`.

The [compiler report](../../rattle/docs/CONTRACTS-JSON.md#observed-file-includes-during-a-bodies-step)
counts successful `include_str` and `include_bytes` answers in retained
header expansions. Keep repeated frames. The limit is 4,096 nonempty
frames, each of which can contain multiple answers. The driver treats
truncation, unresolved ownership or a possibly saturated count of
2^64 − 1 as `incomplete`. A missing report is never an observed zero.

Request both options to collect both reports from a single bodies step.
For a given invocation the two entries have the same input and bodies
digests. Use the invoking crate to look up the entry. An owner can belong
to a dependency, and frame positions across reports are independent.
An invalid report stops the run. A valid sibling can still appear in the
failure diagnostic. A failed bodies step or changed bodies artifact
invalidates both entries for that invocation.

To summarize one binary, follow its `programs` order once. A caller with
zero includes can depend on a crate with two identical frames. Count both
frames for each binary that uses that crate, even when two paths in one
binary lead to it. Before combining the two kinds of evidence, require
matching program order, kit inventory and both digests for each paired
invocation. Keep any unmatched observation separate and mark the gap.
Neither a missing sibling nor an unobserved kit crate counts as zero.

These counts exclude speculative file prefetch and discarded expansions.
They contain neither included paths nor file contents. The invocation
digest does not bind arbitrary external file bytes. `whole_program` stays
false, including when both reports are empty.

### Contract warnings

Use `cargo rattle prove --message-format json --lint-contracts basic` or
`--lint-contracts more`. The second mode also checks for unmentioned results
and unmentioned new values. Without this option the field is absent and
consumers have no contract lint evidence. Source warnings from `check` are separate.

The optional `contract_lint` object on `prove-finished` has `version` 1,
`mode` and `steps` in invocation order. Each entry identifies the project
`crate` and whether it was compiled with `tests`. A run that stops early may
have only a prefix of the expected steps. Require both scopes for every
expected project crate before accepting coverage.
When a successful run writes `target/prove/record.json`, it includes the
same object beside the compiler, kit and program input hashes. Enabling
lint does not change the proof cache policy.

* `completed` reports the producer's `version`, `mode`, `count` and `findings`.
  Only a completed check with zero findings means the enabled rules were quiet.
* `no-tests` means there was no test harness and the compiler skipped that pass.
* `unavailable` means the driver received no valid report. An otherwise
  successful step with missing or invalid evidence stops the proof run.

Each finding has a lint `code`, `file`, bare `function` name, and zero-based
`start` and `length` in bytes of the compiler's source buffer. The `clause`
index is zero-based within the function. Function-wide findings use null
and the span of an anchor clause. Preserve repeated findings in order.
Diagnostics can also appear in the human-readable warning stream.

Newer v1 producers also emit `path` and `file_start` together. The first
is the qualified declaration path matched by module and full item span,
or null if no unique match was available. The second is the byte offset
in the file read by the compiler. Use it with `length` on that same input
snapshot. It equals `start` plus three if a UTF-8 byte-order mark was
stripped, or `start` without a mark. It is null for in-memory edits and
when preprocessing changed the remaining bytes. Treat missing fields as
unknown. A source path and direct clause index do not identify an
elaborated theorem or establish that the statement was proved.

The compiler writes `OUTPUT.lints.json` on `theorem --lint-contracts
--lint-contracts-json`, optionally with `--lint-contracts-more`. Each
invocation collects its own report, including on a warm proof run. Lint
finishes before proving, so a refusal can carry completed findings.
These are source heuristics on declared modules. Async functions are skipped
and reasoned suppressions apply. This field does not cover prebuilt crates,
certify a statement hash or establish that a contract is strong enough.

### Foreign declarations

On a successful run this fork includes `foreign_scan` in the final line and in
`target/prove/record.json`. It maps each selected project crate and its project
dependencies to observations from the source copies used by the proof steps.
It includes libraries proved alone. It excludes unrelated workspace members.
The scope is the union for the run, without any claim about call reachability.

Like the compiler, the scanner skips one leading UTF-8 byte-order mark
in each module source file. That rule does not change the bytes hashed
for the proof record or the contents of files read by `include_str!`.

| `state` | Meaning |
|---|---|
| `observed` | The scanner found no scan problems, skipped item macros, repeated qualified paths or declarations with uncertain membership. |
| `incomplete` | The scanner encountered problems, macros, repeated qualified paths or uncertain declarations and kept the names it could read. |
| `unavailable` | The scanner could not read the root or failed. `names`, `macros` and `problems` are null. |

`names` lists qualified foreign function names in source order by file and line.
For example, `fn apply(cb: extern "C" fn(u64));` in a foreign block contributes
only `apply`. A callback type does not declare a second function.

When `names` is nonempty, this fork also emits `declarations` in the same order.
Each entry has the qualified source `name`, crate-relative `file`, one-based
`line` of the identifier, the declared `abi` (default `C`) and a boolean
`uncertain`. Names retain source spelling, including raw identifiers.
A `link_name` does not replace the source name. Two modules can declare
the same local name on the same line. Keep the full paths and all entries.
Treat absent declaration details in older version 1 reports as unknown.

Within one crate, repeated qualified paths make the scan `incomplete` even
when the entries are identical. Both counters can still be zero. A consumer
comparing the scan with expanded contracts must check for duplicates on
both sides, including with older reports. Keep different crates, targets
and proof runs separate. The entries are in source order, so a merge by
qualified path requires sorting first.

The scanner sets `uncertain` when it detects attributes that may affect a
declaration, its block or its enclosing modules, including `cfg(test)` and
`cfg_attr`. It keeps those declarations in `names` and marks the crate
`incomplete` even when both counters are zero. A false flag only describes
the scan. It cannot establish that the compiler selected that declaration.

A `.rs` module whose `cfg_attr` can set `path` adds a scan problem even
when the default file has no foreign declarations. The scanner keeps any
declarations it finds along the default path as uncertain. It does not
evaluate the condition or follow the alternative path. Raw module names
retain their source spelling in reports, while disk lookup strips `r#`
from each module name (`mod r#type;` can load `type.rs`).

`problems` counts reported scan problems. `macros` counts macro definitions and
item calls skipped by the scanner, including qualified calls such as
`dep::declare!()` inside or outside a foreign block. The existing `assumed` list combines the
observed names across crates and is omitted when no names were found. Foreign
contracts are taken on trust. The driver warns on stderr about incomplete or
unavailable scans without changing the proof verdict.

Treat missing scan data on older version 1 streams as unknown. A consumer
requiring a complete inventory must reject missing, incomplete or unavailable
evidence. Even `observed` with empty `names` cannot certify purity. This lexical
scan has no compiler-expanded inventory, configuration filtering or accounting
for other assumptions such as axioms and builtin reads.

For a whole-program check, require the expected nonempty set of program names in
`target/prove/record.json` under `programs` from the same successful run.
A library-only `--recheck` can end with `"proved"` and zero open goals.
It lists the library in `alone` and replaces any previous program entries with an empty map.

## Example

`src/main.rt`:

```rattle
/// The number halfway between `a` and `b`.
#[total]
fn midpoint(a: u32, b: u32) -> u32
    requires { a ≤ b }
    ensures lower { a ≤ result }
    ensures upper { result ≤ b }
{
    (a + b) / 2
}
```

What the compiler prints for it, as text:

```text
error: `midpoint` has goals that its tactic doesn't prove
 --> src/main.rt:3:1
  |
3 | fn midpoint(a: u32, b: u32) -> u32
  | ^
      this-call : ThisCall
      args : { a : ℕ; b : ℕ; }
      requires : ⟦a ≤ b⟧ where a = args.a, b = args.b
      ranges : { a : args.a < (2 ^ 32); b : args.b < (2 ^ 32); }
    goal overflow_add-result, line 8 : (args.a + args.b) < (2 ^ 32)
      -- change the statement, or bring in a hypothesis that rules out the values shown — `grind_qf`: the goal does not follow.
      -- The hypotheses hold, and the goal fails, where it asks for `Prim.Native.Nat.◌<◌ (Prim.Native.Nat.◌+◌ known.args.a known.args.b) (Prim.Native.Nat.◌^◌ 2 32)`, at `known.args.a`
      -- = `2147483648`, `known.args.b` = `2147483648`
    if a goal is false, fix the code, its contract or an invariant
    otherwise answer each goal in proofs/, like this:
      from RattleGenerated.Prelude use ThisTarget
      mod proofs ⦃this_target : ThisTarget⦄ where
      from Rattle.mid.crate.needs use midpoint-overflow_add-result-goal
      pub midpoint-overflow_add-result {𝓁} : midpoint-overflow_add-result-goal {𝓁}
      -- A tactic sees inside an `unfoldable` spec only with the line `unfolding NAME` here.
      midpoint-overflow_add-result known = grind_qf
```

What `prove --message-format json` prints for that, one object on each line:

```json
{"reason":"goal","version":1,"id":0,"kind":"goal","severity":"error","code":"rattle.open-goal","status":"refused","crate":"mid","declaration":"midpoint","declaration_at":{"line":3,"column":1},"name":"overflow_add-result","message":"(args.a + args.b) < (2 ^ 32)","file":"src/main.rt","line":8,"column":5,"facts":[{"name":"this-call","text":"ThisCall","given":false},{"name":"args","text":"{ a : \u2115; b : \u2115; }","given":false},{"name":"requires","text":"\u27e6a \u2264 b\u27e7 where a = args.a, b = args.b","given":false},{"name":"ranges","text":"{ a : args.a < (2 ^ 32); b : args.b < (2 ^ 32); }","given":false}],"notes":["change the statement, or bring in a hypothesis that rules out the values shown \u2014 `grind_qf`: the goal does not follow.","The hypotheses hold, and the goal fails, where it asks for `Prim.Native.Nat.\u25cc<\u25cc (Prim.Native.Nat.\u25cc+\u25cc known.args.a known.args.b) (Prim.Native.Nat.\u25cc^\u25cc 2 32)`, at `known.args.a`","= `2147483648`, `known.args.b` = `2147483648`"],"paste":[{"purpose":"answer","file":"proofs/","text":"from RattleGenerated.Prelude use ThisTarget\nmod proofs \u2983this_target : ThisTarget\u2984 where\nfrom Rattle.mid.crate.needs use midpoint-overflow_add-result-goal\npub midpoint-overflow_add-result {\ud835\udcc1} : midpoint-overflow_add-result-goal {\ud835\udcc1}\n-- A tactic sees inside an `unfoldable` spec only with the line `unfolding NAME` here.\nmidpoint-overflow_add-result known = grind_qf\n"}],"broken_by":{"how":"fits","function":"midpoint","place":"src/main.rt:8","what":"\"`+` stays in range\"","values":[{"name":"a","value":"2147483648","prover":"known.args.a","group":"arg"},{"name":"b","value":"2147483648","prover":"known.args.b","group":"arg"}],"caveat":null,"ran":null,"claim":{"claim":"(a + b) < (2 ^ 32)","numbers":"(2147483648 + 2147483648) < (2 ^ 32)"},"text":"values at this goal: in `midpoint` (src/main.rt:8), \"`+` stays in range\" does not follow. a = 2147483648, b = 2147483648 fit everything that is known here, and the claim `(a + b) < (2 ^ 32)` is false for them ((2147483648 + 2147483648) < (2 ^ 32)). Either the code is wrong there, or an invariant or a `requires` is missing."},"provenance":{"status":"text_fallback","values":"text_notes","replay":null}}
{"reason":"prove-finished","version":1,"verdict":"refused","exit_status":101,"goals":1,"errors":0,"message":null}
```
