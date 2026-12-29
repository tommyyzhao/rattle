# SPDX-License-Identifier: Apache-2.0
"""Restart native transit workers at each output and journal boundary."""
from contextlib import nullcontext
import errno
import gzip
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from unittest.mock import patch

from test_journal import encode
from test_replay import histories

here = Path(__file__).resolve().parent
port = here.parents[1]
sys.path.insert(0, str(here.parent / "gtfs"))
from test_gtfs import oracle

valid = histories()


class PublishedButUnsynced(OSError):
    """The new name is visible, but directory sync did not complete."""


def sync_parent(target):
    try:
        fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError as error:
        raise PublishedButUnsynced(f"{target} published, durability unknown") from error


def build(dest, baseline):
    flag = ["--proved"] if baseline else []
    for name in ("journal", "replay", "gtfs_join"):
        src = here.parent / "gtfs" if name == "gtfs_join" else here
        subprocess.run([port / "compile.sh", *flag, src / f"{name}.rt", dest / name], check=True)
    # compile.sh has populated build/std. Use the actual stack library as
    # a separate source crate so both generators exercise the same codec.
    libs = "core,os,access,global,alloc,heap,std"
    std = port / "build/std"
    subprocess.run([
        port / "build/rattle-a64", "build", "--unproved", "--target", "aarch64-macos",
        "--baseline" if baseline else "-O3", "--library-crates", libs, "--threads", "2",
        "--crate-name", "codec", "--output", dest / "codec",
        *(f"{lib}={std}/{lib}.rti" for lib in libs.split(",")),
        f"compress={port.parent}/stack/compress/src/lib.rs,{libs}",
        f"codec={here}/codec.rt,{libs},compress",
    ], check=True)
    for name in ("journal", "replay", "gtfs_join", "codec"):
        subprocess.run(["codesign", "-v", dest / name], check=True)


def read_feed(source):
    with (source / "trips.txt").open("rb") as trips:
        data = trips.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        raise ValueError(f"{source}/trips.txt exceeds the codec's 1 MiB limit")
    return (source / "routes.txt").read_bytes(), data


