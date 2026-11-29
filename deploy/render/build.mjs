import { build } from 'esbuild';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { gunzipSync } from 'node:zlib';
import { mkdir, mkdtemp, readFile, rename, rm, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { publicFiles } from './vendor/studio/scripts/public-files.mjs';

const root = fileURLToPath(new URL('.', import.meta.url));
const library = path.join(root, 'vendor/library');
const studio = path.join(root, 'vendor/studio');
const built = path.join(root, 'built');

function canonicalOrigin() {
  const value = process.env.PUBLIC_ORIGIN || process.env.RENDER_EXTERNAL_URL ||
    'http://127.0.0.1:' + (process.env.PORT || '10000');
  const url = new URL(value);
  const local = ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname);
  if (!(url.protocol === 'https:' || (local && url.protocol === 'http:')) ||
      url.pathname !== '/' || url.username || url.password || url.search || url.hash) {
    throw new Error('PUBLIC_ORIGIN must be an HTTPS origin, or an HTTP loopback origin for local preview.');
  }
  return url.origin;
}

async function buildStudio(origin, output) {
  const assets = await publicFiles(path.join(studio, 'dist'));
  const publicConfig = 'window.PPT_PUBLIC_ORIGINS=Object.freeze(' +
    JSON.stringify({libraryOrigin:origin, studioOrigin:origin}) + ');\n' +
    "const canonical=document.createElement('link');canonical.rel='canonical';" +
    "canonical.href=window.PPT_PUBLIC_ORIGINS.studioOrigin+(/^\\/studio(?:\\.html)?\\/?$/.test(location.pathname)?'/studio':'/');" +
    "document.head.append(canonical);\n";
  assets['/public-origins.js'] = {
    type:'text/javascript; charset=utf-8', size:Buffer.byteLength(publicConfig), body:publicConfig,
    binary:false, etag:'"'+createHash('sha256').update(publicConfig).digest('hex').slice(0,24)+'"',
  };
  await build({
    absWorkingDir:studio, entryPoints:['scripts/worker-entry.mjs'], outfile:output,
    format:'esm', platform:'browser', target:'es2022', bundle:true, minifySyntax:true,
    define:{__APPROVED_LIBRARY_ORIGIN__:JSON.stringify(origin)},
    plugins:[{
      name:'studio-static-files',
      setup(plugin) {
        plugin.onResolve({filter:/^studio:public-assets$/},()=>({path:'public',namespace:'studio'}));
        plugin.onLoad({filter:/.*/,namespace:'studio'},()=>({loader:'json',contents:JSON.stringify(assets)}));
      },
    }],
  });
}

async function buildLibrary(origin, stage) {
  // Only the catalogue home is mounted at /library/. The API and source citations keep their original paths.
  const pages = path.join(stage,'pages');
  const corpus = path.join(stage, 'public-corpus.json');
  const packed = await readFile(path.join(library, 'corpus/public-corpus.json.gz'));
  const index = gunzipSync(packed);
  if (createHash('sha256').update(index).digest('hex') !== '622315fff2a6211ba55f9de70a9296c850223fbfcc61980d11413771dc6edd08') {
    throw new Error('Public corpus checksum mismatch.');
  }
  await writeFile(corpus, index);
  const options = {cwd:library,stdio:'inherit'};
  execFileSync(process.env.PYTHON || 'python3', ['web/generate.py','--data',corpus,'--out',pages,
    '--origin',origin,'--studio-origin',origin],options);
  execFileSync(process.execPath, ['app/build.mjs','--origin',origin,'--frontend',pages,'--corpus',corpus,
    '--deck','tools/deck.mjs','--out',stage],options);
}

const origin = canonicalOrigin();
await mkdir(built,{recursive:true});
const stage = await mkdtemp(path.join(built,'.stage-'));
try {
  await buildStudio(origin,path.join(stage,'studio.mjs'));
  await buildLibrary(origin,stage);
  await rename(path.join(stage,'studio.mjs'),path.join(built,'studio.mjs'));
  await rename(path.join(stage,'dist/server/index.js'),path.join(built,'library.mjs'));
  console.log('Built Studio and Evidence Library for '+origin);
} finally {
  await rm(stage,{recursive:true,force:true});
}
