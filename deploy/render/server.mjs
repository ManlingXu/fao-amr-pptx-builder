import http from 'node:http';
import {timingSafeEqual} from 'node:crypto';
import { open, readFile } from 'node:fs/promises';
import { Readable } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import { pathToFileURL } from 'node:url';
import { leadershipRoute, nativeTeamsAdapter, operatorRoute } from './native-teams.mjs';

const libraryPath = /^\/(?:library\/?$|(?:sources|evidence|coverage|build|assets)(?:\/|$)|api\/(?:v1(?:\/|$)|health$|mcp$)|mcp$|openapi(?:-v2)?\.json$|mcp-connector\.swagger\.json$|robots\.txt$|sitemap\.xml$|404\.html$)/;
const allowedHeaders = ['accept','accept-language','content-type','content-length','cookie','origin','sec-fetch-site','if-none-match','idempotency-key','mcp-protocol-version','mcp-method','mcp-name','mcp-session-id','last-event-id','authorization'];

function settings(config) {
  const env = { OPENAI_MODEL: config.OPENAI_MODEL || 'gpt-6.2-sol' };
  for (const key of ['OPENAI_API_KEY','LIVE_COOLDOWN_SECONDS','LIVE_BUDGET_GRANT','LIVE_STATE_SECRET']) {
    if (config[key]) env[key] = config[key];
  }
  if (env.LIVE_STATE_SECRET) env.PPT_STUDIO_STATE_SECRET = env.LIVE_STATE_SECRET;
  return env;
}

export function createBindings(config, database, migrations) {
  const base = settings(config);
  let pending, ready = false, retryAt = 0;
  return async () => {
    if (!database) return base;
    if (!ready && Date.now() >= retryAt) {
      pending ??= (async () => {
        for (const migration of Array.isArray(migrations) ? migrations : [migrations]) await database.migrate(migration);
        ready = true;
      })().catch(() => {
        retryAt = Date.now() + 30_000;
        console.warn('The request database is unavailable. Live GPT is paused.');
      }).finally(() => { pending = undefined; });
      await pending;
    }
    return ready ? { ...base, DB: database } : base;
  };
}

export function createWebServer({origin,studio,library,bindings,nativeTeams=null,sealedCapsule=null}) {
  const canonical = new URL(origin);
  return http.createServer({headersTimeout:15_000, requestTimeout:90_000}, async (input, output) => {
    const fail = (code,message) => { output.writeHead(code,{'content-type':'text/plain; charset=utf-8','cache-control':'no-store'}); output.end(message); };
    try {
      if (input.url === '/healthz' && (input.method === 'GET' || input.method === 'HEAD')) {
        if (nativeTeams && !await nativeTeams.ready()) return fail(503,'Evidence service warming or unavailable');
        output.writeHead(200,{'cache-control':'no-store'});
        output.end('ok');
        return;
      }
      if (input.headers.host?.toLowerCase() !== canonical.host.toLowerCase()) return fail(421,'Unknown host');
      if (sealedCapsule && input.url.startsWith('/stage-capsule/')) {
        if (!['GET','HEAD'].includes(input.method) || input.url !== '/stage-capsule/'+sealedCapsule.sha) {
          return fail(404,'Unknown staging capsule');
        }
        const file = await open(sealedCapsule.file);
        try {
          output.writeHead(200,{'content-length':(await file.stat()).size,
            'content-type':'application/octet-stream','cache-control':'no-store','x-content-type-options':'nosniff'});
          if (input.method === 'HEAD') output.end();
          else await pipeline(file.createReadStream(),output);
        } finally { await file.close(); }
        return;
      }
      if (!/^\/(?!\/)/.test(input.url) || input.url.includes('\\')) return fail(400,'Invalid request path');
      let u = new URL(input.url, canonical.origin);
      const studioEvidenceAsset = ['/evidence/notes.json','/evidence/knowledge.mjs'].includes(u.pathname);
      const libraryRequest = !studioEvidenceAsset && libraryPath.test(u.pathname);
      if (u.pathname === '/library' && ['GET','HEAD'].includes(input.method)) { output.writeHead(308,{location:'/library/'+u.search}); output.end(); return; }
      if (u.pathname === '/library/') u.pathname = '/';
      const headers = new Headers();
      for (const name of allowedHeaders) {
        const value = input.headers[name];
        if (typeof value === 'string') headers.set(name,value);
      }
      if (nativeTeams && !libraryRequest && operatorRoute(input.method, u) &&
          typeof input.headers['x-amr-evaluation'] === 'string') {
        headers.set('x-amr-evaluation',input.headers['x-amr-evaluation']);
      }
      const offered = input.headers['x-amr-leadership-gateway'];
      if (offered !== undefined && nativeTeams && leadershipRoute(input.method, u)) {
        const expected = process.env.PPT_LEADERSHIP_GATEWAY_TOKEN || '';
        const a = Buffer.from(typeof offered === 'string' ? offered : '');
        const b = Buffer.from(expected);
        if (expected.trim().length < 32 || a.length !== b.length || !timingSafeEqual(a,b)) {
          return fail(403,'Unknown leadership gateway');
        }
        headers.set('x-amr-leadership-gateway',expected);
        const protocol = input.headers['x-amr-public-session'];
        if (protocol !== undefined) {
          if (protocol !== 'anonymous-v1') return fail(403,'Unknown public session protocol');
          headers.set('x-amr-public-session', protocol);
        }
      }
      // Only the configured origin defines the public scheme/host. Address headers
      // supplied by the visitor never become trusted quota identities.
      const hasBody = input.method !== 'GET' && input.method !== 'HEAD';
      const request = new Request(u,{method:input.method,headers,...(hasBody ? {body:Readable.toWeb(input),duplex:'half'} : {})});
      const nativeResponse = nativeTeams ? await nativeTeams(request) : null;
      const response = nativeResponse || (libraryRequest ? await library.fetch(request) : await studio.fetch(request,u.pathname.startsWith('/api/live/') ? await bindings() : {},{}));
      output.statusCode = response.status;
      for (const [key,value] of response.headers) if (key !== 'set-cookie') output.setHeader(key,value);
      const cookies = response.headers.getSetCookie();
      if (cookies.length) output.setHeader('set-cookie',cookies);
      if (input.method === 'HEAD' || !response.body) output.end();
      else await pipeline(Readable.fromWeb(response.body),output);
    } catch {
      if (output.headersSent || output.destroyed) { output.destroy(); return; }
      fail(500,'Request could not be completed');
    }
  });
}