def check(bins, folder, restart=None, fault=None, inputs=None, existing=False):
    log = folder / "events"
    archive = folder / "trips.txt.gz"
    trips = folder / "trips.txt"
    routes = folder / "routes.txt"
    totals = folder / "totals.csv"
    packed = folder / "totals.csv.gz"
    if inputs is None:
        route_data = 'route_id,route_short_name\r\nA,"East, 1"\r\nB,東\r\n'.encode()
        feed = b'route_id,service_id\n' + b'B,WK\nA,"S,A"\nA,WK\n' * 5000
    else:
        route_data, feed = inputs
    routes.write_bytes(route_data)
    # Never derive the reference result from files a worker can change.
    with tempfile.TemporaryDirectory() as tmp:
        frozen = Path(tmp)
        (frozen / "routes.txt").write_bytes(route_data)
        (frozen / "trips.txt").write_bytes(feed)
        expected_totals = oracle(frozen)
    committed = {routes: route_data}

    def verify_inputs():
        for path, expected in committed.items():
            if path.read_bytes() != expected:
                raise ValueError(f"changed pipeline file: {path.name}")

    original = gzip.compress(feed, mtime=0)
    archive.write_bytes(original)

    def state(history, event=None):
        # A fresh process recovers the command from disk. Cross-check both
        # the record bytes and a full replay against the independent grammar.
        args = [bins / "journal", log]
        if event:
            args.append(event)
            history += event
        result = subprocess.check_output(args, timeout=10)
        expected = (valid[history] + "\n").encode()
        assert result == expected, (args, result, expected)
        assert subprocess.check_output([bins / "replay"], input=history.encode() + b"\n",
                                       timeout=10) == expected
        assert (log.read_bytes() if log.exists() else b"") == encode(history)
        return result.decode().split()

    workers = {
        "ingest": (trips, [bins / "codec", "ingest", archive]),
        "aggregate": (totals, [bins / "gtfs_join", routes, trips]),
        "compress": (packed, [bins / "codec", "compress", totals]),
    }

    def work(step, stop=None, substitute=None, previous=None):
        target, command = workers[step]
        stage = target.with_suffix(target.suffix + ".pending")
        try:
            with stage.open("wb") as out:
                result = subprocess.run(substitute or command, stdout=out, stderr=subprocess.PIPE,
                                        timeout=10, check=True)
                if result.stderr:
                    raise ValueError("unexpected stderr")
                os.fsync(out.fileno())
            data = stage.read_bytes()
            actual = gzip.decompress(data) if step == "compress" else data
            verify_inputs()
            expected = feed if step == "ingest" else expected_totals
            if actual != expected:
                raise ValueError("wrong output")
            if previous is not None and data != previous:
                raise ValueError("retry differs from published output")
            if stop == "staged":
                assert not target.exists()
                return
            stage.replace(target)
        except Exception:
            stage.unlink(missing_ok=True)
            raise
        # A failed directory sync cannot undo a successful replacement.
        sync_parent(target)
        return data

    def retry_worker(step, history, attempt):
        substitute = None
        target = trips if step == "ingest" else totals
        if fault == "unexpected stderr":
            substitute = [sys.executable, "-c", """
import gzip, sys
with gzip.open(sys.argv[1]) as source:
    sys.stdout.buffer.write(source.read())
sys.stderr.buffer.write(b"!")
""", archive]
        elif fault == "extra member":
            # Both members are valid. The codec must succeed, but the decoded
            # feed has one extra byte and must not replace the prior result.
            archive.write_bytes(original + gzip.compress(b"!", mtime=0))
        elif fault == "short feed":
            archive.write_bytes(gzip.compress(feed[:-1], mtime=0))
        elif step == "ingest":
            damaged = bytearray(original)
            damaged[-8] ^= 1  # First byte of the gzip trailer CRC.
            archive.write_bytes(damaged if fault == "crc" else original[:-8])
        else:
            trips.write_bytes(feed + b"unknown,WK\n")
        target.write_bytes(b"previous result")
        try:
            work(step, substitute=substitute)
        except ValueError as error:
            assert fault in ("extra member", "short feed", "unexpected stderr"), error
            assert str(error) == ("unexpected stderr" if substitute else "wrong output"), error
        except subprocess.CalledProcessError as error:
            assert fault in ("crc", "truncated", "route") and error.returncode == 1
            if fault == "route":
                assert b"unknown route_id" in error.stderr
        else:
            raise AssertionError(f"worker accepted {fault}")
        assert target.read_bytes() == b"previous result"
        assert not list(folder.glob("*.pending"))
        assert state(history) == ["run", step, attempt]
        following = str(int(attempt) + 1)
        assert state(history, "F" + attempt) == ["wait", following]
        history += "F" + attempt
        assert state(history) == ["wait", following]
        if fault == "extra member":
            # The same feed split across members is a valid retry.
            split = len(feed) // 2
            archive.write_bytes(gzip.compress(feed[:split], mtime=0) + gzip.compress(feed[split:], mtime=0))
        elif step == "ingest":
            archive.write_bytes(original)
        else:
            trips.write_bytes(feed)
        assert state(history, "T" + following) == ["run", step, following]
        history += "T" + following
        return history, following

    def retry_publish(history, attempt):
        # The worker succeeds, but the coordinator cannot publish its file.
        totals.mkdir()
        marker = totals / "keep"
        marker.write_bytes(b"untouched")
        try:
            work("aggregate")
        except IsADirectoryError as error:
            assert Path(error.filename2) == totals
        else:
            raise AssertionError("replaced a directory with a file")
        assert marker.read_bytes() == b"untouched"
        assert not list(folder.glob("*.pending"))
        assert state(history) == ["run", "aggregate", attempt]
        marker.unlink()
        totals.rmdir()

    def retry_sync(history, attempt, directory):
        sentinel = b"previous result"
        if existing:
            totals.write_bytes(sentinel)
        real_sync = os.fsync

        def fail_sync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode) == directory:
                raise OSError(errno.EIO, "injected sync failure")
            real_sync(fd)

        prior = totals.open("rb") if existing else nullcontext()
        with prior as reader, patch.object(os, "fsync", fail_sync):
            try:
                work("aggregate")
            except PublishedButUnsynced as error:
                assert directory and error.__cause__.errno == errno.EIO
            except OSError as error:
                assert not directory and error.errno == errno.EIO
            else:
                raise AssertionError("sync failure did not stop publication or acknowledgement")
            if reader is not None:
                assert reader.read() == sentinel
        assert not list(folder.glob("*.pending"))
        assert state(history) == ["run", "aggregate", attempt]
        if directory:
            assert totals.read_bytes() == expected_totals
            return totals.read_bytes()
        if existing:
            assert totals.read_bytes() == sentinel
        else:
            assert not totals.exists()
        return None

    history = ""
    failed_step = {"crc": "ingest", "truncated": "ingest", "route": "aggregate",
                   "extra member": "ingest", "short feed": "ingest", "unexpected stderr": "ingest"}
    for step in ("ingest", "aggregate", "compress"):
        action, name, attempt = state(history)
        assert (action, name) == ("run", step)
        if failed_step.get(fault) == step:
            history, attempt = retry_worker(step, history, attempt)
        if step == "aggregate" and fault == "publish":
            retry_publish(history, attempt)
        previous = None
        if step == "aggregate" and fault in ("file sync", "directory sync"):
            previous = retry_sync(history, attempt, fault == "directory sync")
        if restart and step == restart[0] and restart[1] != "recorded":
            previous = work(step, stop=restart[1])
            assert state(history) == ["run", step, attempt]
        output = work(step, previous=previous)
        target, _ = workers[step]
        committed[target] = output
        verify_inputs()
        state(history, "S" + attempt)
        history += "S" + attempt
        if restart == (step, "recorded"):
            # The journal committed, but the worker lost the response.
            duplicate = subprocess.run([bins / "journal", log, "S" + attempt],
                                       capture_output=True, timeout=10)
            assert duplicate.returncode == 1 and b"invalid transition" in duplicate.stderr
            assert log.read_bytes() == encode(history)
            state(history)
    expected = {"ingest": "F1T2S2S3S4", "aggregate": "S1F2T3S3S4"}
    assert history == expected.get(failed_step.get(fault), "S1S2S3")
    assert state(history) == ["completed"]
    assert not list(folder.glob("*.pending"))


