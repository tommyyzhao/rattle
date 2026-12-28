# SPDX-License-Identifier: Apache-2.0
"""Restart native transit workers at each output and journal boundary."""
import gzip
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from test_journal import encode
from test_replay import histories

here = Path(__file__).resolve().parent
port = here.parents[1]
sys.path.insert(0, str(here.parent / "gtfs"))
from test_gtfs import oracle

valid = histories()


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


def check(bins, folder, restart, retry=False):
    log = folder / "events"
    archive = folder / "trips.txt.gz"
    trips = folder / "trips.txt"
    routes = folder / "routes.txt"
    totals = folder / "totals.csv"
    packed = folder / "totals.csv.gz"
    routes.write_bytes('route_id,route_short_name\r\nA,"East, 1"\r\nB,東\r\n'.encode())
    feed = b'route_id,service_id\n' + b'B,WK\nA,"S,A"\nA,WK\n' * 5000
    archive.write_bytes(gzip.compress(feed, mtime=0))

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

    def work(step, stop=None, fail=False):
        target, command = {
            "ingest": (trips, [bins / "codec", "ingest", archive]),
            "aggregate": (totals, [bins / "gtfs_join", routes, trips]),
            "compress": (packed, [bins / "codec", "compress", totals]),
        }[step]
        stage = target.with_suffix(target.suffix + ".pending")
        with stage.open("wb") as out:
            p = subprocess.run(command, stdout=out, stderr=subprocess.PIPE, timeout=10)
            if not fail:
                p.check_returncode()
                os.fsync(out.fileno())
        if fail:
            assert p.returncode == 1 and b"unknown route_id" in p.stderr, p
            stage.unlink()
            assert not target.exists()
            return
        if stop == "staged":
            assert not target.exists()
            return
        stage.replace(target)
        if step == "ingest":
            assert trips.read_bytes() == feed
        elif step == "aggregate":
            assert totals.read_bytes() == oracle(folder)
        else:
            assert gzip.decompress(packed.read_bytes()) == oracle(folder)
        return target.read_bytes()

    history = ""
    for step in ("ingest", "aggregate", "compress"):
        action, name, attempt = state(history)
        assert (action, name) == ("run", step)
        if retry and step == "aggregate":
            trips.write_bytes(feed + b"unknown,WK\n")
            work(step, fail=True)
            assert state(history, "F2") == ["wait", "3"]
            history += "F2"
            assert state(history) == ["wait", "3"]
            trips.write_bytes(feed)  # External repair before the recorded timer.
            assert state(history, "T3") == ["run", step, "3"]
            history += "T3"
            attempt = "3"
        previous = None
        if restart and step == restart[0] and restart[1] != "recorded":
            previous = work(step, stop=restart[1])
            assert state(history) == ["run", step, attempt]
        output = work(step)
        if previous is not None:
            assert output == previous
        state(history, "S" + attempt)
        history += "S" + attempt
        if restart == (step, "recorded"):
            # The journal committed, but the worker lost the response.
            duplicate = subprocess.run([bins / "journal", log, "S" + attempt],
                                       capture_output=True, timeout=10)
            assert duplicate.returncode == 1 and b"invalid transition" in duplicate.stderr
            assert log.read_bytes() == encode(history)
            state(history)
    assert history == ("S1F2T3S3S4" if retry else "S1S2S3")
    assert state(history) == ["completed"]
    assert not list(folder.glob("*.pending"))


if __name__ == "__main__":
    for baseline in (True, False):
        with tempfile.TemporaryDirectory() as tmp:
            bins = Path(tmp)
            build(bins, baseline)
            cases = [(step, stop) for step in ("ingest", "aggregate", "compress")
                     for stop in ("staged", "published", "recorded")]
            for case in cases + [None]:
                with tempfile.TemporaryDirectory() as folder:
                    check(bins, Path(folder), case, retry=case is None)
            print("baseline" if baseline else "optimized", "nine restarts and one retry passed")
