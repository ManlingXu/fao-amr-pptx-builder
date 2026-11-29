/* The server authorizes model calls and verifies evidence. The tab owns the conversation and private template. */
(() => {
  'use strict';
  if (!window.BROWSER_EDITION) return;
  const libraryOrigin=window.PPT_PUBLIC_ORIGINS?.libraryOrigin||'https://amr-evidence-library.light-sun-3036.chatgpt.site';
  const key='ppt-builder.hosted-chat.v5';
  const preference='ppt-builder.hosted-mode';
  const initial=()=>({topic:'',slides:[],messages:[],versions:[],reply:'',settings:{model:'live'},warnings:[],citations:[]});
  let state=initial(), active=false, status={available:false,reason:'checking'}, customFile=null, pending=null;
  const cachedFiles=new Map(), resourceUrls=new Set();
  try {const saved=JSON.parse(sessionStorage.getItem(key));if(saved?.messages&&saved?.slides&&saved?.versions)state=saved;}catch{}
  function persist(){try{sessionStorage.setItem(key,JSON.stringify(state));}catch{}}
  function preferred(){try{return sessionStorage.getItem(preference)||'';}catch{return '';}}
  let wantsOffline=preferred()==='offline';
  function choose(mode){
    wantsOffline=mode==='offline';
    active=mode==='live'&&status.available;
    try{sessionStorage.setItem(preference,wantsOffline?'offline':'live');}catch{}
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
    active=status.available&&!wantsOffline;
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
    resourceUrls.clear();cachedFiles.clear();pending=null;customFile=null;state=initial();persist();
  }
  function normalized(s){
    const id=String(s.evidenceId||'').trim(),source=String(s.sourceId||''),page=Number(s.page),summary=String(s.summary||'').trim();
    if(!id||!source||!Number.isInteger(page)||page<1||!summary||!s.title||!url(s.sourceUrl)||!url(s.citationUrl))throw Error('The server returned an incomplete source record. Retry your request.');
    return {...s,evidenceId:id,sourceId:source,page,title:String(s.title),summary,sourceTitle:String(s.sourceTitle||source),sourceUrl:url(s.sourceUrl),citationUrl:url(s.citationUrl)};
  }
  async function templateOutput(slides,opts){
    const own=opts.template==='custom';
    let file;
    if(own){
      const item=await window.preparedTemplate.load();
      if(!item||item.id!==opts.preparedId)return null;
      file=item.file;
    }else file=await window.StudioTemplates.builtin(opts.template);
    return window.StudioTemplates.build(file,slides,{title:opts.topic,language:opts.language,template:opts.template,layout:opts.layout||(opts.template==='briefing'?'split':'stacked'),cover:own&&!!opts.templateCover,closing:own&&!!opts.templateClosing});
  }
  async function setTemplate(file){
    if(!window.StudioTemplates?.validate)throw Error('The private template editor did not load. Refresh and retry.');
    await window.StudioTemplates.validate(file);customFile=file;
  }
  async function versionFiles(v,recover=false){
    if(!recover)window.SlideSources.requireDistinctPages(v.slides);
    if(cachedFiles.has(v.id))return cachedFiles.get(v.id);
    const files={};
    try{
      const blob=await templateOutput(v.slides,v);
      if(blob)files.pptx=fileLink(blob);
      else if(!recover)throw Error('Choose your PowerPoint file again in the setup card.');
      const sources=window.SlideSources.describe(v.slides,v);
      files.sources=reportLink({version:v.id,topic:v.topic,language:v.language,sourceSummary:sources.counts,primarySourceSummary:sources.primaryCounts,slides:v.slides.map((s,i)=>({slide:sources.slides[i].slide,evidenceId:s.evidenceId,title:s.title,summary:s.summary,source:sources.slides[i].primaryReference?.sourceTitle||s.sourceTitle,originalPage:sources.slides[i].primaryReference?.page,primaryReference:sources.slides[i].primaryReference,supportingReferences:sources.slides[i].supportingReferences,references:sources.slides[i].references,evidenceFields:s.evidenceFields||[],sourceUrl:s.sourceUrl,citationUrl:s.citationUrl}))});
      const checks=[{name:'Slides returned',count:v.slides.length},{name:'Distinct primary original page for each content slide',pass:sources.primaryCounts.uniqueOriginalPages===v.slides.length},{name:'Every output slide has an evidence identifier and original page',pass:v.slides.every(s=>s.evidenceId&&s.page>0)},{name:'Publisher and citation links present',pass:v.slides.every(s=>url(s.sourceUrl)&&url(s.citationUrl))}];
      files.qa=reportLink({version:v.id,scope:'Structural source and slide checks',checks,warnings:v.warnings});
      if(files.pptx)cachedFiles.set(v.id,files);return files;
    }catch(e){Object.values(files).forEach(release);throw e;}
  }
  async function history(){
    const versions=[];
    for(const v of state.versions)versions.push({id:v.id,slide_count:v.slides.length+(v.template==='custom'?Number(!!v.templateCover)+Number(!!v.templateClosing):0),language:v.language,template:v.template,preparedId:v.preparedId||'',templateCover:!!v.templateCover,templateClosing:!!v.templateClosing,layout:v.layout||(v.template==='briefing'?'split':'stacked'),filename:v.filename,rows:v.slides,files:await versionFiles(v,true)});
    return {...state,slides:slidesForDisplay(state.slides),settings:{...state.settings,model:'live'},messages:state.messages,
      versions,model_used:state.modelUsed===true,warnings:[...state.warnings,...(versions.some(v=>!v.files.pptx)?['A previous custom-template file was cleared on reload. Choose your template and generate again.']:[])]};
  }
  function uniqueId(){return crypto.randomUUID();}
  async function turn(body={},generate=false){
    const settings={...body.settings};
    const historyTurns=state.messages.filter(t=>t.role==='user'||t.role==='assistant').slice(-8).map(t=>({role:t.role,content:String(t.content).slice(0,700)}));
    const theme='teal';
    const payload={action:generate?'export':'chat',message:generate?'':(body.message||'Apply the selected settings to the current brief.'),history:historyTurns,
      slides:state.slides.map(({evidenceId,sourceId,page,title,summary,notes,proof,adapted,sourceKeys,evidenceFields,comparison})=>({evidenceId,sourceId,page,title,summary,notes,proof,adapted,sourceKeys,evidenceFields,comparison})),previousLanguage:state.settings.language||settings.language||'en',topic:String(state.topic||'').slice(0,300),language:settings.language||'en',theme,
      settings:{count:settings.count,countExact:settings.countExact===true,language:settings.language||'en',audience:settings.audience||'',template:'custom',mode:settings.mode,min_year:settings.min_year}};
    if(!generate&&state.awaitingTopic)payload.action='generate';
    const recent=state.researchKeys??[...state.messages].reverse().find(t=>t.role==='assistant'&&t.citations?.length)?.citations.map(c=>c.evidenceId);
    if(recent?.length)payload.recentSources=[...new Set(recent.filter(id=>/^P[1-9]\d{0,3}\.[1-9]\d{0,4}$/.test(id)))].slice(0,32);
    if(state.pendingBrief||state.brief)payload.brief=(state.slides.length?state.brief:state.pendingBrief)||state.brief||state.pendingBrief;
    // A shorter follow-up to an unfinished new brief belongs to that brief.
    // Keep the signed draft in the tab until the replacement succeeds.
    const pendingNew=state.pendingIsNew??(state.pendingBrief!==state.brief);
    if(!generate&&state.pendingBrief&&pendingNew&&state.slides.length){
      const {readBrief}=await import('./evidence/brief-request.mjs');
      const resize=readBrief(payload.message);
      if(resize.resizeOnly){
        payload.action='generate';payload.slides=[];payload.topic='';payload.brief=state.pendingBrief;
        payload.settings.count=resize.count;payload.settings.countExact=true;
        const subject=readBrief(state.pendingBrief).wording;
        payload.message=('Create a '+resize.count+'-slide presentation for this brief: '+subject).slice(0,1600);
        delete payload.recentSources;
      }
    }
    const signature=JSON.stringify(payload);
    if(!pending||pending.signature!==signature)pending={id:uniqueId(),signature};
    // A proxy may close the connection while the model is still writing. Poll
    // with the very same request ID so the server returns that turn's result.
    const liveId=pending.id,serialized=JSON.stringify({...payload,requestId:liveId});
    const started=Date.now(),deadline=started+240000;
    let data,delay=1500;
    while(Date.now()<deadline){
      const controller=new AbortController();
      const timer=setTimeout(()=>controller.abort(),Math.min(65000,deadline-Date.now()));
      let response;
      try{
        response=await fetch('/api/live/chat',{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json'},body:serialized,signal:controller.signal});
        data=await response.json().catch(()=>null);
      }catch{data=null;}
      finally{clearTimeout(timer);}
      if(response?.ok&&typeof data?.reply==='string')break;
      const code=data?.code||data?.error;
      const temporary=code==='in_progress'||code==='cooldown'||!response||(!data&&[502,503,504].includes(response.status));
      if(!temporary){
        if(['model_failed','recover_failed','different_request'].includes(code))pending=null;
        throw Error(data?.message||'The live service could not complete this request.');
      }
      const requested=Number(response?.headers.get('Retry-After')||0)*1000;
      await new Promise(resolve=>setTimeout(resolve,Math.min(Math.max(delay,requested),8000)));
      delay=Math.min(delay*1.6,6000);
    }
    if(typeof data?.reply!=='string')throw Error('Your briefing is still processing. Send the same request again to retrieve its result.');
    const slides=Array.isArray(data.slides)?data.slides.map(normalized):state.slides;
    const warnings=Array.isArray(data.warnings)?data.warnings.filter(x=>typeof x==='string'):[];
    const language=data.language||settings.language||'en',topic=data.topic||state.topic||body.message||'AMR briefing';
    let v;
    if(data.download){
      if(!slides.length)throw Error('There are no source-backed slides to export yet.');
      const download=data.download;
      const external=download.kind==='public'?publicDeck(download.url):'';
      if(!external&&download.kind!=='client')throw Error('The server did not provide a verified PowerPoint download.');
      v={id:'v'+((state.sequence||0)+1),topic,brief:data.brief||state.brief||topic,language,template:settings.template||'briefing',layout:settings.layout,preparedId:settings.preparedId||'',templateCover:!!settings.templateCover,templateClosing:!!settings.templateClosing,theme:data.theme||theme,slides,warnings,url:external,
        filename:(typeof download.fileName==='string'?download.fileName:'AMR-Briefing.pptx').split(/[\\/]/).pop()};
      await versionFiles(v);
    }
    const updatesDraft=slides.length>0&&(v||['outline','revise','generate'].includes(data.intent));
    state.showDraft=!!updatesDraft||(['preview','template'].includes(data.intent)&&state.slides.length>0);
    state.awaitingTopic=data.awaitingTopic===true;
    state.modelUsed=data.modelUsed===true;state.modelName=data.modelName;
    if(updatesDraft){
      state.topic=topic;state.slides=slides;state.brief=data.brief||state.brief;
      state.pendingBrief='';state.researchKeys=(data.citations||[]).map(c=>c.evidenceId);
    }else if(data.brief && data.availableCount!=null){
      state.pendingBrief=data.brief;state.pendingIsNew=data.intent!=='revise';
    }
    else if(!state.slides.length&&data.intent==='answer'&&data.citations?.length)state.brief=body.message;
    if(Array.isArray(data.researchKeys)){state.researchKeys=data.researchKeys;if(data.availableCount==null)state.pendingBrief='';}
    state.settings={...settings,language:updatesDraft||!state.slides.length?language:state.settings.language,model:'live',theme:data.theme||theme,count:data.requestedCount??settings.count};
    state.warnings=warnings;state.reply=data.reply;
    state.citations=Array.isArray(data.citations)?data.citations:[];
    state.sourceSuggestions=Array.isArray(data.sourceSuggestions)?data.sourceSuggestions.filter(s=>s.coverage==='original_page_locator'&&url(s.downloadUrl)).slice(0,3):[];
    const userText=generate?'Generate PowerPoint':body.message||'Update deck settings';
    state.messages.push({role:'user',content:userText},{role:'assistant',content:data.reply,citations:state.citations,sourceSuggestions:state.sourceSuggestions,versionId:v?.id,modelUsed:state.modelUsed,modelName:state.modelName,workSummary:data.workSummary,modelCalls:data.modelCalls});state.messages=state.messages.slice(-60);
    if(v){state.sequence=(state.sequence||0)+1;state.versions.push(v);if(state.versions.length>12)clearFiles(state.versions.shift());}
    pending=null;persist();return history();
  }
  async function applySetup(choice){
    const languageChanged=choice.language!==state.settings.language;
    const audienceChanged=(choice.audience||'')!==(state.settings.audience||'');
    // Translate/adapt every existing slide before resizing, so retained slides and
    // new slides use the same language. A count-only edit preserves old wording.
    let result;
    if(languageChanged||audienceChanged){
      const instructions=[];
      if(languageChanged)instructions.push('Translate every slide title, body and speaker notes into '+new Intl.DisplayNames(['en'],{type:'language'}).of(choice.language)+' ('+choice.language+').');
      if(audienceChanged)instructions.push(choice.audience?'Adapt the wording throughout the draft for this audience: '+choice.audience+'.':'Adapt the draft for a general audience.');
      instructions.push('Keep the current slide order, slide count and original sources.');
      result=await turn({message:instructions.join(' '),settings:{...choice,count:state.slides.length}});
      if(!result.showDraft)return result;
    }
    if(choice.count!==state.slides.length)return turn({message:'Make the current presentation '+choice.count+' slides.',settings:choice});
    return result||turn({settings:choice},true);
  }
  async function offline(method,path,body={}){
    if(path==='/api/reset'||path==='/api/logout')reset();
    return window.browserAPI(method,path,body);
  }
  async function restyle(version,choice){
    const prior=state.versions.find(item=>item.id===version);
    if(!prior)throw Error('This version is no longer in this session.');
    const seq=(state.sequence||0)+1;
    const v={...prior,id:'v'+seq,template:choice.template,layout:choice.layout,preparedId:choice.preparedId||'',templateCover:false,templateClosing:false,slides:structuredClone(prior.slides),filename:'AMR-'+choice.template+'-v'+seq+'.pptx'};
    await versionFiles(v);
    state.sequence=seq;state.versions.push(v);
    if(state.versions.length>12)clearFiles(state.versions.shift());
    state.slides=v.slides;state.topic=v.topic;state.brief=v.brief||v.topic;state.pendingBrief='';state.awaitingTopic=false;
    state.citations=v.slides.flatMap(row=>window.SlideSources.referencesFor(row));
    state.researchKeys=[...new Set(state.citations.map(ref=>ref.evidenceId))];state.sourceSuggestions=[];
    state.settings={...state.settings,...choice,language:v.language,count:v.slides.length};state.reply='Applied the selected design to all '+v.slides.length+' slides from '+prior.id+'.';
    state.showDraft=true;state.modelUsed=false;state.modelName=undefined;
    state.messages.push({role:'assistant',content:state.reply,versionId:v.id});persist();return history();
  }
  window.liveStudio={libraryOrigin,probe,choose,get active(){return active;},get offlineSelected(){return wantsOffline;},get status(){return status;},get templateName(){return customFile?.name||'';},setTemplate,reset,history,turn,restyle,applySetup,offline,publicDeck};
})();
