// SPDX-License-Identifier: Apache-2.0
// Observe the host loop itself. vector.py checks the count and the actual
// copied bytes against the Lean model for every pair of these responses.
import {transferVector} from '../host.mjs';

const cases=[[0,-14],[3,-9],[3,0],[3,1],[3,2],[3,3]];
const rows=[];
for(const live of [false,true]) for(const a of cases) for(const b of cases) {
  const mem=Buffer.alloc(80);
  const entries=[a,b,[2,2]];
  entries.forEach(([size],i)=>{
    mem.writeBigUInt64LE(BigInt(64+i*4),16*i);
    mem.writeBigUInt64LE(BigInt(size),16*i+8);
    mem.set([1+i*4,2+i*4,3+i*4],64+i*4);
  });
  const bytes=[];
  const count=transferVector(mem,0,entries.length,live,(p,n)=>{
    const [size,result]=entries[(p-64)/4];
    if(size!==n || !n) throw Error('wrong entry');
    if(result>0) bytes.push(...mem.subarray(p,p+result));
    return result;
  });
  rows.push([count,bytes]);
}
console.log(JSON.stringify(rows));
