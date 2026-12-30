// SPDX-License-Identifier: Apache-2.0
// Rattle Linux baseline ABI in a private byte-file map. No guest path reaches fs.
import {createHash} from 'node:crypto';
import {posix as path} from 'node:path';

const BASE = 0x400000, PAGE = 65536;
const align = (n, unit) => Math.ceil(n / unit) * unit;
const hex = n => '0x' + n.toString(16);
const trace = (...xs) => { if (process.env.RATTLE_TRACE) console.error(...xs); };

function layout(image) {
  if (image.readUInt32LE() !== 0x464c457f || image.readUInt32LE(16) !== 0xb70003)
    throw Error('expected a Rattle ARM64 Linux PIE');
  const word = offset => Number(image.readBigUInt64LE(offset));
  let end = 0, fileEnd = 0;
  for (let i = 0, p = word(32); i < image.readUInt16LE(56); i++, p += 56) {
    if (image.readUInt32LE(p) !== 1) continue;
    if (word(p+8) !== word(p+16) || word(p+8)+word(p+32) > image.length)
      throw Error('bad segment layout');
    fileEnd = Math.max(fileEnd,word(p+8)+word(p+32));
    end = Math.max(end, word(p+16) + word(p+40));
  }
  // See linux-arm64/entry.S. Set up the virtual stack and bypass only the
  // host-specific auxv check and native syscall adapter.
  const branch = word(24) + 19 * 4;
  const jump = image.readUInt32LE(branch);
  if (image.readUInt32LE(branch-4) !== 0x1000005c || jump >>> 26 !== 5)
    throw Error('unexpected entry stub');
  return {start: BASE + branch + (jump & 0x3ffffff)*4, end: BASE + end, fileEnd};
}

