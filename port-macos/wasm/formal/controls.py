# SPDX-License-Identifier: Apache-2.0
"""Exercise proof rejection separately from the runtime identity guard."""
import argparse
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch

from check import audit_boundary, boundary_model, HERE, antt, audit_branches, bodies, extracted, lean


def check_boundary(checker):
    audit_boundary(checker)
    # Closed false conclusions. Require a kernel refusal at the added
    # declaration itself, never a timeout, earlier error or missing import.
    controls = {
        'unsigned address': 'Boundary.readAddress [128,128,128,64] = some (134217728, [])',
        'wrong ADD opcode': 'Frame.emit 0x91000421 = [32,2,66,1,125,33,2]',
        'backward entry': 'Branches.sx 0x17ffffcd 26 * 4 = 268435252',
        'zero output budget': 'Countdown.finish ⟨[],[]⟩ 0 1 = some (⟨[1],[]⟩,1)',
        'crossed stream': 'Streams.replay 1 ⟨[],[]⟩ [⟨true,[42]⟩] = some ⟨[42],[]⟩',
        'wrong wake order': '(Scheduler.wake (fun _ => true) 1 [7,3]).1 = [3]',
        'oversized quantum': 'Scheduler.quantum 2 90000 = 90000',
        'stale reservation': '(Monitor.attempt none (4096,3)).2 = 0',
        'changed bytes': ('Session.same ⟨"a",false,[("a",[0,1])]⟩ '
                          '⟨"a",false,[("a",[0,2])]⟩ = true'),
        'changed path': ('Session.same ⟨"a",false,[("a",[0])]⟩ '
                         '⟨"a",false,[("b",[0])]⟩ = true'),
        'changed mode': 'Session.same ⟨"a",true,[]⟩ ⟨"a",false,[]⟩ = true',
        'aliased cache key': ('Session.run (fun _ : Nat => 0) (fun _ => true) '
                              '(fun x => x) none [5,8] = [5,8]'),
        'overlong length': 'Replay.size 4 [129,0,42] = some (1,[42])',
        'truncated length': 'Replay.size 4 [129] = some (1,[])',
        'signed maximum': ('Selection.evaluate 0 0xffffffffffffffff '
                           '⟨0,0,fun _ => 0,false,false⟩ = some 0'),
        'wrong exit byte': 'Countdown.finish ⟨[],[]⟩ 1 257 = some (⟨[1],[]⟩,257)',
        'unsigned byte': 'Access.execute 128 (Access.emit 0 2) = some 128',
        'wide W': 'Access.execute 65535 (Access.emit 1 3) = some 0xffffffffffffffff',
        'crossing store': 'Access.store (fun _ => 0) 4095 2 65535 4096 = 0',
        'early writeback': '(Access.attempt 0 8 3 128 4).2 = 8',
        'lost address bits': 'Access.guardOK 0x100400000 128 4',
        'duplicated slice': 'Access.bytes 256 = [0,1,1,0,0,0,0,0]',
        'lost progress': 'VectorIO.run false 0 [⟨[1,2],2⟩,⟨[3],-14⟩] = -14',
        'extra stream read': 'VectorIO.run true 0 [⟨[1],1⟩,⟨[2],1⟩] = 2',
        'skip short read': 'VectorIO.delivered false [⟨[1,2],1⟩,⟨[3],1⟩] = [1,3]',
        'empty dereference': 'VectorIO.run false 0 [⟨[],-14⟩,⟨[2],1⟩] = -14',
        'lost product carry': 'Multiply.wasm 0xffffffffffffffff 0xffffffffffffffff = 0xfffffffffffffffd',
        'nonminimal count': 'VersionBlock.readLength [255,254,0,0,0] = some (254,[])',
        'wrong endian': 'VersionBlock.word 2 [1,2] = some (258,[])',
        'trailing version': 'VersionBlock.parse [0,0,1] = some ([],[])',
        'truncated version': 'VersionBlock.parseOne [0,1,2,3] = some (([],197121),[])',
        'wrong destination': 'Multiply.execute 1 1 [32,1,33,17] [] 0 = some 1',
        'missing frame push': ('(Calls.step 0xf81f8085 (Calls.start 512000 3 2 99 0 (fun _ => 0))).map '
                               '(fun s => s.mem (Calls.stack - 8)) = some 0'),
        'wrong probe branch': ('(Calls.run [(512000,0x540000ca)] (Calls.start 512000 0 0 0 0 (fun _ => 0))).map '
                               'Calls.State.pc = some (Calls.base + 512004)'),
        'missing nested slot': '160#64 ∉ Calls.scratch',
        'unprotected signed overflow': 'Registers.binary 127 0x8000000000000000 (-1) = some 0x8000000000000000',
        'unprotected divide by zero': 'Registers.binary 128 1 0 = some 0',
        'wrong signed quotient': 'Registers.arm .sdiv (-7) 2 0 = -4',
        'wrong remainder': '(Registers.fast.foldl Registers.step (fun k => if k = 0 then 17 else 5)) 16 = 3',
        'reversed division': 'RegisterStack.check [0x9ac10802] [32,2,80,4,126,66,0,5,32,2,32,1,128,11,33,3] = true',
        'ignored invalid instruction': 'RegisterStack.check [0x9ac11002] [] = true',
        'appended stack result': 'RegisterStack.check [0x8b010002] [32,1,32,2,124,33,3,66,0] = true',
        'overlapping BSS': 'Segments.scan [1,0,2] 0 0 [⟨0,0,1,3,false⟩,⟨2,2,1,1,true⟩] = some 3',
        'nonzero gap': 'Segments.scan [1,9,2] 0 0 [⟨0,0,1,2,false⟩,⟨2,2,1,1,true⟩] = some 3',
        'wrong load bias': 'Segments.scan [1] 0 0 [⟨0,1,1,1,true⟩] = some 1',
        'add for product': 'RegisterStack.check [0x9b117c00] [66,0,32,1,32,18,124,124,33,1] = true',
        'swapped ELF word': 'Elf.little [1,2,3,4] 0 4 = 0x01020304',
        'nonload as load': '(Elf.row [2,0,0,0] 0).isSome = true',
        'read-only as executable': '(Elf.row [1,0,0,0,4] 0).map Segments.Load.executable = some true',
        'new page inherits bytes': 'Elf.grown (fun _ => 7) [⟨0,0,1,134217728,false⟩] 134217728 = some 7',
        'beyond grown memory': 'Elf.grown (fun _ => 0) [] 134217728 = some 0',
        'wrong callee ID': ('Relocation.accepts 512240 192672 3 4 Relocation.original '
                            '(Relocation.relaxed 512240 192672) = true'),
        'wrong call displacement': ('Relocation.accepts 512240 192672 3 3 Relocation.original '
                                    '(Relocation.relaxed 512240 192676) = true'),
        'out of range direct call': ('Relocation.accepts 0 134217736 3 3 Relocation.original '
                                     '(Relocation.relaxed 0 134217736) = true'),
        'unaligned call': ('Relocation.accepts 0 10 3 3 Relocation.original '
                           '(Relocation.relaxed 0 10) = true'),
        'unindexed suffix': 'ObjectFile.blocks List.length [] [9] = some []',
        'short block': 'ObjectFile.blocks List.length [(8,0)] [0,0,0,0,0,0,0,0] ≠ none',
        'mismatched block sum': 'ObjectFile.blocks List.length [(9,1)] [4,2,0,0,0,0,0,0,0] ≠ none',
        'wrong checksum column': 'ObjectFile.blocks List.length [(9,2)] [4,2,0,0,0,0,0,0,0] ≠ none',
        'truncated code': ('ObjectFile.functionBody [0,1,0,0,0,0,0,0,0,0,0,0,0,0,0,2,0,0,0,7] '
                           '≠ none'),
        'wrong splice': 'Calls.product[33]? = some (192756,0x9b117c00)',
        'wrong continuation': '(Calls.product.drop 34).head? = some (192752,0x9b117c00)',
        'wrong restored x0': ('(ObjectFile.resume (Calls.start 512160 2 3 0 0 (fun _ => 0)) '
                              '(fun i => if i = 1 then 6 else 0)).regs 0 = 5'),
        'overgrant': 'TraceExit.check (TraceExit.path [(4194304,0x14000000)]) 1025 0 4194304 = true',
        'charged retry': ('TraceExit.check (TraceExit.path [(4194304,0xd61f0000),'
                          '(4194308,0x17ffffff)]) 2 1 4194304 = true'),
        'no entry fuel': ('TraceExit.check (TraceExit.path [(4194304,0xb5000040),'
                          '(4194308,0x17ffffff)]) 1 0 4194312 = true'),
        'unpaid last branch': 'TraceExit.check (TraceExit.path [(4194304,0x35000000)]) 1 1 4194308 = true',
        'lost PC high bits': ('TraceExit.check (TraceExit.path [(4194304,0xd61f0000)]) '
                              '1 1 0x100400000 = true'),
        'inverted final branch': ('ContextExit.verify ⟨fun _ => 0,0,128⟩ 4194304 4194308 '
                                  '[(4194304,0xb5000000)] 1 0 4194304 = true'),
        'wrong zero flag': ('ContextExit.verify ⟨fun _ => 0,4,128⟩ 4194304 4194308 '
                            '[(4194304,0x54000000)] 1 0 4194308 = true'),
        'wide zero compare': 'ContextExit.taken ⟨fun _ => 0x100000000,0,128⟩ 0x35000000 = true',
        'read register 31': 'ContextExit.taken ⟨fun _ => 1,0,128⟩ 0xb500001f = true',
        'indirect still matches': ('ContextExit.retry ⟨fun _ => 4194304,0,128⟩ 4194304 4194308 '
                                   '0xd61f0000 4194304 = true'),
        'safe load retry': ('ContextExit.retry ⟨fun _ => 0x500000,0,128⟩ 4194304 4194308 '
                            '0xf9400001 4194304 = true'),
        'store crosses code': ('ContextExit.retry ⟨fun _ => 0x47ffff,0,128⟩ 0x480000 0x480008 '
                               '0xf9000001 0x480004 = false'),
        'inverted internal condition': ('BranchBytes.check 0x480000 0x480004 0xb5000040 0 '
                                        '(BranchBytes.code 0x480000 0x480004 0xb4000040 0) = true'),
        'wrong prefix charge': ('BranchBytes.check 0x480000 0x480004 0xb5000040 0 '
                                '(BranchBytes.code 0x480000 0x480004 0xb5000040 1) = true'),
        'incorrect branch orientation': ('BranchBytes.check 0x480000 0x480008 0x54000040 0 '
                                         '(BranchBytes.code 0x480000 0x480004 0x54000040 0) = true'),
        'missing link write': 'BranchBytes.direct 0x480000 0x480000 0x94000000 [] = true',
        'entry shortage': 'BranchBytes.readGuard 63 (BranchBytes.guardBytes 64) = some false',
        'overlong section size': 'TraceModule.unframe [129,0,11] = some [11]',
        'short body size': 'TraceModule.unframe [1,11,11] = some [11]',
        'truncated function': 'TraceModule.unframe [2,11] = some [11]',
        'wrong code count': ('TraceModule.moduleBody (TraceModule.header ++ '
                             'TraceModule.frame [2,3,1,37,126]) = some []'),
        'changed local count': ('TraceModule.moduleBody (TraceModule.header ++ '
                                'TraceModule.frame [1,3,1,36,126]) = some []'),
        'inserted byte': 'TraceModule.validate (TraceModule.envelope [1,2,3]) [1] [[]] [3] = true',
        'swapped clauses': 'TraceModule.validate (TraceModule.envelope [1,2]) [] [[2],[1]] [] = true',
        'saved X31 consumed': 'RegisterLoop.resume (fun _ => 37) 248 = 37',
        'cleared saved X30': 'RegisterLoop.resume (fun _ => 37) 240 = 0',
        'trace publishes suspension fuel': 'Frame.commit (fun _ => 37) (fun _ => 0) 784 = 0',
        'missing backedge': 'RegisterLoop.back 0x400000 1 0x14000000 = true',
        'unexpected link': 'RegisterLoop.back 0x400000 1 0x97ffffff = true',
        'oversize register loop': 'RegisterLoop.back 0x400000 512 0x17fffe00 = true',
        'unaligned register loop': 'RegisterLoop.back 0x400001 1 0x17ffffff = true',
        'helper accepts absent record': 'Helper.inspect .mul [] 0 ≠ none',
        'helper fails open': 'Helper.invoke .sub [] 0 7 2 = some 5',
        'wrong helper address': 'Helper.address .mul = Helper.address .sub',
        'incomplete helper path': '(Helper.pathFor .mul).length = 22',
        'subtraction wraps the wrong way': 'Helper.result .sub 0 1 = 1',
        'high product retained': 'Helper.result .mul 0x8000000000000000 2 ≠ 0',
        'multiply decodes as subtract': '(Helper.pathFor .mul)[15]? = some (192752,0xeb110000)',
        'truncated object length': 'ObjectIndex.back (List.replicate 11 0) ≠ none',
        'object length underflow': 'ObjectIndex.back (1 :: List.replicate 11 0) ≠ none',
        'unpaired checksum column': 'ObjectIndex.pairs 1 (List.replicate 8 0) [] ≠ none',
        'zero checksum accepted': 'ObjectIndex.valid (List.replicate 8 0) = true',
        'empty object group': 'ObjectIndex.group (List.replicate 9 0) ≠ none',
        'trailing group bytes': 'ObjectIndex.members 0 [0] ≠ none',
        'fixup extends past code': 'ObjectIndex.fixup 3 [0,0,0,0,0,3,1] ≠ none',
        'unknown relocation field': 'ObjectIndex.fixup 8 [0,0,0,0,14,3,1] ≠ none',
        'bad MIR hint': 'BodyFile.summary [0,2,0,0,0,0,0,0,0,0,0,0] ≠ none',
        'truncated reference packet': 'BodyFile.summary [1,1,0,0,0,0,0,0,1,0,0,0] ≠ none',
        'missing full crate footer': 'BodyFile.footer [] = true',
        'directory included in full crate': 'BodyFile.footer (List.replicate 20 0 ++ [1] ++ List.replicate 11 0) = true',
        'duplicate name selected': 'BodyFile.unique [⟨1,[65],none,none⟩,⟨2,[65],none,none⟩] 1 [65] ≠ none',
        'duplicate ID selected': 'BodyFile.unique [⟨1,[65],none,none⟩,⟨1,[66],none,none⟩] 1 [65] ≠ none',
        'missing source admitted': 'BodySymbol.parse [0,0,0,0,0,0,0,0,0,0,0] ≠ none',
        'reserved header tag admitted': 'BodySymbol.signature [2] ≠ none',
        'truncated source admitted': 'BodySymbol.parse [0,0,0,0,0,0,0,0,0,0,1,1,0,0,0] ≠ none',
        'call ID truncated': 'BodySymbol.binary 0 = BodySymbol.binary (2^63)',
        'wrong second operand': '(BodySymbol.binary 0)[55]? = some 0',
        'returned input instead of result': '(BodySymbol.binary 0)[58]? = some 1',
        'zero grant moved PC': '(LoopChunks.model 0x480000 [] 2048 (fun _ => 0) 0).dest = 0x480004',
        'free direct backedges': '(LoopChunks.model 0x480000 [] 2048 (fun _ => 0) 3).left = 3',
        'spilled X30 omitted': '(LoopChunks.guest (fun p => if p = 0x2000f0 then 17 else 0)).1 30 = 0',
        'X31 leaked into next call': '(LoopChunks.guest (fun _ => 255)).1 31 ≠ 0',
        'retry charged first lap': '(MemoryLoop.cold 2048 0x480000 0x480008 1 2 5 (fun _ => 0,fun _ => 0)).left = 3',
        'retry lost trailing fuel': '(MemoryLoop.cold 2048 0x480000 0x480008 1 2 5 (fun _ => 0,fun _ => 0)).left = 4',
        'retry on reachable load': 'ContextExit.retry (LoopReturn.view (fun p => if p = 0x20000a then 80 else 0) 2048) 0x480000 0x480008 0xf9400020 0 = true',
        'retry after address truncation': 'ContextExit.retry (LoopReturn.view (fun p => if p = 0x20000a then 80 else if p = 0x20000c then 1 else 0) 2048) 0x480000 0x480008 0xf9400020 0 = false',
        'negative offset missed code': 'ContextExit.retry (LoopReturn.view (fun p => if p = 0x20000a then 72 else 0) 2048) 0x480000 0x480008 0xf81ff020 0 = false',
        'return omitted backedge': '(LoopReturn.rows (fun _ => 0) 0x480000 []).length = 0',
        'oversize loan accepted': 'ContextExit.verify (LoopReturn.view (fun _ => 0) 2048) 0x480000 0x480008 [(0x480000,0xf9400020),(0x480004,0x17ffffff)] 2049 2049 0x480000 = true',
        'unspent partial lap charged': 'ContextExit.verify (LoopReturn.view (fun _ => 0) 2048) 0x480000 0x480008 [(0x480000,0xf9400020),(0x480004,0x17ffffff)] 1 0 0x480004 = true',
        'X30 overlaps X31': 'ContextFrame.slot 30 = 0x2000f8',
        'wrong byte order': 'ContextFrame.word (fun p => if p = 0x200007 then 1 else 0) 0 = 1',
        'register alias': 'ContextFrame.assign (fun _ => 0) 1 17 2 = 17',
        'X31 read as flags': 'ContextFrame.bank (fun _ => 5) 31 = 5',
        'spill overwrites vector': 'Transfer.write (fun _ => 7) (ContextFrame.slot 30) 0 8 0x200100 = 0',
        'PC aliases saved fuel': 'Transfer.write (fun _ => 9) 0x200308 0 8 0x200310 = 0',
        'missing loop envelope': 'MemoryLoop.check 0x480000 (fun p => if p = 0x480003 then 20 else 0) [] [] = true',
        'backedge omitted from range': 'MemoryLoop.limit 0x480000 [] = 0x480000',
        'short loop consumed fuel': '(MemoryLoop.cold 128 0x480000 0x480008 1 0 1 (fun _ => 0,fun _ => 0)).left = 0',
        'retry charged store': '(MemoryLoop.cold 128 0x480000 0x480008 1 1 2 (fun _ => 0,fun _ => 0)).left = 1',
        'retry skipped instruction': '(MemoryLoop.cold 128 0x480000 0x480008 1 1 2 (fun _ => 0,fun _ => 0)).dest = 0x480004',
        'backedge free': '(MemoryLoop.cold 128 0x480000 0x480004 0 1 1 (fun _ => 0,fun _ => 0)).left = 1',
        'changed first byte reused': 'TraceCache.matchesImage [(4,0)] (fun p => if p = 4 then 1 else 0) = true',
        'changed high byte reused': 'TraceCache.matchesImage [(4,0)] (fun p => if p = 7 then 1 else 0) = true',
        'changed later site reused': 'TraceCache.matchesImage [(4,0),(32,0)] (fun p => if p = 33 then 1 else 0) = true',
        'hole invalidates trace': 'TraceCache.matchesImage [(4,0),(32,0)] (fun p => if p = 8 then 1 else 0) = false',
        'swapped word reused': 'TraceCache.matchesImage [(4,256)] (fun p => if p = 4 then 1 else 0) = true',
        'stale backwards branch': 'TraceCache.matchesImage [(32,0),(4,0)] (fun p => if p = 6 then 1 else 0) = true',
        'zero length loop': 'Recording.stop 0x480000 0 0x480000 = 3',
        'cap before return': 'Recording.stop 0x480000 512 0x480000 = 1',
        'unbounded recording': 'Recording.stop 0x480000 512 0x480004 = 0',
        'high address alias': 'Recording.stop 0x480000 2 0x100480000 = 5',
        'two laps recorded': 'Recording.validTape 4 4 [4,8,4,8] = true',
        'wrong resume accepted': 'Recording.validTape 4 8 [4,8] = true',
        'save after clock': 'PrefixGuard.allows 228 3 0 = true',
        'save after positional stdin': 'PrefixGuard.allows 17 0 0 = true',
        'save after truncation': 'PrefixGuard.allows 257 3 512 = true',
        'save after unknown syscall': 'PrefixGuard.allows 4096 3 0 = true',
        'skip dirty source lookup': 'PrefixGuard.stable ⟨262,0,0,true,false⟩ = true',
        'save live handles': 'PrefixGuard.pending ⟨332,0,0,true,false⟩ = true',
        'checkpoint on write': 'Restart.eligible 1 = true',
        'runtime page overwritten': 'Restart.restored [] (fun _ => 19) 0x1fffff = 0',
        'wrong context byte': 'Restart.byte [123] 0x200000 = 17',
        'renewed budget': '(Restart.enter ⟨fun _ => 5,fun _ => 0,fun _ => 0,0,4194704,11⟩ 27).fuel = 27',
        'live x31': '(Restart.enter ⟨fun _ => 5,fun _ => 0,fun _ => 0,0,4194704,11⟩ 27).x 31 = 5',
        'stale link': '(Restart.advance ⟨fun _ => 5,fun _ => 0,fun _ => 0,0,4194704,11⟩ 0).x 30 = 5',
        'missing argv terminator': '(Arguments.scan 1 8 0 (Arguments.word 42)).isSome = true',
        'truncated argv sentinel': '(Arguments.scan 1 8 0 [0,0,0,0,0,0,0]).isSome = true',
        'minimum argument pointer': ('Arguments.scan 3 8 0 (Arguments.word 72 ++ Arguments.word 96 ++ '
                                     'Arguments.word 0) = some (72,32,[])'),
        'environment starts at sentinel': 'Arguments.scan 1 16 0 (Arguments.word 0) = some (0,16,[])',
        'empty argument skipped': 'Arguments.strings [[],[65]] = [65,0]',
        'wrong guest page size': 'Elf.little Arguments.env 16 8 = 16384',
        'store offset one': '(Transfer.decode [32,1,55,0,1]).isSome = true',
        'missing W zero extension': '(Transfer.decode [44,0,0,33,1]).isSome = true',
        'load modifies fuel': '(Transfer.decode [41,0,0,33,0]).isSome = true',
        'load modifies flag local': '(Transfer.decode [41,0,0,33,32]).isSome = true',
        'dropped load writes X0': 'Transfer.decode [41,0,0,26] = some (1,3,0)',
        'store zero reads X0': 'Transfer.decode [66,0,60,0,0] = some (0,0,0)',
        'little endian reversed': 'Transfer.read (Transfer.write (fun _ => 0) 3 0x1234 2) 3 2 = 0x3412',
        'narrow store retains high bits': 'Transfer.read (Transfer.write (fun _ => 0) 1 0x1234 1) 1 1 = 0x1234',
        'store clobbers neighbor': 'Transfer.write (fun _ => 17) 5 0 8 13 = 0',
        'unsigned half sign extends': 'Transfer.decode [51,0,0,33,2] = some (2,1,1)',
        'unsigned imm9': 'Address.delta 0xf81ff021 = 511',
        'unscaled imm12': 'Address.delta 0xf9000421 = 1',
        'register offset as immediate': 'Address.valid 0xf8200021 = true',
        'writeback to zero register': 'Address.valid 0xf80087e1 = true',
        'post-index uses new base': '(Address.guest (fun _ => 32) 0xf8008421).1 = 40',
        'pre-index uses old base': '(Address.guest (fun _ => 32) 0xf8008c21).1 = 32',
        'alias store uses old base': ('Address.get (Address.next (fun _ => 32) 0xf8008421) 1 = 32'),
        'missing address wrap': '(Address.after [32,36]).isSome = true',
        'truncated wide address': ('MemoryGuard.evaluate 0x100400000 65536 '
                                   '(MemoryGuard.expected false 1 4194304 4194312 4194304 0) = none'),
        'store overlaps first byte': ('MemoryGuard.evaluate 0x47fff9 128 '
                                      '(MemoryGuard.expected true 8 0x480000 0x480010 0x480004 1) = none'),
        'store ends before code': ('MemoryGuard.evaluate 0x47fff8 128 '
                                   '(MemoryGuard.expected true 8 0x480000 0x480010 0x480004 1) ≠ none'),
        'retry charged current word': ('MemoryGuard.evaluate 0x3fffff 128 '
                                       '(MemoryGuard.expected false 4 0x480000 0x480010 0x480004 1) '
                                       '= some (0x480004,2)'),
        'last byte past memory': ('MemoryGuard.evaluate 0xfffffffd 65536 '
                                  '(MemoryGuard.expected false 4 0x480000 0x480010 0x480004 1) = none'),
        'last word at four GiB': ('MemoryGuard.evaluate 0xfffffffc 65536 '
                                  '(MemoryGuard.expected false 4 0x480000 0x480010 0x480004 1) ≠ none'),
        'omitted high zero byte': 'LoadedCalls.check [⟨0,0,4,4,true⟩] [(0,1)] [(0,[1,0,0])] = true',
        'changed call byte': ('LoadedCalls.check [⟨0,0,4,4,true⟩] [(0,0xd61f0200)] '
                              '[(0,[0,2,31,215])] = true'),
        'wrong call address': ('LoadedCalls.check [⟨0,0,8,8,true⟩] [(4,1)] '
                               '[(0,[1,0,0,0])] = true'),
        'skipped helper word': ('LoadedCalls.check [⟨0,0,8,8,true⟩] [(0,1),(4,2)] '
                                '[(0,[1,0,0,0])] = true'),
        'nonexecutable fetch': 'LinkedTrace.permitted [⟨0,0,8,8,false⟩] [0] = true',
        'zero fill fetch': 'LinkedTrace.permitted [⟨0,0,4,8,true⟩] [4] = true',
        'split word fetch': 'LinkedTrace.permitted [⟨0,0,3,3,true⟩,⟨3,3,5,5,true⟩] [0] = true',
        'unchecked middle fetch': 'LinkedTrace.permitted [⟨8,8,8,8,true⟩] [8,4,12] = true',
        'truncated guest fetch': 'MixedTrace.bounded [1,2,3] [0] = true',
        'misaligned guest fetch': 'MixedTrace.bounded [1,2,3,4,5] [1] = true',
        'arithmetic jump': 'MixedTrace.validSite ⟨0x400000,0x400008,0x8b010000⟩ 0 = true',
        'direct fallthrough': 'MixedTrace.validSite ⟨0x400000,0x400004,0x14000002⟩ 0 = true',
        'unexpected call': 'MixedTrace.validSite ⟨0x400000,0x400008,0x94000002⟩ 0 = true',
        'unrecorded successor': 'MixedTrace.validSite ⟨0x400000,0x40000c,0xb4000040⟩ 0 = true',
        'wrong W predicate': ('ContextExit.taken (MixedTrace.guest ((fun _ => 4294967296),0)) '
                              '0x35000040 = true'),
        'early exit writes suffix': ('(MixedTrace.evaluate [⟨0x400000,0x400004,0xb4000040⟩,'
                                     '⟨0x400004,0x400008,0x8b010021⟩] 0 '
                                     '((fun i => if i = 8 then 1 else 0),0)).1.1 8 = 2'),
        'stale Z after SUBS': ('(MixedTrace.evaluate [⟨0x400000,0x400004,0xf1000400⟩] 0 '
                               '((fun _ => 1),0)).1.2.val = 0'),
        'cleared C on equal CMP': '(FlagWrite.compiled .sub 1 1).2 = 4',
        'missing V on signed addition': '(FlagWrite.compiled .add 0x7fffffffffffffff 1).2 = 8',
        'preserved C on ANDS': '(FlagWrite.compiled .band 0 1).2 = 6',
        'ignored shifted immediate': '(FlagWrite.immediate 0xb17fffe0).val = 4095',
        'discarded compare flags': ('(MixedTrace.evaluate [⟨0x400000,0x400004,0xeb00001f⟩] 0 '
                                    '((fun _ => 17),1)).1.2.val = 1'),
        'wrong flag operand type': '(FlagWrite.evalFlags 0 0 0 [32,35,173] []).isSome = true',
        'fresh branch reads old flags': ('(MixedTrace.evaluate [⟨0x400000,0x400004,0xf1000400⟩,'
                                         '⟨0x400004,0x400000,0x54ffffe1⟩] 0 '
                                         '((fun _ => 1),0)).2 = none'),
        'wrong lap charge': 'BranchBytes.readLap 512 (BranchBytes.lapBytes 512) = some 1',
        'unmapped return': 'Calls.executable 0x1fffff',
    }
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'Wrong.lean'
        source = boundary_model() + '\n'
        lines = {}
        for label, statement in controls.items():
            lines[source.count('\n') + 1] = label
            source += f'example : {statement} := by decide +kernel\n'
        path.write_text(source)
        # Each negative control intentionally produces one diagnostic.
        # Leave room for unexpected errors so the audit can distinguish them.
        result = subprocess.run([checker, '-j1', '-DwarningAsError=true',
                                 f'-DmaxErrors={len(lines)+1}', path], timeout=90,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        errors = [line for line in result.stdout.splitlines() if ': error:' in line]
        if (result.returncode != 1 or len(errors) != len(lines)
                or result.stdout.splitlines().count('is false') != len(lines)):
            raise ValueError(result.stdout[-2000:])
        for line, (number, label) in zip(errors, lines.items()):
            if f'Wrong.lean:{number}:' not in line or not line.endswith('Tactic `decide` proved that the proposition'):
                raise ValueError(result.stdout[-2000:])
            print('control passed', label, flush=True)


def check_wrong_width(checker):
    audit_branches(checker)
    model = (HERE / 'Branches.lean').read_text()
    # Replace the W0 test with a valid X0 test, leaving the opcode and
    # all other entries unchanged. They differ when X0 equals 2^32.
    original = '[32,1,167,69]'
    if model.count(original) != 1:
        raise ValueError("missing unique CBZ W0 site")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'WrongWidth.lean'
        path.write_text(model.replace(original, '[32,1,80]'))
        try:
            audit_branches(checker, path)
        except ValueError as error:
            if 'some (bytes' not in str(error) or 'is false' not in str(error):
                raise
        else:
            raise AssertionError('CBZ W0 accepted an X0 predicate')
    print('control passed CBZ width', flush=True)


def variants(image):
    def change(offset, before, after):
        if image[offset:offset + len(before)] != bytes(before):
            raise ValueError("unexpected mutation site")
        return image[:offset] + bytes(after) + image[offset + len(before):]

    yield "add_words", change(len(image)-2, [124], [125])
    yield "difference", change(126, [32,0,32,1], [32,1,32,0])
    yield "larger", change(142, [32,1,32,0], [32,0,32,1])
    yield "signed", change(150, [84], [83])
    yield "exports", change(43, [0], [1])
    yield "custom", image + bytes([0,2,1,120])


def runtime(image, name, changed):
    # Replace the emitter output without updating the bundled reference.
    script = (Path(__file__).resolve().parents[1] / 'pilot.js').read_text()
    start = script.index('const bytes = moduleBytes(')
    end = script.index('\n', start)
    injected = script[:start] + f'const bytes = Uint8Array.from({list(changed)});' + script[end:]
    rejected = subprocess.run(['node', '--input-type=commonjs'], input=injected, text=True,
                              capture_output=True, timeout=15)
    if not rejected.returncode or 'Error: emitted module differs' not in rejected.stderr:
        raise AssertionError(f'identity guard failed for {name}')
    subprocess.run(['node', '-e', """
const assert = require('node:assert/strict');
const load = hex => new WebAssembly.Instance(new WebAssembly.Module(Buffer.from(hex, 'hex'))).exports;
const original = load(process.argv[1]), changed = load(process.argv[2]);
const edges = [0n, 1n, 2n, 2n**63n-1n, 2n**63n, 2n**64n-1n];
const mismatch = Object.keys(original).some(k => edges.some(a => edges.some(b =>
    original[k](a,b) !== changed[k](a,b))));
assert.equal(mismatch, process.argv[3] !== 'custom');
""", image.hex(), changed.hex(), name], check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path, nargs='?')
    parser.add_argument('--boundary-only', action='store_true',
                        help='run the linked boundary audit and its negative controls alone')
    parser.add_argument('--source', type=Path, default=Path(__file__).resolve().parents[2] / 'linux-arm64')
    parser.add_argument('--lean')
    parser.add_argument('--antt', type=Path)
    parser.add_argument('--runtime', action='store_true')
    args = parser.parse_args()
    if args.boundary_only:
        if args.image or args.antt or args.runtime or not args.lean:
            parser.error('--boundary-only requires just --lean CHECKER')
        check_boundary(args.lean)
        raise SystemExit(0)
    if not args.image:
        parser.error('image is required for the pilot controls')
    if not (args.lean or args.antt or args.runtime):
        parser.error("select at least one control suite")
    image = args.image.read_bytes()
    if args.lean:
        lean(image, args.lean, args.source.resolve())
        check_wrong_width(args.lean)
        check_boundary(args.lean)
        # Keep the image and all byte checks intact. Only the extracted
        # source witness changes, so the new expression equality must fail.
        terms = extracted(args.source.resolve())
        terms['difference'] = '(minus second first)'
        with patch('check.extracted', return_value=terms):
            try:
                lean(image, args.lean, args.source.resolve())
            except ValueError as error:
                if 'Pilot.render' not in str(error) or 'is false' not in str(error):
                    raise
            else:
                raise AssertionError("stale source expression")
        print('control passed source expression', flush=True)
    if args.antt:
        antt(image, args.source.resolve(), args.antt.resolve())
    for name, changed in variants(image):
        if args.runtime:
            runtime(image, name, changed)
        if args.lean:
            try:
                lean(changed, args.lean, args.source.resolve())
            except ValueError as error:
                if ('decide (decode image =' not in str(error) or
                        '(kernel) application type mismatch' not in str(error)):
                    raise
            else:
                raise AssertionError(name)
        if args.antt:
            if name in ('custom', 'exports'):
                try:
                    bodies(changed)
                except ValueError:
                    pass
                else:
                    raise AssertionError(name)
            else:
                try:
                    antt(changed, args.source.resolve(), args.antt.resolve())
                except ValueError as error:
                    if 'src/Validated.antt:' not in str(error) or 'TypeMismatch' not in str(error):
                        raise
                else:
                    raise AssertionError(name)
        print('control passed', name, flush=True)
