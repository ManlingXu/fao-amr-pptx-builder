import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {mkdtemp, rm, writeFile} from 'node:fs/promises';
import {request} from 'node:http';
import {tmpdir} from 'node:os';
import path from 'node:path';
import test from 'node:test';
import {createWebServer} from './server.mjs';

test('native staging serves only its immutable ciphertext digest by GET or HEAD', async () => {
  const tmp = await mkdtemp(path.join(tmpdir(), 'stage-route-'));
  const blob = Buffer.from('synthetic sealed fixture');
  const sha = createHash('sha256').update(blob).digest('hex');
  const file = path.join(tmp, 'sealed');
  await writeFile(file, blob);
  const fallback = {fetch: async () => new Response('normal app')};
  const app = createWebServer({origin:'http://localhost', studio:fallback, library:fallback,
    bindings:async()=>({}), sealedCapsule:{sha, file}});
  await new Promise(resolve => app.listen(0, '127.0.0.1', resolve));
  const url = `http://127.0.0.1:${app.address().port}/stage-capsule/`;
  const send = (method, suffix) => new Promise((resolve, reject) => {
    const req = request(url + suffix, {method, headers:{host:'localhost'}}, async res => {
      const chunks = [];
      for await (const chunk of res) chunks.push(chunk);
      resolve(new Response(Buffer.concat(chunks), {status:res.statusCode, headers:res.headers}));
    });
    req.on('error', reject);
    req.end();
  });
  try {
    const download = await send('GET', sha);
    assert.equal(download.status, 200);
    assert.deepEqual(Buffer.from(await download.arrayBuffer()), blob);
    const head = await send('HEAD', sha);
    assert.equal(head.status, 200);
    assert.equal(head.headers.get('content-length'), String(blob.length));
    assert.equal(await head.text(), '');
    assert.equal((await send('PUT', sha)).status, 404);
    assert.equal((await send('GET', 'bad')).status, 404);
  } finally {
    await new Promise(resolve => app.close(resolve));
    await rm(tmp, {recursive:true, force:true});
  }
});
