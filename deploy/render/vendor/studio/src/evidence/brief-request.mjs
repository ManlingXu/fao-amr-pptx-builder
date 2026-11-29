// A requested document length is a formatting instruction, not a number that
// the source material needs to establish.
const english = 'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty'.split(' ');
const digits = '零一二三四五六七八九';
const numeral = '(?:\\d{1,3}|'+english.join('|')+')';
const measure = '(?:slides?|pages?|diapositives?|diapositivas?|páginas?|pagine|folien|seiten)';
const countUnit = new RegExp('\\b('+numeral+')[\\s\\-–—‑]*(?:(?:pptx?|powerpoint)\\s+)?'+measure+'\\b','giu');
const unitCount = new RegExp('\\b(?:slide\\s*count|number of slides|deck length)\\s*(?:of|is|to|=|:)?\\s*('+numeral+')\\b','giu');
const toCount = new RegExp('\\b(?:expand|extend|increase|reduce|shorten|change|resize|make)\\s+(?:(?:this|it|that|the|my|deck|presentation|one)\\s+)*(?:to\\s+)?('+numeral+')(?=\\s*[.!?]?\\s*$)','giu');
const hanCount = /([0-9]{1,3}|[零〇一二两三四五六七八九十百]+)\s*(?:个?幻灯片|[页頁张張](?:的)?(?:\s*(?:幻灯片|演示文稿|PPTX?))?)/giu;
const structuralWords = /\b(?:a|an|the|my|our|this|that|it|one|same|previous|last|current|existing|topic|subject|question|content|sources?|report|again|now|already|just|instead|still|only|exactly|total|in|to|of|for|on|with|and|but|as|please|can|could|would|you|i|we|want|need|like|prefer|requested|asked|about|give|me|make|create|turn|regenerate|redo|extend|expand|increase|reduce|shorten|update|change|resize|revise|keep|use|using|generate|prepare|build|deck|presentation|briefing|pptx?|powerpoint|slides?|pages?|english|chinese|en|zh|fr|es|ar)\b|还是|同一个|同一|相同|一样|刚才|刚刚|上次|之前|上一版|前面|这份|这个|上面|主题|问题|内容|报告|基础上|继续|扩展|扩充|增加|缩减|缩短|改成|改为|调整为|调整到|重新|生成|再做|做成|制作|帮我|我要|我想要|我想|请|给我|总共|一共|十足|幻灯片|演示文稿|简报|的|把|为|成|要|到|做|页|张/giu;
const formatWords = /\b(?:pptx?|powerpoint|presentation|slide deck|briefing|slide show|slides|deck)\b|演示文稿|幻灯片|简报|汇报材料/iu;
const knownAudience = /\b(?:for|to)\s+(?:an?\s+audience\s+of\s+|our\s+|a\s+|the\s+)?(?:(?:senior|executive|non[- ]technical|FAO|policy|technical|veterinary)\s+)*(?:management|managers|executives|leaders|leadership|policymakers|policy[- ]makers|decision[- ]makers|colleagues|staff|officials|teams|officers)\b/giu;

function numberValue(raw) {
  const s=raw.toLowerCase().replace(/两/g,'二').replace(/〇/g,'零');
  if(/^\d+$/.test(s))return Number(s);
  if(english.includes(s))return english.indexOf(s);
  if(s.includes('百'))return 100;
  if(s.includes('十')){
    const [t,u]=s.split('十');
    return (t?digits.indexOf(t):1)*10+(u?digits.indexOf(u):0);
  }
  return digits.indexOf(s);
}

