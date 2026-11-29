import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync,existsSync} from 'node:fs';
import {gunzipSync} from 'node:zlib';
import {createOriginalLibrary} from '../src/originals/library.mjs';
import {originalTurn} from '../src/originals/agent.mjs';
import {validateItem} from '../src/originals/draft.mjs';
import {verifiedComparison} from '../src/originals/comparison.mjs';
import {runInNewContext} from 'node:vm';

const privatePack=process.env.PPT_PRIVATE_CORPUS_FILE||new URL('../.sites-runtime/originals/private-corpus.json.gz',import.meta.url);
const data=existsSync(privatePack)?JSON.parse(gunzipSync(readFileSync(privatePack))):null;
const lib=data&&createOriginalLibrary(data);

test('the complete original library can retrieve native numbers, speaker notes and reviewed image cells',{skip:!lib},()=>{
  assert.equal(lib.pages.size,4697);assert.equal(lib.sources.length,183);
  const prompts=[
    ['importance of guidelines Ghana',4,'notes','July 2016'],
    ['use in smallholder livestock systems Ethiopia',11,'charts','89.166'],
    ['UK-VARSS 2025',6,'visuals','11.4']
  ];
  for(const [q,page,kind,expected] of prompts){
    const hint=lib.matchSources(q,5).find(h=>q.startsWith('UK')?h.title.includes('2025'):true);
    const results=lib.search(q,{sourceIds:[hint.id],queries:[{terms:q,page}]});
    assert.equal(results.length,1,q);assert.ok(results[0].fields[kind].some(v=>v.includes(expected)),q);
  }
  assert.ok([...lib.pages.values()].every(p=>lib.reference(p.key).slideXmlSha256.length===64));
});
test('OCR discovery labels cannot substantiate a number',()=>{
  const row={title:'Result',body:'A number',refs:[{id:'P1.1',field:'labels.0',quote:'Farmers'}]};
  const corpus=new Map([['P1.1',{material:[{field:'search label',key:'labels.0',text:'Farmers'}]}]]);
  assert.equal(validateItem(row,corpus),null);
});

