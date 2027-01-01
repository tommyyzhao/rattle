// SPDX-License-Identifier: Apache-2.0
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

// Independent reader for the single-function, single-memory trace ABI.
// Each match advances one cursor. No delimiter searches, offsets from
// the producer or reads beyond the declared function are needed.
const traceHeader=[0,97,115,109,1,0,0,0,1,6,1,96,1,126,1,126,
  2,8,1,1,101,1,109,2,0,0,3,2,1,0,7,5,1,1,102,0,0,10];

function signedBytes(value,bits=64) {
  let x=BigInt.asIntN(bits,BigInt(value));
  const result=[];
  for (;;) {
    const digit=Number(x&127n);
    x=(x-BigInt(digit))/128n;
    if ((x===0n && digit<64) || (x===-1n && digit>=64)) return [...result,digit];
    result.push(128+digit);
  }
}
const immediate=x=>[66,...signedBytes(x)];
const source=r=>r===31 ? [66,0] : [32,r+1];
const literalAddress=p=>[65,...signedBytes(p,32)];

// Replicate the element bit by bit in its rotated position.
function maskValue(w) {
  const s=w>>>10&63, rotation=w>>>16&63;
  let size=64;
  const pattern=(w>>>16&64)|(63-s);
  while (size && !(size&pattern)) size>>=1;
  if (!size) return;
  let value=0n;
  for(let bit=0;bit<64;bit++)
    if ((bit+rotation)%size<=s%size) value|=1n<<BigInt(bit);
  return value;
}

const mismatch=Symbol('trace mismatch');
export function readTrace(path,words,bytes,memorySize=2**32) {
  if (!path.length || path.length>512 || words.length!==path.length) return;
  if (!Number.isInteger(memorySize) || memorySize>2**32 ||
      path.some(pc=>!Number.isInteger(pc) || pc<0x400000 || pc>memorySize-4 || pc%4)) return;
  let at=0;
  function byte(b) {
    if (bytes[at++]!==b) throw mismatch;
  }
  function match(...parts) {
    for(const p of parts) {
      if (typeof p==='number') byte(p);
      else for(const b of p) byte(b);
    }
  }
  function lengthToEnd() {
    let value=0;
    for(let k=0;k<5;k++) {
      const b=bytes[at++];
      value+=(b&127)*128**k;
      if (b<128) {
        if ((k && !b) || value>0xffffffff || value!==bytes.length-at) throw mismatch;
        return;
      }
    }
    throw mismatch;
  }
  const offsets=[];
  const lo=Math.min(...path), hi=Math.max(...path)+4;
  const size=traceImmediate(path.length);
  try {
    match(traceHeader);
    lengthToEnd();
    byte(1);
    lengthToEnd();
    match(1,37,126);
    for(let r=0;r<31;r++) match(literalAddress(0x200000+8*r),41,3,0,33,r+1);
    match(literalAddress(0x200300),53,2,0,33,32,immediate(path[0]),33,37,
      2,64,3,64,32,0,66,size,84,13,1);
    for(let j=0;j<path.length;j++) {
      const w=words[j], pc=path[j], next=path[(j+1)%path.length];
      if (!Number.isInteger(w) || w<0 || w>0xffffffff) return;
      offsets.push(at);
      const branch=expectedBranch(w,pc,next,j);
      if (branch===false) return;
      if (branch!==undefined) match(branch);
      else readInstruction(match,w,pc,next,j,lo,hi,memorySize);
    }
    offsets.push(at);
    match(32,0,66,size,125,33,0,12,0,11,11);
    for(let r=0;r<31;r++) match(literalAddress(0x200000+8*r),32,r+1,55,3,0);
    match(literalAddress(0x200300),32,32,62,2,0,
      literalAddress(0x200308),32,37,55,3,0,32,0,11);
    if (at===bytes.length) return offsets;
  } catch (error) {
    if (error!==mismatch) throw error;
  }
}

