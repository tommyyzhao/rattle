// SPDX-License-Identifier: Apache-2.0
// Standalone Node entry point for pure two-word library modules.
// The portable frontend implements the leaf subset of validate-leaves.py.
// Cross-check its terms against the native extractor before certification.
import {readFileSync,writeFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {createHash} from 'node:crypto';

const hash=bytes=>createHash('sha256').update(bytes).digest('hex');
const word=x=>BigInt.asUintN(64,x);
const ops={wrapping_add:'plus',wrapping_sub:'minus',wrapping_mul:'times'};
const bits={'&':'and_ab','|':'or_ab','^':'xor_ab'};
const reserved=new Set(('main ensures unconfined as break const continue crate else enum extern false fn for if impl in let loop match mod move mut pub ref return self static struct super trait true type unsafe use where while async await dyn abstract become box do final macro override priv typeof unsized virtual yield try gen').split(' '));

export function u64(text) {
  if (typeof text!=='string' || !/^(0|[1-9][0-9]{0,19})$/.test(text) || BigInt(text)>=1n<<64n)
    throw Error('expected a decimal u64');
  return BigInt(text);
}

export function parse(source) {
  if(typeof source!=='string' || source.length>262144) throw Error('expected at most 256 KiB of source');
  // Tokenize without skipping any unknown characters. No calls, attributes,
  // or trailing driver beyond the explicit grammar below.
  const token=/[a-zA-Z_][a-zA-Z_0-9]*|[0-9]+|->|[()[\]#{}:,.<&|^]/y;
  let at=0,t;
  function advance() {
    while (at<source.length && ' \r\n\t'.includes(source[at])) at++;
    if (at===source.length) { t=undefined; return; }
    token.lastIndex=at;
    const m=token.exec(source);
    if (!m) throw Error('unexpected character at '+at);
    t=m[0]; at=token.lastIndex;
  }
  function take(expected) {
    if (t===undefined || (expected!==undefined && expected!==t)) throw Error('expected '+(expected??'token')+' at '+at);
    const current=t; advance(); return current;
  }
  function arg() {
    if (t!=='a' && t!=='b') throw Error('expected a or b at '+at);
    return take()==='a' ? 'first' : 'second';
  }
  function expression() {
    if (t==='if') {
      take(); const x=arg(); take('<'); const y=arg();
      take('{'); const l=arg(); take('}'); take('else'); take('{'); const r=arg(); take('}');
      return ['choose',x,y,l,r];
    }
    let node=arg();
    if (node==='first' && Object.hasOwn(bits,t)) {
      const op=bits[take()]; take('b'); return op;
    }
    for (let i=0;t==='.';i++) {
      if (i>=16) throw Error('at most 16 wrapping operations');
      take(); const op=take();
      if (!Object.hasOwn(ops,op)) throw Error('unsupported word operation');
      take('(');
      const rhs=t==='a'||t==='b' ? arg() : ['literal',u64(take()).toString()];
      take(')'); node=[ops[op],node,rhs];
    }
    return node;
  }
  const leaves=new Map();
  advance();
  while (t!==undefined) {
    if (leaves.size>=256) throw Error('too many exports');
    for (const tok of ['#','[','inline','(','never',')',']','pub','fn']) take(tok);
    const name=take();
    if (!/^[a-z][a-z0-9_]{0,62}$/.test(name) || reserved.has(name) || leaves.has(name))
      throw Error('invalid or duplicate export '+name);
    for (const tok of ['(','a',':','u64',',','b',':','u64',')','->','u64','{']) take(tok);
    leaves.set(name,expression());
    take('}');
  }
  if (!leaves.size) throw Error('empty library');
  return leaves;
}

function term(node) {
  return typeof node==='string' ? node : '('+node.map(term).join(' ')+')';
}

// BigInt evaluator uses no Wasm instructions or generated code.
export function evaluate(node,a,b) {
  if(typeof a!=='bigint'||typeof b!=='bigint'||word(a)!==a||word(b)!==b) throw Error('invalid word');
  function value(e) {
    if(e==='first') return a;
    if(e==='second') return b;
    if(e==='and_ab') return a&b;
    if(e==='or_ab') return a|b;
    if(e==='xor_ab') return a^b;
    const [op,x,y,l,r]=e;
    if(op==='literal') return BigInt(x);
    if(op==='choose') return value(x)<value(y) ? value(l) : value(r);
    if(op==='plus') return word(value(x)+value(y));
    if(op==='minus') return word(value(x)-value(y));
    if(op==='times') return word(value(x)*value(y));
    throw Error('unknown expression');
  }
  return value(node);
}

function leb(n) {
  const bytes=[];
  while(n>=128) {bytes.push(128+n%128);n=Math.floor(n/128);}
  return [...bytes,n];
}
function sized(xs) {return [...leb(xs.length),...xs];}
function constant(text) {
  let n=BigInt.asIntN(64,BigInt(text));
  const bytes=[66];
  while (n < -64n || n > 63n) {
    bytes.push(Number(n&127n)|128); n>>=7n;
  }
  return [...bytes,Number(n&127n)];
}

function lower(node) {
  if(node==='first') return [32,0];
  if(node==='second') return [32,1];
  if(typeof node==='string') return [32,0,32,1,{and_ab:131,or_ab:132,xor_ab:133}[node]];
  const [op,x,y,l,r]=node;
  if(op==='literal') return constant(x);
  if(op==='choose') return [...lower(l),...lower(r),...lower(x),...lower(y),84,27];
  return [...lower(x),...lower(y),{plus:124,minus:125,times:126}[op]];
}

export function compileDirect(source) {
  const entries=[...parse(source)];
  const count=leb(entries.length);
  const exports=entries.flatMap(([name],i)=>[...sized([...Buffer.from(name)]),0,...leb(i)]);
  const code=entries.map(([,node])=>[...lower(node),11]);
  const bodies=code.flatMap(body=>sized([0,...body]));
  const wasm=Buffer.from([0,97,115,109,1,0,0,0,
    1,...sized([1,96,2,126,126,1,126]),
    3,...sized([...count,...entries.map(()=>0)]),
    7,...sized([...count,...exports]),10,...sized([...count,...bodies])]);
  const module=new WebAssembly.Module(wasm);
  if (WebAssembly.Module.imports(module).length) throw Error('unexpected import');
  return {wasm,module,code,sourceSha256:hash(source),wasmSha256:hash(wasm),
    terms:Object.fromEntries(entries.map(([name,node])=>[name,term(node)]))};
}

if (process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href) {
  const [mode,file,...args]=process.argv.slice(2);
  const source=readFileSync(file,'utf8');
  if (mode==='build' && args.length===1) {
    const {wasm,sourceSha256,wasmSha256,terms}=compileDirect(source);
    writeFileSync(args[0],wasm,{flag:'wx'});
    console.log(JSON.stringify({sourceSha256,wasmSha256,terms}));
  } else if (mode==='run' && args.length===3) {
    const [name,x,y]=args, a=u64(x), b=u64(y);
    const {module}=compileDirect(source);
    const exports=new WebAssembly.Instance(module).exports;
    if(!Object.hasOwn(exports,name)) throw Error('unknown export '+name);
    const result=word(exports[name](a,b));
    if(result!==evaluate(parse(source).get(name),a,b)) throw Error('direct and reference disagree');
    console.log(String(result));
  } else throw Error('usage: direct.mjs build library.rt output.wasm | run library.rt export a b');
}
