const stop = new Set(("a an the and or to for in on by from of as is are be with at can which what why how about where who when give find show tell me you us please slide slides page pages sources presentation relevant evidence full list all one these those does describe information summary include included reports create make brief " +
  "el la los las un una unos unas de del al y o en para por con que qué cual cuáles buscar sobre pregunta como cómo son hay mostrar una diapositiva diapositivas fuente fuentes " +
  "le les des du au aux de et ou une un dans pour par avec quel quels quelle quelles est sont que je cherche sur au diapositive donnez rechercher " +
  "il lo gli l dei del della delle e di per su con che sono quali cerca presentazione fonte " +
  "o os as dos das na no nos nas com que quais são busca " +
  "в и на для из что как какие найти с по " +
  "في من عن ما مع على هي هو هل اي التي كيف خلال عرض ابحث اريد اين بين").normalize('NFKD').replace(/\p{M}/gu,'').split(/\s+/));
const aliases = [
  ['resistance','amr','antimicrobial resistance','antibiotic resistance','resistencia antimicrobiana','resistencia a los antimicrobianos','resistance aux antimicrobiens','antimicrobico resistenza','resistenza antimicrobica','抗菌药耐药性','抗微生物药物耐药性','耐药性','مقاومة مضادات الميكروبات','مقاومة المضادات الحيوية','устойчивость к противомикробным препаратам'],
  ['stewardship','prudent use','responsible use','uso prudente','uso responsable','uso responsavel','bon usage','usage prudent','uso responsabile','审慎用药','合理用药','ترشيد استخدام','الاستخدام الرشيد'],
  ['antibiotic','antimicrobial','antibiotics','antimicrobials','antibiotico','antibioticos','antibióticos','antibiotiques','antimicrobiens','antibiotici','抗生素','抗菌药','抗微生物药物','مضادات الميكروبات','المضادات الحيوية'],
  ['sales','sale','ventas','ventes','vendite','vendas','销量','销售','مبيعات','продажи'],
  ['surveillance','monitoring','vigilancia','sorveglianza','monitoraggio','监测','الرصد','مراقبة','الترصد','эпиднадзор'],
  ['poultry','chicken','chickens','broiler','aves de corral','avicultura','avicole','volaille','pollame','polli','家禽','肉鸡','الدواجن','دواجن'],
  ['livestock','ganado','ganaderia','elevage','bestiame','pecuaria','畜牧','牲畜','الماشية','الثروة الحيوانية'],
  ['veterinary','veterinarian','veterinarians','veterinario','veterinaire','veterinaria','兽医','بيطري','البيطرية','بيطرية'],
  ['farmer','farmers','ganaderos','agricultores','eleveurs','agriculteurs','allevatori','养殖户','农民','المزارعين','المزارعون'],
  ['feed','piensos','pienso','mangimi','ração','饲料','اعلاف','الاعلاف'],
  ['fish','aquaculture','acuicultura','acquacoltura','aquicultura','水产养殖','水产','الاستزراع المائي','تربية الاحياء المائية'],
  ['training','formation','capacitacion','formacion','formazione','培训','تدريب','التدريب'],
  ['guidelines','guidance','directrices','directivas','orientations','linee guida','指南','التوجيهات','ارشادات'],
  ['policy','policies','politicas','politiques','politiche','政策','السياسات','سياسات'],
  ['reduction','reducing','reduce','reduccion','reduction','riduzione','redução','减少','减量','تخفيض','الحد من'],
  ['mastitis','mammite','mastite','乳腺炎','التهاب الضرع'],
  ['dairy','leche','laitier','laitiere','lattiero','奶牛','乳业','الالبان'],
  ['vaccination','vaccine','vacunacion','vaccinazione','疫苗','接种','التطعيم','التحصين'],
  ['outreach','sensibilisation','divulgacion','宣传','推广','توعية','التوعية'],
  ['radio','广播','الاذاعة','اذاعة'], ['traditional','traditionnels','tradicionales','传统','التقليديين'],
  ['zambia','zambie','赞比亚','زامبيا'], ['vietnam','viet nam','viet-nam','越南','فيتنام'],
  ['unitedkingdom','uk','united kingdom','reino unido','royaume uni','regno unito','英国','المملكة المتحدة'],
  ['italy','italia','italie','italian','意大利','ايطاليا'],['france','francia','法国','فرنسا'],
  ['uganda','ouganda','乌干达','اوغندا'],['portugal','葡萄牙','البرتغال'],['sweden','suede','svezia','瑞典','السويد']
];
function fold(value) {
  return String(value ?? '').normalize('NFKD').toLowerCase().replace(/\p{M}/gu,'').replace(/[-‐‑–—_/’']/g,' ').replace(/\s+/gu,' ').trim();
}
const lexicon = aliases.map(([base,...words]) => [base, [base,...words].map(fold)]);
function terms(normalized) {
  const out = new Set();
  for (const word of normalized.match(/[\p{Script=Han}]+|[\p{L}\p{N}]+/gu) || []) {
    if (/\p{Script=Han}/u.test(word)) {
      const chars = Array.from(word);
      if (chars.length === 1) out.add(word);
      for (let i=1;i<chars.length;i++) out.add(chars[i-1]+chars[i]);
    } else if (word.length>1 && !stop.has(word)) out.add(word);
  }
  const at = ' '+normalized.replace(/[^\p{L}\p{N}]+/gu,' ')+' ';
  for (const [name,words] of lexicon) {
    if(words.some(word => /\p{Script=Han}/u.test(word) ? normalized.includes(word) : at.includes(' '+word+' '))) out.add('@'+name);
  }
  return out;
}
function cleanQuote(value) {return String(value ?? '').normalize('NFKC').toLowerCase().replace(/\s+/gu,' ').trim();}
class ApiProblem extends Error {
  constructor(status, message) {super(message);this.status=status;}
}
function integer(value, field, min, max, fallback) {
  if (value === undefined || value === null || value === '') return fallback;
  if (!/^\d+$/.test(String(value)) || !Number.isSafeInteger(Number(value)) || +value<min || +value>max)
    throw new ApiProblem(400,field+' must be an integer between '+min+' and '+max+'.');
  return Number(value);
}
function stringArg(value,name,max=400) {
  if (value===undefined || value===null) return '';
  if(typeof value!=='string'||value.length>max) throw new ApiProblem(400,name+' must be a string of at most '+max+' characters.');
  return value.trim();
}
function pagination(args, size, defaultLimit=10) {
  const limit=integer(args.limit,'limit',1,50,defaultLimit), offset=integer(args.offset,'offset',0,100000,0);
  return {total:size,offset,limit,nextOffset:offset+limit<size?offset+limit:null};
}
function sourceUrl(s, origin){return origin+'/sources/'+encodeURIComponent(s.id)+'/';}
function pageView(s,p,origin,translations={},locale='') {
  const publicLink=sourceUrl(s,origin);
  return {sourceId:s.id,page:p.page,title:p.title,sourceTitle:s.title,publisher:s.publisher,issued:s.issued||'',language:s.language||'',
    url:s.url,sourceUrl:s.url,citationUrl:publicLink+'#slide-'+p.page,
    titleKind:p.titleKind||'topic-label',coverage:p.evidenceId && p.summary?'checked_summary':p.readingNote?'source_summary':'page_metadata',tags:p.tags||[],
    ...(p.publisherFigure ? {publisherFigure:{kind:p.publisherFigure.kind,url:origin+p.publisherFigure.path,
      credit:p.publisherFigure.credit, attribution:p.publisherFigure.attribution, licenseUrl:p.publisherFigure.licenseUrl}} : {}),
    ...(p.readingNote ? {readingNote:p.readingNote} : {}),
    ...(p.evidenceId&&p.summary?{evidenceId:p.evidenceId,summary:p.summary,titleZh:p.titleZh||'',summaryZh:p.summaryZh||'',
      availableNoteLanguages:['en',...(p.summaryZh?['zh']:[]),...Object.keys(translations).filter(k=>!['en','zh'].includes(k))],
      ...((locale==='zh'?p.summaryZh:(locale==='en'?p.summary:translations[locale]?.summary))?{localizedNote:{language:locale,
          title:locale==='zh'?p.titleZh:locale==='en'?p.title:translations[locale].title,
          summary:locale==='zh'?p.summaryZh:locale==='en'?p.summary:translations[locale].summary,
          provenance:'Translation of the same checked editorial note.'}}:{})}:{})};
}
function sourceView(s,origin){return {...s,citationUrl:sourceUrl(s,origin)};}
function createLibrary(corpus, prepared=null) {
  const sources = new Map(corpus.sources.map(s=>[s.id,s]));
  const bySource = new Map(), direct = new Map(), docs=[], postings=prepared||Object.create(null), commonFields=new Map();
  for (const s of corpus.sources) {
    bySource.set(s.id,[]);
    if(!prepared)commonFields.set(s.id, terms(fold([s.title,s.country,s.topic,s.sector,s.publisher].join(' '))));
  }
  for(const p of corpus.pages){
    const s=sources.get(p.sourceId);
    if(!s||s.status==='excluded') continue;
    const id=docs.length,doc={p,s};docs.push(doc);bySource.get(s.id).push(p);direct.set(s.id+'#'+p.page,doc);
    if(prepared)continue;
    const overlays=Object.values(corpus.translations?.[p.evidenceId]||{});
    const weights=new Map();
    for(const [set,weight] of [[commonFields.get(s.id),0.45],[terms(fold((p.tags||[]).join(' '))),1.2],
        [terms(fold(p.readingNote?.text)),1.6],[terms(fold([p.summary,p.summaryZh,...overlays.map(t=>t.summary)].join(' '))),2.1],[terms(fold([p.title,p.titleZh,...overlays.map(t=>t.title)].join(' '))),3]]) {
      for(const k of set) weights.set(k, Math.max(weights.get(k)||0,weight));
    }
    for(const [k,w] of weights){
      if(!Object.hasOwn(postings,k))postings[k]=[];
      postings[k].push(id*64+Math.round(w*20));
    }
  }
  for(const pages of bySource.values())pages.sort((a,b)=>a.page-b.page);
  function known(id){const s=sources.get(stringArg(id,'sourceId',180));if(!s)throw new ApiProblem(404,'Source not found.');return s;}
  function exact(args) {
    const s=known(args.sourceId),page=integer(args.page,'page',1,100000,0);
    if(!page)throw new ApiProblem(400,'An original 1-based page number is required.');
    const result=direct.get(s.id+'#'+page);
    if(!result)throw new ApiProblem(404,s.status==='excluded'?'The source was excluded from verified page coverage.':'Original page not found in the public index.');
    return result;
  }
  function run(name,args,origin) {
    const a=args||{};
    const locale=stringArg(a.locale,'locale',16).toLowerCase().split('-')[0];
    const view=(s,p)=>pageView(s,p,origin,corpus.translations?.[p.evidenceId]||{},locale);
    if(name==='assessEvidenceCoverage')return assess(a,corpus,origin,run);
    if(name==='getCoverage')return {...corpus.coverage,verifiedAt:corpus.verifiedAt,
      interpretation:'Presentation overviews and English slide descriptions help readers find material. Checked summaries have a separate source review. Use the publisher link and original page number when citing a finding.'};
    if(name==='listSources'){
      const q=fold(stringArg(a.q,'q')),lang=fold(stringArg(a.language,'language',40));
      const list=corpus.sources.filter(s=>(!q||fold([s.id,s.title,s.country,s.publisher,s.topic,s.overview].join(' ')).includes(q))
        &&(!lang||fold(s.language)===lang));
      const pg=pagination(a,list.length,20);return {...pg,results:list.slice(pg.offset,pg.offset+pg.limit).map(s=>sourceView(s,origin))};
    }
    if(name==='getSource'){
      const s=known(a.sourceId),pages=bySource.get(s.id),pg=pagination(a,pages.length,20);
      return {source:sourceView(s,origin),...pg,results:pages.slice(pg.offset,pg.offset+pg.limit).map(p=>view(s,p))};
    }
    if(name==='getSourcePage'){const {s,p}=exact(a);return {...view(s,p),license:s.license||'',author:s.author||'',downloadUrl:s.downloadUrl||''};}
    if(name==='verifyEvidence'){
      const {s,p}=exact(a),quote=stringArg(a.quote,'quote',1400),evidenceId=stringArg(a.evidenceId,'evidenceId',180);
      const note=Boolean(p.evidenceId&&p.summary),needle=cleanQuote(quote);
      const text=note?Object.entries({en:{summary:p.summary},zh:{summary:p.summaryZh},...corpus.translations?.[p.evidenceId]}).filter(([,v])=>v?.summary):[];
      const matchingNote=note&&(!evidenceId||p.evidenceId===evidenceId);
      const matched=needle&&matchingNote?text.find(([,t])=>cleanQuote(t.summary).includes(needle)):null;
      const matches=Boolean(matched);
      return {sourceId:s.id,page:p.page,pageExists:true,checkedSummaryAvailable:note,readingNoteAvailable:Boolean(p.readingNote),evidenceId:p.evidenceId||'',
        matchedLanguage:matched?.[0]||'',evidenceIdMatches:evidenceId?matchingNote:null,quoteProvided:Boolean(needle),quoteMatch:needle?matches:null,
        status:!note?(p.readingNote?'reading_note_available':'metadata_only'):!matchingNote?'evidence_id_mismatch':!needle?'checked_note_available':matches?'matched_checked_note':'no_verbatim_match',
        sourceUrl:s.url,citationUrl:sourceUrl(s,origin)+'#slide-'+p.page,
        interpretation:'A match confirms text in a published editorial note. It does not verify independent factual accuracy or entailment.'};
    }
    if(name!=='searchPages')throw new ApiProblem(404,'Unknown tool.');
    const query=stringArg(a.q,'q',500),concepts=stringArg(a.concepts,'concepts',500);
    if(!query)throw new ApiProblem(400,'Supply a nonempty q query.');
    const scope=a.scope||'all';if(!['all','evidence'].includes(scope))throw new ApiProblem(400,'scope must be all or evidence.');
    const src=a.sourceId?known(a.sourceId).id:'',lang=fold(stringArg(a.language,'language',40));
    const min=integer(a.minYear,'minYear',1,9999,0),max=integer(a.maxYear,'maxYear',1,9999,9999);
    if(min>max)throw new ApiProblem(400,'minYear cannot exceed maxYear.');
    const queryTerms=terms(fold(query)),extra=terms(fold(concepts)),scores=new Map();
    const union=new Set([...queryTerms,...extra]); const solo=union.size===1;
    for(const token of union){
      const list=Object.hasOwn(postings,token)?postings[token]:null;if(!list)continue;
      const idf=Math.log(1+(docs.length-list.length+.5)/(list.length+.5)),factor=queryTerms.has(token)?1:.9;
      for(const packed of list){
        const id=packed>>>6,weight=(packed%64)/20;
        if(scope==='evidence' && !(docs[id].p.evidenceId && docs[id].p.summary))continue;
        const raw=scores.get(id)||[0,0,0];
        raw[0]+=idf*weight*factor;raw[1]++;if(weight>=1)raw[2]++;scores.set(id,raw);
      }
    }
    const ranked=[];
    for(const [id,[score,matched,directMatches]] of scores){
      const {s,p}=docs[id],year=Number(String(s.issued||'').slice(0,4)),checked=Boolean(p.evidenceId&&p.summary);
      if(src&&s.id!==src||lang&&fold(s.language)!==lang||scope==='evidence'&&!checked
          ||(min||max!==9999)&&(!year||year<min||year>max))continue;
      if(!directMatches&&!solo && matched<2)continue;
      const evidenceBonus=checked?1.15:1;
      ranked.push({id,score:score*evidenceBonus});
    }
    ranked.sort((x,y)=>y.score-x.score || docs[x.id].s.id.localeCompare(docs[y.id].s.id,'en')||docs[x.id].p.page-docs[y.id].p.page);
    const pg=pagination(a,ranked.length,5);
    return {query,concepts,scope,...pg,method:'Deterministic multilingual lexical matching, optional caller-supplied concepts, limited AMR terminology aliases.',
      results:ranked.slice(pg.offset,pg.offset+pg.limit).map(({id,score})=>({...view(docs[id].s,docs[id].p),score:Math.round(score*100)/100})),
      evidenceGuidance:'Use slide descriptions to find relevant original pages. For a factual claim, consult the original page or its separately checked summary.'};
  }
  return {run,postings};
}
const countryCodes = 'AW AF AO AI AX AL AD AE AR AM AS AQ TF AG AU AT AZ BI BE BJ BQ BF BD BG BH BS BA BL BY BZ BM BO BR BB BN BT BV BW CF CA CC CH CL CN CI CM CD CG CK CO KM CV CR CU CW CX KY CY CZ DE DJ DM DK DO DZ EC EG ER EH ES EE ET FI FJ FK FR FO FM GA GB GE GG GH GI GN GP GM GW GQ GR GD GL GT GF GU GY HK HM HN HR HT HU ID IM IN IO IE IR IQ IS IL IT JM JE JO JP KZ KE KG KH KI KN KR KW LA LB LR LY LC LI LK LS LT LU LV MO MF MA MC MD MG MV MX MH MK ML MT MM ME MN MP MZ MR MS MQ MU MW MY YT NA NC NE NF NG NI NU NL NO NP NR NZ OM PK PA PN PE PH PW PG PL PR KP PT PY PS PF QA RE RO RU RW SA SD SN SG GS SH SJ SB SL SV SM SO PM RS SS ST SR SK SI SE SZ SX SC SY TC TD TG TH TJ TK TM TL TO TT TN TR TV TW TZ UG UA UM UY US UZ VA VC VE VG VI VN VU WF WS YE ZA ZM ZW'.split(' ');
const countryAliases=Object.create(null);
for(const code of countryCodes)countryAliases[code]=new Set();
for(const lang of ['en','es','fr','it','pt','de','ru','uk','ar','zh','ja','ko','hi','id','vi','sw','tr','nl','pl']){
  const names=new Intl.DisplayNames([lang],{type:'region'});
  for(const code of countryCodes)countryAliases[code].add(fold(names.of(code)));
}
for(const [code,aliases] of Object.entries({US:['USA','United States of America','American'],GB:['UK','British','Royaume-Uni','英国','Britain'],VN:['Viet Nam','Vietnamese','越南'],IT:['Italian','italiano','italiana','italienne'],ZM:['Zambian','zambien','zambienne'],FR:['French'],SE:['Swedish'],CN:['Chinese'],DE:['German'],PT:['Portuguese'],ES:['Spanish'],IN:['Indian'],KE:['Kenyan'],BR:['Brazilian'],CA:['Canadian'],AU:['Australian'],UG:['Ugandan'],JP:['Japanese'],KR:['South Korea'],CZ:['Czech Republic']}))for(const x of aliases)countryAliases[code].add(fold(x));

const intentGroups={
  poultry:['poultry','chicken','chickens','broiler','broilers','turkey','avicole','pollame','volaille','aves de corral','дoмашняя птица','家禽','鸡','الدواجن'],
  pigs:['pig','pigs','porcine','swine','porc','porcs','cerdo','cerdos','suini','猪','الخنازير'],
  cattle:['cattle','bovine','cow','cows','bovins','ganado vacuno','bovini','奶牛','牛','الابقار'],
  fish:['aquaculture','fish','acuicultura','pescado','poisson','acquacoltura','水产','鱼','الاسماك'],
  goats:['goat','goats','caprins','caprino','cabras','山羊','الماعز'], sheep:['sheep','ovine','ovinos','ovins','ovejas','绵羊','الاغنام'],
  horses:['horse','horses','equine','equinos','equins','caballos','马匹','الخيول'],
  bees:['bee','bees','honeybee','abejas','abeilles','api mellifere','蜜蜂','النحل'],
  sales:['sales','sold','ventas','ventes','vendite','销售','销量','مبيعات'],
  budget:['budget','cost','costs','funding amount','expenditure','presupuesto','coste','cout','bilancio','costo','预算','经费','成本','الميزانية','تكلفة','ميزانية'],
  mortality:['mortality','death rate','mortalidad','mortalite','mortalita','死亡率','死亡人数','الوفيات','معدل الوفيات'],
  prevalence:['prevalence','prevalencia','prevalenza','流行率','患病率','检出率','الانتشار','انتشار'],
  incidence:['incidence','incidencia','incidenza','发病率','发生率','معدل الحدوث'],
  isolates:['isolates','isolats','aislamientos','isolati','分离株','العزلات'],
  resistance:['resistance','amr','resistencia','resistenza','耐药','مقاومة'], surveillance:['surveillance','monitoring','monitor','vigilancia','sorveglianza','رصد','الترصد','监测'],
  stewardship:['stewardship','prudent','responsible use','uso prudente','bon usage','审慎','合理用药','ترشيد'],
  outreach:['outreach','engagement','divulgacion','sensibilisation','engaging','社区推广','宣传','توعية'],
  radio:['radio','广播','الاذاعة'], vaccination:['vaccine','vaccines','vaccination','vacunacion','vaccinazione','接种','疫苗','التطعيم'],
  training:['training','trained','formation','capacitacion','formazione','培训','التدريب','تدريب'],
  perKg:['mg/kg','mg per kg','milligrams per kilogram','milligrams per kg','毫克/千克','毫克/公斤','mg par kg','mg por kg'],
  percent:['percent','percentage','pourcentage','porcentaje','percentuale','%','百分比','نسبة مئوية'],
  tonne:['tonnes','tons','toneladas','tonnellate','吨','اطنان'],
  sample:['sample size','number of samples','taille de l echantillon','numero de muestras','样本量','样本数','حجم العينة'],
  baseline:['baseline','ligne de base','年基线','الاساس']
};
// Compare complete words in alphabetic scripts and substrings for CJK as in the source index.
function wordPhrase(folded) {
  return ' '+folded.replace(/[^\p{L}\p{N}]+/gu,' ').trim()+' ';
}
function prepareTerm(value) {
  const text=fold(value);
  if(!text)return null;
  return /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}]/u.test(text)||text==='%' ?
    {field:'text',value:text} : {field:'words',value:wordPhrase(text)};
}
function matchText(value) {
  const text=fold(value), hay={text,words:wordPhrase(text)};
  return term=>term!==null && hay[term.field].includes(term.value);
}
const countryTerms=Object.fromEntries(countryCodes.map(code=>[code,Array.from(countryAliases[code],prepareTerm)]));
const focusSpecies=new Set(['poultry','pigs','cattle','fish','goats','sheep','horses','bees']);
const hardMetrics=new Set(['sales','budget','mortality','prevalence','incidence','isolates','perKg','percent','tonne','sample','baseline']);

