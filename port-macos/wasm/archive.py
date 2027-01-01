# SPDX-License-Identifier: Apache-2.0
"""Create a reproducible offline ZIP with the compiler kit's notices."""
import argparse
import base64
from io import BytesIO
import hashlib
from pathlib import Path
import sys
from zipfile import ZipFile, ZipInfo

from verify_release import RUNTIME_FILES, verify

root = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--require-proof', action='store_true',
                    help='verify the full compiler and AnTT kit before writing the ZIP')
for argument in ('dist', 'kit', 'archive'):
    parser.add_argument(argument, type=Path)
args = parser.parse_args()
dist, kit, archive = args.dist, args.kit, args.archive
files = {}
for name in ['rattle.mjs', 'rattle.d.mts', 'example.mts', *(f'data{i}.mjs' for i in range(5))]:
    files[name] = dist / name
# Package the standalone host, scheduler and memory suites only with the same interpreter
# bytes and inlined loop and scheduler bodies it will exercise.
cli = files['rattle.mjs'].read_text()
vm = root / '.build/vm.wasm'
encoded = base64.b64encode(vm.read_bytes()).decode()
if f"const runtime = Buffer.from('{encoded}','base64');" not in cli.splitlines():
    sys.exit('rebuild CLI before archiving: interpreter mismatch')
files['.build/vm.wasm'] = vm
for name in RUNTIME_FILES:
    source = root / name
    body = '\n'.join(line if line.startswith('export class CompileError') else line.removeprefix('export ') for line in source.read_text().splitlines()
                     if not line.startswith('import ')) + '\n'
    if cli.count(body) != 1:
        sys.exit('rebuild CLI before archiving: source mismatch in ' + name)
    files[name] = source
files['test-scheduler.mjs'] = root / 'test-scheduler.mjs'
files['test-layout.mjs'] = root / 'test-layout.mjs'
files['test-stages.mjs'] = root / 'test-stages.mjs'
files['test-object.mjs'] = root / 'test-object.mjs'
files['test-dispatch.mjs'] = root / 'test-dispatch.mjs'
files['test-trace-reader.mjs'] = root / 'test-trace-reader.mjs'
files['test-branches.mjs'] = root / 'test-branches.mjs'
files['test-mixed-trace.mjs'] = root / 'test-mixed-trace.mjs'
files['test-register-loop.mjs'] = root / 'test-register-loop.mjs'
files['test-registers.mjs'] = root / 'test-registers.mjs'
files['test-memory.mjs'] = root / 'test-memory.mjs'
for name in ['README.md', 'check.py', 'controls.py', 'Boundary.lean', 'Scheduler.lean',
             'Dispatch.lean', 'Session.lean', 'Replay.lean', 'Selection.lean', 'Calls.lean', 'Registers.lean', 'Stack.lean', 'Segments.lean', 'Elf.lean', 'Relocation.lean', 'ObjectFile.lean', 'TraceExit.lean', 'ContextExit.lean', 'BranchBytes.lean', 'TraceModule.lean', 'RegisterLoop.lean', 'MixedTrace.lean', 'LinkedTrace.lean', 'LoadedCalls.lean', 'FlagWrite.lean', 'Package.lean', 'Trace.lean', 'Conditions.lean',
             'VersionBlock.lean', 'Multiply.lean', 'VectorIO.lean', 'Memory.lean', 'MemoryGuard.lean', 'Address.lean', 'Transfer.lean', 'Arguments.lean', 'Restart.lean', 'Prefix.lean', 'Recording.lean', 'Cache.lean', 'MemoryLoop.lean', 'ContextFrame.lean', 'LoopReturn.lean', 'LoopChunks.lean', 'BodySymbol.lean', 'BodyFile.lean', 'ObjectIndex.lean', 'Helper.lean', 'Flags.lean', 'Branches.lean', 'Wasm.lean', 'Wasm.antt']:
    files['formal/' + name] = root / 'formal' / name
