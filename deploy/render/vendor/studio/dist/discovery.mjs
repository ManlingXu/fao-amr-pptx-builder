// Browser and Worker code. The caller supplies the verified, static discovery.json.
const fold = value => String(value || '').normalize('NFKD').replace(/\p{Mark}/gu,'')
  .toLowerCase().replace(/[’‘]/g,"'").replace(/\s+/g,' ').trim();
const word = ch => !!ch && /[\p{Letter}\p{Number}_]/u.test(ch);
function mentions(text, term) {
  if (!term) return false;
  const unspaced = /[\u2e80-\u9fff\u0600-\u06ff]/u.test(term);
  let pos=text.indexOf(term);
  while(pos!==-1) {
    if(unspaced || (!word(text[pos-1])&&!word(text[pos+term.length]))) return true;
    pos=text.indexOf(term,pos+1);
  }
  return false;
}
const countryNames = {
  ethiopia:['ethiopia','ethiopian','éthiopie','etiopía','etiopia','埃塞俄比亚','إثيوبيا'],
  uganda:['uganda','ugandan','ouganda','乌干达','أوغندا'],
  india:['india','indian','inde','印度','الهند'],
  vietnam:['vietnam','viet nam','vietnamese','viêt nam','越南','فيتنام'],
  zambia:['zambia','zambian','zambie','赞比亚','زامبيا'],
  italy:['italy','italian','italy','italie','italia','意大利','إيطاليا'],
  uk:['uk','united kingdom','britain','british','royaume-uni','reino unido','英国','المملكة المتحدة'],
  kenya:['kenya','kenyan','肯尼亚','كينيا'],
  france:['france','francia','法国','فرنسا'],
  germany:['germany','german','deutschland','allemagne','alemania','德国','ألمانيا'],
  ghana:['ghana','ghanaian','加纳','غانا'],
  sweden:['sweden','swedish','suède','suecia','瑞典','السويد'],
  denmark:['denmark','danish','danemark','dinamarca','丹麦','الدنمارك'],
  china:['china','chinese','chine','中国','الصين'],
};
export function createDiscovery(data) {
  if(data?.schemaVersion!==1 || !Array.isArray(data.pages) || !Array.isArray(data.sources)) throw Error('Unsupported discovery data');
  const topics=data.topics.map(t=>({label:t.label,aliases:[...new Set([t.label,...t.aliases].map(fold))]}));
  const countries=Object.fromEntries(Object.entries(countryNames).map(([k,v])=>[k,[...new Set(v.map(fold))]]));
  const sources=data.sources.map(s=>{
    const scope=fold([s.country,s.title].join(' '));
    return {...s,scope,countries:new Set(Object.keys(countries).filter(k=>countries[k].some(t=>mentions(scope,t))))};
  });
  const sourceKeys=new Set(sources.map(s=>s.id));
  function search(value, {sourceId='',limit=5,offset=0}={}) {
    if(sourceId && !sourceKeys.has(sourceId))return [];
    const query=fold(value).slice(0,600);
    const wanted=topics.flatMap((t,i)=>t.aliases.some(a=>mentions(query,a))?[i]:[]);
    const places=Object.keys(countries).filter(k=>countries[k].some(a=>mentions(query,a)));
    const titleMatches=new Set();
    if(query && !wanted.length && !places.length){
      sources.forEach((s,i)=>{if(query===s.id || (query.length>=3&&s.scope.includes(query)))titleMatches.add(i);});
      if(!titleMatches.size)return [];
    }
    if(!sourceId&&!query)return [];
    const scored=[];
    for(const [index,page,hit,eid] of data.pages) {
      const s=sources[index];
      if((sourceId && s.id!==sourceId) || (titleMatches.size&&!titleMatches.has(index)) ||
          (places.length && !places.some(k=>s.countries.has(k))))continue;
      const match=wanted.filter(i=>hit.includes(i));
      if(wanted.length && match.length!==wanted.length)continue;
      const score=match.length*4 + (eid?2:0);
      scored.push({score,index,page,match,eid});
    }
    scored.sort((a,b)=>b.score-a.score||a.index-b.index||a.page-b.page);
    const start=Math.max(0,Math.trunc(Number(offset))||0);
    const maximum=Math.max(1,Math.min(50,Math.trunc(Number(limit))||5));
    return scored.slice(start,start+maximum).map(({index,page,match,eid})=>{
      const s=sources[index];
      return {sourceId:s.id,page,sourceTitle:s.title,sourceUrl:s.url,downloadUrl:s.downloadUrl,downloadKind:s.downloadKind,
        archiveMember:s.archiveMember,citationPath:'/sources/'+encodeURIComponent(s.id)+'/#slide-'+page,
        matchedTopics:match.map(i=>topics[i].label),coverage:'original_page_locator',evidenceId:eid||null};
    });
  }
  return {search};
}
