// SPDX-License-Identifier: Apache-2.0
// Translate one observed ARM64 path to a core Wasm loop. No host calls,
// code evaluation, result memoization or dependence on guest symbol names.
// An unsupported instruction discards the whole trace before it can run.
const uleb = n => n<128 ? [n] : [128|(n&127),...uleb(n>>>7)];
function constant(value) {
  let n = BigInt.asIntN(64,BigInt(value));
  const bytes = [0x42];
  while (n < -64n || n > 63n) {
    bytes.push(128 | Number(n & 127n));
    n >>= 7n;
  }
  bytes.push(Number(n & 127n));
  return bytes;
}
// i32.const uses signed LEB, even for an address. Narrow to the signed
// representative before encoding so a terminal 0x40 never changes bit 27.
const address32 = at => [0x41,...constant(at|0).slice(1)];
const section = (tag,data) => [tag,...uleb(data.length),...data];
const sx = (n,len) => (n<<(32-len))>>(32-len);
const lowBits = n => (1n<<BigInt(n))-1n;
function logicalMask(i) {
  const s = i>>>10 & 63, r = i>>>16 & 63;
  const len = 31-Math.clz32((i>>>16 & 64) | (~s & 63));
  if (len<0) return;
  const width = 1<<len;
  const word = lowBits((s & (width-1))+1)*(lowBits(64)/lowBits(width));
  return (word>>BigInt(r)) | (word<<BigInt(64-r));
}

// Local 0 is remaining fuel, 1..31 hold X0..X30. X31 reads as zero.
// Keep all locals i64, including NZCV. Wasm comparison results are i32.
const F=32, A=33, B=34, R=35, Addr=36, Next=37;
const get = k => [0x20,k], set = k => [0x21,k];
const reg64 = n => n===31 ? constant(0) : get(n+1);
const binary = (a,b,op)=>[...a,...b,op];
export function conditionCode(cond) {
  const bit = mask => [...get(F),...constant(mask),0x83,0x50,0x45];
  const equal = [...bit(8),...bit(1),0x46];
  const tests = [bit(4),bit(2),bit(8),bit(1),[...bit(2),...bit(4),0x45,0x71],
    equal,[...bit(4),0x45,...equal,0x71]];
  if ((cond&14)===14) return [0x41,1];
  return [...tests[(cond>>1)&7],...(cond&1 ? [0x45] : [])];
}

// Only bits 31, 24 and 4:0 select a predicate. Bits 23:5 are the
// displacement and are consumed separately by the branch target logic.
export function compareBranch(word) {
  const op=word>>>24;
  if ((op&0x7e)!==0x34) return;
  const test=[...reg64(word&31),...(word>>>31 ? [0x50] : [0xa7,0x45])];
  if (op&1) test.push(0x45);
  return test;
}

// Canonical B.cond predicates from formal/Conditions.lean. Keep the
// checker independent of the emitter's condition and immediate helpers.
const checkedNZCV = [
  [32,32,66,4,131,80,69],
  [32,32,66,4,131,80,69,69],
  [32,32,66,2,131,80,69],
  [32,32,66,2,131,80,69,69],
  [32,32,66,8,131,80,69],
  [32,32,66,8,131,80,69,69],
  [32,32,66,1,131,80,69],
  [32,32,66,1,131,80,69,69],
  [32,32,66,2,131,80,69,32,32,66,4,131,80,69,69,113],
  [32,32,66,2,131,80,69,32,32,66,4,131,80,69,69,113,69],
  [32,32,66,8,131,80,69,32,32,66,1,131,80,69,70],
  [32,32,66,8,131,80,69,32,32,66,1,131,80,69,70,69],
  [32,32,66,4,131,80,69,69,32,32,66,8,131,80,69,32,32,66,1,131,80,69,70,113],
  [32,32,66,4,131,80,69,69,32,32,66,8,131,80,69,32,32,66,1,131,80,69,70,113,69],
  [65,1],
  [65,1],
];

