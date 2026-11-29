import fs from 'node:fs/promises';import path from 'node:path';import{fileURLToPath}from'node:url';
import {parseArgs} from 'node:util';import {createLibrary,countryAliases,countryCodes} from './knowledge.mjs';
const here=path.dirname(fileURLToPath(import.meta.url));
const {values}=parseArgs({options:Object.fromEntries(['origin','frontend','corpus','deck','out','specs'].map(k=>[k,{type:'string'}]))});
if(!values.frontend||!values.corpus||!values.out||!values.origin||!values.deck)throw Error('Use --origin URL --frontend DIRECTORY --corpus FILE --deck MODULE --out DIRECTORY [--specs DIRECTORY].');
const origin=new URL(values.origin).origin;
const corpus=JSON.parse(await fs.readFile(values.corpus,'utf8'));
if(corpus.pages.length!==corpus.coverage.listedPages||corpus.sources.length!==corpus.coverage.catalogSources)throw Error('Inconsistent corpus.');
const {postings}=createLibrary(corpus);
const assets=Object.create(null);const root=path.resolve(values.frontend);
const mime={'.html':'text/html; charset=utf-8','.js':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8','.xml':'application/xml','.txt':'text/plain; charset=utf-8','.json':'application/json; charset=utf-8','.md':'text/plain; charset=utf-8','.svg':'image/svg+xml','.png':'image/png','.webp':'image/webp','.jpg':'image/jpeg','.ico':'image/x-icon','.woff2':'font/woff2'};
async function collect(dir){
  for(const f of await fs.readdir(dir,{withFileTypes:true})){
    if(f.name.startsWith('.')||f.isSymbolicLink())continue;
    const absolute=path.join(dir,f.name);if(f.isDirectory()){await collect(absolute);continue;}
    const ext=path.extname(f.name).toLowerCase();if(!mime[ext])throw Error('Unexpected static asset type: '+f.name);
    const file=await fs.readFile(absolute),binary=['.png','.webp','.jpg','.ico','.woff2'].includes(ext);
    assets['/'+path.relative(root,absolute).split(path.sep).join('/')]=[mime[ext],file.toString(binary?'base64':'utf8'),binary?'base64':'utf8'];
  }
}
await collect(root);if(!assets['/index.html'])throw Error('Missing index.html');
const load=async p=>(await fs.readFile(p,'utf8')).replace(/^export\s*\{[^{}]*\}\s*;?\s*$/gm,'').replace(/^export\s+(?=(?:async\s+)?(?:const|let|function|class)\b)/gm,'');
const deck=await load(values.deck);
if(/^import\s/m.test(deck))throw Error('Deck module must be standalone.');
const files=await Promise.all(['knowledge.mjs','protocol.mjs','runtime.mjs'].map(x=>load(path.join(here,x))));
const geo=Object.fromEntries(Object.entries(countryAliases).map(([code,aliases])=>[code,[...aliases]]));
const start=files[0].indexOf('const countryCodes = '), end=files[0].indexOf('const intentGroups=',start);
if(start<0||end<=start)throw Error('Unable to prepare geographic scope index.');
files[0]=files[0].slice(0,start)+'const countryCodes='+JSON.stringify(countryCodes)+';\nconst countryAliases='+JSON.stringify(geo)+';\n'+files[0].slice(end);
const body=[...files,'const deckAdapter=(()=>{',deck,'return {buildDeckRoute,deckTools,callDeckTool,deckOpenApiPaths};})();',
 'const publishedCorpus='+JSON.stringify(corpus)+';','const preparedPostings='+JSON.stringify(postings)+';',
 'const staticAssets='+JSON.stringify(assets)+';','export default createWorker(publishedCorpus,preparedPostings,staticAssets,deckAdapter,'+JSON.stringify(origin)+');'].join('\n');
const out=path.resolve(values.out,'dist/server');await fs.mkdir(out,{recursive:true});const dest=path.join(out,'index.js');await fs.writeFile(dest,body);
if(values.specs){
  const mod=await import('data:text/javascript;base64,'+Buffer.from(body).toString('base64'));
  await fs.mkdir(values.specs,{recursive:true});
  for(const name of ['openapi-v2.json','openapi.json','mcp-connector.swagger.json']){
    const response=await mod.default.fetch(new Request(origin+'/'+name));
    if(response.status!==200)throw Error('Schema generation failed: '+name);
    await fs.writeFile(path.join(values.specs,name),JSON.stringify(await response.json(),null,2)+'\n');
  }
}
console.log(JSON.stringify({worker:dest,workerBytes:Buffer.byteLength(body),assets:Object.keys(assets).length,sources:corpus.sources.length,pages:corpus.pages.length}));