const calcWording=/(how (?:many|much)|what (?:is|was|were) the (?:exact|total|number|rate)|how (?:high|large)|combien|cu[aá]nt[ao]s?|quanti|quanto|多少|具体数|多大|كم |ما عدد|عدد الحالات)/iu;
Object.assign(intentGroups,{
  pcu:['mg/pcu','population correction unit','population correction units','mg por pcu','人口校正单位','种群校正单位'],
  liveweight:['live weight','liveweight','poids vif','peso vivo','活重'],
  currency:['USD','dollars','euros','GBP','pounds sterling','yuan','美元','欧元','英镑','دولار','يورو'],
  dose:['daily dose','defined daily dose','dddvet','doses','dosis','dosage','剂量','جرعة'],
  respondents:['respondents','surveyed','survey participants','encuestados','受访','调查对象','المستجيبين'],
  suppliers:['agrovet','agrovets','dealers','input suppliers','distributors','供应商','经销商'],
  prescriptions:['prescribed','prescription','prescriptions','prescripcion','ordonnances','处方','وصفة'],
  cats:['cat','cats','feline','chats','gatos','猫','القطط'], dogs:['dog','dogs','canine','chiens','perros','狗','犬','الكلاب'],
  human:['human','humans','patients','people','hospital','humains','personnes','humanos','人类','患者','المرضى','البشر'],
  egg:['eggs','egg production','oeufs','huevos','鸡蛋','بيض'],
  milk:['milk','leche','lait','latte','牛奶','乳品','حليب'],
  subnational:['district','districts','province','provinces','county','counties','district level','distrito','provincia','区县','省级','地区级','مقاطعة'],
  targets:['target','targets','objective','goal','meta','objectif','目标','هدف'],
  actuals:['observed','actual','achieved','realized','measurements','observado','实测','实际','实绩','تحقق'],
  metaanalysis:['global estimate','worldwide','world average','global prevalence','mondial','mundial','全球','عالمي'],
  significance:['significance','confidence interval','p value','statistically significant','significatif','intervalo de confianza','置信区间','统计显著'],
  financing:['cost effectiveness','return on investment','cost per','benefit cost','ratio cout','costo por','成本效益','投资回报'],
  farms:['farms','farm level','farmers','smallholders','explotaciones','ganaderos','eleveurs','养殖户','农场'],
  institutions:['institutions','hospitals','hospitales','hopitaux','医院','机构'],
  resistantShare:['proportion resistant','resistant isolates','percentage resistant','taux de resistance','porcentaje resistente','耐药率','耐药菌占比'],
  randomSample:['representative sample','nationally representative','random sample','randomly sampled','muestra representativa','echantillon representatif','全国代表性','随机样本']
});
const topicTerms=Object.fromEntries(Object.entries(intentGroups).map(([key,terms])=>[key,terms.map(prepareTerm)]));
function groupsIn(value) {
  const matches=matchText(value);
  return Object.keys(topicTerms).filter(key=>topicTerms[key].some(matches));
}

