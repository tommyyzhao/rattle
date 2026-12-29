#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Capture named antt-core statements and their dependencies for review."""

import argparse
import codecs
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


CHUNK = 64 * 1024
SCHEMA = "rattle.core-statements.v1"
ALL_DEFINITIONS = "rattle.core-definitions.v1"
REVIEWED_ORIGINS = "rattle.reviewed-origins.v1"
SHOW_HEADER = b"antt-core.show-names.v1\n"
MAX_INVENTORY = 128 << 20


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(path, copy=None):
    hasher = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(CHUNK), b""):
            hasher.update(chunk)
            if copy is not None:
                copy.write(chunk)
    return hasher.hexdigest()


def json_text(chunks, output, hasher=None):
    """Write the inside of a JSON string. Reject incomplete UTF-8 at the end of each field."""
    decoder = codecs.getincrementaldecoder("utf-8")()
    nonempty = False
    for chunk in chunks:
        if hasher is not None:
            hasher.update(chunk)
        nonempty = nonempty or bool(chunk.strip())
        output.write(json.encoder.encode_basestring(decoder.decode(chunk))[1:-1].encode("utf-8"))
    decoder.decode(b"", final=True)  # strict UTF-8 has no pending output at a valid boundary
    return nonempty


def batch_statements(stream, names, output, package, schema, origins=None):
    """Stage the rows and hash the canonical review identity in the same pass."""
    if stream.readline(64) != b"antt-core.batch-hashes.v1\n":
        raise ValueError("expected antt-core.batch-hashes.v1")

    def field(kind, expected_size=None):
        header = stream.readline(64)
        tag, _, length = header.rstrip(b"\n").partition(b" ")
        if tag != kind or not header.endswith(b"\n") or not length.isdigit():
            raise ValueError(f"expected a {kind.decode()} frame")
        remaining = int(length)
        if not remaining or (expected_size is not None and remaining != expected_size):
            raise ValueError("invalid batch field size")
        while remaining:
            chunk = stream.read(min(CHUNK, remaining))
            if not chunk:
                raise ValueError("incomplete batch field")
            remaining -= len(chunk)
            yield chunk
        if stream.read(1) != b"\n":
            raise ValueError("incomplete batch field")

    # The reviewed object has sorted keys and no trailing newline. Its rows
    # are [name, sha256] pairs with a reviewed origin between them if supplied.
    identity = hashlib.sha256(b'{"package":' + encode(package) + b',"schema":' + encode(schema)
                              + b',"statements":[')
    with tempfile.SpooledTemporaryFile(max_size=CHUNK) as prefix:
        common = hashlib.sha256()
        for tag in (b"kernel", b"kernel", b"checked", b"native"):
            json_text(field(tag), prefix, common)
            common.update(b"\n")
            prefix.write(b"\\n")
        output.write(b"[")
        for index, name in enumerate(names):
            requested = name.encode()
            if b"".join(field(b"name", len(requested))) != requested:
                raise ValueError(f"expected batch evidence for {name!r}")
            if index:
                output.write(b",")
                identity.update(b",")
            output.write(b'{"evidence":"')
            prefix.seek(0)
            shutil.copyfileobj(prefix, output, CHUNK)
            report = common.copy()
            json_text(field(b"evidence"), output, report)
            report.update(b"\npassed\n")
            key, sha = encode(name), encode(report.hexdigest())
            output.write(b'\\npassed\\n","name":' + key)
            identity.update(b"[" + key)
            if origins is not None:
                origin = encode(origins[name])
                output.write(b',"origin":' + origin)
                identity.update(b"," + origin)
            output.write(b',"sha256":' + sha + b'}')
            identity.update(b"," + sha + b"]")
        if stream.read(8) != b"passed\n":
            raise ValueError("expected exactly one final batch pass")
        output.write(b"]")
    identity.update(b"]}")
    return identity.hexdigest()


def inventory_bytes(path, option="--show-file"):
    if not path.is_file() or path.stat().st_size > MAX_INVENTORY:
        raise ValueError(f"expected a regular {option} of at most 128 MiB")
    with path.open("rb") as source:
        data = source.read(MAX_INVENTORY + 1)
    if len(data) > MAX_INVENTORY:
        raise ValueError(f"{option} exceeds 128 MiB")
    return data


def read_inventory(path):
    data = inventory_bytes(path)
    count = data.count(b"\0")
    header = SHOW_HEADER + str(count).encode() + b"\n"
    if not 1 <= count <= 1_000_000 or not data.startswith(header) or not data.endswith(b"\0"):
        raise ValueError("invalid --show-file header, count or terminator")
    names = []
    start = len(header)
    for _ in range(count):
        end = data.index(b"\0", start)
        if end - start > 1 << 20:
            raise ValueError("--show-file name exceeds 1 MiB")
        names.append(data[start:end].decode("utf-8"))
        start = end + 1
    return names, digest(data)


