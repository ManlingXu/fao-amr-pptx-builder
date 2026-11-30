import { liveTurn } from './live.mjs';
import {failureDescription,publicFailure} from './originals/model.mjs';

const MAX_INPUT = 64 * 1024;
const MAX_RESULT = 512 * 1024;
const REPLAY_SECONDS = 24 * 60 * 60;
const SESSION = '__Host-pptlive';
const UUID = /^[\da-f]{8}-[\da-f]{4}-[1-8][\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/i;
const encoder = new TextEncoder();

const reasons = {
  ready: 'Live GPT is available.',
  missing_key: 'Live GPT is awaiting the host’s OpenAI API key. The browser demo is available.',
  missing_database: 'Live GPT is awaiting its request database. The browser demo is available.',
  quota_storage_unavailable: 'The request database is unavailable. Try again later.',
  configuration_error: 'The host’s live service settings are invalid. The browser demo is available.',
  cooldown: 'Please allow a few seconds between live turns.',
  in_progress: 'This live turn is already processing. Retry the same turn shortly.',
  recover_failed: 'This attempted turn has been recorded. Its result is unavailable. No model request was repeated.',
  different_request: 'This request ID is already in use. Use a new ID for a different turn.',
  model_failed: 'The model service could not complete this turn. No automatic paid retry was made.',
  bad_origin: 'Send the request from the presentation builder site.',
  unsupported_type: 'Send a JSON request with Content-Type application/json.',
  bad_request: 'The live request contains an unsupported field or value.',
  oversized: 'This live request exceeds the allowed size.',
  not_found: 'Live API route not found.',
  method: 'HTTP method not supported on this route.'
};

function numberSetting(raw, defaultValue, min, max) {
  if (raw === undefined || raw === null || raw === '') return defaultValue;
  if (!/^\d{1,5}$/.test(String(raw))) throw new Error('invalid configuration');
  return Math.max(min, Math.min(max, Number(raw)));
}

function settings(env) {
  const grant = String(env.LIVE_BUDGET_GRANT ?? 'live-demo-v1').trim();
  if (!/^[\w.-]{1,80}$/.test(grant)) throw new Error('invalid grant');
  return {
    grant,
    cooldown: numberSetting(env.LIVE_COOLDOWN_SECONDS, 2, 0, 3600)
  };
}

function bindings(env) {
  const db = env[env.LIVE_DB_BINDING || 'DB'];
  return { configured: typeof env.OPENAI_API_KEY === 'string' && !!env.OPENAI_API_KEY.trim(),
    databaseBound: !!db && typeof db.prepare === 'function', db };
}

function json(data, status = 200, extra = {}) {
  return new Response(JSON.stringify(data), {status, headers: {
    'Content-Type':'application/json; charset=utf-8','Cache-Control':'private, no-store',
    'X-Content-Type-Options':'nosniff', ...extra
  }});
}

function error(reason, status, extra = {}) {
  const message = reasons[reason];
  return json({error:reason, code:reason, reason, message, detail:message}, status, extra);
}

function modelErrorResponse(issue,status,headers) {
  if(!issue)return error('model_failed',status,headers);
  return json({error:'model_failed',code:'model_failed',reason:issue.reason,message:issue.message,detail:issue.message},status,headers);
}

function b64(bytes) {
  let bin = '';
  for (let i=0; i<bytes.length; i+=4096) bin += String.fromCharCode(...bytes.subarray(i,i+4096));
  return btoa(bin).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');
}

function unb64(value) {
  return Uint8Array.from(atob(value.replace(/-/g,'+').replace(/_/g,'/')), c => c.charCodeAt(0));
}

async function secretsFor(env) {
  // A host can set a separate stable private state key when rotating provider credentials.
  const material = String(env.LIVE_STATE_SECRET || env.OPENAI_API_KEY);
  const derive = async label => crypto.subtle.digest('SHA-256', encoder.encode('ppt-builder-live/v1/'+label+'\u0000'+material));
  const signer = await crypto.subtle.importKey('raw', await derive('sign'), {name:'HMAC',hash:'SHA-256'}, false, ['sign','verify']);
  const cipher = await crypto.subtle.importKey('raw', await derive('result'), 'AES-GCM', false, ['encrypt','decrypt']);
  const sign = async text => b64(new Uint8Array(await crypto.subtle.sign('HMAC',signer,encoder.encode(text))));
  return {signer,cipher,sign};
}

async function identities(request, keys) {
  const cookie = (request.headers.get('Cookie') || '').split(';').map(s => s.trim()).find(s => s.startsWith(SESSION+'='));
  const [previous, signature] = (cookie || '').slice(SESSION.length+1).split('.');
  let id;
  if (UUID.test(previous || '') && /^[\w-]{43}$/.test(signature || '')) {
    const valid = await crypto.subtle.verify('HMAC',keys.signer,unb64(signature),encoder.encode('cookie/'+previous));
    if (valid) id = previous;
  }
  let setCookie;
  if (!id) {
    id = crypto.randomUUID();
    setCookie = SESSION+'='+id+'.'+await keys.sign('cookie/'+id)+'; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=2592000';
  }
  // The edge sets CF-Connecting-IP. With no trusted network identity, all anonymous
  // clients share the guarded fallback pool. Never trust arbitrary X-Forwarded-For.
  const address = request.headers.get('CF-Connecting-IP') || 'unavailable';
  return {visitor:await keys.sign('visitor/'+id), network:await keys.sign('address/'+address), setCookie};
}

async function seal(keys, plaintext, context) {
  const bytes=encoder.encode(plaintext);
  if(bytes.length>MAX_RESULT) throw new Error('invalid model result');
  const nonce=crypto.getRandomValues(new Uint8Array(12));
  const encrypted=await crypto.subtle.encrypt({name:'AES-GCM',iv:nonce,additionalData:encoder.encode(context)},keys.cipher,bytes);
  return b64(nonce)+'.'+b64(new Uint8Array(encrypted));
}

async function openResult(keys, value, context) {
  const [nonce,ciphertext]=value.split('.');
  const bytes=await crypto.subtle.decrypt({name:'AES-GCM',iv:unb64(nonce),additionalData:encoder.encode(context)},keys.cipher,unb64(ciphertext));
  return JSON.parse(new TextDecoder().decode(bytes));
}

const recentTurns = `FROM ppt_live_turns WHERE grant_id = ? AND created_at > ?
    AND (visitor_id = ? OR network_id = ?)`;

async function claim(db,cfg,who,body,hash,now) {
  // A single SQLite write serializes competing reservations and retains old IDs for retries.
  const sql = `INSERT INTO ppt_live_turns
    (grant_id,request_id,visitor_id,network_id,request_hash,created_at,status)
    SELECT ?,?,?,?,?,?,'reserved' WHERE NOT EXISTS (SELECT 1 ${recentTurns})
    ON CONFLICT(grant_id,request_id) DO NOTHING`;
  const result = await db.prepare(sql).bind(cfg.grant,body.requestId,who.visitor,who.network,hash,now,
    cfg.grant,now-cfg.cooldown,who.visitor,who.network).run();
  return result.meta?.changes === 1;
}

class RequestIssue extends Error {
  constructor(reason='bad_request') {super(reason);this.reason=reason;}
}
function record(x) {return x!==null && typeof x==='object' && !Array.isArray(x);}
function exact(obj, allowed) {
  if(!record(obj) || Object.keys(obj).some(k=>!allowed.includes(k))) throw new RequestIssue();
}
function str(value,max,min=0) {
  if(typeof value!=='string' || value.length>max || value.trim().length<min || /[\u0000-\u0008\u000b\u000c\u000e-\u001f]/.test(value)) throw new RequestIssue();
  return value;
}
function optStr(obj,key,max,result) { if(obj[key]!==undefined) result[key]=str(obj[key],max); }
function choice(val,values) {if(!values.includes(val))throw new RequestIssue();return val;}
function int(val,min,max) {if(!Number.isInteger(val)||val<min||val>max)throw new RequestIssue();return val;}

function validate(raw, headerId) {
  exact(raw,['requestId','message','action','history','slides','recentSources','topic','brief','language','previousLanguage','theme','count','settings']);
  const id=raw.requestId ?? headerId;
  if(!UUID.test(id || '') || (headerId && id!==headerId))throw new RequestIssue();
  const action=choice(raw.action??'chat',['chat','generate','export']);
  const body={requestId:id.toLowerCase(), action, message:str(raw.message??'',1600,action==='chat'?1:0)};
  optStr(raw,'topic',300,body);optStr(raw,'brief',1600,body);optStr(raw,'language',65,body);optStr(raw,'previousLanguage',65,body);
  if(raw.theme!==undefined)body.theme=choice(raw.theme,['slate','teal','sand']);
  if(raw.count!==undefined)body.count=int(raw.count,1,20);
  if(raw.recentSources!==undefined){
    if(!Array.isArray(raw.recentSources)||raw.recentSources.length>32)throw new RequestIssue();
    body.recentSources=raw.recentSources.map(id=>{
      if(typeof id!=='string'||!/^P[1-9]\d{0,3}\.[1-9]\d{0,4}$/.test(id))throw new RequestIssue();
      return id;
    });
  }
  if(raw.settings!==undefined){
    const s=raw.settings;exact(s,['language','count','countExact','audience','template','mode','min_year','model']);
    body.settings={}; for(const [key,max] of [['language',65],['audience',180],['template',60],['mode',32],['model',40]])optStr(s,key,max,body.settings);
    if(s.count!==undefined)body.settings.count=int(s.count,1,20);
    if(s.countExact!==undefined){
      if(typeof s.countExact!=='boolean')throw new RequestIssue();
      body.settings.countExact=s.countExact;
    }
    if(s.min_year!==undefined && s.min_year!==null)body.settings.min_year=int(s.min_year,1900,2100);
  }
  if(raw.history!==undefined) {
    if(!Array.isArray(raw.history)||raw.history.length>8)throw new RequestIssue();
    body.history=raw.history.map(m=>{exact(m,['role','content']);return {role:choice(m.role,['user','assistant']),content:str(m.content,700)};});
  }
  if(raw.slides!==undefined) {
    if(!Array.isArray(raw.slides)||raw.slides.length>20)throw new RequestIssue();
    body.slides=raw.slides.map(s=>{
      // Only fields used to recover a grounded outline reach the model. Ignore
      // bounded view-only fields so clients can submit the previous response.
      if(!record(s)||Object.keys(s).length>30)throw new RequestIssue();
      const row={};for(const [key,max] of [['evidenceId',180],['sourceId',180],['title',360],['summary',1400],['notes',1600]])optStr(s,key,max,row);
      for(const [key,limit,size] of [['sourceKeys',32,20],['evidenceFields',16,60]]){
        if(s[key]===undefined)continue;
        if(!Array.isArray(s[key])||s[key].length>limit)throw new RequestIssue();
        row[key]=s[key].map(v=>str(v,size,1));
      }
      if(s.proof!==undefined) {
        if(typeof s.proof!=='string' || !/^[0-9a-f]{64}$/.test(s.proof))throw new RequestIssue();
        row.proof=s.proof;
      }
      if(s.comparison!==undefined){
        const c=s.comparison;exact(c,['measure','unit','points']);
        if(!Array.isArray(c.points)||c.points.length<2||c.points.length>4)throw new RequestIssue();
        row.comparison={measure:str(c.measure,90,1),unit:str(c.unit,24,1),points:c.points.map(p=>{
          exact(p,['label','value']);if(!Number.isFinite(p.value)||p.value<0||p.value>1e12)throw new RequestIssue();
          return {label:str(p.label,65,1),value:p.value};
        })};
      }
      if(s.adapted!==undefined) {
        if(typeof s.adapted!=='boolean')throw new RequestIssue();
        row.adapted=s.adapted;
      }
      if(s.page!==undefined)row.page=int(s.page,1,20000);
      if(!row.evidenceId && !(row.sourceId && row.page))throw new RequestIssue();
      return row;
    });
  }
  return body;
}

async function readBody(request) {
  if((request.headers.get('Content-Type')||'').split(';')[0].trim().toLowerCase()!=='application/json')throw new RequestIssue('unsupported_type');
  if(Number(request.headers.get('Content-Length'))>MAX_INPUT)throw new RequestIssue('oversized');
  const reader=request.body?.getReader();
  if(!reader)throw new RequestIssue();
  const chunks=[];let length=0;
  try {
    while(true){
      const {done,value}=await reader.read(); if(done)break;
      length+=value.byteLength;
      if(length>MAX_INPUT){await reader.cancel();throw new RequestIssue('oversized');}
      chunks.push(value);
    }
  }finally{reader.releaseLock();}
  const bytes=new Uint8Array(length);let at=0;
  for(const chunk of chunks){bytes.set(chunk,at);at+=chunk.byteLength;}
  let parsed;
  try{parsed=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));}catch{throw new RequestIssue();}
  return validate(parsed,request.headers.get('Idempotency-Key'));
}

