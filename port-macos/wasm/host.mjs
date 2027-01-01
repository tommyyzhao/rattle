// SPDX-License-Identifier: Apache-2.0
// Rattle Linux baseline ABI with private files and opt-in host devices.
import {devices} from './devices.mjs';
import {schedule} from './scheduler.mjs';
import {createHash} from 'node:crypto';
import {posix as path} from 'node:path';

const BASE = 0x400000, PAGE = 65536;
const align = (n, unit) => Math.ceil(n / unit) * unit;
const hex = n => '0x' + n.toString(16);
const trace = (...xs) => { if (process.env.RATTLE_TRACE) console.error(...xs); };

function layout(image) {
  if (image.length < 64 || image.readUInt32LE() !== 0x464c457f ||
      image.readUIntLE(4,3) !== 0x010102 || image.readUInt32LE(16) !== 0xb70003 ||
      image.readUInt32LE(20) !== 1 || image.readUInt16LE(52) !== 64 ||
      image.readUInt16LE(54) !== 56)
    throw Error('expected a Rattle ARM64 Linux PIE');
  const word = offset => {
    const n = Number(image.readBigUInt64LE(offset));
    if (!Number.isSafeInteger(n)) throw Error('bad segment layout');
    return n;
  };
  const table = word(32), count = image.readUInt16LE(56);
  const tableEnd = table + 56*count;
  if (table < 64 || tableEnd > image.length) throw Error('bad program header layout');
  const segments = [];
  const backed = (at, length) => segments.some(([lo, hi]) => lo <= at && at + length <= hi);
  let end = 0, fileEnd = 0;
  for (let i = 0, p = table; i < count; i++, p += 56) {
    if (image.readUInt32LE(p) !== 1) continue;
    const offset = word(p+8), bytes = word(p+32), extent = word(p+40);
    if (offset < end || offset !== word(p+16) || bytes > extent || offset+bytes > image.length ||
        offset+extent > 2**32-BASE) throw Error('bad segment layout');
    // One active Wasm segment copies the entire prefix. Padding between
    // file ranges includes any BSS belonging to the preceding PT_LOAD.
    if (image.subarray(fileEnd,offset).some(byte=>byte!==0))
      throw Error('nonzero gap in segment layout');
    if (image.readUInt32LE(p+4)&1) segments.push([offset, offset+bytes]);
    fileEnd = offset+bytes;
    end = offset+extent;
  }
  // See linux-arm64/entry.S. Set up the virtual stack and bypass only the
  // host-specific auxv check and native syscall adapter.
  const branch = word(24) + 19 * 4;
  if (branch%4 || !backed(branch-4,8) || tableEnd>fileEnd)
    throw Error('entry or headers outside loaded image');
  const jump = image.readUInt32LE(branch);
  if (image.readUInt32LE(branch-4) !== 0x1000005c || jump >>> 26 !== 5)
    throw Error('unexpected entry stub');
  // Sign-extend imm26 before scaling, as in the guest branch decoder.
  const target = branch + ((jump<<6)>>6)*4;
  if (!backed(target,4)) throw Error('entry target outside loaded image');
  return {start: BASE + target, end: BASE + end, fileEnd};
}

// Keep nonzero guest pages only. A fresh memory (including a fresh Rust
// stack) is allocated on every invocation, even on a cache hit.
export function snapshot(mem) {
  const pages = [];
  const zero = Buffer.alloc(PAGE);
  for (let p = 0x200000; p < mem.length; p += PAGE) {
    const page = mem.subarray(p, p + PAGE);
    if (!page.equals(zero)) pages.push([p, Buffer.from(page)]);
  }
  return pages;
}

export function restorePages(mem, pages) {
  for (const [at, bytes] of pages) bytes.copy(mem, at);
}

// Linux iovec entries are pairs of 64-bit pointer and length. A read
// destination may overlap the table, so take a private copy before I/O.
export function transferVector(mem, table, count, singleRead, transfer) {
  if (count < 0 || count > 1024) return -22;
  if (!count) return 0;
  const end = table + 16*count;
  if (table < 0 || end > mem.length) return -14;
  const entries = Buffer.from(mem.subarray(table,end));
  let total = 0;
  for (let i=0; i<entries.length; i+=16) {
    const length = Number(entries.readBigUInt64LE(i+8));
    if (!length) continue;
    const p = Number(entries.readBigUInt64LE(i));
    if (p+length > mem.length) return total || -14;
    const result = transfer(p,length);
    if (!Number.isSafeInteger(result) || result > length) throw Error('invalid I/O count');
    if (result < 0) return total || result;
    total += result;
    // A full first slice on a live pipe or socket can exhaust the
    // available bytes. Do not block on the next slice after progress.
    if (singleRead || result < length) break;
  }
  return total;
}

