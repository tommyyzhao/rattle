# SPDX-License-Identifier: Apache-2.0
"""Emit a standalone Node script from the native validator's leaf terms."""
import hashlib
import json
from pathlib import Path
import runpy
import sys

here = Path(__file__).resolve().parent
directory = Path(sys.argv[1]) if len(sys.argv) > 1 else here.parent / "linux-arm64"
sys.path.insert(0, str(directory))
functions = runpy.run_path(str(directory / "validate-leaves.py"))["functions"]
sources = {}
leaves = {}
for name in ("witness.rt", "wordmath.rt", "chains.rt"):
    data = (directory / name).read_bytes()
    sources[name] = hashlib.sha256(data).hexdigest()
    for key, term in functions(data.decode()).items():
        if key in leaves:
            raise ValueError(f"duplicate leaf {key}")
        leaves[key] = term

print("// SPDX-License-Identifier: Apache-2.0")
print("const sources =", json.dumps(sources) + ";")
print("const leaves =", json.dumps(leaves) + ";")
# Carry the very same byte literal as the standalone Lean theorem.
model = (here / "formal/Wasm.lean").read_text()
literal = model.split("def image : Bytes := ")[1].splitlines()[0]
print("const reference =", json.dumps(list(bytes(json.loads(literal)))) + ";")
print((here / "runner.js").read_text().rstrip())
