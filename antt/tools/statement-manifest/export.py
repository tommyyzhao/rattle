#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Capture named antt-core statements and their dependencies for review."""

import argparse
import hashlib
import io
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


def batch_statements(data, names):
    """Recover the exact standalone hash reports without parsing their text."""
    stream = io.BytesIO(data)
    if stream.readline() != b"antt-core.batch-hashes.v1\n":
        raise ValueError("expected antt-core.batch-hashes.v1")

    def field(kind):
        header = stream.readline(64)
        tag, _, length = header.rstrip(b"\n").partition(b" ")
        if tag != kind or not header.endswith(b"\n") or not length.isdigit():
            raise ValueError(f"expected a {kind.decode()} frame")
        size = int(length)
        if not 0 < size <= len(data):
            raise ValueError("invalid batch field size")
        payload = stream.read(size)
        if len(payload) != size or stream.read(1) != b"\n":
            raise ValueError("incomplete batch field")
        return payload

    prefix = b"".join(field(tag) + b"\n" for tag in (b"kernel", b"kernel", b"checked", b"native"))
    statements = []
    for name in names:
        if field(b"name") != name.encode():
            raise ValueError(f"expected batch evidence for {name!r}")
        evidence = prefix + field(b"evidence") + b"\npassed\n"
        statements.append({"name": name, "sha256": digest(evidence), "evidence": evidence.decode("utf-8")})
    if stream.read() != b"passed\n":
        raise ValueError("expected exactly one final batch pass")
    return statements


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

        def show(*options):
            command = [checker, "--kernel", "both", *options]
            for name in names:
                command.extend(["--show", name])
            result = subprocess.run(command + files, cwd=temp, stdout=subprocess.PIPE)
            if result.returncode or not result.stdout.strip():
                raise ValueError(f"antt-core did not complete the export (status {result.returncode})")
            return result.stdout

        # Keep the full and hash-only checking policies separate. Neither
        # process may publish a manifest on its own, even with partial output.
        listing = show().decode("utf-8")
        statements = batch_statements(show("--batch-hashes"), names)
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
