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
eight bytes can start a match, it uses Rattle's byte search to skip to
a possible start or past an already counted line. Otherwise it checks
one byte at a time. Both loops share the same match state.
