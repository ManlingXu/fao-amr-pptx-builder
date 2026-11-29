(() => {
  const panel=document.getElementById('question-panel');
  if(!panel)return;
  const q=document.getElementById('source-question'), lang=document.getElementById('question-language');
  const form=document.getElementById('question-form'), results=document.getElementById('question-results');
  const status=document.getElementById('question-status'), picker=document.getElementById('picker');
  const cards=new Map(JSON.parse(document.getElementById('public-evidence').textContent).map(c=>[c.id,c]));
  const checks=new Map(Array.from(picker.querySelectorAll('input[type=checkbox]'),b=>[b.value,b]));
  const prompts={en:'How did radio outreach reach farmers in Zambia?',zh:'赞比亚如何通过广播开展宣传？',fr:'Comment la Zambie utilise-t-elle la radio pour sensibiliser les éleveurs ?',es:'¿Cómo se utiliza la radio en Zambia para llegar a los ganaderos?',ar:'كيف استُخدمت الإذاعة لتوعية المزارعين في زامبيا؟'};
  const mk=(tag,text)=>{const n=document.createElement(tag);if(text)n.textContent=text;return n;};
  let request=null;
  function locale(input){
    if(lang.value!=='auto')return lang.value;
    if(/[\u4e00-\u9fff]/u.test(input))return 'zh';
    if(/[\u0600-\u06ff]/u.test(input))return 'ar';
    if(/[¿¡ñ]/iu.test(input)||/\b(cómo|cuáles|qu[ée]|para los|ganaderos|de las|veterinarios)\b/iu.test(input))return 'es';
    if(/\b(comment|quels?|quelles?|france|les|dans|chez|pour|zambie|volailles|agriculteurs|vétérinaires)\b/iu.test(input)||/[çœèêà]/iu.test(input))return 'fr';
    const browser=(navigator.language||'en').toLowerCase().split('-')[0];return input.trim()?'en':prompts[browser]?browser:'en';
  }
  const sync=()=>{
    for(const button of results.querySelectorAll('button[data-id]')){
      const check=checks.get(button.dataset.id);button.disabled=check.checked||check.disabled;
      button.textContent=check.checked?'Added to deck':check.disabled?'Slide limit reached':'Add slide';
    }
  };
  function record(card,language){
    const row=mk('article');row.className='question-match';
    const tr=language==='zh'?{title:card.titleZh,summary:card.summaryZh}:card.translations?.[language];
    const local=tr?.title&&tr?.summary?tr:card;
    const content=mk('div');content.lang=local===card?'en':language;content.dir='auto';
    content.append(mk('h3',local.title),mk('p',local.summary));row.append(content);
    const footer=mk('div');footer.className='question-citation';
    const reference=mk('a',card.sourceTitle+' · original slide '+card.page);reference.href=card.recordUrl;reference.target='_blank';reference.rel='noopener';
    const add=mk('button','Add slide');add.type='button';add.className='soft-link';add.dataset.id=card.id;
    add.onclick=()=>{const checkbox=checks.get(card.id);if(checkbox&&!checkbox.checked&&!checkbox.disabled)checkbox.click();sync();};
    footer.append(reference,add);row.append(footer);return row;
  }
  form.onsubmit=async event=>{
    event.preventDefault();const text=q.value.trim();if(!text){q.focus();return;}
    if(request)request.abort();const current=new AbortController();request=current;
    status.textContent='Searching checked summaries…';results.replaceChildren();
    try{
      const language=locale(text),params=new URLSearchParams({q:text,locale:language,limit:'4'});
      const response=await fetch('/api/v1/assess?'+params,{signal:current.signal});
      if(!response.ok)throw Error();
      const assessment=await response.json();if(current.signal.aborted)return;
      const qualified=assessment.status==='candidate_evidence'&&assessment.mayUseCheckedNotes;
      const candidates=(qualified?assessment.qualifiedEvidence:assessment.candidates)||[];
      const matched=candidates.map(r=>cards.get(r.evidenceId)).filter(Boolean);
      status.textContent=qualified&&matched.length
        ?'Checked summaries match the topics and scope recognized in your question. Review the original slide before making a claim.'
        :assessment.status==='needs_original_review'?'The question’s scope could not be confirmed from the checked notes. Add a country, reporting period, species or a more specific measure.'
        :'The checked notes do not cover all requested details. Try broadening the question or review the original sources.';
      if(!qualified&&assessment.screenWarnings?.length)results.append(mk('p',assessment.screenWarnings[0]));
      if(matched.length){const heading=mk('h3',qualified?'Matching evidence':'Related summaries · background only');heading.className='question-heading';results.append(heading);matched.forEach(card=>results.append(record(card,language)));sync();}
    }catch(err){if(!current.signal.aborted)status.textContent='Source search is unavailable. Retry or select a checked summary below.';}
    finally{if(request===current)request=null;}
  };
  document.getElementById('sample-question').onclick=()=>{q.value=prompts[locale(q.value)];form.requestSubmit();};
  picker.addEventListener('change',sync);
  document.getElementById('selected-evidence').addEventListener('click',sync);
  panel.hidden=false;
})();
