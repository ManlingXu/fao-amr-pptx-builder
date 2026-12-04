import http from 'node:http';
import { createHmac } from 'node:crypto';
import { isIP } from 'node:net';
import { Readable } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import { StringDecoder } from 'node:string_decoder';

export const publicOrigin = 'https://amr-studio-demo.onrender.com';
const publicHost = new URL(publicOrigin).host;
const engineOrigin = 'https://amr-teams-controlled-staging-uq1u.onrender.com';
const gatewayHeader = 'x-amr-leadership-gateway';
const publicSessionHeader = 'x-amr-public-session';
const publicSessionMode = 'anonymous-v1';
const readApi = /^\/api\/(?:session|status|history|files\/[\w.-]+\/[\w.-]+|preview\/(?:deck\.pptx|[\w.:%-]+\/[\w.:%-]+|cards\/[\w.-]+\/\d+)|preview-assets\/(?:jszip\.min\.js|deck-reader\.js)|rendered\/[\w.-]+\/\d+\.png)$/;
const writeApi = /^\/api\/(?:session|logout|reset|chat|export|template)$/;
const previewQuery = /^\?view=[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}(?:&retry=1)?$/i;
const chatAssets = new Set([
  '/', '/index', '/index.html', '/edition.js', '/public-origins.js', '/teams.css', '/teams.js',
  '/originals.css', '/originals.js', '/deck-review.css', '/deck-review.js', '/deck-reader.js',
  '/slide-sources.js', '/browser-engine.js', '/brief-layout.js', '/live-template.js',
  '/prepared-template.js', '/live-chat.js', '/discovery.json', '/discovery.mjs', '/evidence.json',
]);
const publicAsset = /^\/(?:vendor|templates|figures)\/[\w./-]+$/;
const libraryRead = /^\/(?:library\/?|(?:sources|evidence|coverage|build|assets)(?:\/[\w./%-]*)?|api\/(?:v1\/[\w./%-]+|health|mcp)|mcp|openapi(?:-v2)?\.json|mcp-connector\.swagger\.json|sitemap\.xml|robots\.txt|404\.html)$/;
const libraryPost = new Set(['/api/v1/decks/build', '/api/v1/decks/revise', '/api/v1/decks/translate', '/mcp', '/api/mcp']);

function reply(res, status, message) {
  const api = res.req.url.startsWith('/api/');
  res.writeHead(status, {'content-type':api ? 'application/json' : 'text/plain; charset=utf-8','cache-control':'no-store','x-content-type-options':'nosniff'});
  res.end(api ? JSON.stringify({detail:message}) : message);
}

function sessionCookie(headers) {
  const cookies = (headers.cookie || '').split(';').map(value => value.trim());
  return cookies.find(value => /^ppt_studio_session=[A-Za-z0-9_-]+$/.test(value));
}

function setSessionCookie(headers, res) {
  for (const cookie of headers.getSetCookie()) {
    const [pair, ...attributes] = cookie.split(';').map(part => part.trim());
    if (!/^ppt_studio_session=(?:[A-Za-z0-9_-]*|"")$/.test(pair)) continue;
    const age = attributes.find(value => /^Max-Age=\d+$/i.test(value));
    res.setHeader('set-cookie', [pair, 'Path=/', 'HttpOnly', 'Secure', 'SameSite=Strict', age].filter(Boolean).join('; '));
  }
}

async function emptySessionBody(req) {
  if (Number(req.headers['content-length']) > 64) return false;
  const chunks = [];
  let bytes = 0;
  for await (const chunk of req.iterator({destroyOnReturn:false})) {
    bytes += chunk.length;
    if (bytes > 64) return false;
    chunks.push(chunk);
  }
  return !bytes || (req.headers['content-type']?.split(';')[0].trim().toLowerCase() === 'application/json' &&
    /^[ \t\r\n]*\{[ \t\r\n]*\}[ \t\r\n]*$/.test(Buffer.concat(chunks).toString('utf8')));
}

function networkIdentity(headers) {
  // Render's public Cloudflare edge overwrites CF-Connecting-IP. Unknown
  // addresses share one bucket, including requests without the edge header.
  const raw = headers['cf-connecting-ip'];
  const family = typeof raw === 'string' ? isIP(raw) : 0;
  if (family === 4) return raw;
  if (family !== 6 || raw.includes('%')) return 'unknown';
  const canonical = new URL('http://['+raw+']/').hostname.slice(1,-1);
  const [before,after] = canonical.split('::');
  const left = before ? before.split(':') : [];
  const right = after ? after.split(':') : [];
  return [...left,...Array(8-left.length-right.length).fill('0'),...right].slice(0,4).join(':')+'/64';
}

