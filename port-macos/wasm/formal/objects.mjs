// SPDX-License-Identifier: Apache-2.0
// Narrow record witness for the fixed wordmath kit. Object and library
// names also occur in recipes and thunks. Require a function declaration,
// an exact code extent and the expected ordered Near relocations.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {brotliDecompressSync} from 'node:zlib';

function core(dist) {
  const manifest=JSON.parse(readFileSync(resolve(dist,'rattle.mjs'),'utf8')
    .match(/^const manifest = (.+);$/m)[1]);
  const parts=manifest.parts.map(({file},i)=>{
    assert.equal(file,'data'+i+'.mjs');
    return readFileSync(resolve(dist,file),'ascii').split('"')[1];
  });
  const kit=brotliDecompressSync(Buffer.from(parts.join(''),'base64'),{maxOutputLength:manifest.bytes});
  assert.equal(createHash('sha256').update(kit).digest('hex'),manifest.sha256);
  return kit.subarray(...manifest.ranges['core.object']);
}

function definition(object,name) {
  const entries=[];
  for(let p=object.indexOf(name);p!==-1;p=object.indexOf(name,p+1)) {
    if(p<10 || object[p-10]!==0 || object[p-1]!==name.length) continue;
    const k=p+name.length;
    const tag=k+4+object.readUInt32LE(k);
    if(object[tag]!==0) continue;
    const size=object.readUInt32LE(tag+1);
    const start=tag+5, end=start+size;
    assert.ok(size>0 && size%4===0 && end<object.length);
    entries.push({id:object.readBigUInt64LE(p-9),bytes:object.subarray(start,end),end});
  }
  assert.equal(entries.length,1,name);
  return entries[0];
}

const words=(bytes,start,n)=>Array.from({length:n},(_,j)=>bytes.readUInt32LE(start+4*j));
const wordBytes=xs=>{
  const buf=Buffer.alloc(xs.length*4);
  xs.forEach((x,i)=>buf.writeUInt32LE(x,4*i));
  return buf;
};

function check(object,library,symbols) {
  const caller=definition(object,'wordmath::product');
  const helper=definition(library,'core::num::unsigned::arithmetic::impl-u64::wrapping_mul');
  const [site,code]=symbols.product, [target,body]=symbols.helper;
  const offset=caller.end;
  assert.deepEqual([...object.subarray(offset,offset+7)],[2,48,0,0,0,0,3]);
  assert.deepEqual([...object.subarray(offset+8,offset+14)],[100,0,0,0,0,0]);
  const reference=object.readBigUInt64LE(offset+14);
  assert.equal(reference,helper.id);
  assert.deepEqual([...library.subarray(helper.end,helper.end+7)],[1,48,0,0,0,0,3]);
  assert.equal(library[helper.end+7],1);
  assert.equal(object[offset+7],1);
  for(const [record,linked,pc,isCaller] of [[caller,code,site,true],[helper,body,target,false]]) {
    const patch=Buffer.from(record.bytes);
    // Both have a stack-probe jump. Compare the full body, allowing
    // only this relocation and the caller's one checked call.
    assert.deepEqual(words(patch,32,5),[0x100000b0,0x98000071,0x8b110210,0xd61f0200,0]);
    const image=wordBytes(linked);
    const dest=pc+52+image.readInt32LE(48);
    assert.ok(dest%4===0 && dest-pc-32>=-(2**27) && dest-pc-32<2**27);
    assert.equal(dest,site+52+wordBytes(code).readInt32LE(48));
    patch.writeUInt32LE(0x14000000+(((dest-pc-32)/4)&0x3ffffff),32);
    patch.writeInt32LE(dest-pc-52,48);
    if(isCaller) {
      assert.deepEqual(words(patch,80,6),[0x100000d0,0x98000091,0x8b110211,0xf81f8c90,0xd61f0220,0]);
      patch.writeUInt32LE(0xf81f8c90,84);
      patch.writeUInt32LE(0x14000000+(((target-site-88)/4)&0x3ffffff),88);
      patch.writeInt32LE(target-site-104,100);
    }
    assert.deepEqual(patch,image);
  }
  assert.equal(helper.bytes.readUInt32LE(80),0x9b117c00);
  return [site+80,target,helper.id.toString(),reference.toString(),
    words(caller.bytes,80,6).join(','),code.slice(20,26).join(',')];
}

export function checkObjects(dist,object,symbols) {
  const library=core(dist);
  const result=check(object,library,symbols);
  // A signed helper has identical arithmetic. Its ID must still fail.
  const signed=definition(library,'core::num::signed::arithmetic::impl-i64::wrapping_mul');
  const changed=Buffer.from(object);
  changed.writeBigUInt64LE(signed.id,definition(object,'wordmath::product').end+14);
  assert.throws(()=>check(changed,library,symbols),assert.AssertionError);
  for(const [name,index] of [['product',22],['product',25],['helper',20]]) {
    const [pc,words]=symbols[name], bad=words.slice();
    bad[index]=(bad[index]^1)>>>0;
    assert.throws(()=>check(object,library,{...symbols,[name]:[pc,bad]}),assert.AssertionError);
  }
  console.log('near',...result);
}