// All control-flow immediates are nonnegative and fit in 33 bits. Use
// exact Number arithmetic so that addresses above 2^31 stay positive.
function traceImmediate(n) {
  const out=[];
  while (n>=64) {
    out.push(128+n%128);
    n=Math.floor(n/128);
  }
  out.push(n);
  return out;
}

function expectedBranch(w,pc,next,j) {
  const op=w>>>24;
  if ((op&0x7c)===0x14) {
    const field=w%0x4000000;
    if (next!==pc+4*(field>=0x2000000 ? field-0x4000000 : field)) return false;
    return op<128 ? [] : [66,...traceImmediate(pc+4),33,31];
  }
  if (op!==0x54 && ![0x34,0x35,0xb4,0xb5].includes(op)) return;
  const imm=Math.floor(w/32)%524288;
  const jump=pc+4*(imm>=262144 ? imm-524288 : imm);
  if (next!==pc+4 && next!==jump) return false;
  if (jump===pc+4) return [];
  const r=w%32;
  const predicate=op===0x54 ? checkedNZCV[w%16] :
    [...(r===31 ? [66,0] : [32,r+1]),...(op<128 ? [167,69] : [80]),...(op%2 ? [69] : [])];
  const alternate=next===jump ? pc+4 : jump;
  return [...predicate,...(next===jump ? [69] : []),4,64,
    66,...traceImmediate(alternate),33,37,
    32,0,66,...traceImmediate(j+1),125,33,0,12,2,11];
}

// offsets[j] and offsets[j+1] locate the actual serialized fragment.
// Empty fragments are legal for a direct B or coincident successors.
export function checkTraceBranches(path,{bytes,words,offsets}) {
  const n=path.length;
  if (!n || n>512 || words.length!==n || offsets.length!==n+1) return false;
  const same=(at,expected)=>at>=0 && at+expected.length<=bytes.length &&
    expected.every((b,i)=>bytes[at+i]===b);
  const size=traceImmediate(n);
  const entry=[2,64,3,64,32,0,66,...size,84,13,1];
  if (!same(offsets[0]-entry.length,entry) ||
      !same(offsets[n],[32,0,66,...size,125,33,0,12,0,11,11])) return false;
  for (let j=0;j<n;j++) {
    const start=offsets[j], end=offsets[j+1];
    if (!Number.isInteger(start) || !Number.isInteger(end) || start>end) return false;
    const expected=expectedBranch(words[j],path[j],path[(j+1)%n],j);
    if (expected===false || (expected!==undefined &&
        (expected.length!==end-start || !same(start,expected)))) return false;
  }
  return true;
}

