// SPDX-License-Identifier: Apache-2.0
import {constants as fsFlags,realpathSync,statSync,lstatSync,fstatSync,openSync,closeSync,readSync,writeSync,unlinkSync,renameSync,ftruncateSync} from 'node:fs';
import {join} from 'node:path';
import {createConnection,isIP} from 'node:net';
import {Worker,workerData,parentPort,isMainThread} from 'node:worker_threads';

// The interpreter is synchronous. A separate Node worker owns each socket.
// One request is in flight at a time. The stream stays paused between reads.
const socketRole = 'rattle-tcp-v1';
if (!isMainThread && workerData?.role === socketRole) {
  let failed = false;
  const socket = createConnection(workerData.endpoint);
  let pending;
  function finish(amount) {
    if (!pending) return;
    const {signal} = pending;
    pending = undefined;
    Atomics.store(signal,1,amount);
    Atomics.store(signal,0,1);
    Atomics.notify(signal,0);
  }
  function receive() {
    if (pending?.op !== 'read') return;
    const chunk = socket.read(Math.min(pending.data.length,socket.readableLength));
    if (chunk) {
      pending.data.set(chunk);
      finish(chunk.length);
    } else if (socket.readableEnded) finish(0);
    else if (failed) finish(-104);
  }
  socket.on('readable',receive);
  socket.on('end',receive);
  socket.on('error',()=>{ failed=true; finish(-104); });
  socket.on('connect',()=>{ if (pending?.op === 'connect') finish(0); });
  parentPort.on('message',({op,shared})=>{
    pending = {op,signal:new Int32Array(shared,0,2),data:new Uint8Array(shared,8)};
    if (failed) return finish(-104);
    if (op === 'read') receive();
    if (op === 'connect' && !socket.connecting) finish(0);
    if (op === 'write') {
      const data = pending.data;
      socket.write(data,err=>finish(err ? -32 : data.length));
    }
  });
}

function connectDevice(endpoint) {
  const worker = new Worker(new URL(import.meta.url),{
    workerData:{role:socketRole,endpoint},execArgv:[],
  });
  let closed = false;
  function close() {
    if (!closed) void worker.terminate();
    closed = true;
  }
  worker.on('error',close);
  function request(op,bytes) {
    if (closed) return -9;
    const shared = new SharedArrayBuffer(8+bytes.length);
    const signal = new Int32Array(shared,0,2);
    const data = new Uint8Array(shared,8);
    if (op === 'write') data.set(bytes);
    worker.postMessage({op,shared});
    if (Atomics.wait(signal,0,0,5000) === 'timed-out') {
      close();
      return -110;
    }
    const count = Atomics.load(signal,1);
    if (op === 'read' && count>0) bytes.set(data.subarray(0,count));
    return count;
  }
  const code = request('connect',Buffer.alloc(0));
  if (code<0) { close(); return code; }
  return {close,stream:true,io(bytes,write,offset) {
    if (offset != null) return -29;
    return bytes.length ? request(write?'write':'read',bytes.subarray(0,65536)) : 0;
  }};
}

const errors = {ENOENT:-2,EACCES:-13,EEXIST:-17,ENOTDIR:-20,EISDIR:-21,
  EINVAL:-22,EBADF:-9,ENOSPC:-28,ELOOP:-40,EPERM:-1,EROFS:-30};
function fileOp(op) {
  try { return op(); }
  catch (error) {
    if (!error.code) throw error;
    return errors[error.code] ?? -5;
  }
}
function denied() { throw Object.assign(Error('file outside guest mount'),{code:'EACCES'}); }
function regular(stat) {
  if (!stat.isFile() || stat.nlink !== 1) denied();
  return stat;
}

// One explicit, stable, host-owned directory. Its entries must be regular
// files. Never translate an arbitrary guest path, symlink or nested directory.
export function devices({dir,tcp={}}) {
  const root = dir === undefined ? undefined : realpathSync(dir);
  if (root && !statSync(root).isDirectory()) throw Error('expected a directory for /work');
  const endpoints = new Map();
  for (const [key,value] of Object.entries(tcp)) {
    const {host,port} = value;
    if (!/^[A-Za-z0-9_-]{1,64}$/.test(key) || !isIP(host) ||
        !Number.isInteger(port) || port<1 || port>65535) throw Error('invalid TCP endpoint '+key);
    endpoints.set('/net/'+key,{host,port});
  }
  function resolveFile(name) {
    if (!root || !/^\/work\/[A-Za-z0-9_][A-Za-z0-9_. -]{0,199}$/.test(name)) denied();
    const file = join(root,name.slice(6));
    const stat = lstatSync(file,{throwIfNoEntry:false});
    if (stat) regular(stat);
    return file;
  }
  const active = new Set();
  let written = 0;
  function open(name,flags) {
    if (active.size >= 32) return -24;
    if (name.startsWith('/net/')) {
      if (!endpoints.has(name) || (flags & (3|64|512|1024)) !== 2) return -13;
      return connectDevice(endpoints.get(name));
    }
    const file = resolveFile(name);
    const access = flags & 3;
    if (access === 3 || (!access && (flags&512))) return -22;
    // Linux guest flags are not portable to the host. Delay truncation
    // until the descriptor itself has passed the regular-file checks.
    let mode = [fsFlags.O_RDONLY,fsFlags.O_WRONLY,fsFlags.O_RDWR][access] |
      fsFlags.O_NOFOLLOW | fsFlags.O_NONBLOCK;
    if (flags&64) mode |= fsFlags.O_CREAT;
    if (flags&128) mode |= fsFlags.O_EXCL;
    if (flags&1024) mode |= fsFlags.O_APPEND;
    const fd = openSync(file,mode,0o600);
    try {
      regular(fstatSync(fd));
      if (flags&512) ftruncateSync(fd,0);
    } catch (error) { closeSync(fd); throw error; }
    return {
      length:()=>fstatSync(fd).size,
      close:()=>closeSync(fd),
      io(bytes,write,offset) {
        if (offset != null && (!Number.isSafeInteger(offset) || offset<0)) return -22;
        if (write) {
          if (written+bytes.length > 64<<20 || (offset??0)+bytes.length > 64<<20) return -27;
          const count = writeSync(fd,bytes,0,bytes.length,offset??null);
          written += count;
          return count;
        }
        return readSync(fd,bytes,0,bytes.length,offset??null);
      },
    };
  }
  return {
    handles:name=>!!name && ((root && name.startsWith('/work/')) || name.startsWith('/net/')),
    open(name,flags) {
      return fileOp(()=>{
        const device = open(name,flags);
        if (typeof device === 'number') return device;
        active.add(device);
        return {
          stream:device.stream,
          length:()=>fileOp(()=>device.length ? device.length() : -29),
          io:(...args)=>fileOp(()=>device.io(...args)),
          close:()=>fileOp(()=>{ active.delete(device); device.close(); return 0; }),
        };
      });
    },
    length:name=>fileOp(()=>regular(lstatSync(resolveFile(name))).size),
    remove:name=>fileOp(()=>{ unlinkSync(resolveFile(name)); return 0; }),
    rename:(a,b)=>fileOp(()=>{ renameSync(resolveFile(a),resolveFile(b)); return 0; }),
    close() { for (const dev of active) fileOp(()=>dev.close()); active.clear(); },
  };
}