test('an editable numerical comparison requires matching source values and retains the same scale in both templates',()=>{
  const fields=[{key:'text.1',field:'slide text',text:'67% casos tratados com AB'},
    {key:'text.2',field:'slide text',text:'59,3% casos tratados com AB'},{key:'labels.0',field:'search label',text:'99%'}];
  const ctx=new Map([['P17.3',{material:fields}]]),item={proofs:[{id:'P17.3'}]};
  const chart={measure:'Cases treated with antibiotics',unit:'%',points:[
    {label:'First period',value:67,id:'P17.3',field:'text.1'},{label:'Second period',value:59.3,id:'P17.3',field:'text.2'}]};
  const verified=verifiedComparison(chart,item,ctx);
  assert.deepEqual(verified.visual.points.map(p=>p.value),[67,59.3]);
  for(const change of [{value:59.7},{value:99,field:'labels.0'},{id:'P18.3'},{field:'text.1'}]){
    assert.equal(verifiedComparison({...chart,points:[chart.points[0],{...chart.points[1],...change}]},item,ctx),null);
  }
  const runtime={window:{}};runInNewContext(readFileSync(new URL('../dist/brief-layout.js',import.meta.url),'utf8'),runtime);
  const row={title:'A smaller share required treatment',summary:'The reported share fell.',sourceTitle:'A dairy case',page:3,comparison:verified.visual};
  for(const template of ['briefing','nsa','custom']){
    const parts=runtime.window.BriefLayout.compose(row,{width:12192000,height:6858000},{template,layout:template==='briefing'?'split':'stacked',language:'en'},0,1);
    assert.deepEqual(Array.from(parts.filter(p=>p.name.startsWith('Comparison value')),p=>p.txt),['67%','59.3%']);
    for(const [i,p] of chart.points.entries()){
      const bar=parts.find(s=>s.name==='Comparison bar '+(i+1)),track=parts.find(s=>s.name==='Comparison scale '+(i+1));
      assert.ok(Math.abs(bar.w/track.w-p.value/100)<1e-9);assert.ok(bar.y>0&&bar.y+bar.h<.88);
    }
  }
});
test('general research, locked title edits, selective edits, merges and tampered state',{skip:!lib},async()=>{
  const source=lib.matchSources('the importance of guidelines Ghana',1)[0].id;
  let mode='create',tour=0;
  const env={PPT_ORIGINALS:async()=>lib,OPENAI_API_KEY:'integration-test-credential'};
  const provider=async(url,opts)=>{
    assert.equal(url,'https://api.openai.com/v1/responses');tour++;
    const req=JSON.parse(opts.body),input=JSON.parse(req.input),phase=req.text.format.name;
    let result;
    if(phase==='original_page_work')result={intent:mode==='create'?'create':'edit',edit:mode==='subset'?'titles':mode,
      subject:'Ghana prescribing guidelines',language:'en',count:mode==='create'?4:0,inspectFigure:false,sourceIds:[source],queries:[{terms:'Ghana recommendations guidelines',source,page:0}],
      groups:mode==='merge'?[[1,2],[3],[4]]:[],targets:mode==='subset'?[2]:[],message:''};
    else if(phase==='revise_current_titles')result={titles:input.slides.map(s=>({position:s.position,title:mode+' '+s.position}))};
    else if(phase==='write_from_originals'){
      const pages=input.originalPages.filter(p=>p.material.some(m=>m.field==='slide text'||m.field==='speaker notes'));
      const item=(p,index)=>{
        const f=p.material.find(m=>m.field==='slide text')||p.material.find(m=>m.field==='speaker notes');
        return {title:mode+' '+index,body:'Supported draft '+index,notes:'Verified notes',refs:[{id:p.id,field:f.key,quote:f.text.slice(0,50)}]};
      };
      result={topic:'Ghana',items:mode==='create'?pages.slice(0,4).map(item):input.slots.map((s,i)=>item(pages.find(p=>p.id===s.allowedSourceIds[0]),i)),gap:''};
    }else result={accepted:input.items.map(r=>r.index),reason:''};
    return Response.json({status:'completed',model:'test-model',output:[{type:'message',content:[{type:'output_text',text:JSON.stringify(result)}]}]});
  };
  const run=(message,slides=[])=>originalTurn({body:{message,slides,topic:'Ghana',language:'en'},env,fetcher:provider,visitor:'case'});
  let d=await run('Prepare four slides on Ghana');assert.equal(d.slides.length,4);assert.equal(d.modelCalls,3);
  const old=d.slides;
  mode='titles';d=await run('Rewrite all titles as questions',old);
  assert.deepEqual(d.slides.map(s=>s.summary),old.map(s=>s.summary));assert.deepEqual(d.slides.map(s=>s.sourceKeys),old.map(s=>s.sourceKeys));
  mode='subset';d=await run('Only update slide 2',old);assert.equal(d.slides[0].proof,old[0].proof);assert.notEqual(d.slides[1].proof,old[1].proof);
  mode='merge';d=await run('Merge slides 1 and 2',old);assert.equal(d.slides.length,3);assert.deepEqual(d.slides[0].sourceKeys,old.slice(0,2).flatMap(s=>s.sourceKeys));
  assert.equal(d.slides[1].proof,old[2].proof);
  const n=tour;d=await run('Rewrite',old.map((s,i)=>i? s:{...s,summary:'Changed without signature'}));assert.equal(tour,n+1);assert.equal(d.slides.length,0);assert.match(d.reply,/could not verify/);
});

test('latest and historical editions keep reporting year separate from publication date',{skip:!lib},()=>{
  const group=lib.matchSources('UK-VARSS',20).filter(s=>s.title.includes('UK-VARSS'));
  const older=group.find(s=>s.title.endsWith('2024')).id,latest=group.find(s=>s.title.endsWith('2025')).id;
  const query={terms:'veterinary antibiotic sales',source:older,page:3};
  const run=timeScope=>lib.search(query.terms,{queries:[query],sourceIds:[older],timeScope});
  const page=run('latest')[0];
  assert.equal(page.s,lib.resolveSource(latest));assert.equal(run('historical')[0].s,lib.resolveSource(older));
  const fields=lib.context([page],'publication date')[0].material;
  assert.ok(fields.some(f=>f.key==='issued.0'&&f.text.includes('2026-11-17')));
  assert.ok(fields.some(f=>f.key==='edition.0'&&f.text.includes('2025')));
});