export function execute(vm, image, argv, files = new Map(), input = Buffer.alloc(0)) {

  const {exports: {run, memory}} = new WebAssembly.Instance(vm, {env: {
    syscall: (...args) => BigInt(call(...args.map(Number))),
    fault: (pc, i, detail) => {
      throw Error('guest fault at '+hex(pc>>>0)+' instruction '+hex(i>>>0)+' detail '+hex(detail));
    },
  }});
  let mem;
  function grow(n) {
    const more = Math.ceil((n-memory.buffer.byteLength)/PAGE);
    if (more > 0) memory.grow(more);
    mem = Buffer.from(memory.buffer);
  }
  const {start,end,fileEnd} = layout(image ?? Buffer.from(memory.buffer,BASE));
  const sp = align(end, PAGE) + (64 << 20);
  let next = sp + (1 << 20);
  grow(next);
  image?.copy(mem, BASE, 0, fileEnd); // symbol tables must not overwrite zero-filled BSS
  const put = (p,n) => mem.writeBigUInt64LE(BigInt(n), p);
  const get = p => Number(mem.readBigUInt64LE(p));
  put(sp, argv.length);
  let text = sp + (argv.length+7)*8;
  for (const [i,arg] of argv.entries()) {
    put(sp+8+i*8,text);
    const bytes = Buffer.from(arg+'\0');
    if (text+bytes.length > next) throw Error('arguments too large');
    bytes.copy(mem,text);
    text += bytes.length;
  }
  put(sp+(argv.length+3)*8,6);
  put(sp+(argv.length+4)*8,4096);

  const fds = new Map([[0,{data:input,pos:0}]]);
  let fd = 3;
  const exit = {};
  const fileName = p => {
    const end = mem.indexOf(0,p);
    if (end < p || end-p > 4096) throw Error('invalid path');
    return path.resolve('/',mem.toString('utf8',p,end));
  };
  function io(id, p, count, write, offset) {
    if (write && (id === 1 || id === 2)) {
      (id === 1 ? process.stdout : process.stderr).write(Buffer.from(mem.subarray(p,p+count)));
      return count;
    }
    const f = fds.get(id);
    if (!f) return -9;
    const at = offset ?? f.pos;
    let data = f.data ?? files.get(f.name);
    let amount;
    if (write) {
      if (!f.writable) return -9;
      if (at+count > data.length) {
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
  function metadata(name, at, extended) {
    const file = files.get(name);
    if (!file) return -2;
    mem.fill(0,at,at+(extended ? 256 : 144));
    if (extended) {
      mem.writeUInt32LE(0x7ff,at);
      mem.writeUInt16LE(0x81a4,at+28);
      put(at+40,file.length);
    } else {
      put(at+16,1);
      put(at+24,0x81a4);
      put(at+48,file.length);
      put(at+56,4096);
    }
    return 0;
  }
  function call(n,a,b,c,d,e,f) {
    if (process.env.RATTLE_TRACE === 'all') trace('sys',n,a,b,c,d,e,f);
    switch (n) {
      case 0: case 1: case 17: case 18:
        return io(a,b,c,n===1 || n===18,n>=17 ? d : undefined);
      case 3: return fds.delete(a) ? 0 : -9;
      case 5: return metadata(fds.get(a)?.name,b,false);
      case 9: {
        if (!(d & 32) || !b) throw Error('unsupported mmap');
        const p = next;
        next += align(b,4096);
        grow(next);
        return p;
      }
      case 11: case 28: return 0; // single-shot arena, reclaim on instance disposal
      case 19: case 20: {
        let total = 0;
        for (let j=0; j<c; j++) {
          const count = get(b+j*16+8);
          const result = io(a,get(b+j*16),count,n===20);
          if (result < 0) return total || result;
          total += result;
          if (result < count) break;
        }
        return total;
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
        trace('open',name,c);
        if (!files.has(name) && !(c & 64)) return -2;
        if ((c & 192) === 192 && files.has(name)) return -17;
        if (!files.has(name) || (c & 512)) files.set(name,Buffer.alloc(0));
        fds.set(fd,{name,pos:0,writable:!!(c&3)});
        return fd++;
      }
      case 262: return metadata(fileName(b),c,false);
      case 263: return files.delete(fileName(b)) ? 0 : -2;
      case 316: {
        const from = fileName(b), to = fileName(d);
        if (!files.has(from)) return -2;
        files.set(to,files.get(from)); files.delete(from); return 0;
      }
      case 332: {
        const name = (c & 0x1000) && mem[b] === 0 ? fds.get(a)?.name : fileName(b);
        return metadata(name,e,true);
      }
      default: throw Error('unsupported guest syscall '+n);
    }
  }
  const started = Date.now();
  // encoding::checksum::hash in this exact kit has the baseline slice ABI.
  const accelerated = image && !process.env.RATTLE_SLOW && createHash('sha256').update(image).digest('hex')
    === '4cff7b64967d42f2909d4cfd1027b9b4b662aa6d2a5dd3328a360c39ef4cdb4d';
  try { run(start,sp,100_000_000_000n,accelerated ? BASE + 0x39d470 : 0); }
  catch (err) {
    if (err !== exit) throw err;
    trace('exit',exit.code,Date.now()-started,'ms',next,'bytes');
    return exit.code;
  }
  throw Error('unexpected return');
}

// The runtime has no data section. Append one active segment containing
// exactly the mapped file bytes. V8 initializes the guest on instantiation.
export function packageProgram(runtime, image) {
  const {fileEnd} = layout(image);
  if (BASE + fileEnd > 128 << 20) throw Error('image exceeds initial memory');
  const leb = n => n < 128 ? [n] : [(n&127)|128, ...leb(n>>>7)];
  const data = [1,0,0x41,...leb(BASE),0x0b,...leb(fileEnd)];
  const bytes = Buffer.concat([runtime,Buffer.from([11,...leb(data.length+fileEnd),...data]),
    image.subarray(0,fileEnd)]);
  if (!WebAssembly.validate(bytes)) throw Error('runtime must have no prior data section');
  return bytes;
}
