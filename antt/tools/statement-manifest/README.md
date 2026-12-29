# Review a set of core statements

A theorem can keep the same type expression while a definition it uses changes.
The [core checker](../../docs/core-checker.md) prints a separate line for each
dependency of that expression. This tool keeps those lines together so that a
reviewer can see which theorem depends on a changed definition.

Run from `antt/` with Python 3.10 or later and the checker built at your pin.
The checker must support `--batch-hashes` and both kernels on this host.

```sh
build=$(mktemp -d)
SOURCE_DATE_EPOCH=0 cargo build --locked --target-dir "$build" -p antt-core
tool=tools/statement-manifest
checker="$build/debug/antt-core"
python3 "$tool/test.py" "$checker" -v
python3 "$tool/export.py" --checker "$checker" \
  --package demo --show claim --show all "$tool/example.core.antt" > candidate.json
python3 -m json.tool candidate.json
```

Use a fresh target directory for each independent build. Clang embeds the
build date and time in mimalloc's version string. Setting the epoch pins
those bytes, as in the macOS driver. Changing the environment alone can
leave an old allocator archive in Cargo's cache. To check reproducibility,
run these commands at the same revision in two clean source trees with
the same pinned toolchain, host, SDK and flags. Compare both executables
and both manifests with `cmp`. Retain the build inputs and hashes with
the review, then remove the temporary build directories.

Read the listing and check the package identity, names, inputs and checker
against the intended pin. Keep an approved copy outside the candidate tree.
To check a later candidate, supply its inputs and the **previously reviewed**
digest. Require exit status 0. Write to a new file so shell redirection
cannot truncate the approved copy.

```sh
expected=$(python3 -c 'import json; print(json.load(open("approved.json"))["set_sha256"])')
python3 "$tool/export.py" --checker "$checker" \
  --package demo --show all --show claim --expect "$expected" \
  "$tool/example.core.antt" > checked.json
```

A missing name, duplicate request, failed check or mismatched digest fails
the command before it writes a manifest. On drift, run without `--expect`
to a separate file and review the differences. Keep the requested name list
under independent review. A new declaration outside this list is not
automatically selected.

### Require the entire definition list

For a closed corpus, use a separately reviewed list of **every definition**
in the supplied core files, including helper definitions. From `antt/` with
the same checker and tool paths as above, run

```sh
python3 "$tool/export.py" --checker "$checker" --package demo \
  --require-all-definitions --show low --show mid --show unused \
  --show claim --show all "$tool/example.core.antt" > definitions.json
```

The checker compares those names with the definitions it loaded from all
input files. Both the listing and batch pass must succeed. A missing, extra
or renamed definition fails even when the total count stays the same.
Built-ins, data types and records are outside this list. They can still
affect another statement through its dependencies.

This mode uses `rattle.core-definitions.v1` with the same fields and digest
algorithm as below. The schema participates in the digest, so dropping the
flag cannot satisfy a reviewed strict digest. Use `--expect` on later runs.
Keep the list of input files and their provenance under independent review.
This check cannot detect a missing module if both its file and its names
were left out of the original review.

### Bind reviewed source obligations to definitions

Use `--reviewed-origins` instead of `--show` or `--show-file` to include
the reviewer's assignments in the digest. This requires
`--require-all-definitions`. For example, suppose two modules contain
functions named `f`. Here is an illustrative assignment for the demo core text.

```sh
cat > origins.json <<'JSON'
["rattle.reviewed-origins.v1", "demo", [
  ["claim", ["left", "f", "ensures"]],
  ["all", ["right", "f", "ensures"]],
  ["low", null], ["mid", null], ["unused", null]
]]
JSON
python3 "$tool/export.py" --checker "$checker" --package demo \
  --require-all-definitions --reviewed-origins origins.json \
  "$tool/example.core.antt" > mapped.json
```

Use one UTF-8 JSON array per package, with the schema, the exact package
identity and 1 to 1,000,000 rows. Each row pairs a unique kernel name
with a unique `[module, item, obligation]` triple or `null` for a helper.
Use a qualified module and item and distinct obligation labels for multiple
goals of one item. Each label and name must contain a non-whitespace
character, contain no NUL and fit in 1 MiB. The regular file limit is
128 MiB. The exporter holds this map in memory and sorts by kernel name.

The manifest uses schema `rattle.reviewed-origins.v1` and adds `origin`
to each statement. For this schema the digest below uses triples
`[name, origin, sha256]`. Keep the approved digest separately and pass
it to `--expect` on later exports. Swapping assignments, relabeling a goal
as a helper, or deleting a definition and its row together then fails review.
Reordering rows leaves the output unchanged.

The checker checks the core definitions. A reviewer must establish that
the assignments are correct and complete at the initial pin. A compiler
change that silently reassigns identical core output while the supplied
map stays unchanged is invisible here.

