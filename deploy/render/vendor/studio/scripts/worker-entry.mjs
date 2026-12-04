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
const pages = new Map([
  ["/", "/index.html"],
  ["/index", "/index.html"],
]);

function staticResponse(request, selected = request) {
  const method = selected instanceof Request ? selected.method : request.method;
  if (method !== "GET" && method !== "HEAD") {
    return new Response("Method not allowed", {status: 405, headers: {Allow: "GET, HEAD"}});
  }
  const url = selected instanceof Request ? new URL(selected.url) : new URL(selected, request.url);
  let pathname;
  try {
    pathname = decodeURI(url.pathname);
  } catch {
    return new Response("Malformed URL", {status: 400});
  }

  if (["/studio", "/studio/", "/studio.html", "/studio.html/"].includes(pathname)) {
    return Response.redirect(new URL("/", url).href, 302);
  }
  // The chat page uses relative asset links.
  if (pathname === "/index/") {
    url.pathname = pathname.slice(0, -1);
    return Response.redirect(url.href, 308);
  }
  const asset = assets[pages.get(pathname) || pathname];
  if (!asset) return new Response("Not found", {status: 404});

  const headers = new Headers({
    "Content-Type": asset.type,
    "Cache-Control": "public, max-age=0, must-revalidate",
    "ETag": asset.etag,
    "X-Content-Type-Options": "nosniff",
  });
  const requestHeaders = selected instanceof Request ? selected.headers : request.headers;
  const validators = (requestHeaders.get("If-None-Match") || "").split(",");
  if (validators.some(value => value.trim() === "*" || value.trim().replace(/^W\//, "") === asset.etag)) {
    return new Response(null, {status: 304, headers});
  }
  headers.set("Content-Length", String(asset.size));
  const bytes = method === "HEAD" ? null : asset.binary
    ? Uint8Array.from(atob(asset.body), char => char.charCodeAt(0))
    : asset.body;
  return new Response(bytes, {headers});
}

export default {
  fetch(request, env, ctx) {
    const url=new URL(request.url);
    if(url.pathname==='/.internal/originals-build')return buildTransfer(request,env);
    return route(request, {...env,PPT_ORIGINALS:loadOriginals,PPT_CORPUS_COVERAGE:{presentations:packMeta.presentations,pages:packMeta.pages}}, ctx, selected => staticResponse(request, selected));
  },
};
