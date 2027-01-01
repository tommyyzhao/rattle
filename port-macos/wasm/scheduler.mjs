// SPDX-License-Identifier: Apache-2.0
import {compileLoop} from './loops.mjs';

// vm.rs Context is repr(C), little-endian. The interpreter returns at a
// scheduling syscall, the quantum boundary, or a candidate loop head.
const context = 0x200000, pcOffset = 776, fuelOffset = 784;
const slot = pc => 0x220000 + (pc & 0xfffc);
const reg = (buf,index) => Number(buf.readBigUInt64LE(8*index));
const result = (buf,value) => buf.writeBigInt64LE(BigInt(value),0);
function threadCall(state,thread,mem) {
  const buf = thread.buf;
  const [n,a,b,c,d] = [0,7,6,2,10].map(i=>reg(buf,i));
  if (process.env.RATTLE_TRACE === 'all') console.error('thread',thread.id,n,a,b,c,d);
  switch (n) {
    case 24: return 0;
    case 186: return thread.id;
    case 56: {
      if (a !== 0x50f00 || b < 0x400000 || b > mem.length) return -22;
      if (state.live >= 64) return -11;
      const child = {id:++state.last,buf:Buffer.from(buf)};
      child.buf.writeBigUInt64LE(BigInt(b),32);
      result(child.buf,0);
      state.ready.push(child);
      state.live++;
      return child.id;
    }
    case 60:
      thread.done = true;
      state.live--;
      state.code = a & 255;
      return 0;
    case 202: {
      if (a%4 || a<0x400000 || a+4>mem.length) return -14;
      if (b === 1 || b === 129) {
        let count = 0;
        for (const sleeper of state.waiting) {
          if (count >= c) break;
          if (sleeper.address !== a) continue;
          state.waiting.delete(sleeper);
          state.ready.push(sleeper);
          count++;
        }
        return count;
      }
      if (b !== 0 && b !== 128) return -38;
      if (mem.readUInt32LE(a) !== (c>>>0)) return -11;
      thread.address = a;
      thread.until = undefined;
      if (d) {
        if (d<0x400000 || d+16>mem.length) return -14;
        const seconds = mem.readBigInt64LE(d), ns = mem.readBigInt64LE(d+8);
        if (seconds<0n || ns<0n || ns>=1_000_000_000n) return -22;
        thread.until = process.hrtime.bigint() + seconds*1_000_000_000n + ns;
      }
      state.waiting.add(thread);
      return 0;
    }
    default: throw Error('unknown scheduler request '+n);
  }
}
function timeouts(state) {
  const now = process.hrtime.bigint();
  let next;
  for (const t of state.waiting) {
    if (t.until == null) continue;
    if (now >= t.until) {
      result(t.buf,-110);
      state.waiting.delete(t);
      state.ready.push(t);
    } else if (next == null || next>t.until) next=t.until;
  }
  if (state.ready.length) return;
  if (next == null) throw Error('guest thread deadlock');
  const delay = Number(next-now)/1e6;
  if (delay>30_000) throw Error('guest futex wait exceeds 30 seconds');
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,delay);
}

export function schedule({run,memory,context_size},start,stack,budget,fast,stats) {
  if (context_size() !== 792) throw Error('unsupported scheduler ABI');
  const buf = Buffer.alloc(context_size());
  buf.writeBigUInt64LE(BigInt(stack),32);
  buf.writeBigUInt64LE(BigInt(start),pcOffset);
  const state = {ready:[{id:1,buf}],waiting:new Set(),live:1,last:1};
  const loops = new Map();
  while (state.live) {
    if (state.waiting.size) timeouts(state);
    const thread = state.ready.shift();
    if (!thread) continue;
    if (!budget) throw Error('guest instruction budget exceeded');
    const quantum = state.live>1 && budget>65536n ? 65536n : budget;
    thread.buf.copy(Buffer.from(memory.buffer),context);
    let left = quantum;
    let event;
    const resume = (mode,head=0) => {
      event = run(head,0,left,0,mode);
      left = Buffer.from(memory.buffer).readBigUInt64LE(context+fuelOffset);
    };
    while (left) {
      resume(fast ? 4 : 3);
      if (event !== 3 || !left) break;
      const head = Buffer.from(memory.buffer).readUInt32LE(context+pcOffset);
      let compiled = loops.get(head);
      if (!compiled) {
        Buffer.from(memory.buffer).writeUInt32LE(1024,slot(head));
        if (loops.size >= 128) continue;
        resume(5,head);
        if (event === 2) break;
        if (event <= 3) continue;
        const path = Array.from(new Uint32Array(memory.buffer,0x240000,event-3));
        compiled = compileLoop(memory,path);
        if (!compiled) continue;
        if (stats) stats.compiled++;
        loops.set(head,compiled);
        Buffer.from(memory.buffer).writeUInt32LE(1023,slot(head));
      }
      const before = left;
      left = compiled(left);
      if (stats && before>left) {
        stats.entries++;
        stats.instructions+=Number(before-left);
      }
      // A call target can also look like a loop header. Retire paths
      // that repeatedly exit before covering two complete turns.
      if (before-left < BigInt(compiled.cost*2) && ++compiled.misses >= 8) {
        Buffer.from(memory.buffer).writeUInt32LE(1024,slot(head));
        loops.delete(head);
      }
    }
    budget -= quantum-left;
    const mem = Buffer.from(memory.buffer);
    mem.copy(thread.buf,0,context,context+thread.buf.length);
    if (event === 2) result(thread.buf,threadCall(state,thread,mem));
    if (!thread.done && !state.waiting.has(thread)) state.ready.push(thread);
  }
  return state.code;
}
