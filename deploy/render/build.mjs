import { build } from 'esbuild';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { runInNewContext } from 'node:vm';
import { gunzipSync } from 'node:zlib';
import { mkdir, mkdtemp, readFile, rename, rm, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {privateOriginals} from './vendor/studio/scripts/private-originals.mjs';
import { publicFiles } from './vendor/studio/scripts/public-files.mjs';
import {attachPublisherFigures} from './scripts/publisher-figures.mjs';
import {attachReadingNotes} from './scripts/reading-notes.mjs';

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

async function buildStudio(origin, output, searchNotes) {
  // Generate a blank 16:9 presentation using the PptxGenJS distribution bundled with Studio.
  const writer = {setTimeout, clearTimeout, setImmediate, clearImmediate, Uint8Array, ArrayBuffer};
  const writerPath = path.join(studio, 'dist/vendor/pptxgen.bundle.js');
  runInNewContext(await readFile(writerPath, 'utf8'), writer, {filename: writerPath});
  const blank = new writer.PptxGenJS();
  blank.layout = 'LAYOUT_WIDE';
  blank.title = 'Briefing';
  blank.author = 'PPT Builder';
  blank.addSlide();
  const templateFolder = path.join(studio, 'dist/templates');
  await mkdir(templateFolder, {recursive: true});
  await writeFile(path.join(templateFolder, 'briefing.pptx'),
    await blank.write({outputType: 'uint8array', compression: true}));
  const assets = await publicFiles(path.join(studio, 'dist'));
  const publicConfig = 'window.PPT_PUBLIC_ORIGINS=Object.freeze(' +
    JSON.stringify({libraryOrigin:origin, studioOrigin:origin}) + ');\n' +
    "const canonical=document.createElement('link');canonical.rel='canonical';" +
    "canonical.href=window.PPT_PUBLIC_ORIGINS.studioOrigin+'/';" +
    "document.head.append(canonical);\n";
  assets['/public-origins.js'] = {
    type:'text/javascript; charset=utf-8', size:Buffer.byteLength(publicConfig), body:publicConfig,
    binary:false, etag:'"'+createHash('sha256').update(publicConfig).digest('hex').slice(0,24)+'"',
  };
  if(process.env.PPT_NATIVE_TEAMS_UPSTREAM){
    const manifest = Object.fromEntries(Object.entries(assets).map(([key, {body, ...metadata}]) =>
      [key, key === '/public-origins.js' ? {...metadata, body} : {...metadata, file:key}]));
    const module = [
      "import {staticResponse} from '../vendor/studio/scripts/static-response.mjs';",
      "import {createReadStream} from 'node:fs';",
      "import {Readable} from 'node:stream';",
      "const assets = " + JSON.stringify(manifest) + ";",
      "const bodyFor = asset => asset.file ? Readable.toWeb(createReadStream(new URL('../vendor/studio/dist'+asset.file, import.meta.url))) : asset.body;",
      "export default {fetch:request=>staticResponse(assets,request,request,bodyFor)};",
    ].join("\n");
    await writeFile(output,module);
    return;
  }
  await build({
    absWorkingDir:studio, entryPoints:['scripts/worker-entry.mjs'], outfile:output,
    format:'esm', platform:'browser', target:'es2022', bundle:true, minifySyntax:true,
    define:{__APPROVED_LIBRARY_ORIGIN__:JSON.stringify(origin)},
    plugins:[await privateOriginals(studio),{
      name:'studio-static-files',
      setup(plugin) {
        plugin.onResolve({filter:/^studio:public-assets$/},()=>({path:'public',namespace:'studio'}));
        plugin.onLoad({filter:/.*/,namespace:'studio'},()=>({loader:'json',contents:JSON.stringify(assets)}));
        plugin.onResolve({filter:/^studio:reading-notes$/},()=>({path:'notes',namespace:'slide-discovery'}));
        plugin.onLoad({filter:/.*/,namespace:'slide-discovery'},()=>({loader:'json',contents:JSON.stringify(searchNotes)}));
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
  const catalog = JSON.parse(index);
  const registry = JSON.parse(await readFile(path.join(studio,'src/evidence/notes.json'),'utf8'));
  const originalEntries = new Map(catalog.pages.map(p => [p.sourceId+'#'+p.page,p]));
  const sources = new Map(catalog.sources.map(s => [s.id,s]));
  for (const source of registry.sources) {
    const original = sources.get(source.id);
    if (original?.expectedSha256 !== source.expectedSha256) throw Error('Unknown evidence source in checked registry.');
  }
  for (const note of registry.pages) {
    const page = originalEntries.get(note.sourceId+'#'+note.page);
    if (!page || (page.evidenceId && page.evidenceId !== note.evidenceId)) throw Error('Invalid checked slide locator.');
    Object.assign(page,note);
  }
  Object.assign(catalog.coverage,await attachPublisherFigures(path.join(studio,'dist/figures'),sources,originalEntries));
  catalog.translations = {...catalog.translations,...registry.translations};
  catalog.coverage.checkedEvidencePages = registry.pages.length;
  const searchNotes = await attachReadingNotes(path.join(library,'corpus/reading-notes'),catalog,sources,originalEntries);
  const originalMeta=JSON.parse(await readFile(path.join(studio,'src/originals/pack-meta.json'),'utf8'));
  catalog.coverage.liveIndexedOriginalPages=originalMeta.pages;
  catalog.coverage.substantiveOriginalPages=originalMeta.substantivePages;
  catalog.pageLabelCounts = Object.fromEntries([...new Set(catalog.pages.map(p => p.titleKind))].map(kind => [kind,catalog.pages.filter(p => p.titleKind===kind).length]));
  await writeFile(corpus, JSON.stringify(catalog));
  const options = {cwd:library,stdio:'inherit'};
  execFileSync(process.env.PYTHON || 'python3', ['web/generate.py','--data',corpus,'--out',pages,
    '--origin',origin,'--studio-origin',origin],options);
  execFileSync(process.execPath, ['app/build.mjs','--origin',origin,'--frontend',pages,'--corpus',corpus,
    '--deck','tools/deck.mjs','--out',stage],options);
  return searchNotes;
}

const origin = canonicalOrigin();
await mkdir(built,{recursive:true});
const stage = await mkdtemp(path.join(built,'.stage-'));
try {
  const searchNotes = await buildLibrary(origin,stage);
  await buildStudio(origin,path.join(stage,'studio.mjs'),searchNotes);
  await rename(path.join(stage,'studio.mjs'),path.join(built,'studio.mjs'));
  await rename(path.join(stage,'dist/server/index.js'),path.join(built,'library.mjs'));
  console.log('Built Studio and Evidence Library for '+origin);
} finally {
  await rm(stage,{recursive:true,force:true});
}
