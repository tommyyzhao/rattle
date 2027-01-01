// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import test from 'node:test';
import {objectChecksum,readObject,readBodies,bindFunctions} from './object.mjs';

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

function bodies({id=42,label=name,tag=1,source=1,hint=0,duplicate=false,
                 linked=false,extra=bytes(),directory=0}={}) {
  const header=join(Buffer.from('rattle fixture bodies\n'),u64(10),seal(bytes(0,0)),seal(u32(128)));
  const row=join(u64(id),bytes(label.length),label,bytes(tag),tag?sized(fake):bytes(),
    bytes(source),source?join(sized(bytes(17)),bytes(hint,0,1,1),u32(11),u32(2),sized(fake)):bytes());
  const payload=join(bytes(linked?0:duplicate?2:1),linked?bytes():row,duplicate?row:bytes(),
    bytes(1),u64(99),bytes(1,65),sized(fake),bytes(1),u64(id),bytes(1,1,66),
    bytes(linked?1:0),linked?row:bytes(),extra);
  return join(header,seal(payload),seal(u32(directory)),seal(u32(directory)));
}

test('bind retained functions by definition ID and name, never by a packet substring',()=>{
  const object=fixture();
  for(const tag of [0,1]) {
    const {row,fn}=bindFunctions(bodies({tag}),object,['real']).get('real');
    assert.equal(row.id,fn.symbol.id);
    assert.deepEqual(row.source,bytes(17));
    assert.equal(fn.code.readUInt32LE(),123);
  }
  for(const options of [{id:43},{label:Buffer.from('fake')},{duplicate:true},{linked:true},{source:0}])
    assert.throws(()=>bindFunctions(bodies(options),object,['real']),/body identity/);
});

test('read full body framing, including options, declarations and checksummed footers',()=>{
  const good=bodies();
  for(let i=0;i<good.length;i++) assert.throws(()=>readBodies(good.subarray(0,i)));
  for(const options of [{tag:2},{source:2},{hint:2},{extra:bytes(1)},{directory:1}])
    assert.throws(()=>readBodies(bodies(options)),/invalid object/);
  good[good.length-33]^=1;
  assert.throws(()=>readBodies(good),/bodies checksum/);
});
