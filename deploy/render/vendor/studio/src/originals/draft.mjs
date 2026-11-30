import {normalize} from './library.mjs';

const encoder=new TextEncoder();
export const IDs=value=>[...new Set((Array.isArray(value)?value:[]).filter(x=>typeof x==='string'))];
export const clean=(v,max)=>typeof v==='string'?v.trim().slice(0,max):'';
const hex=bytes=>Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,'0')).join('');

export async function draftSigner(env,visitor='') {
  const material=env.LIVE_STATE_SECRET||env.PPT_STUDIO_STATE_SECRET||env.OPENAI_API_KEY;
  const signingKey=await crypto.subtle.importKey('raw',encoder.encode(material),{name:'HMAC',hash:'SHA-256'},false,['sign','verify']);
  const sigData=(s)=>{
    const values=['original-draft/1',visitor,s.evidenceId,s.sourceKeys,s.title,s.summary,s.notes,s.evidenceFields||[]];
    if(s.comparison)values.push([s.comparison.measure,s.comparison.unit,s.comparison.points.map(p=>[p.label,p.value])]);
    return encoder.encode(JSON.stringify(values));
  };
  return {
    sign:async row=>hex(await crypto.subtle.sign('HMAC',signingKey,sigData(row))),
    valid:async row=>/^[\da-f]{64}$/.test(row.proof||'')&&crypto.subtle.verify('HMAC',signingKey,Uint8Array.from(row.proof.match(/../g),h=>parseInt(h,16)),sigData(row))
  };
}
export function richRow(lib,item){
  const refs=item.sourceKeys.map(id=>lib.reference(id));
  if(!refs.length||refs.some(r=>!r))return null;
  return {...refs[0],...item,sourceId:refs[0].sourceId,page:refs[0].page,references:refs,
    sourceTitle:refs[0].sourceTitle,adapted:true};
}
export async function priorRows(supplied,lib,signer){
  const result=[];
  for(const row of supplied){
    if(row.proof && await signer.valid(row)){
      const recovered=richRow(lib,row);
      if(!recovered||row.evidenceId!==row.sourceKeys?.[0])return null;
      result.push(recovered);continue;
    }
    // Older drafts held canonical page identifiers rather than signed authored text.
    const key=lib.legacyKey(row.evidenceId), ref=key&&lib.reference(key);
    if(!ref||row.proof||ref.sourceId!==row.sourceId||ref.page!==row.page)return null;
    const p=lib.pages.get(key);const summary=p.fields.reviewed?.[0]||p.fields.text?.[0];
    if(!summary)return null;
    const v=richRow(lib,{evidenceId:key,sourceKeys:[key],title:p.title||ref.sourceTitle,summary,notes:summary,evidenceFields:['reviewed source note']});
    v.proof=await signer.sign(v);result.push(v);
  }
  return result;
}
export function validateItem(row,context,lock){
  const proofs=[];
  for(const r of row.refs||[]){
    const page=context.get(r.id);
    if(!page||(lock&&!lock.includes(r.id)))return null;
    const quote=clean(r.quote,240);
    const eligible=page.material.filter(f=>f.field!=='search label');
    let field=eligible.find(f=>f.key===r.field);
    if(!field&&quote)field=eligible.find(f=>normalize(f.text).includes(normalize(quote)));
    if(!field)continue;
    // The verifier gets the original field itself. The author's suggested quotation
    // cannot introduce a word or a number into the evidence used for checking.
    proofs.push({id:r.id,key:field.key,field:field.field,segment:field.text});
  }
  if(!proofs.some(p=>p.field!=='slide title') || !clean(row.body,900))return null;
  return {title:clean(row.title,150),summary:clean(row.body,900),notes:clean(row.notes,1000),proofs};
}
export function citeAll(slides){
  return [...new Map(slides.flatMap(s=>s.references||[s]).map(r=>[r.evidenceId,r])).values()];
}
