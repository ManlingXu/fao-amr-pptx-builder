import assert from 'node:assert/strict';
import { request } from 'node:http';
import { Readable } from 'node:stream';
import test from 'node:test';
import { createGateway, publicOrigin } from './leadership-gateway.mjs';
import { admitBrowserWrite } from './leadership-budget.mjs';
import { testStore } from './leadership-test-store.mjs';
import { isPublicGateway } from './launch.mjs';

const engine = 'https://amr-teams-controlled-staging-uq1u.onrender.com';
const host = new URL(publicOrigin).host;
const token = 'isolated-test-fixture'.repeat(2);
const gatewayHeader = 'x-amr-leadership-gateway';

async function fixture(t, options) {
  const store = testStore(t);
  const server = createGateway({token,checkWrite:identity=>admitBrowserWrite(store,identity),...options});
  await new Promise(resolve => server.listen(0,'127.0.0.1',resolve));
  t.after(() => new Promise(resolve => server.close(resolve)));
  return (path, {method='GET',headers={},body} = {}) => new Promise((resolve,reject) => {
    const req = request({hostname:'127.0.0.1',port:server.address().port,path,method,headers:{host,...headers}},async res => {
      try {
        const chunks = [];
        for await (const chunk of res) chunks.push(chunk);
        resolve({status:res.statusCode,headers:res.headers,body:Buffer.concat(chunks)});
      } catch (error) { reject(error); }
    });
    req.on('error',reject);
    if (body instanceof Readable) body.pipe(req);
    else req.end(body);
  });
}

test('only the canonical public Render service selects the gateway at npm install and start', () => {
  for (const env of [{}, {PUBLIC_ORIGIN:publicOrigin}, {RENDER_EXTERNAL_URL:engine}]) assert.equal(isPublicGateway(env),false);
  assert.equal(isPublicGateway({RENDER_EXTERNAL_URL:publicOrigin}),true);
  assert.equal(isPublicGateway({RENDER_EXTERNAL_HOSTNAME:host}),true);
  assert.throws(() => isPublicGateway({RENDER_EXTERNAL_HOSTNAME:host,RENDER_EXTERNAL_URL:engine}));
});

test('the public host accepts an external navigation and serves same-origin assets and source links', async t => {
  const calls = [];
  const text = '<a href="'+engine+'/">讲解</a> '+engine+'/build/';
  const bytes = Buffer.from(text);
  const visit = await fixture(t,{fetchEngine: async (url,init) => {
    calls.push(url);
    assert.equal(init.redirect,'manual');
    assert.equal(init.headers.has(gatewayHeader),false);
    assert.equal(init.headers.has('cookie'),false);
    return new Response(Readable.toWeb(Readable.from([...bytes].map(byte=>Buffer.of(byte)))),{
      headers:{'content-type':'text/html; charset=utf-8','content-length':String(bytes.length)}});
  }});
  assert.equal((await visit('/',{headers:{'sec-fetch-site':'cross-site','sec-fetch-mode':'navigate'}})).status,200);
  const library = await visit('/library/',{headers:{cookie:'ppt_studio_session=private'}});
  assert.deepEqual(calls,[engine+'/',engine+'/library/']);
  assert.equal(library.body.toString(), text.replaceAll(engine,publicOrigin));
  assert.equal(library.headers['content-length'],undefined);
  const origins = await visit('/public-origins.js');
  assert.ok(origins.body.toString().includes(publicOrigin));
  const moved = await visit('/library?filter=abc');
  assert.equal(moved.headers.location,'/library/?filter=abc');
  assert.equal((await visit('/studio')).headers.location,'/');
});

