# SPDX-License-Identifier: Apache-2.0
"""Check the direct pilot image. Select either or both proof systems."""
import argparse
from hashlib import sha256
import json
import re
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
NAMES = ('difference', 'product', 'larger', 'double_plus', 'undo',
         'next_product', 'minimum', 'add_words')


def sized(data):
    if len(data) >= 128:
        raise ValueError("outside single-byte length subset")
    return bytes([len(data)]) + data


def bodies(image):
    exports = b''.join(sized(name.encode()) + bytes([0, i]) for i, name in enumerate(NAMES))
    header = (b'\0asm\1\0\0\0' + bytes([1, 7, 1, 96, 2, 126, 126, 1, 126])
              + bytes([3, 9, 8]) + bytes(8) + b'\7' + sized(b'\x08' + exports) + b'\x0a')
    rest = image[len(header):]
    if not rest or image != header + sized(rest[1:]) or rest[1:2] != b'\x08':
        raise ValueError("unexpected signature, exports or sections")
    rest = rest[2:]
    result = {}
    for name in NAMES:
        if not rest or not 2 <= rest[0] < 128 or len(rest) <= rest[0] or rest[1] != 0:
            raise ValueError("invalid size or locals")
        result[name], rest = rest[2:1 + rest[0]], rest[1 + rest[0]:]
    if rest:
        raise ValueError("trailing code")
    return result


def extracted(source):
    script = subprocess.check_output([sys.executable, HERE.parent / 'bundle.py', source])
    if script != (HERE.parent / 'pilot.js').read_bytes():
        raise ValueError("unreviewed pilot or source change")
    # Use the native extractor's exact output from the compared bundle.
    terms = json.loads(script.splitlines()[2].removeprefix(b'const leaves = ')[:-1])
    if set(terms) != set(NAMES):
        raise ValueError("unexpected leaf set")
    for term in terms.values():
        if not re.fullmatch(r'(?:first|second|plus|minus|times|choose|[ ()])+', term):
            raise ValueError("unsupported expression token")
    return terms


def antt(image, source, checker):
    terms = extracted(source)
    sys.path.insert(0, str(source))
    native = runpy.run_path(str(source / 'validate-leaves.py'))
    proof = (HERE / 'Wasm.antt').read_text()
    for name, code in bodies(image).items():
        proof += f"""
pub check_{name} : (a b : ℕ) →
  run a b [ {", ".join(map(str, code))} ] (stack []) ≡ done (value a b {terms[name]})
unfolding run step finish pick binary value
check_{name} a b = refl
"""
    native['check_module'](checker, proof, 7 + len(NAMES))


