import {createHash} from 'node:crypto';
import {mkdir,readFile,rename,rm,writeFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';

const primaryUrl = 'https://ppt-builder-studio.light-sun-3036.chatgpt.site/templates/nsa.pptx';
const expectedSize = 1624160;
const expectedDigest = '685e6cfee7f400af831b696724706af20159804275ee5c29f74210a9606048eb';
const folder = fileURLToPath(new URL('../vendor/studio/dist/templates/', import.meta.url));
const target = folder+'nsa.pptx';
const isApproved = bytes => bytes.length===expectedSize && createHash('sha256').update(bytes).digest('hex')===expectedDigest;

async function fetchApproved(url) {
  const response = await fetch(url,{
    redirect:'error',signal:AbortSignal.timeout(30000),
    headers:{'User-Agent':'Mozilla/5.0 (compatible; PPT-Builder-Render/1.0)','Accept':'application/vnd.openxmlformats-officedocument.presentationml.presentation, application/octet-stream'},
  });
  if(!response.ok || !response.body)throw Error('Template host returned HTTP '+response.status+'.');
  const length=response.headers.get('content-length');
  if(length!==null && Number(length)!==expectedSize && !response.headers.has('content-encoding'))throw Error('Unexpected template download length.');
  const chunks=[];
  let total=0;
  for await(const chunk of response.body){
    total+=chunk.length;
    if(total>expectedSize)throw Error('Template download exceeded its pinned size.');
    chunks.push(chunk);
  }
  const bytes=Buffer.concat(chunks,total);
  if(!isApproved(bytes))throw Error('Template checksum mismatch.');
  return bytes;
}

await mkdir(folder,{recursive:true});
let present;
try { present=await readFile(target); } catch(error) { if(error.code!=='ENOENT')throw error; }
if(!present || !isApproved(present)){
  const bytes=await fetchApproved(primaryUrl).catch(() =>
    fetchApproved('https://amr-studio-demo.onrender.com/templates/nsa.pptx'));
  const temp=target+'.'+process.pid+'.tmp';
  try {await writeFile(temp,bytes,{flag:'wx'});await rename(temp,target);}
  finally {await rm(temp,{force:true});}
}
console.log('Approved NSA PowerPoint template verified for this build.');
