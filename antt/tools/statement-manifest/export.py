#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Capture named antt-core statements and their dependencies for review."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


SCHEMA = "rattle.core-statements.v1"


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def snapshot(args):
    names = sorted(args.show)
    if len(set(names)) != len(names) or any(not name.strip() for name in names):
        raise ValueError("each --show name must be nonempty and unique")
    if not args.package.strip():
        raise ValueError("expected a nonempty package identity")
    checker = args.checker.resolve(strict=True)
    checker_hash = digest(checker.read_bytes())
    inputs = []
    with tempfile.TemporaryDirectory(prefix="antt-statements-") as temp:
        # Give every invocation the same ordered bytes and stable relative paths.
        files = []
        for index, path in enumerate(args.inputs):
            if not path.name.endswith(".core.antt") or not path.is_file():
                raise ValueError(f"expected a .core.antt file: {path}")
            data = path.read_bytes()
            files.append(f"{index}.core.antt")
            (Path(temp) / files[-1]).write_bytes(data)
            inputs.append({"file": path.name, "sha256": digest(data)})

        def show(roots, hashes=False):
            command = [checker, "--kernel", "both"]
            if hashes:
                command.append("--hashes")
            for name in roots:
                command.extend(["--show", name])
            result = subprocess.run(command + files, cwd=temp, stdout=subprocess.PIPE)
            if result.returncode or not result.stdout.strip():
                raise ValueError(f"antt-core did not complete the export (status {result.returncode})")
            return result.stdout

        # A partial print can precede a refusal. Publish only after every run succeeds.
        listing = show(names).decode("utf-8")
        statements = []
        for name in names:
            evidence = show([name], hashes=True)
            statements.append({"name": name, "sha256": digest(evidence), "evidence": evidence.decode("utf-8")})
    if digest(checker.read_bytes()) != checker_hash:
        raise ValueError("checker changed during export")
    for path, entry in zip(args.inputs, inputs):
        if digest(path.read_bytes()) != entry["sha256"]:
            raise ValueError(f"input changed during export: {path}")
    identity = {"schema": SCHEMA, "package": args.package,
                "statements": [[s["name"], s["sha256"]] for s in statements]}
    return {"schema": SCHEMA, "package": args.package, "checker_sha256": checker_hash,
            "inputs": inputs, "kernel_request": "both", "statements": statements,
            "set_sha256": digest(encode(identity)), "listing": listing}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checker", required=True, type=Path, help="path to the pinned antt-core executable")
    parser.add_argument("--package", required=True, help="stable package identity in your corpus")
    parser.add_argument("--show", action="append", required=True, help="one exact kernel definition name, repeatable")
    parser.add_argument("--expect", help="require the reviewed set_sha256")
    parser.add_argument("inputs", nargs="+", type=Path, help="ordered core texts")
    args = parser.parse_args()
    try:
        manifest = snapshot(args)
        if args.expect is not None and manifest["set_sha256"] != args.expect:
            raise ValueError(f"statement set differs from the reviewed set (got {manifest['set_sha256']})")
        sys.stdout.buffer.write(encode(manifest) + b"\n")
    except (OSError, ValueError) as error:
        sys.exit(f"statement export failed: {error}")


if __name__ == "__main__":
    main()