def read_origins(path, package):
    """Read a reviewer's assignments. Only the kernel names are checked by antt-core."""
    data = inventory_bytes(path, "--reviewed-origins")
    doc = json.loads(data.decode("utf-8"))
    if not isinstance(doc, list) or len(doc) != 3 or doc[:2] != [REVIEWED_ORIGINS, package]:
        raise ValueError("expected the reviewed origins schema and package")
    rows = doc[2]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 1_000_000:
        raise ValueError("expected 1 to 1000000 origin rows")

    def label(value):
        return isinstance(value, str) and value.strip() and "\0" not in value and len(value.encode()) <= 1 << 20

    origins, seen = {}, set()
    for row in rows:
        if not isinstance(row, list) or len(row) != 2 or not label(row[0]):
            raise ValueError("expected a kernel name and its reviewed origin")
        name, origin = row
        if name in origins:
            raise ValueError(f"duplicate kernel name: {name!r}")
        if origin is not None:
            if not isinstance(origin, list) or len(origin) != 3 or not all(map(label, origin)):
                raise ValueError("expected [module, item, obligation] or null for a helper")
            key = tuple(origin)
            if key in seen:
                raise ValueError(f"duplicate source obligation: {key!r}")
            seen.add(key)
        origins[name] = origin
    return origins, digest(data)


def snapshot(args, output):
    origins = None
    schema = ALL_DEFINITIONS if args.require_all_definitions else SCHEMA
    inventory = args.show_file or args.reviewed_origins
    if args.reviewed_origins is not None:
        if not args.require_all_definitions:
            raise ValueError("--reviewed-origins requires --require-all-definitions")
        origins, inventory_hash = read_origins(inventory, args.package)
        names = list(origins)
        schema = REVIEWED_ORIGINS
    elif args.show_file is not None:
        names, inventory_hash = read_inventory(args.show_file)
    else:
        names = args.show
    names.sort()
    if len(set(names)) != len(names) or any(not name.strip() for name in names):
        raise ValueError("each requested name must be nonempty and unique")
    if not args.package.strip():
        raise ValueError("expected a nonempty package identity")
    checker = args.checker.resolve(strict=True)
    checker_hash = file_digest(checker)
    inputs = []
    with tempfile.TemporaryDirectory(prefix="antt-statements-") as temp:
        if inventory is not None:
            with (Path(temp) / "names").open("wb") as target:
                target.write(SHOW_HEADER + str(len(names)).encode() + b"\n")
                for name in names:
                    target.write(name.encode() + b"\0")
        files = []
        for index, path in enumerate(args.inputs):
            if not path.name.endswith(".core.antt") or not path.is_file():
                raise ValueError(f"expected a .core.antt file: {path}")
            files.append(f"{index}.core.antt")
            with (Path(temp) / files[-1]).open("wb") as copy:
                inputs.append({"file": path.name, "sha256": file_digest(path, copy)})

        @contextmanager
        def show(*options):
            command = [checker, "--kernel", "both", *options]
            if args.require_all_definitions:
                command.append("--require-all-definitions")
            if inventory is not None:
                command.extend(["--show-file", "names"])
            else:
                for name in names:
                    command.extend(["--show", name])
            with subprocess.Popen(command + files, cwd=temp, stdout=subprocess.PIPE) as process:
                yield process.stdout
            if process.returncode:
                raise ValueError(f"antt-core did not complete the export (status {process.returncode})")

        # Canonical key order places the set digest before the rows that determine it.
        # Reserve its fixed width in the private candidate and fill it after both checks.
        output.write(b'{"checker_sha256":' + encode(checker_hash) + b',"inputs":' + encode(inputs))
        output.write(b',"kernel_request":"both","listing":"')
        with show() as report:
            if not json_text(iter(lambda: report.read(CHUNK), b""), output):
                raise ValueError("empty statement listing")
        output.write(b'","package":' + encode(args.package) + b',"schema":' + encode(schema))
        output.write(b',"set_sha256":"')
        position = output.tell()
        output.write(b"0" * 64 + b'","statements":')
        with show("--batch-hashes") as report:
            set_hash = batch_statements(report, names, output, args.package, schema, origins)
        output.write(b"}\n")
    if file_digest(checker) != checker_hash:
        raise ValueError("checker changed during export")
    if inventory is not None:
        option = "--show-file" if origins is None else "--reviewed-origins"
        if digest(inventory_bytes(inventory, option)) != inventory_hash:
            raise ValueError(f"{option} changed during export")
    for path, entry in zip(args.inputs, inputs):
        if file_digest(path) != entry["sha256"]:
            raise ValueError(f"input changed during export: {path}")
    if args.expect is not None and set_hash != args.expect:
        raise ValueError(f"statement set differs from the reviewed set (got {set_hash})")
    output.seek(position)
    output.write(set_hash.encode("ascii"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checker", required=True, type=Path, help="path to the pinned antt-core executable")
    parser.add_argument("--package", required=True, help="stable package identity in your corpus")
    names = parser.add_mutually_exclusive_group(required=True)
    names.add_argument("--show", action="append", help="one exact kernel definition name, repeatable")
    names.add_argument("--show-file", type=Path, help="reviewed antt-core.show-names.v1 inventory")
    names.add_argument("--reviewed-origins", type=Path, help="reviewed source obligations for every definition")
    parser.add_argument("--require-all-definitions", action="store_true",
                        help="require exactly the definitions in the supplied core texts")
    parser.add_argument("--expect", help="require the reviewed set_sha256")
    parser.add_argument("inputs", nargs="+", type=Path, help="ordered core texts")
    args = parser.parse_args()
    try:
        with tempfile.TemporaryFile() as candidate:
            snapshot(args, candidate)
            candidate.seek(0)
            shutil.copyfileobj(candidate, sys.stdout.buffer, CHUNK)
    except (OSError, ValueError) as error:
        sys.exit(f"statement export failed: {error}")


if __name__ == "__main__":
    main()
