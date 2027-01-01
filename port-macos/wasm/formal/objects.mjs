// SPDX-License-Identifier: Apache-2.0
// Narrow record witness for the fixed wordmath kit. Object and library
// names also occur in recipes and thunks. Require a function declaration,
// an exact code extent and the expected ordered Near relocations.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {brotliDecompressSync} from 'node:zlib';

import {readObject,bindFunctions,objectChecksum,stageHeader} from '../object.mjs';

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

const words=(bytes,start,n)=>Array.from({length:n},(_,j)=>bytes.readUInt32LE(start+4*j));
const wordBytes=xs=>{
  const buf=Buffer.alloc(xs.length*4);
  xs.forEach((x,i)=>buf.writeUInt32LE(x,4*i));
  return buf;
};

function check(caller,helper,symbols) {
  const [site,code]=symbols.product, [target,body]=symbols.helper;
  for(const record of [caller,helper]) {
    const probe=record.relocations[0];
    assert.deepEqual([probe.offset,probe.field,probe.target],[48,0,{kind:3,runtime:1,arg:undefined}]);
  }
  assert.equal(helper.relocations.length,1);
  assert.equal(caller.relocations.length,2);
  const call=caller.relocations[1];
  assert.deepEqual([call.offset,call.field,call.target],[100,0,helper.symbol]);
  const reference=call.target.id;
  for(const [record,linked,pc,isCaller] of [[caller,code,site,true],[helper,body,target,false]]) {
    const patch=Buffer.from(record.code);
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
  assert.equal(helper.code.readUInt32LE(80),0x9b117c00);
  return [site+80,target,helper.symbol.id.toString(),reference.toString(),
    words(caller.code,80,6).join(','),code.slice(20,26).join(',')];
}

export function checkObjects(dist,object,symbols,bodies) {
  const name='wordmath::product';
  const unsignedName='core::num::unsigned::arithmetic::impl-u64::wrapping_mul';
  const signedName='core::num::signed::arithmetic::impl-i64::wrapping_mul';
  const coreBytes=core(dist);
  const subName=unsignedName.replace('wrapping_mul','wrapping_sub');
  const library=readObject(coreBytes,[unsignedName,signedName,subName]).functions;
  const helper=library.get(unsignedName), signed=library.get(signedName);
  const wanted=['difference','product','larger','main'].map(n=>'wordmath::'+n);
  const bindings=bindFunctions(bodies,object,wanted);
  const {row,fn:caller}=bindings.get(name);
  // Recompute the envelope after changing the actual stored ID. Leave
  // the name, version table, dependencies and packed function intact.
  const forged=Buffer.from(bodies), first=stageHeader(bodies,'bodies').offset+12;
  forged[row.bytes.byteOffset-bodies.byteOffset]^=1;
  forged.writeBigUInt64LE(objectChecksum(forged.subarray(first,-32)),forged.length-32);
  assert.throws(()=>bindFunctions(forged,object,wanted),/body identity/);
  // Insert a second definition at the first row boundary. Give it a new
  // name or ID independently to test both uniqueness conditions.
  const insert=extra=>{
    assert.equal(bodies[first],8);
    const more=Buffer.concat([bodies.subarray(0,first),Buffer.of(9),extra,bodies.subarray(first+1)]);
    more.writeBigUInt64LE(objectChecksum(more.subarray(first,-32)),more.length-32);
    return more;
  };
  for(const at of [0,9]) {
    const duplicate=Buffer.from(row.bytes);
    duplicate[at]^=1;
    assert.throws(()=>bindFunctions(insert(duplicate),object,[name]),/body identity/);
  }
  // A complete definition inside an unrelated signature is not a row.
  const size=Buffer.alloc(4);
  size.writeUInt32LE(row.bytes.length);
  const decoy=Buffer.concat([Buffer.alloc(8),Buffer.of(1,65,1),size,row.bytes,Buffer.of(0)]);
  assert.deepEqual(bindFunctions(insert(decoy),object,[name]).get(name).row.bytes,row.bytes);
  console.log('bodies',bodies.toString('base64'));
  console.log('definition',row.bytes.toString('hex'));
  const result=check(caller,helper,symbols);
  const [probe,call]=caller.relocations;
  const changed=Buffer.from(object);
  changed.writeBigUInt64LE(signed.symbol.id,caller.block+call.targetAt+1);
  assert.throws(()=>readObject(changed,[name]),/block checksum/);
  // Also test identity independently of the checksum: signed and unsigned
  // multiplication have the same low word.
  const wrong={...caller,relocations:[probe,{...call,target:signed.symbol}]};
  assert.throws(()=>check(wrong,helper,symbols),assert.AssertionError);
  for(const [name,index] of [['product',22],['product',25],['helper',20]]) {
    const [pc,words]=symbols[name], bad=words.slice();
    bad[index]=(bad[index]^1)>>>0;
    assert.throws(()=>check(caller,helper,{...symbols,[name]:[pc,bad]}),assert.AssertionError);
  }
  console.log('near',...result);
  // Return original declaration bytes through the final Near target.
  // The Lean reader recovers names, code and IDs from these bytes.
  const raw=(file,record,width)=>{
    const start=record.encodedSymbol.byteOffset;
    const end=record.block+record.relocations.at(-1).targetAt+width;
    return file.subarray(start-file.byteOffset,end).toString('hex');
  };
  const sub=library.get(subName);
  assert.equal(sub.relocations.length,1);
  console.log('subtract-helper',sub.symbol.id.toString(),raw(coreBytes,sub,2));
  console.log('records',raw(object,caller,9),raw(coreBytes,helper,2));
}
