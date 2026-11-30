import test from 'node:test';
import assert from 'node:assert/strict';
import {originalTurn} from '../src/originals/agent.mjs';

const report={id:'monitoring-series',title:'Monitoring series'};
const mistake='The number of positive samples declined.';
const reason='The source shows a falling share of positive samples. The total count is not reported.';
const rows=[
  'The report defines the sample population.',
  'The report lists the participating sites.',
  'The report specifies a routine collection interval.',
  'The report distinguishes two surveillance periods.',
  'The share of samples testing positive declined across the two periods.',
  'A separate page lists the geographic regions.'
].map((text,i)=>({key:'P1.'+(i+1),p:i+1,s:0,text}));
const env={LIVE_STATE_SECRET:'test-key',PPT_ORIGINALS:async()=>({
  pages:new Map(rows.map(row=>[row.key,row])),sources:[report],namedReport:()=>null,
  matchSources:()=>[],search:()=>rows,neighbors:()=>[],
  context:matched=>matched.map(row=>({id:row.key,page:row.p,source:'S1',document:report.title,
    material:[{key:'text.0',field:'slide text',text:row.text}]})),
  reference:key=>({evidenceId:key,sourceId:report.id,sourceTitle:report.title,
    page:rows.find(row=>row.key===key).p})
})};

async function generate(acceptOn) {
  const writes=[],checks=[];
  async function provider(_url,options) {
    const call=JSON.parse(options.body), input=JSON.parse(call.input);
    let output;
    switch(call.text.format.name){
      case 'original_page_work':
        output={intent:'create',edit:'none',scope:'library',subject:'Surveillance findings',
          count:5,queries:[],sourceIds:['S1'],language:'en'};
        break;
      case 'write_from_originals': {
        writes.push(input);
        const selected=writes.length===1?rows.slice(0,5):[rows[4]];
        output={topic:'Surveillance findings',gap:'',items:selected.map(row=>{
          const title=row.p===5 && writes.length<acceptOn?mistake:row.text;
          return {title,body:row.text,notes:'',refs:[{id:row.key,field:'text.0',quote:row.text}]};
        })};
        break;
      }
      case 'check_original_evidence': {
        checks.push(input);
        const accepted=input.items.filter(item=>item.title!==mistake).map(item=>item.index);
        output={accepted,supportedComparisons:[],reason:accepted.length<input.items.length?reason:''};
        break;
      }
      default: throw Error('Unexpected phase '+call.text.format.name);
    }
    return Response.json({status:'completed',model:'fixture',output:[
      {type:'message',content:[{type:'output_text',text:JSON.stringify(output)}]}
    ]});
  }
  const result=await originalTurn({body:{message:'Create a five-slide surveillance briefing.'},
    env,fetcher:provider,visitor:'verification-test'});
  return {writes,checks,result};
}

function checkFocusedRepair(input) {
  assert.equal(input.requestedItems,1);
  assert.deepEqual(input.outputPositions,[5]);
  assert.deepEqual(input.slots[0].allowedSourceIds,['P1.5']);
  assert.deepEqual(input.originalPages.map(page=>page.id),['P1.5']);
  assert.equal(input.verificationFeedback.length,1);
  const fb=input.verificationFeedback[0];
  assert.equal(fb.outputPosition,5);
  assert.equal(fb.rejectedDraft.title,mistake);
  assert.equal(fb.rejectedDraft.body,rows[4].text);
  assert.equal(fb.rejectedDraft.notes,'');
  assert.equal(fb.reason,reason);
  const anchor=fb.evidence.find(ref=>ref.id==='P1.5'&&ref.key==='text.0');
  assert.equal(anchor?.field,'slide text');
  assert.equal(anchor?.text,rows[4].text);
}

test('a wrong count-versus-share title is repaired using rejection feedback and the same page',async()=>{
  const {writes,checks,result}=await generate(2);
  assert.equal(writes.length,2);
  checkFocusedRepair(writes[1]);
  assert.equal(checks.length,2);
  assert.equal(checks[1].items.length,1);
  assert.equal(checks[1].items[0].title,rows[4].text);
  assert.deepEqual(result.slides.map(row=>row.title),rows.slice(0,5).map(row=>row.text));
  assert.deepEqual(result.slides.map(row=>row.evidenceId),rows.slice(0,5).map(row=>row.key));
});

test('a second rejection gives the affected slot one conservative, independently verified source summary',async()=>{
  const {writes,checks,result}=await generate(3);
  assert.equal(writes.length,3);
  checkFocusedRepair(writes[1]);
  checkFocusedRepair(writes[2]);
  assert.equal(writes[2].repairMode,'source_summary');
  assert.equal(checks.length,3);
  assert.deepEqual(checks[2].items[0].evidence.map(item=>item.id),['P1.5']);
  assert.deepEqual(result.slides.map(row=>row.evidenceId),rows.slice(0,5).map(row=>row.key));
  assert.equal(result.slides[4].title,rows[4].text);
});

test('failure of the final evidence check ends recovery without publishing an unsupported or partial deck',async()=>{
  const {writes,checks,result}=await generate(Infinity);
  assert.equal(writes.length,3);
  assert.equal(writes[2].repairMode,'source_summary');
  assert.equal(checks.length,3);
  assert.deepEqual(result.slides,[]);
  assert.equal(result.download,undefined);
  assert.equal(result.availableCount,4);
  assert.deepEqual(result.citations.map(row=>row.evidenceId),rows.slice(0,4).map(row=>row.key));
});
