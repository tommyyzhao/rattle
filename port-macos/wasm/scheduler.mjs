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
  // Narrow ABI integers before converting to Number. Full-width pointer
  // arguments remain subject to the memory bounds below.
  const n=reg(buf,0);
  const a=n===60 ? buf.readUInt8(7*8) : reg(buf,7);
  const b=n===202 ? buf.readUInt32LE(6*8) : reg(buf,6);
  const c=buf.readUInt32LE(2*8), d=reg(buf,10);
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
      state.code = a;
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
      if (mem.readUInt32LE(a) !== c) return -11;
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
    if (state.ready.length+state.waiting.size !== state.live)
      throw Error('guest scheduler lost a thread');
    if (!budget) throw Error('guest instruction budget exceeded');
    if (state.waiting.size) timeouts(state);
    const thread = state.ready.shift();
    if (!thread) continue;
    const quantum = state.live>1 && budget>65536n ? 65536n : budget;
    thread.buf.copy(Buffer.from(memory.buffer),context);
    let left = quantum;
    let event;
    const resume = (mode,head=0) => {
      event = run(head,0,left,0,mode);
      const remaining = Buffer.from(memory.buffer).readBigUInt64LE(context+fuelOffset);
      // Recording may stop before consuming an instruction. An ordinary
      // interpreter handoff must always charge at least one instruction.
      if (remaining>left || (remaining===left && !(mode===5 && event===1)))
        throw Error('invalid interpreter fuel handoff');
      // vm.rs checks for a closed path before the next instruction.
      // A complete recording therefore has positive remaining fuel.
      const spent = left-remaining;
      const stop = event===1 && (mode===5 || remaining===0n);
      const hot = mode===4 && event===3;
      const path = mode===5 && remaining>0n && event===Number(spent)+3 && event>=4;
      if ((mode===5 && spent>512n) || !(stop || hot || path || event===2))
        throw Error('invalid interpreter event handoff');
      left = remaining;
    };
    while (left) {
      resume(fast ? 4 : 3);
      if (event !== 3 || !left) break;
      const address = Buffer.from(memory.buffer).readBigUInt64LE(context+pcOffset);
      if (address>0xffffffffn) continue;
      const head = Number(address);
      let compiled = loops.get(head);
      if (!compiled) {
        Buffer.from(memory.buffer).writeUInt32LE(1024,slot(head));
        if (loops.size >= 128) continue;
        resume(5,head);
        if (event === 2) break;
        if (event <= 3) continue;
        const path = Array.from(new Uint32Array(memory.buffer,0x240000,event-3));
        // Mode 5 stops before recording the first return to the full
        // entry PC. A later occurrence on tape would splice two laps.
        if (path[0]!==head || path.includes(head,1) ||
            Buffer.from(memory.buffer).readBigUInt64LE(context+pcOffset)!==address)
          continue;
        compiled = compileLoop(memory,path);
        if (!compiled) continue;
        if (stats) stats.compiled++;
        loops.set(head,compiled);
        Buffer.from(memory.buffer).writeUInt32LE(1023,slot(head));
      }
      const before = left;
      left = compiled(left);
      if (left<0n || left>before) throw Error('invalid trace fuel handoff');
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