The exporter hashes inputs and processes checker output in 64 KiB chunks.
It sorts the requested names in memory and stages the canonical JSON in a
private temporary file. It hashes each name and digest as it writes the
row, so it never holds a second list of pairs or their complete JSON
encoding. Allow temporary space for the input copies,
the escaped manifest and any large shared report prefix. Both checker runs,
the final input checks and any requested digest comparison must succeed
before the exporter copies the candidate to stdout. Check the exit status
even when saving the output to a file. A write failure can leave a partial copy.

## Format and scope

One UTF-8 JSON object, schema `rattle.core-statements.v1`, records the following.

- `package` is the caller's stable identity. `inputs` lists file basenames
  and SHA-256 digests in load order. Give whole `.core.antt` files with
  dependencies first. Use separate invocations for separate packages.
- `checker_sha256` identifies the executable. `kernel_request` is `both`.
  See the checker documentation for platform support. The tool allows
  no axioms or optional native extensions.
- `listing` is the complete UTF-8 output of one successful `--show` run for
  all the names. Each entry in `statements` has the exact kernel `name`,
  `evidence` equivalent to the stdout of a standalone `--hashes --show NAME`
  run and the `sha256` of those bytes. Names sort by Unicode code point.
  The exporter runs the checker twice for the whole set. The full listing
  and the batched hashes retain their respective large-body checking rules.
  Each theorem still carries its own dependency listing, so large shared
  dependencies can appear many times in the output.
- `set_sha256` hashes the UTF-8 encoding of a JSON object with `schema`,
  `package` and `statements`, where the latter is an ordered array of
  `[name, sha256]` pairs. Keys sort lexically, with no spaces between
  tokens, no ASCII escaping of non-ASCII text and no trailing newline.
  Checker identity and source digests are separate so they can be reviewed
  independently of the statement set.

The tool uses process status and treats the printed evidence as opaque
bytes. The digest is sensitive to the checker's text format, item counts
and assumption summaries. A change can require review even when the
theorem means the same thing. The listing does not include the theorem's
own proof body. Use the listing for review. The checker still needs the
original core texts.

For example, `example.core.antt` defines `mid = low`. Replacing the proof
`yes mid` with `yes low` changes the input digest and preserves the statement
listing. By contrast, changing the conclusion of `(x : B) → (y : B) → Is x`
to `Is y` changes the reviewed set even though both statements have proofs.
Keeping the old proof after that edit fails checking before a manifest
can be published. The tests exercise all three outcomes.

The tool stages private copies and checks the original file digests again
afterward. The caller must supply a consistent snapshot. An edit followed
by a restoration can escape that check. The tool does not establish which
source contracts produced these texts, determine which core files a project
should supply, collect Rattle contract lint or certify a whole project.

### Large name lists

When the names would exceed the operating system's command-line limit,
give the exporter or checker one `--show-file PATH` in place of all
`--show` options. This example uses the same five names as the strict
example above.

```sh
python3 - <<'PY'
from pathlib import Path
names = ["low", "mid", "unused", "claim", "all"]
with Path("review.names").open("wb") as out:
    out.write(f"antt-core.show-names.v1\n{len(names)}\n".encode())
    for name in names:
        out.write(name.encode("utf-8") + b"\0")
PY
python3 "$tool/export.py" --checker "$checker" --package demo \
  --require-all-definitions --show-file review.names \
  "$tool/example.core.antt" > from-file.json
cmp definitions.json from-file.json
```

Use a regular file of at most 128 MiB. Write the ASCII header
`antt-core.show-names.v1` and LF, then the count in decimal without a
sign or leading zeros and LF. Supply 1 to 1,000,000 distinct UTF-8 names
of at most 1 MiB each. End **each** name with NUL, including the last.
No trailing bytes are allowed. Empty and whitespace-only names are
invalid. Spaces and newlines within a name are preserved.

The checker reads names in file order. The exporter sorts them into
one private file for both checker passes and rechecks the original
inventory digest before emitting output. For the same checker, inputs,
package and selection, both request forms produce identical manifests.
The path and order of the reviewed names do not affect the set digest.
Input core file paths still travel on the command line.

## Checker protocol

Treat all stdout as provisional until the checker exits with status zero.
The first line is `antt-core.batch-hashes.v1`. Each field starts with a tag,
one ASCII space, the decimal UTF-8 byte count and LF. Exactly that many
payload bytes follow, then another LF. Embedded newlines are data.

Read two `kernel` fields, then `checked` and `native`. For each requested
name in request order read a `name` and an `evidence` field. The name
must match the request exactly. Require a final `passed` line with LF and
immediate EOF. Discard malformed, truncated or failed reports.

For each standalone report concatenate the four common payloads and that
name's evidence payload, each followed by LF, then the final `passed` line
including its LF. Field tags and lengths are excluded from the digest.
The exporter never interprets the prose inside these payloads.
