import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {runInNewContext} from 'node:vm';
import {webcrypto} from 'node:crypto';

const script=readFileSync(new URL('../dist/deck-review.js',import.meta.url),'utf8');

async function preview(replies,{closeDuringBackoff=false,version='v-one',count=1,snapshot,inspectRow}={}){
  const elements=[],requests=[],delays=[];
  function element(tag){
    const node={tag,dataset:{},classList:{toggle(){}},style:{setProperty(){}},children:[],naturalWidth:1280,naturalHeight:720,
      append(...children){this.children.push(...children);},
      replaceChildren(...children){this.children=children;},
      addEventListener(name,fn){this[name+'Listener']=fn;},
      getBoundingClientRect(){return {top:0};},
      setAttribute(){},removeAttribute(){},showModal(){},remove(){},focus(){},scrollIntoView(){}};
    if(tag==='img')node.decode=async function(){
      requests.push(this.src);
      if(!replies[requests.length-1]?.decoded)throw Error('The source image cannot be decoded.');
    };
    elements.push(node);
    return node;
  }
  const runtime={window:{NATIVE_RENDERED_PAGES:true,SlideSources:{rolesFor:()=>({supportingReferences:[]})}},
    document:{createElement:element,body:element('body')},crypto:webcrypto,fetch:async()=>({ok:true,headers:{get:()=>snapshot}}),
    performance:{getEntriesByName:()=>[{responseStatus:replies[requests.length-1]?.status}]},
    setTimeout(run,delay){
      delays.push(delay);
      if(closeDuringBackoff)elements.find(e=>e.tag==='dialog').closeListener();
      run();
    }};
  runInNewContext(script,runtime);
  await runtime.window.DeckReview.show({id:version,slide_count:count,files:{pptx:'/deck.pptx'},template:'original',
    rows:inspectRow?[inspectRow]:[]});
  if(inspectRow)elements.find(e=>e.textContent==='Slide details').onclick();
  return {requests,delays,status:elements.find(e=>e.className==='review-status').textContent,
    download:elements.find(e=>e.className==='review-download').href,
    details:elements.find(e=>e.className==='review-drawer').children.map(e=>e.textContent),
    ready:elements.find(e=>e.tag==='dialog').dataset.readyVersion};
}

test('opening a multi-page draft reads only the selected PNG from the snapshot linked for download',async()=>{
  const version='draft-'+'a'.repeat(64),snapshot='/api/files/'+version+'/brief.pptx';
  const result=await preview([{status:200,decoded:true}],{version:'preview',snapshot,count:5});
  assert.equal(result.download,snapshot);
  assert.deepEqual(result.requests,['/api/rendered/'+version+'/1.png']);
});

test('a saved slide can disclose its layout fallback even without a source reference',async()=>{
  const decision={status:'source-preserved',reason:'The template has no compatible content layout.'};
  const result=await preview([{status:200,decoded:true}],{inspectRow:{template_decision:decision}});
  assert.ok(result.details.includes('Original layout retained'));
  assert.ok(result.details.includes(decision.reason));
});

test('a gateway failure retries the same page after backoff and can recover',async()=>{
  const result=await preview([{status:502},{status:200,decoded:true}]);
  assert.deepEqual(result.requests,['/api/rendered/v-one/1.png','/api/rendered/v-one/1.png?retry=1']);
  assert.ok(result.delays.length===1 && result.delays[0]>=1000);
  assert.equal(result.ready,'v-one');
});

test('new draft preparations get distinct image URLs and the retry stays with its draft',async()=>{
  const first=await preview([{status:503},{status:200,decoded:true}],{version:'preview'});
  const next=await preview([{status:200,decoded:true}],{version:'preview'});
  assert.match(first.requests[0],/^\/api\/rendered\/preview\/1\.png\?view=/);
  assert.equal(first.requests[1],first.requests[0]+'&retry=1');
  assert.notEqual(first.requests[0],next.requests[0]);
});

test('gateway and decoder failures remain distinguishable; a missing session page is not retried',async()=>{
  const gateway=await preview([{status:502},{status:502}]);
  assert.match(gateway.status,/slide 1.*HTTP 502/i);
  assert.doesNotMatch(gateway.status,/decode/i);
  assert.match((await preview([{status:200},{status:200}])).status,/could not be decoded/i);
  assert.match((await preview([{},{}])).status,/could not be loaded/i);
  const missing=await preview([{status:404}]);
  assert.equal(missing.requests.length,1);
  assert.match(missing.status,/HTTP 404/);
});

test('closing the preview during backoff cancels the follow-up request',async()=>{
  const result=await preview([{status:503}],{closeDuringBackoff:true});
  assert.equal(result.requests.length,1);
  assert.equal(result.ready,undefined);
});
