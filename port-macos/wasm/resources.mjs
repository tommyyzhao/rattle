// SPDX-License-Identifier: Apache-2.0
// Encode the existing kit as JS modules for offline Node installations.
import {readFileSync as read, writeFileSync as write, mkdirSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {join} from 'node:path';
import {brotliCompressSync,constants} from 'node:zlib';

const [kit,out] = process.argv.slice(2);
mkdirSync(out);
const names = ['front','core.rti','core.rtc','std.rti','std.rtc',
  ...'core,os,access,heap,global,alloc,std'.split(',').map(s=>s+'.object')];
const index = {};
let bytes = 0;
const files = names.map(name=>{
  const data = read(join(kit,name));
  index[name] = [bytes, bytes+data.length];
  bytes += data.length;
  return data;
});
const kitBytes = Buffer.concat(files);
const sha256 = createHash('sha256').update(kitBytes).digest('hex');
const compressed = brotliCompressSync(kitBytes,{
  params:{[constants.BROTLI_PARAM_QUALITY]:5,[constants.BROTLI_PARAM_LGWIN]:23}
});
// The CLI concatenates Base64 before decoding. Only the last part may have padding.
const width = 3 * Math.ceil(compressed.length / (5 * 3));
for (let i=0; i<5; ++i) {
  const encoded = compressed.subarray(width*i,width*(i+1)).toString('base64');
  write(join(out,'data'+i+'.mjs'), '// Rattle compiler and library, part '+(i+1)+' of 5. Apache-2.0\nexport default "'+encoded+'";\n');
}
write(join(out,'index.json'),JSON.stringify({format:2,bytes,sha256,ranges:index}));
console.log(bytes,'bytes of kit, compressed to',compressed.length);
