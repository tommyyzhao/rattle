// SPDX-License-Identifier: Apache-2.0
// compiler/encoding/src/checksum.rt.
// The opaque version values themselves are compared byte for byte.
export function objectChecksum(payload) {
  const initial=0x8f3ad52c69e41b7dn;
  const word=x=>BigInt.asUintN(64,x);
  const mix=(state,value)=>{
    const v=state^word(value*0xd6b14c937e25a8f7n);
    return word(((v<<29n)|(v>>35n))*initial);
  };
  const padded=Buffer.alloc(payload.length+32-payload.length%32);
  payload.copy(padded);
  const lanes=Array(4).fill(initial);
  for(let i=0;i<padded.length;i+=8) {
    const lane=(i/8)%4;
    lanes[lane]=mix(lanes[lane],padded.readBigUInt64LE(i));
  }
  return lanes.reduce(mix,BigInt(payload.length));
}

// cli/header and backend/link/versions encode two lists of (Name,u64).
// Keep names as bytes. Lengths use one byte or 255 followed by a u32.
export function stageHeader(bytes,kind) {
  const end=bytes.indexOf(10);
  if(end<0 || end+9>bytes.length) throw Error('missing '+kind+' header');
  const match=/^rattle ([^ ]+) ([^ ]+)$/.exec(bytes.toString('latin1',0,end));
  if(!match || match[2]!==kind) throw Error('wrong compiler stage '+kind);
  const size=Number(bytes.readBigUInt64LE(end+1));
  if(size<10 || size>=bytes.length-end-9) throw Error('bad versions length');
  const body=bytes.subarray(end+9,end+9+size-8);
  if(objectChecksum(body)!==bytes.readBigUInt64LE(end+9+body.length))
    throw Error('bad versions checksum');
  let at=0;
  function length() {
    const tag=body.readUInt8(at++);
    if(tag<255) return tag;
    const n=body.readUInt32LE(at);
    at+=4;
    if(n<255) throw Error('noncanonical version length');
    return n;
  }
  function list() {
    const rows=[];
    const count=length();
    for(let i=0;i<count;i++) {
      const n=length();
      if(at+n+8>body.length) throw Error('truncated version');
      rows.push(body.toString('hex',at,at+n+8));
      at+=n+8;
    }
    return rows;
  }
  const own=list(),used=list();
  if(at!==body.length) throw Error('trailing version bytes');
  const offset=end+9+size;
  const limits=checkedPayload(bytes.subarray(offset,offset+12),'limits');
  requireObject(limits.length===4,'limits size');
  return {compiler:match[1],own,used,offset,depth:limits.readUInt32LE()};
}

// backend/object/src/file.rt and stored/listing.rt. The file has a
// sequential representation followed by a separate lazy lookup index.
// Resolve definitions only in the sequential blocks.
function requireObject(ok,part) {
  if(!ok) throw Error('invalid object '+part);
}

function checkedPayload(data,part) {
  requireObject(data.length>=8,part+' length');
  const payload=data.subarray(0,-8);
  requireObject(objectChecksum(payload)===data.readBigUInt64LE(payload.length),part+' checksum');
  return payload;
}

