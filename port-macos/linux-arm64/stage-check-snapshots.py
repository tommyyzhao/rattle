#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Stage bounded, exact interface edit checks in a disposable developer compiler."""
import argparse
from pathlib import Path


def stage(tree):
    disk = tree / "rattle/compiler/driver/files/src/disk.rt"
    steps = tree / "rattle/compiler/cli/src/steps.rt"
    sources = {}
    for path, replacements in (
        (steps, [('''pub fn mir(arguments: &Arguments<'_>, pool: &Pool) -> Result<(), String> {
''', '''pub fn mir(arguments: &Arguments<'_>, pool: &Pool) -> Result<(), String> {
    if arguments.output == "/dev/null" && !arguments.is_incremental {
        Disk::snapshot_interfaces();
    }
''')]),
        (disk, [
            ("impl Disk {", """// Only one-shot developer checks enable this. Retain at most four
// 2 MiB inputs and compare the actual bytes again before success.
static SNAPSHOTS: Mutex<Option<Vec<(String, Vec<u8>)>>> = Mutex::new(None);

// Read a bounded chunk even if the file has grown since its first read.
#[partial]
#[unconfined]
fn unchanged(path: &str, old: &[u8]) -> bool {
    let Ok(mut file) = fs::File::open(path) else { return false; };
    let mut buffer = vec![0; 65536];
    let mut remaining = old;
    loop {
        let n = match file.read(&mut buffer) {
            Ok(0) => return remaining.is_empty(),
            Ok(n) => n,
            Err(error) if error.kind() == ErrorKind::Interrupted => continue,
            Err(_) => return false,
        };
        let Some(chunk) = buffer.get(..n) else { return false; };
        if remaining.get(..n) != Some(chunk) { return false; }
        let Some(rest) = remaining.get(n..) else { return false; };
        remaining = rest;
    }
}

impl Disk {
    #[unconfined]
    pub fn snapshot_interfaces() {
        *SNAPSHOTS.lock() = Some(Vec::new());
    }
"""),
            ("    let seen = match outcome {", """    if path.ends_with(".rti") || path.ends_with(".rtc") {
        if let Some(saved) = SNAPSHOTS.lock().as_mut() {
            for (name, old) in saved.iter() {
                if name.as_str() == path {
                    if !matches!(outcome, Ok(bytes) if bytes.as_slice() == old.as_slice()) {
                        CHANGED.lock().push(String::from(path));
                    }
                    return;
                }
            }
            if let Ok(bytes) = outcome {
                if saved.len() < 4 && bytes.len() >= 65536 && bytes.len() <= 2097152
                    && READ.lock().get(path).is_none() && !is_stream(path) {
                    saved.push((String::from(path), bytes.clone()));
                    return;
                }
            }
        }
    }
    let seen = match outcome {"""),
            ("pub fn forget(path: &str) {", """pub fn forget(path: &str) {
    if let Some(saved) = SNAPSHOTS.lock().as_mut() {
        saved.retain(|pair| pair.0.as_str() != path);
    }"""),
            ("pub fn edited() -> Option<String> {", """pub fn edited() -> Option<String> {
    if let Some(saved) = SNAPSHOTS.lock().as_ref() {
        for (name, old) in saved.iter() {
            let path = name.as_str();
            if is_stream(path) || !unchanged(path, old.as_slice()) {
                return Some(String::from(path));
            }
        }
    }"""),
        ]),
    ):
        text = path.read_text()
        for old, new in replacements:
            if text.count(old) != 1 or new in text:
                raise ValueError(f"unexpected source or already staged: {path}")
            text = text.replace(old, new)
        sources[path] = text
    for path, text in sources.items():
        path.write_text(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    stage(parser.parse_args().tree)
