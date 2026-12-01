import assert from 'node:assert/strict';
import test from 'node:test';
import {nativeTeamsAdapter} from './native-teams.mjs';

const site = 'https://teams.example';
const upstream = 'http://127.0.0.1:8768';

test('native adapter is opt-in and accepts a loopback origin', () => {
  assert.equal(nativeTeamsAdapter('', site), null);
  assert.throws(() => nativeTeamsAdapter('https://other.example', site));
});

test('only the Teams session cookie crosses the boundary', async () => {
  const adapter = nativeTeamsAdapter(upstream, site, async (url, init) => {
    assert.equal(url.origin, upstream);
    assert.equal(init.headers.get('cookie'), 'ppt_studio_session=fixture');
    assert.equal(init.headers.get('origin'), upstream);
    assert.equal(init.headers.has('authorization'), false);
    return new Response('{}', {headers: {'set-cookie':'ppt_studio_session=renewed; HttpOnly; SameSite=Strict'}});
  });
  const response = await adapter(new Request(site+'/api/chat', {method:'POST',
    headers:{cookie:'other=private; ppt_studio_session=fixture',origin:site,authorization:'fixture'}}));
  assert.equal(response.status, 200);
  assert.match(response.headers.get('set-cookie'), /; Secure$/);
});

test('cross-site writes and live model routes cannot reach the engine', async () => {
  const adapter = nativeTeamsAdapter(upstream, site, () => assert.fail('Unexpected forwarding'));
  const post = new Request(site+'/api/export', {method:'POST',headers:{origin:'https://other.example'}});
  assert.equal((await adapter(post)).status, 403);
  assert.equal((await adapter(new Request(site+'/api/live/turn'))).status, 404);
  assert.equal(await adapter(new Request(site+'/api/shutdown', {method:'POST'})), null);
});

test('native readiness checks the local release without creating a user session', async () => {
  for (const [status, ready] of [[204,true], [200,false], [503,false]]) {
    const adapter=nativeTeamsAdapter(upstream,site,async url=>{
      assert.equal(url.href, upstream+'/internal/ready');
      return new Response(null,{status});
    });
    assert.equal(await adapter.ready(), ready);
    assert.equal(await adapter(new Request(site+'/internal/ready')),null);
  }
  assert.equal(await nativeTeamsAdapter(upstream,site,async()=>{throw Error('offline');}).ready(),false);
});

test('operator challenge uses the protected loopback route and scoped header', async () => {
  const adapter=nativeTeamsAdapter(upstream, site, async (url, init) => {
    assert.equal(url.pathname, '/api/evaluation/challenge');
    assert.equal(init.headers.get('x-amr-evaluation'), 'test-authorization');
    return Response.json({challenge:'test'});
  });
  const result=await adapter(new Request(site+'/api/evaluation/challenge', {
    method:'POST', headers:{origin:site,'x-amr-evaluation':'test-authorization'}
  }));
  assert.equal(result?.status,200);
});