export function emitLoop(memory,path) {
  const mem = Buffer.from(memory.buffer);
  // Mode 5 records up to 512 guest instructions. Decline bad recordings
  // before reading any word. An unobserved side exit still goes through
  // the interpreter's fetch check when it resumes.
  if (!path.length || path.length>512 || path.some(pc=>!Number.isInteger(pc) ||
      pc<0x400000 || pc>mem.length-4 || (pc&3))) return;
  const head = path[0], min = Math.min(...path), end = Math.max(...path)+4;
  const words = path.map(pc=>mem.readUInt32LE(pc));
  const code = [], starts = [];
  function emit(...ops) { code.push(...ops.flat()); }
  function assign(d,value) { if (d!==31) emit(value,set(d+1)); }
  function charge(n) { emit(get(0),constant(n),0x7d,set(0)); }
  // Conditional exit out of the surrounding loop and block. Resume
  // exactly at next, charging only instructions which actually ran.
  function leaveIf(predicate,next,count) {
    emit(predicate,0x04,0x40,next,set(Next));
    charge(count);
    emit(0x0c,2,0x0b);
  }
  const contextAt = off=>address32(0x200000+off);
  for (let k=1;k<=31;k++) emit(contextAt((k-1)*8),0x29,3,0,set(k));
  emit(contextAt(768),0x35,2,0,set(F),constant(head),set(Next));
  emit(0x02,0x40,0x03,0x40,get(0),constant(path.length),0x54,0x0d,1);
  for (const [j,pc] of path.entries()) {
    starts.push(code.length);
    const i=words[j], op=i>>>24, size=i>>>30;
    const d=i&31, n=i>>>5&31, m=i>>>16&31, shift=i>>>10&63;
    const a=reg64(n), b=reg64(m);
    const target = path[j+1] ?? head;
    if ((op&0x7c)===0x14) {
      if (target!==pc+sx(i,26)*4) return;
      if (i>>>31) assign(30,constant(pc+4));
      continue;
    }
    const test=op===0x54 ? conditionCode(i) : compareBranch(i);
    if (test) {
      const jump=pc+sx(i>>>5,19)*4;
      if (target!==jump && target!==pc+4) return;
      if (jump===pc+4) continue; // Both outcomes follow the same path.
      if (target===jump) test.push(0x45);
      leaveIf(test,constant(target===jump ? pc+4 : jump),j+1);
      continue;
    }
    if (op===0xd6 && i!==0xd63f0380 &&
        [0xd61f0000,0xd63f0000,0xd65f0000].includes((i&~0x3e0)>>>0)) {
      // Retry indirect branches with an unexpected target in the decoder,
      // including its address check and optional link register write.
      leaveIf([...a,...constant(target),0x52],constant(pc),j);
      if (i&0x200000) assign(30,constant(pc+4));
      continue;
    }
    if (target!==pc+4) return;
    if (((op&63)===0x38 && !(i&0x200000)) || (op&63)===0x39) {
      const opc = i>>>22&3;
      if (opc>=2 && size+opc>4) return;
      const scaled = op&1;
      const mode = scaled ? 0 : shift&3;
      const delta = scaled ? (i>>>10&4095)<<size : sx(i>>>12,9);
      const adjusted = binary(a,constant(delta),0x7c);
      const writing = opc===0;
      if (mode&1 && n===31) return;
      emit(mode===1 ? a : adjusted,set(Addr));
      // Check the original i64 before truncation. A store into the
      // recorded instruction range returns to the interpreter first.
      const bad = [...get(Addr),...constant(0x400000),0x54,
        ...get(Addr),0x3f,0,0xad,...constant(16),0x86,...constant(1<<size),0x7d,0x56,0x72];
      if (writing) bad.push(...get(Addr),...constant(end),0x54,
        ...get(Addr),...constant(min-(1<<size)),0x56,0x71,0x72);
      leaveIf(bad,constant(pc),j);
      if (mode&1) assign(n,adjusted);
      emit(get(Addr),0xa7);
      if (writing) emit(reg64(d),[0x3c,0x3d,0x3e,0x37][size],0,0);
      else {
        // LDRSB/LDRSH to W sign-extend to i32, then zero-extend to X.
        const load = opc===3 ? [0x2c,0x2e][size] :
          opc===2 ? [0x30,0x32,0x34][size] : [0x31,0x33,0x35,0x29][size];
        emit(load,0,0,opc===3 ? [0xad] : [],d===31 ? [0x1a] : set(d+1));
      }
      continue;
    }
    if ((op&0x9f)===0x10) {
      assign(d,constant(pc+sx(i>>>5,19)*4+(i>>>29&3)));
      continue;
    }
    if (op===0x98) {
      const at=pc+sx(i>>>5,19)*4;
      if (at<0x400000 || at+4>mem.length) return;
      assign(d,[...address32(at),0x34,0,0]);
      continue;
    }
    if ([0xd2,0xf2,0x92].includes(op) && (i&0x800000)) {
      const by=BigInt((i>>>21&3)*16), part=BigInt(i>>>5&65535)<<by;
      assign(d,op===0xf2 ? [...reg64(d),...constant(~(65535n<<by)),0x83,...constant(part),0x84]
        : constant(op===0x92 ? ~part : part));
      continue;
    }
    if ((op&0x9f)===0x91 || ((op&0x9f)===0x8b && !(i&0xe0fc00))) {
      const rhs = op&16 ? constant((i>>>10&4095)<<((i>>>22&1)*12)) : b;
      const sub=!!(i&0x40000000);
      if (!(i&0x20000000)) assign(d,binary(a,rhs,sub ? 0x7d : 0x7c));
      else {
        emit(a,set(A),rhs,set(B),get(A),get(B),sub ? 0x7d : 0x7c,set(R));
        // N and Z, carry/no-borrow, then signed overflow.
        emit(get(R),constant(60),0x88,constant(8),0x83,get(R),0x50,0xad,constant(2),0x86,0x84,
          sub ? get(A) : get(R),sub ? get(B) : get(A),sub ? 0x5a : 0x54,0xad,constant(1),0x86,0x84,
          get(A),get(R),0x85,get(B),sub ? get(A) : get(R),0x85,0x83,constant(63),0x88,0x84,set(F));
        assign(d,get(R));
      }
      continue;
    }
    if ((op&0x9f)===0x8a || (op&0x9f)===0x92) {
      const type=i>>>29&3;
      if (!(op&16) && (i&0xe0fc00)) return;
      const mask=logicalMask(i);
      if ((op&16) && mask==null) return;
      const value=binary(a,op&16 ? constant(mask) : b,[0x83,0x84,0x85,0x83][type]);
      if (type===3) {
        emit(value,set(R),get(R),constant(60),0x88,constant(8),0x83,
          get(R),0x50,0xad,constant(2),0x86,0x84,set(F));
        assign(d,get(R));
      } else assign(d,value);
      continue;
    }
    if (op===0x9b && (i&0xe0fc00)===0xc07c00) {
      // UMULH. Split the cross terms so neither carry chain overflows i64.
      const lo = x=>[...x,0xa7,0xad];
      const hi = x=>binary(x,constant(32),0x88);
      const mul = (x,y)=>binary(x,y,0x7e);
      const add = (x,y)=>binary(x,y,0x7c);
      emit(add(hi(mul(lo(a),lo(b))),mul(hi(a),lo(b))),set(R));
      const carry = hi(add(lo(get(R)),mul(lo(a),hi(b))));
      assign(d,add(add(mul(hi(a),hi(b)),hi(get(R))),carry));
      continue;
    }
    if (op===0x9b && !(i&0xe00000)) {
      assign(d,[...reg64(shift&31),...a,...b,0x7e,shift>=32 ? 0x7d : 0x7c]);
      continue;
    }
    if (op===0x9a && (i&0xe00800)===0x800000) {
      assign(d,[...a,...b,...constant(shift&1),0x7c,...conditionCode(i>>>12),0x1b]);
      continue;
    }
    if (op===0x9a && (i&0xe00000)===0xc00000 && (shift===2 || shift===3)) {
      // Wasm division traps on zero and on signed MIN / -1. Use lazy
      // i64-result branches. Negation wraps for every signed divisor -1.
      const divide=shift===2 ? binary(a,b,0x80) :
        [...b,...constant(-1),0x51,0x04,0x7e,...constant(0),...a,0x7d,0x05,...a,...b,0x7f,0x0b];
      assign(d,[...b,0x50,0x04,0x7e,...constant(0),0x05,...divide,0x0b]);
      continue;
    }
    if (op===0x9a && (i&0xe00000)===0xc00000 && shift>=8 && shift<=11) {
      assign(d,binary(a,b,[0x86,0x88,0x87,0x8a][shift-8]));
      continue;
    }
    if (op===0xb3 || op===0xd3) {
      const r=i>>>16&63;
      const bits=shift>=r ? lowBits(shift-r+1) : lowBits(shift+1)<<BigInt(64-r);
      const part=[...a,...constant(r),0x8a,...constant(bits),0x83];
      assign(d,op===0xd3 ? part : [...reg64(d),...constant(~bits),0x83,...part,0x84]);
      continue;
    }
    if ((i>>>5)===(0xd53b4200>>>5)) { assign(d,binary(get(F),constant(28),0x86)); continue; }
    if ((i>>>5)===(0xd51b4200>>>5)) {
      emit(reg64(d),constant(28),0x88,constant(15),0x83,set(F));
      continue;
    }
    if (i===0xd503201f) continue;
    return;
  }
  starts.push(code.length);
  charge(path.length);
  emit(0x0c,0,0x0b,0x0b);
  for (let k=1;k<=31;k++) emit(contextAt((k-1)*8),get(k),0x37,3,0);
  emit(contextAt(768),get(F),0x3e,2,0,contextAt(776),get(Next),0x37,3,0,get(0),0x0b);
  const body = [1,37,0x7e,...code];
  const bytes = new Uint8Array([
    0,97,115,109,1,0,0,0,
    ...section(1,[1,0x60,1,0x7e,1,0x7e]),
    ...section(2,[1,1,101,1,109,2,0,0]), // e.m, imported memory
    ...section(3,[1,0]),...section(7,[1,1,102,0,0]),
    ...section(10,[1,...uleb(body.length),...body]),
  ]);
  const offsets=starts.map(p=>bytes.length-code.length+p);
  return {bytes,head,words,offsets};
}