function requestLimiter(now) {
  // At most two keys per accepted request. Rotate the whole bounded map once
  // per minute, without storing unbounded rejected networks or cookie strings.
  let minute, total, counts;
  return (network,session) => {
    const current = Math.floor(now()/60_000);
    if (current !== minute) { minute=current; total=0; counts=new Map(); }
    if (total >= 1200 || (counts.get(network) || 0) >= 360 || (session && (counts.get(session) || 0) >= 180)) return false;
    total++;
    counts.set(network,(counts.get(network) || 0)+1);
    if (session) counts.set(session,(counts.get(session) || 0)+1);
    return true;
  };
}

function throttled(res, seconds) {
  res.setHeader('retry-after',String(seconds));
  reply(res,429,seconds === 60 ? 'Too many requests. Try again in one minute.' :
    'Too many presentation requests. Try again in ten minutes.');
}

// The evidence library embeds its build origin in navigation and citation links.
// Retain UTF-8 boundaries and a possible partial origin across response chunks.
async function* publicLinks(source) {
  const decoder = new StringDecoder('utf8');
  let pending = '';
  for await (const bytes of source) {
    pending = (pending + decoder.write(bytes)).replaceAll(engineOrigin, publicOrigin);
    let tail = Math.min(engineOrigin.length - 1, pending.length);
    while (tail && !pending.endsWith(engineOrigin.slice(0,tail))) tail--;
    yield pending.slice(0, pending.length - tail);
    pending = pending.slice(pending.length - tail);
  }
  yield pending + decoder.end();
}

export function createGateway({token, fetchEngine=fetch, budget, checkWrite, now=Date.now} = {}) {
  const configured = typeof token === 'string' && /^[\x21-\x7e]{32,512}$/.test(token);
  const admitRequest = requestLimiter(now);
  const digest = (scope,key) => createHmac('sha256',token).update(scope+'\n'+key).digest('hex');
  const server = http.createServer({headersTimeout:15_000, requestTimeout:180_000}, async (req, res) => {
    const controller = new AbortController();
    res.on('close', () => { if (!res.writableFinished) controller.abort(); });
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(180_000)]);
    try {
      if (req.headers.host?.toLowerCase() !== publicHost) return reply(res,421,'Unknown host');
      if (!/^\/(?!\/)/.test(req.url) || /[\\#]/.test(req.url)) return reply(res,400,'Invalid path');
      const path = req.url.split('?')[0];
      if (/%(?:2f|5c|25|2e|00)/i.test(path) || path.split('/').some(v => v === '..' || v === '.')) {
        return reply(res,400,'Invalid path');
      }
      const read = req.method === 'GET' || req.method === 'HEAD';
      const origin = req.headers.origin;
      const site = req.headers['sec-fetch-site'];
      if (path === '/_leadership/budget') {
        if (req.url !== path || req.method !== 'POST' || origin !== undefined || site !== undefined) return reply(res,404,'Not found');
        if (!configured || !budget) return reply(res,503,'Budget service unavailable');
        await budget(req,res);
        return;
      }
      const native = read ? readApi.test(path) : req.method === 'POST' && writeApi.test(path);
      const library = read ? libraryRead.test(path) : req.method === 'POST' && libraryPost.has(path);
      let upstreamPath = req.url;
      if (native && req.url !== path) {
        const query = req.url.slice(path.length);
        const retry = path.startsWith('/api/rendered/') && query === '?retry=1';
        const preview = path.startsWith('/api/rendered/preview/') && previewQuery.test(query);
        if (!retry && !preview) return reply(res,400,'Unexpected query parameters');
        // The browser gives each rendered draft/retry a unique image URL. The engine
        // authenticates the canonical path and returns private, non-cacheable images.
        upstreamPath = path;
      }
      const indirect = site && !['same-origin','none'].includes(site);
      const publicNavigation = read && !native && req.headers['sec-fetch-mode'] === 'navigate';
      if ((origin !== undefined && origin !== publicOrigin) || (indirect && !publicNavigation) ||
          (!read && origin !== publicOrigin && !(library && !site && !origin && !req.headers.cookie))) {
        return reply(res,403,'Same-origin request required');
      }
      if (!configured) return reply(res,503,'Leadership service is not configured');
      if (req.url === '/healthz' && read) return reply(res,200,'ok');
      const cookie = native ? sessionCookie(req.headers) : undefined;
      let network, session;
      if (native || (req.url === '/readyz' && read)) {
        network = digest('network',networkIdentity(req.headers));
        session = cookie ? digest('session',cookie) : null;
        if (!admitRequest(network,session)) return throttled(res,60);
      }
      if (req.url === '/readyz' && read) {
        const healthy = await engineReady(fetchEngine, token, AbortSignal.any([signal, AbortSignal.timeout(12_000)]));
        return reply(res,healthy ? 200 : 503,healthy ? 'ok' : 'Engine unavailable');
      }
      if (read && ['/studio','/studio/','/studio.html','/studio.html/'].includes(path)) {
        res.writeHead(302,{location:'/', 'cache-control':'no-store'});
        return res.end();
      }
      if (read && path === '/library') { res.writeHead(308,{location:'/library/'+new URL(req.url,publicOrigin).search}); return res.end(); }
      if (!native && !library && !(read && (chatAssets.has(path) || publicAsset.test(path)))) return reply(res,404,'Not found');

      const headers = new Headers({'accept-encoding':'identity'});
      for (const key of ['accept','accept-language','content-type','if-none-match','range','mcp-protocol-version','mcp-method','mcp-name','mcp-session-id','last-event-id']) {
        if (typeof req.headers[key] === 'string') headers.set(key,req.headers[key]);
      }
      if (native) {
        headers.set(gatewayHeader, token);
        headers.set(publicSessionHeader,publicSessionMode);
        if (cookie) headers.set('cookie',cookie);
        if (origin) headers.set('origin',origin);
        if (site) headers.set('sec-fetch-site',site);
      }
      let body;
      if (!read) {
        const opening = path === '/api/session';
        if (opening && !(await emptySessionBody(req))) return reply(res,400,'Expected an empty session request');
        if (native) {
          if (!opening && !cookie) return reply(res,401,'Open a presentation session first');
          if (!checkWrite) return reply(res,503,'Presentation session control unavailable');
          const allowed = await checkWrite({kind:opening ? 'open' : 'write',network,session});
          if (allowed === false) return throttled(res,600);
          if (allowed !== true) return reply(res,503,'Presentation session control unavailable');
        }
        if (opening) {
          headers.set('content-type','application/json');
          body = '{}';
        } else {
          body = Readable.toWeb(req);
          if (req.headers['content-length']) headers.set('content-length',req.headers['content-length']);
        }
      }
      const upstream = await fetchEngine(engineOrigin + upstreamPath,{method:req.method, headers, body,
        ...(body ? {duplex:'half'} : {}), redirect:'manual',signal});
      if (upstream.status >= 300 && upstream.status < 400 && upstream.status !== 304) {
        await upstream.body?.cancel();
        return reply(res,502,'Unexpected engine redirect');
      }
      if (upstream.status >= 500) {
        await upstream.body?.cancel();
        return reply(res,503,'Presentation engine is temporarily unavailable');
      }
      const type = upstream.headers.get('content-type') || '';
      if (path === '/api/preview/deck.pptx') {
        const snapshot = upstream.headers.get('content-location');
        if (/^\/api\/files\/draft-[a-f0-9]{64}\/brief\.pptx$/.test(snapshot || '')) res.setHeader('content-location',snapshot);
      }
      const rewrite = (library || path === '/public-origins.js') && /(?:^text\/|json|javascript|xml)/i.test(type);
      for (const key of ['content-type','content-disposition','retry-after','cache-control','etag','accept-ranges','content-range','referrer-policy','mcp-protocol-version','mcp-session-id']) {
        if (upstream.headers.has(key)) res.setHeader(key,upstream.headers.get(key));
      }
      if (!rewrite && !upstream.headers.has('content-encoding') && upstream.headers.has('content-length')) {
        res.setHeader('content-length',upstream.headers.get('content-length'));
      }
      res.setHeader('x-content-type-options','nosniff');
      if (native) {
        res.setHeader('cache-control','private, no-store');
        if (req.method === 'POST' && ['/api/session','/api/reset','/api/logout'].includes(path)) setSessionCookie(upstream.headers,res);
      }
      res.statusCode = upstream.status;
      if (req.method === 'HEAD' || !upstream.body) { await upstream.body?.cancel(); return res.end(); }
      const stream = Readable.fromWeb(upstream.body);
      if (rewrite) await pipeline(stream, publicLinks, res);
      else await pipeline(stream, res);
    } catch {
      if (res.headersSent || res.destroyed) res.destroy();
      else reply(res,503,'Leadership service is temporarily unavailable');
    }
  });
  return server;
}