// Compiler mode has a fixed read-only kit and no mounted devices.
// Reject unknown effects before dispatch. A clock read or pread on
// stdin can change memory without advancing a descriptor cursor.
export function replayableCall(n,a,c) {
  switch(n) {
    case 0: case 3: case 5: case 17: case 19: return a >= 3;
    case 257: return !(c & (3|64|512));
    case 9: case 11: case 13: case 14: case 24: case 25: case 28:
    case 39: case 79: case 97: case 99: case 186: case 202:
    case 262: case 332: return true;
    default: return false;
  }
}

export function execute(vm, image, argv, files = new Map(), input = Buffer.alloc(0), options = {}) {
  const {checkpoint, readInput, writeOutput, maxMemory = 1024 ** 3, maxOutput = 16 << 20,
    instructions = 100_000_000_000n} = options;
  const saved = checkpoint?.saved;
  let canSave = checkpoint && !saved;
  let outputBytes = 0;
  let fileBytes = 0;

  const {exports: machine} = new WebAssembly.Instance(vm, {env: {
    syscall: (number,first,...rest) => {
      // Linux exit observes only the low byte, even for a negative i32.
      const argument = number === 60n || number === 231n ? Number(first & 255n) : Number(first);
      return BigInt(call(Number(number),argument,...rest.map(Number)));
    },
    fault: (pc, i, detail) => {
      if (i === -1) throw Error('guest instruction budget exceeded at '+hex(pc>>>0));
      // The Rattle assembler emits UDF #0 for Ud2. A panic writes its
      // diagnostic first, then ends with SIGILL. Keep both streams and
      // expose the shell status, including for previously built programs.
      const at = pc >>> 0;
      if (i === 0 && at >= BASE && at+4 <= BASE+fileEnd && mem.readUInt32LE(at) === 0) {
        exit.code = 132;
        throw exit;
      }
      if ((i >>> 0) === 0x49fb894d)
        throw Error('guest reached legacy overflow handler at '+hex(pc>>>0));
      throw Error('guest fault at '+hex(pc>>>0)+' instruction '+hex(i>>>0)+' detail '+hex(detail));
    },
  }});
  const {run,memory} = machine;
  let mem;
  function grow(n) {
    if (!Number.isSafeInteger(n) || n > maxMemory) throw Error('guest memory limit exceeded');
    const more = Math.ceil((n-memory.buffer.byteLength)/PAGE);
    if (more > 0) memory.grow(more);
    mem = Buffer.from(memory.buffer);
  }
  const {start,end,fileEnd} = layout(image ?? Buffer.from(memory.buffer,BASE));
  const sp = align(end, PAGE) + (64 << 20);
  let next = sp + (1 << 20);
  const put = (p,n) => mem.writeBigUInt64LE(BigInt(n), p);
  if (saved) next = saved.next;
  grow(next);
  if (saved) {
    restorePages(mem,saved.pages);
  } else {
    image?.copy(mem, BASE, 0, fileEnd); // symbol tables must not overwrite zero-filled BSS
    put(sp, argv.length);
    let text = sp + (argv.length+7)*8;
    for (const [i,arg] of argv.entries()) {
      put(sp+8+i*8,text);
      const bytes = Buffer.from(arg+'\0');
      if (text+bytes.length >= next) throw Error('arguments too large');
      bytes.copy(mem,text);
      text += bytes.length;
    }
    put(sp+(argv.length+3)*8,6);
    put(sp+(argv.length+4)*8,4096);
  }

  const mounts = devices(image ? {} : options);
  const fds = new Map([[0,{data:input,pos:0}]]);
  let fd = saved?.fd ?? 3;
  const exit = {};
  const fileName = (p, lookup = true) => {
    const end = mem.indexOf(0,p);
    if (end < p || end-p > 4096) throw Error('invalid path');
    const raw = mem.toString('utf8',p,end);
    const name = path.resolve('/',raw);
    if (mounts.handles(name) && raw.split('/').includes('..')) throw Error('invalid device path');
    // Only the compiler has a checkpoint. Save before the very first
    // observation of source contents or metadata. Reissue that syscall
    // on restore, with fresh files and the original descriptor counter.
    if (canSave && (name === '/src' || name.startsWith('/src/'))) {
      canSave = false;
      if (lookup && fds.size === 1 && fds.get(0)?.pos === 0 && !outputBytes && !fileBytes) {
        checkpoint.saved = {next, fd, pages: snapshot(mem)};
        trace('saved compiler', checkpoint.saved.pages.length, 'pages');
      }
    }
    return name;
  };
  function io(id, p, count, write, offset) {
    if (p < 0 || count < 0 || p + count > mem.length) return -14;
    if (write && (id === 1 || id === 2)) {
      outputBytes += count;
      if (outputBytes > maxOutput) throw Error('guest output limit exceeded');
      const bytes = Buffer.from(mem.subarray(p,p+count));
      if (writeOutput) writeOutput(id, bytes);
      else (id === 1 ? process.stdout : process.stderr).write(bytes);
      return count;
    }
    const f = fds.get(id);
    if (!f) return -9;
    if (f.device) return f.device.io(mem.subarray(p,p+count),write,offset);
    if (id === 0 && !write && readInput) {
      if (offset != null) return -29; // ESPIPE
      return count ? readInput(mem.subarray(p,p+count)) : 0;
    }
    const at = offset ?? f.pos;
    if (at < 0 || !Number.isSafeInteger(at + count)) return -22;
    let data = f.data ?? files.get(f.name);
    let amount;
    if (write) {
      if (!f.writable) return -9;
      if (at+count > data.length) {
        fileBytes += at+count - data.length;
        if (fileBytes > maxMemory) throw Error('guest file limit exceeded');
        const enlarged = Buffer.alloc(at+count);
        data.copy(enlarged);
        files.set(f.name, data = enlarged);
      }
      amount = mem.copy(data,at,p,p+count);
    } else {
      amount = at >= data.length ? 0 : data.copy(mem,p,at,at+count);
    }
    if (offset == null) f.pos += amount;
    return amount;
  }
  function metadata(name, at, extended, device) {
    const size = device ? device.length() : mounts.handles(name) ? mounts.length(name) : files.get(name)?.length;
    if (size == null) return -2;
    if (size < 0) return size;
    mem.fill(0,at,at+(extended ? 256 : 144));
    if (extended) {
      mem.writeUInt32LE(0x7ff,at);
      mem.writeUInt16LE(0x81a4,at+28);
      put(at+40,size);
    } else {
      put(at+16,1);
      put(at+24,0x81a4);
      put(at+48,size);
      put(at+56,4096);
    }
    return 0;
  }
  function call(n,a,b,c,d,e,f) {
    if (canSave && !replayableCall(n,a,c)) canSave = false;
    if (process.env.RATTLE_TRACE === 'all') trace('sys',n,a,b,c,d,e,f);
    switch (n) {
      case 0: case 1: case 17: case 18:
        return io(a,b,c,n===1 || n===18,n>=17 ? d : undefined);
      case 3: {
        const file = fds.get(a);
        if (!fds.delete(a)) return -9;
        return file.device?.close() ?? 0;
      }
      case 5: return metadata(fds.get(a)?.name,b,false,fds.get(a)?.device);
      case 9: {
        if (!(d & 32) || !b) throw Error('unsupported mmap');
        const p = next;
        next += align(b,4096);
        grow(next);
        return p;
      }
      case 11: case 28: return 0; // single-shot arena, reclaim on instance disposal
      case 19: case 20: case 328: {
        // runtime/src/report.rt sends panic messages with a single
        // pwritev2 to stderr at the current cursor, without flags.
        if (n === 328 && (a !== 2 || c !== 1 || d !== -1 || e !== 0 || f !== 0))
          return -22;
        const singleRead = n === 19 && ((!a && readInput) || fds.get(a)?.device?.stream);
        return transferVector(mem,b,c,singleRead,(p,len)=>io(a,p,len,n!==19));
      }
      case 25: return -12; // allocator can copy to a fresh mapping
      case 13: return 0; // no asynchronous signals
      case 14: return a === 3 ? -22 : 0;
      case 24: return 0;
      case 97: if (a !== 3) return -22; put(b,64<<20); put(b+8,64<<20); return 0;
      case 99: mem.fill(0,a,a+112); put(a+32,1024**3); put(a+104,1); return 0;
      case 39: case 186: return 1;
      case 60: case 231: exit.code = a; throw exit;
      case 79: if (b<2) return -34; mem.writeUInt16LE(47,a); return 2;
      case 202:
        if ((b&127) === 1) return 0; // FUTEX_WAKE with no other threads
        throw Error('guest tried to wait for another thread');
      case 228: {
        const time = process.hrtime.bigint();
        put(b,time/1000000000n); put(b+8,time%1000000000n); return 0;
      }
      case 257: {
        const name = fileName(b);
        if (image && (c & (3|64|512)) && !/^\/(app\.object|app\.rtb|program)(\.\d+\.partial)?$/.test(name))
          return -13;
        trace('open',name,c);
        if (mounts.handles(name)) {
          const device = mounts.open(name,c);
          if (typeof device === 'number') return device;
          fds.set(fd,{name,device});
          return fd++;
        }
        if (!files.has(name) && !(c & 64)) return -2;
        if ((c & 192) === 192 && files.has(name)) return -17;
        if (!files.has(name) || (c & 512)) files.set(name,Buffer.alloc(0));
        fds.set(fd,{name,pos:0,writable:!!(c&3)});
        return fd++;
      }
      case 262: return metadata(fileName(b),c,false);
      case 263: {
        const name = fileName(b,false);
        if (mounts.handles(name)) return mounts.remove(name);
        if (!files.has(name)) return -2;
        canSave = false;
        files.delete(name);
        return 0;
      }
      case 316: {
        canSave = false;
        const from = fileName(b), to = fileName(d);
        if (mounts.handles(from) || mounts.handles(to)) return e ? -22 : mounts.rename(from,to);
        if (!files.has(from)) return -2;
        files.set(to,files.get(from)); files.delete(from); return 0;
      }
      case 332: {
        const name = (c & 0x1000) && mem[b] === 0 ? fds.get(a)?.name : fileName(b);
        return metadata(name,e,true,(c & 0x1000) && mem[b] === 0 ? fds.get(a)?.device : undefined);
      }
      default: throw Error('unsupported guest syscall '+n);
    }
  }
  const started = Date.now();
  // encoding::checksum::hash in this exact kit has the baseline slice ABI.
  const accelerated = image && !process.env.RATTLE_SLOW && createHash('sha256').update(image).digest('hex')
    === '4cff7b64967d42f2909d4cfd1027b9b4b662aa6d2a5dd3328a360c39ef4cdb4d';
  if (saved) trace('restored compiler');
  try {
    if (!image && machine.context_size)
      return schedule(machine,start,sp,instructions,options.fast !== false && !process.env.RATTLE_SLOW,options.stats);
    run(start,sp,instructions,accelerated ? BASE + 0x39d470 : 0, saved ? 2 : checkpoint ? 1 : 0);
  }
  catch (err) {
    if (err !== exit) throw err;
    trace('exit',exit.code,Date.now()-started,'ms',next,'bytes');
    return exit.code;
  } finally { mounts.close(); }
  throw Error('unexpected return');
}

