(() => {
  'use strict';
  const node=(tag,cls,txt)=>{const el=document.createElement(tag);if(cls)el.className=cls;if(txt!==undefined)el.textContent=txt;return el;};
  const btn=(label,fn,cls='')=>{const el=node('button',cls,label);el.type='button';el.onclick=fn;return el;};
  const templates={briefing:'Briefing',nsa:'NSA template',custom:'Uploaded template'};
  async function loadRenderedImage(image,url,page,current,notify){
    for(let attempt=0;attempt<2;attempt++){
      image.src=url+(attempt?(url.includes('?')?'&':'?')+'retry=1':'');
      try{
        await image.decode();
        if(attempt&&current())notify('Opening PowerPoint…');
        return;
      }
      catch{
        if(!current())return;
        // Same-origin Resource Timing exposes the HTTP status without a second
        // download. Older browsers may report zero or omit it.
        const status=performance.getEntriesByName(image.src,'resource').at(-1)?.responseStatus||0;
        const retryable=!status||(status>=200&&status<300)||[408,502,503,504].includes(status);
        if(!attempt&&retryable){
          notify('Waiting to retry the preview for slide '+page+'…');
          await new Promise(resolve=>setTimeout(resolve,3000));
          if(!current())return;
          continue;
        }
        if(status>=400)throw Error('Slide '+page+' preview is unavailable (HTTP '+status+').');
        if(status>=200&&status<300)throw Error('The image returned for slide '+page+' could not be decoded.');
        throw Error('The preview image for slide '+page+' could not be loaded.');
      }
    }
  }
  async function show(first,restyle){
    const dia=node('dialog','deck-review'),shell=node('div','review-shell');
    dia.setAttribute('aria-label','Full PowerPoint preview');
    document.body.append(dia);dia.append(shell);
    const header=node('header','review-head'),identity=node('div'),small=node('div','review-meta'),title=node('h2','','Full PowerPoint preview');
    identity.append(small,title);
    const close=btn('×',()=>dia.close(),'review-close');close.setAttribute('aria-label','Close full preview');
    header.append(identity,close);
    const workspace=node('div','review-workspace'),toc=node('nav','review-toc'),pages=node('section','review-pages');
    toc.setAttribute('aria-label','All slides');pages.tabIndex=0;pages.setAttribute('aria-label','Selected PowerPoint slide');
    workspace.append(toc,pages);
    const controls=node('div','review-controls'),source=btn('View source',sourceToggle),choose=btn('Change template',design,'review-primary'),download=node('a','review-download','Download PPTX');
    const versions=node('select','review-versions');versions.setAttribute('aria-label','Preview version');
    versions.onchange=()=>load(list.find(v=>v.id===versions.value));
    controls.append(versions,source,choose,download);
    const drawer=node('section','review-drawer');drawer.hidden=true;
    const status=node('p','review-status');status.setAttribute('role','status');status.hidden=true;
    shell.append(header,workspace,drawer,status,controls);dia.showModal();close.focus();
    let active=first,reader=null,current=0,papers=[],tokens=0,applying=false;
    const list=[first],draftHandles=new Map();let navs=[],loadImages=[],selection=0;
    const notify=message=>{status.textContent=message;status.hidden=!message;};
    const hideDrawer=()=>{drawer.hidden=true;drawer.replaceChildren();};
    dia.addEventListener('close',()=>{tokens++;reader?.close();dia.remove();},{once:true});
    async function goto(i){
      if(!papers[i])return;
      const selected=++selection,token=tokens;
      const changed=current!==i;
      if(papers[current])papers[current].hidden=true;
      papers[i].hidden=false;
      current=i;
      navs.forEach((b,k)=>{b.classList.toggle('review-current',i===k);if(i===k)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');});
      navs[i].scrollIntoView({block:'nearest',inline:'nearest'});
      const row=rowAt(i),{primaryReference}=window.SlideSources.rolesFor(row);
      const preserved=row?.template_decision?.status==='source-preserved';
      source.disabled=!primaryReference&&!preserved;
      source.textContent=primaryReference?'Source · slide '+primaryReference.page:preserved?'Slide details':'View source';
      if(changed&&!drawer.hidden&&drawer.dataset.mode==='source')showSources();
      delete dia.dataset.readyVersion;delete dia.dataset.readyPage;
      try{
        if(loadImages[i]){
          notify('Opening PowerPoint…');
          await loadImages[i]();
        }
        if(token!==tokens||selected!==selection)return;
        notify(window.NATIVE_TEAMS&&!window.NATIVE_RENDERED_PAGES?'Simplified preview. Open the PowerPoint to review complex graphics.':'');
        dia.dataset.readyVersion=active.id;dia.dataset.readyPage=String(i+1);
      }catch(err){
        if(token!==tokens||selected!==selection)return;
        notify(err.message||'PowerPoint preview is unavailable.');
        status.append(' ',btn('Retry preview',()=>goto(i)));
      }
    }
    function rowAt(i){
      const addedCover=active.rows?.length!==active.slide_count&&active.template==='custom'&&active.templateCover;
      return active.rows?.[i-Number(!!addedCover)];
    }
    dia.onkeydown=event=>{
      if(drawer.contains(event.target)||['SELECT','INPUT','A'].includes(event.target.tagName))return;
      if(['ArrowRight','ArrowLeft','PageDown','PageUp'].includes(event.key)){
        event.preventDefault();goto(Math.max(0,Math.min(papers.length-1,current+(['ArrowRight','PageDown'].includes(event.key)?1:-1))));
        if(toc.contains(event.target))navs[current]?.focus({preventScroll:true});
      }
    };
    async function load(v){
      const token=++tokens;
      delete dia.dataset.readyVersion;delete dia.dataset.readyPage;
      hideDrawer();notify('Opening PowerPoint…');choose.disabled=true;source.disabled=true;
      reader?.close();reader=null;active=v;toc.replaceChildren();pages.replaceChildren();papers=[];navs=[];loadImages=[];
      versions.replaceChildren(...list.map(item=>{const op=node('option','','Version '+item.id.replace(/^v/,'')+' · '+(templates[item.template]||item.template));op.value=item.id;return op;}));versions.value=v.id;
      small.textContent=(templates[v.template]||v.template)+'  /  '+v.slide_count+' slides';
      download.download=v.filename||'AMR-'+v.template+'-'+v.id+'.pptx';
      const preparingDraft=v.id==='preview'&&(window.NATIVE_TEAMS||window.NATIVE_RENDERED_PAGES);
      if(preparingDraft)download.removeAttribute('href');
      else download.href=v.files.pptx;
      try{
        let count=v.slide_count,renderVersion=v.id;
        if(preparingDraft){
          if(!draftHandles.has(v)){
            const prepared=await fetch(v.files.pptx,{method:'HEAD',credentials:'same-origin'});
            if(!prepared.ok)throw Error('The PowerPoint preview could not be prepared.');
            const location=prepared.headers?.get('content-location')||'';
            const match=/^\/api\/files\/(draft-[a-f0-9]{64})\/brief\.pptx$/.exec(location);
            if(match)draftHandles.set(v,{url:location,id:match[1]});
          }
          if(token!==tokens)return;
          const handle=draftHandles.get(v);
          download.href=handle?.url||v.files.pptx;
          if(handle)renderVersion=handle.id;
        }
        if(!window.NATIVE_RENDERED_PAGES||!Number.isInteger(count)||count<=0){
          const next=await window.DeckReader.open(download.href);
          if(token!==tokens){next.close();return;}
          reader=next;count=next.count;
        }
        if(token!==tokens)return;
        small.textContent=(templates[v.template]||v.template)+'  /  '+count+' slides';
        // A draft's URL survives revisions. Chromium can reuse a decoded image
        // from the document even when the response had Cache-Control: no-store.
        const draftQuery=renderVersion==='preview'&&window.NATIVE_RENDERED_PAGES?'?view='+crypto.randomUUID():'';
        for(let i=0;i<count;i++){
          const canvas=node('div','review-canvas');
          let paper,title,sourceLink;
          if(window.NATIVE_RENDERED_PAGES){
            paper=document.createElement('img');paper.className='native-preview-page';
            paper.alt='Rendered PowerPoint slide '+(i+1);
            paper.hidden=true;
            const url='/api/rendered/'+encodeURIComponent(renderVersion)+'/'+(i+1)+'.png'+draftQuery;
            async function decodePage(){
              await loadRenderedImage(paper,url,i+1,()=>token===tokens,message=>{if(token===tokens&&current===i)notify(message);});
              canvas.style.setProperty('--review-aspect',String(paper.naturalWidth/paper.naturalHeight));
              paper.hidden=false;
            }
            let pending;
            loadImages[i]=()=>{
              if(!pending)pending=decodePage().catch(err=>{pending=null;throw err;});
              return pending;
            };
            title=rowAt(i)?.title||rowAt(i)?.deckTitle||(i===0?'Presentation':'Slide '+(i+1));
          }else{
            ({paper,title,sourceLink}=await reader.render(i));
            const bounds=paper.viewBox.baseVal;
            canvas.style.setProperty('--review-aspect',String(bounds.width/bounds.height));
          }
          if(token!==tokens)return;
          const container=node('article','review-page');
          container.hidden=i!==current;
          canvas.append(paper);
          container.setAttribute('aria-label','Slide '+(i+1)+' of '+count);container.append(canvas);
          if(sourceLink)container.dataset.source=sourceLink;
          const label=node('div','review-pagenum','Slide '+(i+1)+' of '+count);
          container.append(label);pages.append(container);papers.push(container);
          if (window.NATIVE_WORKSTATION_RENDERER && rowAt(i)?.kind === 'cover' && /\p{Script=Arabic}/u.test(title)) {
            const note=node('div','review-rtl-caption');
            note.append(node('small','','This workstation preview can reverse Arabic words. The title below follows the PowerPoint reading order.'));
            const actualTitle=node('p','',title);
            actualTitle.dir='rtl';
            actualTitle.lang='ar';
            note.append(actualTitle);
            container.append(note);
          }
          const jump=btn('',()=>goto(i),'review-jump');jump.append(node('span','review-num',String(i+1).padStart(2,'0')),node('span','',title));
          jump.setAttribute('aria-label','Slide '+(i+1)+': '+title);navs.push(jump);toc.append(jump);
        }
        choose.disabled=!restyle;await goto(Math.min(current,count-1));
      }catch(err){
        if(token!==tokens)return;
        notify(err.message||'PowerPoint preview is unavailable.');
        status.append(' ',btn('Retry preview',()=>load(v)));
      }
    }
    function sourceToggle(){
      if(!drawer.hidden&&drawer.dataset.mode==='source'){hideDrawer();return;}
      showSources();
    }
    function sourceEntry(parent,ref){
      const title=node('p','', (ref.sourceTitle||ref.source||'Presentation')+' · original slide '+ref.page);
      const bar=node('div','review-source-actions');
      for(const [name,href] of [['Source record',ref.citationUrl],['Open original PowerPoint',ref.sourceUrl||ref.url]]){
        if(!/^https?:\/\//i.test(href||''))continue;
        const a=node('a','',name);a.href=href;a.target='_blank';a.rel='noopener noreferrer';bar.append(a);
      }
      parent.append(title,bar);
    }
    async function addEvidenceCard(marker,version,position,row){
      try{
        const response=await fetch('/api/preview/cards/'+encodeURIComponent(version)+'/'+position,
          {credentials:'same-origin',cache:'no-store'});
        if(!response.ok||response.status===204)return;
        const card=await response.json(),loc=card.locator;
        if(!marker.isConnected||loc?.sourceId!==row.source_id||loc.sha256!==row.source_sha256||
           loc.originalSlide!==(row.original_page??row.page))return;
        const section=node('section','review-evidence-card');
        section.append(node('h4','','Checked source evidence'));
        for(const field of card.checkedFields){
          const quote=node('blockquote','',field.excerpt);
          section.append(quote,node('small','',field.kind+' · '+field.objectId));
        }
        const cues=card.readingCues;
        if(cues){
          const more=node('details','additional-sources');
          more.append(node('summary','','AI reading cues (unreviewed)'),node('p','','Model · '+cues.model));
          const list=node('dl','review-reading-cues');
          for(const [key,label] of [['visualKinds','Visual elements'],['layout','Layout'],['readability','Readability'],
            ['relationship','Text and visuals'],['sequenceUse','Slide sequence'],['fieldSupport','Excerpt visibility'],
            ['caveats','Cautions']]){
            if(!cues[key])continue;
            const values=Array.isArray(cues[key])?cues[key]:[cues[key]];
            const item=node('div');
            item.append(node('dt','',label),node('dd','',values.map(v=>v.replaceAll('-',' ')).join(', ')));
            list.append(item);
          }
          more.append(list);
          section.append(more);
        }
        marker.replaceWith(section);
      }catch{
        // The edition, notes and source links remain available if this optional read fails.
      }
    }
    function showSources(){
      hideDrawer();
      const row=rowAt(current),{primaryReference,supportingReferences}=window.SlideSources.rolesFor(row);
      const decision=row?.template_decision;
      if(!primaryReference&&decision?.status!=='source-preserved')return;
      drawer.hidden=false;drawer.dataset.mode='source';
      drawer.append(node('h3','',(primaryReference?'Primary source for output slide ':'Output slide ')+(current+1)));
      if(decision?.status==='source-preserved'){
        drawer.append(node('h4','','Original layout retained'),node('p','',decision.reason));
      }
      if(primaryReference)sourceEntry(drawer,primaryReference);
      if(row?.source_id){
        drawer.append(node('p','','Source edition · '+row.source_sha256));
        if(window.NATIVE_TEAMS){
          const marker=document.createComment('Pinned evidence card');
          drawer.append(marker);
          void addEvidenceCard(marker,active.id,current+1,row);
        }
        for(const claim of row.claims||[]){
          const entry=node('details','additional-sources');
          entry.append(node('summary','',claim.text));
          for(const ref of claim.references||[])entry.append(node('p','',ref.object_id+' · '+ref.field+' · '+ref.excerpt));
          drawer.append(entry);
        }
      }
      if(supportingReferences.length){
        const more=node('details','additional-sources');
        more.append(node('summary','','Additional references'));
        for(const ref of supportingReferences)sourceEntry(more,ref);
        drawer.append(more);
      }
      if(row.evidenceFields?.length)drawer.append(node('p','','Evidence used · '+row.evidenceFields.join(', ')));
      drawer.append(btn('Back to preview',hideDrawer));
    }
    function design(){
      if(!drawer.hidden&&drawer.dataset.mode==='design'){hideDrawer();return;}
      hideDrawer();drawer.hidden=false;drawer.dataset.mode='design';
      const heading=node('h3','','Change template'),form=node('form','review-form');
      const temp=node('select'),file=node('input');file.type='file';file.accept='.pptx,.potx';let chosen=null;
      const label=(txt,input)=>{const w=node('label','',txt);w.append(input);return w;};
      function option(el,id,text){const op=node('option','',text);op.value=id;el.append(op);}
      option(temp,'briefing','Briefing');option(temp,'nsa','NSA template');option(temp,'custom','Upload my PowerPoint');
      temp.value=active.template;
      const own=label('PowerPoint template',file);own.hidden=temp.value!=='custom';
      const problem=node('span','review-form-error');problem.setAttribute('role','alert');
      temp.onchange=()=>{own.hidden=temp.value!=='custom';problem.textContent='';};
      file.onchange=()=>{chosen=file.files[0]||null;};
      const apply=node('button','review-primary','Apply & preview');apply.type='submit';
      const cancel=btn('Back',hideDrawer);
      form.append(label('Template',temp),own,apply,cancel,problem);drawer.append(heading,form);temp.focus();
      form.onsubmit=async e=>{
        e.preventDefault();if(applying)return;
        if(temp.value==='custom'&&!chosen&&active.template!=='custom'){problem.textContent='Choose a .pptx or .potx file.';file.focus();return;}
        if(temp.value===active.template&&!chosen){hideDrawer();return;}
        const choice={template:temp.value,layout:temp.value==='briefing'?'split':'stacked'};
        applying=true;apply.disabled=cancel.disabled=versions.disabled=choose.disabled=true;apply.textContent='Applying…';problem.textContent='';
        try{
          const next=await restyle(active.id,choice,chosen);
          if(!dia.open)return;
          // Older native hosts expose one mutable draft URL. Once restyled,
          // only saved exports on those hosts still address their original bytes.
          if(first.id==='preview'&&window.NATIVE_TEAMS&&!draftHandles.has(first)&&list.includes(first)){
            list.splice(list.indexOf(first),1);
          }
          if(!list.some(version=>version.id===next.id))list.push(next);
          await load(next);
        }catch(err){problem.textContent=err.message||'Could not apply this design.';apply.textContent='Apply & preview';apply.disabled=cancel.disabled=false;}
        finally{applying=false;versions.disabled=choose.disabled=false;}
      };
    }
    await load(first);
  }
  window.DeckReview={show};
})();