for(const k of ['cats','dogs'])focusSpecies.add(k);
for(const k of ['pcu','liveweight','currency','dose','significance','financing','resistantShare','sample','egg','milk'])hardMetrics.add(k);
function requestedValues(text){
  // Separate stated data values from calendar years, IDs and cumulative period labels.
  const normalized=String(text).normalize('NFKC').replace(/(\d),(\d{1,2})(?!\d)/g,'$1.$2');
  return [...new Set([...normalized.matchAll(/(?<![\p{L}\d.])(?:\d+(?:\.\d+)?)(?![\p{L}\d.])/gu)].map(x=>x[0])
    .filter(x=>!(/^(19|20)\d{2}$/.test(x))))];
}
function dataScopeWarning(q,note,focus,years,typed){
  const stated=requestedValues(q);
  const numbers=requestedValues(note);
  if(stated.some(v=>!numbers.includes(v)))return 'A requested numeric value is absent from the checked text.';
  const universal=/(?:\b(?:all|every|entire|whole|nationally representative|todos|todas|toute?s?|tutti|tutte)\b|所有|全部|全国所有|جميع|كافة)/iu.test(q);
  if(universal && !/(?:\b(?:every|entire|all)\b|所有|全部|全体)/iu.test(note))return 'The note does not establish the requested universal denominator.';
  if(calculateOrCompare(q) && !/(compare|contrast|above|below|decrease|increase|differ|comparison|changed|from .+ to |compared|difference|下降|上升|相比|差异|增长)/iu.test(note))
    return 'The comparison, causal effect or calculation needs original-source review.';
  if(/(?:\b(?:cause|caused|causal|attributable|effectiveness|statistically significant)\b|归因|因果关系|导致|significativ[oa]|caus[ée]e? par)/iu.test(q))
    return 'The scope screen cannot establish a causal or statistical claim.';
  const asksQuantity=calcWording.test(q)||focus.some(k=>hardMetrics.has(k)&&!['sales','pcu','liveweight'].includes(k))||stated.length>0;
  if(asksQuantity && !numbers.length && !typed)return 'The checked note gives no numeric measurement for the requested outcome.';
  if(asksQuantity && years.length && !years.some(y=>new RegExp('(?:'+y+'.{0,65}\\d|\\d.{0,65}'+y+')','u').test(note)))
    return 'A number and reporting year could not be associated in the checked text.';
  return '';
}
function calculateOrCompare(q){return /(?:\b(?:compare|comparison|versus|difference|compared|ratio|calculate|calculateur|comparar|comparaison|rapport entre|diferencia|rispetto|differenza)\b|对比|比较|相比|计算|差异|مقارنة)/iu.test(q);}
function assess(input,corpus,origin,run){
  const list=(k)=>stringArg(input[k],k,500).split(/[;,，；]/).map(x=>x.trim()).filter(Boolean);
  const q=stringArg(input.q,'q',500); if(!q)throw new ApiProblem(400,'A question is required.');
  const concepts=stringArg(input.concepts,'concepts',500), countries=list('countries'),years=list('years'),species=list('species');
  const must=list('requiredConcepts'),metric=stringArg(input.metric,'metric',150);
  const explicit=[...countries,...years,...species,...must,metric].filter(Boolean);
  const query=q+' '+explicit.join(' '), geography=[];
  const queryMatches=matchText(query);
  for(const code of countryCodes){
    if(countries.some(v=>v.toUpperCase()===code)||countryTerms[code].some(queryMatches))geography.push(code);
  }
  const unknownCountries=countries.filter(v=>!geography.some(code=>v.toUpperCase()===code||countryTerms[code].some(matchText(v))));
  const calendar=[...new Set([...query.matchAll(/(?:19|20)\d{2}/g)].map(m=>m[0]))];
  const focus=groupsIn(query);if(/resistance|amr|耐药|مقاومة/iu.test(q) && focus.length>1) {const j=focus.indexOf('resistance');if(j>=0)focus.splice(j,1);}
  const tails=[...q.matchAll(/["“«]([^"”»]{2,60})["”»]/g)].map(m=>m[1]);
  const projectCodes=[...q.matchAll(/\b[A-Z]{2,}(?:[-_][A-Za-z\d]{2,})+\b/g)].map(m=>m[0]).filter(x=>!['UK-VARSS'].includes(x));
  const requiredConcepts=[...new Set([...must,...tails,...projectCodes,...unknownCountries,
    ...species.filter(v=>!groupsIn(v).some(k=>focusSpecies.has(k))),...(metric&&!groupsIn(metric).length?[metric]:[])])];
  const numericQuestion=calcWording.test(q);
  const full=run('searchPages',{q,concepts,scope:'evidence',limit:50},origin);
  const limit=integer(input.limit,'limit',1,20,5);
  const short=full.results.slice(0,limit);
  const scopes={countries:geography,years:calendar,species:focus.filter(k=>focusSpecies.has(k)),metrics:focus.filter(k=>hardMetrics.has(k)),otherTopics:focus.filter(k=>!focusSpecies.has(k)&&!hardMetrics.has(k)),requiredConcepts,numericQuestion};
  const docs=new Map(corpus.sources.map(x=>[x.id,x]));
  const eligible=[],screenedOut=[];
  for(const candidate of full.results){
    const variants=Object.values(corpus.translations?.[candidate.evidenceId]||{}).flatMap(t=>[t.title,t.summary]);
    const source=docs.get(candidate.sourceId),note=[candidate.title,candidate.titleZh,candidate.summary,candidate.summaryZh,...variants].join(' '),context=note+' '+source.title+' '+source.country;
    const contextMatches=matchText(context),noteMatches=matchText(note);
    const hasCountry=code=>countryTerms[code].some(contextMatches);
    if(geography.length&&!geography.some(hasCountry))continue;
    const noteYears=calendar.filter(y=>note.includes(y));
    const yearPublication=/publication|published|publi[ée]|publicad|pubblicat|出版|发布年|نشر/iu.test(q);
    if(calendar.length&&!calendar.every(y=>noteYears.includes(y)||(yearPublication&&String(source.issued).startsWith(y))))continue;
    if(!focus.every(k=>topicTerms[k].some(noteMatches)))continue;
    if(!requiredConcepts.every(t=>noteMatches(prepareTerm(t))))continue;
    if(numericQuestion&&!/\d/.test(String(candidate.summary)))continue;
    const scopeWarning=dataScopeWarning(query,[candidate.summary,candidate.summaryZh].filter(Boolean).join(' '),focus,calendar,false);
    if(scopeWarning){screenedOut.push(scopeWarning);continue;}
    eligible.push(candidate);
  }
  const coveredEveryCountry=geography.every(code=>eligible.some(row=>{
    const s=docs.get(row.sourceId);return countryTerms[code].some(matchText([s.title,s.country,row.summary,row.summaryZh].join(' ')));
  }));
  const constrained=focus.length||requiredConcepts.length;
  const status=!eligible.length||!coveredEveryCountry?'insufficient_evidence':!constrained?'needs_original_review':'candidate_evidence';
  return {status,assessmentLevel:'scope_screen_only',cannotAssertFactualEntailment:true,screenWarnings:[...new Set(screenedOut)].slice(0,4),mayUseCheckedNotes:status==='candidate_evidence',question:q,requiredScopes:scopes,
    candidateCount:full.total,candidates:short,qualifiedEvidence:status==='candidate_evidence'?eligible.slice(0,limit):[],
    reason:status==='candidate_evidence'?'Checked editorial notes match the recognized or supplied scopes; use only statements explicitly present in those notes.':
      status==='needs_original_review'?'No independently checkable geographic, time, species, measure or required topic scope was identified.':
      'The checked notes did not cover all required scopes. Related search results are only discovery leads.',
    limits:'Lexical scope alignment is a conservative screening aid. It cannot establish entailment of an arbitrary question or an unrecognized constraint. Specify project names or specialist entities with requiredConcepts. Check the publisher’s original before extending any note.'};
}

export {createLibrary, ApiProblem, countryAliases, countryCodes};
