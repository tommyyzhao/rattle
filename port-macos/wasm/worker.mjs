// SPDX-License-Identifier: Apache-2.0
// An optional worker keeps synchronous WebAssembly off the caller's event loop.
import {isMainThread,parentPort,Worker,workerData} from 'node:worker_threads';
import {createCompiler,runProgram} from './api.mjs';
import {CompileError} from './compiler.mjs';

const workerRole = 'rattle-wasm-build-v2';
if (!isMainThread && workerData === workerRole) {
  let build;
  parentPort.on('message', request => {
    try {
      if (request.op === 'run') {
        const result = runProgram(request.bytes,request.options);
        parentPort.postMessage({result});
      } else {
        build ??= createCompiler();
        const result = build(request.root,request.sources,request.options);
        parentPort.postMessage({result});
      }
    } catch (error) {
      const {message,code,stage,stderr} = error;
      parentPort.postMessage({error:{message,code,stage,stderr}});
    }
  });
}

// Only one build at a time, so a cancelled request cannot invalidate another
// caller's output. The next request starts a fresh worker after cancellation.
export function createWorker() {
  let worker, pending, closed = false;
  function finish(error, value) {
    const job = pending;
    if (!job) return;
    pending = undefined;
    clearTimeout(job.timer);
    job.signal?.removeEventListener('abort',job.abort);
    if (error) job.reject(error);
    else job.resolve(value);
  }
  function stop(error) {
    const old = worker;
    worker = undefined;
    finish(error);
    return old?.terminate();
  }
  function start() {
    const thread = new Worker(new URL(import.meta.url),{
      // Node's test runner passes flags that are invalid on Worker, and
      // parent loaders are unnecessary for this dependency-free module.
      workerData:workerRole,execArgv:[],
    });
    worker = thread;
    thread.on('message',({error,result})=>{
      if (worker !== thread) return;
      if (error) return finish(error.stage
        ? new CompileError(error.stage,error.code,error.stderr) : Error(error.message));
      for (const key of ['wasm','stdout','stderr']) {
        if (result[key] instanceof Uint8Array) result[key] = Buffer.from(result[key].buffer,
          result[key].byteOffset,result[key].byteLength);
      }
      finish(null,result);
    });
    thread.on('error',error=>{ if (worker === thread) stop(error); });
    thread.on('exit',code=>{
      if (worker !== thread) return;
      worker = undefined;
      finish(Error('Rattle worker exited with status '+code));
    });
  }
  async function request(payload,{signal,timeout=300000}={}) {
    if (closed) throw Error('worker closed');
    if (pending) throw Error('worker busy');
    if (!Number.isInteger(timeout) || timeout <= 0 || timeout > 2147483647)
      throw Error('invalid timeout');
    signal?.throwIfAborted();
    if (!worker) start();
    return new Promise((resolve,reject)=>{
      const abort = () => stop(signal.reason ?? Error('aborted'));
      const timer = setTimeout(()=>stop(Error('Rattle worker timed out')),timeout);
      pending = {resolve,reject,abort,timer,signal};
      try {
        signal?.addEventListener('abort',abort,{once:true});
        worker.postMessage(payload);
      } catch (e) {
        finish(e);
      }
    });
  }
  return {
    compile(root,sources,{check,...control}={}) {
      return request({op:'compile',root,sources,options:{check}},control);
    },
    run(bytes,{signal,timeout,...options}={}) {
      return request({op:'run',bytes,options},{signal,timeout});
    },
    async close() {
      closed = true;
      await stop(Error('worker closed'));
    },
  };
}