// Each invocation is bounded to 512*1024 instructions. Recover the
// possible final instruction from its charge, independently of the Wasm
// emitter. A retry stops before instruction r. A conditional exit stops
// after r-1, or after the last instruction when the residue is zero.
export function traceReturn(path,words,fuel,left,pc) {
  const n=path.length;
  if (!n || n>512 || words.length!==n || fuel>BigInt(n*1024) || left<0n || left>fuel)
    return false;
  const spent=Number(fuel-left), r=spent%n;
  if (r===0 && left<BigInt(n) && pc===BigInt(path[0])) return true;

  const word=words[r], op=word>>>24;
  const indirect=[0xd61f0000,0xd63f0000,0xd65f0000].includes((word&~0x3e0)>>>0)
    && word!==0xd63f0380;
  const access=(op&63)===0x39 || ((op&63)===0x38 && !(word&0x200000));
  if ((indirect || access) && left>=BigInt(n-r) && pc===BigInt(path[r])) return true;

  const charged=r || n;
  if (spent<charged || left<BigInt(n-charged)) return false;
  const j=charged-1, branch=words[j], tag=branch>>>24;
  if (![0x54,0xb4,0xb5,0x34,0x35].includes(tag)) return false;
  const imm=(branch>>>5)&0x7ffff;
  const jump=path[j]+4*(imm>=0x40000 ? imm-0x80000 : imm);
  const fall=path[j]+4, observed=path[r];
  if (jump===fall || (observed!==jump && observed!==fall)) return false;
  return pc===BigInt(observed===jump ? fall : jump);
}

