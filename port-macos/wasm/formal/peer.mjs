// SPDX-License-Identifier: Apache-2.0
// Send exactly enough for the first iovec. Wait for its echo before
// sending any more data, so a second blocking read cannot make progress.
import {createServer} from 'node:net';
import {parentPort} from 'node:worker_threads';

const server=createServer(socket=>{
  socket.on('error',err=>parentPort.postMessage(err.message));
  socket.once('data',bytes=>{
    parentPort.postMessage(bytes.toString());
    socket.end();
  });
  socket.write('Z');
});
server.listen(0,'127.0.0.1',()=>parentPort.postMessage(server.address().port));
