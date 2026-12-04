// Optional same-origin adapter for a provisioned, loopback presentation engine.
// Only the Teams session contract crosses this boundary.
const reads = /^\/api\/(?:session|status|history|files\/[\w.-]+\/[\w.-]+|preview\/[\w.:%/-]+|preview-assets\/(?:jszip\.min\.js|deck-reader\.js)|rendered\/[\w.-]+\/\d+\.png)$/;
const writes = /^\/api\/(?:chat|export|template|reset|login|logout|evaluation\/(?:challenge|activate|audit|card|close))$/;
const stagingOrigin = 'https://amr-teams-controlled-staging-uq1u.onrender.com';
const leadershipOrigin = 'https://amr-studio-demo.onrender.com';
const ownerOrigin = 'http://127.0.0.1:8769';
const acceptance = /^\/api\/acceptance\/(?:challenge|activate|audit|close)$/;
const phase = /^\/api\/phase\/(?:challenge|activate|models|select|estimate|card|audit|close)$/;
const personalRestore = /^\/api\/personal-restore\/(?:challenge|activate)$/;
const evaluation = /^\/api\/evaluation\/(?:challenge|activate|audit|card|close)$/;

export function leadershipRoute(method, url) {
  if (url.origin !== stagingOrigin || url.search) return false;
  return ['GET','HEAD'].includes(method) ? reads.test(url.pathname)
    : method === 'POST' && /^\/api\/(?:session|chat|export|template|reset|login|logout)$/.test(url.pathname);
}

export function operatorRoute(method, url) {
  return method === 'POST' && (evaluation.test(url.pathname)
    || url.origin === stagingOrigin && (acceptance.test(url.pathname) || personalRestore.test(url.pathname)
        || phase.test(url.pathname) || url.pathname === '/api/owner-handoff/prepare'));
}

export function nativeTeamsAdapter(upstream, publicOrigin, fetchImpl=fetch) {
  if (!upstream) return null;
  const origin=new URL(publicOrigin).origin;
  const local=new URL(upstream);
  if (local.protocol!=='http:' || !['127.0.0.1','[::1]'].includes(local.hostname)
      || local.username || local.password || local.pathname!=='/' || local.search || local.hash) {
    throw Error('The native Teams backend must be a loopback HTTP origin.');
  }
  const forward = async request=>{
    const url=new URL(request.url), method=request.method;
    const get=method==='GET'||method==='HEAD';
    const leadership = request.headers.has('x-amr-leadership-gateway');
    if (leadership && !leadershipRoute(method, url)) return new Response(null,{status:404});
    const protocol = request.headers.get('x-amr-public-session');
    const anonymous = leadership && protocol === 'anonymous-v1';
    const startSession = method === 'POST' && url.pathname === '/api/session';
    if (protocol !== null && !anonymous) return new Response(null,{status:403});
    if ((startSession && !anonymous) || (anonymous && url.pathname === '/api/login')) return new Response(null,{status:404});
    const operator = operatorRoute(method, url) && url.origin === origin;
    const claim = url.pathname === '/api/owner-handoff/claim' && method === 'POST'
      && origin === stagingOrigin && url.origin === origin && !url.search;
    if(url.pathname.startsWith('/api/owner-handoff/') && !claim && !(operator && !url.search)) {
      return new Response(null,{status:404});
    }
    if((url.pathname.startsWith('/api/acceptance/') || url.pathname.startsWith('/api/personal-restore/')
        || url.pathname.startsWith('/api/phase/')) && !operator) {
      return new Response(null,{status:404});
    }
    if (!(operator || claim || startSession || get && (url.pathname==='/edition.js' || reads.test(url.pathname)) ||
        method==='POST' && writes.test(url.pathname))) {
      if(url.pathname.startsWith('/api/live/'))return new Response('Offline native slide workflow',{status:404});
      return null;
    }
    if (claim && request.headers.get('origin') !== ownerOrigin) {
      return new Response('Open your private owner access page.',{status:403});
    }
    if (!claim && !get && (request.headers.get('sec-fetch-site')==='cross-site' ||
        (leadership ? request.headers.get('origin') !== leadershipOrigin
          : request.headers.has('origin') && request.headers.get('origin')!==origin))) {
      return new Response('Same-origin request required',{status:403});
    }
    const headers=new Headers();
    if (leadership) headers.set('x-amr-leadership-gateway', request.headers.get('x-amr-leadership-gateway'));
    if (anonymous) headers.set('x-amr-public-session', protocol);
    const cookie=(request.headers.get('cookie')||'').split(';').map(s=>s.trim()).find(s=>s.startsWith('ppt_studio_session='));
    if(cookie && !claim)headers.set('cookie',cookie);
    if(operator && request.headers.has('x-amr-evaluation')){
      headers.set('x-amr-evaluation',request.headers.get('x-amr-evaluation'));
    }
    if(!get)headers.set('origin',local.origin);
    for(const name of ['content-type','content-length','accept']){
      if(request.headers.has(name))headers.set(name,request.headers.get(name));
    }
    try{
      const response=await fetchImpl(new URL(url.pathname+url.search,local.origin),
        {method,headers,redirect:'error',signal:AbortSignal.timeout(150000),...(!get?{body:request.body,duplex:'half'}:{})});
      const out=new Headers({'cache-control':'private, no-store','x-content-type-options':'nosniff'});
      for(const name of ['content-type','content-disposition','retry-after']){
        if(response.headers.has(name))out.set(name,response.headers.get(name));
      }
      if (url.pathname === '/api/preview/deck.pptx') {
        const handle = response.headers.get('content-location');
        if (/^\/api\/files\/draft-[a-f0-9]{64}\/brief\.pptx$/.test(handle || '')) out.set('content-location', handle);
      }
      for(const value of response.headers.getSetCookie()){
        if(value.startsWith('ppt_studio_session='))out.append('set-cookie',value+(origin.startsWith('https://')?'; Secure':''));
      }
      if(claim && response.ok && out.has('set-cookie')){
        await response.body?.cancel();
        out.set('location','/');
        return new Response(null,{status:303,headers:out});
      }
      return new Response(response.body,{status:response.status,headers:out});
    }catch{return new Response('The native presentation service is unavailable.',{status:503});}
  };
  forward.ready = async () => {
    try {
      const result = await fetchImpl(new URL('/internal/ready',local), {redirect:'error',signal:AbortSignal.timeout(3500)});
      return result.status === 204;
    } catch { return false; }
  };
  return forward;
}
