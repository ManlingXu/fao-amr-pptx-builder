// Keep numerical graphics optional. Every bar must match a number in a cited original field.
export function verifiedComparison(proposal,item,context){
  if(!proposal||!Array.isArray(proposal.points)||proposal.points.length<2||proposal.points.length>4)return null;
  const measure=proposal.measure?.trim(),unit=proposal.unit?.trim();
  if(!measure||measure.length>90||!unit||unit.length>24)return null;
  const points=[],evidence=[],labels=new Set();
  const cited=new Set(item.proofs.map(p=>p.id));
  for(const point of proposal.points){
    const label=point.label?.trim(),value=point.value;
    if(!label||label.length>65||labels.has(label.toLowerCase())||!Number.isFinite(value)||value<0||value>1e12||unit==='%'&&value>100)return null;
    if(!cited.has(point.id))return null;
    const field=context.get(point.id)?.material.find(f=>f.key===point.field);
    if(!field||!['slide text','table','native chart','speaker notes','reviewed source note','reviewed figure','original figure'].includes(field.field))return null;
    const numbers=field.text.match(/[-+−]?\d+(?:[.,]\d+)?(?:[eE][+-]?\d+)?(?:\s*%)?/gu)||[];
    const matches=numbers.some(token=>{
      if((unit==='%')!==token.trim().endsWith('%'))return false;
      return Number(token.trim().replace(/%$/,'').trim().replace('−','-').replace(',','.'))===value;
    });
    if(!matches)return null;
    labels.add(label.toLowerCase());points.push({label,value});
    evidence.push({id:point.id,field:field.field,text:field.text});
  }
  if(!points.some(p=>p.value>0))return null;
  return {visual:{measure,unit,points},evidence};
}
