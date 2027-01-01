// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import test from 'node:test';
import {objectChecksum,readObject} from './object.mjs';

const bytes=Buffer.of, join=(...parts)=>Buffer.concat(parts);
const u32=n=>{const b=Buffer.alloc(4); b.writeUInt32LE(n); return b;};
const u64=n=>{const b=Buffer.alloc(8); b.writeBigUInt64LE(BigInt(n)); return b;};
const sized=b=>join(u32(b.length),b);
const seal=b=>join(b,u64(objectChecksum(b)));
const name=Buffer.from('real');
const symbol=join(bytes(0),u64(42));
const fake=join(symbol,bytes(5),Buffer.from('decoy'),u32(0),bytes(0),sized(u32(777)),bytes(0));

// Produce internally checksummed variants so tests reach each independent
// consistency check, including the two representations of the directory.
function fixture({count=bytes(1),tail=bytes(0),place=0,kinds=1,last=1,
                  length=0,pageStart=0,changePageSum=false,gap=0,duplicate=false}={}) {
  const header=join(Buffer.from('rattle fixture object\n'),u64(10),seal(bytes(0,0)),seal(u32(128)));
  const fn=join(symbol,bytes(name.length),name,sized(fake),bytes(0),sized(u32(123)),tail);
  const block=seal(join(count,fn,duplicate?fn:bytes()));
  const sum=block.subarray(-8);
  const index=seal(join(bytes(0),sized(u64(block.length+length)),sized(sum)));
  const seq=join(block,Buffer.alloc(gap),index,seal(u32(index.length)));
  const page=join(u64(3),u64(pageStart),u64(block.length),sum);
  const extra=BigInt.asUintN(64,3n*objectChecksum(name)+objectChecksum(fake));
  const head=seal(join(sized(u64(42)),sized(join(u32(0),u32(last))),
    sized(join(u32(place),u32(kinds))),sized(u64(extra)),
    sized(join(u64(4),u64(objectChecksum(page)^BigInt(changePageSum)))),
    bytes(0,0,0,0),u64(seq.length),u32(0)));
  return join(header,seq,page,head,seal(u32(head.length)),seal(u32(head.length+page.length)));
}

test('only a parsed definition can supply code',()=>{
  const file=fixture();
  const result=readObject(file,['real']);
  assert.equal(result.functions.get('real').code.readUInt32LE(),123);
  assert.throws(()=>readObject(file,['decoy']),/missing function/);
  file[result.first+20]^=1;
  assert.throws(()=>readObject(file),/block checksum/);
  const valid=fixture();
  for(let i=0;i<valid.length;i++) assert.throws(()=>readObject(valid.subarray(0,i)));
});
test('sealed records still require canonical sizes and relocation extents',()=>{
  for(const [opts,reason] of [
    [{count:join(bytes(255),u32(1))},/compact length/],
    [{count:bytes(2),duplicate:true},/group declaration/],
    [{tail:join(bytes(1),u32(1),bytes(0),symbol)},/relocation extent/],
    [{tail:join(bytes(1),u32(0),bytes(14),symbol)},/relocation field/],
    [{tail:bytes(0,0)},/trailing bytes/],
    [{length:1},/block extent/],[{gap:1},/block coverage/],
  ]) assert.throws(()=>readObject(fixture(opts)),reason);
});
test('the lazy directory must agree with the sequential blocks',()=>{
  for(const [opts,reason] of [
    [{place:1},/directory key/],[{kinds:2},/directory key/],
    [{last:0},/bucket end/],[{pageStart:1},/page record/],
    [{changePageSum:true},/page checksum/],
  ]) assert.throws(()=>readObject(fixture(opts)),reason);
});
