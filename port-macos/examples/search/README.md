# Count matching lines

From `port-macos`, build and test with

```sh
./compile.sh examples/search/count_lines.rt build/count_lines
python3 examples/search/test_count.py build/count_lines
build/count_lines 'pub fn ' < examples/gtfs/gtfs_join.rt
```

Give one nonempty UTF-8 literal without LF. The program scans stdin as bytes,
including NUL and invalid UTF-8. LF separates lines. A final unterminated
line counts, and multiple matches on a line count once. The exit status is
0 for any matching lines, 1 for none and 2 for usage or I/O errors.

The Knuth–Morris–Pratt prefix table uses one index per pattern byte. A 64 KiB
input buffer and the match length carry the search across reads. Even a line
longer than memory needs no extra storage. This example has no regex or
file traversal support.

On longer reads the program samples 128 bytes. If fewer than one in
eight bytes can start a match, it skips to the next possible start.
When starts are common and the last byte differs from the first, it
looks for possible ends instead. For example, in a long run of `a` bytes,
`aaaaab` can only finish at a `b`. The scanner checks the window ending
there and keeps any partial match at the end of a read. Four consecutive
searches saving fewer than 24 bytes each end this scan for the current
read. For one or two bytes the scanner can track the whole prefix in
the match length alone. Longer patterns use the prefix table and skip
to the next LF after a hit. All paths share the same match length.
