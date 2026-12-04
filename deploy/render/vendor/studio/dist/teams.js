(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const browserEdition = window.BROWSER_EDITION === true;
  const nativeTeams = window.NATIVE_TEAMS === true;
  const live = browserEdition ? window.liveStudio : null;
  const defaults = {count: 5, mode: 'hybrid', template: browserEdition ? 'briefing' : 'original', language: 'en', audience: '', min_year: null, model: 'offline'};
  const suggestions = [
    ['book', '', 'Antimicrobial stewardship', 'Prepare a briefing for veterinary teams.', 'Create a briefing for veterinary teams on antimicrobial stewardship in food-producing animals.'],
    ['leaf', 'green', 'Poultry & prevention', 'Explore responsible use on farms.', 'Build a farmer training deck about poultry, disease prevention and responsible antimicrobial use.'],
    ['globe', 'orange', 'One Health coordination', 'Introduce cross-sector action on AMR.', 'Prepare an introductory One Health briefing on coordinating action against antimicrobial resistance.']
  ];
  let settings = {...defaults};
  let session = {};
  let current = {};
  let transcript = [];
  let busy = false;
  let custom = false;
  let requiredLogin = false;
  let toastTimer;
  let openSetup = null;
  let prepared=null, loadedPreparedId='', preparedLoadError='';
  const preparedLabel=()=>prepared?prepared.name:'My PowerPoint';
  async function readPrepared(){
    if(!browserEdition||!window.preparedTemplate){prepared=null;return;}
    try{
      const item=await window.preparedTemplate.load();
      prepared=item?.file&&item.id?item:null;preparedLoadError='';
    }catch{prepared=null;preparedLoadError='Private template storage is unavailable in this browser tab.';}
  }
  async function usePrepared(choice){
    await readPrepared();
    if(preparedLoadError)throw Error(preparedLoadError);
    if(!prepared||choice.preparedId!==prepared.id)throw Error('This prepared template changed or is unavailable. Choose a template in the presentation setup card.');
    if(loadedPreparedId!==prepared.id||!live.templateName){
      await live.setTemplate(prepared.file);
      loadedPreparedId=prepared.id;
    }
    choice.templateCover=!!prepared.cover;choice.templateClosing=!!prepared.closing;
  }
  const templateChoices = [['briefing','Briefing'],['nsa','NSA template'],['custom','Upload my own PowerPoint']];
  const languageChoices = [
    ['en','English'],
    ['zh','中文 · Chinese'],
    ['fr','Français · French'],
    ['es','Español · Spanish'],
    // Keep the native name on the left even when a mobile picker infers RTL from Arabic.
    ['ar','\u2066العربية · Arabic\u2069'],
    ['ru','Русский · Russian']
  ];
  function templateLabel(value){return value==='custom'?preparedLabel():value==='briefing'?'Briefing':'NSA template';}
  function setupKey(){return 'ppt-builder.setup.v5.'+(live&&!live.offlineSelected?'live':'offline');}
  function rememberSetup(choice){if(browserEdition)try{sessionStorage.setItem(setupKey(),JSON.stringify({count:choice.count,countExact:choice.countExact===true,language:choice.language,audience:choice.audience,template:choice.template,preparedId:choice.preparedId||'',templateCover:!!choice.templateCover,templateClosing:!!choice.templateClosing}));}catch{}}
  function restoreSetup(){
    if(!browserEdition)return {};
    try{return JSON.parse(sessionStorage.getItem(setupKey())||'{}')||{};}catch{return {};}
  }
  function clearSetup(){if(browserEdition)try{sessionStorage.removeItem(setupKey());}catch{}}
  function currentPreset(value){
    return ['briefing','custom','nsa'].includes(value)?value:'briefing';
  }
  function languageCode(input){
    const raw=input.trim().replaceAll('_','-');
    if(/^[a-z]{2,3}(?:-[a-z0-9]{2,8}){0,2}$/i.test(raw)) {
      try{return Intl.getCanonicalLocales(raw)[0];}catch{return '';}
    }
    const name=raw.toLocaleLowerCase();
    if(!name||!Intl.DisplayNames)return '';
    for(const displayLocale of new Set([navigator.language||'en','en','zh'])){
      const names=new Intl.DisplayNames([displayLocale],{type:'language',fallback:'none'});
      for(let a=97;a<=122;a++)for(let b=97;b<=122;b++){
        const code=String.fromCharCode(a,b);
        if(names.of(code)?.toLocaleLowerCase()===name)return code;
      }
    }
    return '';
  }
  function slideCountLabel(n){return n+' slide'+(Number(n)===1?'':'s');}
  function setupLine(value){return [templateLabel(value.template),slideCountLabel(value.count),String(value.language||'en').toUpperCase(),value.audience].filter(Boolean).join(' · ');}
  function el(tag, content, cls) {
    const result = document.createElement(tag);
    if (content !== undefined && content !== null) result.textContent = String(content);
    if (cls) result.className = cls;
    return result;
  }
  function icon(id) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
    const use = document.createElementNS('http://www.w3.org/2000/svg','use');
    svg.setAttribute('aria-hidden','true');
    use.setAttribute('href', '#i-' + id);
    svg.append(use);
    return svg;
  }
  function avatar() {
    const span = el('span', null, 'ppt-icon small'); span.setAttribute('aria-hidden','true');
    span.append(el('i'), el('b','P'));
    return span;
  }
  function button(label, callback, cls = 'regular-btn', symbol) {
    const btn = el('button', null, cls);
    btn.type = 'button';
    if (symbol) btn.append(icon(symbol));
    btn.append(document.createTextNode(label));
    btn.onclick = callback;
    return btn;
  }
  function info(msg) {
    $('toast').textContent = msg;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { $('toast').textContent = ''; }, 4500);
  }
  function formatted(value) {
    if (Array.isArray(value)) return value.map(formatted).filter(Boolean).join('\n');
    if (value && typeof value === 'object') return Object.values(value).map(formatted).filter(Boolean).join(' · ');
    return value == null ? '' : String(value);
  }
  function safeLink(raw, file = false) {
    if (typeof raw !== 'string' || !raw) return '';
    try {
      const url = new URL(raw, location.href);
      if (file) {
        if (browserEdition && url.protocol === 'blob:' && url.origin === location.origin) return url.href;
        if(browserEdition && live?.publicDeck(raw)===url.href)return url.href;
        if (url.origin === location.origin && (url.protocol === 'http:' || url.protocol === 'https:') && url.pathname.startsWith('/api/files/')) return url.href;
        return '';
      }
      return ['http:', 'https:'].includes(url.protocol) ? url.href : '';
    } catch { return ''; }
  }
  const pendingTurns=new Map();
  async function openAnonymousSession() {
    // Two new tabs share a host cookie. Serialize creation so the second request resumes it.
    const open=()=>api('POST','/api/session');
    const next=navigator.locks ? await navigator.locks.request('ppt-builder.session',open) : await open();
    if(!next.anonymousSession || !next.authenticated || !next.sessionId) throw Error('The presentation workspace could not be opened.');
    if(session.sessionId!==next.sessionId){
      forgetMessages();transcript=[];current={};settings={...defaults};custom=false;
    }
    session=next;requiredLogin=false;showAccount();
    if(session.nativeAgent)settings.model='openai';
    renderThread();
  }
  async function sessionFetch(path, options) {
    const response=await fetch(path,options);
    if(response.status===401 && session.anonymousSession && path!=='/api/session'){
      await openAnonymousSession();
      if(path==='/api/history')return fetch(path,options);
      throw Error('Your previous workspace expired. A new workspace is ready. Submit your request again.');
    }
    return response;
  }
  async function api(method, path, body) {
    if (browserEdition) {
      if(live&&!live.offlineSelected){
        if(path==='/api/status')return {requiresLogin:false,authenticated:true,role:'guest',sessionId:'live-tab',modelAvailable:live.active};
        if(path==='/api/history')return live.history();
        if(path==='/api/reset'){live.reset();return {sessionId:'live-tab'};}
        if(path==='/api/chat'||path==='/api/export'){
          if(!live.active)await live.probe();
          if(!live.active)throw Error((live.status.message||'Live GPT is temporarily unavailable.')+' Your draft is saved. Use Check connection to retry or select Offline demo.');
          if(body?.settings?.template==='custom'&&path==='/api/export')await usePrepared(body.settings);
          return live.turn(body||{},path==='/api/export');
        }
      }
      if((path==='/api/chat'||path==='/api/export')&&body?.settings?.template==='custom')await usePrepared(body.settings);
      return live?live.offline(method,path,body):window.browserAPI(method,path,body);
    }
    let pendingKey;
    if(session.leadershipGateway && session.authenticated && method==='POST' && ['/api/chat','/api/export'].includes(path)){
      const inputs=new TextEncoder().encode(JSON.stringify([path,body]));
      const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',inputs)),b=>b.toString(16).padStart(2,'0')).join('');
      pendingKey='ppt-builder.leadership.pending.'+session.sessionId+'.'+hash;
      let id=pendingTurns.get(pendingKey);
      try{id ||= sessionStorage.getItem(pendingKey);}catch{}
      id ||= crypto.randomUUID();
      pendingTurns.set(pendingKey,id);
      try{sessionStorage.setItem(pendingKey,id);}catch{}
      body={...body,requestId:id};
    }
    const response = await sessionFetch(path, {method, credentials: 'same-origin', cache:'no-store', headers:body ? {'Content-Type':'application/json'} : {}, body:body ? JSON.stringify(body) : undefined});
    if (!response.headers.get('content-type')?.includes('application/json')) throw Error('The presentation service is unavailable. Please try again.');
    const data = await response.json();
    if (!response.ok) {
      const error = Error(typeof data.detail === 'string' ? data.detail : data.error || 'The request could not be completed.');
      error.status = response.status; throw error;
    }
    if(pendingKey){
      pendingTurns.delete(pendingKey);
      try{sessionStorage.removeItem(pendingKey);}catch{}
    }
    return data;
  }
  function showDialog(kicker, title, content) {
    $('dialog-kicker').textContent = kicker; $('dialog-title').textContent = title; $('dialog-body').replaceChildren(content);
    $('close-dialog').hidden = requiredLogin;
    if (!$('modal').open) $('modal').showModal();
  }
  function close() { if (!requiredLogin) $('modal').close(); }
  $('close-dialog').onclick = close;
  $('modal').addEventListener('cancel', (e) => { if (requiredLogin) e.preventDefault(); });
  $('modal').addEventListener('click', e => { if (e.target === $('modal') && !requiredLogin) { const r = $('modal').getBoundingClientRect(); if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) close(); } });
  function setView(view) {
    $('chat-pane').hidden = view !== 'chat'; $('files-pane').hidden = view !== 'files';
    document.querySelectorAll('.tab[data-view]').forEach(btn => { btn.classList.toggle('active',btn.dataset.view===view); btn.setAttribute('aria-current',btn.dataset.view===view?'page':'false'); });
    document.querySelectorAll('.rail-item[data-view]').forEach(btn => btn.classList.toggle('on',btn.dataset.view===view));
    if (view === 'files') renderFiles();
    $('sidebar').classList.remove('open');
  }
  document.querySelectorAll('[data-view]').forEach(btn => { btn.onclick = () => setView(btn.dataset.view); });
  $('mobile-menu').onclick = () => $('sidebar').classList.toggle('open');
  function editionText() {
    if(nativeTeams){
      if(session.anonymousSession) return session.nativeAgent?'Teams · GPT-6.2 Sol':'Teams · Slide retrieval';
      if(session.leadershipGateway) return session.authenticated?'Leadership review · GPT-6.2 Sol':'Leadership review';
      if(session.personalTrial) return 'Personal AI test · '+session.personalTrial.remainingTurns+' reasoning turns remaining';
      return session.nativeAgent?'Teams staging · OpenAI evaluation':'Teams · Offline retrieval';
    }
    if(live&&!live.offlineSelected)return live.active?'Live GPT · Source-linked answers':'Live GPT · Waiting for connection';
    return browserEdition ? 'Offline demo · Public source sample' : 'Local workspace · ' + (settings.model === 'openai' ? 'OpenAI selected' : settings.model === 'ollama' ? 'Ollama selected' : 'Offline retrieval');
  }
  function summary() {
    $('setting-summary').textContent=browserEdition?[slideCountLabel(settings.count),String(settings.language).toUpperCase(),templateLabel(settings.template)].join(' · '):settings.count+' slides · '+String(settings.language).toUpperCase()+' · '+settings.mode;
    $('setting-summary').title=$('setting-summary').textContent;
    $('welcome-setup').hidden=!browserEdition;
    $('local-settings').hidden=browserEdition;
    const ready=!busy&&!!session.authenticated;
    $('welcome-setup').disabled=!ready;
    $('edition-note').textContent = editionText();
    const modelState=$('model-state');
    if(modelState&&browserEdition){
      modelState.hidden=false;
      const reason=live?.status.reason;
      const label=live?.active?'Live GPT connected':live?.offlineSelected?'Offline demo':reason==='checking'?'Checking GPT…':'Live GPT unavailable · Retry';
      modelState.querySelector('span:last-child').textContent=label;
      modelState.classList.toggle('connected',!!live?.active);
      modelState.disabled=busy||reason==='checking';
    }
    $('welcome-copy').textContent=live?.active?'Ask a question about the AMR slide library, turn the evidence into a PowerPoint, and refine the deck in this conversation.':'Build an editable PowerPoint from the AMR slide library. Review the outline, refine it in chat, and trace each slide to its source.';

  }
  for (const [name, color, title, subtitle, prompt] of suggestions) {
    const b = el('button', null, 'prompt-card');
    b.title = prompt;
    const mark = el('span',null,'card-icon '+color); mark.append(icon(name));
    b.append(mark,el('strong',title),el('small',subtitle));
    b.onclick = () => { $('message').value = prompt; $('message').focus(); };
    $('prompts').append(b);
  }
  function detailText(parent, name, value) {
    if (!value) return;
    const p = el('p'); p.append(el('strong',name + ' '),document.createTextNode(formatted(value)));
    parent.append(p);
  }
  const quantity=(n,word)=>n+' '+word+(n===1?'':'s');
  function sourcePageLinks(parent,refs,showDocument=true){
    const groups=new Map();
    for(const ref of refs){
      const key=window.SlideSources.documentKey(ref);
      if(!groups.has(key))groups.set(key,[]);
      groups.get(key).push(ref);
    }
    for(const originals of groups.values()){
      const first=originals[0],documentName=first.sourceTitle||first.source||first.sourceId||'Source presentation';
      const group=el('div',null,'original-page-links');
      if(showDocument)group.append(el('span',documentName,'original-document'));
      for(const ref of originals){
        const href=safeLink(ref.citationUrl||ref.originalDownloadUrl||ref.sourceUrl||ref.url);
        const page=el(href?'a':'span','p. '+ref.page);
        if(href){page.href=href;page.target='_blank';page.rel='noopener noreferrer';page.setAttribute('aria-label',documentName+' · original slide '+ref.page);}
        group.append(page);
      }
      parent.append(group);
    }
  }
  function additionalSources(parent, references) {
    if(!references.length)return;
    const more=el('details',null,'additional-sources');
    more.append(el('summary','Additional references'));
    sourcePageLinks(more,references);
    parent.append(more);
  }
  function versionSources(version){
    const {slides,primaryCounts,repeatedPrimaryPages}=window.SlideSources.describe(version.rows,version);
    if(!primaryCounts.uniqueOriginalPages)return null;
    const details=el('details',null,'version-sources');
    details.append(el('summary','Primary source pages · '+quantity(primaryCounts.uniqueOriginalPages,'original page')+' from '+quantity(primaryCounts.sourcePresentations,'presentation')));
    const first=slides.find(s=>s.primaryReference).primaryReference;
    if(primaryCounts.sourcePresentations===1)details.append(el('div',first.sourceTitle||first.source||first.sourceId,'original-document'));
    const list=el('div',null,'source-map');list.setAttribute('aria-label','Primary source by output slide');
    const additional=el('details',null,'additional-sources');
    additional.append(el('summary','Additional references'));
    for(const item of slides){
      if(!item.primaryReference)continue;
      const line=el('div',null,'source-map-row');
      line.append(el('strong','Slide '+item.slide));
      const refs=el('div');sourcePageLinks(refs,[item.primaryReference],primaryCounts.sourcePresentations>1);line.append(refs);
      list.append(line);
      if(item.supportingReferences.length){
        const extra=el('div',null,'source-map-row'),links=el('div');
        extra.append(el('strong','Slide '+item.slide),links);
        sourcePageLinks(links,item.supportingReferences);
        additional.append(extra);
      }
    }
    details.append(list);
    for(const {reference,slides:positions} of repeatedPrimaryPages){
      const document=primaryCounts.sourcePresentations>1?(reference.sourceTitle||reference.sourceId)+' · ':'';
      details.append(el('p',document+'Original p. '+reference.page+' is used on output slides '+positions.join(', ')+'.'));
    }
    if(slides.some(s=>s.supportingReferences.length))details.append(additional);
    return details;
  }
  function inspect(slides, tab = 'preview') {
    let index = 0;
    function render() {
      const body = el('div');
      const tabs = el('div',null,'detail-nav');
      for (const [key,label] of [['preview','Slide preview'],['sources','Source evidence'],['check','Draft checks']]) {
        const b = button(label,() => { tab=key; render(); }, key===tab?'active':''); tabs.append(b);
      }
      body.append(tabs);
      if (tab === 'preview') {
        const s = slides[index], slide = el('div',null,'preview-slide');
        slide.append(el('small','SLIDE '+(index+1)+' / '+slides.length), el('h3',s.title), el('p',formatted(s.body || s.evidence)));
        const pager = el('div',null,'prev-next');
        const prev = button('Previous', () => { index--; render(); }); prev.disabled = index === 0;
        const next = button('Next', () => { index++; render(); }); next.disabled = index === slides.length-1;
        pager.append(prev,el('small','Content preview'),next);
        body.append(slide,pager); detailText(body,'Speaker notes',s.notes);
        detailText(body,'Source', [s.source,s.page ? 'Original slide '+s.page : ''].filter(Boolean));
      } else if (tab === 'sources') {
        slides.forEach((s,i) => {
          const d = el('details',null,'list-detail'); d.open = i === 0;
          d.append(el('summary',(i+1)+'. '+s.title));
          if(window.SlideSources){
            const {primaryReference,supportingReferences}=window.SlideSources.rolesFor(s);
            if(primaryReference){d.append(el('strong','Primary source'));sourcePageLinks(d,[primaryReference]);}
            additionalSources(d,supportingReferences);
          }
          else {detailText(d,'Source',s.source);detailText(d,'Original slide',s.page);}
          detailText(d,'Issued',s.issued); detailText(d,s.adapted?'Adapted slide text':'Evidence',s.evidence); detailText(d,'Method',s.method);
          const href = safeLink(s.url);
          if (href) { const a = el('a','Open source ↗'); a.href=href; a.target='_blank'; a.rel='noopener noreferrer'; d.append(a); }
          const cited=safeLink(s.publisherUrl);
          if(s.archiveMember)detailText(d,'PowerPoint inside ZIP',s.archiveMember);
          if(cited&&cited!==href){const a=el('a','Publisher page ↗');a.className='record-link';a.href=cited;a.target='_blank';a.rel='noopener noreferrer';d.append(a);}
          body.append(d);
        });
      } else {
        body.append(el('p','These checks describe the outline currently on screen. Generating the PowerPoint also produces a downloadable QA report.'));
        for (const [label,test] of [['Slide title',s=>s.title],['Source attribution',s=>s.source],['Original slide number',s=>Number(s.page)>0],['Evidence excerpt',s=>formatted(s.evidence).trim()],['Speaker notes',s=>formatted(s.notes).trim()]]) {
          body.append(el('div',label+' · '+slides.filter(test).length+' / '+slides.length,'list-detail'));
        }
      }
      showDialog('PPT Builder','Review draft',body);
    }
    render();
  }
  function downloadLinks(version) {
    const links = el('div',null,'file-links');
    for (const [key,label] of [['pptx','PowerPoint'],['sources','Source report'],['qa','QA report']]) {
      const href = safeLink(version.files?.[key],true);
      if (!href) continue;
      const a=el('a',null,'inline-btn'+(key==='pptx'?' primary':''));
      a.href=href;
      if (browserEdition) a.download=key==='pptx'&&version.filename?version.filename:'PPT-Builder-'+version.id+'-'+key+(key==='pptx'?'.pptx':'.json');
      else a.setAttribute('download','');
      a.append(icon('download'),document.createTextNode(label));
      links.append(a);
    }
    return links;
  }
  async function nativePreviewVersion(version){
    let rows=version.rows||[];
    if(version.files.sources){
      const report=await sessionFetch(version.files.sources,{credentials:'same-origin'});
      if(!report.ok)throw Error('Source report unavailable.');
      rows=await report.json();
    }
    return {...version,template:version.template==='original'?'briefing':version.template,
      rows:rows.map(row=>({...row,source:row.source||row.deckTitle,page:row.page||row.original_page,
        sourceId:row.source_id,sourceSha256:row.source_sha256,citationUrl:row.url||row.sourcePage}))};
  }
  async function previewVersion(version){
    if(!version?.files?.pptx){info('Generate a PowerPoint to open its full preview.');return;}
    if(nativeTeams){
      const preview=version.id==='preview';
      await window.DeckReview.show(await nativePreviewVersion(version),preview?async(id,choice,file)=>{
        if(file){
          const upload=await sessionFetch('/api/template',{method:'POST',credentials:'same-origin',
            headers:{'Content-Type':'application/octet-stream'},body:file});
          if(!upload.ok)throw Error('This PowerPoint template could not be used.');
        }
        const next=await api('POST','/api/export',{template:choice.template==='briefing'?'original':choice.template});
        applyState(next);storeMessages();
        return nativePreviewVersion(next.versions.at(-1));
      }:null);
      return;
    }
    await window.DeckReview.show(version,async(id,choice,file)=>{
      if(file){await live.setTemplate(file);prepared=await window.preparedTemplate.save(file,{cover:false,closing:false});loadedPreparedId=prepared.id;}
      if(choice.template==='custom'){
        await readPrepared();if(!prepared)throw Error('Select a PowerPoint template to continue.');
        choice.preparedId=prepared.id;
      }
      const next=live&&!live.offlineSelected?await live.restyle(id,choice):await window.browserAPI('POST','/api/export',{version:id,settings:{...choice,templateCover:false,templateClosing:false}});
      transcript.push({role:'assistant',text:next.reply,versionId:next.versions.at(-1)?.id});applyState(next);storeMessages();return next.versions.at(-1);
    });
  }
  async function previewCurrent(){
    if(busy)return;
    if(nativeTeams&&current.preview_pptx_url){
      const rows=current.cover?[{kind:"cover",title:current.cover.title||current.topic},...current.slides]:current.slides;
      try{await previewVersion({id:'preview',template:current.settings?.template||settings.template,rows,slide_count:rows.length,
        filename:'Presentation-preview.pptx',files:{pptx:current.preview_pptx_url}});}
      catch(error){info(error.message);}
      return;
    }
    let v=current.versions?.at(-1);
    const matches=version=>version?.template===settings.template&&version.language===settings.language&&
      (settings.template!=='custom'||version.preparedId===settings.preparedId)&&
      window.SlideSources.sameDraft(version.rows,current.slides);
    if(!matches(v)){
      await requestTurn(true);v=current.versions?.at(-1);
      if(!matches(v))return;
    }
    await previewVersion(v);
  }
  function fileCard(v) {
    const row = el('div',null,'file-item'), box=el('div');
    const hasRows=window.SlideSources&&Array.isArray(v.rows)&&v.rows.length;
    const countText=hasRows?quantity(v.slide_count,'output slide'):slideCountLabel(v.slide_count);
    box.append(el('h3','Presentation · '+v.id),el('small',[countText,browserEdition?(v.template==='custom'?'Private template':templateLabel(v.template)):v.template,v.language?.toUpperCase()].filter(Boolean).join(' · ')));
    if((browserEdition||nativeTeams)&&v.files?.pptx)box.append(button('Preview this version',()=>previewVersion(v).catch(error=>info(error.message)),'inline-btn','slide'));
    box.append(downloadLinks(v));
    if(hasRows){const sources=versionSources(v);if(sources)box.append(sources);}
    row.append(avatar(),box);
    return row;
  }
  function renderFiles() {
    const panel = $('files-pane'), versions = current.versions || [];
    panel.replaceChildren(el('h1','Shared files'),el('p','Downloads generated in this session.'));
    if (!versions.length) panel.append(el('div','Your PowerPoint, source report and QA report will appear here after you generate a deck.','empty-files'));
    else versions.slice().reverse().forEach(v => panel.append(fileCard(v)));
    window.mountOriginalFinder?.(panel);
  }
  function renderRecents() {
    const rec = $('recents'); rec.replaceChildren();
    if (!current.topic) { rec.append(el('div','No drafts yet','recent-muted')); return; }
    const b=button(current.topic,() => {setView('chat'); $('scroll').scrollTop=$('scroll').scrollHeight;},'recent-item');
    b.title=current.topic; rec.append(b);
    if (current.versions?.length) rec.append(button('Generated files ('+current.versions.length+')',()=>setView('files'),'recent-item'));
  }
  function bubble(role, text, problem) {
    const row=el('article',null,'bubble-row '+(role==='user'?'user':'bot')+(problem?' problem':''));
    const body=el('div',null,'bubble-main');
    body.append(el('div',role==='user'?'You':'PPT Builder','bubble-meta'),el('div',text,'bubble'));
    if (role!=='user') row.append(avatar());
    row.append(body); return {row,body};
  }
  function showWorking(value) {
    busy=value;
    $('send').disabled=value;
    $('new-chat').disabled=value;
    if(browserEdition)$('model-state').disabled=value;
    document.querySelectorAll('[data-busy]').forEach(btn => {btn.disabled=value;});
    if (value) {
      const item=bubble('assistant','Working on your presentation…'); item.row.id='working';
      item.row.setAttribute('role','status'); $('thread').append(item.row); scrollBottom();
    } else $('working')?.remove();
  }
  function scrollBottom() { requestAnimationFrame(() => { $('scroll').scrollTop=$('scroll').scrollHeight; }); }
  function renderThread() {
    const thread=$('thread');thread.replaceChildren();$('welcome').hidden=!!(transcript.length||current.topic||openSetup);
    let lastBody;
    for (const turn of transcript) {
      const item=bubble(turn.role,turn.text,turn.problem);
      if(turn.role==='assistant'&&turn.modelUsed && turn.modelName){
        item.body.querySelector('.bubble-meta').textContent='PPT Builder · '+turn.modelName+(turn.workSummary?' · '+turn.workSummary:'');
      }
      const produced=turn.versionId&&current.versions?.find(v=>v.id===turn.versionId);
      if(produced)item.body.append(fileCard(produced));
      if(!produced?.rows?.length&&Array.isArray(turn.citations)&&turn.citations.length){
        const refs=el('div',null,'reply-citations');
        for(const c of turn.citations){
          const href=safeLink(c.citationUrl||c.originalDownloadUrl||c.sourceUrl);if(!href)continue;
          const a=el('a',String(c.sourceTitle||c.title||c.evidenceId||'Source')+(c.page?' · original slide '+c.page:'')+(c.archiveMember?' · '+c.archiveMember:''));
          a.href=href;a.rel='noopener noreferrer';a.target='_blank';refs.append(a);
        }
        if(refs.childElementCount)item.body.append(el('small','Cited original pages','original-document'),refs);
      }
      if(turn.sourceSuggestions?.length){
        const block=el('section',null,'source-locators');
        block.append(el('strong','Original pages to inspect'),el('p','These page matches have not been verified as support for this question.'));
        for(const c of turn.sourceSuggestions.slice(0,3)){
          const href=safeLink(c.citationUrl||c.downloadUrl);if(!href||!Number.isInteger(c.page)||c.page<1)continue;
          const a=el('a',c.sourceTitle+' · original slide '+c.page+(c.archiveMember?' · '+c.archiveMember:''));
          a.href=href;a.target='_blank';a.rel='noopener noreferrer';block.append(a);
        }
        if(block.querySelector('a'))item.body.append(block);
      }
      thread.append(item.row);
      if (turn.role !== 'user' && !turn.problem) lastBody=item.body;
    }
    if ((current.storyline?.length || current.slides?.length || current.versions?.length || current.warnings?.length) && !lastBody) {
      const item=bubble('assistant',current.reply || 'Your current draft'); thread.append(item.row); lastBody=item.body;
    }
    if (lastBody && current.storyline?.length) {
      const card=el('section',null,'result-card');
      card.append(el('h3','Planned source pages'));
      const list=el('ol',null,'slide-list');
      for(const page of current.storyline){
        const item=el('li'), details=el('details');
        details.append(el('summary',page.pageTitle+' · '+(page.outputPosition?'Editable slide '+page.outputPosition:'Source review')));
        const source=page.sourceTitle+' · original page '+page.page;
        const link=safeLink(page.sourceUrl);
        if(link){
          const anchor=el('a',source);anchor.href=link;anchor.target='_blank';anchor.rel='noopener noreferrer';
          details.append(anchor);
        }else details.append(el('p',source));
        detailText(details,'Why selected',page.selectionReason);
        detailText(details,'Whole-slide reuse',page.reuseStatus);
        if(page.technicalStatus) detailText(details,'Native copy',page.technicalStatus);
        if(page.rightsStatus) detailText(details,'Rights',page.rightsStatus);
        if(page.reviewStatus) detailText(details,'Review',page.reviewStatus);
        if(page.intendedUse) detailText(details,'Intended use',page.intendedUse);
        detailText(details,'Source ID',page.sourceId);
        detailText(details,'Edition (SHA-256)',page.sourceSha256);
        item.append(details);list.append(item);
      }
      card.append(list,el('small','Use “explain planned page 1” or “move planned page 2 to planned page 1” to review this plan.','hint'));
      lastBody.append(card);
    }
    if (lastBody && current.slides?.length && current.showDraft!==false) {
      const card=el('div',null,'result-card'), actions=el('div',null,'result-actions'), slides=current.slides;
      card.append(el('h3',current.storyline?.length?'Editable PowerPoint outline':'Presentation outline'),el('div',[slideCountLabel(slides.length+(current.cover?1:0)),browserEdition?templateLabel(settings.template):settings.mode,settings.audience].filter(Boolean).join(' · '),'stats-line'));
      const alternatives=slides.filter(s=>s.selection_type==='editable alternative');
      if(alternatives.length) card.append(el('p','Editable alternatives for planned pages awaiting review: '+alternatives.map(s=>'slide '+s.output_position+' · '+s.title).join(', ')));
      const ol=el('ol',null,'slide-list'); slides.slice(0,3).forEach(s=>ol.append(el('li',s.title))); card.append(ol);
      if(slides.length>3) card.append(el('small','+'+(slides.length-3)+' more in preview','hint'));
      const make=button('Generate PowerPoint',()=>requestTurn(true),'inline-btn primary','slide'); make.dataset.busy='true'; make.disabled=busy;
      if(nativeTeams&&current.preview_pptx_url){
        actions.append(button('Preview full PowerPoint',previewCurrent,'inline-btn primary','slide'),make);
      }else if(browserEdition){
        const full=button('Preview full PowerPoint',previewCurrent,'inline-btn primary','slide');full.dataset.busy='true';full.disabled=busy;
        actions.append(full,button('Review outline',()=>inspect(slides),'inline-btn'));
      }else actions.append(make,button('Preview',()=>inspect(slides),'inline-btn'));
      actions.append(button('Sources & checks',()=>inspect(slides,'sources'),'inline-btn'));
      card.append(actions); lastBody.append(card);
    }
    if (lastBody) {
      (current.warnings || []).forEach(w=>lastBody.append(el('p',formatted(w),'notes')));
      const latest=current.versions?.at(-1);
      if(latest&&current.showDraft!==false&&current.slides?.length&&!transcript.some(turn=>turn.versionId===latest.id))lastBody.append(fileCard(latest));
    }
    if(browserEdition&&transcript.length&&!openSetup){
      const replies=el('div',null,'thread-replies');
      const setup=button(current.slides?.length?'Edit presentation setup':'Set up a presentation',hostedSetup,'suggested-reply','slide');
      setup.disabled=busy;setup.dataset.busy='true';replies.append(setup);thread.append(replies);
    }
    renderFiles(); renderRecents(); summary();
  }
  function transcriptKey() { return session.sessionId ? 'ppt-builder.teams.messages.v5.'+session.sessionId : null; }
  function storeMessages() {
    const key=transcriptKey(); if(!key) return;
    try {sessionStorage.setItem(key,JSON.stringify(transcript.filter(x=>!x.problem).slice(-60)));} catch {}
  }
  function forgetMessages() {
    const key=transcriptKey();
    if(key) try {sessionStorage.removeItem(key);} catch {}
  }
  function applyState(next) {
    if(nativeTeams && typeof next.nativeAgent==='boolean'){
      session={...session,nativeAgent:next.nativeAgent,modelAvailable:next.nativeAgent,personalTrial:next.personalTrial};
    }
    current=next || {};
    settings={...defaults,...settings,...current.settings,...(!current.topic&&!current.awaitingTopic&&!current.pendingBrief?restoreSetup():{})};
    if(browserEdition){
      const savedId=settings.preparedId||restoreSetup().preparedId;
      const matched=settings.template==='custom'&&prepared&&savedId===prepared.id;
      if(settings.template==='custom'&&!matched)info('The previous file is unavailable. NSA template is selected.');
      settings.template=currentPreset(settings.template==='custom'&&!matched?'nsa':settings.template);
      settings.preparedId=matched?prepared.id:'';
      settings.templateCover=!!(matched&&prepared.cover);settings.templateClosing=!!(matched&&prepared.closing);
      settings.mode='hybrid';settings.min_year=null;
    }
    if(live?.active)settings.model='live';
    if (session.nativeAgent) settings.model='openai';
    else if (settings.model==='openai' && !session.modelAvailable) settings.model='offline';
    renderThread();
  }
  async function requestTurn(generate = false) {
    if (busy || requiredLogin || !session.authenticated || (browserEdition && live?.status.reason==='checking')) return;
    const field=$('message'), msg=field.value.trim();
    if (!generate && !msg) { field.focus(); return; }
    if (browserEdition&&!generate&&/^(?:set up (?:a |my )?presentation|presentation setup|edit presentation setup)[.!]?$/i.test(msg)){
      field.value='';hostedSetup();return;
    }
    if (!generate && msg.length>1600) { info('Keep your message under 1,600 characters.'); return; }
    if (openSetup) {
      const values=await openSetup.values();if(!values)return;
      settings=values;rememberSetup(values);dismissSetup();
    }
    setView('chat');
    if (generate) transcript.push({role:'user',text:'Generate PowerPoint'});
    else {transcript.push({role:'user',text:msg}); field.value='';}
    renderThread(); showWorking(true);
    try {
      const next=await api('POST',generate?'/api/export':'/api/chat', generate ? {template:settings.template,settings} : {message:msg,settings});
      const receipt=next.messages?.at(-1);
      transcript.push({role:'assistant',text:next.reply || (generate?'Presentation generated.':'Draft updated.'),citations:next.citations,sourceSuggestions:next.sourceSuggestions,
        versionId:receipt?.versionId,modelUsed:receipt?.modelUsed,modelName:receipt?.modelName,workSummary:receipt?.workSummary});
      applyState(next); storeMessages();
    } catch (e) {
      transcript.push({role:'assistant',text:e.message,problem:true});
      if (!generate && !field.value) field.value=msg;
      renderThread();
      if (!browserEdition && !session.anonymousSession && e.status === 401) { requiredLogin=true; loginDialog(); }
    } finally { showWorking(false); scrollBottom(); }
  }
  $('send').onclick=()=>requestTurn();
  $('message').addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();requestTurn();}});
  function selectField(label, choices, value, grid, wide=false) {
    const wrap=el('label',label,wide?'wide':'');
    const select=el('select');select.setAttribute('aria-label',label);
    choices.forEach(([key,text])=>{const option=el('option',text);option.value=key;select.append(option);});
    select.value=value;wrap.append(select);grid.append(wrap);return select;
  }
  function field(label,type,value,grid,wide=false) {
    const wrap=el('label',label,wide?'wide':''),input=el('input'); input.type=type;
    if(type!=='file') input.value=value==null?'':value;wrap.append(input);grid.append(wrap);return input;
  }
  function dismissSetup(){
    openSetup=null;$('setup-outlet').replaceChildren();$('setup-outlet').hidden=true;
  }
  function hostedSetup(){
    if(!browserEdition||busy||requiredLogin||!session.authenticated)return;
    setView('chat');
    if(openSetup){openSetup.focus();return;}
    const panel=el('article',null,'setup-turn');
    const card=el('form',null,'presentation-card');card.setAttribute('aria-labelledby','setup-title');
    const top=el('div',null,'presentation-card-head'),mark=el('span',null,'presentation-mark');mark.append(icon('slide'));
    const heading=el('h2',current.slides?.length?'Edit presentation setup':'Set up a presentation');heading.id='setup-title';
    top.append(mark,heading);card.append(top);
    const grid=el('div',null,'presentation-fields');
    const t=selectField('Template',templateChoices,currentPreset(settings.template),grid);
    const upload=field('PowerPoint template file','file','',grid,true);
    upload.accept='.pptx,.potx';
    let picked=null;
    const count=field('Slide count','number',settings.count??5,grid);count.min=1;count.max=20;count.step=1;count.required=true;
    const languages=live?.active?[...languageChoices,['other','Other language…']]:languageChoices.slice(0,5);
    const supported=languages.some(([id])=>id===settings.language);
    const l=selectField('Output language',languages,supported?settings.language:live?.active?'other':'en',grid);
    const audience=field('Audience (optional)','text',settings.audience||'',grid);audience.maxLength=160;audience.placeholder='e.g. Veterinary officers';
    const other=field('Language name or code','text',supported?'':settings.language||'',grid,true);
    other.placeholder='e.g. Japanese or ja';other.maxLength=60;
    const toggleLanguage=()=>{other.parentElement.hidden=l.value!=='other';other.required=l.value==='other';};
    l.onchange=()=>{other.setCustomValidity('');toggleLanguage();};other.oninput=()=>other.setCustomValidity('');toggleLanguage();
    async function values(){
      if(!card.reportValidity())return null;
      const language=l.value==='other'?languageCode(other.value):l.value;
      if(!language){
        other.setCustomValidity('Enter a language code such as ja, ko or pt-BR.');other.reportValidity();other.focus();return null;
      }
      if(t.value==='custom'&&upload.files[0]&&picked!==upload.files[0]){
        try{
          const file=upload.files[0];await live.setTemplate(file);
          prepared=await window.preparedTemplate.save(file,{cover:false,closing:false});loadedPreparedId=prepared.id;picked=file;
        }catch(e){problem.textContent=e.message;return null;}
      }
      if(t.value==='custom'&&!prepared){problem.textContent='Select a .pptx or .potx file.';upload.focus();return null;}
      const selected=t.value==='custom'?prepared:null;
      return {...defaults,count:Number(count.value),countExact:true,language,audience:audience.value.trim(),template:currentPreset(t.value),model:session.nativeAgent?'openai':live?.active?'live':'offline',
        preparedId:selected?.id||'',templateCover:!!selected?.cover,templateClosing:!!selected?.closing};
    }
    const stencil=el('p',null,'prepared-card-note');
    function templateInfo(){
      const own=t.value==='custom';upload.parentElement.hidden=!own;
      stencil.textContent=own?((upload.files[0]||prepared)?.name? 'Selected: '+(upload.files[0]||prepared).name+'. ':'')+
        'Your file stays in this browser tab. New slides use its master, layout, artwork and slide size.':
        'New slides use the '+(t.value==='briefing'?'briefing design':'NSA PowerPoint template')+'. You can change the design after previewing the full deck.';
    }
    t.onchange=templateInfo;upload.onchange=templateInfo;templateInfo();
    const problem=el('p',null,'error-msg');problem.setAttribute('role','alert');
    const actions=el('div',null,'presentation-actions');
    const submit=el('button',current.slides?.length?'Apply to outline':'Save setup','regular-btn primary');submit.type='submit';
    const cancel=button('Cancel',()=>{dismissSetup();renderThread();$('message').focus();});
    actions.append(submit,cancel);card.append(grid,stencil,problem,actions);
    card.onsubmit=async event=>{
      event.preventDefault();if(busy)return;
      const choice=await values();if(!choice)return;
      problem.textContent='';submit.disabled=cancel.disabled=true;
      const line=setupLine(choice);
      try {
        if(choice.template==='custom'||current.slides?.length)showWorking(true);
        if(choice.template==='custom'&&!current.slides?.length)await usePrepared(choice);
        if(current.slides?.length) {
          if(live&&!live.offlineSelected&&!live.active)await live.probe();
          if(live&&!live.offlineSelected&&!live.active)throw Error('Reconnect to live GPT before editing the current draft.');
          const next=live?.active?await live.applySetup(choice):await api('POST','/api/chat',{message:'',settings:choice});
          const receipt=next.messages?.at(-1);
          transcript.push({role:'user',text:'Updated presentation setup · '+line},{role:'assistant',text:next.reply||'Outline updated.',citations:next.citations,sourceSuggestions:next.sourceSuggestions,versionId:receipt?.versionId,modelUsed:receipt?.modelUsed,modelName:receipt?.modelName,workSummary:receipt?.workSummary});
          dismissSetup();applyState(next);rememberSetup(settings);
        } else {
          settings=choice;rememberSetup(choice);dismissSetup();
          transcript.push({role:'user',text:'Presentation setup · '+line},{role:'assistant',text:'Presentation setup saved. What topic should the deck cover?'});
          renderThread();
        }
        storeMessages();scrollBottom();$('message').focus();
      } catch(error){problem.textContent=error.message;}
      finally{if(busy)showWorking(false);submit.disabled=cancel.disabled=false;}
    };
    const sender=el('div','PPT Builder','bubble-meta'),wrap=el('div',null,'setup-card-wrap');
    wrap.append(sender,card);panel.append(avatar(),wrap);
    openSetup={values,focus:()=>{t.focus({preventScroll:true});scrollBottom();}};
    const outlet=$('setup-outlet');outlet.replaceChildren(panel);outlet.hidden=false;
    renderThread();openSetup.focus();
  }
  $('welcome-setup').onclick=hostedSetup;
  function deckSettings() {
    if(browserEdition){hostedSetup();return;}
    if(requiredLogin||busy) return;
    const form=el('form'),grid=el('div',null,'form-grid');
    const count=field('Number of slides','number',settings.count,grid);count.min=1;count.max=20;count.required=true;
    const langOptions=[...languageChoices];
    if(!langOptions.some(([code])=>code===settings.language)) langOptions.push([settings.language,settings.language]);
    const lang=selectField('Output language',langOptions,settings.language,grid);
    const audience=field('Audience','text',settings.audience,grid);audience.maxLength=160;audience.placeholder='e.g. Veterinary officers';
    const year=field('Earliest source year','number',settings.min_year,grid);year.min=1900;year.max=2099;year.placeholder='Any year';
    const modes=[['hybrid','Hybrid'],['compilation','Compilation']];
    if(!session.anonymousSession)modes.push(['reconstruction','Reconstruction']);
    const mode=selectField('Generation mode',modes,settings.mode,grid);
    const templates=nativeTeams?[['original','Source format'],['nsa','NSA template']]:[['original','Standard'],['field','Field briefing · Warm']];
    templates.push(['custom','Upload a template…']);
    const template=selectField('PowerPoint template',templates,settings.template,grid);
    const upload=field('Template file (.pptx)','file','',grid,true);
    upload.accept='.pptx,.potx,application/vnd.openxmlformats-officedocument.presentationml.presentation';
    upload.parentElement.hidden=template.value!=='custom';
    template.onchange=()=>{upload.parentElement.hidden=template.value!=='custom';};
    const models=[['offline','Offline · Slide retrieval']];
    if(!nativeTeams)models.push(['ollama','Ollama · Local model']);
    if(session.modelAvailable)models.push(['openai','OpenAI · Metered API']);
    const model=selectField('Model',models,settings.model,grid,true);
    const note=el('p','', 'form-note');
    const modeDescription=()=> {
      const descriptions={hybrid:'Combines source slides and reconstructed content when the source files support it.',compilation:'Prioritizes original slide content and visuals.',reconstruction:'Rebuilds editable slides from the retrieved evidence.'};
      note.textContent=descriptions[mode.value]+' '+(model.value==='openai'?'Selected requests use the host’s API budget.':model.value==='ollama'?'Requires Ollama running on the host.':'Offline output follows the languages available in the source material.');
    };
    modeDescription();model.onchange=modeDescription;mode.onchange=modeDescription;
    const formError=el('p',null,'error-msg');formError.setAttribute('role','alert');
    const footer=el('div',null,'form-foot');
    const submit=el('button',current.slides?.length?'Apply to outline':'Save settings','regular-btn primary');submit.type='submit';
    footer.append(button('Cancel',close),submit);form.append(grid,note,formError,footer);
    form.onsubmit=async e=>{
      e.preventDefault(); submit.disabled=true;formError.textContent='';
      try {
        if(template.value==='custom'&&upload){
          const file=upload.files[0];
          if (!file && !custom && settings.template!=='custom') throw Error('Choose a .pptx file for the custom template.');
          if(file){
            const response=await sessionFetch('/api/template',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/vnd.openxmlformats-officedocument.presentationml.presentation'},body:file});
            if(!response.ok){const d=await response.json().catch(()=>({}));throw Error(d.detail||'Template upload failed.');}
            custom=true;
          }
        }
        const choice={count:Number(count.value),language:lang.value,audience:audience.value.trim(),min_year:year.value?Number(year.value):null,mode:mode.value,template:template.value,model:model.value};
        if(current.topic) {
          const updated=await api('POST','/api/chat',{message:'',settings:choice});
          transcript.push({role:'user',text:'Updated deck settings · '+choice.count+' slides · '+choice.language.toUpperCase()+' · '+choice.mode});
          transcript.push({role:'assistant',text:updated.reply || 'Outline settings updated.'});
          applyState(updated);storeMessages();scrollBottom();
        } else { settings=choice;summary(); }
        close();info('Deck settings updated.');
      } catch(err){formError.textContent=err.message;} finally{submit.disabled=false;}
    };
    showDialog('PPT Builder','Deck settings',form);
  }
  document.querySelectorAll('[data-open-settings]').forEach(b=>{b.onclick=deckSettings;});
  function help() {
    const panel=el('div');
    panel.append(el('p',browserEdition?'Choose a starter or ask a question. Use “Set up a presentation” in the conversation to choose the template, slide count, language and audience.':'Choose a prompt and use Deck settings to set the language, slide count and audience.'));
    if(browserEdition){
      panel.append(el('p','Use the NSA template or select your own .pptx or .potx in the setup card. Original example slides stay out of the new deck. Each evidence slide includes its verified page and source link.'));
    }
    panel.append(el('p','Use Preview to read the outline and speaker notes. Sources & checks shows the source deck, original page and available evidence. Send a follow-up to refine the draft before generating.'));
    panel.append(el('p','Generate PowerPoint creates a version. Open Shared files to download the editable deck and its source and QA reports.'));
    panel.append(el('p',live?.active?'Live GPT uses the evidence library for AMR claims. To work without model calls, choose Offline demo from the connection indicator.':browserEdition?'This browser edition searches a curated public sample and keeps the current session in this tab. The local edition also supports host-configured models and the full prepared library.':'This session uses the corpus prepared on the host. Deck settings shows the available model options. Model-based output requires the corresponding service on the host.'));
    showDialog('Teams Mode','Using PPT Builder',panel);
  }
  $('help').onclick=help;
  function loginDialog() {
    const form=el('form'),grid=el('div',null,'form-grid'),error=el('p',null,'error-msg');
    error.setAttribute('role','alert');
    const leadership=!!session.leadershipGateway;
    const role=nativeTeams?{value:leadership?'leadership':'user'}:selectField('Your role',[['user','Participant'],['developer','Developer']], 'user',grid,true);
    const access=nativeTeams&&!leadership?selectField('Session type',[
      ['offline','Offline workspace'],['personal','Personal AI trial']
    ],'offline',grid,true):null;
    const pw=field('Access password','password','',grid,true);pw.required=true;pw.autocomplete='current-password';
    const footer=el('div',null,'form-foot'),submit=el('button','Sign in','regular-btn primary');submit.type='submit';
    const hint=el('p',leadership?'Use your leadership password to open a private presentation workspace with GPT-6.2 Sol.':'Enter the access password provided by the person running this demo.');
    if(access){
      access.onchange=()=>{
        hint.textContent=access.value==='personal'
          ? 'Use the personal trial password only when your offer is active. Signing in starts its 45-minute window for up to four reasoning turns.'
          : 'Use the participant password for offline search, preview and PowerPoint export. To use GPT-6.2 Sol, open your private owner access page on the prepared computer.';
      };
      access.onchange();
    }
    form.append(hint,grid,error,footer);footer.append(submit);
    form.onsubmit=async e=>{
      e.preventDefault();submit.disabled=true;
      try {
        const s=await api('POST','/api/login',{role:role.value,password:pw.value,...(access?{participantOnly:access.value==='offline',personalOnly:access.value==='personal'}:{})});
        const same=!!s.sessionId && s.sessionId===session.sessionId;
        if(!same){forgetMessages();transcript=[];settings={...defaults};custom=false;}
        session=s;requiredLogin=false;close();
        await loadHistory();showAccount();
      } catch(ex) {error.textContent=ex.message;} finally {submit.disabled=false;}
    };
    showDialog('Teams Mode',leadership?'Sign in to leadership review':'Sign in to this workspace',form);
  }
  function showAccount(){
    $('account').textContent=browserEdition||session.anonymousSession?'G':session.role==='developer'?'D':'U';
    $('account').title=session.anonymousSession?'Guest workspace':browserEdition?'Browser guest session':'Session: '+(session.role||'signed out');
  }
  $('account').onclick=()=>{
    if(requiredLogin){loginDialog();return;}
    const body=el('div');
    if(session.anonymousSession){
      body.append(el('p','This browser holds your presentation workspace. Use New chat to clear its messages, drafts and files.'));
      showDialog('Teams Mode','Guest workspace',body);return;
    }
    body.append(el('p',live?.active?'Live GPT is connected to this conversation. Your brief is saved in this tab.':browserEdition?'You are using the public sample in this browser tab.':'Signed in as '+(session.role==='developer'?'a developer.':'a participant.')));
    if(!browserEdition){
      const controls=el('div',null,'form-foot');
      if(!session.leadershipGateway)controls.append(button('Switch role',()=>{ loginDialog(); }));
      controls.append(button('Sign out',async()=>{
        try{const signedOut=await api('POST','/api/logout',{});forgetMessages();transcript=[];current={};settings={...defaults};session=signedOut;custom=false;renderThread();requiredLogin=true;loginDialog();}
        catch(e){info(e.message);}
      }));body.append(controls);
    }
    showDialog('Teams Mode','Session details',body);
  };
  function startOver() {
    if(busy||requiredLogin)return;
    const panel=el('div');panel.append(el('p','Starting a new brief clears this session’s messages, drafts and generated files. Download any files you want to keep first.'));
    const footer=el('div',null,'form-foot');
    const reset=button('Start new brief',async()=>{
      reset.disabled=true;try{
        const result=await api('POST','/api/reset',{});forgetMessages();clearSetup();dismissSetup();
        if(result.sessionId) session={...session,sessionId:result.sessionId};
        transcript=[];current={};settings={...defaults,model:session.nativeAgent?'openai':live?.active?'live':'offline'};custom=false;$('message').value='';close();setView('chat');renderThread();$('message').focus();
      }catch(e){info(e.message);}finally{reset.disabled=false;}
    },'regular-btn primary');
    footer.append(button('Cancel',close),reset);panel.append(footer);showDialog('Current session','Start a new brief?',panel);
  }
  $('new-chat').onclick=startOver;
  function searchWorkspace(){
    if(requiredLogin)return;
    const box=el('div'),input=el('input'),results=el('div',null,'search-items');
    input.type='search';input.placeholder='Search messages, slides and files';input.setAttribute('aria-label',input.placeholder);
    function update(){
      const q=input.value.trim().toLowerCase();results.replaceChildren();
      const options=[
        ['PPT Builder · Chat',()=>setView('chat')],
        ['Shared files',()=>setView('files')],
        ...transcript.map((m,i)=>[m.text,()=>{setView('chat');$('thread').children[i]?.scrollIntoView({block:'center'});}]),
        ...(current.slides||[]).map((s,i)=>['Slide '+(i+1)+' · '+s.title,()=>inspect([s])]),
        ...(current.versions||[]).map(v=>['PowerPoint · '+v.id,()=>setView('files')])
      ].filter(([label])=>String(label).toLowerCase().includes(q));
      for(const [label,action] of options.slice(0,30)){const b=button(String(label).slice(0,150),()=>{close();action();},'');results.append(b);}
      if(!options.length)results.append(el('p','No results in this workspace.'));
    }
    input.oninput=update;box.append(input,results);update();showDialog('Teams Mode','Search this workspace',box);input.focus();
  }
  $('open-search').onclick=searchWorkspace;
  document.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();searchWorkspace();}});
  async function loadHistory() {
    const snapshot=await api('GET','/api/history');
    if(Array.isArray(snapshot.messages) && snapshot.messages.length) {
      transcript=snapshot.messages.filter(m=>m?.role==='user'||m?.role==='assistant').map(m=>({role:m.role,text:formatted(m.text||m.content||m.message),citations:m.citations,sourceSuggestions:m.sourceSuggestions,versionId:m.versionId,modelUsed:m.modelUsed,modelName:m.modelName,workSummary:m.workSummary})).filter(m=>m.text);
    }
    if(!transcript.length && transcriptKey()) {
      try{const stored=JSON.parse(sessionStorage.getItem(transcriptKey()) || '[]');if(Array.isArray(stored))transcript=stored.filter(m=>['user','assistant'].includes(m.role)&&typeof m.text==='string');}catch{}
    }
    if(!transcript.length && snapshot.topic){transcript.push({role:'user',text:snapshot.topic});if(snapshot.reply)transcript.push({role:'assistant',text:snapshot.reply});}
    applyState(snapshot);if(transcript.length)scrollBottom();
  }
  async function switchHosted(mode){
    if(busy||!live)return;
    dismissSetup();const wanted=live.choose(mode);
    transcript=[];current={};settings={...defaults,model:wanted?'live':'offline'};
    session=await api('GET','/api/status');await loadHistory();close();summary();setView('chat');$('message').focus();
  }
  function connectionDialog(){
    if(!live||busy)return;
    const body=el('div'), actions=el('div',null,'result-actions');
    const status=live.status;
    body.append(el('p',status.available?'Live GPT can answer questions using the source library and revise a presentation across turns. Offline demo uses the checked source summaries.':status.message||'GPT is not connected. You can build and download a presentation with the offline sample.'));
    if(!live.offlineSelected||status.available)actions.append(button(live.offlineSelected?'Use live GPT':'Use offline demo',async()=>{try{await switchHosted(live.offlineSelected?'live':'offline');}catch(e){info(e.message);}},'regular-btn primary'));
    actions.append(button('Check connection',async e=>{
      e.currentTarget.disabled=true;const before=live.active;
      await live.probe();
      if(live.active!==before&&!live.offlineSelected)await switchHosted('live');
      summary();connectionDialog();
    }));
    body.append(actions);showDialog('Teams Mode','Model connection',body);
  }
  if($('model-state'))$('model-state').onclick=connectionDialog;
  async function init(){
    renderThread();
    try{
      if(live){$('send').disabled=true;await Promise.all([live.probe(),readPrepared()]);}
      session=await api('GET','/api/status');
      if(session.anonymousSession && !session.authenticated)await openAnonymousSession();
      requiredLogin=!!session.requiresLogin && !session.authenticated;
      showAccount();if(requiredLogin){loginDialog();return;}
      await loadHistory();
    }catch(e){
      const body=el('div');body.append(el('p',e.message),button('Retry',()=>{close();init();},'regular-btn primary'));
      showDialog('Teams Mode','Workspace unavailable',body);
    }finally{$('send').disabled=false;}
  }
  async function refreshPrepared(){
    if(!browserEdition)return;
    await readPrepared();

    if(settings.template==='custom'&&(!prepared||settings.preparedId!==prepared.id)){
      settings.template=currentPreset('nsa');settings.preparedId='';settings.templateCover=settings.templateClosing=false;
      rememberSetup(settings);info('The previous file is unavailable. NSA template is selected.');
    }
    summary();
  }
  window.addEventListener('prepared-template-change',refreshPrepared);
  window.addEventListener('pageshow',event=>{if(event.persisted)refreshPrepared();});
  init();
})();
