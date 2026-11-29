import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';

const dist=new URL('../dist/',import.meta.url);
const registry=JSON.parse(readFileSync(new URL('evidence/notes.json',dist)));
const base='https://amr-studio-demo.onrender.com';
const script=name=>readFileSync(new URL(name+'.js',dist),'utf8');
const rowsFor=(id,keys)=>keys.map((p,i)=>({
  evidenceId:'P'+(id==='a'?1:2)+'.'+p,sourceId:id,page:p,title:id+' title '+i,
  summary:'Edited summary',notes:'Notes '+p,sourceTitle:'Report '+id,
  sourceUrl:base+'/'+id+'.pptx',citationUrl:base+'/'+id+'/#slide-'+p,
}));
function storage(initial={}){
  const content=new Map(Object.entries(initial).map(([k,v])=>[k,JSON.stringify(v)]));
  return {getItem:k=>content.get(k)||null,setItem:(k,v)=>content.set(k,v)};
}
const callout=(slides,language)=>({intent:'revise',reply:'Ready',language,topic:'Test report',slides,
  citations:slides,requestedCount:slides.length,download:{kind:'client',fileName:'test.pptx'}});
function liveFixture(initial,serve){
  const requests=[];
  const window={BROWSER_EDITION:true,StudioTemplates:{builtin:async()=>({}),build:async()=>new Blob(['PowerPoint fixture'])}};
  const sandbox={window,fetch:async(_url,config)=>{
    const payload=JSON.parse(config.body);requests.push(payload);
    return Response.json(serve(payload));
  },sessionStorage:storage({'ppt-builder.hosted-chat.v5':initial}),URL,Blob,Response,crypto,structuredClone,
  AbortController,setTimeout,clearTimeout,Intl};
  runInNewContext(script('slide-sources'),sandbox);
  runInNewContext(script('live-chat'),sandbox);
  return {live:window.liveStudio,sources:window.SlideSources,requests};
}
test('language and audience changes are explicit edits applied before a requested resize',async()=>{
  const rows=rowsFor('a',[3,6]), settings={count:2,template:'briefing',language:'en',audience:'Field staff'};
  const seed={topic:'Current report',settings,slides:rows,versions:[],messages:[],citations:[],warnings:[]};
  const localized=rows.map(r=>({...r,title:'Titre '+r.page,notes:'Note traduite'}));
  const {live,requests}=liveFixture(seed,payload=>payload.message.startsWith('Translate')
    ?callout(localized,'fr'):callout([...localized,{...rowsFor('a',[9])[0],title:'Titre 9'}],'fr'));
  const result=await live.applySetup({...settings,template:'nsa',language:'fr',count:3,audience:'Programme managers'});
  assert.equal(requests.length,2);
  assert.match(requests[0].message,/Translate.*French.*Programme managers/);
  assert.equal(requests[0].settings.count,2);
  assert.equal(requests[1].message,'Make the current presentation 3 slides.');
  assert.deepEqual(requests[1].slides.map(s=>s.notes),['Note traduite','Note traduite']);
  assert.equal(result.versions.at(-1).template,'nsa');
  assert.equal(result.slides.length,3);
});
test('follow-up research sees the newly produced edition and restoring an older version restores its sources',async()=>{
  const first=rowsFor('a',[3]), second=rowsFor('b',[6]);
  const settings={template:'briefing',count:1,language:'en'};
  const prior={id:'v1',topic:'First report',slides:first,template:'briefing',language:'en'};
  const state={slides:first,topic:'First report',messages:[],versions:[prior],sequence:1,researchKeys:['P1.3'],settings,citations:first,warnings:[]};
  const {live,requests,sources}=liveFixture(state,p=>p.message==='Find the new report'?callout(second,'en'):{intent:'help',reply:'Understood.'});
  await live.turn({message:'Find the new report',settings});
  await live.turn({message:'What did those pages cover?',settings});
  assert.deepEqual(requests.at(-1).recentSources,['P2.6']);
  await live.restyle('v1',{template:'nsa'});
  await live.turn({message:'Which pages are those?',settings});
  assert.deepEqual(requests.at(-1).recentSources,['P1.3']);
  assert.equal(sources.sameDraft(first,[{...first[0],notes:'Updated speaker notes'}]),false);
  assert.equal(sources.sameDraft(first,[{...first[0],comparison:{measure:'Sales',points:[]}}]),false);
  assert.equal(sources.sameDraft(first,[{...first[0],references:[first[0],second[0]]}]),false);
  assert.equal(sources.sameDraft(first,[{...first[0],body:first[0].summary}]),true);
  const map=sources.describe([first[0],second[0],first[0]],{template:'custom',templateCover:true});
  assert.deepEqual(Array.from(map.repeatedPrimaryPages[0].slides),[2,4]);
});
test('offline named-report resize preserves manual slide order and source uniqueness; restyling an older version restores that draft',async t=>{
  const win={BROWSER_EDITION:true,PPT_PUBLIC_ORIGINS:{libraryOrigin:base},
    StudioTemplates:{builtin:async()=>({}),build:async()=>new Blob(['local file fixture'])}};
  const vars={window:win,document:{baseURI:dist.href},location:{href:base+'/',origin:base},sessionStorage:storage()};
  for(const [key,val] of Object.entries(vars)){
    const old=Object.getOwnPropertyDescriptor(globalThis,key);
    Object.defineProperty(globalThis,key,{value:val,configurable:true});
    t.after(()=>{if(old)Object.defineProperty(globalThis,key,old);else delete globalThis[key];});
  }
  t.mock.method(globalThis,'fetch',async url=>{
    if(new URL(url).pathname.endsWith('/evidence/notes.json'))return Response.json(registry);
    throw Error('Unexpected fixture URL '+url);
  });
  runInNewContext(script('slide-sources'),{window:win});
  await import('../dist/browser-engine.js');
  const chat=message=>win.browserAPI('POST','/api/chat',{message});
  const exp=body=>win.browserAPI('POST','/api/export',body);
  const five=await chat('Create a 5-slide briefing from the UK-VARSS report for 2025.');
  assert.equal(five.slides.length,5);assert.ok(five.slides.every(r=>r.sourceId==='vmd-uk-varss-2025'));
  const moved=await chat('Move slide 5 to slide 1');
  const order=moved.slides.map(r=>r.page);
  await exp({});
  const seven=await chat('Make it 7 slides');
  assert.deepEqual(seven.slides.map(r=>r.page).slice(0,5),order);
  assert.equal(new Set(seven.slides.map(r=>r.page)).size,7);
  const short=await chat('Make it 3 slides');assert.deepEqual(short.slides.map(r=>r.page),order.slice(0,3));
  const restored=await exp({version:'v1',settings:{template:'nsa'}});
  assert.deepEqual(restored.slides.map(r=>r.page),order);
  assert.equal(restored.settings.template,'nsa');
  const impossible=await chat('Make it 20 slides');
  assert.equal(impossible.showDraft,false);assert.deepEqual(impossible.slides.map(r=>r.page),order);
  await win.browserAPI('POST','/api/reset',{});
});
test('a count-only retry for a new, unfinished brief cannot resize a previously saved deck on a different topic',async t=>{
  const old=rowsFor('a',[3]),settings={language:'en',count:2,template:'briefing'};
  const initial={topic:'First report',brief:'First report',slides:old,versions:[],messages:[],warnings:[],
    settings,pendingBrief:'Create a 10-slide briefing on the other report for 2024',pendingIsNew:true,researchKeys:['P1.3']};
  const win={BROWSER_EDITION:true,StudioTemplates:{builtin:async()=>({}),build:async()=>new Blob(['fixture'])}};
  for(const [key,val] of Object.entries({window:win,sessionStorage:storage({'ppt-builder.hosted-chat.v5':initial})})){
    const previous=Object.getOwnPropertyDescriptor(globalThis,key);
    Object.defineProperty(globalThis,key,{value:val,configurable:true});
    t.after(()=>{if(previous)Object.defineProperty(globalThis,key,previous);else delete globalThis[key];});
  }
  let sent;
  t.mock.method(globalThis,'fetch',async(_url,config)=>{
    sent=JSON.parse(config.body);
    return Response.json({...callout(rowsFor('b',[2,4]),'en'),brief:'Other report for 2024'});
  });
  runInNewContext(script('slide-sources'),{window:win});
  await import('../dist/live-chat.js');
  const result=await win.liveStudio.turn({message:'Make it two slides.',settings});
  assert.deepEqual(sent.slides,[]);assert.equal(sent.action,'generate');assert.equal(sent.recentSources,undefined);
  assert.equal(sent.settings.count,2);assert.match(sent.message,/2-slide.*other report for 2024/i);
  assert.doesNotMatch(sent.message,/10-slide|first report/i);assert.equal(result.slides[0].sourceId,'b');
});

test('saved duplicate-source versions stay inspectable while local restyling cannot create a new duplicate-source deck',async()=>{
  const rows=[...rowsFor('a',[3]),...rowsFor('a',[3])];
  const version={id:'v1',topic:'Older draft',slides:rows,template:'briefing',language:'en'};
  const seed={topic:version.topic,slides:rows,versions:[version],messages:[],warnings:[],settings:{},sequence:1};
  const {live}=liveFixture(seed,()=>{throw Error('Restyling must not call the provider.');});
  assert.ok((await live.history()).versions[0].files.pptx);
  await assert.rejects(live.restyle('v1',{template:'nsa'}),/reused on slide 2/);
  assert.equal((await live.history()).versions.length,1);
});