class ObjectCursor {
  constructor(bytes) { this.bytes=bytes; this.pos=0; }
  take(n) {
    requireObject(Number.isSafeInteger(n) && n>=0 && n<=this.bytes.length-this.pos,'record length');
    const start=this.pos;
    this.pos+=n;
    return this.bytes.subarray(start,this.pos);
  }
  byte() { return this.take(1)[0]; }
  u32() { return this.take(4).readUInt32LE(); }
  u64() { return this.take(8).readBigUInt64LE(); }
  count() {
    const tag=this.byte();
    if(tag<255) return tag;
    const n=this.u32();
    requireObject(n>=255,'compact length');
    return n;
  }
  string() { return this.take(this.u32()); }
  finish() { requireObject(this.pos===this.bytes.length,'trailing bytes'); }
  symbol() {
    const kind=this.byte();
    requireObject(kind<=8,'symbol');
    if(kind===3) {
      const runtime=this.byte();
      requireObject(runtime<=16,'runtime');
      const arg=runtime===9?this.u64():runtime===10?this.byte():undefined;
      return {kind,runtime,arg};
    }
    if(kind===4) {
      const marker=this.byte();
      requireObject(marker<=6,'marker');
      return {kind,marker};
    }
    return {kind,id:this.u64()};
  }
  declaration() {
    const at=this.pos, symbol=this.symbol(), encodedSymbol=this.bytes.subarray(at,this.pos);
    const name=this.take(this.count());
    const iface=this.string();
    return {symbol,encodedSymbol,name,iface};
  }
  relocation(length) {
    const offset=this.u32(), field=this.byte();
    requireObject(field<=13,'relocation field');
    const width=field===5 || field===7 ? 7 : 4;
    requireObject(offset+width<=length,'relocation extent');
    if(field===5 || field===10 || field===11) this.byte();
    if(field===6 || field===7 || field===12 || field===13) this.u32();
    const targetAt=this.pos;
    return {offset,field,targetAt,target:this.symbol()};
  }
  definition(targets) {
    const declaration=this.declaration(), tag=this.byte();
    if(tag===0) {
      const code=this.string(), relocations=[];
      for(let i=this.count();i>0;i--) relocations.push(this.relocation(code.length));
      for(const {target} of relocations) if(target.id!==undefined) targets.add(target.id);
      return {...declaration,tag,code,relocations};
    }
    if(tag===1 || tag===2) {
      // A rope of initialized runs and zero counts, followed by pointers.
      for(let i=this.count();i>0;i--) { this.take(Number(this.u64())); this.u64(); }
      for(let i=this.count();i>0;i--) {
        this.u64();
        const target=this.symbol();
        if(target.id!==undefined) targets.add(target.id);
        this.u64();
      }
      this.u64();
    } else {
      requireObject(tag<=5,'definition tag');
      this.take(16);
    }
    return {...declaration,tag};
  }
}

// Lengths in the last 24 bytes and at the end of the listing head
// count backwards. Never let a negative offset wrap from the buffer end.
export function readObject(file,names=[]) {
  const header=stageHeader(file,'object');
  const first=header.offset+12, footer=file.length-24;
  requireObject(footer>=first,'footer');
  const number=p=>checkedPayload(file.subarray(p,p+12),'length').readUInt32LE();
  const head=footer-number(footer), listing=footer-number(footer+12);
  requireObject(first<=listing && listing<=head && head<=footer-20,'listing range');
  const info=checkedPayload(file.subarray(head,footer),'listing');
  const front=info.readBigUInt64LE(info.length-12), declared=info.readUInt32LE(info.length-4);
  requireObject(front===BigInt(listing-first) && declared<=head-listing,'listing lengths');
  requireObject(listing-first>=12,'index footer');
  const index=listing-12-number(listing-12);
  requireObject(index>=first,'index range');
  const cursor=new ObjectCursor(checkedPayload(file.subarray(index,listing-12),'index'));
  const imports=cursor.count();
  const declarations=[];
  const importsStart=cursor.pos;
  for(let i=0;i<imports;i++) {
    const start=cursor.pos-importsStart;
    const record=cursor.declaration();
    declarations.push({record,start,end:cursor.pos-importsStart});
  }
  requireObject(cursor.bytes.subarray(importsStart,cursor.pos).equals(
    file.subarray(listing,listing+declared)),'import copies');
  const sizes=cursor.string(), sums=cursor.string();
  cursor.finish();
  requireObject(sizes.length===sums.length && sizes.length%8===0,'block tables');
  const wanted=new Map(names.map(name=>[Buffer.from(name).toString('hex'),name]));
  const functions=new Map();
  const groups=[];
  let start=first, definitions=0;
  for(let at=0;at<sizes.length;at+=8) {
    const len=Number(sizes.readBigUInt64LE(at));
    requireObject(len>=9 && len<=index-start,'block extent');
    const end=start+len;
    requireObject(file.readBigUInt64LE(end-8)===sums.readBigUInt64LE(at),'block checksum table');
    const block=new ObjectCursor(checkedPayload(file.subarray(start,end),'block'));
    const count=block.count();
    requireObject(count>0 && count<=9,'group size');
    const targets=new Set();
    let item, kinds=0;
    for(let i=0;i<count;i++) {
      const record=block.definition(targets);
      if(i===0) item=record;
      const bit=1<<record.symbol.kind;
      requireObject(!(kinds&bit) && record.symbol.id===item.symbol.id &&
        record.name.equals(item.name) && record.iface.equals(item.iface),'group declaration');
      kinds|=bit;
      if(record.symbol.kind!==0 || !wanted.size) continue;
      const name=wanted.get(record.name.toString('hex'));
      if(name===undefined) continue;
      requireObject(record.tag===0 && !functions.has(name),'ambiguous function '+name);
      functions.set(name,{...record,block:start,blockEnd:end,indexSum:sums.byteOffset-file.byteOffset+at});
    }
    block.finish();
    groups.push({start:start-first,len,sum:sums.readBigUInt64LE(at),item,kinds,targets});
    definitions+=count;
    start=end;
  }
  requireObject(start===index,'block coverage');
  requireObject(functions.size===wanted.size,'missing function');
  checkDirectory(info,file.subarray(listing+declared,head),groups,declarations);
  return {header,depth:header.depth,first,index,listing,head,declared,
    blocks:sizes.length/8,definitions,imports,functions};
}