// A conditional branch leaves its inputs intact. A retry commits neither
// the instruction nor its writeback. In both cases use the returned
// context to check the decision independently of the emitted predicate.
function traceTaken(word,view) {
  if (word>>>24===0x54) {
    const flags=view.readUInt32LE(0x200000+768);
    const n=!!(flags&8), z=!!(flags&4), c=!!(flags&2), v=!!(flags&1);
    switch (word&15) {
      case 0: return z;
      case 1: return !z;
      case 2: return c;
      case 3: return !c;
      case 4: return n;
      case 5: return !n;
      case 6: return v;
      case 7: return !v;
      case 8: return c && !z;
      case 9: return !c || z;
      case 10: return n===v;
      case 11: return n!==v;
      case 12: return !z && n===v;
      case 13: return z || n!==v;
      default: return true;
    }
  }
  const r=word&31;
  const x=r===31 ? 0n : view.readBigUInt64LE(0x200000+8*r);
  const value=word>>>31 ? x : x&0xffffffffn;
  return word&0x1000000 ? value!==0n : value===0n;
}

function traceRetry(word,next,view,lo,hi) {
  const r=word>>>5&31;
  const base=r===31 ? 0n : view.readBigUInt64LE(0x200000+8*r);
  if (word>>>24===0xd6) return base!==BigInt(next);
  const width=1<<(word>>>30);
  const scaled=word&0x1000000;
  const post=!scaled && (word>>>10&3)===1;
  const immediate=word>>>12&511;
  const delta=scaled ? (word>>>10&4095)*width : immediate>=256 ? immediate-512 : immediate;
  const address=post ? base : BigInt.asUintN(64,base+BigInt(delta));
  if (address<0x400000n || address>BigInt(view.length-width)) return true;
  return (word>>>22&3)===0 && address<BigInt(hi) && address+BigInt(width)>BigInt(lo);
}

