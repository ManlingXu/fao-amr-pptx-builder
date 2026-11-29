import {readFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import path from 'node:path';

const host='https://ppt-builder-studio.light-sun-3036.chatgpt.site';
const transferPath='/.internal/originals-build';
export async function privateOriginals(root,serveBuild=false){
  const meta=JSON.parse(await readFile(path.join(root,'src/originals/pack-meta.json'),'utf8'));
  const file=process.env.PPT_PRIVATE_CORPUS_FILE||path.join(root,'.sites-runtime/originals/private-corpus.json.gz');
  let bytes;
  try{bytes=await readFile(file);}catch(error){
    if(error.code!=='ENOENT'||!process.env.PPT_CORPUS_BUILD_TOKEN)throw Error('A verified private source package is required to build this service.');
    const response=await fetch(host+transferPath,{method:'POST',redirect:'error',
      headers:{Authorization:'Bearer '+process.env.PPT_CORPUS_BUILD_TOKEN},signal:AbortSignal.timeout(50000)});
    if(!response.ok)throw Error('Authorized source-package transfer failed ('+response.status+').');
    bytes=Buffer.from(await response.arrayBuffer());
  }
  if(bytes.length!==meta.bytes||createHash('sha256').update(bytes).digest('hex')!==meta.sha256)throw Error('Private original-page package checksum mismatch.');
  return {name:'private-original-pages',setup(plugin){
    plugin.onResolve({filter:/^studio:original-pages$/},()=>({path:'originals',namespace:'studio-private'}));
    plugin.onLoad({filter:/.*/,namespace:'studio-private'},()=>({loader:'js',contents:
      'export const mayServeBuild='+serveBuild+';export const privateBytes=()=>Uint8Array.from(atob('+JSON.stringify(bytes.toString('base64'))+'),c=>c.charCodeAt(0));'}));
  }};
}
