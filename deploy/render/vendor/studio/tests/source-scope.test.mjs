import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync,existsSync} from 'node:fs';
import {gunzipSync} from 'node:zlib';
import {createOriginalLibrary} from '../src/originals/library.mjs';
import {originalTurn} from '../src/originals/agent.mjs';
import {readBrief} from '../src/evidence/brief-request.mjs';

const file=process.env.PPT_PRIVATE_CORPUS_FILE||new URL('../.sites-runtime/originals/private-corpus.json.gz',import.meta.url);
const lib=existsSync(file)?createOriginalLibrary(JSON.parse(gunzipSync(readFileSync(file)))):null;

test('an unresolved source restriction cannot become a whole-library search', {skip:!lib}, ()=>{
  const unknown='S99999', terms='veterinary surveillance';
  for (const plan of [{sourceIds:[unknown]}, {queries:[{terms,source:unknown,page:6}]}]) {
    assert.deepEqual(lib.search(terms,plan,8),[]);
    assert.deepEqual(lib.neighbors([...lib.pages.values()].slice(0,1),plan,8),[]);
  }
});

test('a repair keeps each explicit original page in its own specified edition', {skip:!lib}, ()=>{
  const reports=['2024','2025'].map(y=>lib.namedReport('UK-VARSS '+y));
  const queries=reports.map((source,i)=>({terms:'veterinary surveillance',source,page:i?6:3}));
  const plan={timeScope:'historical',sourceIds:reports,queries};
  const pageKeys=queries.map(q=>'P'+q.source.slice(1)+'.'+q.page);
  const first=lib.search('surveillance',plan);
  assert.deepEqual(new Set(first.map(p=>p.key)),new Set(pageKeys));
  assert.deepEqual(lib.neighbors(first,plan),[]);
  const remaining=lib.neighbors(first.slice(0,1),plan);
  assert.ok(remaining.every(p=>p.key===pageKeys[1]));
  const unrestricted={sourceIds:[reports[1]],queries:[{source:reports[1],terms:'surveillance',page:0}]};
  const others=lib.neighbors(first,unrestricted);
  assert.ok(others.length>1);
  assert.ok(others.every(p=>p.s===lib.resolveSource(reports[1])));
});

test('an explicit total takes precedence over a stale plan count, relative expansions add to the current draft', {skip:!lib}, async()=>{
  const source=lib.namedReport('UK-VARSS 2025'), brief='Create a briefing from the UK-VARSS report for 2025.';
  let edit=false,operation='expand',count=2,scope='library';
  let writes=0;
  async function provider(_url,options){
    const req=JSON.parse(options.body),data=JSON.parse(req.input);
    let out;
    switch(req.text.format.name){
      case 'original_page_work':
        out={intent:edit?'edit':'create',edit:edit?operation:'none',scope,
          subject:'Veterinary surveillance',language:'en',count,timeScope:'historical',sourceIds:[source],
          queries:[{source,terms:'sales surveillance',page:0}],targets:[],groups:[]};break;
      case 'write_from_originals': {
        writes++;
        const pages=data.originalPages.filter(p=>p.material.some(f=>f.field==='slide text'));
        out={topic:'Surveillance',gap:'',items:pages.slice(0,data.requestedItems).map(p=>{
          const field=p.material.find(f=>f.field==='slide text');
          return {title:p.id,body:field.text,notes:'',refs:[{id:p.id,field:field.key,quote:field.text.slice(0,80)}]};
        })};
        break;
      }
      case 'check_original_evidence':out={accepted:data.items.map(i=>i.index),supportedComparisons:[],reason:''};break;
      default:throw Error(req.text.format.name);
    }
    return Response.json({status:'completed',model:'fixture',output:[{type:'message',content:[{type:'output_text',text:JSON.stringify(out)}]}]});
  }
  const run=(message,params={})=>originalTurn({body:{message,language:'en',...params},env:{PPT_ORIGINALS:async()=>lib,LIVE_STATE_SECRET:'test-scope'},fetcher:provider,visitor:'scope'});
  const first=await run(brief);
  assert.equal(first.slides.length,2);
  edit=true;
  const longer=await run('Make it 4 slides.',{slides:first.slides,brief});
  assert.equal(longer.slides.length,4);
  assert.equal(readBrief('增加两页').resizeOnly,false);
  assert.equal(readBrief('Make it two slides longer').resizeOnly,false);
  count=6;
  const additional=await run('增加两页',{slides:longer.slides,brief});
  assert.equal(additional.slides.length,6);
  assert.equal(new Set(additional.slides.map(s=>s.sourceId)).size,1);
  operation='replace_sources';count=0;
  const switched=await run('Switch the whole draft to the 2024 edition.',{slides:first.slides,brief});
  assert.equal(switched.intent,'revise');
  assert.equal(switched.slides.length,2);
  assert.ok(switched.slides.every(row=>row.sourceId==='vmd-uk-varss-2024'));
  assert.ok(switched.brief.endsWith('2024'));
  const missing=await run('Switch the whole draft to the 2030 edition.',{slides:first.slides,brief});
  assert.deepEqual(missing.slides,[]);
  assert.match(missing.reply,/Which presentation or edition/);
  scope='last_sources';edit=false;count=1;
  const before=writes;
  const tooOld=await run('Use only the first page I selected.',{recentSources:[first.slides[0].evidenceId],settings:{min_year:2099}});
  assert.equal(writes,before);
  assert.equal(tooOld.availableCount,0);
  assert.deepEqual(tooOld.slides,[]);
});
