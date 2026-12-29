#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Export and validate the seven native standard library contract streams.

Run against a freshly built native.py compiler folder with its interfaces and
libantt_link.dylib. This captures source contracts, never a proof verdict.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
TARGET = "aarch64-macos"
LIBRARY = "core,os,access,heap,global,alloc,std"
FLAGS = ["--threads", "2", "--target", TARGET, "--library-crates", LIBRARY]
# In this export family every library crate except the final std supplies
# both kinds of interface. A dependency layout change needs explicit review.
INTERFACES = {f"{name}.{kind}" for name in LIBRARY.split(",") if name != "std"
              for kind in ("interface", "codegen-interface")}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def source_identity(path):
    """Keep the layer link, any vendored links behind it, and the bytes read."""
    checkout = HERE.parent
    original = path
    links = []
    seen = set()
    while True:
        if not path.is_relative_to(checkout) or path.parent.resolve(strict=True) != path.parent:
            raise ValueError(f"unexpected library source location: {path}")
        if not path.is_symlink():
            if not path.is_file() or original.resolve(strict=True) != path:
                raise ValueError(f"missing or non-file library source: {path}")
            return links, digest(original)
        if path in seen:
            raise ValueError(f"library source link cycle: {path}")
        seen.add(path)
        target = os.readlink(path)
        # layer.py writes absolute paths. Two checkouts must agree without
        # losing the distinction between an overlay and the upstream file.
        if os.path.isabs(target):
            links.append(["checkout", Path(target).relative_to(checkout).as_posix()])
        else:
            links.append(["relative", target])
        path = Path(os.path.abspath(path.parent / target))


def source_digest(root):
    """Hash a stable inventory even when the compiler emits unchanged clauses."""
    def entries(folder):
        for path in folder.iterdir():
            if path.is_dir():
                if path.is_symlink():
                    raise ValueError(f"unexpected directory link in library layer: {path}")
                yield from entries(path)
            elif path.suffix in (".rt", ".rs"):
                yield path.relative_to(root.parent).as_posix(), source_identity(path)

    if not root.is_file():
        raise ValueError(f"missing library root: {root}")
    rows = sorted(entries(root.parent))
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def invalid_constant(token):
    raise ValueError(f"non-JSON number {token}")


def decode(data):
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique_object, parse_constant=invalid_constant)


def index_method(row, declarations, implementations):
    name = row["path"]
    owner = row["owner"]
    source = row["contract_from"]
    complete = row["clauses_complete"]
    if (type(complete) is not bool or not isinstance(row["parameters"], list)
            or not isinstance(row["clauses"], list)
            or any(not isinstance(p, dict) or not isinstance(p.get("pattern"), str)
                   or not isinstance(p.get("mode"), str) or not isinstance(p.get("type"), dict)
                   for p in row["parameters"])
            or any(not isinstance(c, dict) or type(c.get("inherited")) is not bool
                   or not isinstance(c.get("text"), str) for c in row["clauses"])):
        raise ValueError(f"{name}: malformed function contract")
    inherited = [c for c in row["clauses"] if c["inherited"]]
    arity = len(row["parameters"])
    if owner is not None and owner["kind"] not in ("impl", "trait"):
        raise ValueError(f"{name}: unknown method owner")
    if owner and owner["kind"] == "impl" and owner["trait"] is not None:
        # The owner includes type arguments but the declaration path does not.
        trait = owner["trait"].partition("<")[0]
        if source != trait + "::" + row["name"] or (not complete and inherited):
            raise ValueError(f"{name}: inconsistent inherited contract")
        # A declaration's path is unique in its crate. Once matched, release
        # the parsed clauses. Defer forward references and mismatches so a
        # malformed stream still takes precedence over cross-record errors.
        expected = declarations.get(source)
        if expected is not None and arity == expected[0] and (not complete or inherited == expected[1]):
            return
        implementations.append((name, source, arity, inherited if complete else None))
    elif source is not None or inherited or not complete:
        raise ValueError(f"{name}: unexpected inherited contract")
    elif owner and owner["kind"] == "trait":
        if name != owner["trait"] + "::" + row["name"]:
            raise ValueError(f"{name}: inconsistent trait declaration")
        declarations[name] = (arity, [dict(c, inherited=True) for c in row["clauses"]])