test('anonymous open, multiple session reads and logout use the fixed engine and host-only session cookie', async t => {
  const calls = [];
  const visit = await fixture(t,{fetchEngine:async (url,init) => {
    const headers = init.headers;
    calls.push({url,origin:headers.get('origin'),body:init.body,method:init.method,cookie:headers.get('cookie')});
    assert.equal(headers.get(gatewayHeader),token);
    assert.equal(headers.get('x-amr-public-session'),'anonymous-v1');
    assert.equal(headers.has('authorization'),false);
    assert.equal(headers.has('x-amr-evaluation'),false);
    assert.equal(headers.has('x-forwarded-host'),false);
    const output = new Headers({'x-amr-leadership-gateway':'upstream-private'});
    output.append('set-cookie','other=not-public; Path=/');
    output.append('set-cookie',url.endsWith('logout') ? 'ppt_studio_session=""; Max-Age=0; Path=/' :
      'ppt_studio_session=renewed; Path=/; Max-Age=7200; Domain=example.org');
    return Response.json({ok:true},{headers:output});
  }});
  const headers = {origin:publicOrigin,'content-type':'application/json','sec-fetch-site':'same-origin','x-amr-public-session':'visitor-supplied',
    [gatewayHeader]:'visitor-supplied','x-forwarded-host':'example.org','x-amr-evaluation':'private',
    authorization:'Bearer private',cookie:'other=private; ppt_studio_session=fixture'};
  const signedIn = await visit('/api/session',{method:'POST',headers});
  assert.equal(signedIn.status,200);
  assert.equal(calls[0].url,engine+'/api/session');
  assert.deepEqual(JSON.parse(calls[0].body),{});
  assert.equal(calls[0].origin,publicOrigin);
  assert.equal(calls[0].cookie,'ppt_studio_session=fixture');
  assert.deepEqual(signedIn.headers['set-cookie'],['ppt_studio_session=renewed; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=7200']);
  assert.equal(signedIn.headers[gatewayHeader],undefined);
  assert.equal((await visit('/api/session',{method:'POST',headers,body:'{}'})).status,200);
  assert.equal((await visit('/api/session',{headers})).status,200);
  const status = await visit('/api/status',{headers});
  assert.equal(status.status,200);
  assert.equal(status.headers['set-cookie'],undefined);
  const signedOut = await visit('/api/logout',{method:'POST',headers,body:'{}'});
  assert.deepEqual(signedOut.headers['set-cookie'],['ppt_studio_session=""; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=0']);
  const callCount = calls.length;
  for (const role of ['leadership','developer','user','guest','personal']) {
    const body = JSON.stringify({role,password:'fixture'});
    assert.equal((await visit('/api/login',{method:'POST',headers,body})).status,404);
    assert.equal((await visit('/api/session',{method:'POST',headers,body})).status,400);
  }
  assert.equal((await visit('/api/session',{method:'POST',headers:{origin:publicOrigin,'content-type':'text/plain'},body:'{}'})).status,400);
  assert.equal((await visit('/api/session',{method:'POST',headers,body:Readable.from([' '.repeat(64),'{}'])})).status,400);
  assert.equal(calls.length,callCount);
});

test('uploads and downloads preserve all binary bytes and content disposition', async t => {
  const file = Buffer.alloc(512_000);
  for (let n=0; n<file.length; n++) file[n] = n % 239;
  let uploaded;
  const media = 'application/vnd.openxmlformats-officedocument.presentationml.presentation';
  const visit = await fixture(t,{fetchEngine:async (url,init) => {
    if (url === engine+'/api/template') {
      assert.equal(init.body instanceof ReadableStream,true);
      assert.equal(init.headers.get('content-length'),String(file.length));
      uploaded = Buffer.from(await new Response(init.body).arrayBuffer());
      return Response.json({saved:true});
    }
    assert.equal(url,engine+'/api/files/v1/brief.pptx');
    return new Response(Readable.toWeb(Readable.from([file.subarray(0,32000),file.subarray(32000)])),
      {headers:{'content-type':media,'content-disposition':'attachment; filename="brief.pptx"','content-length':String(file.length)}});
  }});
  const received = await visit('/api/template',{method:'POST',headers:{origin:publicOrigin,cookie:'ppt_studio_session=fixture','content-type':media,'content-length':file.length},
    body:Readable.from([file.subarray(0,32000),file.subarray(32000)])});
  assert.equal(received.status,200);
  assert.deepEqual(uploaded,file);
  const download = await visit('/api/files/v1/brief.pptx');
  assert.deepEqual(download.body,file);
  assert.equal(download.headers['content-disposition'],'attachment; filename="brief.pptx"');
  assert.equal(download.headers['content-length'],String(file.length));
});

