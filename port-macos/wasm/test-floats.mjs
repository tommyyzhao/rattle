// SPDX-License-Identifier: Apache-2.0
// Compare all output bits to a second, native build. For mul_add, also use
// small cancellation witnesses with a known exact (nonzero) answer.
import {readFileSync} from 'node:fs';
import {spawnSync} from 'node:child_process';
import {pathToFileURL} from 'node:url';
import {resolve} from 'node:path';
import assert from 'node:assert/strict';

const [cli,file,native] = process.argv.slice(2);
const {runProgram} = await import(pathToFileURL(resolve(cli)));
const app = readFileSync(file);
const data = new DataView(new ArrayBuffer(8));
function bits(x) {
  data.setFloat64(0,x);
  return String(data.getBigUint64(0));
}
function single(x) {
  data.setFloat32(0,x);
  return String(data.getUint32(0));
}

let state = 20261230;
function number() {
  state = (Math.imul(state,1664525) + 1013904223) >>> 0;
  return (state-2147483648) / 262144;
}
const cases = [
  [1+2**-27,1-2**-27,-1],
  [1+2**-13,1-2**-13,-1],
  [0,1,0],[-0,-1,-0],[Number.MIN_VALUE,2,1],[2**-145,-3.75,2**-149],
  [2.5,2.5,-2.5],[-3.5,3.5,-4.5],[3.5,2.25,1.75],[2**24+1,0.125,1],
];
for (let i=0;i<64;i++) cases.push([number(),number() || 1,number()]);
for (const [i,values] of cases.entries()) {
  const args = values.map(bits);
  const want = spawnSync(resolve(native),args,{encoding:'utf8',timeout:5000});
  assert.equal(want.status,0,want.stderr);
  const got = runProgram(app,{args});
  assert.equal(got.code,0,got.stderr.toString());
  const stdout = got.stdout.toString();
  assert.equal(stdout,want.stdout,'case '+i+' for '+values);
  const fields = stdout.trim().split(/\s+/);
  assert.equal(fields.length,16);
  if (i === 0) assert.equal(fields[9],bits(-(2**-54)));
  if (i === 1) assert.equal(fields[13],single(-(2**-26)));
}
console.log(cases.length,'floating-point cases matched native ARM64');