def inspect(path, crate, declarations, implementations, records, metadata=None):
    counts = dict(types=0, functions=0, clauses=0)
    seen = set()
    checksum = hashlib.sha256()
    incomplete = 0
    finished = False
    with path.open("rb") as stream:
        for index, line in enumerate(stream):
            checksum.update(line)
            if not line.endswith(b"\n"):
                raise ValueError(f"{crate}: unterminated contract record")
            row = decode(line)
            reason = row["reason"]
            if finished or type(row["version"]) is not int or row["version"] != 1:
                raise ValueError(f"{crate}: extra data or unsupported contract version")
            if index == 0:
                if (reason != "crate" or row["crate"] != crate or row["target"] != TARGET
                        or row["tests"] is not False or type(row.get("unconfined")) is not bool):
                    raise ValueError(f"{crate}: unexpected contract header or target")
                if metadata is not None:
                    metadata[crate] = dict(header=row, header_hash=hashlib.sha256(line).digest())
            elif reason in ("type", "function"):
                if not isinstance(row["path"], str) or not row["path"]:
                    raise ValueError(f"{crate}: invalid {reason} path")
                if records is not None:
                    # The two indices usually have most paths in common. Only
                    # share strings, never the per-stream record or its digest.
                    row["path"] = sys.intern(row["path"])
                    if reason == "function" and isinstance(row.get("contract_from"), str):
                        row["contract_from"] = sys.intern(row["contract_from"])
                key = (reason, row["path"])
                if key in seen:
                    raise ValueError(f"{crate}: duplicate {reason} {row['path']}")
                seen.add(key)
                if records is not None:
                    # A foreign type can occur in several streams with different fields.
                    source = row["contract_from"] if reason == "function" else None
                    records[crate, reason, row["path"]] = (hashlib.sha256(line).digest(), source)
                if reason == "type":
                    if type(row.get("hidden_fields")) is not bool:
                        raise ValueError(f"{crate}: invalid hidden_fields for {row['path']}")
                    counts["types"] += 1
                    continue
                if not row["path"].startswith(crate + "::"):
                    raise ValueError(f"{crate}: unexpected function path {row['path']}")
                index_method(row, declarations, implementations)
                counts["functions"] += 1
                # The terminal count excludes clauses inherited from a trait.
                counts["clauses"] += sum(not c["inherited"] for c in row["clauses"])
                incomplete += not row["clauses_complete"]
            elif reason == "contracts-finished":
                if row["crate"] != crate or any(type(row[k]) is not int or row[k] != n for k, n in counts.items()):
                    raise ValueError(f"{crate}: inconsistent contract totals")
                if metadata is not None:
                    metadata[crate].update(footer=row, footer_hash=hashlib.sha256(line).digest())
                finished = True
            else:
                raise ValueError(f"{crate}: unexpected contract record {reason}")
    if not finished:
        raise ValueError(f"{crate}: incomplete contract stream")
    return {**counts, "incomplete_functions": incomplete, "sha256": checksum.hexdigest()}


def inspect_library(folder, records=None, metadata=None):
    declarations, implementations = {}, []
    exports = {name: inspect(folder / f"{name}.jsonl", name, declarations, implementations, records, metadata)
               for name in LIBRARY.split(",")}
    for name, source, arity, inherited in implementations:
        if source not in declarations:
            raise ValueError(f"{name}: missing trait declaration {source}")
        expected_arity, clauses = declarations[source]
        if arity != expected_arity or (inherited is not None and inherited != clauses):
            raise ValueError(f"{name}: contract differs from {source}")
    return exports