files['formal/test-boundary.mjs'] = root / 'formal' / 'test-boundary.mjs'
files['formal/peer.mjs'] = root / 'formal' / 'peer.mjs'
for name in ['flag-write.mjs', 'flag-write.py', 'mixed-trace.mjs', 'mixed-trace.py', 'register-loop.mjs', 'register-loop.py', 'trace-module.mjs', 'trace-module.py', 'memory-loop.mjs', 'context-frame.mjs', 'loop-return.mjs', 'chunks.mjs', 'chunks.py', 'loop-return.py', 'context-frame.py', 'memory-loop.py', 'cache.mjs', 'cache.py', 'recording.mjs', 'recording.py', 'restart.mjs', 'restart.py', 'session-edits.mjs', 'arguments.mjs', 'arguments.py', 'address.mjs', 'address.py', 'memory-guard.mjs', 'memory-guard.py', 'branch-bytes.mjs', 'branch-bytes.py', 'exits.mjs', 'exits.py', 'objects.mjs', 'elf.py', 'registers.mjs', 'registers.py', 'vector.mjs', 'vector.py', 'version-records.mjs', 'version-records.py']:
    files['formal/' + name] = root / 'formal' / name
files['formal/test-symbols.mjs'] = root / 'formal/test-symbols.mjs'
for name in ['wordmath.rt', 'native_elf.py', 'invoice_workload.py']:
    files['linux-arm64/' + name] = root.parent / 'linux-arm64' / name
for name in ['direct.mjs', 'lab.mjs', 'corpus.mjs', 'test.mjs', 'README.md']:
    files['direct/' + name] = root / 'direct' / name
if (dist / 'antt0.mjs').exists():
    if (dist / 'Model.antt').is_file():
        files['direct/Model.antt'] = dist / 'Model.antt'
        for name in ['checked.mjs', 'test-checked.mjs']:
            files['direct/' + name] = root / 'direct' / name
    for name in ['antt0', 'antt1', 'antt2', 'antt3', 'std0', 'std1']:
        files[name + '.mjs'] = dist / (name + '.mjs')
    for name in ['sum.antt', 'test-proof.mjs', 'test-replay.mjs']:
        files[name] = root / name
    antt = root.parent.parent / 'antt'
    files['notices/antt/NOTICE.md'] = antt / 'NOTICE.md'
    for directory in (antt / 'third_party').iterdir():
        for path in directory.glob('*'):
            if path.is_file() and path.name.startswith(('LICENSE', 'NOTICE', 'COPYRIGHT')):
                files['notices/antt/' + path.relative_to(antt).as_posix()] = path
for name in ['test-invoice.mjs', 'test-runtime.mjs', 'benchmark.mjs', 'bench.rt', 'threads.rt', 'mutex.rt', 'io.rt',
             'README.md', 'sample.rt', 'floats.rt', 'check.py', 'test-worker.mjs',
             'test-session.mjs', 'test-floats.mjs', 'test-cache.mjs', 'test-collatz.mts']:
    files[name] = root / name
for name in ['LICENSE', 'NOTICE']:
    files[name] = kit / name
for file in (kit / 'notices').rglob('*'):
    if file.is_file():
        files[file.relative_to(kit).as_posix()] = file
if not any(name.startswith('notices/') for name in files):
    sys.exit('missing compiler kit notices')
sums = []
# Keep the checked bytes private until all release checks pass. Compiler-only
# packaging remains available without the optional AnTT or direct pilot kit.
target = BytesIO() if args.require_proof else archive
with ZipFile(target, 'x') as output:
    for name, file in sorted(files.items()):
        data = file.read_bytes()
        sums.append(f'{hashlib.sha256(data).hexdigest()}  {name}\n')
        output.writestr(ZipInfo(name), data)
    output.writestr(ZipInfo('SHA256SUMS'), ''.join(sums))
if args.require_proof:
    with ZipFile(target) as staged:
        verify(staged)
    with archive.open('xb') as dest:
        dest.write(target.getbuffer())
print(hashlib.sha256(archive.read_bytes()).hexdigest(), archive)