// Validate without instantiating. A start function could otherwise change
// initialized bytes before the host gets control. See formal/Package.lean.
export function checkedRuntime(runtime) {
  const module = new WebAssembly.Module(runtime);
  const imports = WebAssembly.Module.imports(module);
  if (imports.length !== 2 || imports.some(i => i.module !== 'env' || i.kind !== 'function') ||
      !['fault','syscall'].every(name => imports.some(i => i.name === name)))
    throw Error('unexpected runtime imports');
  if (!WebAssembly.Module.exports(module).some(e => e.kind === 'memory' && e.name === 'memory'))
    throw Error('missing runtime memory export');
  // V8 has already checked section boundaries and uniqueness. Walk
  // sections by length so bytes inside code cannot be mistaken for tags.
  let memory = false;
  const types = [];
  // This compiler emits core numeric function types and small type indices.
  // Validate the imported signatures from vm.rs, independent of their order.
  const signatures = {
    fault:[96,3,127,127,126,0],
    syscall:[96,7,126,126,126,126,126,126,126,1,126],
  };
  for (let pos = 8; pos < runtime.length;) {
    const id = runtime[pos++];
    let size = 0, shift = 0, x;
    do {
      x = runtime[pos++];
      size += (x & 127) * 2**shift;
      shift += 7;
    } while (x & 128);
    if (id === 8 || id === 11 || id === 12) throw Error('unexpected runtime start or data');
    if (id === 1) {
      let at = pos;
      const count = runtime[at++];
      if (count >= 128) throw Error('unsupported runtime type count');
      for (let i=0; i<count; i++) {
        const start = at;
        if (runtime[at++] !== 96) throw Error('unexpected runtime type');
        for (let k=0; k<2; k++) {
          const arity = runtime[at++];
          if (arity >= 128 || at+arity > pos+size) throw Error('bad runtime signature');
          for (let j=0; j<arity; j++) {
            const type = runtime[at++];
            if (type < 123 || type > 127) throw Error('unsupported runtime value type');
          }
        }
        types.push(runtime.subarray(start,at));
      }
      if (at !== pos+size) throw Error('bad runtime types');
    }
    if (id === 2) {
      let at = pos;
      if (runtime[at++] !== 2) throw Error('bad runtime import count');
      for (const {name} of imports) {
        const entry = Buffer.from([3,...Buffer.from('env'),name.length,...Buffer.from(name),0]);
        if (!entry.equals(runtime.subarray(at,at+entry.length))) throw Error('bad runtime import encoding');
        at += entry.length;
        const type = types[runtime[at++]];
        if (!type || !Buffer.from(signatures[name]).equals(type))
          throw Error('wrong runtime signature for '+name);
      }
      if (at !== pos+size) throw Error('bad runtime import size');
    }
    if (id === 5) {
      // One local unshared wasm32 memory, no maximum, 2048 initial pages.
      memory = size === 4 && runtime[pos] === 1 && runtime[pos+1] === 0 &&
        runtime[pos+2] === 128 && runtime[pos+3] === 16;
    }
    pos += size;
  }
  if (!memory) throw Error('unexpected runtime memory layout');
  return module;
}