test('untrusted hosts, cross-site requests, non-leadership controls and unsafe targets never reach the engine', async t => {
  let calls = 0;
  const visit = await fixture(t,{fetchEngine: async () => { calls++; return Response.json({}); }});
  assert.equal((await visit('/api/status',{headers:{host:'other.example'}})).status,421);
  for (const path of ['//example.org/','/\\example.org','/api/preview/../evaluation','/api/preview/foo%2Fbar/object']) {
    assert.equal((await visit(path)).status,400);
  }
  for (const headers of [{},{origin:'null'},{origin:engine},{origin:publicOrigin,'sec-fetch-site':'cross-site'}]) {
    assert.equal((await visit('/api/export',{method:'POST',headers})).status,403);
  }
  assert.equal((await visit('/api/status',{headers:{'sec-fetch-site':'same-site'}})).status,403);
  for (const path of ['/api/evaluation/challenge','/api/phase/activate','/api/acceptance/card','/api/owner-handoff/claim',
    '/api/personal-restore/activate','/api/live/turn','/internal/ready','/api/developer','/stage-capsule/private']) {
    assert.equal((await visit(path,{method:'POST',headers:{origin:publicOrigin}})).status,404);
    assert.equal((await visit(path)).status,404);
  }
  assert.equal(calls,0);
});

test('rendered draft and retry image URLs reach the engine on its signed canonical path', async t => {
  const calls = [];
  const visit = await fixture(t,{fetchEngine: async (url,init) => {
    calls.push(url);
    assert.equal(init.headers.get(gatewayHeader),token);
    return new Response(new Uint8Array([0x89,0x50]),{headers:{'content-type':'image/png'}});
  }});
  const path = '/api/rendered/preview/3.png';
  const uuid = 'acacacac-abab-4567-8abc-0123456789ab';
  for (const suffix of ['?view='+uuid,'?view='+uuid+'&retry=1','?retry=1']) {
    const response = await visit(path+suffix);
    assert.equal(response.status,200);
    assert.equal(response.headers['cache-control'],'private, no-store');
  }
  assert.deepEqual(calls,Array(3).fill(engine+path));
  assert.equal((await visit(path+'?view=unexpected')).status,400);
  assert.equal((await visit('/api/status?retry=1')).status,400);
  assert.equal(calls.length,3);
});

test('draft preparation returns its immutable session download path', async t => {
  const location='/api/files/draft-'+'a'.repeat(64)+'/brief.pptx';
  const visit=await fixture(t,{fetchEngine: async()=>new Response(null,{headers:{'content-location':location}})});
  const head=await visit('/api/preview/deck.pptx',{method:'HEAD'});
  assert.equal(head.status,200);
  assert.equal(head.headers['content-location'],location);
});

test('budget is a local service-to-service handler, liveness stays local and readiness checks signed anonymous mode', async t => {
  let calls = [], budgetCalls = 0, compatible = true;
  const visit = await fixture(t,{budget:(req,res)=>{budgetCalls++;res.writeHead(401);res.end();},
    fetchEngine:async (url,init) => {
      calls.push(url);
      if (url === engine+'/healthz') return new Response('ok');
      assert.equal(init.headers[gatewayHeader],token);
      assert.equal(init.headers['x-amr-public-session'],'anonymous-v1');
      return Response.json({leadershipGateway:true,anonymousSession:compatible,authenticated:false,requiresLogin:!compatible,nativeAgent:false});
    }});
  assert.equal((await visit('/healthz')).status,200);
  assert.equal((await visit('/_leadership/budget',{method:'POST'})).status,401);
  assert.equal((await visit('/_leadership/budget',{method:'POST',headers:{origin:publicOrigin}})).status,404);
  assert.equal((await visit('/_leadership/budget?op=x',{method:'POST'})).status,404);
  assert.equal(budgetCalls,1);
  assert.equal(calls.length,0);
  assert.equal((await visit('/readyz')).status,200);
  assert.deepEqual(calls,[engine+'/healthz',engine+'/api/status']);
  compatible=false;
  assert.equal((await visit('/readyz')).status,503);
});

