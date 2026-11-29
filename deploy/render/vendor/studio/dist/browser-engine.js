/* Standalone public edition. Only curated public-source summaries enter this tab. */
(() => {
  'use strict';
  if (!window.BROWSER_EDITION) return;
  const storageKey = 'ppt-builder.browser.tab.v5';
  const defaults = {count: 5, language: 'en', template: 'briefing', audience: '', mode: 'hybrid', model: 'offline', min_year: null};
  const fresh = () => ({topic: '', settings: {...defaults}, slides: [], versions: [], messages: [], reply: '', warnings: []});
  let state = fresh();
  try { state = JSON.parse(sessionStorage.getItem(storageKey) || 'null') || state; } catch {}
  const files = new Map();
  let catalogPromise;
  const save=()=>{try{sessionStorage.setItem(storageKey,JSON.stringify(state));}catch{}};
  const libraryOrigin=()=>window.PPT_PUBLIC_ORIGINS?.libraryOrigin||window.liveStudio?.libraryOrigin||location.origin;
  async function catalog(){
    if(!catalogPromise)catalogPromise=Promise.all([
      import(new URL('evidence/knowledge.mjs',document.baseURI).href),
      fetch(new URL('evidence/notes.json',document.baseURI)).then(r=>{if(!r.ok)throw Error('Checked source notes are unavailable. Reload to retry.');return r.json();}),
      import(new URL('evidence/brief-request.mjs',document.baseURI).href)
    ]).then(([module,data,briefs])=>{
      const sources=new Map(data.sources.filter(s=>s.status==='verified').map(s=>[s.id,s]));
      const rows=data.pages.filter(p=>p.titleKind==='editorial-summary'&&p.evidenceId&&p.summary&&sources.has(p.sourceId)).map(p=>{
        const source=sources.get(p.sourceId);
        return {id:p.evidenceId,sourceId:p.sourceId,page:p.page,title:p.title,summary:p.summary,translations:{
          zh:{title:p.titleZh,summary:p.summaryZh},...data.translations?.[p.evidenceId]},
          source:source.title,url:source.downloadUrl,publisherUrl:source.url,issued:source.issued,archiveMember:p.archiveMember||source.archiveMember||'',
          citationUrl:new URL('/sources/'+encodeURIComponent(p.sourceId)+'/#slide-'+p.page,libraryOrigin()).href};
      }).filter(r=>Number.isInteger(r.page)&&r.page>0&&r.url&&r.publisherUrl);
      return {rows,library:module.createLibrary(data),sources:data.sources,briefs};
    }).catch(e=>{catalogPromise=null;throw e;});
    return catalogPromise;
  }
  let discoveryPromise;
  async function originalPages(question){
    try{
      if(!discoveryPromise)discoveryPromise=Promise.all([
        import(new URL('discovery.mjs',document.baseURI).href),
        fetch(new URL('discovery.json',document.baseURI)).then(r=>{if(!r.ok)throw Error();return r.json();})
      ]).then(([module,data])=>module.createDiscovery(data)).catch(e=>{discoveryPromise=null;throw e;});
      return (await discoveryPromise).search(question,{limit:3});
    }catch{return [];}
  }
  function configuration(base, patch, message, requested) {
    const cfg={...base,...patch,model:'offline'};
    if(requested!==null)cfg.count=requested;
    cfg.count=Math.max(1,Math.min(20,parseInt(cfg.count,10)||defaults.count));
    if(/(?:in chinese|中文|mandarin)/i.test(message)) cfg.language='zh';
    if(/(?:in english|英文|英语)/i.test(message)) cfg.language='en';
    if(/^(zh|中文|chinese)/i.test(cfg.language)) cfg.language='zh';
    const year=message.match(/(?:since|from|after|自|从)\s*(20\d{2})/i);
    if(year) cfg.min_year=Number(year[1])+(/after\s*20/i.test(message)?1:0);
    cfg.min_year=parseInt(cfg.min_year,10)||null;
    if(!['compilation','hybrid','reconstruction'].includes(cfg.mode)) cfg.mode='hybrid';
    return cfg;
  }
  const isZh = cfg => cfg.language==='zh';
  const scope = (rows) => ({decks:new Set(rows.map(x=>x.source)).size, slides:rows.length});
  function localized(row,lang){
    const text=lang==='en'?row:row.translations[lang];
    if(!text?.title||!text.summary)return null;
    const notes=[text.summary,row.source+' · '+(lang==='zh'?'原始页码 ':'Original slide ')+row.page,row.url,row.archiveMember,row.citationUrl].filter(Boolean).join('\n');
    return {id:row.id,evidenceId:row.id,sourceId:row.sourceId,source:row.source,sourceTitle:row.source,page:row.page,url:row.url,sourceUrl:row.url,
      publisherUrl:row.publisherUrl,citationUrl:row.citationUrl,archiveMember:row.archiveMember,issued:row.issued,title:text.title,evidence:text.summary,summary:text.summary,notes,method:'Checked source summary'};
  }
  const pageKey=row=>JSON.stringify([row.sourceId,row.page]);
  function distinctPages(rows){
    const seen=new Set();
    return rows.filter(row=>{
      if(!row)return false;
      const key=pageKey(row);
      if(seen.has(key))return false;
      seen.add(key);return true;
    });
  }
  function slidesFor(query,cfg,rows,library){
    if(!query||query.length>500)return [];
    const result=library.run('assessEvidenceCoverage',{q:query,limit:20},libraryOrigin());
    if(result.status!=='candidate_evidence'||result.mayUseCheckedNotes!==true)return [];
    const available=new Map(rows.filter(r=>!cfg.min_year||Number(String(r.issued||'').slice(0,4))>=cfg.min_year).map(r=>[r.id,r]));
    return distinctPages(result.qualifiedEvidence.map(p=>available.get(p.evidenceId)).filter(Boolean).map(r=>localized(r,cfg.language))).slice(0,cfg.count);
  }
  const citations=slides=>slides.map(({evidenceId,sourceId,sourceTitle,page,sourceUrl,citationUrl,publisherUrl,archiveMember})=>({evidenceId,sourceId,sourceTitle,page,sourceUrl,citationUrl,publisherUrl,archiveMember}));
  function qa(version) {
    const slides=version.slides;
    const checks=[
      {name:'Requested slide count',pass:slides.length===version.settings.count,detail:slides.length+' / '+version.settings.count},
      {name:'Traceable external source and original slide',pass:slides.every(s=>/^https?:\/\//.test(s.url)&&Number(s.page)>0)},
      {name:'Distinct primary original page for each content slide',pass:distinctPages(slides).length===slides.length},
      {name:'Speaker notes on every slide',pass:slides.every(s=>Boolean(s.notes))},
      {name:'Minimum source year',pass:slides.every(s=>!version.settings.min_year||Number(String(s.issued).slice(0,4))>=version.settings.min_year)},
    ];
    return {version:version.id,edition:'Browser public-source collection',scope:'Structural checks; human review of relevance, translation and suitability remains necessary.',checks,passed:checks.every(c=>c.pass)};
  }
  async function buildFiles(v,required=false) {
    if(required)window.SlideSources.requireDistinctPages(v.slides);
    if(files.has(v.id))return files.get(v.id);
    const cfg=v.settings,own=cfg.template==='custom';
    const prepared=own?await window.preparedTemplate.load():null;
    const file=own?(prepared?.id===cfg.preparedId?prepared?.file:null):await window.StudioTemplates.builtin(cfg.template);
    if(required&&!file)throw Error('Choose your PowerPoint file again in the setup card.');
    const cover=own&&!!cfg.templateCover,closing=own&&!!cfg.templateClosing;
    const options={language:cfg.language,title:v.topic,template:cfg.template,layout:cfg.layout||(cfg.template==='briefing'?'split':'stacked'),cover,closing};
    const blob=file?await window.StudioTemplates.build(file,v.slides,options):null;
    const jsonLink=obj=>URL.createObjectURL(new Blob([JSON.stringify(obj,null,2)],{type:'application/json'}));
    const sources=window.SlideSources.describe(v.slides,cfg);
    const links={sources:jsonLink({version:v.id,topic:v.topic,sourceSummary:sources.counts,primarySourceSummary:sources.primaryCounts,slides:v.slides.map((s,i)=>({output_slide:sources.slides[i].slide,source:sources.slides[i].primaryReference?.sourceTitle||s.source,original_slide:sources.slides[i].primaryReference?.page,url:s.url,citationUrl:s.citationUrl,evidenceId:s.evidenceId,evidence:s.evidence,primaryReference:sources.slides[i].primaryReference,supportingReferences:sources.slides[i].supportingReferences,references:sources.slides[i].references}))}),qa:jsonLink(qa(v))};
    if(blob){links.pptx=URL.createObjectURL(blob);files.set(v.id,links);}
    return links;
  }
  async function snapshot(rows) {
    const versions=[];
    for(const v of state.versions) versions.push({id:v.id,slide_count:v.slides.length+(v.settings.template==='custom'?Number(!!v.settings.templateCover)+Number(!!v.settings.templateClosing):0),template:v.settings.template,preparedId:v.settings.preparedId||'',templateCover:!!v.settings.templateCover,templateClosing:!!v.settings.templateClosing,layout:v.settings.layout||(v.settings.template==='briefing'?'split':'stacked'),rows:v.slides,mode:v.settings.mode,language:v.settings.language,created_at:v.created_at,files:await buildFiles(v)});
    return {...state,versions,stats:scope(rows),model_used:'offline',edition:'browser'};
  }
  const addMessage=(role,content)=>{state.messages.push({role,content,text:content,...(role==='assistant'?{citations:state.citations||[],sourceSuggestions:state.sourceSuggestions||[]}:{})}); if(state.messages.length>60)state.messages.splice(0,2);};
  window.browserAPI=async function browserAPI(method,path,body={}) {
    const route=new URL(path,location.href).pathname;
    const {rows,library,sources,briefs}=await catalog();
    if(route==='/api/session'||route==='/api/status')return {edition:'browser',authenticated:true,role:'developer',requiresLogin:false,sessionId:'browser-tab',modelAvailable:false,stats:scope(rows)};
    if(route==='/api/developer')return {edition:'browser',role:'developer',runtime:{mode:'Browser demo',provider:'In-browser',model:'Offline retrieval',...scope(rows),corpus:'Public source summaries',sessions:1},limits:{model_calls:0,token_budget:0},usage:{model_calls:0,tokens_reserved:0}, events:state.versions.map(v=>({time:v.created_at,action:'Export '+v.id,outcome:'Completed'})),deployment:{tunnel_enabled:false}};
    if(route==='/api/reset'||route==='/api/logout'){
      for(const links of files.values()) Object.values(links).forEach(href=>URL.revokeObjectURL(href));
      files.clear(); state=fresh();save();return snapshot(rows);
    }
    if(route==='/api/history')return snapshot(rows);
    if(route==='/api/chat'&&body.action!=='generate'){
      const msg=String(body.message||'').trim();
      const ask=briefs.readBrief(msg);
      if(ask.count!==null&&(ask.count<1||ask.count>20))throw Error('Choose a slide count between 1 and 20.');
      const settings=configuration(state.settings,body.settings||{},msg,ask.count);
      if(!['zh','en','es','fr','ar'].includes(settings.language))throw Error('Choose a language with checked wording in the offline collection.');
      if(!msg&&!state.topic)throw Error('Enter a briefing topic first.');
      const why=msg.match(/^(?:why (?:did you )?(?:select |choose )?|explain |source (?:for )?)(?:slide )?(\d+)[?.! ]*$/i)||msg.match(/^(?:为什么选|解释|来源).*?第?\s*(\d+)\s*页[？?]?$/);
      const move=msg.match(/^move (?:slide )?(\d+) to (?:slide )?(\d+)[.! ]*$/i)||msg.match(/^(?:把|将)?第?(\d+)页移(?:到|至)第?(\d+)页$/);
      const remove=msg.match(/^(?:remove|delete) (?:slide )?(\d+)[.! ]*$/i)||msg.match(/^(?:删除|移除)第?(\d+)页$/);
      const replace=msg.match(/^replace (?:slide )?(\d+) with (.+)$/i)||msg.match(/^(?:把|将)?第?(\d+)页(?:替换|换|改)(?:为|成)(.+)$/);
      state.citations=[];state.sourceSuggestions=[];
      if(state.topic&&(why||move||remove||replace)){
        const idx=Number((why||move||remove||replace)[1])-1,dst=move?Number(move[2])-1:idx;
        if(Math.min(idx,dst)<0||Math.max(idx,dst)>=state.slides.length)throw Error('Choose a slide number in the current outline.');
        const s=state.slides[idx];
        if(why){state.reply=s.source+' · '+s.page+'\n'+s.evidence;state.citations=citations([s]);}
        if(move){state.slides.splice(dst,0,state.slides.splice(idx,1)[0]);state.reply='Moved slide '+(idx+1)+' to '+(dst+1)+'.';}
        if(remove){state.slides.splice(idx,1);state.settings.count=Math.max(1,state.slides.length);state.reply='Removed slide '+(idx+1)+'.';}
        if(replace){
          const used=new Set(state.slides.map(pageKey));
          const options=slidesFor(replace[2],{...settings,count:1},rows.filter(x=>!used.has(pageKey(x))),library);
          if(options.length){state.slides[idx]=options[0];state.reply='Replaced slide '+(idx+1)+' with '+options[0].title+'.';state.citations=citations(options);}
          else {state.reply='No unused checked source page supports this replacement. The existing slide is retained.';state.sourceSuggestions=await originalPages(replace[2]);}

        }
        addMessage('user',msg);addMessage('assistant',state.reply);save();return snapshot(rows);
      }
      if(state.topic&&/^(?:generate(?: (?:the |my )?(?:powerpoint|deck|pptx))?|confirm|生成(?:幻灯片|演示文稿|PPT)?|确认生成)[.!。 ]*$/i.test(msg))return window.browserAPI('POST','/api/export',{settings});
      const revise=state.topic && (!msg || /^apply settings$/i.test(msg) || /^(?:change|make (?:it|this)|switch|revise|instead|use (?:the|a|an|\d)|shorten|expand|focus|translate|add|remove|调整|改|换|缩|扩|聚焦|用|请改|请用)/i.test(msg));
      const settingsOnly=!msg||/^apply settings$/i.test(msg);
      const query=settingsOnly||ask.resizeOnly?(state.pendingBrief||state.topic):msg;
      const subject=briefs.briefSubject(briefs.readBrief(query).wording);
      const source=briefs.wholeReport(subject,sources);
      const candidates=source?rows.filter(r=>r.sourceId===source&&(!settings.min_year||Number(r.issued.slice(0,4))>=settings.min_year))
        .sort((a,b)=>a.page-b.page).map(r=>localized(r,settings.language)):
        slidesFor(ask.deck||settingsOnly?subject:query,settings,rows,library);
      let retained=[];
      if((ask.resizeOnly||settingsOnly)&&!state.pendingBrief&&state.slides.length){
        const available=new Map(rows.filter(r=>!settings.min_year||Number(r.issued.slice(0,4))>=settings.min_year).map(r=>[pageKey(r),r]));
        retained=state.slides.map(slide=>{
          const original=available.get(pageKey(slide));
          return original&&localized(original,settings.language);
        });
      }
      const matches=distinctPages([...retained,...candidates]).slice(0,settings.count);
      if((ask.count!==null||settingsOnly||settings.countExact||settings.count!==5)&&settings.count!==matches.length){
        state.showDraft=false;state.pendingBrief=query;state.settings=settings;state.warnings=[];state.citations=[];state.sourceSuggestions=[];
        state.reply=!query?(isZh(settings)?'想用什么主题，或哪份原始 PPT？':'Which topic or source presentation should I use?'):
          briefs.sizeMessage(settings.count,matches.length,settings.language);
        if(msg)addMessage('user',msg);addMessage('assistant',state.reply);save();return snapshot(rows);
      }
      if(revise&&!settingsOnly&&!matches.length&&state.slides.length){
        state.reply='The checked sources do not support that revision. The current outline is retained.';state.citations=[];state.sourceSuggestions=await originalPages(query);
        addMessage('user',msg);addMessage('assistant',state.reply);save();return snapshot(rows);
      }
      state.showDraft=matches.length>0;state.pendingBrief='';state.topic=query;state.settings=settings;state.slides=matches;state.citations=citations(matches);state.warnings=[];
      const zh=isZh(settings),n=state.slides.length;
      if(!n)state.sourceSuggestions=await originalPages(query);
      if(n<settings.count)state.warnings.push(zh?'当前资料只支持 '+n+' 页。':'The available evidence supports '+n+' of '+settings.count+' requested slides.');
      state.reply= n?(zh?'已为你拟好 '+n+' 页大纲。可以查看原始出处，或继续调整后生成 PowerPoint。':'I found evidence for '+n+' slides. Review the outline and its sources, or refine the brief before generating your PowerPoint.'):(zh?'当前公开样本中没有符合主题和年份的资料。可以尝试兽医审慎用药、家禽养殖或调整年份。':'I found no matching slides in this public sample. Try veterinary stewardship or poultry, or adjust the source year.');
      if(msg)addMessage('user',msg);addMessage('assistant',state.reply);save();return snapshot(rows);
    }
    if(route==='/api/export'||(route==='/api/chat'&&body.action==='generate')){
      const prior=body.version?state.versions.find(v=>v.id===body.version):null;
      if(body.version&&!prior)throw Error('That version is unavailable in this tab.');
      if(!(prior?.slides||state.slides).length)throw Error('Choose a topic with matching sources before generating a PowerPoint.');
      const cfg={...(prior?.settings||state.settings),...(body.settings||{})};
      if(body.template)cfg.template=body.template;
      const v={id:'v'+((state.sequence||0)+1),topic:prior?.topic||state.topic||'Evidence briefing',settings:cfg,created_at:new Date().toISOString(),slides:structuredClone(prior?.slides||state.slides)};
      await buildFiles(v,true);
      state.sequence=(state.sequence||0)+1; state.versions.push(v);
      if(state.versions.length>12){const old=state.versions.shift();Object.values(files.get(old.id)||{}).forEach(url=>URL.revokeObjectURL(url));files.delete(old.id);}
      state.reply=isZh(cfg)?'可编辑的 PowerPoint、逐页来源和质量报告已生成。':'Your editable PowerPoint, slide-by-slide source report and QA report are ready.';
      state.slides=structuredClone(v.slides);state.topic=v.topic;state.settings=cfg;state.pendingBrief='';state.citations=citations(v.slides);state.sourceSuggestions=[];
      addMessage('assistant',state.reply);state.messages.at(-1).versionId=v.id;state.showDraft=true;save();return snapshot(rows);
    }
    throw Error('This operation requires the local edition.');
  };
})();
