(() => {
  const picker=document.getElementById('picker');
  if (!picker) return;
  const controls=document.getElementById('deck-controls'), count=document.getElementById('selection-count');
  const selectedList=document.getElementById('selected-evidence'), result=document.getElementById('export-result');
  const theme=document.getElementById('deck-theme'), locale=document.getElementById('deck-locale');
  const create=document.getElementById('create-deck');
  const checks=Array.from(picker.querySelectorAll('input[type=checkbox]'));
  const byId=new Map(checks.map(check=>[check.value,check]));
  const cards=new Map(JSON.parse(document.querySelector('#public-evidence').textContent).map(card=>[card.id,card]));
  const fields=document.querySelector('#translation-fields'), reviewed=document.querySelector('#translations-reviewed'), language=document.querySelector('#target-locale');
  const file=document.querySelector('#custom-template'),cover=document.querySelector('#include-cover'),closing=document.querySelector('#include-closing');
  const privateTitle=document.querySelector('#custom-title'),closingText=document.querySelector('#closing-title');
  const translated=new Map();
  let order=[], controller=null, blobUrl=null, editorPromise=null;
  function actualLocale(){
    if(locale.value!=='custom')return locale.value;
    const label=language.value.trim();
    const names={french:'fr',spanish:'es',arabic:'ar',russian:'ru',portuguese:'pt',italian:'it',swahili:'sw',german:'de',japanese:'ja',korean:'ko',hindi:'hi',english:'en',chinese:'zh',中文:'zh',法语:'fr',西班牙语:'es',阿拉伯语:'ar',俄语:'ru',葡萄牙语:'pt',意大利语:'it'};
    const code=names[label.toLowerCase()]||label;
    try{
      if(!code||code.length>35||code.includes(' '))throw Error();
      return Intl.getCanonicalLocales(code)[0];
    }catch{throw Error('Enter a supported language name or a valid BCP 47 code such as fr-CA.');}
  }
  function revoke(){if(blobUrl){URL.revokeObjectURL(blobUrl);blobUrl=null;}}
  function dirty(){if(controller)controller.abort();controller=null;revoke();result.replaceChildren();create.disabled=!order.length;}
  function localEditor(){
    if(editorPromise)return editorPromise;
    const load=src=>new Promise((resolve,reject)=>{const s=document.createElement('script');s.src=src;s.onload=resolve;s.onerror=()=>reject(Error('The local PowerPoint editor failed to load.'));document.head.append(s);});
    editorPromise=load('/assets/jszip.min.js').then(()=>load('/assets/template-export.js')).catch(e=>{editorPromise=null;throw e;});
    return editorPromise;
  }
  function captureTranslations(){
    for(const row of fields.querySelectorAll('[data-translation-id]'))translated.set(row.dataset.translationId,{title:row.querySelector('input').value,body:row.querySelector('textarea').value});
  }
  function renderTranslations(){
    captureTranslations();fields.replaceChildren();document.querySelector('#translation-panel').hidden=locale.value!=='custom';
    if(locale.value!=='custom')return;
    for(const [i,id] of order.entries()){
      const card=cards.get(id), wrapper=make('fieldset'), previous=translated.get(id);
      wrapper.dataset.translationId=id;wrapper.append(make('legend','Slide '+(i+1)+' · '+card.title));
      const details=make('details'),summary=make('summary','Original evidence');details.append(summary,make('p',card.summary));wrapper.append(details);
      const ttl=make('label','Translated title'),inp=make('input');inp.maxLength=140;inp.value=previous?.title||'';ttl.append(inp);wrapper.append(ttl);
      const body=make('label','Translated summary'),area=make('textarea');area.rows=4;area.maxLength=600;area.value=previous?.body||'';body.append(area);wrapper.append(body);
      for(const editor of [inp,area])editor.oninput=()=>{reviewed.checked=false;dirty();};
      fields.append(wrapper);
    }
  }
  picker.hidden=controls.hidden=false;
  const make=(tag,text)=>{const node=document.createElement(tag);if(text)node.textContent=text;return node;};
  function update(){
    dirty();renderTranslations();
    selectedList.replaceChildren();result.replaceChildren();
    order.forEach((id,i)=>{
      const title=byId.get(id).closest('label').querySelector('strong').textContent;
      const li=make('li',title), actions=make('span');actions.className='pick-actions';
      for(const [label,delta] of [['Up',-1],['Down',1],['Remove',0]]){
        const btn=make('button',label);btn.type='button';btn.setAttribute('aria-label',label+' '+title);
        btn.disabled=(delta===-1&&i===0)||(delta===1&&i===order.length-1);
        btn.onclick=()=>{
          if(delta){[order[i],order[i+delta]]=[order[i+delta],order[i]];}
          else{order.splice(i,1);byId.get(id).checked=false;}
          update();
          const next=selectedList.children[Math.min(Math.max(0,i+delta),order.length-1)];
          (next?.querySelector('button:not(:disabled)')||byId.get(id)).focus();
        };
        actions.append(btn);
      }
      li.append(actions);selectedList.append(li);
    });
    count.textContent=order.length+' of 20 slides selected';create.disabled=order.length===0;
    for(const check of checks)check.disabled=order.length>=20&&!check.checked;
  }
  checks.forEach(check=>{check.onchange=()=>{
    if(check.checked){if(!order.includes(check.value)&&order.length<20)order.push(check.value);}
    else order=order.filter(id=>id!==check.value);
    update();
  };});
  const search=document.getElementById('pick-search');search.oninput=()=>{
    const query=search.value.trim().toLowerCase();
    checks.forEach(check=>{const label=check.closest('label');label.hidden=query&&!label.textContent.toLowerCase().includes(query);});
  };
  theme.onchange=update;locale.onchange=()=>{reviewed.checked=false;update();};
  language.oninput=()=>{reviewed.checked=false;dirty();};reviewed.onchange=dirty;
  privateTitle.oninput=closingText.oninput=dirty;cover.onchange=closing.onchange=dirty;
  function templateChanged(){
    const yes=file.files.length>0;document.querySelector('#clear-template').hidden=!yes;
    document.querySelector('#template-options').hidden=!yes;theme.disabled=yes;dirty();
  }
  file.onchange=templateChanged;
  document.querySelector('#clear-template').onclick=()=>{file.value='';templateChanged();};
  window.addEventListener('pagehide',revoke);
  create.onclick=async()=>{
    if(!order.length)return;
    const req=new AbortController();controller=req;create.disabled=true;result.textContent='Preparing your deck…';
    let ready=false;
    try{
      const outputLocale=actualLocale();
      const userTranslation=locale.value==='custom';
      captureTranslations();
      const translations=userTranslation?order.map(id=>({evidenceId:id,...translated.get(id)})):[];
      if(userTranslation&&translations.some(t=>!t.title?.trim()||!t.body?.trim()))throw Error('Enter a translated title and summary for every selected slide.');
      if(file.files.length || userTranslation){
        let blob;
        const input=file.files[0];const n=order.length+(input&&cover.checked?1:0)+(input&&closing.checked?1:0);
        if(input){
          await localEditor();
          const effectiveLocale=outputLocale==='source'?'en':outputLocale;
          const slides=order.map((id,i)=>{const c=cards.get(id),tr=userTranslation?translations[i]:null;
            const alternate=effectiveLocale==='zh'?{title:c.titleZh,summary:c.summaryZh}:c.translations?.[effectiveLocale];
            if(!tr&&effectiveLocale!=='en'&&(!alternate?.title||!alternate?.summary))throw Error('A translation for this slide is unavailable. Select a different language or supply a translation.');
            return {...c,original:c.summary,title:tr?tr.title:alternate?.title||c.title,summary:tr?tr.body:alternate?.summary||c.summary};
          });
          blob=await window.buildLocalTemplate(input,slides,{title:privateTitle.value.trim(),closingTitle:closingText.value.trim(),cover:cover.checked,closing:closing.checked,locale:effectiveLocale,translated:userTranslation,reviewed:reviewed.checked});
        }else{
          const reply=await fetch('/api/v1/deck.pptx',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pageIds:order,theme:theme.value,locale:outputLocale,translationOrigin:"user",reviewed:reviewed.checked,translations}),signal:req.signal});
          if(!reply.ok){const error=await reply.json().catch(()=>({}));throw Error(error.error||'The translation export failed.');}
          blob=await reply.blob();
        }
        if(req.signal.aborted)return;
        revoke();blobUrl=URL.createObjectURL(blob);
        const a=make('a','Download '+n+'-slide PowerPoint');a.href=blobUrl;a.download='AMR-briefing.pptx';a.className='primary-link';
        result.replaceChildren(a);result.append(make('p',userTranslation?(reviewed.checked?'Reviewed translation · ':'User-supplied translation · ')+outputLocale:outputLocale==='en'||outputLocale==='source'?'English source summaries':'Curated translation · '+outputLocale));
        ready=true;a.focus();return;
      }
      const response=await fetch('/api/v1/decks/build',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pageIds:order,theme:theme.value,locale:outputLocale}),signal:req.signal});
      if(!response.ok)throw Error('The deck could not be prepared. Please retry.');
      const deck=await response.json();
      const url=new URL(deck.downloadUrl,location.origin);
      if(url.origin!==location.origin||url.pathname!=='/api/v1/deck.pptx')throw Error('No valid deck download was returned.');
      const link=make('a','Download '+deck.slideCount+'-slide PowerPoint');link.href=url;link.className='primary-link';link.setAttribute('download','');
      result.replaceChildren(link);const warnings=Array.isArray(deck.warnings)?deck.warnings:[];
      if(deck.outputLanguage)result.append(make('p','Output language · '+deck.outputLanguage));
      warnings.forEach(x=>result.append(make('p',String(x))));
      ready=true;link.focus();
    }catch(err){if(!req.signal.aborted)result.textContent=err.message;}
    finally{if(controller===req){controller=null;create.disabled=ready||!order.length;}}
  };
  const supplied=new URLSearchParams(location.search).get('ids');
  if(supplied){for(const id of supplied.split(',')){const box=byId.get(id);if(box&&!order.includes(id)&&order.length<20){order.push(id);box.checked=true;}}}
  update();
})();