test('each network and session can send multiple turns, with cookie churn and alternate networks sharing the applicable caps', async t => {
  const store = testStore(t);
  let dispatches = 0;
  const options = {checkWrite:identity=>admitBrowserWrite(store,identity),fetchEngine:async ()=>{dispatches++; return Response.json({});}};
  const first = await fixture(t,options);
  const second = await fixture(t,options);
  const post = (visit,path,network,session,extra={}) => visit(path,{method:'POST',headers:{
    origin:publicOrigin,'cf-connecting-ip':network,...(session ? {cookie:'ppt_studio_session='+session} : {}),...extra}});
  const same = '2001:db8:0:1::1';
  for (let i=0;i<8;i++) assert.equal((await post(first,'/api/session',same,'old'+i)).status,200);
  const denied = await post(second,'/api/session','2001:0db8:0000:0001::2','another',{'x-forwarded-for':'192.0.2.19'});
  assert.equal(denied.status,429);
  assert.equal(denied.headers['retry-after'],'600');
  assert.match(JSON.parse(denied.body).detail,/ten minutes/);
  assert.equal((await post(second,'/api/session','192.0.2.3',null)).status,200);
  for (let i=0;i<12;i++) assert.equal((await post(first,'/api/chat',same,'original')).status,200);
  assert.equal((await post(second,'/api/chat','192.0.2.3','original')).status,429);
  for (let i=0;i<24;i++) assert.equal((await post(second,'/api/chat',same,'new'+i)).status,200);
  assert.equal((await post(first,'/api/chat',same,'more')).status,429);
  assert.equal((await post(first,'/api/chat',same,null)).status,401);
  assert.equal(dispatches,45);
  const row=store.db.prepare('SELECT network_key, session_key FROM amr_public_traffic_v1 LIMIT 1').get();
  for (const value of Object.values(row)) assert.match(value,/^[0-9a-f]{64}$/);
});

test('bounded native reads recover on the next minute, while a failed write guard always denies forwarding',async t=>{
  let clock=0, calls=0;
  const visit=await fixture(t,{now:()=>clock,checkWrite:async()=>{throw Error('private database details');},
    fetchEngine:async()=>{calls++;return Response.json({});}});
  for (let i=0;i<180;i++) assert.equal((await visit('/api/history',{headers:{cookie:'ppt_studio_session=a'}})).status,200);
  assert.equal((await visit('/api/history',{headers:{cookie:'ppt_studio_session=a'}})).status,429);
  clock=60_000;
  assert.equal((await visit('/api/history',{headers:{cookie:'ppt_studio_session=a'}})).status,200);
  for (const path of ['/api/session','/api/chat']) {
    const result=await visit(path,{method:'POST',headers:{origin:publicOrigin,cookie:'ppt_studio_session=a'}});
    assert.equal(result.status,503);
    assert.doesNotMatch(result.body.toString(),/database details/);
  }
  assert.equal(calls,181);
});

test('missing configuration, engine failures and off-site redirects fail closed', async t => {
  let calls = 0;
  const unconfigured = await fixture(t,{token:'',fetchEngine:async ()=>{calls++;}});
  assert.equal((await unconfigured('/healthz')).status,503);
  assert.equal((await unconfigured('/')).status,503);
  assert.equal(calls,0);
  const failed = await fixture(t,{fetchEngine:async () => {throw Error('private upstream details');}});
  const result = await failed('/api/status');
  assert.equal(result.status,503);
  assert.doesNotMatch(result.body.toString(),/upstream details/);
  const redirect = await fixture(t,{fetchEngine:async () => Response.redirect('https://other.example/')});
  assert.equal((await redirect('/api/status')).status,502);
});