async function engineReady(fetchEngine, token, signal) {
  const health = await fetchEngine(engineOrigin+'/healthz',{redirect:'error',signal});
  if (!health.ok || (await health.text()) !== 'ok') { await health.body?.cancel().catch(() => {}); return false; }
  const response = await fetchEngine(engineOrigin+'/api/status',{
    headers:{[gatewayHeader]:token,[publicSessionHeader]:publicSessionMode},redirect:'error',signal,
  });
  if (!response.ok || response.headers.has('set-cookie') || !response.headers.get('content-type')?.includes('application/json')) {
    await response.body?.cancel();
    return false;
  }
  const status = await response.json();
  return status.leadershipGateway === true && status.anonymousSession === true && status.authenticated === false &&
    status.requiresLogin === false && status.nativeAgent === false;
}

export async function startGateway() {
  const { handleLeadershipBudget, checkBrowserWrite } = await import('./leadership-budget.mjs');
  const server = createGateway({token:process.env.PPT_LEADERSHIP_GATEWAY_TOKEN,budget:handleLeadershipBudget,checkWrite:checkBrowserWrite});
  server.listen(Number(process.env.PORT || 10000),'0.0.0.0',()=>console.log('Leadership gateway listening'));
  process.once('SIGTERM', () => server.close());
  process.once('SIGINT', () => server.close());
}
