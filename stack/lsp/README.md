# lsp

A language server for Rattle source files, `.rt` and `.rs`. An editor starts
the `lsp` program and speaks the
[Language Server Protocol](https://microsoft.github.io/language-server-protocol/)
with it over standard input and output. AnTT files have
[a server of their own](../../antt/docs/editor-setup.md).

| Feature | Where the answer comes from |
|---|---|
| Errors and warnings as you type | A command that you give, such as a step of the `rattle` compiler |
| Go to definition | The text of the crate, by names and scopes |
| Hover: the declaration and its doc comment | The same |
| Completion: variables, items, fields, methods, variants, keywords | The same |
| Open proof goals: a problem on the line of each, a hover with the goal and its facts, and an action that adds its answer to `proofs/Lib.antt` | A second command that you give, such as `cargo rattle prove --message-format json` |
| Find references | The same, over the workspace if the name is public |
| Document symbols: fields in their type, methods in their `impl` | The text of the file |
| Rename | The same as references, and only where no place is in doubt |

## Errors

Put the command after `--`:

```
lsp -- rattle mir src/lib.rt --crate-name hello --output {out} --interface /path/to/core.interface
```

- It runs when typing pauses for 300 ms. A further change stops it and starts
  again.
- It runs in a copy of the workspace that has the editor's text of each open
  file, so nothing has to be saved. All other files are links, so the copy is
  cheap, but a command that writes to one of them writes to your workspace.
- `{out}` is a file that is thrown away with the copy.
- It reads what the compiler prints: `error: MESSAGE` or
  `error[CODE]: MESSAGE`, then ` --> FILE:LINE:COLUMN`.
- The command comes from your editor's settings alone. Nothing in a workspace
  can choose what runs, but the command itself reads the workspace's files.

Without a command, everything else still works.

## What it reads

The files below the workspace's folder, and what the editor has open. A request
about any other path gets no answer, also if a link in the workspace leads
there. Of an open file outside the workspace, the files beside it are not read.
Hidden folders, `target`, `node_modules` and links are not searched.

## Rename

A rename changes the text of one crate, so it must not guess. It is refused, with
the place and the reason, as soon as one place is in doubt:

- a field or method of a value, as in `p.x`, whose type only the compiler knows;
- a name with several declarations, or one that belongs to a trait;
- `P { x }`, which is a field and a variable at once, and `"{x}"` in a string;
- a name that a contract, a proof, a spec, an attribute or a macro's rule has;
- a name that another crate of the workspace has;
- a new name that is already used in one of the files that would change;
- a file that has the name, but is not UTF-8 or behind a link, which can make it
  part of another crate too;
- a file longer than 8 MiB, a folder that can't be opened, or more than 20,000
  files, as nobody can tell whether the name is there;
- a file outside the workspace, or one that the editor has open by another path
  (through a link, or with other capitals), as its unsaved text could be lost.

The answer has the version of each open file, so that the editor can refuse it if
you have typed since. An editor that can't take versions gets the changes alone.

Expect a refusal for most fields and for many methods. A name that only a macro's output has is not seen, so build the
crate after a rename.

## Open proof goals

Put the command before the check, after `--goals`, and end it with `--` if a check follows:

```
lsp --goals cargo rattle prove --message-format json -- rattle mir ...
```

- It runs in the workspace folder containing `Rattle.json` when the editor reports a save of a
  `.rt`, `.rs` or `.antt` file, `Rattle.json`, `Rattle.lock.json`, `antt-project.json`, `Cargo.toml` or
  `Cargo.lock`. Typing starts no proof run. The command reads saved files.
- If a proof input has unsaved edits, even in another package, the server labels proof diagnostics
  `[saved files]` and withholds proof hovers and answer edits. Positions refer to the saved text.
  Save or close each edited file to resume. Undo alone still counts as an edit until save or close.
  A save or manual run clears previous goals immediately, including when the replacement run is
  stopped or fails to start. Diagnostics from the ordinary check remain independent.
- The server compares the saved contents of workspace proof inputs open at command start
  with their contents at completion, even if the editor closed them in between. A change,
  creation, deletion or read failure discards the whole report, including success. Save
  again or run `rattle.goals.run` to retry. The server uses the checked text for positions
  and reads each other referenced file once per report. A column immediately
  after a line's last character gets an empty range at the end of that line. For a location
  beyond the saved line or column, the server logs the problem and offers no answer edit.
  Columns in proof reports count characters from one. Editor ranges count UTF-16 units from zero.
- This comparison misses dependencies closed at launch, changes reverted between reads and
  writes after the comparison. Use a fresh project proof for a release decision.
- One run at a time: a new save ends the run that is going, and everything that it started, and begins again.
  The command `rattle.goals.stop` (`workspace/executeCommand`) ends it and starts none, and `rattle.goals.run`
  starts one without a save. The editor extension has both as commands.
- The command prints the [version 1 proof stream](../cargo-rattle/PROVE-JSON.md). Wrappers must preserve
  the command's exit status and keep other output on stderr. The server requires UTF-8, at most 8 MiB
  of stdout, one final `prove-finished` line, matching goal and diagnostic counts, and an `exit_status`
  matching the process. It skips unknown version 1 events before the final line. Invalid JSON, another
  version or extra records after the verdict invalidate the result.
- The version, final counts and exit status must match exactly. For example, `1e0` and `1.0` both
  denote version 1, while `1.00000000000000001` does not. A mismatched optional suggestion
  count disables previews without invalidating the proof verdict.
- The 8 MiB limit covers the **entire stream**, including line endings and
  the final event. A project can exceed it even if every crate's observation
  report is within its own limit. Run large `--observe-body-env` or
  `--observe-body-files` checks separately and keep the complete output and
  exit status. For editing, use the goals command above without those options.
  A missing observation field gives no evidence about reads.
- A `proved` result requires exit 0, no open goals and no errors. Counted warnings are allowed.
  Only `refused` with exit 101 (ordinary refusal) or 3 (compiler limit) can supply proof actions.
  A run that observed changing inputs, crashed or timed out cannot supply them. A goal outside the
  workspace or on a nonexistent line of the saved file appears only in the log.
- Each goal is a problem from its line to the end of the line, with the function, the goal's name and what it
  says. Hover on that line shows the goal, what may be used and what the compiler said under it. The action
  "Add the answer of goal ... to proofs/Lib.antt" puts the answer that the compiler printed into that file of
  the crate that the line is in: the imports after its `mod` line, the rest at its end, or the whole text in a
  new file if the editor can make one. Only the first goal of a function has its answer printed.
- When the driver reports an unfolding suggestion, hover shows the proposed
  block, its probe result and any earlier goal IDs it requires, in order.
  A probe based on remaining diagnostics is labelled as an inference. Older
  reports can leave the probe or prerequisites unknown. The preview is
  read-only and the original goal stays open. Only the separate compiler
  answer described above can supply an edit.
  The server checks the run's diagnostic numbering, crate, declaration,
  goal name and ordered prerequisites before showing previews. Ambiguous
  or inconsistent links suppress previews for that run without hiding the
  underlying diagnostics.
  With `--diagnostic-context` the server also checks the invocation's step,
  command and test mode, goal uniqueness within that step, and the final
  suggestion count. It checks the format of the file digests and requires
  a consistent base within a series. A missing file and an empty file are
  distinct. Hover does not read the proof file or reconstruct probe bytes.
  A preview describes the earlier run and may be stale after an edit.
- Like the check, the command comes from your editor's settings alone, and it writes to the workspace
  (`target/`).

## What it does not know

It has no types. `x.len` therefore leads to every field and method `len` of the
crate, and completion after `x.` offers those of all types; after `self.` and
`Self::` only the type's own. Items that a macro writes, names renamed with `as`
and generic parameters are not found. When the crate has no such name, the rest
of the workspace is searched. The check needs symbolic links, so it runs on
macOS and Linux only.

For the same reason references show each place that has the name and could mean
it, which can be too many. Better answers need three things that no step of
`rattle` prints today: where each name was declared, the type of each
expression, and which name of AnTT each name in a contract or proof stands for.

## Use it in an editor

Build it: `STACK_OUT=DIR stack/test.sh lsp` leaves the program at `DIR/lsp`. Open
the folder that the check command's paths start from. The settings below run a
program, so they belong in your own settings and not in a project's.

### VS Code

[editor/](editor) is an extension without dependencies. It gives `.rt` files
highlighting, and starts the program for errors, hover, go to definition,
completion and open proof goals. It does not offer references, document
symbols, rename or the action that adds a goal's answer. By default it tells
the program only about files in Rattle language mode (normally `.rt`).
It is not published anywhere; start the editor with it:

```
code --extensionDevelopmentPath=/path/to/rattle/stack/lsp/editor /path/to/project
```

In your user settings:

```json
"rattle-lsp.path": "/path/to/DIR/lsp",
"rattle-lsp.check": ["rattle", "mir", "src/lib.rt", "--crate-name", "hello", "--output", "{out}", "--interface", "/path/to/core.interface"],
"rattle-lsp.goals": ["cargo", "rattle", "prove", "--message-format", "json"]
```

`rattle-lsp.goals` is the command for [open proof goals](#open-proof-goals).
Leave it out to show none. The command **Rattle language server: Show the open
proof goals now** runs it, and **Stop the proof run** ends it.

With a goals command, set `"rattle-lsp.proofInputs": true` to report edits and
saves of all the [proof inputs](#open-proof-goals) listed above. This sends
their unsaved text to the server and makes it available to the ordinary
check command too. The proof command still reads saved files. This option
limits document reporting to the first local workspace folder. Files outside
that folder, links leading outside it and paths that cannot be resolved are
excluded. Open the whole project in that folder. Without a local first
folder or a goals command, the default behavior applies.

A workspace's settings can't change these options, and the program doesn't start in
a workspace that you have not trusted. Without a path there is only
highlighting. The command **Rattle language server: Restart** starts the program
again after you have built it, and its messages are in the output **Rattle
language server**. With more than one folder in a window, the first is the
workspace. A contract's AnTT gets a few colors only.

### Editors that take a command

To see errors, add `--` and the check command to the program's arguments.

Neovim 0.11, in `init.lua`:

```lua
vim.filetype.add({ extension = { rt = "rattle" } })
vim.lsp.config("rattle", { cmd = { "/path/to/DIR/lsp" }, filetypes = { "rattle" }, root_markers = { ".git" } })
vim.lsp.enable("rattle")
```

Helix, in `languages.toml`:

```toml
[language-server.rattle]
command = "/path/to/DIR/lsp"

[[language]]
name = "rattle"
scope = "source.rattle"
file-types = ["rt"]
roots = [".git"]
comment-token = "//"
language-servers = ["rattle"]
```

Emacs, with Eglot:

```elisp
(define-derived-mode rattle-mode prog-mode "Rattle")
(add-to-list 'auto-mode-alist '("\\.rt\\'" . rattle-mode))
(with-eval-after-load 'eglot
  (add-to-list 'eglot-server-programs '(rattle-mode "/path/to/DIR/lsp")))
```

Any other editor needs the same three things: the path, the ending `.rt` and the
folder.

A file is read with a budget of looking ahead (100 steps for each token, and 100,000 more), so that text
that is nothing but `let let let ...` costs a pass and not a minute; past the budget, the rest of the file has
no variables.

Nothing here is proved. Tests: `stack/test.sh lsp`. Negative controls:
`stack/controls.py lsp`.