test('rank individual pages, carry exact selections into a deck, protect note-only edits and keep the conclusion when condensing',{skip:!lib},async()=>{
  const doc=lib.matchSources('the importance of guidelines Ghana',1)[0].id;
  const base={intent:'find',edit:'none',subject:'Ghana prescribing guidelines',language:'en',count:3,selection:'one_presentation',
    scope:'library',sourceIds:[doc],queries:[{terms:'Ghana recommendations prescribing guidelines',source:doc,page:0}],groups:[],targets:[]};
  let plan=base,expectedKeys=[],partial=false;
  const env={PPT_ORIGINALS:async()=>lib,OPENAI_API_KEY:'test-route'};
  async function fetcher(url,options){
    const call=JSON.parse(options.body),input=JSON.parse(call.input);
    let result;
    switch(call.text.format.name){
      case 'original_page_work':
        assert.ok(!JSON.stringify(input).includes('UNVERIFIED DRAFT TEXT'));
        result=plan;break;
      case 'group_current_draft':result={groups:[[1,2],[3]]};break;
      case 'write_from_originals':{
        if(expectedKeys.length)assert.deepEqual(input.originalPages.map(p=>p.id),expectedKeys);
        const pages=input.originalPages.filter(p=>p.material.some(f=>f.key.startsWith('text.')||f.key.startsWith('notes.')));
        const selected=input.slots?.length?input.slots.map(s=>pages.find(p=>s.allowedSourceIds.includes(p.id))):pages.slice(0,input.requestedItems||1);
        result={topic:'Selected pages',gap:partial?'These pages do not report the cost.':'',items:selected.map((p,i)=>{
          const f=p.material.find(f=>f.key.startsWith('text.')||f.key.startsWith('notes.'));
          return {title:'Title '+i,body:plan.edit==='rewrite'?'Would change the body':'Why '+p.id,notes:'Notes '+plan.edit,refs:[{id:p.id,field:f.key,quote:f.text.slice(0,60)}]};
        })};break;
      }
      case 'check_original_evidence':result={accepted:input.items.map(r=>r.index),reason:''};break;
      default:throw Error('Unexpected call '+call.text.format.name);
    }
    return Response.json({status:'completed',model:'fixture-model',output:[{type:'message',content:[{type:'output_text',text:JSON.stringify(result)}]}]});
  }
  const run=(message,rest={})=>originalTurn({body:{message,language:'en',...rest},env,fetcher,visitor:'source-workflow'});
  let reply=await run('Find three pages from one presentation and say why.');
  expectedKeys=reply.researchKeys;
  assert.equal(expectedKeys.length,3);assert.equal(new Set(reply.citations.map(r=>r.sourceId)).size,1);
  for(const c of reply.citations)assert.ok(reply.reply.includes('Original slide '+c.page+' —'));
  assert.equal(reply.slides.length,0);
  plan={...base,intent:'create',scope:'last_sources',onePerPage:true};
  const draft=await run('Turn those into three slides.',{recentSources:expectedKeys});
  assert.deepEqual(draft.slides.map(s=>s.evidenceId),expectedKeys);
  expectedKeys=[draft.slides[1].evidenceId];partial=true;
  plan={...base,intent:'answer',scope:'current_draft',targets:[2],count:0};
  reply=await run('What does our second slide tell us, and how much money was saved?',{slides:draft.slides});
  assert.equal(reply.slides.length,0);assert.deepEqual(reply.researchKeys,expectedKeys);assert.match(reply.reply,/do not report the cost/);
  plan={...plan,intent:'edit',edit:'rewrite',editFields:['notes']};partial=false;
  reply=await run('Only rewrite the speaker notes of slide 2.',{slides:draft.slides});
  assert.equal(reply.slides[1].summary,draft.slides[1].summary);assert.equal(reply.slides[1].title,draft.slides[1].title);
  assert.notEqual(reply.slides[1].notes,draft.slides[1].notes);
  assert.equal(reply.slides[2].proof,draft.slides[2].proof);
  expectedKeys=[];plan={...base,intent:'edit',edit:'condense',count:2,scope:'current_draft'};
  reply=await run('Make it two slides.',{slides:draft.slides});
  assert.equal(reply.slides.length,2);assert.deepEqual(reply.slides[0].sourceKeys,draft.slides.slice(0,2).flatMap(s=>s.sourceKeys));
  assert.equal(reply.slides[1].proof,draft.slides[2].proof);
  plan={...base,intent:'answer',count:0};partial=true;
  reply=await run('A separate question about published guidance.',{slides:[{...draft.slides[0],summary:'UNVERIFIED DRAFT TEXT'}]});
  assert.ok(reply.citations.length);assert.equal(reply.slides.length,0);
});