function safeFailStatus(err) {
  return [400,422,429,502,503,504].includes(err?.status) ? err.status : 502;
}
function sessionBinding(db) {
  return typeof db.withSession==='function'?db.withSession('first-primary'):db;
}

function purgeOldResults(db, now) {
  return db.prepare("UPDATE ppt_live_turns SET result_cipher=NULL WHERE result_cipher IS NOT NULL AND created_at<=?")
    .bind(now-REPLAY_SECONDS).run();
}

export function createLiveRouter(runLive) {
  return async function handle(request,env,ctx,serveStatic) {
    const {pathname,origin}=new URL(request.url);
    if(!pathname.startsWith('/api/live/')) return serveStatic(request);
    const statusPath=pathname==='/api/live/status';
    if(!statusPath && pathname!=='/api/live/chat')return error('not_found',404);
    const method=statusPath?'GET':'POST';
    if(request.method!==method)return error('method',405,{Allow:method});
    if(!statusPath && (request.headers.get('Origin')!==origin || request.headers.get('Sec-Fetch-Site')==='cross-site'))return error('bad_origin',403);
    const binding=bindings(env);
    const base={configured:binding.configured,databaseBound:binding.databaseBound,...(env.PPT_CORPUS_COVERAGE?{originalLibrary:env.PPT_CORPUS_COVERAGE}: {})};
    const status=(reason,headers={})=>json({...base,available:reason==='ready',reason,message:reasons[reason]},200,headers);
    const off=!base.configured?'missing_key':!base.databaseBound?'missing_database':null;
    let cfg, disabled=off;
    if(!disabled) {
      try{cfg=settings(env);}
      catch{disabled='configuration_error';}
    }
    const now=Math.floor(Date.now()/1000);
    if(disabled) {
      // Expire cached outputs even while the live service is disabled.
      if(binding.databaseBound) {
        try{await purgeOldResults(sessionBinding(binding.db),now);}catch{}
      }
      return statusPath?status(disabled):error(disabled,503);
    }

    let body;
    if(!statusPath) {
      try{body=await readBody(request);}
      catch(failure){
        const why=failure instanceof RequestIssue?failure.reason:'bad_request';
        return error(why,why==='oversized'?413:why==='unsupported_type'?415:400);
      }
    }
    let headers={};
    try {
      const db=sessionBinding(binding.db);
      const keys=await secretsFor(env);
      const who=await identities(request,keys);
      if(who.setCookie)headers={'Set-Cookie':who.setCookie};
      await purgeOldResults(db,now);
      if(statusPath)return status('ready',headers);
      // Only responses produced under the current evidence rules may be replayed.
      const requestHash=await keys.sign('request/originals-v8/'+JSON.stringify(body));
      const context=cfg.grant+'/'+body.requestId+'/'+who.visitor;
      if(!await claim(db,cfg,who,body,requestHash,now)) {
        const existing=await db.prepare('SELECT visitor_id,request_hash,created_at,status,result_cipher,failure_status FROM ppt_live_turns WHERE grant_id=? AND request_id=?')
          .bind(cfg.grant,body.requestId).first();
        if(existing){
          if(existing.visitor_id!==who.visitor || existing.request_hash!==requestHash)return error('different_request',409,headers);
          if(existing.status==='completed' && existing.result_cipher) {
            try{return json(await openResult(keys,existing.result_cipher,context),200,headers);}
            catch{return error('recover_failed',503,headers);}
          }
          if(existing.status==='completed' || (existing.status==='reserved' && now-Number(existing.created_at)>900))return error('recover_failed',503,headers);
          if(existing.status==='failed'){
            let issue=null;
            if(existing.result_cipher){
              try{issue=failureDescription((await openResult(keys,existing.result_cipher,context)).reason);}catch{}
            }
            return modelErrorResponse(issue,safeFailStatus({status:existing.failure_status}),headers);
          }
          return error('in_progress',409,{...headers,'Retry-After':'4'});
        }
        const recent=await db.prepare(`SELECT MAX(created_at) AS last_at ${recentTurns}`)
          .bind(cfg.grant,now-cfg.cooldown,who.visitor,who.network).first();
        const seconds=Math.max(1,Number(recent?.last_at)+cfg.cooldown-now);
        return error('cooldown',429,{...headers,'Retry-After':String(seconds)});
      }
      let result;
      try {
        result=await runLive({body,env,fetcher:fetch,visitor:who.visitor});
        if(!record(result))throw new Error('invalid result');
      } catch(failure) {
        const code=safeFailStatus(failure),issue=publicFailure(failure);
        const detail=issue?await seal(keys,JSON.stringify({reason:issue.reason}),context):null;
        await db.prepare("UPDATE ppt_live_turns SET status='failed',failure_status=?,result_cipher=? WHERE grant_id=? AND request_id=? AND status='reserved'")
          .bind(code,detail,cfg.grant,body.requestId).run();
        console.warn('Live turn incomplete',code,issue?.reason || 'unclassified');
        return modelErrorResponse(issue,code,headers);
      }
      // The unencrypted conversation is never persisted. A retry with the same
      // visitor + request ID can recover the original result without another charge.
      const plain=JSON.stringify(result);
      const sealed=await seal(keys,plain,context);
      const saved=await db.prepare("UPDATE ppt_live_turns SET result_cipher=?,status='completed' WHERE grant_id=? AND request_id=? AND status='reserved'")
        .bind(sealed,cfg.grant,body.requestId).run();
      if(saved.meta?.changes!==1)return error('recover_failed',503,headers);
      return json(result,200,headers);
    } catch {
      return statusPath?status('quota_storage_unavailable',headers):error('quota_storage_unavailable',503,headers);
    }
  };
}

export const route=createLiveRouter(liveTurn);
