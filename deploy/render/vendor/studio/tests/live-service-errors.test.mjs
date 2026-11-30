import test from 'node:test';
import assert from 'node:assert/strict';
import {model, publicFailure} from '../src/originals/model.mjs';

test('a failed model call gives safe, actionable feedback and makes just one request', async()=>{
  for (const [status,payload,reason] of [
    [429,{error:{code:'insufficient_quota'}},'api_quota'],
    [429,{error:{code:'rate_limit_exceeded'}},'api_rate_limit'],
    [403,{error:{message:'private provider details'}},'api_access'],
    [503,{},'api_unavailable'],
    [200,{status:'incomplete',incomplete_details:{reason:'max_output_tokens'}},'output_limit'],
    [200,{status:'completed',output:[]},'invalid_output']
  ]) {
    let calls=0;
    const fetcher=async()=>{calls++;return Response.json(payload,{status});};
    await assert.rejects(model(fetcher,{OPENAI_API_KEY:'sample'},'test',{},'',{},100,()=>{}),err=>{
      const diagnostic=publicFailure(err);
      assert.equal(diagnostic.reason,reason);
      assert.doesNotMatch(diagnostic.message,/private provider details/);
      return true;
    });
    assert.equal(calls,1);
  }
  assert.equal(publicFailure(new Error('untrusted text')),null);
});

test('replaying a failed turn returns the original diagnostic without another provider call', async()=>{
  const {DatabaseSync}=await import('node:sqlite');
  const {readFileSync}=await import('node:fs');
  const {createLiveRouter}=await import('../src/router.mjs');
  const sql=new DatabaseSync(':memory:');
  try{
    sql.exec(readFileSync(new URL('../drizzle/0000_live_quota.sql',import.meta.url),'utf8'));
    const DB={prepare(query){const stmt=sql.prepare(query);return {bind(...args){return {
      async run(){return {meta:{changes:Number(stmt.run(...args).changes)}};},
      async first(){return stmt.get(...args);}
    };}};}};
    let calls=0;
    const handler=createLiveRouter(async()=>model(async()=>{
      calls++;
      return Response.json({error:{code:'rate_limit_exceeded'}},{status:429});
    },{OPENAI_API_KEY:'test-key'},'example',{},'',{},50,()=>{}));
    const base='https://example.org', env={DB,OPENAI_API_KEY:'test-key',LIVE_COOLDOWN_SECONDS:'0'};
    const status=await handler(new Request(base+'/api/live/status'),env,{},()=>{});
    const cookie=status.headers.get('Set-Cookie').split(';')[0];
    const body=JSON.stringify({action:'chat',message:'Find a policy briefing.',requestId:crypto.randomUUID()});
    const send=()=>handler(new Request(base+'/api/live/chat',{method:'POST',headers:{Origin:base,Cookie:cookie,'Content-Type':'application/json'},body}),env,{},()=>{});
    for(const attempt of [1,2]){
      const response=await send();
      assert.equal(response.status,429,'attempt '+attempt);
      const json=await response.json();
      assert.equal(json.code,'model_failed');
      assert.equal(json.reason,'api_rate_limit');
      assert.match(json.message,/limiting requests/);
    }
    assert.equal(calls,1);
  }finally{sql.close();}
});