test('count different source pages and presentations separately from output slides, including older and restyled versions',()=>{
  const browser={window:{}};
  runInNewContext(readFileSync(new URL('../dist/slide-sources.js',import.meta.url),'utf8'),browser);
  const {describe,referencesFor}=browser.window.SlideSources;
  const ref=(page,sourceId='edition-2025')=>({sourceId,page,citationUrl:'https://example.org/'+sourceId+'/#slide-'+page});
  const rows=[[3,6],[4,5],[6,7],[13,10,9],[15,14]].map((pages,i)=>({title:'Briefing slide '+(i+1),references:pages.map(p=>ref(p))}));
  rows[0].references.push(ref(3)); // Two fields from one original are a single reference on this output slide.
  const json=x=>JSON.parse(JSON.stringify(x));
  const result=describe(rows);
  assert.deepEqual(json(result.counts),{outputSlides:5,sourcePresentations:1,uniqueOriginalPages:10,citationCount:11});
  assert.deepEqual(json(result.slides.map(s=>s.references.map(r=>r.page))),[[3,6],[4,5],[6,7],[13,10,9],[15,14]]);
  const extended=[...rows,{title:'Previous edition',...ref(3,'edition-2024'),references:[],proof:'private-state'}];
  const custom=describe(extended,{template:'custom',templateCover:true,templateClosing:true});
  assert.deepEqual(json(custom.counts),{outputSlides:8,sourcePresentations:2,uniqueOriginalPages:11,citationCount:12});
  assert.deepEqual(json(custom.slides.map(s=>s.slide)),[2,3,4,5,6,7]);
  assert.equal(custom.slides.at(-1).references[0].proof,undefined);
  assert.equal(referencesFor({title:'Cover'}).length,0);
});

test('an explicit report edition survives a count-only edit and repair; an explicitly requested comparison can add an edition',{skip:!lib},async()=>{
  const request='Create a briefing from the UK-VARSS report for "2025"';
  const doc=lib.namedReport(request),older=lib.namedReport('UK-VARSS 2024');
  assert.ok(doc&&older&&doc!==older);
  assert.equal(lib.namedReport('Compare UK-VARSS 2024 and 2025'),null);
  let mode='create',attempts=0;
  const env={PPT_ORIGINALS:async()=>lib,OPENAI_API_KEY:'fixture'};
  async function provider(_url,options){
    const call=JSON.parse(options.body),input=JSON.parse(call.input);
    let answer;
    if(call.text.format.name==='original_page_work'){
      answer={intent:mode==='create'?'create':'edit',edit:mode==='create'?'none':'expand',scope:'library',
        count:mode==='create'?5:mode==='resize'?9:10,newEvidence:true,selection:'pages',timeScope:'any',sourceIds:[older],
        queries:[{source:older,terms:'antibiotic sales resistance',page:0}],targets:[],groups:[],language:'en',subject:'Veterinary surveillance'};
    }else if(call.text.format.name==='write_from_originals'){
      attempts++;
      const expected=mode==='compare'?older:doc;
      assert.ok(input.originalPages.length&&input.originalPages.every(p=>p.source===expected));
      const items=input.originalPages.filter(p=>p.material.some(f=>f.field==='slide text')).slice(0,input.requestedItems).map(p=>{
        const field=p.material.find(f=>f.field==='slide text');
        return {title:p.id,body:field.text,notes:field.text,refs:[{id:p.id,field:field.key,quote:field.text.slice(0,60)}]};
      });
      answer={topic:'Surveillance',gap:'',items:mode==='resize'&&attempts===1?items.slice(0,-1):items};
    }else if(call.text.format.name==='check_original_evidence'){
      answer={accepted:input.items.map(s=>s.index),supportedComparisons:[],reason:''};
    }else throw Error(call.text.format.name);
    return Response.json({status:'completed',model:'fixture',output:[{type:'message',content:[{type:'output_text',text:JSON.stringify(answer)}]}]});
  }
  const run=(message,more={})=>originalTurn({body:{message,language:'en',...more},env,fetcher:provider,visitor:'edition-scope'});
  const v1=await run(request);
  assert.equal(v1.slides.length,5);assert.equal(v1.brief,request);
  attempts=0;mode='resize';
  const v2=await run('Make the current presentation 9 slides.',{brief:'Veterinary surveillance',history:[{role:'user',content:request}],slides:v1.slides});
  assert.equal(v2.slides.length,9);assert.equal(attempts,2);
  assert.ok(v2.citations.every(c=>c.sourceId==='vmd-uk-varss-2025'));
  attempts=0;mode='compare';
  const v3=await run('Add one slide from the UK-VARSS 2024 report for comparison.',{brief:request,slides:v2.slides});
  assert.equal(v3.slides.length,10);assert.equal(v3.slides.at(-1).sourceId,'vmd-uk-varss-2024');
});
