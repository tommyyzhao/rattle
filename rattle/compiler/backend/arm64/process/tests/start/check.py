#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""check.py FILE: starts an executable that the compiler wrote, under lldb, and checks the process at its entry
against `../../src/Loading.antt`'s `Starts`.

The file is read as `executable_of` reads it, by the same rules, written again here. AnTT can't evaluate that over
a file of 200 KB, so this copy is checked against the AnTT text only by reading. What it then checks is macOS:
the slide, each segment's place and rights, that nothing is mapped below the image, that each slot holds the
address of the function that its name binds, the arguments, the environment, and SP. It runs with ASLR on."""
import os, re, struct, sys

sys.path.insert(0, os.popen("lldb -P").read().strip())
import lldb

PAGE = 16384
path = os.path.abspath(sys.argv[1])
data = open(path, "rb").read()
here = os.path.dirname(os.path.abspath(__file__))
failures = []

def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok: failures.append(what)

def u(at, size): return int.from_bytes(data[at:at + size], "little")

# ## The file, as `executable_of` reads it

def name_at(at, room):
    end = data.find(b"\0", at, at + room)
    return None if end < 0 else data[at:end]

assert u(0, 4) == 0xFEEDFACF and u(4, 4) == 0x0100000C and u(12, 4) == 2 and u(24, 4) == 0x200085, "header"
count, sizes = u(16, 4), u(20, 4)
segments, entries, fixups, libraries = [], [], [], []
at = 32
for _ in range(count):
    kind, size = u(at, 4), u(at + 4, 4)
    assert size >= 8 and size % 8 == 0, "command size"
    if kind == 0x19:
        assert size == 72 and u(at + 64, 4) == 0 and u(at + 56, 4) == u(at + 60, 4), "segment"
        segments.append(dict(name=data[at + 8:at + 24].rstrip(b"\0").decode(), address=u(at + 24, 8), size=u(at + 32, 8),
                             offset=u(at + 40, 8), stored=u(at + 48, 8), rights=u(at + 60, 4), flags=u(at + 68, 4)))
    elif kind == 0x80000034: assert size == 16; fixups.append((u(at + 8, 4), u(at + 12, 4)))
    elif kind == 0x80000028: assert size == 24; entries.append(u(at + 8, 8))
    elif kind == 0xC:
        # The path ends with its zero inside the command.
        libraries.append(name_at(at + u(at + 8, 4), size - u(at + 8, 4)))
    else: assert kind in (2, 0xB, 0xE, 0x32, 0x1B, 0x1D), f"command {kind:#x}"
    at += size
assert at == 32 + sizes and 32 + sizes <= len(data), "commands' size"
assert len(entries) == 1 and len(fixups) == 1 and libraries == [b"/usr/lib/libSystem.B.dylib"], "one each"
zero, rest = segments[0], segments[1:]
assert zero["address"] == 0 and zero["stored"] == 0 and zero["rights"] == 0 and zero["size"] > 0, "__PAGEZERO"
after = zero["size"]
for s in rest:
    assert s["address"] % PAGE == 0 and s["size"] % PAGE == 0 and s["offset"] % PAGE == 0, "pages"
    assert after <= s["address"] and 0 < s["size"] and s["stored"] <= s["size"] and s["offset"] + s["stored"] <= len(data)
    assert s["rights"] < 8 and s["rights"] & 6 != 6, "never written and run"
    after = s["address"] + s["size"]
base, entry = rest[0]["address"], entries[0]
assert rest[0]["offset"] == 0 and rest[0]["rights"] & 5 == 5 and 32 + sizes <= rest[0]["stored"], "the headers' segment"

f, f_size = fixups[0]
starts, imports, names, imports_count = u(f + 4, 4), u(f + 8, 4), u(f + 12, 4), u(f + 16, 4)
assert u(f, 4) == 0 and u(f + 20, 4) == 1 and u(f + 24, 4) == 0 and u(f + starts, 4) == len(segments), "fixups"
assert f + f_size <= len(data) and 28 <= f_size and starts + 4 <= f_size and imports + 4 * imports_count <= f_size \
    and names <= f_size, "fixups' size"

def file_offset(offset):
    for s in segments:
        if s["address"] - base <= offset < s["address"] - base + s["stored"]:
            return s["offset"] + offset - (s["address"] - base)
    raise AssertionError("a slot outside the file")

binds = []
for k in range(len(segments)):
    info = u(f + starts + 4 + 4 * k, 4)
    if info == 0: continue
    s = f + starts + info
    assert u(s + 4, 2) == PAGE and u(s + 6, 2) == 6, "pointer format"
    segment_offset, page_count = u(s + 8, 8), u(s + 20, 2)
    for page in range(page_count):
        start = u(s + 22 + 2 * page, 2)
        if start == 0xFFFF: continue
        offset = segment_offset + page * PAGE + start
        while True:
            pointer = u(file_offset(offset), 8)
            index, step = pointer % 2**24, pointer >> 51 & 0xFFF
            assert pointer >> 63 and (pointer >> 24) % 2**27 == 0 and index < imports_count, "a bind"
            word = u(f + imports + 4 * index, 4)
            assert word % 512 == 1, "libSystem's"
            binds.append((offset, name_at(f + names + word // 512, 4096).decode()))
            if step == 0: break
            offset += 4 * step

calls = open(os.path.join(here, "../../../../../../logic/macos/calls/src/Calls.antt")).read()
symbols = set(re.findall(r'"(\w+)"', calls))
own = {"__error", "mmap", "munmap", "os_sync_wait_on_address", "os_sync_wait_on_address_with_timeout",
       "os_sync_wake_by_address_any", "os_sync_wake_by_address_all", "sched_yield", "_exit", "pthread_create",
       "pthread_detach", "pthread_exit", "signal", "write$NOCANCEL", "getrlimit"}
for _, name in binds:
    check(name.startswith("_") and (name[1:] in own or name[1:] in symbols), f"{name} names a function of the model's")

# ## The process, at its entry

arguments = [path, "one", "two words", ""]
environment = ["A=1", "LONGER=" + "x" * 300]
debugger = lldb.SBDebugger.Create()
debugger.SetAsync(False)
debugger.HandleCommand("settings set target.disable-aslr false")
target = debugger.CreateTarget(path)
target.BreakpointCreateBySBAddress(target.ResolveFileAddress(base + entry))
error = lldb.SBError()
info = lldb.SBLaunchInfo(arguments[1:])
info.SetEnvironmentEntries(environment, False)
info.SetLaunchFlags(info.GetLaunchFlags() & ~lldb.eLaunchFlagDisableASLR)
process = target.Launch(info, error)
assert error.Success(), error
assert process.GetState() == lldb.eStateStopped, "it stops at the entry"
thread = process.GetSelectedThread()
frame = thread.GetFrameAtIndex(0)
reg = lambda n: frame.FindRegister(n).GetValueAsUnsigned()

def read(address, size):
    e = lldb.SBError(); b = process.ReadMemory(address, size, e)
    return b if e.Success() else None

def region(address):
    r = lldb.SBMemoryRegionInfo(); process.GetMemoryRegionInfo(address, r); return r

pc = reg("pc"); slide = pc - (base + entry)
check(slide % PAGE == 0, f"PC is the entry, at a slide of {slide:#x} in whole pages")
check(slide != 0, "the slide isn't 0: ASLR is on")
for s in rest:
    r = region(s["address"] + slide)
    want = (bool(s["rights"] & 1), bool(s["rights"] & 2) and not s["flags"] & 0x10, bool(s["rights"] & 4))
    have = (r.IsReadable(), r.IsWritable(), r.IsExecutable())
    check(r.IsMapped() and have == want, f"{s['name']} has rights {want}, and has {have}")
    stored = read(s["address"] + slide, min(s["stored"], 4096))
    in_slots = any(s["address"] - base <= slot < s["address"] - base + 4096 for slot, _ in binds)
    if stored is not None and not in_slots:
        check(stored == data[s["offset"]:s["offset"] + len(stored)], f"{s['name']} holds the file's bytes")
low = region(slide + PAGE)
check(not low.IsMapped() or not (low.IsReadable() or low.IsWritable() or low.IsExecutable()),
      "nothing of the process's is mapped below the image")
for slot, name in binds:
    raw = read(base + slide + slot, 8)
    function = int.from_bytes(raw, "little")
    symbol = target.ResolveLoadAddress(function).GetSymbol().GetName() or ""
    module = target.ResolveLoadAddress(function).GetModule().GetFileSpec().GetFilename() or ""
    check(module != os.path.basename(path), f"{name}'s slot holds an address outside the image, in {module}")
    # A function may have other names at its address, such as `__sendto` for `sendto`.
    found = [c.GetSymbol().GetStartAddress().GetLoadAddress(target) for c in target.FindSymbols(name[1:])]
    check(function in found, f"{name}'s slot holds the address of {name[1:]}, which lldb calls {symbol}")
check(reg("x0") % 2**32 == len(arguments), f"X0 is the number of arguments, {reg('x0')}")

def strings_at(at):
    out = []
    while True:
        pointer = int.from_bytes(read(at, 8), "little")
        if pointer == 0: return out
        text = bytearray()
        while True:
            b = read(pointer + len(text), 1)
            if b == b"\0": break
            text += b
        out.append(text.decode()); at += 8

check(strings_at(reg("x1")) == arguments, "X1 lists the arguments")
listed = strings_at(reg("x2"))
# lldb hands `execve` the environment in its own order, and adds one of its own.
added = [e for e in listed if e not in environment]
check(sorted(e for e in listed if e in environment) == sorted(environment) and added == ["OS_ACTIVITY_DT_MODE=enable"],
      f"X2 lists the environment that execve was given, which is ours and lldb's {added}")
sp = reg("sp")
check(sp % 16 == 0, "SP is a multiple of 16")
below = region(sp - 65536)
check(below.IsWritable() and below.GetRegionBase() <= sp - 65536 and sp <= below.GetRegionEnd(),
      "the 64 KiB below SP may be written")
lr = reg("lr")
check(not (base + slide <= lr < after + slide), "X30 is outside the image")
process.Kill()
print(f"{len(failures)} failed")
sys.exit(1 if failures else 0)
