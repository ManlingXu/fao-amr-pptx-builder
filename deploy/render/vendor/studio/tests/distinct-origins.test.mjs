import assert from 'node:assert/strict';
import test from 'node:test';
import {originalTurn} from '../src/originals/agent.mjs';

const pages = [
  ['P1.3', 0, 3, 'The first report defines its study population.'],
  ['P1.6', 0, 6, 'The first report describes its reporting interval.'],
  ['P1.9', 0, 9, 'The first report identifies the data owners.'],
  ['P2.3', 1, 3, 'The second report lists the eligible sectors.']
].map(([key,s,p,text]) => ({key,s,p,text}));
const sources = ['first','second'].map(id=>({id,title:id+' report'}));

function setup(available) {
  const catalog = new Map(available.map(row=>[row.key,row]));
  const library = {
    pages:catalog,sources,namedReport:()=>null,matchSources:()=>[],
    search:()=>available,neighbors:()=>[],
    context:rows=>rows.map(({key,s,p,text,field})=>({
      id:key,source:'S'+(s+1),document:sources[s].title,page:p,
      material:[{key:'text.0',field:field||'slide text',text}]
    })),
    reference:key=>{
      const {s,p}=catalog.get(key), source=sources[s];
      return {evidenceId:key,sourceId:source.id,sourceTitle:source.title,page:p,
        citationUrl:'https://example.org/'+source.id+'/#slide-'+p};
    }
  };

  // An author that sometimes reuses a source, and an independent check against the
  // actual surviving source. Each page's wording uniquely identifies its evidence.
  const env={PPT_ORIGINALS:async()=>library,LIVE_STATE_SECRET:'example-test-secret'};
  return async function generate(firstPicks,{prior=[],count=firstPicks.length,action,edit=prior.length?'expand':'none'}={}) {
    const writes=[];
    async function respond(_url,options) {
      const call=JSON.parse(options.body), input=JSON.parse(call.input);
      let output;
      switch(call.text.format.name) {
        case 'original_page_work':
          output={intent:prior.length?'edit':'create',edit,
            subject:'Survey reporting',scope:'library',count,queries:[],sourceIds:[],language:'en'};
          break;
        case 'write_from_originals': {
          writes.push(input);
          const originalKeys=input.originalPages.map(page=>page.id);
          const choices=writes.length===1 ? firstPicks :
            Array.from({length:input.requestedItems},(_,i)=>input.slots[i]?.allowedSourceIds?.[0] ?? originalKeys[i]);
          output={topic:'Survey reporting',gap:'',items:choices.map(key=>{
            const row=catalog.get(key);
            return {title:'Survey findings',body:row.text,notes:'',
              refs:[{id:key,field:'text.0',quote:row.text}]};
          })};
          break;
        }
        case 'check_original_evidence':
          output={accepted:input.items.filter(item=>item.evidence.length===1 &&
            item.evidence[0].cited.some(citation=>citation.text===item.body)).map(item=>item.index),
            supportedComparisons:[],reason:''};
          break;
        default: throw Error('Unexpected model call '+call.text.format.name);
      }
      return Response.json({status:'completed',model:'fixture',output:[{type:'message',
        content:[{type:'output_text',text:JSON.stringify(output)}]}]});
    }
    const message=edit==='repair_sources'?'Replace repeated source pages.':
      prior.length?'Expand this to '+count+' slides.':'Create '+count+' slides on survey reporting.';
    const result=await originalTurn({body:{message,action,slides:prior,topic:prior.length?'Survey reporting':''},
      env,fetcher:respond,visitor:'origin-test'});
    return {result,writes};
  };
}

function primaryPages(result) {
  for (const slide of result.slides) {
    assert.equal(slide.references[0].evidenceId,slide.evidenceId);
    assert.equal(slide.summary,pages.find(page=>page.key===slide.evidenceId).text);
  }
  return result.slides.map(slide=>slide.evidenceId);
}

test('a second slide based on the same original is rewritten with a fresh verified page',async()=>{
  const generate=setup(pages.slice(0,2));
  const {result,writes}=await generate(['P1.3','P1.3']);
  assert.equal(writes.length,2);
  assert.deepEqual(writes[1].slots[0].allowedSourceIds,['P1.6']);
  assert.deepEqual(primaryPages(result),['P1.3','P1.6']);
});

test('a request for more slides than distinct eligible pages never exports repeated source pages',async()=>{
  const {result}=await setup(pages.slice(0,2))(['P1.3','P1.6','P1.3']);
  assert.equal(result.requestedCount,3);
  assert.equal(result.availableCount,2);
  assert.equal(result.slides.length,0);
  assert.equal(result.download,undefined);
});

test('expansion reserves signed prior slides and reserves each newly accepted origin during repair',async()=>{
  const generate=setup(pages.slice(0,3));
  const initial=await generate(['P1.3']);
  const {result}=await generate(['P1.6','P1.6'],{prior:initial.result.slides,count:3});
  assert.deepEqual(primaryPages(result),['P1.3','P1.6','P1.9']);
  assert.equal(result.slides[0].proof,initial.result.slides[0].proof);
});

test('identical numeric page numbers in different source presentations remain distinct',async()=>{
  const generate=setup([pages[0],pages[3]]);
  const {result}=await generate(['P1.3','P2.3']);
  assert.deepEqual(primaryPages(result),['P1.3','P2.3']);
  assert.deepEqual(result.slides.map(r=>r.page),[3,3]);
  assert.deepEqual(result.slides.map(r=>r.sourceId),['first','second']);
});

test('an older signed draft with repeated pages cannot silently be exported as a verified unique deck',async()=>{
  const generate=setup(pages.slice(0,3));
  const {result:initial}=await generate(['P1.3']);
  const old=[initial.slides[0],initial.slides[0]];
  const {result,writes}=await generate([],{prior:old,action:'export'});
  assert.deepEqual(result.slides,[]);
  assert.equal(result.download,undefined);
  assert.match(result.reply,/replace repeated source pages/i);
  assert.equal(writes.length,0);
});

test('repairing a signed old draft rewrites only the later duplicate and retains the other signed slides',async()=>{
  const generate=setup(pages.slice(0,3));
  const {result:initial}=await generate(['P1.3','P1.9']);
  const old=[initial.slides[0],initial.slides[0],initial.slides[1]];
  const {result}=await generate(['P1.6'],{prior:old,count:3,edit:'repair_sources'});
  assert.deepEqual(primaryPages(result),['P1.3','P1.6','P1.9']);
  assert.equal(result.slides[0].proof,old[0].proof);
  assert.equal(result.slides[2].proof,old[2].proof);
  assert.notEqual(result.slides[1].proof,old[1].proof);
});

test('expanding a signed old draft fills both the old duplicate slot and the new slot',async()=>{
  const generate=setup(pages.slice(0,3));
  const {result:initial}=await generate(['P1.3']);
  const old=[initial.slides[0],initial.slides[0]];
  const {result}=await generate(['P1.6','P1.9'],{prior:old,count:3});
  assert.deepEqual(primaryPages(result),['P1.3','P1.6','P1.9']);
  assert.equal(result.slides[0].proof,old[0].proof);
});

test('a catalogue publication date alone is insufficient to count as a second content slide',async()=>{
  const dateOnly={...pages[1],text:'Published: 2025-02-01',field:'catalogue publication date'};
  const generate=setup([pages[0],dateOnly]);
  const {result}=await generate(['P1.3','P1.6']);
  assert.equal(result.availableCount,1);
  assert.equal(result.requestedCount,2);
  assert.deepEqual(result.slides,[]);
  assert.equal(result.download,undefined);
});