// Check the last charged conditional on either successor, including a
// full turn ending exactly at the guard. If the PC matches the recorded
// successor and a whole lap still fits at the last entry, it must be a
// genuine retry. A branch side exit cannot equal the recorded successor.
export function checkedTraceReturn(path,words,fuel,left,view,lo,hi) {
  const pc=view.readBigUInt64LE(0x200000+776);
  if (!traceReturn(path,words,fuel,left,pc)) return false;
  const n=path.length, spent=Number(fuel-left), r=spent%n;
  if (spent) {
    const j=(r || n)-1, word=words[j], op=word>>>24;
    if (op===0x54 || (op&0x7e)===0x34) {
      const field=word>>>5&0x7ffff;
      const delta=field>=0x40000 ? field-0x80000 : field;
      if (pc!==BigInt(path[j]+(traceTaken(word,view) ? delta*4 : 4))) return false;
    }
  }
  if (pc!==BigInt(path[r]) || (!r && left<BigInt(n))) return true;
  return traceRetry(words[r],path[r+1]??path[0],view,lo,hi);
}

export function compileLoop(memory,path) {
  // Keep the guarded addresses paired with the words used for compilation.
  path=Array.from(path);
  const emitted = emitLoop(memory,path);
  if (!emitted) return;
  if (!checkTraceBranches(path,emitted)) throw Error('invalid trace branch fragment');
  const {bytes,head,words} = emitted;
  const run = new WebAssembly.Instance(new WebAssembly.Module(bytes),{e:{m:memory}}).exports.f;
  if (process.env.RATTLE_TRACE) console.error('compiled loop',head.toString(16),path.length);
  // Return to V8 between chunks so a long first run can pick up optimized
  // machine code once tiering finishes. No guest operation crosses a chunk.
  const chunk = BigInt(path.length)*1024n;
  const lo=Math.min(...path), hi=Math.max(...path)+4;
  const compiled = fuel=>{
    const view = Buffer.from(memory.buffer);
    if (path.some((pc,j)=>view.readUInt32LE(pc)!==words[j])) return fuel;
    const invoke = grant=>{
      const left=run(grant);
      if (!checkedTraceReturn(path,words,grant,left,view,lo,hi)) throw Error('invalid trace exit');
      return left;
    };
    let left = fuel;
    while (left>chunk) {
      const remainder = invoke(chunk);
      left -= chunk-remainder;
      if (remainder || view.readBigUInt64LE(0x200000+776)!==BigInt(head)) return left;
    }
    left = invoke(left);
    if (process.env.RATTLE_TRACE && fuel-left>100000n)
      console.error('loop instructions',head.toString(16),Number(fuel-left));
    return left;
  };
  return Object.assign(compiled,{cost:path.length,misses:0});
}