def check_drift(bins, folder, fault):
    # Change the copied input after ingest or just before a retry. Keep its
    # length and timestamp so only a content check can notice the change.
    route_data = b"route_id,route_short_name\nA,X\n"
    feed = b"route_id,service_id\nA,U\n"
    routes = folder / "routes.txt"
    totals = folder / "totals.csv"
    run = subprocess.run

    def edit_before_join(args, *rest, **kwargs):
        if args[0] == bins / "gtfs_join" and (fault is None or totals.is_file()):
            info = routes.stat()
            routes.write_bytes(route_data.replace(b",X", b",Y"))
            os.utime(routes, ns=(info.st_atime_ns, info.st_mtime_ns))
        return run(args, *rest, **kwargs)

    with patch.object(subprocess, "run", edit_before_join):
        try:
            check(bins, folder, inputs=(route_data, feed), fault=fault)
        except ValueError as error:
            assert str(error) == "changed pipeline file: routes.txt", error
        else:
            raise AssertionError("acknowledged changed route data")
    assert (folder / "events").read_bytes() == encode("S1")
    assert not list(folder.glob("*.pending"))
    if fault is None:
        assert not totals.exists()
    else:
        assert totals.read_bytes().splitlines()[-1] == b"A,U,X,1"


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run this test with Python assertions enabled")
    for baseline in (True, False):
        with tempfile.TemporaryDirectory() as tmp:
            bins = Path(tmp)
            build(bins, baseline)
            bad = subprocess.run([bins / "codec", "ingest", b"\xff"], capture_output=True, timeout=10)
            assert bad.returncode == 2 and not bad.stdout and bad.stderr, bad
            cases = [(step, stop) for step in ("ingest", "aggregate", "compress")
                     for stop in ("staged", "published", "recorded")]
            for case in cases:
                with tempfile.TemporaryDirectory() as folder:
                    check(bins, Path(folder), restart=case)
            for fault in ("crc", "truncated", "route", "publish", "extra member", "short feed", "unexpected stderr"):
                with tempfile.TemporaryDirectory() as folder:
                    check(bins, Path(folder), fault=fault)
            mode = "baseline" if baseline else "optimized"
            for fault in ("file sync", "directory sync"):
                for existing in (False, True):
                    with tempfile.TemporaryDirectory() as folder:
                        check(bins, Path(folder), fault=fault, existing=existing)
            for fault in (None, "directory sync"):
                with tempfile.TemporaryDirectory() as folder:
                    check_drift(bins, Path(folder), fault)
            print(mode, "nine restarts, eleven failure cases and two input changes passed")
            for source in map(Path, sys.argv[1:]):
                inputs = read_feed(source)
                for case in [None, *cases]:
                    with tempfile.TemporaryDirectory() as folder:
                        check(bins, Path(folder), restart=case, inputs=inputs)
                print(mode, source, "clean run and nine restarts passed")