function declarationSum(record) {
  return BigInt.asUintN(64,3n*objectChecksum(record.name)+objectChecksum(record.iface));
}

// Verify the second representation used by the lazy linker against
// the actual definition boundaries. A record may cross the nominal
// 128-word page boundary, but the next record starts in the next page.
function checkDirectory(info,data,groups,declarations) {
  const cursor=new ObjectCursor(info);
  const keys=cursor.string(), starts=cursor.string(), rows=cursor.string();
  const extras=cursor.string(), pages=cursor.string();
  const named=[], loose=[], byStart=new Map();
  let pos=0, page=0, pageStart=0;
  for(const group of groups) {
    const place=page*128+(pos-pageStart)/8;
    const {start,len,sum,item,kinds,targets}=group;
    byStart.set(start,group);
    if(item.symbol.id===undefined) loose.push(place);
    else named.push({key:item.symbol.id,place,kinds,sum:declarationSum(item)});
    const size=8*(4+targets.size);
    requireObject(pos+size<=data.length,'page extent');
    for(const word of [3+targets.size,start,len,sum,...targets]) {
      requireObject(data.readBigUInt64LE(pos)===BigInt(word),'page record');
      pos+=8;
    }
    if(pos-pageStart>=1024 || pos===data.length) {
      requireObject(page*16+16<=pages.length && pages.readBigUInt64LE(page*16)===BigInt(pos/8)
        && pages.readBigUInt64LE(page*16+8)===objectChecksum(data.subarray(pageStart,pos)),'page checksum');
      pageStart=pos;
      page++;
    }
  }
  requireObject(pos===data.length && page*16===pages.length,'page coverage');
  named.sort((a,b)=>a.key<b.key?-1:a.key>b.key?1:0);
  requireObject(keys.length===named.length*8 && rows.length===keys.length &&
    extras.length===keys.length && starts.length===(Math.floor(named.length/8)+1)*8,'key columns');
  const buckets=starts.length/4-1;
  let bucket=0;
  for(const [i,row] of named.entries()) {
    const p=8*i;
    requireObject(keys.readBigUInt64LE(p)===row.key && rows.readUInt32LE(p)===row.place &&
      rows.readUInt32LE(p+4)===row.kinds && extras.readBigUInt64LE(p)===row.sum,'directory key');
    const slot=Number(((row.key>>32n)*BigInt(buckets))>>32n);
    while(bucket<=slot) requireObject(starts.readUInt32LE(4*bucket++)===i,'bucket start');
  }
  while(bucket<=buckets) requireObject(starts.readUInt32LE(4*bucket++)===named.length,'bucket end');
  requireObject(cursor.count()===loose.length,'loose count');
  for(const place of loose) requireObject(cursor.u32()===place,'loose place');
  let last=-1;
  for(let n=cursor.count();n>0;n--) {
    const start=Number(cursor.u64()), group=byStart.get(start);
    requireObject(start>last && group && cursor.u64()===BigInt(group.len) &&
      cursor.u64()===group.sum,'marked block');
    last=start;
  }
  // Waiting lists are variable sized. Check their framing here. Their
  // dependency semantics are the native linker's responsibility.
  for(let n=cursor.count();n>0;n--) { cursor.u64(); cursor.take(8*cursor.count()); }
  requireObject(cursor.count()===declarations.length,'import count');
  for(const {record,start,end} of declarations) {
    const from=cursor.pos;
    cursor.symbol();
    const symbol=cursor.bytes.subarray(from,cursor.pos);
    requireObject(symbol.equals(record.encodedSymbol) && cursor.u64()===declarationSum(record) &&
      cursor.u32()===start && cursor.u32()===end,'import row');
  }
  cursor.take(12); // front and declared already checked before opening the index
  cursor.finish();
}

