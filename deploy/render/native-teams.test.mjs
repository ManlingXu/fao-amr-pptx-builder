import assert from 'node:assert/strict';
import test from 'node:test';
import {request} from 'node:http';
import {nativeTeamsAdapter} from './native-teams.mjs';
import {createWebServer} from './server.mjs';

const site = 'https://teams.example';
const upstream = 'http://127.0.0.1:8768';

test('native adapter is opt-in and accepts a loopback origin', () => {
  assert.equal(nativeTeamsAdapter('', site), null);
  assert.throws(() => nativeTeamsAdapter('https://other.example', site));
});

test('draft preparation forwards only an immutable same-origin PowerPoint snapshot', async () => {
  const snapshot = '/api/files/draft-' + 'e'.repeat(64) + '/brief.pptx';
  for (const [location, expected] of [[snapshot, snapshot], ['https://other.example/file', null]]) {
    const adapter = nativeTeamsAdapter(upstream, site, async () =>
      new Response(null, {headers: {'content-location': location}}));
    const reply = await adapter(new Request(site + '/api/preview/deck.pptx', {method: 'HEAD'}));
    assert.equal(reply.headers.get('content-location'), expected);
  }
});

test('staging validates the leadership gateway before forwarding its browser requests to loopback', async t => {
  const stage = new URL('https://amr-teams-controlled-staging-uq1u.onrender.com');
  const publicOrigin = 'https://amr-studio-demo.onrender.com';
  const key = 'fixture-gateway-credential-over-32-chars';
  const previous = process.env.PPT_LEADERSHIP_GATEWAY_TOKEN;
  process.env.PPT_LEADERSHIP_GATEWAY_TOKEN = key;
  t.after(() => {
    if (previous === undefined) delete process.env.PPT_LEADERSHIP_GATEWAY_TOKEN;
    else process.env.PPT_LEADERSHIP_GATEWAY_TOKEN = previous;
  });
  const seen = [];
  const adapter = nativeTeamsAdapter(upstream, stage, async (url, init) => {
    seen.push([url.pathname,init.headers.get('x-amr-leadership-gateway'),init.headers.get('origin'),init.headers.get('x-amr-public-session')]);
    return Response.json({});
  });
  const staticWorker = {fetch: async req => {
    assert.equal(req.headers.has('x-amr-leadership-gateway'),false);
    return Response.json({});
  }};
  const server = createWebServer({origin:stage,studio:staticWorker,library:staticWorker,bindings:async()=>({}),nativeTeams:adapter});
  await new Promise(resolve => server.listen(0,'127.0.0.1',resolve));
  t.after(() => new Promise(resolve => server.close(resolve)));
  const invoke = (path, method, headers) => new Promise((resolve,reject) => {
    const r = request({hostname:'127.0.0.1',port:server.address().port,path,method,
      headers:{host:stage.host,...headers}},res=>{res.resume();res.on('end',()=>resolve(res.statusCode));});
    r.on('error',reject);r.end();
  });
  const signed = {'x-amr-leadership-gateway':key};
  const anonymous = {...signed,'x-amr-public-session':'anonymous-v1'};
  assert.equal(await invoke('/api/status','GET',signed),200);
  assert.equal(await invoke('/api/preview-assets/deck-reader.js','GET',signed),200);
  assert.equal(await invoke('/api/login','POST',{...signed,origin:publicOrigin}),200);
  assert.equal(await invoke('/api/chat','POST',signed),403);
  assert.equal(await invoke('/api/chat','POST',{...signed,origin:stage.origin}),403);
  assert.equal(await invoke('/api/chat','POST',{...signed,origin:publicOrigin,'sec-fetch-site':'cross-site'}),403);
  assert.equal(await invoke('/api/session','GET',{'x-amr-leadership-gateway':'invalid'}),403);
  assert.equal(await invoke('/teams.js','GET',signed),200);
  assert.equal(await invoke('/api/login','POST',{...anonymous,origin:publicOrigin}),404);
  assert.equal(await invoke('/api/session','POST',{...signed,origin:publicOrigin}),404);
  assert.equal(await invoke('/api/session','POST',{'x-amr-public-session':'anonymous-v1',origin:stage.origin}),404);
  assert.equal(await invoke('/api/session','POST',anonymous),403);
  assert.equal(await invoke('/api/session','POST',{...anonymous,origin:stage.origin}),403);
  assert.equal(await invoke('/api/session','POST',{...anonymous,origin:publicOrigin}),200);
  assert.equal(await invoke('/api/status','GET',anonymous),200);
  assert.deepEqual(seen,[['/api/status',key,null,null],['/api/preview-assets/deck-reader.js',key,null,null],
    ['/api/login',key,upstream,null],['/api/session',key,upstream,'anonymous-v1'],['/api/status',key,null,'anonymous-v1']]);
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

test('only the four acceptance controls at the exact staging origin receive operator credentials', async () => {
  const stage = 'https://amr-teams-controlled-staging-uq1u.onrender.com';
  const headers = {origin: stage, 'x-amr-evaluation':'synthetic'};
  const seen = [];
  const adapter = nativeTeamsAdapter(upstream, stage, async (url, init) => {
    seen.push([url.pathname,init.headers.get('x-amr-evaluation')]);
    return Response.json({});
  });
  for (const op of ['challenge','activate','audit','close']) {
    const path = '/api/acceptance/'+op;
    assert.equal((await adapter(new Request(stage+path,{method:'POST',headers}))).status,200);
    assert.deepEqual(seen.at(-1), [path,'synthetic']);
  }
  for (const [url,method] of [[stage+'/api/acceptance/card','POST'],[stage+'/api/acceptance/audit','GET'],
    [stage+'/api/acceptance/activate/handoff','POST'],[site+'/api/acceptance/challenge','POST']]) {
    assert.equal((await adapter(new Request(url,{method,headers}))).status,404);
  }
  assert.equal((await adapter(new Request(stage+'/api/acceptance/close',{
    method:'POST',headers:{...headers,origin:site}}))).status,403);
  await adapter(new Request(stage+'/api/chat',{method:'POST',headers}));
  assert.deepEqual(seen.at(-1), ['/api/chat',null]);
  assert.equal(seen.length,5);
});

test('front door admits the operator header only for the staging control methods', async () => {
  const stage = new URL('https://amr-teams-controlled-staging-uq1u.onrender.com');
  const fixture = {fetch: async req => Response.json({auth:req.headers.get('x-amr-evaluation')})};
  const nativeTeams = nativeTeamsAdapter(upstream, stage, async (url, init) =>
    Response.json({auth:init.headers.get('x-amr-evaluation')}));
  const app = createWebServer({origin:stage,studio:fixture,library:fixture,bindings:async()=>({}),nativeTeams});
  await new Promise(resolve => app.listen(0,'127.0.0.1',resolve));
  const post = path => new Promise((resolve,reject) => {
    const req = request({hostname:'127.0.0.1',port:app.address().port,path,method:'POST',
      headers:{host:stage.host,origin:stage.origin,'x-amr-evaluation':'synthetic'}}, async res => {
      let body='';
      for await (const chunk of res) body+=chunk;
      resolve(JSON.parse(body));
    });
    req.on('error',reject);
    req.end();
  });
  try {
    assert.deepEqual(await post('/api/owner-handoff/prepare'), {auth:'synthetic'});
    assert.deepEqual(await post('/api/acceptance/challenge'), {auth:'synthetic'});
    for (const op of ['challenge','activate','models','select','estimate','card','audit','close']) {
      assert.deepEqual(await post('/api/phase/'+op), {auth:'synthetic'});
    }
    assert.deepEqual(await post('/api/chat'), {auth:null});
    assert.deepEqual(await post('/api/v1/status'), {auth:null});
  } finally {
    await new Promise(resolve => app.close(resolve));
  }
});

test('only the fixed workstation origin can complete a browser handoff on staging', async () => {
  const stage = 'https://amr-teams-controlled-staging-uq1u.onrender.com';
  const path = '/api/owner-handoff/claim';
  let count = 0;
  const adapter = nativeTeamsAdapter(upstream, stage, (url, init) => {
    count++;
    assert.equal(url.pathname, path);
    assert.equal(init.headers.get('cookie'), null);
    assert.equal(init.headers.get('x-amr-evaluation'), null);
    assert.equal(init.headers.get('origin'), upstream);
    return new Response('{}', {headers:{'set-cookie':'ppt_studio_session=synthetic; HttpOnly; SameSite=Strict; Path=/'}});
  });
  const post = (origin, url=stage+path) => adapter(new Request(url, {method:'POST',
    headers:{origin, 'sec-fetch-site':'cross-site', cookie:'ppt_studio_session=other','x-amr-evaluation':'other'},
    body:new URLSearchParams({code:'synthetic'})}));
  for(const origin of [stage, 'null', 'http://localhost:8769', 'https://other.example']) {
    assert.equal((await post(origin)).status,403);
  }
  assert.equal((await post('http://127.0.0.1:8769',site+path)).status,404);
  assert.equal((await post('http://127.0.0.1:8769',stage+path+'?code=x')).status,404);
  const response = await post('http://127.0.0.1:8769');
  assert.equal(response.status,303);
  assert.equal(response.headers.get('location'),'/');
  assert.match(response.headers.get('set-cookie'),/HttpOnly; SameSite=Strict; Path=\/; Secure/);
  assert.equal(count,1);
});