function readInstruction(match,w,pc,next,j,lo,hi,memorySize) {
  const top=w>>>24, d=w&31, n=w>>>5&31, m=w>>>16&31, sub=w>>>10&63;
  const a=source(n), b=source(m);
  const write=(...expr)=>{ if (d<31) match(...expr,33,d+1); };
  const retry=()=>match(4,64,immediate(pc),33,37,32,0,immediate(j),125,33,0,12,2,11);
  if (top===0xd6) {
    const op=w-n*32;
    if (w===0xd63f0380 || ![0xd61f0000,0xd63f0000,0xd65f0000].includes(op)) throw mismatch;
    match(a,immediate(next),82);
    retry();
    if (op===0xd63f0000) match(immediate(pc+4),33,31);
    return;
  }
  if (next!==pc+4) throw mismatch;
  if (top%64===56 || top%64===57) {
    const scaled=top%2, mode=scaled?0:sub%4, kind=w>>>22&3;
    const width=2**(w>>>30);
    if ((!scaled && (w&0x200000)) || (mode%2 && n===31)) throw mismatch;
    const field=w>>>12&511;
    const delta=scaled ? (w>>>10&4095)*width : field>=256 ? field-512 : field;
    const adjusted=[...a,...immediate(delta),124];
    match(mode===1?a:adjusted,33,36,32,36,66,traceImmediate(0x400000),84,
      32,36,63,0,173,66,16,134,immediate(width),125,86,114);
    if (!kind) match(32,36,immediate(hi),84,32,36,immediate(lo-width),86,113,114);
    retry();
    if (mode%2) match(adjusted,33,n+1);
    match(32,36,167);
    const op=[[60,61,62,55],[49,51,53,41],[48,50,52],[44,46]][kind][w>>>30];
    if (op===undefined) throw mismatch;
    if (!kind) match(source(d),op,0,0);
    else match(op,0,0,kind===3?[173]:[],d===31?[26]:[33,d+1]);
    return;
  }
  const high=w>>>5&0x7ffff;
  const relative=pc+4*(high>=0x40000?high-0x80000:high);
  if ([0x10,0x30,0x50,0x70].includes(top)) return write(immediate(relative+(top>>>5)));
  if (top===0x98) {
    if (relative<0x400000 || relative>memorySize-4) throw mismatch;
    return write(literalAddress(relative),52,0,0);
  }
  if ([0xd2,0xf2,0x92].includes(top) && (w&0x800000)) {
    const factor=1n<<BigInt(16*(w>>>21&3));
    const value=factor*BigInt(w>>>5&65535);
    if (top===0xf2) return write(source(d),immediate(-1n-65535n*factor),131,immediate(value),132);
    return write(immediate(top===0xd2?value:-1n-value));
  }
  if ([0x91,0xb1,0xd1,0xf1,0x8b,0xab,0xcb,0xeb].includes(top)) {
    const imm=top%32===17;
    if (!imm && (w&0xe0fc00)) throw mismatch;
    const rhs=imm?immediate((w>>>10&4095)*(w&0x400000?4096:1)):b;
    const minus=top>=0xc0, op=minus?125:124;
    if (!(top&32)) return write(a,rhs,op);
    match(a,33,33,rhs,33,34,32,33,32,34,op,33,35,
      32,35,66,60,136,66,8,131,32,35,80,173,66,2,134,132,
      minus?[32,33,32,34,90]:[32,35,32,33,84],173,66,1,134,132,
      32,33,32,35,133,32,34,32,minus?33:35,133,131,66,63,136,132,33,32);
    return write(32,35);
  }
  if ([0x8a,0xaa,0xca,0xea,0x92,0xb2,0xd2,0xf2].includes(top)) {
    const kind=top>>>5&3, imm=top%32===18;
    if (!imm && (w&0xe0fc00)) throw mismatch;
    const mask=imm?maskValue(w):0n;
    if (mask===undefined) throw mismatch;
    const rhs=imm?immediate(mask):b;
    if (kind!==3) return write(a,rhs,131+kind);
    match(a,rhs,131,33,35,32,35,66,60,136,66,8,131,32,35,80,173,66,2,134,132,33,32);
    return write(32,35);
  }
  if (top===0x9b) {
    if ((w&0xe00000)===0) return write(source(sub%32),a,b,126,sub<32?124:125);
    if ((w&0xe0fc00)!==0xc07c00) throw mismatch;
    const upper=[66,32,136], lower=[167,173];
    match(a,lower,b,lower,126,upper,a,upper,b,lower,126,124,33,35);
    return write(a,upper,b,upper,126,32,35,upper,124,
      32,35,lower,a,lower,b,upper,126,124,upper,124);
  }
  if (top===0x9a) {
    if ((w&0xe00800)===0x800000)
      return write(a,b,66,sub%2,124,checkedNZCV[sub>>>2],27);
    if ((w&0xe00000)!==0xc00000) throw mismatch;
    if (sub===2 || sub===3) {
      const divide=sub===2?[...a,...b,128]:
        [...b,66,127,81,4,126,66,0,...a,125,5,...a,...b,127,11];
      return write(b,80,4,126,66,0,5,divide,11);
    }
    if (sub>=8 && sub<=11) return write(a,b,[134,136,135,138][sub-8]);
    throw mismatch;
  }
  if (top===0xb3 || top===0xd3) {
    const rot=w>>>16&63;
    const first=rot>sub?64-rot:0;
    const count=rot>sub?sub+1:sub-rot+1;
    const mask=((2n**BigInt(count))-1n)<<BigInt(first);
    const field=[...a,...immediate(rot),138,...immediate(mask),131];
    if (top===0xb3) return write(source(d),immediate(-1n-mask),131,field,132);
    return write(field);
  }
  if (w-d===0xd53b4200) return write(32,32,66,28,134);
  if (w-d===0xd51b4200) return match(source(d),66,28,136,66,15,131,33,32);
  if (w!==0xd503201f) throw mismatch;
}