export function readBrief(message){
  let input=String(message||'').normalize('NFKC');
  // "Ten slides instead of five" has a target and a discarded number.
  if(new RegExp(countUnit.source,'iu').test(input)){
    input=input.replace(new RegExp('\\b(?:instead of|rather than|not)\\s+(?:a\\s+)?'+numeral+'(?:[\\s\\-–—‑]*'+measure+')?\\b','giu'),' ');
  }
  let count=null;
  const remove=(_,n)=>{count=numberValue(n);return ' ';};
  let wording=input.replace(countUnit,remove).replace(hanCount,remove).replace(unitCount,remove);
  if(count===null)wording=wording.replace(toCount,remove);
  const resizeWords=new RegExp('\\b(?:based|above|earlier|before|from|total|length|longer|previously|discussed|'+numeral+')\\b','giu');
  // Relative edits use the planner's new total ("two slides longer", "增加两页").
  const relative=/\b(?:longer|shorter|fewer|more)\s*[.?!]?\s*$|\b(?:increase|reduce|extend|shorten)\s+by\b|(?:增加|再加|再做|减少|缩减|删去|删掉)\s*(?:[0-9零〇一二两三四五六七八九十百])/iu.test(input);
  const resizeOnly=count!==null&&!relative&&!wording.replace(knownAudience,' ').replace(structuralWords,'').replace(resizeWords,'').replace(/[\s\p{P}]/gu,'');
  return {count,resizeOnly,deck:count!==null||formatWords.test(input),wording:wording.trim()};
}

export function briefSubject(input){
  return String(input).replace(knownAudience,' ')
    .replace(/\b(?:could you|can you|would you|please|i (?:want|need|would like)|give me|put together|prepare|generate|build|create|make|write|draft|produce|an?|the|concise|short|brief|slide deck|powerpoint|pptx?|presentation|briefing|deck)\b/giu,' ')
    .replace(/(?:请帮我|帮我|请|制作|生成|做一份|做个|演示文稿|幻灯片|简报|个关于)/gu,' ')
    .replace(/\b(?:introductory|comprehensive|short|detailed|high[- ]level)\b/giu,' ')
    .replace(/\s+/gu,' ').replace(/^[\s.,:;\-]+|[\s.,:;\-]+$/gu,'').trim();
}

function tokens(text){
  return String(text).normalize('NFKD').toLowerCase().replace(/\p{M}/gu,'').match(/[\p{L}\p{N}]+/gu)||[];
}
const sourceGlue=new Set(tokens('from of for about based on using report edition findings key overview highlights main results summary summarize summarise original public material and the in at around de du sur'));

// A request for a whole named report may use each reviewed page of that
// edition, including pages whose text does not repeat the report year.
export function wholeReport(subject,sources){
  const terms=tokens(subject).filter(s=>!sourceGlue.has(s));
  if(!terms.some(s=>s.length>=4&&!/^\d+$/.test(s)))return null;
  const found=sources.filter(source=>{
    if(source.status!=='verified')return false;
    const named=new Set(tokens(source.title+' '+source.id));
    return terms.every(term=>named.has(term)) &&
      (terms.some(term=>/^(?:19|20)\d\d$/.test(term)) || terms.join(' ' )===tokens(source.title).filter(t=>!sourceGlue.has(t)).join(' '));
  });
  return found.length===1?found[0].id:null;
}

export function sizeMessage(requested,available,language){
  const copy={
    en:available?'I found '+available+' distinct source slides for this brief. You requested '+requested+'. Ask for '+available+' slides on the same topic or broaden the brief.':'I found no checked slides for this brief. Try a broader topic or name the source presentation.',
    zh:available?'你要求 '+requested+' 页，当前主题有 '+available+' 页不同的来源材料可用。可以回复“做成 '+available+' 页”，或扩大主题范围。':'这个主题暂时没有匹配的已核验页面。可以扩大范围，或告诉我原始 PPT 的名称。',
    fr:'Nombre de diapositives demandé : '+requested+'. Pages sources distinctes retenues : '+available+'. Ajustez le nombre ou élargissez le sujet.',
    es:'Diapositivas solicitadas: '+requested+'. Páginas de origen distintas seleccionadas: '+available+'. Ajuste el número o amplíe el tema.',
    ar:'عدد الشرائح المطلوبة: '+requested+'. عدد الصفحات المصدرية المناسبة: '+available+'. يمكن تعديل العدد أو توسيع الموضوع.'
  };
  return copy[language]||copy.en;
}
