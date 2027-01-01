// SPDX-License-Identifier: Apache-2.0
// Exhaust the single-site mutation families for the exact direct fixture.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';

const image=readFileSync(process.argv[2]);
assert.equal(createHash('sha256').update(image).digest('hex'),
  '00411fdd1d7132ed1837e001dbb7519d4dd88d0cae7fb14cdcd1f5c38b38ec1f');
const specs={
  difference:(a,b)=>a-b, product:(a,b)=>a*b, larger:(a,b)=>a>b?a:b,
  double_plus:(a,b)=>2n*a+b, undo:a=>a, next_product:(a,b)=>a*(b+1n),
  minimum:(a,b)=>a<b?a:b, add_words:(a,b)=>a+b,
};
const names=Object.keys(specs);
const instantiate=bytes=>new WebAssembly.Instance(new WebAssembly.Module(bytes)).exports;
const original=instantiate(image);
const hi=1n<<63n;
const edges=[0n,1n,2n,3n,7n,31n,63n,64n,127n,255n,2n**32n-1n,2n**32n,
  hi-1n,hi,hi+1n,2n*hi-1n];
const pairs=edges.flatMap(a=>edges.map(b=>[a,b]));
const distinguishes=(exports,name,a,b)=>
  exports[name](a,b)!==BigInt.asIntN(64,specs[name](a,b));
for (const name of names)
  assert(!pairs.some(([a,b])=>distinguishes(original,name,a,b)),name);

const counts={export:0,local:0,arithmetic:0,signed:0};
// No one input can distinguish undo from both min and max, since undo
// returns a. Require that these two pairs distinguish every mutant.
const witnesses=[[3n,hi+7n],[hi+7n,3n]];
const independent=[[0n,1n],[2n*hi-1n,2n]];
function mutate(name,site,replacement,kind) {
  const bytes=Buffer.from(image);
  assert.notEqual(bytes[site],replacement);
  bytes[site]=replacement;
  const exports=instantiate(bytes);
  const caught=([a,b])=>distinguishes(exports,name,a,b);
  assert(pairs.some(caught),name+' at '+site+' to '+replacement);
  assert(witnesses.some(caught),name+' witness at '+site+' to '+replacement);
  assert(independent.some(caught),name+" independent witness at "+site);
  counts[kind]++;
}
// Single-byte sizes in this exact module. Skip the header, type and function sections.
let p=28;
assert.deepEqual([...image.subarray(p,p+3)],[7,91,8]);
p+=3;
for (const [idx,name] of names.entries()) {
  assert.equal(image[p++],name.length);
  assert.equal(image.toString('ascii',p,p+name.length),name);
  p+=name.length;
  assert.equal(image[p++],0);
  assert.equal(image[p],idx);
  for (let j=0;j<8;j++) if (j!==idx) mutate(name,p,j,'export');
  p++;
}
assert.deepEqual([...image.subarray(p,p+3)],[10,84,8]);
p+=3;
for (const name of names) {
  const size=image[p++], end=p+size-1;
  assert.equal(image[p++],0);
  while (p<end) {
    const op=image[p++];
    if (op===32) {
      mutate(name,p,image[p]^1,'local');
      p++;
    } else if (op===84) mutate(name,p-1,83,'signed');
    else if (op!==27) {
      assert([124,125,126].includes(op));
      for (const other of [124,125,126]) if (other!==op) mutate(name,p-1,other,'arithmetic');
    }
  }
  assert.equal(image[p++],11);
}
assert.equal(p,image.length);
assert.deepEqual(counts,{export:56,local:23,arithmetic:18,signed:2});
console.log(counts,'caught by two pairs',witnesses);