def audit(checker, path, *theorems):
    result = subprocess.run([checker, '-j1', '-DwarningAsError=true', path], timeout=90,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    lines = result.stdout.strip().splitlines()
    if result.returncode or len(lines) != len(theorems):
        raise ValueError("Lean proof or axiom audit failed: " + result.stdout[:1500])
    for theorem, line in zip(theorems, lines):
        match = re.fullmatch(rf"'{re.escape(theorem)}' depends on axioms: \[(.+)\]", line)
        if not match or set(match[1].split(", ")) - {"propext", "Classical.choice", "Quot.sound"}:
            raise ValueError("unexpected Lean dependencies: " + line)


def audit_branches(checker, path=HERE / 'Branches.lean'):
    audit(checker, path, 'Branches.target', 'Branches.direct_step', 'Branches.conditional',
          'Branches.resume', 'Branches.immediate', 'Compare.refinement', 'Compare.branch')


def boundary_model():
    # Build one translation unit so the model imports the exact definitions
    # already audited above without needing a writable Lean package cache.
    parts = ['import Std']
    for name in ('Package', 'Branches', 'Trace', 'Flags'):
        parts.extend(line for line in (HERE / (name + '.lean')).read_text().splitlines()
                     if line != 'import Std' and not line.startswith('#print axioms '))
    parts.append((HERE / 'Boundary.lean').read_text())
    parts.extend(line for line in (HERE / 'Scheduler.lean').read_text().splitlines()
                 if line != 'import Std')
    parts.append((HERE / 'Dispatch.lean').read_text())
    parts.append((HERE / 'Session.lean').read_text())
    parts.append((HERE / 'Replay.lean').read_text())
    parts.append((HERE / 'Selection.lean').read_text())
    parts.append((HERE / 'Memory.lean').read_text())
    parts.append((HERE / 'VectorIO.lean').read_text())
    parts.append((HERE / 'Multiply.lean').read_text())
    parts.append((HERE / 'VersionBlock.lean').read_text())
    parts.append((HERE / 'Calls.lean').read_text())
    parts.append((HERE / 'Registers.lean').read_text())
    parts.append((HERE / 'Stack.lean').read_text())
    parts.append((HERE / 'Segments.lean').read_text())
    parts.append((HERE / 'Elf.lean').read_text())
    parts.append((HERE / 'Relocation.lean').read_text())
    parts.append((HERE / 'ObjectFile.lean').read_text())
    parts.append((HERE / 'TraceExit.lean').read_text())
    parts.extend(line for line in (HERE / 'Conditions.lean').read_text().splitlines()
                 if line != 'import Std' and not line.startswith('#print axioms '))
    parts.append((HERE / 'ContextExit.lean').read_text())
    parts.append((HERE / 'BranchBytes.lean').read_text())
    parts.append((HERE / 'TraceModule.lean').read_text())
    parts.append((HERE / 'RegisterLoop.lean').read_text())
    parts.append((HERE / 'FlagWrite.lean').read_text())
    parts.append((HERE / 'MixedTrace.lean').read_text())
    parts.append((HERE / 'LinkedTrace.lean').read_text())
    parts.append((HERE / 'LoadedCalls.lean').read_text())
    parts.append((HERE / 'MemoryGuard.lean').read_text())
    parts.append((HERE / 'Address.lean').read_text())
    parts.append((HERE / 'Transfer.lean').read_text())
    parts.append((HERE / 'Arguments.lean').read_text())
    parts.append((HERE / 'Restart.lean').read_text())
    parts.append((HERE / 'Prefix.lean').read_text())
    parts.append((HERE / 'Recording.lean').read_text())
    parts.append((HERE / 'Cache.lean').read_text())
    parts.append((HERE / 'MemoryLoop.lean').read_text())
    parts.append((HERE / 'ContextFrame.lean').read_text())
    parts.append((HERE / 'LoopReturn.lean').read_text())
    parts.append((HERE / 'LoopChunks.lean').read_text())
    parts.append((HERE / 'BodySymbol.lean').read_text())
    parts.append((HERE / 'BodyFile.lean').read_text())
    parts.append((HERE / 'ObjectIndex.lean').read_text())
    parts.append((HERE / 'Helper.lean').read_text())
    return '\n'.join(parts)


def audit_boundary(checker):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'Boundary.lean'
        path.write_text(boundary_model())
        audit(checker, path, 'Boundary.literal', 'Boundary.entry', 'Boundary.output',
              'Frame.arithmetic', 'Frame.sequence', 'Frame.writeback', 'Linked.block',
              'Countdown.iterations', 'Countdown.observable', 'Checkpoint.restore', 'Checkpoint.edits', 'Streams.delivery',
              'Scheduler.fifo', 'Scheduler.move', 'Scheduler.reachable', 'Scheduler.handoff',
              'Scheduler.shared', 'Scheduler.preemption', 'Scheduler.narrow',
              'Monitor.singleUse', 'Monitor.linear', 'Dispatch.turn',
              'Session.restart', 'Session.builds', 'Session.equal', 'Session.direct', 'Session.exactSession',
              'Replay.complete', 'Replay.minimal', 'Replay.canonical', 'Replay.interfaces', 'Replay.loadedImage',
              'Replay.unique', 'Replay.deterministic', 'Replay.instructions',
              'Selection.larger', 'Selection.projection', 'Selection.loaded',
              'Access.signed', 'Access.narrow', 'Access.overlap', 'Access.code',
              'Access.writeback', 'Access.retry', 'Access.gather', 'Access.transfer',
              'VectorIO.ordered', 'VectorIO.accounting', 'VectorIO.stream', 'VectorIO.afterError',
              'VectorIO.descriptor', 'VectorIO.exactBytes',
              'Multiply.exactHigh', 'Multiply.bounds', 'Multiply.refinement', 'Multiply.invoice',
              'VersionBlock.invert', 'VersionBlock.canonicalLength', 'VersionBlock.one',
              'VersionBlock.rows', 'VersionBlock.groupBytes', 'VersionBlock.block',
              'VersionBlock.linkedBytes',
              'Calls.subtract', 'Calls.multiply', 'Calls.select', 'Calls.value', 'Calls.loaded', 'Calls.retry',
              'Registers.safe', 'Registers.one', 'Registers.sequence', 'Registers.writeback',
              'Registers.fields', 'Registers.decoded', 'Registers.remainder', 'Registers.quotient',
              'RegisterStack.typed', 'RegisterStack.push',
              'RegisterStack.body', 'RegisterStack.sound',
              'Segments.gap', 'Segments.extent', 'Segments.mapped', 'Segments.translated',
              'Segments.productStep',
              'Elf.field', 'Elf.entry', 'Elf.prefixRows', 'Elf.directoryRead',
              'Elf.rescan', 'Elf.parts', 'Elf.readback', 'Elf.range',
              'Elf.readyPrefix', 'Elf.word', 'Elf.startup', 'Elf.above', 'Elf.room', 'Elf.growth',
              'Relocation.encode', 'Relocation.literal', 'Relocation.directCall',
              'Relocation.checked', 'ObjectFile.coverage', 'ObjectFile.extent',
              'ObjectFile.sized', 'ObjectFile.exactBody', 'ObjectFile.resolved', 'ObjectFile.loadedCall',
              'ObjectFile.operands', 'ObjectFile.productRun',
              'ObjectFile.append', 'ObjectFile.mixed',
              'TraceExit.complete', 'TraceExit.sound', 'TraceExit.accounting', 'TraceExit.checked',
              'TraceExit.chunks', 'TraceExit.dispatch', 'TraceExit.side',
              'TraceExit.retryPC', 'TraceExit.branchPC',
              'ContextExit.flags', 'ContextExit.compare', 'ContextExit.indirect', 'ContextExit.memory',
              'ContextExit.run', 'ContextExit.last', 'ContextExit.transfer',
              'ContextExit.position', 'ContextExit.required',
              'BranchBytes.predicate', 'BranchBytes.readback', 'BranchBytes.suffixRun',
              'BranchBytes.sound', 'BranchBytes.transfer', 'BranchBytes.covered', 'BranchBytes.link',
              'BranchBytes.guardAndLap', 'TraceModule.exactFrame', 'TraceModule.segments',
              'TraceModule.canonical', 'TraceModule.layout', 'TraceModule.located', 'TraceModule.branch',
              'RegisterLoop.arrayRun', 'RegisterLoop.resumed', 'RegisterLoop.loaded', 'RegisterLoop.target', 'RegisterLoop.execution',
              'RegisterLoop.spill', 'RegisterLoop.literal', 'RegisterLoop.accepted',
              'FlagWrite.immediateRead', 'FlagWrite.flags', 'FlagWrite.fits', 'FlagWrite.one',
              'FlagWrite.expressionRun', 'FlagWrite.save', 'FlagWrite.flagRun', 'FlagWrite.arithmetic',
              'MixedTrace.plainJump', 'MixedTrace.context', 'MixedTrace.oneTurn',
              'MixedTrace.replaceFuel', 'MixedTrace.simulate', 'MixedTrace.fetched',
              'MixedTrace.writeback', 'MixedTrace.accepted', 'MixedTrace.loaded',
              'MixedTrace.handoff', 'MixedTrace.accounting', 'MixedTrace.dispatch', 'MixedTrace.unique',
              'LinkedTrace.permitted_iff', 'LinkedTrace.bytes', 'LinkedTrace.installed',
              'LoadedCalls.checked', 'LoadedCalls.calls',
              'MemoryGuard.decision', 'MemoryGuard.proceed', 'MemoryGuard.handoff',
              'MemoryGuard.interpreter', 'Address.displacement', 'Address.address',
              'Address.updated', 'Address.execute', 'Address.storeValue', 'Address.resume',
              'Address.stable', 'Address.history', 'Address.reuse',
              'Transfer.written', 'Transfer.readBound', 'Transfer.equivalent',
              'Transfer.readAfter', 'Transfer.complete', 'Transfer.preserved',
              'Transfer.retained', 'Transfer.sequence',
              'Arguments.size', 'Arguments.read', 'Arguments.slots', 'Arguments.extent',
              'Arguments.scanStep', 'Arguments.lastSlot', 'Arguments.terminated',
              'Arguments.appendText', 'Arguments.startup', 'Arguments.aux', 'Arguments.placed',
              'Arguments.splitText', 'Arguments.skip', 'Arguments.argument',
              'Restart.before', 'Restart.page', 'Restart.readback', 'Restart.bytes',
              'Restart.context', 'Restart.budget', 'Restart.entry', 'Restart.reissue', 'Restart.history',
              'Restart.session', 'PrefixGuard.noInput', 'PrefixGuard.noClock', 'PrefixGuard.readOnly',
              'PrefixGuard.disabled', 'PrefixGuard.scan', 'PrefixGuard.first', 'PrefixGuard.independent', 'PrefixGuard.lookup',
              'Recording.exactRun', 'Recording.handoff', 'Recording.closed', 'Recording.dispatch',
              'Recording.accepted', 'Recording.turn',
              'TraceCache.words', 'TraceCache.bytes', 'TraceCache.current', 'TraceCache.stable',
              'TraceCache.checked', 'TraceCache.stale', 'TraceCache.dispatch', 'TraceCache.slice',
              'TraceCache.retained', 'TraceCache.revalidate', 'TraceCache.reload', 'TraceCache.turn',
              'MemoryLoop.layout', 'MemoryLoop.join', 'MemoryLoop.effects', 'MemoryLoop.simulate',
              'MemoryLoop.cover', 'MemoryLoop.loan', 'MemoryLoop.cached', 'MemoryLoop.retry',
              'MemoryLoop.charge', 'MemoryLoop.accounting', 'MemoryLoop.execution', 'MemoryLoop.verified',
              'ContextFrame.immediate', 'ContextFrame.address', 'ContextFrame.registers', 'ContextFrame.entered',
              'ContextFrame.prologue', 'ContextFrame.epilogue', 'ContextFrame.framing', 'ContextFrame.locals',
              'ContextFrame.untouched', 'ContextFrame.separate', 'ContextFrame.outside', 'ContextFrame.saved',
              'ContextFrame.reload', 'ContextFrame.preserved', 'ContextFrame.privateBytes', 'ContextFrame.complete',
              'LoopReturn.stopped', 'LoopReturn.residue', 'LoopReturn.order', 'LoopReturn.member',
              'LoopReturn.plain', 'LoopReturn.agree', 'LoopReturn.displacement', 'LoopReturn.reason',
              'LoopReturn.recorded', 'LoopReturn.acceptedExit', 'LoopReturn.signed', 'LoopReturn.checked',
              'LoopChunks.stable', 'LoopChunks.step', 'LoopChunks.total', 'LoopChunks.execute',
              'LoopChunks.readSame', 'LoopChunks.getSame', 'LoopChunks.changeSame', 'LoopChunks.effectSame',
              'LoopChunks.pairStep', 'LoopChunks.pairRun', 'LoopChunks.pairCold', 'LoopChunks.cut',
              'LoopChunks.reloadGuest', 'LoopChunks.spillGuest', 'LoopChunks.grant', 'LoopChunks.splitRun',
              'LoopChunks.refinement',
              'BodySymbol.header', 'BodySymbol.exactDefinition', 'BodySymbol.identity', 'BodySymbol.captured',
              'BodySymbol.targetUnique', 'BodySymbol.linked', 'BodySymbol.product',
              'BodyFile.summaryBytes', 'BodyFile.sourceBytes', 'BodyFile.rowBytes', 'BodyFile.coverage',
              'BodyFile.directory', 'BodyFile.framed', 'BodyFile.isolated', 'BodyFile.selected',
              'BodyFile.envelope', 'BodyFile.located', 'BodyFile.product',
              'ObjectIndex.span', 'ObjectIndex.regionsExact', 'ObjectIndex.columns', 'ObjectIndex.partition',
              'ObjectIndex.suffix', 'ObjectIndex.complete', 'ObjectIndex.member', 'ObjectIndex.inside',
              'ObjectIndex.located', 'ObjectIndex.product',
              'Helper.exactPath', 'Helper.returns', 'Helper.contract', 'Helper.definedAt',
              'Helper.inPath', 'Helper.fromElf', 'Helper.replay', 'Helper.frame',
              'Helper.fastOnly', 'Helper.probeExit')


def lean(image, checker, source):
    terms = extracted(source)
    pairs = ', '.join(f'("{name}", "{terms[name]}")' for name in NAMES)
    link = f"""
example : Pilot.names.zip (Pilot.terms.map Pilot.render) = [{pairs}] := by decide +kernel
"""
    model = (HERE / 'Wasm.lean').read_text()
    marker = 'def image : Bytes := '
    if model.count(marker) != 1:
        raise ValueError("missing unique image declaration")
    original = model.split(marker)[1].splitlines()[0]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'Proof.lean'
        path.write_text(model.replace(marker + original, marker + str(list(image))) + link)
        audit(checker, path, 'Pilot.contracts', 'Pilot.distinguish', 'Pilot.one_insufficient')
        if image != bytes(json.loads(original)):
            raise ValueError("different reference image")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('--source', type=Path, default=HERE.parents[1] / 'linux-arm64')
    parser.add_argument('--lean')
    parser.add_argument('--antt', type=Path)
    args = parser.parse_args()
    if not (args.lean or args.antt):
        parser.error("select --lean, --antt or both")
    data = args.image.read_bytes()
    if args.lean:
        audit(args.lean, HERE / 'Package.lean', 'Package.loaded')
        audit(args.lean, HERE / 'Trace.lean', 'Trace.accounting')
        audit(args.lean, HERE / 'Flags.lean', 'Flags.refinement')
        audit(args.lean, HERE / 'Conditions.lean', 'Conditions.predicate')
        audit_branches(args.lean)
        audit_boundary(args.lean)
        lean(data, args.lean, args.source.resolve())
    if args.antt:
        antt(data, args.source.resolve(), args.antt.resolve())
    checks = [name for name, enabled in [('Lean', args.lean), ('AnTT', args.antt)] if enabled]
    print(' + '.join(checks), 'accepted', sha256(data).hexdigest())
