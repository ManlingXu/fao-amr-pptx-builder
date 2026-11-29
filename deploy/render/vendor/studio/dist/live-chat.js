/* The server authorizes model calls and verifies evidence. The tab owns the conversation and private template. */
(() => {
  'use strict';
  if (!window.BROWSER_EDITION) return;
  const libraryOrigin=window.PPT_PUBLIC_ORIGINS?.libraryOrigin;
  const key='ppt-builder.hosted-chat.v1';
  const preference='ppt-builder.hosted-mode';
  const initial=()=>({topic:'',slides:[],messages:[],versions:[],reply:'',settings:{model:'live'},warnings:[],citations:[]});
  let state=initial(), active=false, status={available:false,reason:'checking'}, customFile=null, pending=null, loadingEngine;
  const cachedFiles=new Map(), resourceUrls=new Set(), offlineOverrides=new Map();
  const offlineMetaKey='ppt-builder.private-output-metadata.v1';
  let offlineMeta={};
  try{offlineMeta=JSON.parse(sessionStorage.getItem(offlineMetaKey)||'{}')||{};}catch{}
  function saveOfflineMeta(){try{sessionStorage.setItem(offlineMetaKey,JSON.stringify(offlineMeta));}catch{}}
  try {const saved=JSON.parse(sessionStorage.getItem(key));if(saved?.messages&&saved?.slides&&saved?.versions)state=saved;}catch{}
  function persist(){try{sessionStorage.setItem(key,JSON.stringify(state));}catch{}}
  function preferred(){try{return sessionStorage.getItem(preference)||'';}catch{return '';}}
  function choose(mode){
    active=mode==='live'&&status.available;
    try{sessionStorage.setItem(preference,active?'live':'offline');}catch{}
    return active;
  }
  async function probe(){
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),6500);
    try{
      const r=await fetch('/api/live/status',{cache:'no-store',credentials:'same-origin',signal:controller.signal});
      if(!r.ok||!r.headers.get('content-type')?.includes('application/json'))throw Error();
      const d=await r.json();
      status={available:d.available===true,reason:d.reason|| (d.available?'ready':'not_configured'),message:typeof d.message==='string'?d.message:'',model:typeof d.model==='string'?d.model:''};
    }catch{status={available:false,reason:'status_unavailable',message:'The live service could not be reached. You can retry or use the offline demo.'};}
    finally{clearTimeout(timer);}
    active=status.available&&preferred()!=='offline';
    return status;
  }
  function publicDeck(raw){
    if(!raw)return '';
    try{
      const u=new URL(raw,libraryOrigin);
      return u.origin===libraryOrigin&&u.pathname==='/api/v1/deck.pptx'&&!u.username&&!u.password?u.href:'';
    }catch{return '';}
  }
  function url(raw){try{const u=new URL(raw);return /^https?:$/.test(u.protocol)&&!u.username&&!u.password?u.href:'';}catch{return '';}}
  function fileLink(blob){const link=URL.createObjectURL(blob);resourceUrls.add(link);return link;}
  function release(link){if(resourceUrls.delete(link))URL.revokeObjectURL(link);}
  function reportLink(data){return fileLink(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));}
  function slidesForDisplay(rows){
    return rows.map(s=>({...s,body:s.summary,evidence:s.evidence||s.summary,source:s.sourceTitle,url:s.sourceUrl,method:s.adapted?'Adapted from verified source':'Checked source summary'}));
  }
  function clearFiles(v){
    const links=cachedFiles.get(v.id)||{};Object.values(links).forEach(release);cachedFiles.delete(v.id);
  }
  function reset(){
    for(const link of resourceUrls)URL.revokeObjectURL(link);
    resourceUrls.clear();cachedFiles.clear();offlineOverrides.clear();offlineMeta={};saveOfflineMeta();pending=null;customFile=null;state=initial();persist();
  }
  function clientEngine(){
    if(window.PptxGenJS)return Promise.resolve(window.PptxGenJS);
    if(!loadingEngine)loadingEngine=new Promise((resolve,reject)=>{
      const script=document.createElement('script');script.src='vendor/pptxgen.bundle.js';
      script.onload=()=>resolve(window.PptxGenJS);
      script.onerror=()=>{loadingEngine=null;reject(Error('PowerPoint export did not load. Retry Generate PowerPoint.'));};
      document.head.append(script);
    });
    return loadingEngine;
  }
  async function makeStandard(v){
    const Engine=await clientEngine();const ppt=new Engine();ppt.layout='LAYOUT_WIDE';ppt.author='PPT Builder';ppt.title=v.topic;
    const cfg={teal:['145C57','EFF7F4','193B38'],slate:['404C71','F3F5FA','273046'],sand:['855438','FBF4EA','49362E']}[v.theme]||['145C57','EFF7F4','193B38'];
    const align=/^(ar|fa|ur|he)(-|$)/i.test(v.language)?'right':'left';
    const text=(s,value,x,y,w,height,size,more={})=>s.addText(String(value||''),{x,y,w,h:height,fontSize:size,margin:0,fit:'shrink',valign:'mid',fontFace:'Aptos',color:cfg[2],align,lang:v.language,...more});
    for(const [i,row] of v.slides.entries()){
      const slide=ppt.addSlide();slide.background={color:cfg[1]};
      slide.addShape(ppt.ShapeType.rect,{x:0,y:0,w:13.333,h:0.12,line:{transparency:100},fill:{color:cfg[0]}});
      text(slide,row.title,.72,.65,11.9,1.4,33,{bold:true});
      text(slide,row.summary,.75,2.16,11.82,2.66,22,{valign:'top'});
      text(slide,row.sourceTitle,.75,5.32,10.9,.65,15,{bold:true});
      text(slide,'Original slide '+row.page+'   ·   '+row.evidenceId,.75,6.08,7.6,.46,13,{color:cfg[0]});
      if(url(row.citationUrl))text(slide,'Source record',8.2,6.08,2.5,.46,13,{hyperlink:{url:row.citationUrl},color:cfg[0]});
      text(slide,String(i+1)+' / '+v.slides.length,11.0,6.08,1.35,.46,13,{align:'right'});
      slide.addNotes([row.notes||row.summary,row.sourceTitle+' · original slide '+row.page,url(row.sourceUrl),url(row.citationUrl)].filter(Boolean).join('\n\n'));
    }
    return ppt.write({outputType:'blob'});
  }
  function normalized(s){
    const id=String(s.evidenceId||'').trim(),source=String(s.sourceId||''),page=Number(s.page),summary=String(s.summary||'').trim();
    if(!id||!source||!Number.isInteger(page)||page<1||!summary||!s.title||!url(s.sourceUrl)||!url(s.citationUrl))throw Error('The server returned an incomplete source record. Retry your request.');
    return {...s,evidenceId:id,sourceId:source,page,title:String(s.title),summary,sourceTitle:String(s.sourceTitle||source),sourceUrl:url(s.sourceUrl),citationUrl:url(s.citationUrl)};
  }
  async function templateOutput(slides,opts){
    if(!customFile)throw Error('Choose your PowerPoint template in Deck settings before exporting.');
    if(!window.StudioTemplates?.build)throw Error('The template editor is unavailable. Refresh and select your file again.');
    return window.StudioTemplates.build(customFile,slides,{title:opts.topic,language:opts.language,cover:!!opts.templateCover,closing:!!opts.templateClosing});
  }
  async function setTemplate(file){
    if(!window.StudioTemplates?.validate)throw Error('The private template editor did not load. Refresh and retry.');
    await window.StudioTemplates.validate(file);customFile=file;
  }
  async function versionFiles(v,recover=false){
    if(cachedFiles.has(v.id))return cachedFiles.get(v.id);
    const files={};
    try{
      if(v.template==='custom'){
        if(!recover) files.pptx=fileLink(await templateOutput(v.slides,v));
      } else if(v.url) files.pptx=v.url;
      else files.pptx=fileLink(await makeStandard(v));
      files.sources=reportLink({version:v.id,topic:v.topic,language:v.language,slides:v.slides.map((s,i)=>({slide:i+1+(v.template==='custom'&&v.templateCover?1:0),evidenceId:s.evidenceId,title:s.title,summary:s.summary,source:s.sourceTitle,originalPage:s.page,sourceUrl:s.sourceUrl,citationUrl:s.citationUrl}))});
      const checks=[{name:'Slides returned',count:v.slides.length},{name:'Every output slide has an evidence identifier and original page',pass:v.slides.every(s=>s.evidenceId&&s.page>0)},{name:'Publisher and citation links present',pass:v.slides.every(s=>url(s.sourceUrl)&&url(s.citationUrl))}];
      files.qa=reportLink({version:v.id,scope:'Structural source and slide checks',checks,warnings:v.warnings});
      cachedFiles.set(v.id,files);return files;
    }catch(e){Object.values(files).forEach(release);throw e;}
  }
  async function history(){
    const versions=[];
    for(const v of state.versions)versions.push({id:v.id,slide_count:v.slides.length+(v.template==='custom'?Number(!!v.templateCover)+Number(!!v.templateClosing):0),language:v.language,template:v.template,filename:v.filename,files:await versionFiles(v,true)});
    return {...state,slides:slidesForDisplay(state.slides),settings:{...state.settings,model:'live'},messages:state.messages,
      versions,model_used:true,warnings:[...state.warnings,...(versions.some(v=>!v.files.pptx)?['A previous custom-template file was cleared on reload. Choose your template and generate again.']:[])]};
  }
  function uniqueId(){return crypto.randomUUID();}
  async function turn(body={},generate=false){
    const settings={...body.settings};
    const historyTurns=state.messages.filter(t=>t.role==='user'||t.role==='assistant').slice(-8).map(t=>({role:t.role,content:String(t.content).slice(0,700)}));
    const theme=settings.template==='field'?'sand':settings.template==='slate'?'slate':settings.template==='teal'?'teal':state.settings.theme||'teal';
    const payload={action:generate?'export':'chat',message:generate?'':(body.message||'Apply the selected settings to the current brief.'),history:historyTurns,
      slides:state.slides.map(({evidenceId,sourceId,page,title,summary,notes,proof,adapted})=>({evidenceId,sourceId,page,title,summary,notes,proof,adapted})),previousLanguage:state.settings.language||settings.language||'en',topic:String(state.topic||'').slice(0,300),language:settings.language||'en',theme,
      settings:{count:settings.count,language:settings.language||'en',audience:settings.audience||'',template:settings.template||'original',mode:settings.mode,min_year:settings.min_year}};
    const signature=JSON.stringify(payload);
    if(!pending||pending.signature!==signature)pending={id:uniqueId(),signature};
    const timed=new AbortController(),timer=setTimeout(()=>timed.abort(),110000);
    let data;
    try{
      const response=await fetch('/api/live/chat',{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json'},body:JSON.stringify({...payload,requestId:pending.id}),signal:timed.signal});
      data=await response.json().catch(()=>({}));
      if(!response.ok){const error=data.message||(typeof data.detail==='string'?data.detail:'')||data.error?.message||(typeof data.error==='string'?data.error:'');throw Error(error||'The live service could not complete this request. Retry or choose Offline demo.');}
      if(typeof data.reply!=='string')throw Error('The live service returned an incomplete answer. Please retry.');
    }catch(e){if(e.name==='AbortError')throw Error('The live request is taking longer than expected. Retry the same message to check its result.');throw e;}
    finally{clearTimeout(timer);}
    const slides=Array.isArray(data.slides)?data.slides.map(normalized):state.slides;
    const warnings=Array.isArray(data.warnings)?data.warnings.filter(x=>typeof x==='string'):[];
    const language=data.language||settings.language||'en',topic=data.topic||state.topic||body.message||'AMR briefing';
    let v;
    if(data.download){
      if(!slides.length)throw Error('There are no source-backed slides to export yet.');
      const download=data.download;
      const external=download.kind==='public'?publicDeck(download.url):'';
      if(!external&&download.kind!=='client')throw Error('The server did not provide a verified PowerPoint download.');
      v={id:'v'+((state.sequence||0)+1),topic,language,template:settings.template||'original',templateCover:!!settings.templateCover,templateClosing:!!settings.templateClosing,theme:data.theme||theme,slides,warnings,url:external,
        filename:(typeof download.fileName==='string'?download.fileName:'AMR-Briefing.pptx').split(/[\\/]/).pop()};
      await versionFiles(v);
    }
    state.topic=topic;state.settings={...settings,language,model:'live',theme:data.theme||theme};state.slides=slides;state.warnings=warnings;state.reply=data.reply;
    state.citations=Array.isArray(data.citations)?data.citations:[];
    const userText=generate?'Generate PowerPoint':body.message||'Update deck settings';
    state.messages.push({role:'user',content:userText},{role:'assistant',content:data.reply,citations:state.citations});state.messages=state.messages.slice(-60);
    if(v){state.sequence=(state.sequence||0)+1;state.versions.push(v);if(state.versions.length>12)clearFiles(state.versions.shift());}
    pending=null;persist();return history();
  }
  async function decorateOffline(snapshot){
    if(!snapshot?.versions?.length)return snapshot;
    const versions=snapshot.versions.map(v=>{
      const meta=offlineMeta[v.id];if(!meta)return v;
      return {...v,template:'custom',slide_count:v.slide_count+meta.extra,files:{...v.files,pptx:offlineOverrides.get(v.id)?.link}};
    });
    const lost=versions.some(v=>v.template==='custom'&&!v.files.pptx);
    return {...snapshot,versions,warnings:[...(snapshot.warnings||[]),...(lost?['Choose your private template and generate again to restore a custom PowerPoint after refreshing.']:[])]};
  }
  async function offline(method,path,body={}){
    if(path==='/api/reset'||path==='/api/logout')reset();
    const custom=body.settings?.template==='custom'||body.template==='custom';
    // A private template never enters the public retrieval engine or an HTTP request.
    const request=custom?{...body,...(body.template?{template:'original'}:{}),settings:{...body.settings,template:'original'}}:body;
    if(custom&&(path==='/api/export'||path==='/api/chat')&&!customFile)throw Error('Choose your PowerPoint template in Deck settings.');
    const before=custom?await window.browserAPI('GET','/api/history'):{};
    const snapshot=await window.browserAPI(method,path,request);
    if(custom&&snapshot.versions?.length&&(path==='/api/export'||snapshot.versions.length>(before.versions?.length||0))){
      const out=snapshot.versions.at(-1),rows=snapshot.slides.map(s=>({...s,summary:s.evidence,sourceTitle:s.source,sourceUrl:s.url,citationUrl:s.url,evidenceId:s.id}));
      const cover=!!body.settings?.templateCover,closing=!!body.settings?.templateClosing;
      const blob=await templateOutput(rows,{topic:snapshot.topic,language:snapshot.settings.language,templateCover:cover,templateClosing:closing});
      offlineOverrides.set(out.id,{link:fileLink(blob)});
      offlineMeta[out.id]={extra:Number(cover)+Number(closing)};saveOfflineMeta();
    }
    if(custom&&snapshot.settings)snapshot.settings={...snapshot.settings,template:'custom',templateCover:!!body.settings?.templateCover,templateClosing:!!body.settings?.templateClosing};
    return decorateOffline(snapshot);
  }
  window.liveStudio={probe,choose,get active(){return active;},get status(){return status;},get templateName(){return customFile?.name||'';},setTemplate,reset,history,turn,offline,publicDeck};
})();
