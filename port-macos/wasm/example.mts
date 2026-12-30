// SPDX-License-Identifier: Apache-2.0
// Place this file next to rattle.mjs and rattle.d.mts.
import {createWorker} from './rattle.mjs';
import type {Sources} from './rattle.mjs';

const files: Sources = {
  'main.rt': `mod values;
#[unconfined]
fn main() {
    let mut args = std::env::try_args().unwrap();
    args.next();
    let n: u64 = args.next().unwrap().parse().unwrap();
    println!("{}", values::double(n));
}`,
  'values.rt': 'pub fn double(n: u64) -> u64 { n.wrapping_add(n) }',
};

const worker = createWorker();
try {
  const {wasm} = await worker.compile('main.rt',files);
  for (const n of [0n, 21n, 2n**64n-1n]) {
    const result = await worker.run(wasm,{args:[String(n)],timeout:10_000});
    const text = new TextDecoder().decode(result.stdout);
    if (result.code !== 0 || text !== String(BigInt.asUintN(64,2n*n))+'\n')
      throw Error('unexpected output for '+n);
    console.log(n+' doubled is '+text.trim());
  }
} finally {
  await worker.close();
}