// Independently read back the active segment modeled in formal/Package.lean.
// Only the bundled runtime is supported. Compare raw bytes before execution.
function readSegment(runtime, wasm) {
  let pos = runtime.length;
  function requireByte(expected) {
    if (wasm[pos++] !== expected) throw Error('bad active segment tag');
  }
  function size() {
    let n = 0;
    for (let shift = 0; shift < 28; shift += 7) {
      const x = wasm[pos++];
      if (x === undefined || (shift && x === 0)) break;
      n += (x & 127) * 2**shift;
      if (x < 128) return n;
    }
    throw Error('bad active segment length');
  }
  if (!wasm.subarray(0,pos).equals(runtime)) throw Error('runtime bytes changed');
  requireByte(11);
  if (size() !== wasm.length - pos) throw Error('bad data section length');
  for (const x of [1,0,65,128,128,128,2,11]) requireByte(x);
  const length = size();
  if (length !== wasm.length-pos || BASE+length > 128 << 20)
    throw Error('bad active segment payload');
  return wasm.subarray(pos);
}

export function checkSegment(runtime, file, wasm) {
  if (!readSegment(runtime,wasm).equals(file)) throw Error('bad active segment payload');
}

// File, API and worker callers can supply a package from outside this
// compiler invocation. Check the same private copy that V8 will compile.
export function programModule(runtime, bytes) {
  if (!(bytes instanceof Uint8Array)) throw Error('expected Wasm bytes');
  if (bytes.byteLength > runtime.length + (128<<20) - BASE + 17)
    throw Error('program exceeds initial memory');
  const wasm = Buffer.from(bytes);
  const file = readSegment(runtime,wasm);
  if (layout(file).fileEnd !== file.length) throw Error('unexpected mapped file length');
  return new WebAssembly.Module(wasm);
}

// The runtime has no data section. Append one active segment containing
// exactly the mapped file bytes. V8 initializes the guest on instantiation.
export function packageProgram(runtime, image) {
  checkedRuntime(runtime);
  const {fileEnd} = layout(image);
  if (BASE + fileEnd > 128 << 20) throw Error('image exceeds initial memory');
  const leb = n => n < 128 ? [n] : [(n&127)|128, ...leb(n>>>7)];
  const data = [1,0,0x41,...leb(BASE),0x0b,...leb(fileEnd)];
  const bytes = Buffer.concat([runtime,Buffer.from([11,...leb(data.length+fileEnd),...data]),
    image.subarray(0,fileEnd)]);
  if (!WebAssembly.validate(bytes)) throw Error('runtime must have no prior data section');
  checkSegment(runtime,image.subarray(0,fileEnd),bytes);
  return bytes;
}