def review_input(folder):
    raw = (folder / "manifest.json").read_bytes()
    manifest = decode(raw)
    if (type(manifest["version"]) is not int or manifest["version"] not in (1, 2)
            or manifest["kind"] != "source-contracts" or manifest["target"] != TARGET
            or manifest["flags"] != FLAGS or not isinstance(manifest["compiler_version"], str)
            or not manifest["compiler_version"].strip()):
        raise ValueError(f"{folder}: incompatible contract manifest")
    interfaces = manifest["interfaces_sha256"]
    if not isinstance(interfaces, dict) or set(interfaces) != INTERFACES:
        raise ValueError(f"{folder}: unexpected dependency interface inventory")
    sources = manifest.get("sources_sha256")
    if manifest["version"] == 2:
        if not isinstance(sources, dict) or set(sources) != set(LIBRARY.split(",")):
            raise ValueError(f"{folder}: unexpected library source inventory")
    elif "sources_sha256" in manifest:
        raise ValueError(f"{folder}: unexpected sources in v1 manifest")
    for value in [manifest["compiler_sha256"], manifest["checker_library_sha256"],
                  manifest["crate_list_sha256"], *interfaces.values(), *(sources or {}).values()]:
        if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
            raise ValueError(f"{folder}: invalid input hash")
    records, metadata = {}, {}
    streams = inspect_library(folder, records, metadata)
    # Compare JSON types too. Python equality alone accepts true for 1.
    if json.dumps(manifest["crates"], sort_keys=True) != json.dumps(streams, sort_keys=True):
        raise ValueError(f"{folder}: manifest does not match contract streams")
    return hashlib.sha256(raw).hexdigest(), streams, records, sources, manifest, metadata


def changed_fields(old, new):
    # Preserve missing vs null and Boolean vs numeric differences.
    return sorted(k for k in old.keys() | new.keys() if k not in old or k not in new
                  or json.dumps(old[k], sort_keys=True) != json.dumps(new[k], sort_keys=True))


def lookup_delta(old, new):
    def observations(header):
        rows = header.get("header_env_lookups")
        if not isinstance(rows, list):
            return None
        result = []
        for row in rows:
            if (not isinstance(row, dict) or not isinstance(row.get("name"), str)
                    or type(row.get("optional")) is not bool or type(row.get("present")) is not bool):
                return None
            result.append((row["name"], row["optional"], row["present"]))
        return result

    def counts(delta):
        return [dict(name=name, optional=optional, present=present, count=count)
                for (name, optional, present), count in sorted(delta.items())]

    a, b = observations(old), observations(new)
    if a is None or b is None:
        return dict(old_available=a is not None, new_available=b is not None,
                    added=None, removed=None, order_only=None)
    left, right = Counter(a), Counter(b)
    return dict(old_available=True, new_available=True, added=counts(right - left),
                removed=counts(left - right), order_only=a != b and left == right)


def stream_detail(old, new, records_changed):
    header = changed_fields(old["header"], new["header"])
    footer = changed_fields(old["footer"], new["footer"])
    # Validation admits exactly one header and footer and unique keyed rows
    # in between. If all their raw hashes match, only row order can differ.
    same_header = old["header_hash"] == new["header_hash"]
    same_footer = old["footer_hash"] == new["footer_hash"]
    return dict(header_fields_changed=header, footer_fields_changed=footer,
                header_serialization_only=not same_header and not header,
                footer_serialization_only=not same_footer and not footer,
                header_env=lookup_delta(old["header"], new["header"]),
                order_only=same_header and same_footer and not records_changed)


