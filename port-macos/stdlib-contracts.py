#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Export and validate the seven native standard library contract streams.

Run against a freshly built native.py compiler folder with its interfaces and
libantt_link.dylib. This captures source contracts, never a proof verdict.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
TARGET = "aarch64-macos"
LIBRARY = "core,os,access,heap,global,alloc,std"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inspect(path, crate):
    counts = dict(types=0, functions=0, clauses=0)
    seen = set()
    incomplete = 0
    finished = False
    with path.open("rb") as stream:
        for index, line in enumerate(stream):
            row = json.loads(line)
            reason = row["reason"]
            if finished or type(row["version"]) is not int or row["version"] != 1:
                raise ValueError(f"{crate}: extra data or unsupported contract version")
            if index == 0:
                if (reason != "crate" or row["crate"] != crate or row["target"] != TARGET
                        or row["tests"] is not False):
                    raise ValueError(f"{crate}: unexpected contract header or target")
            elif reason == "type":
                counts["types"] += 1
            elif reason == "function":
                if row["path"] in seen:
                    raise ValueError(f"{crate}: duplicate function {row['path']}")
                seen.add(row["path"])
                counts["functions"] += 1
                # The terminal count excludes clauses inherited from a trait.
                counts["clauses"] += sum(not c["inherited"] for c in row["clauses"])
                incomplete += not row["clauses_complete"]
            elif reason == "contracts-finished":
                if row["crate"] != crate or any(type(row[k]) is not int or row[k] != n for k, n in counts.items()):
                    raise ValueError(f"{crate}: inconsistent contract totals")
                finished = True
            else:
                raise ValueError(f"{crate}: unexpected contract record {reason}")
    if not finished:
        raise ValueError(f"{crate}: incomplete contract stream")
    return {**counts, "incomplete_functions": incomplete, "sha256": digest(path)}


def export(build, destination):
    compiler = build / "rattle"
    tree = HERE / "build/arm64/rattle"
    roots = {name: (root, deps) for name, root, *deps in
             (line.split() for line in (HERE / "seed/crates.txt").read_text().splitlines())}
    flags = ["--threads", "2", "--target", TARGET, "--library-crates", LIBRARY]
    exports = {}
    for name in LIBRARY.split(","):
        root, deps = roots[name]
        path = destination / f"{name}.jsonl"
        interfaces = [arg for dep in deps for kind in ("interface", "codegen-interface")
                      for arg in ("--" + kind, build / f"{dep}.{kind}")]
        subprocess.run([compiler, "contract-list", *flags, "--crate-name", name, "--output", path,
                        *interfaces, root], cwd=tree, check=True, timeout=120)
        exports[name] = inspect(path, name)
    manifest = {
        "version": 1, "kind": "source-contracts", "target": TARGET, "flags": flags,
        "compiler_version": subprocess.check_output([compiler, "--version"], text=True).strip(),
        "compiler_sha256": digest(compiler), "checker_library_sha256": digest(build / "libantt_link.dylib"),
        "crate_list_sha256": digest(HERE / "seed/crates.txt"), "crates": exports,
    }
    (destination / "manifest.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists() or args.output.is_symlink():
        parser.error("use a fresh output directory")
    with tempfile.TemporaryDirectory(dir=args.output.parent) as temp:
        stage = Path(temp) / "contracts"
        stage.mkdir()
        export(args.build.resolve(), stage)
        stage.rename(args.output)


if __name__ == "__main__":
    main()
