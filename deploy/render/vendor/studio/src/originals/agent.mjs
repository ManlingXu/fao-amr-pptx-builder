import {model} from './model.mjs';
import {planSchema,authorSchema,verifySchema,plannerPrompt,authorPrompt,verifyPrompt} from './prompts.mjs';
import {draftSigner,priorRows,richRow,citeAll,validateItem,IDs,clean} from './draft.mjs';
import {chooseVisual,readVisual,visualSchema,visualPrompt,pairedReading} from './visual.mjs';
import {readBrief} from '../evidence/brief-request.mjs';

const range=n=>Array.from({length:n},(_,i)=>[i+1]);
const slim=s=>({title:s.title,body:s.summary,notes:s.notes,sourceKeys:s.sourceKeys});
const keysOf=rows=>IDs(rows.flatMap(r=>r.sourceKeys));
const rowsFor=(keys,lib)=>keys.map(id=>lib.pages.get(id)).filter(Boolean);
const namedOrigin=(row,lib)=>({id:'S'+(row.s+1),title:lib.sources[row.s].title});
function safeGroups(plan,n){
  const groups=plan.groups;
  if(!Array.isArray(groups)||!groups.length||groups.some(g=>!Array.isArray(g)||!g.length))return null;
  const flat=groups.flat();
  if(flat.some(i=>!Number.isInteger(i)||i<1||i>n)||new Set(flat).size!==flat.length)return null;
  if(plan.edit==='remove')return groups.every(g=>g.length===1)&&flat.length<n?groups:null;
  if(flat.length!==n)return null;
  return plan.edit==='merge'?groups.some(g=>g.length>1)&&groups:groups.every(g=>g.length===1)&&groups;
}
function suggest(lib,rows){
  const bySource=new Map();
  for(const p of rows){
    if(bySource.has(p.s))continue;
    const s=lib.sources[p.s],ref=lib.reference(p.key);
    bySource.set(p.s,{coverage:'original_page_locator',sourceId:s.id,title:s.title,sourceTitle:s.title,publisher:s.publisher,issued:s.issued,
      slideCount:s.slideCount,downloadUrl:s.downloadUrl,citationUrl:ref.citationUrl,page:p.p,publisherUrl:s.url});
    if(bySource.size===3)break;
  }
  return [...bySource.values()];
}
function filename(topic){return (clean(topic,75).replace(/[^\p{L}\p{N} -]/gu,'').trim()||'AMR briefing')+'.pptx';}
export async function originalTurn({body,env,fetcher,visitor}){
  const lib=await env.PPT_ORIGINALS();
  const signer=await draftSigner(env,visitor);
  const prior=await priorRows(body.slides||[],lib,signer);
  const message=clean(body.message,1600), settings=body.settings||{}, history=body.history||[];
  const state={intent:'chat',reply:'',topic:clean(body.topic,300),language:clean(body.language||settings.language,65)||'en',
    theme:body.theme||'slate',slides:[],citations:[],sourceSuggestions:[],warnings:[],modelUsed:false,modelCalls:0,usage:{inputTokens:0,outputTokens:0}};
  const t=(en,zh)=>/^zh|chinese|中文/i.test(state.language)?zh:en;
  const ask=(name,schema,instructions,payload,tokens,image)=>model(fetcher,env,name,schema,instructions,payload,tokens,(name,usage)=>{
    state.modelUsed=true;state.modelName=name;state.modelCalls++;state.usage.inputTokens+=usage.input_tokens||0;state.usage.outputTokens+=usage.output_tokens||0;
  },image);
  if(!prior){state.reply=t('This draft could not be verified for this session. Open the last saved version or start a new brief.','这份稿件无法在当前会话中核对。请打开上一版，或重新创建简报。');return state;}
  const previous=clean(body.brief||body.topic,1600);
  function deliver(rows,intent,download){
    state.intent=intent;state.slides=rows;state.citations=citeAll(rows);
    if(download)state.download={kind:'client',fileName:filename(state.topic),slideCount:rows.length};
    state.reply=t('Your '+rows.length+'-slide '+(download?'PowerPoint':'draft')+' is ready. Open the full preview to review the slides and their sources.',
      rows.length+' 页'+(download?' PPT':'初稿')+'已完成。打开完整预览即可逐页查看内容和出处。');
    return state;
  }
  if(body.action==='export'&&prior.length){state.workSummary='Reused the verified draft';return deliver(prior,'export',true);}
  const named=lib.matchSources(message,14);
  const lastBrief=clean(previous||[...history].reverse().find(x=>x.role==='user')?.content,1000);
  const hints=new Map([...named,...(lastBrief?lib.matchSources(lastBrief,4):[])].map(h=>[h.id,h]));
  for(const p of rowsFor(keysOf(prior),lib)){const h=namedOrigin(p,lib);if(!hints.has(h.id))hints.set(h.id,h);}
  const plan=await ask('original_page_work',planSchema,plannerPrompt,{request:message,action:body.action,settings,
    previousBrief:lastBrief,history,sourceHints:[...hints.values()],currentDraft:prior.map((s,i)=>({position:i+1,title:s.title,sourceKeys:s.sourceKeys}))},1450);
  state.language=clean(plan.language,55)||state.language;
  const format=readBrief(message);
  if(format.count!==null && format.deck && !['answer','find'].includes(plan.intent) && (format.count<1||format.count>20)){
    state.reply=t('Choose between 1 and 20 slides for this deck.','请为这份 PPT 选择 1 至 20 页。');return state;
  }
  if(!prior.length&&!previous&&format.resizeOnly){
    state.awaitingTopic=true;state.requestedCount=format.count;state.reply=t('What topic or source should the '+format.count+' slides cover?','这 '+format.count+' 页要讲哪个主题，或使用哪份资料？');return state;
  }
  let intent=plan.intent;
  if(body.action==='generate'&&message&&['answer','find','outline','clarify'].includes(intent))intent='create';
  if(prior.length&&format.resizeOnly){intent='edit';plan.edit=format.count>=prior.length?'expand':'rewrite';}
  if(intent==='help'||intent==='clarify'){state.reply=clean(plan.message,600)||t('Which topic or presentation should I work on?','你想用哪个主题或哪份 PPT？');return state;}
  if(intent==='export'&&prior.length)return deliver(prior,'export',true);
  if(intent==='export')intent='create';
  if(intent==='edit'&&!prior.length){if(previous||plan.subject)intent='create';else{state.reply=t('Which presentation should I edit?','要修改哪一份 PPT？');return state;}}
  const edit=intent==='edit';
  const count=Math.min(20,Math.max(1,(format.count!==null?format.count:Number.isInteger(plan.count)&&plan.count>0?plan.count:null)||
    ((edit||intent==='create'||intent==='outline')?format.count:null)||settings.count||body.count||(edit?prior.length:5)));
  const research=clean((edit&&plan.edit==='expand'?previous+' ':'')+(plan.subject||message||previous),1600);
  const query=[research,...(plan.queries||[]).map(q=>q.terms),message].join(' ');
  let candidates,slots=[],unchanged=[],jobs=[],requested=count;
  const usable=rows=>settings.min_year?rows.filter(p=>Number(String(lib.sources[p.s].issued||'').slice(0,4))>=settings.min_year):rows;
  if(edit){
    state.intent='revise';state.topic=body.topic||research;
    if(plan.edit==='expand'&&count<=prior.length&&format.resizeOnly)return deliver(prior,'revise',true);
    if(['merge','remove','reorder'].includes(plan.edit)){
      slots=safeGroups(plan,prior.length);
      if(!slots){state.reply=t('Please specify which current slide numbers to change. Your draft is still available.','请指出要改动的当前页码。原稿已保留。');return state;}
    }else slots=range(prior.length);
    if(format.resizeOnly&&count<prior.length){
      const proposed=safeGroups({...plan,edit:'remove'},prior.length);
      if(proposed?.length===count)slots=proposed;else slots=range(count);
      plan.edit='remove';
    }
    if(['remove','reorder'].includes(plan.edit)){
      state.brief=previous;state.workSummary='Edited current draft · Kept original sources';
      return deliver(slots.map(([i])=>prior[i-1]),'revise',true);
    }
    const locked=rowsFor(keysOf(prior),lib);
    if(plan.edit==='expand'){
      unchanged=prior.slice();requested=Math.max(0,count-prior.length);
      const searchRows=usable(lib.search(research,plan,Math.max(26,count*3)));
      candidates=searchRows.filter(p=>!locked.some(old=>old.key===p.key));
      jobs=range(requested).map(()=>null);
    }else{
      candidates=locked;
      jobs=slots.map((ids,i)=>({position:i,ids,allowed:keysOf(ids.map(n=>prior[n-1]))})).filter(j=>plan.edit==='merge'?j.ids.length>1:!plan.targets?.length||j.ids.some(n=>plan.targets.includes(n)));
      requested=jobs.length;
    }
  }else{
    candidates=usable(lib.search(research,plan,intent==='answer'?19:Math.min(52,Math.max(24,count*3))));
  }
  if(intent==='find'){
    state.intent='answer';state.sourceSuggestions=suggest(lib,candidates);
    state.citations=candidates.filter((p,i,a)=>a.findIndex(q=>q.s===p.s)===i).slice(0,3).map(p=>lib.reference(p.key));
    state.reply=state.sourceSuggestions.length?t('These original presentations match your search. Open a source or ask me to build a briefing from it.','找到了相关的原始 PPT。可以打开原稿，也可以让我用它们制作简报。'):t('I could not locate a matching original presentation.','资料库里没有找到匹配的原稿。');return state;
  }
  const context=lib.context(candidates,query,intent==='answer'?2000:1350);
  if(intent==='answer'){
    const target=chooseVisual(context,lib,plan);
    if(target){
      const picture=await readVisual(target,fetcher);
      if(picture){
        const input={request:message,source:target.source.title,page:target.p.p};
        const reading=await ask('read_original_figure',visualSchema,visualPrompt,input,500,picture);
        if(reading.legible){
          const second=await ask('crosscheck_original_figure',visualSchema,visualPrompt,input,500,picture);
          const observation=pairedReading(reading,second);
          if(observation)context.find(c=>c.id===target.p.key).material.push({key:'vision.0',field:'original figure',text:observation});
        }
      }
    }
  }
  const allowed=new Map(context.map(c=>[c.id,c]));
  const canAuthor=context.some(c=>c.material.some(f=>!['slide title','search label'].includes(f.field)));
  const deck=intent!=='answer',target=edit?requested:count;
  function insufficient(reason,found){
    state.reply=clean(reason,650)||t('I could not verify the requested detail in the original pages I found.','检索到的原页不足以核实所问的细节。');
    if(deck){state.availableCount=found;state.requestedCount=edit?(plan.edit==='expand'?count:slots.length):count;
      state.reply+=t(' I can support '+found+' of '+state.requestedCount+' requested slides. The current draft is still available.',
        '目前能支持要求的 '+state.requestedCount+' 页中的 '+found+' 页，原稿已保留。');state.brief=edit?(previous||research):research;}
    state.sourceSuggestions=suggest(lib,candidates);return state;
  }
  if(!canAuthor)return insufficient('',edit?unchanged.length:0);
  const editJobs=jobs.filter(Boolean).map(j=>({currentPositions:j.ids,current:j.ids.map(n=>slim(prior[n-1])),allowedSourceIds:j.allowed}));
  const authored=await ask('write_from_originals',authorSchema,authorPrompt,{request:message,subject:research,intent,
    edit:edit?plan.edit:'none',requestedItems:deck?target:0,outputLanguage:state.language,audience:settings.audience||'',
    slots:editJobs,existingOutline:unchanged.map(s=>s.title),originalPages:context},
    deck?Math.min(12500,1350+target*475):2300);
  const items=(authored.items||[]).slice(0,deck?target:5);
  const verified=[];
  for(const [i,row] of items.entries()){
    const slot=editJobs[i], v=validateItem(row,allowed,slot?.allowedSourceIds);
    if(!v)continue;
    if(edit && plan.edit==='titles' && slot){v.summary=slot.current[0].body;v.notes=slot.current[0].notes;}
    verified.push({...v,index:i});
  }
  const supported=verified.length?await ask('check_original_evidence',verifySchema,verifyPrompt,{
    request:message,edit:edit?plan.edit:'none',language:state.language,items:verified.map((v,i)=>({index:i+1,title:v.title,body:v.summary,notes:v.notes,
      previouslyVerifiedText:edit&&plan.edit==='titles',evidence:v.proofs.map(p=>({id:p.id,source:allowed.get(p.id).document,field:p.field,passage:p.segment})),
      ...(edit?{lockedDraft:editJobs[v.index]?.current}:{} )}))},800):{accepted:[],reason:''};
  const passed=new Set(supported.accepted);
  const accepted=[];
  for(const [i,v] of verified.entries()){
    if(!passed.has(i+1))continue;
    const slot=editJobs[v.index],sources=slot?slot.allowedSourceIds:IDs(v.proofs.map(p=>p.id));
    const evidenceFields=IDs([...(slot&&plan.edit==='titles'?prior[slot.currentPositions[0]-1].evidenceFields||[]:[]),...v.proofs.map(p=>p.field)]);
    const row=richRow(lib,{evidenceId:sources[0],title:v.title,summary:v.summary,notes:v.notes,sourceKeys:sources,evidenceFields});
    row.proof=await signer.sign(row);accepted.push({index:v.index,row});
  }
  const result=accepted.map(v=>v.row);
  state.workSummary=edit?'Edited current draft · Kept original sources':'Searched the original PPTs · Checked source passages';
  if(!deck){
    state.intent='answer';if(!result.length)return insufficient(authored.gap||supported.reason,0);
    state.citations=citeAll(result);state.reply=result.map(r=>r.summary).join('\n\n')+
      (authored.gap?'\n\n'+clean(authored.gap,650):'');return state;
  }
  if(result.length!==target)return insufficient(authored.gap||supported.reason,unchanged.length+result.length);
  let finalRows=result;
  if(edit && plan.edit==='expand')finalRows=unchanged.concat(result);
  else if(edit){const updated=new Map(accepted.map(a=>[jobs[a.index].position,a.row]));finalRows=slots.map((ids,i)=>updated.get(i)||prior[ids[0]-1]);}
  state.topic=edit?(body.topic||authored.topic):(clean(authored.topic,250)||research);
  state.brief=edit?(previous||research):research;state.requestedCount=finalRows.length;
  return deliver(finalRows,edit?'revise':intent==='outline'?'outline':'generate',intent!=='outline');
}
