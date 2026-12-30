# SPDX-License-Identifier: Apache-2.0
"""Split the project's published checker assets into portable, inert data."""
import base64
import hashlib
from pathlib import Path
import sys
import urllib.request

out = Path(sys.argv[1])
out.mkdir(exist_ok=True, parents=True)
for file, count, digest in [
    ('antt.wasm.gz', 4, '0a8612f90975b13c1834c978095ab721275c31f125c7b31caf27132ad260bc9b'),
    ('std.bin.gz', 2, 'b5a63ced0cf271562588147f3b289b6911ee6cf6d6470bc0ac5a3cdf5bcfd820'),
]:
    if (out / file).exists():
        data = (out / file).read_bytes()
    else:
        url = 'https://rattle-foundation.github.io/try/' + file + '?v=5cb23fd4f93b'
        with urllib.request.urlopen(url, timeout=90) as response:
            data = response.read(16 << 20)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('unexpected AnTT release asset ' + file)
    text = base64.b64encode(data).decode('ascii')
    for i in range(count):
        chunk = text[i * len(text) // count:(i + 1) * len(text) // count]
        (out / (file.split('.')[0] + str(i) + '.mjs')).write_text('export default "' + chunk + '";\n')
