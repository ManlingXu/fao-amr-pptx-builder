import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import {originalTurn} from '../src/originals/agent.mjs';

const sourceId = 'vmd-uk-varss-2025';
const reference = (page, id = sourceId) => ({
  sourceId:id, sourceTitle:'UK-VARSS report', page, evidenceId:'P1.'+page,
  citationUrl:'https://example.org/sources/'+id+'/#slide-'+page
});
const plain = value => JSON.parse(JSON.stringify(value));

test('source mapping follows the page on the actual slide even when older rows list other references first', () => {
  const browser = {window:{}};
  for (const file of ['slide-sources','brief-layout']) {
    runInNewContext(readFileSync(new URL('../dist/'+file+'.js',import.meta.url),'utf8'),browser);
  }
  const mapping = browser.window.SlideSources;
  const pairs = [[3,6],[4],[6],[13,9],[15,14],[5],[7],[10,13],[15,14]];
  const rows = pairs.map(([primary, other],index) => ({
    ...reference(primary), title:'Slide '+(index+1), summary:'Summary of page '+primary,
    references:other?[reference(other),reference(primary),reference(primary)]:[reference(primary)]
  }));
  for (const template of ['briefing','nsa','custom']) {
    const options = {template,templateCover:true,templateClosing:true,language:'en'};
    const mappingResult = mapping.describe(rows,options);
    const offset = template==='custom'?1:0;
    assert.equal(mappingResult.counts.outputSlides,rows.length+2*offset);
    assert.equal(mappingResult.primaryCounts.uniqueOriginalPages,8);
    assert.equal(mappingResult.counts.uniqueOriginalPages,10);
    for (const [i,row] of rows.entries()) {
      const {slide,primaryReference,supportingReferences,references} = mappingResult.slides[i];
      assert.equal(slide,i+1+offset);
      assert.equal(primaryReference.citationUrl,row.citationUrl);
      assert.deepEqual(Array.from(supportingReferences,ref=>ref.page),pairs[i].slice(1));
      assert.equal(references.length,pairs[i].length);
      const shapes = browser.window.BriefLayout.compose(row,{width:12192000,height:6858000},options,i,rows.length);
      const footer = shapes.find(shape=>shape.name==='Original source');
      assert.equal(footer.link,primaryReference.citationUrl);
      for (const figure of shapes.filter(shape=>shape.type==='image')) {
        assert.ok(figure.src.endsWith('/'+primaryReference.page+'.png'));
      }
    }
  }
  const otherEdition = reference(3,'vmd-uk-varss-2024');
  const crossEdition = mapping.rolesFor({...rows[0],references:[otherEdition,reference(3)]});
  assert.equal(crossEdition.primaryReference.sourceId,sourceId);
  assert.deepEqual(plain(crossEdition.supportingReferences),[otherEdition]);
  const historical = mapping.rolesFor({references:[reference(6),reference(3)]});
  assert.equal(historical.primaryReference.page,6);
  assert.deepEqual(Array.from(historical.supportingReferences,r=>r.page),[3]);
  assert.equal(mapping.rolesFor({title:'Template cover'}).primaryReference,null);
});

// Exact excerpts from a tiny test fixture let the model stub and verifier check
// that a claim from one page cannot be signed or exported under a different page.
const fixturePages = [
  {id:'P1.3',page:3,text:'The first page describes the reporting scope.'},
  {id:'P1.6',page:6,text:'The second page states the collection period.'}
];
const corpus = fixturePages.map(entry => ({
  id:entry.id,source:'S1',document:'Test report',page:entry.page,
  material:[{key:'text.0',field:'slide text',text:entry.text}]
}));
const libraryRows = corpus.map(page=>({key:page.id,p:page.page,s:0}));
const library = {
  pages:new Map(libraryRows.map(row=>[row.key,row])), sources:[{id:sourceId,title:'Test report'}],
  namedReport:()=>null,matchSources:()=>[],search:()=>libraryRows,neighbors:()=>[],
  context:rows=>rows.map(row=>corpus.find(page=>page.id===row.key)),
  reference:key=>reference(libraryRows.find(row=>row.key===key).p)
};
const env = {PPT_ORIGINALS:async()=>library,LIVE_STATE_SECRET:'unit-test-signing-key'};
function authored(pages) {
  return {
    title:'Report findings',body:pages.map(p=>p.material[0].text).join(' '),notes:'',
    refs:pages.map(p=>({id:p.id,field:'text.0',quote:p.material[0].text}))
  };
}
function runCase({combined=false,ignoreRepair=false}) {
  const authors=[],checks=[];
  async function provider(_url,options) {
    const call=JSON.parse(options.body),input=JSON.parse(call.input);
    let answer;
    switch(call.text.format.name) {
      case 'original_page_work':
        answer={intent:'create',edit:'none',subject:'Report findings',scope:'library',count:1,
          combinedSourceSlides:combined?[1]:[],queries:[],sourceIds:['S1'],language:'en'};
        break;
      case 'write_from_originals': {
        authors.push(input);
        const pages = authors.length===1||ignoreRepair?corpus:input.originalPages;
        answer={topic:'Report findings',gap:'',items:[authored(pages)]};
        break;
      }
      case 'check_original_evidence':
        checks.push(...input.items);
        answer={
          accepted:input.items.filter(item=>item.body===item.evidence.map(p=>p.cited[0].text).join(' ')).map(item=>item.index),
          supportedComparisons:[],reason:''
        };
        break;
      default: throw Error('Unexpected model call '+call.text.format.name);
    }
    return Response.json({status:'completed',model:'fixture',output:[
      {type:'message',content:[{type:'output_text',text:JSON.stringify(answer)}]}
    ]});
  }
  const request=combined?'Compare the two original pages together on a single slide.':'Create one briefing slide on report findings.';
  return originalTurn({body:{message:request,language:'en'},env,fetcher:provider,visitor:'test'})
    .then(result=>({result,authors,checks}));
}

test('an ordinary slide with a mixed draft is rewritten and checked against one original before delivery', async () => {
  const {result,authors,checks}=await runCase({});
  assert.equal(authors.length,2);
  assert.equal(authors[1].originalPages.length,1);
  const page=authors[1].originalPages[0];
  assert.deepEqual(authors[1].slots[0].allowedSourceIds,[page.id]);
  assert.equal(result.slides.length,1);
  assert.deepEqual(result.slides[0].sourceKeys,[page.id]);
  assert.equal(result.slides[0].summary,page.material[0].text);
  assert.deepEqual(result.slides[0].references.map(ref=>ref.page),[page.page]);
  assert.deepEqual(result.citations.map(ref=>ref.page),[page.page]);
  assert.ok(checks.some(item=>item.body===page.material[0].text && item.evidence.length===1));
});

test('a repair that cites another page cannot silently drop the citation and deliver the mixed text', async () => {
  const {result,authors}=await runCase({ignoreRepair:true});
  assert.equal(authors.length,2);
  assert.equal(result.slides.length,0);
  assert.equal(result.citations.length,0);
  assert.equal(result.availableCount,0);
});

test('a requested same-slide comparison keeps both original pages and checks its combined wording', async () => {
  const {result,authors,checks}=await runCase({combined:true});
  assert.equal(authors.length,1);
  assert.equal(result.slides.length,1);
  assert.deepEqual(result.slides[0].references.map(ref=>ref.page),[3,6]);
  assert.deepEqual(result.slides[0].sourceKeys,['P1.3','P1.6']);
  assert.equal(checks[0].evidence.length,2);
});