def compare(before, after):
    old_hash, old_streams, old, old_sources, old_manifest, old_meta = review_input(before)
    new_hash, new_streams, new, new_sources, new_manifest, new_meta = review_input(after)
    changed_sources = None
    if old_sources is not None and new_sources is not None:
        changed_sources = sorted(k for k in old_sources if old_sources[k] != new_sources[k])
    streams = sorted(name for name in old_streams if old_streams[name] != new_streams[name])
    keys = old.keys() | new.keys()
    direct = {key for key in keys if old.get(key) != new.get(key)}
    changed_crates = {key[0] for key in direct}
    details = {name: stream_detail(old_meta[name], new_meta[name], name in changed_crates)
               for name in streams}
    fields = changed_fields(old_manifest, new_manifest)
    functions = {path for _, reason, path in direct if reason == "function"}
    changes = []
    for key in sorted(keys):
        # A trait method can supply all clauses of a byte-identical implementation.
        # A validated contract_from always names a declaration, never another impl.
        inherited = sorted({index[key][1] for index in (old, new)
                            if key in index and index[key][1] in functions})
        if key not in direct and not inherited:
            continue
        crate, reason, path = key
        change = ("added" if key not in old else "removed" if key not in new
                  else "modified" if key in direct else "inherited")
        changes.append(dict(crate=crate, reason=reason, path=path, change=change,
                            changed_declarations=inherited))
    return dict(schema="rattle.stdlib-contract-diff.v1", old_manifest_sha256=old_hash,
                new_manifest_sha256=new_hash, changed_streams=streams, records=changes,
                stream_details=details, manifest_fields_changed=fields,
                manifest_serialization_only=old_hash != new_hash and not fields,
                changed_interfaces=changed_fields(old_manifest["interfaces_sha256"],
                                                  new_manifest["interfaces_sha256"]),
                changed_sources=changed_sources, review_required=old_hash != new_hash or changed_sources is None)


def export(build, destination):
    compiler = build / "rattle"
    tree = HERE / "build/arm64/rattle"
    crate_list = HERE / "seed/crates.txt"
    seed = crate_list.read_bytes()
    roots = {name: (root, deps) for name, root, *deps in
             (line.split() for line in seed.decode("utf-8").splitlines())}
    commands = []
    inputs = set()
    for name in LIBRARY.split(","):
        root, deps = roots[name]
        if root != f"library/{name}/src/lib.rt":
            raise ValueError(f"unexpected library root: {root}")
        path = destination / f"{name}.jsonl"
        interfaces = []
        for dep in deps:
            for kind in ("interface", "codegen-interface"):
                interface = build / f"{dep}.{kind}"
                inputs.add(interface)
                interfaces.extend(["--" + kind, interface])
        commands.append([compiler, "contract-list", *FLAGS, "--crate-name", name, "--output", path,
                         *interfaces, root])

    def fingerprints():
        return {"compiler_sha256": digest(compiler),
                "checker_library_sha256": digest(build / "libantt_link.dylib"),
                "sources_sha256": {name: source_digest(tree / roots[name][0]) for name in LIBRARY.split(",")},
                "interfaces_sha256": {p.name: digest(p) for p in sorted(inputs)}}

    if {p.name for p in inputs} != INTERFACES:
        raise ValueError("unexpected dependency interface inventory in crate list")
    before = fingerprints()
    for command in commands:
        subprocess.run(command, cwd=tree, check=True, timeout=120)
    exports = inspect_library(destination)
    manifest = {
        "version": 2, "kind": "source-contracts", "target": TARGET, "flags": FLAGS,
        "compiler_version": subprocess.check_output([compiler, "--version"], text=True).strip(),
        **before, "crate_list_sha256": hashlib.sha256(seed).hexdigest(), "crates": exports,
    }
    if crate_list.read_bytes() != seed or fingerprints() != before:
        raise ValueError("compiler, checker, crate list, library sources or dependency interfaces changed during export")
    (destination / "manifest.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", action="store_true", help="compare two existing export directories")
    parser.add_argument("build", type=Path, metavar="BUILD_OR_OLD")
    parser.add_argument("output", type=Path, metavar="OUTPUT_OR_NEW")
    args = parser.parse_args()
    if args.compare:
        try:
            report = compare(args.build, args.output)
        except (OSError, KeyError, TypeError, ValueError, AttributeError) as error:
            parser.error(f"invalid export: {error}")
        print(json.dumps(report, sort_keys=True))
        return int(report["review_required"])
    if args.output.exists() or args.output.is_symlink():
        parser.error("use a fresh output directory")
    with tempfile.TemporaryDirectory(dir=args.output.parent) as temp:
        stage = Path(temp) / "contracts"
        stage.mkdir()
        export(args.build.resolve(), stage)
        stage.rename(args.output)


if __name__ == "__main__":
    raise SystemExit(main())