async function main(){
  const port = Number(process.env.PORT || 10000);
  const origin = process.env.PUBLIC_ORIGIN || process.env.RENDER_EXTERNAL_URL || `http://127.0.0.1:${port}`;
  const {default:studio} = await import('./built/studio.mjs');
  // The standalone evidence library is large. Teams native sessions can start
  // and render a PowerPoint before any visitor opens the library.
  const library = process.env.PPT_NATIVE_TEAMS_UPSTREAM
    ? {async fetch(request) { return (await import('./built/library.mjs')).default.fetch(request); }}
    : (await import('./built/library.mjs')).default;
  const canonical = new URL(origin).origin;
  // Both tools are in this process. Use the same published API without sending
  // publisher lookups through the hosting provider's external ingress.
  const nativeFetch = globalThis.fetch;
  globalThis.fetch = (input,init) => {
    const url = new URL(input instanceof Request ? input.url : input);
    if (url.origin === canonical && ['/api/v1/assess','/api/v1/decks/build'].includes(url.pathname)) {
      return library.fetch(new Request(input,init));
    }
    return nativeFetch(input,init);
  };
  let database;
  try {
    if (process.env.DATABASE_URL) {
      const {createDatabase} = await import('./db.mjs');
      database = createDatabase({connectionString:process.env.DATABASE_URL});
    }
  }
  catch { console.warn('The request database is not configured. Live GPT is paused.'); }
  const migrations = await Promise.all(['0000_live_quota.sql','0001_recent_turns.sql'].map(name =>
    readFile(new URL('./vendor/studio/drizzle/'+name,import.meta.url),'utf8')));
  const nativeTeams=nativeTeamsAdapter(process.env.PPT_NATIVE_TEAMS_UPSTREAM,origin);
  if(nativeTeams && !['127.0.0.1','localhost','[::1]'].includes(new URL(origin).hostname)
      && !process.env.PPT_STUDIO_USER_PASSWORD && process.env.PPT_STUDIO_PUBLIC_GUESTS !== '1'){
    throw Error('Configure a guest password or explicitly enable public offline Teams sessions.');
  }
  const sealedSha = process.env.PPT_STAGE_SEALED_SHA256 || '';
  const sealedCapsule = nativeTeams && /^[a-f0-9]{64}$/.test(sealedSha) ? {sha:sealedSha,file:'/app/staging.sealed'} : null;
  const server = createWebServer({origin,studio,library,bindings:createBindings(process.env,database,migrations),nativeTeams,sealedCapsule});
  server.listen(port,'0.0.0.0',()=>console.log(`Studio listening on port ${port}`));
  const stop = () => server.close(async ()=> { await database?.close(); });
  process.once('SIGTERM',stop);process.once('SIGINT',stop);
}
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) await main();
