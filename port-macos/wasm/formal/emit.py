# SPDX-License-Identifier: Apache-2.0
"""Run the existing direct emitter, without a second lowering implementation."""
import os
from pathlib import Path
import subprocess
import sys

here = Path(__file__).resolve().parents[1]
source = Path(sys.argv[1]).resolve()
script = subprocess.check_output([sys.executable, here / 'bundle.py', source])
if script != (here / 'pilot.js').read_bytes():
    raise ValueError("source or emitter drift: review the pinned pilot before proving")
# Capture the original array, not the deliberate mutation in the last test.
env = dict(os.environ, OUTPUT=str(Path(sys.argv[2]).resolve()))
subprocess.run(['node', '--input-type=commonjs'], check=True, env=env,
               input=script + b'\nrequire("node:fs").writeFileSync(process.env.OUTPUT, bytes);\n')
