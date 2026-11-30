import {staticResponse} from "./static-response.mjs";
import assets from "studio:public-assets";
import searchNotes from "studio:reading-notes";
import { route } from "../src/router.mjs";

import {privateBytes,mayServeBuild} from 'studio:original-pages';
import {createOriginalLibrary} from '../src/originals/library.mjs';
import packMeta from '../src/originals/pack-meta.json' with {type:'json'};

let originalLibrary;
function loadOriginals(){
  if(!originalLibrary)originalLibrary=(async()=>{
    const stream=new Blob([privateBytes()]).stream().pipeThrough(new DecompressionStream('gzip'));
    return createOriginalLibrary(await new Response(stream).json(),searchNotes);
  })().catch(error=>{originalLibrary=undefined;throw error;});
  return originalLibrary;
}
async function buildTransfer(request,env){
  const expected=env.PPT_CORPUS_BUILD_TOKEN,auth=request.headers.get('Authorization')||'';
  const hidden=()=>new Response('Not found',{status:404,headers:{'Cache-Control':'private,no-store'}});
  if(!mayServeBuild||request.method!=='POST'||typeof expected!=='string'||expected.length<40||auth.length>180)return hidden();
  const key=await crypto.subtle.importKey('raw',new TextEncoder().encode(expected),{name:'HMAC',hash:'SHA-256'},false,['sign','verify']);
  const signature=await crypto.subtle.sign('HMAC',key,new TextEncoder().encode('Bearer '+expected));
  if(!await crypto.subtle.verify('HMAC',key,signature,new TextEncoder().encode(auth)))return hidden();
  return new Response(privateBytes(),{headers:{'Content-Type':'application/octet-stream','Cache-Control':'private,no-store','X-Content-Type-Options':'nosniff'}});
}
export default {
  fetch(request, env, ctx) {
    const url=new URL(request.url);
    if(url.pathname==='/.internal/originals-build')return buildTransfer(request,env);
    return route(request, {...env,PPT_ORIGINALS:loadOriginals,PPT_CORPUS_COVERAGE:{presentations:packMeta.presentations,pages:packMeta.pages}}, ctx, selected => staticResponse(assets,request, selected));
  },
};
