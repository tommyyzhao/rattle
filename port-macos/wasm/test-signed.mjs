// SPDX-License-Identifier: Apache-2.0
// Pull the native lead's exact checked-add fixture into the guest compiler.
import {strict as assert} from 'node:assert';
import {readFileSync} from 'node:fs';
import {join,resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import test from 'node:test';

const dist = resolve(process.env.RATTLE_DIST ?? '.');
const {createCompiler,runProgram} = await import(pathToFileURL(join(dist,'rattle.mjs')));
const native = readFileSync(new URL('../linux-arm64/dbm_witness.rt',import.meta.url),'utf8');
const leaf = native.match(/^#\[inline\(never\)\]\npub fn checked_add_i64\([^]*?^\}/m)?.[0];
assert(leaf,'missing native checked-add fixture');

test('native signed checked add across both overflow directions and mixed signs',()=>{
  const min=-(1n<<63n), max=(1n<<63n)-1n;
  const values=[min,min+1n,-2n,-1n,0n,1n,2n,max-1n,max];
  const pairs=values.flatMap(a=>values.map(b=>[a,b]));
  let seed=0x87f2409cbc54d31an;
  const next=()=>seed=BigInt.asIntN(64,seed*6364136223846793005n+1442695040888963407n);
  for(let i=0;i<128;i++) pairs.push([next(),next()]);
  const source=leaf+`
#[unconfined]
fn main() {
    let mut args = std::env::try_args().unwrap();
    args.next();
    while let Some(text) = args.next() {
        let a: i64 = text.parse().unwrap();
        let b: i64 = args.next().unwrap().parse().unwrap();
        match checked_add_i64(a,b) {
            Some(s) => println!("{}", s),
            None => println!("overflow"),
        }
    }
}`;
  const {wasm}=createCompiler()('main.rt',{'main.rt':source});
  const args=pairs.flat().map(String);
  const expected=pairs.map(([a,b])=>a+b<min || a+b>max ? 'overflow' : String(a+b));
  for (const fast of [true,false]) {
    const result=runProgram(wasm,{args,fast});
    assert.equal(result.code,0,result.stderr.toString());
    assert.deepEqual(result.stdout.toString().trimEnd().split('\n'),expected);
  }
});