// cli/rattle/src/bodies.rt emits the full crate with has_directory=false.
// Parse StoredBodies in order. Packed MIR remains opaque, including the
// references packet. An exported directory requires a different reader.
export function readBodies(file) {
  const header=stageHeader(file,'bodies');
  const first=header.offset+12, end=file.length-24;
  requireObject(end>=first+8,'bodies footer');
  for(const p of [end,end+12])
    requireObject(checkedPayload(file.subarray(p,p+12),'bodies footer').readUInt32LE()===0,
      'bodies directory');
  const cursor=new ObjectCursor(checkedPayload(file.subarray(first,end),'bodies'));
  function flag() {
    const tag=cursor.byte();
    requireObject(tag<=1,'bodies tag');
    return tag;
  }
  function defined() {
    const start=cursor.pos, id=cursor.u64(), name=cursor.take(cursor.count());
    const signature=flag()?cursor.string():undefined;
    let source;
    if(flag()) {
      source=cursor.string();
      flag(); flag(); flag(); // inline, insistent and cold
      if(flag()) cursor.u32();
      cursor.u32(); // loop depth
      cursor.string();
    }
    return {id,name,signature,source,bytes:cursor.bytes.subarray(start,cursor.pos)};
  }
  const functions=[];
  for(let i=cursor.count();i>0;i--) functions.push(defined());
  for(let i=cursor.count();i>0;i--) {
    cursor.u64();
    cursor.take(cursor.count());
    cursor.string();
  }
  cursor.take(8*cursor.count()); // roots
  for(let i=cursor.count();i>0;i--) cursor.take(cursor.count()); // foreign names
  for(let i=cursor.count();i>0;i--) defined(); // linked definitions
  cursor.finish();
  return {header,functions};
}

// Request explicit retained functions. Optimization can discard definitions
// or synthesize new ones, so a total bijection is not a stage invariant.
export function bindFunctions(bodies,object,names) {
  const {functions}=readBodies(bodies);
  const emitted=readObject(object,names).functions;
  const keys=new Map(), ids=new Map();
  for(const row of functions) {
    const key=row.name.toString('hex');
    keys.set(key,keys.has(key)?null:row);
    ids.set(row.id,ids.has(row.id)?null:row);
  }
  const result=new Map();
  for(const [name,fn] of emitted) {
    const row=keys.get(fn.name.toString('hex'));
    requireObject(row && row.source?.length && ids.get(fn.symbol.id)===row,'body identity '+name);
    result.set(name,{row,fn});
  }
  return result;
}
