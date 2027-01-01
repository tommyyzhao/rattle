// SPDX-License-Identifier: Apache-2.0
// Generate source, independently of its extraction, evaluation and lowering.
export function corpus(seed=3911, extra=12) {
  if (!Number.isSafeInteger(seed) || seed<1 || seed>0xffffffff ||
      !Number.isInteger(extra) || extra<0 || extra>100) throw Error('bad corpus options');
  const next=()=>{seed^=seed<<13;seed^=seed>>>17;seed^=seed<<5;return seed>>>0;};
  const bodies=['a','b','a & b','a | b','a ^ b','a.wrapping_sub(b)','b.wrapping_sub(a)',
    'a.wrapping_add(b)','a.wrapping_mul(b)','a.wrapping_sub(b).wrapping_add(b)',
    'a.wrapping_add(18446744073709551615)','b.wrapping_mul(9223372036854775808)',
    'a.wrapping_add(64).wrapping_sub(63)'];
  for (let i=0;i<16;i++) {
    const [x,y,l,r]=[1,2,4,8].map(bit=>i&bit?'b':'a');
    bodies.push('if '+x+' < '+y+' { '+l+' } else { '+r+' }');
  }
  for (let i=0;i<extra;i++) {
    let body=next()&1?'a':'b';
    const count=i===0 ? 16 : 1+next()%9;
    for(let j=0;j<count;j++) {
      const op=['add','sub','mul'][next()%3];
      const arg=next()%3===0 ? String((BigInt(next())<<32n)|BigInt(next())) : next()&1?'a':'b';
      body+='.wrapping_'+op+'('+arg+')';
    }
    bodies.push(body);
  }
  const source=bodies.map((body,i)=>'#[inline(never)]\npub fn leaf_'+i+
    '(a: u64, b: u64) -> u64 { '+body+' }\n').join('\n');
  const edge=[0n,1n,2n,63n,64n,1n<<32n,(1n<<63n)-1n,1n<<63n,(1n<<64n)-1n];
  const cases=edge.flatMap(a=>edge.map(b=>[a,b,1]));
  for(let i=0;i<64;i++) cases.push([(BigInt(next())<<32n)|BigInt(next()),
    (BigInt(next())<<32n)|BigInt(next()),1]);
  cases.push([7n,13n,0],[3n,7n,2049]);
  return {source,cases,names:bodies.map((_,i)=>'leaf_'+i)};
}

// The real front end type-checks the whole crate. The direct path only
// consumes the pure exports. Keep the entry point outside its input.
export function driver(names) {
  return `
#[unconfined]
fn main() {
    let mut args = std::env::try_args().unwrap();
    args.next();
    let count: u64 = args.next().unwrap().parse().unwrap();
    for _ in 0..count {
        let a: u64 = args.next().unwrap().parse().unwrap();
        let b: u64 = args.next().unwrap().parse().unwrap();
        let n: u64 = args.next().unwrap().parse().unwrap();
${names.map(name=>`        {
            let mut x = a;
            for _ in 0..n { x = ${name}(x, b); }
            println!("{}", x);
        }`).join('\n')}
    }
}
`;
}
