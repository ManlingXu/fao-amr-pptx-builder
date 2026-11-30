import catalog from '../evidence/discovery.json' with {type:'json'};
import publisherFigures from '../../dist/figures/catalog.json' with {type:'json'};
import reviewed from '../evidence/notes.json' with {type:'json'};
import {nativeChartPanels} from './chart-panels.mjs';
import {briefSubject,readBrief,wholeReport} from '../evidence/brief-request.mjs';

const catalogById = new Map(catalog.sources.map(s=>[s.id,s]));
const reviewedByPage = new Map(reviewed.pages.map(p=>[p.sourceId+'#'+p.page,p]));
const stop = new Set(('the and for from are with that this were who how what which did does for not can on by to a an into of in is was at as been be have has do how me my you us i our we it your use used slides slide ppt report presentation briefing make brief source sources give deck show original published according please answer study original notes give tell explain ask for new provide proposed compare present '+ 'les des le la et de du en un une pour el los las del para que en la il gli da di e em dos por').split(/\s+/));
export const normalize = text=>String(text??'').normalize('NFKD').replace(/\p{M}/gu,'').toLowerCase().replace(/[’‘]/g,"'").replace(/\s+/gu,' ').trim();
const words = text => {
  const list=normalize(text).match(/[\p{L}\p{N}]+/gu)||[];
  return list.flatMap(w=>{
    if(/[\u3400-\u9fff]/u.test(w)&&w.length>1)return Array.from({length:w.length-1},(_,i)=>w.slice(i,i+2));
    if(stop.has(w)||w.length<2)return [];
    if(w.length>5 && w.endsWith('ies'))return [w.slice(0,-3)+'y'];
    if(w.length>4 && w.endsWith('s')&&!w.endsWith('ss'))return [w.slice(0,-1)];
    return [w];
  });
};
const keyOf=p=>'P'+(p.s+1)+'.'+p.p;
const fieldNames={title:'slide title',text:'slide text',notes:'speaker notes',tables:'table',charts:'native chart',diagrams:'diagram',visuals:'reviewed figure',labels:'search label',reviewed:'reviewed source note'};
const origin=typeof __APPROVED_LIBRARY_ORIGIN__==='string'?__APPROVED_LIBRARY_ORIGIN__:'https://amr-evidence-library.light-sun-3036.chatgpt.site';
function splitField(text) {
  const lines=[];
  for(const line of String(text||'').split(/\n+/).map(s=>s.trim()).filter(Boolean)){
    if(line.length<=550){lines.push(line);continue;}
    for(const match of line.matchAll(/.{1,500}(?:[.;!?](?=\s)|\s|$)|.{1,500}/gu))lines.push(match[0].trim());
  }
  return lines;
}
function evidenceFields(p,source){
  const fields={};
  const figureDeck=publisherFigures[source.id];
  const artwork=figureDeck?.sourceSha256===source.expectedSha256 && figureDeck?.pages[p.p];
  const bindings=artwork && artwork.slideXmlSha256===p.hash ? artwork.panels : undefined;
  const panels=nativeChartPanels(p.charts,bindings,splitField);
  if(panels.charts.length)fields.charts=panels.charts;
  for(const kind of ['title','text','notes','tables','diagrams','visuals']){
    const values=kind==='visuals'?(p.visuals||[]).filter(v=>v.evidenceUse==='reviewed-facts').flatMap(v=>[
      v.summary,...(v.cells||[]).filter(r=>Array.isArray(r)).map(r=>r.join(' | '))]):p[kind];
    const chunks=(Array.isArray(values)?values:[values]).flatMap(splitField);
    if(chunks.length)fields[kind]=chunks;
  }
  if(panels.captions.length && fields.text){
    fields.text=fields.text.map(text=>{
      const bound=panels.captions.find(b=>b.caption===text);
      return bound?bound.label+' | '+text:text;
    });
  }
  if(bindings?.length && fields.text){
    fields.text=fields.text.filter(text=>!bindings.some(b=>b.label===text));
    if(!fields.text.length)delete fields.text;
  }
  const labels=(p.visuals||[]).filter(v=>v.evidenceUse!=='reviewed-facts').map(v=>String(v.summary||'').replace(/[0-9]+(?:[.,][0-9]+)*(?:\s*%)?/g,' ').trim()).filter(Boolean);
  if(panels.ambiguous)labels.push('Multiple charts share series labels. The original does not bind every series to its panel in the extracted text. Read the original image for those comparisons.');
  if(labels.length)fields.labels=labels;
  const checked=reviewedByPage.get(source.id+'#'+p.p);
  if(checked&&checked.slideXmlSha256===p.hash)fields.reviewed=[checked.summary];
  return fields;
}
function IDsFromRows(rows,limit){
  const counts=new Map();for(const row of rows)counts.set(row.s,(counts.get(row.s)||0)+1);
  return [...counts].sort((a,b)=>b[1]-a[1]).slice(0,limit).map(([s])=>s);
}
function overlap(query,terms){let score=0;for(const t of query)if(terms.has(t))score++;return score;}
const substantive=p=>Object.entries(p.fields).some(([k,lines])=>!['title','labels'].includes(k)&&lines.some(v=>v.replace(/\s/gu,'').length>=8));
export function createOriginalLibrary(data, searchNotes={}) {
  if(data.version!==1||data.sources.length!==catalog.sources.length||data.pages.length!==catalog.coverage.originalPages)
    throw Error('Incomplete original-slide library.');
  const sources=data.sources.map(id=>{const s=catalogById.get(id);if(!s)throw Error('Unexpected original presentation.');return s;});
  const verifiedTitles=sources.map(({id,title})=>({id,title,status:'verified'}));
  function namedReport(request){
    const id=wholeReport(briefSubject(readBrief(request).wording),verifiedTitles);
    if(!id)return null;
    return 'S'+(sources.findIndex(s=>s.id===id)+1);
  }
  const sourceWords=sources.map(s=>new Set(words(s.title+' '+s.country+' '+s.topic)));
  // Editions share the same publisher, country, language and title apart from the final year.
  const editions=sources.map(s=>{
    const title=normalize(s.title),m=/^(.*?)[\s(:–—-]+((?:19|20)\d{2})\)?$/.exec(title);
    return m?{year:Number(m[2]),series:[s.publisher,s.country,s.language,m[1]].map(normalize).join('|')}:null;
  });
  const newest=new Map();
  editions.forEach((e,i)=>{if(e&&(!newest.has(e.series)||editions[newest.get(e.series)].year<e.year))newest.set(e.series,i);});
  const editionSource=(i,scope)=>scope==='latest'&&Number.isInteger(i)&&editions[i]?newest.get(editions[i].series):i;
  function replacementSources(request,priorIndexes,sourceIds) {
    const current=priorIndexes.length===1?editions[priorIndexes[0]]:null;
    const years=new Set(String(request).match(/(?<!\d)(?:19|20)\d{2}(?!\d)/g)||[]);
    if(current)years.delete(String(current.year));
    const year=years.size===1?Number([...years][0]):null;
    const proposed=[...new Set(sourceIds)].filter(id=>{
      const idx=resolveSource(id);
      if(idx===null||priorIndexes.length===1&&idx===priorIndexes[0])return false;
      return !year||!editions[idx]||editions[idx].year===year;
    });
    if(proposed.length||!year||!current)return proposed;
    const index=editions.findIndex(e=>e?.series===current.series&&e.year===year);
    return index<0?[]:['S'+(index+1)];
  }
  const byKey=new Map(),bySource=sources.map(()=>[]),postings=new Map();
  const pages=data.pages.map((p,index)=>{
    const s=sources[p.s];if(!s||p.p!==bySource[p.s].length+1||!p.part||!p.hash)throw Error('Invalid original page sequence.');
    const row={s:p.s,p:p.p,key:keyOf(p),part:p.part,hash:p.hash,title:p.title||'',fields:evidenceFields(p,s),media:p.imageRefs||[],flags:p.flags||[]};
    const weights=new Map();
    for(const [kind,sections] of Object.entries(row.fields))for(const term of words(sections.join(' '))){
      const weight=kind==='labels'?1:kind==='title'?5:kind==='charts'||kind==='tables'?3:2;
      weights.set(term,Math.min(14,(weights.get(term)||0)+weight));
    }
    for(const term of words(searchNotes[s.id]?.[p.p-1])) {
      if(!weights.has(term))weights.set(term,1);
    }
    for(const [term,weight] of weights){
      if(!postings.has(term))postings.set(term,[]);
      postings.get(term).push(index*16+weight);
    }
    byKey.set(row.key,row);bySource[p.s].push(row);return row;
  });
  if(sources.some((s,i)=>s.slideCount!==bySource[i].length))throw Error('One or more original pages are missing.');
  function matchSources(text,maximum=10){
    const q=new Set(words(text)),raw=normalize(text);
    return sources.map((s,i)=>{
      const matches=overlap(q,sourceWords[i]),title=normalize(s.title);
      const explicit=title.length>9&&raw.includes(title);
      const score=matches?matches*(1+matches/Math.max(1,sourceWords[i].size))+(explicit?50:0):0;
      return {id:'S'+(i+1),title:s.title,country:s.country,language:s.language,year:s.issued||'',pages:s.slideCount,score};
    }).filter(x=>x.score>0).sort((a,b)=>b.score-a.score).slice(0,maximum).map(({score,...r})=>r);
  }
  function reference(key){
    const p=byKey.get(key);if(!p)return null;
    const s=sources[p.s];
    return {evidenceId:key,sourceId:s.id,sourceTitle:s.title,page:p.p,publisher:s.publisher,issued:s.issued,
      citationUrl:origin+'/sources/'+encodeURIComponent(s.id)+'/#slide-'+p.p,publisherUrl:s.url,
      sourceUrl:s.downloadUrl,originalDownloadUrl:s.downloadUrl,archiveMember:s.archiveMember||null,
      downloadKind:s.downloadKind||'presentation',sourceSha256:s.expectedSha256,originalPart:p.part,slideXmlSha256:p.hash};
  }
  function resolveSource(key){const m=/^S(\d+)$/.exec(key||'');return m&&sources[Number(m[1])-1]?Number(m[1])-1:null;}
  function ranked(query,sourceIndexes,requestedPage,minYear){
    const ts=new Set(words(query)),scores=new Float32Array(pages.length);
    for(const term of ts){
      const entries=postings.get(term);if(!entries)continue;
      const idf=Math.log(1+(pages.length-entries.length+.5)/(entries.length+.5));
      for(const code of entries){const n=code>>4,f=code&15;scores[n]+=idf*f/(3+f);}
    }
    const docs=sourceWords.map(tokens=>overlap(ts,tokens));
    const rankedRows=[];
    for(let i=0;i<pages.length;i++){
      const p=pages[i];if(sourceIndexes.length&&!sourceIndexes.includes(p.s))continue;
      if(requestedPage&&p.p!==requestedPage)continue;
      if(minYear&&!(Number(String(sources[p.s].issued||'').slice(0,4))>=minYear))continue;
      let score=scores[i]+Math.min(12,docs[p.s]*1.6);
      if(sourceIndexes.length)score+=2;
      if(!score)continue;
      if(!substantive(p))score*=.22;
      if(/^(?:thank you|references|bibliography|acknowledg|disclaimer|questions\??$)/i.test(p.title))score*=.4;
      rankedRows.push({p,score});
    }
    rankedRows.sort((a,b)=>b.score-a.score||a.p.p-b.p.p);
    return rankedRows.map(r=>r.p);
  }
  // Resolve the same document and page constraints for initial retrieval and retries.
  function sourceQueries(plan,message) {
    const keys=plan.sourceIds||[];
    const explicit=[...new Set(keys.map(id=>editionSource(resolveSource(id),plan.timeScope)).filter(Number.isInteger))];
    if(keys.length&&!explicit.length)return [];
    const queries=plan.queries?.length?plan.queries:[{terms:message,source:'',page:0}];
    return queries.slice(0,6).flatMap(q=>{
      const source=editionSource(resolveSource(q.source),plan.timeScope);
      if(q.source&&source===null&&!explicit.length)return [];
      const documents=source!==null&&(!explicit.length||explicit.includes(source))?[source]:explicit;
      return [{terms:q.terms||message,documents,page:Number.isInteger(q.page)&&q.page>0?q.page:0}];
    });
  }
  function search(message,plan,limit=22,minYear=0) {
    const lists=sourceQueries(plan,message).map(q=>{
      const matches=ranked(q.terms,q.documents,q.page,minYear);
      return plan.timeScope==='latest'?matches.filter(p=>editionSource(p.s,'latest')===p.s):matches;
    });
    const selected=new Map();
    for(let rank=0;selected.size<limit&&lists.some(l=>rank<l.length);rank++){
      for(const list of lists){if(list[rank])selected.set(list[rank].key,list[rank]);if(selected.size>=limit)break;}
    }
    return [...selected.values()];
  }
  function neighbors(seed,plan,limit=22){
    const queries=sourceQueries(plan,'');
    if(!queries.length)return [];
    const allowed=queries.flatMap(q=>q.documents);
    const pools=[...new Set([...allowed,...IDsFromRows(seed,4)])];
    const already=new Set(seed.map(p=>p.key));
    const added=[];
    const ordered=pools.map(s=>bySource[s].filter(p=>!already.has(p.key)&&substantive(p)&&
      queries.some(q=>(!q.documents.length||q.documents.includes(s))&&(!q.page||q.page===p.p)))
      .sort((a,b)=>Number(!a.fields.charts&&!a.fields.tables&&!a.fields.notes)-Number(!b.fields.charts&&!b.fields.tables&&!b.fields.notes)||a.p-b.p));
    for(let i=0;added.length<limit&&ordered.some(rows=>i<rows.length);i++){
      for(const rows of ordered){if(rows[i])added.push(rows[i]);if(added.length===limit)break;}
    }
    return added;
  }
  function context(rows,query,perPage=1450) {
    const ts=new Set(words(query));
    return rows.map(p=>{
      const s=sources[p.s], pass=[];
      for(const [kind,lines] of Object.entries(p.fields))for(const [i,line] of lines.entries()){
        const score=overlap(ts,new Set(words(line)))+(i===0?.4:0)+(['charts','tables','notes','reviewed'].includes(kind)?.2:0);
        pass.push({field:fieldNames[kind],key:kind+'.'+i,text:line,score});
      }
      pass.sort((a,b)=>b.score-a.score);
      let length=0;const used=new Set(),selected=[];
      const add=f=>{if(!f||used.has(f.key)||length+Math.min(620,f.text.length)>perPage)return;selected.push({field:f.field,key:f.key,text:f.text.slice(0,620)});length+=Math.min(620,f.text.length);used.add(f.key);};
      for(const kind of ['title','text','notes','tables','charts','diagrams','visuals','reviewed','labels'])add(pass.find(f=>f.key.startsWith(kind+'.')));
      for(const f of pass)add(f);
      const edition=editions[p.s];
      if(s.issued)selected.push({key:'issued.0',field:'catalogue publication date',text:'Published: '+s.issued});
      if(edition)selected.push({key:'edition.0',field:'catalogue edition',text:'Edition: '+edition.year+'. Latest edition of this title in this collection: '+editions[newest.get(edition.series)].year+'.'});
      const figureDeck=publisherFigures[s.id];
      const artwork=figureDeck?.sourceSha256===s.expectedSha256 && figureDeck?.pages[p.p];
      return {id:p.key,source:'S'+(p.s+1),document:s.title,country:s.country||'',page:p.p,material:selected,
        ...(artwork && artwork.slideXmlSha256===p.hash ? {reusablePublisherFigure:artwork.kind} : {}),
        imageOnly:!substantive(p)&&p.flags.includes('hasImages')};
    });
  }
  function legacyKey(id){const old=reviewed.pages.find(p=>p.evidenceId===id);if(!old)return null;const i=sources.findIndex(s=>s.id===old.sourceId);return bySource[i]?.[old.page-1]?.key||null;}
  return {pages:byKey,sources,matchSources,namedReport,replacementSources,reference,search,neighbors,context,legacyKey,resolveSource,
    at:(index,page)=>bySource[index]?.[page-1],sourceRows:index=>bySource[index]||[]};
}
