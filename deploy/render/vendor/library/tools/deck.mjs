/* Public, stateless PowerPoint generation. The ZIP contains editable DrawingML.
 * All persistent URLs reconstruct their contents from curated public records.
 * No credentials, tenant files, remote fetches, or stored user text are needed.
 */
const themes = {
  slate: {ink: '172B44', accent: '315F90', muted: '43566B', bg: 'F8FAFC', rule: 'B5CAE0'},
  teal:  {ink: '143B3D', accent: '00796F', muted: '365C59', bg: 'F6FBF9', rule: 'AED6CB'},
  sand:  {ink: '423028', accent: '985B32', muted: '665649', bg: 'FCF8F1', rule: 'D7BE9D'},
};
const PPT = 'application/vnd.openxmlformats-officedocument.presentationml.presentation';
const X = 'http://schemas.openxmlformats.org/';
const A = X+'drawingml/2006/main', P = X+'presentationml/2006/main';
const R = X+'officeDocument/2006/relationships', PKG = X+'package/2006/relationships';
const XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>';
const ns = 'xmlns:a="'+A+'" xmlns:p="'+P+'" xmlns:r="'+R+'"';
const BODY_LIMIT = 64000;
const encoder = new TextEncoder();
const httpError = (status, message) => Object.assign(new Error(message), {status});
const esc = value => String(value ?? '').replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g,'')
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;').replace(/'/g, '&apos;');
const mm = inches => Math.round(inches*914400);

function requestLocale(tag='en') {
  if (tag === 'source') return tag;
  if (typeof tag !== 'string' || !/^[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8}){0,5}$/.test(tag)) {
    throw httpError(400, 'Choose source or a BCP 47 language tag, such as en, zh, fr, or es.');
  }
  try { return Intl.getCanonicalLocales(tag)[0]; }
  catch { throw httpError(400,'Invalid language tag.'); }
}
function validUrl(value) {
  try {
    const url = new URL(value);
    return ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password ? url.href : null;
  } catch { return null; }
}
function resolveSelection(args, origin, corpus) {
  if (!args || typeof args !== 'object' || Array.isArray(args)) throw httpError(400,'Expected a JSON object.');
  const {pageIds, theme='slate', locale='en'} = args;
  if (!Array.isArray(pageIds) || pageIds.length < 1 || pageIds.length > 20) {
    throw httpError(400,'Select 1 to 20 distinct public evidence pages in the intended order.');
  }
  if (typeof theme !== 'string' || !Object.hasOwn(themes,theme)) throw httpError(400,'Choose slate, teal, or sand.');
  const language = requestLocale(locale);
  const sources = new Map(corpus.sources.filter(s => s.status==='verified').map(s=>[s.id,s]));
  const eligible = new Map();
  for (const p of corpus.pages) {
    if (p.titleKind !== 'editorial-summary' || !p.summary?.trim() || !p.title?.trim() ||
        !/^E\d{3,6}$/.test(p.evidenceId||'') || !Number.isInteger(p.page) || p.page<=0) continue;
    const source = sources.get(p.sourceId);
    if (!source || p.page > source.slideCount || !validUrl(source.url)) continue;
    eligible.set(p.evidenceId, {p,source});
    eligible.set(p.sourceId+':'+p.page, {p,source});
  }
  const seen=new Set(), pages=[];
  for(const id of pageIds) {
    if(typeof id!=='string' || id.length>170 || !eligible.has(id)) {
      throw httpError(422,'A requested page has no verified public summary. Select evidence IDs returned by the library.');
    }
    const {p,source}=eligible.get(id);
    if (seen.has(p.evidenceId)) throw httpError(400,'A source page can appear only once in the selection.');
    seen.add(p.evidenceId);
    const baseLanguage=language.split('-')[0];
    const chinese=(language==='zh'||/^zh-(CN|Hans)(-|$)/i.test(language))
      && Boolean(p.titleZh?.trim() && p.summaryZh?.trim());
    const translated=corpus.translations?.[p.evidenceId]?.[language] || corpus.translations?.[p.evidenceId]?.[baseLanguage];
    const hasOverlay=language!=='source' && language!=='en' && translated && typeof translated.title==='string' &&
      typeof translated.summary==='string' && translated.title.trim() && translated.summary.trim();
    pages.push({evidenceId:p.evidenceId, sourceId:p.sourceId, originalPage:p.page,
      title:hasOverlay?translated.title:chinese?p.titleZh:p.title,
      body:hasOverlay?translated.summary:chinese?p.summaryZh:p.summary,
      publishedEnglishTitle:p.title,publishedEnglishSummary:p.summary,
      language:hasOverlay?baseLanguage:chinese?'zh-Hans':'en', translationOrigin:hasOverlay||chinese?'curated':null,
      sourceTitle:source.title, publisher:source.publisher||'',
      issued:source.issued||null, publisherUrl:validUrl(source.url),
      libraryUrl:new URL('/sources/'+encodeURIComponent(source.id)+'/#slide-'+p.page,origin).href,
      originalLanguage:source.language||null, country:source.country||null});
  }
  const actualLangs=[...new Set(pages.map(p=>p.language))];
  const outputLanguage=actualLangs.length===1?actualLangs[0]:'mixed';
  const warnings=[];
  const requestedBase = language.split('-')[0];
  if (language !== 'source' && (actualLangs.some(l=>l.split('-')[0]!==requestedBase) ||
      (/^zh-(Hant|TW|HK|MO)/i.test(language)))) {
    warnings.push('The collection has no approved summary in the requested language for every page. The slide manifest records the language actually used. Use a privately reviewed translation for another language.');
  }
  if (language==='source') warnings.push('Source mode uses the stored English public evidence summary. The original publisher deck may use another language.');
  if(pages.some(p=>!p.issued)) warnings.push('A publication date was unavailable for one or more sources.');
  return {theme,requestedLanguage:language,outputLanguage,warnings,pages};
}
function relationship(id,type,target,external=false) {
  return '<Relationship Id="'+esc(id)+'" Type="'+R+'/'+type+'" Target="'+esc(target)+'"'+(external?' TargetMode="External"':'')+'/>';
}
const rels = items => XML+'<Relationships xmlns="'+PKG+'">'+items.join('')+'</Relationships>';
const groupStart = '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>';
const colourMap = '<p:clrMap accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" bg1="lt1" bg2="lt2" hlink="hlink" folHlink="folHlink" tx1="dk1" tx2="dk2"/>';
const overrideMap = '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>';
function xfrm(x,y,w,h) {
  return '<a:xfrm><a:off x="'+mm(x)+'" y="'+mm(y)+'"/><a:ext cx="'+mm(w)+'" cy="'+mm(h)+'"/></a:xfrm>';
}
function solid(fill) { return '<a:solidFill><a:srgbClr val="'+fill+'"/></a:solidFill>'; }
function box(id,name,x,y,w,h,fill) {
  return '<p:sp><p:nvSpPr><p:cNvPr id="'+id+'" name="'+esc(name)+'"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr>'+
    xfrm(x,y,w,h)+'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'+solid(fill)+'<a:ln><a:noFill/></a:ln></p:spPr></p:sp>';
}
function textBox(id,name,x,y,w,h,value,size,color,{bold=false,link='',lang='en',placeholder=''}={}) {
  const attr=' lang="'+esc(lang)+'" sz="'+Math.round(size*100)+'"'+(bold?' b="1"':'')+(link?' u="sng"':'');
  const rtl=/^(ar|fa|he|ur)(-|$)/i.test(lang);
  const run='<a:rPr'+attr+'>'+solid(color)+'<a:latin typeface="Aptos"/><a:ea typeface="Microsoft YaHei"/><a:cs typeface="Arial"/>'+
    (link?'<a:hlinkClick r:id="'+link+'"/>':'')+'</a:rPr>';
  const paragraphs=String(value).split(/\r?\n/).map(t=>'<a:p><a:pPr'+(rtl?' rtl="1" algn="r"':'')+'><a:spcAft><a:spcPts val="300"/></a:spcAft></a:pPr><a:r>'+
    run+'<a:t xml:space="preserve">'+esc(t)+'</a:t></a:r><a:endParaRPr'+attr+'/></a:p>').join('');
  return '<p:sp><p:nvSpPr><p:cNvPr id="'+id+'" name="'+esc(name)+'"/><p:cNvSpPr txBox="1"/><p:nvPr>'+
    (placeholder?'<p:ph type="'+placeholder+'" idx="1"/>':'')+'</p:nvPr></p:nvSpPr><p:spPr>'+xfrm(x,y,w,h)+
    '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/><a:ln><a:noFill/></a:ln></p:spPr><p:txBody>'+
    '<a:bodyPr wrap="square" lIns="0" rIns="0" tIns="0" bIns="0" anchor="t"><a:normAutofit/></a:bodyPr><a:lstStyle/>'+paragraphs+'</p:txBody></p:sp>';
}
const translatedUI = {
  fr:{eyebrow:'RÉSISTANCE AUX ANTIMICROBIENS  /  NOTE DE SYNTHÈSE',reference:'Présentation originale',page:'Diapositive source ',suffix:'',date:'Date de publication inconnue',attribution:'Synthèse de source publique',open:'Ouvrir la source',catalog:'Consulter la notice',notes:'Notes de présentation',prompt:'Présentez ces éléments dans leur contexte initial et discutez de leur portée avec le public.'},
  es:{eyebrow:'RESISTENCIA A LOS ANTIMICROBIANOS  /  SÍNTESIS',reference:'Presentación original',page:'Diapositiva original ',suffix:'',date:'Fecha de publicación desconocida',attribution:'Resumen de una fuente pública',open:'Abrir la fuente',catalog:'Ver el registro',notes:'Notas para la presentación',prompt:'Presente la evidencia en su contexto original e invite al público a debatir su alcance.'},
  ar:{eyebrow:'مقاومة مضادات الميكروبات  /  موجز الأدلة',reference:'العرض التقديمي الأصلي',page:'الشريحة الأصلية ',suffix:'',date:'تاريخ النشر غير متاح',attribution:'ملخص من مصدر عام',open:'فتح المصدر الأصلي',catalog:'عرض سجل المكتبة',notes:'ملاحظات المتحدث',prompt:'اعرض الأدلة في سياقها الأصلي وادع الجمهور إلى مناقشة دلالتها.'}
};
function ui(language){
  const local=translatedUI[language.split('-')[0]];
  if(local)return local;
  return language.startsWith('zh')?{eyebrow:'抗微生物药物耐药性 · 证据简报', source:'来源', reference:'原始资料', page:'原课件第', suffix:'页',
    date:'发布日期不详', attribution:'公开资料摘要', open:'打开原始来源',catalog:'查看课件记录',notes:'演讲备注', translated:'用户提供并复核的译文',
    prompt:'请依据原资料说明这一要点。请听众讨论这一结论如何适用于自身工作。'}:
    {eyebrow:'ANTIMICROBIAL RESISTANCE  /  EVIDENCE BRIEF',source:'Source',reference:'Original presentation',
     page:'Source slide ',suffix:'',date:'Publication date unavailable',attribution:'Public evidence summary',
     open:'Open publisher source',catalog:'View library record',notes:'Speaker notes',translated:'User-supplied reviewed translation',
     prompt:'Introduce the finding in its original context. Invite the audience to discuss how the evidence applies to their work.'};
}
// Conservative line estimates for editable text in both Latin and CJK scripts.
function fittedSize(text, width, height, preferred, minimum) {
  let units=0;
  for (const ch of text) {
    if (/\s/.test(ch)) units+=0.33;
    else if (/^[\x00-\x7F]$/.test(ch)) units+=/[MW@#%]/.test(ch)?0.9:0.56;
    else if (/[\u3000-\u9FFF\uAC00-\uD7AF\uF900-\uFFEF]/.test(ch)) units+=1.04;
    else units+=0.75;
  }
  for(let size=preferred;size>minimum;size--){
    const charsPerLine=width*72*0.92/size;
    const lines=Math.max(1,Math.ceil(units/charsPerLine));
    if(lines*size*1.22 <= height*72-5) return size;
  }
  return minimum;
}
function slideParts(item,n,total,palette) {
  const lang=item.language, t=ui(lang);
  const citation=[item.publisher,item.issued||t.date,t.page+item.originalPage+t.suffix].filter(Boolean).join('  ·  ');
  const supplied=item.translationOrigin==='agent'||item.translationOrigin==='user';
  const provenance=supplied?(item.translationOrigin==='agent'?'Agent-supplied translation':'User-supplied translation'):t.attribution;
  const headingSize=fittedSize(item.title,12,1.34,34,17), bodySize=fittedSize(item.body,11.86,2.22,29,12);
  const artwork=[
    box(2,'Top accent',0,0,13.333333,0.09,palette.accent),
    textBox(3,'Section',.7,.44,10.6,.29,t.eyebrow,13,palette.accent,{bold:true,lang}),
    textBox(4,'Page',11.78,.43,1.1,.3,n+' / '+total,13,palette.muted,{lang}),
    textBox(5,'Slide title',.68,1.13,12,1.34,item.title,headingSize,palette.ink,{bold:true,lang}),
    box(6,'Accent rule',.72,2.66,.67,.05,palette.accent),
    textBox(7,'Evidence summary',.71,2.99,11.86,2.22,item.body,bodySize,palette.ink,{lang}),
    box(8,'Source separator',.71,5.48,11.89,.015,palette.rule),
    textBox(9,'Attribution',.72,5.68,11.8,.25,provenance+' · '+item.evidenceId,11,palette.accent,{bold:true,lang}),
    textBox(10,'Original deck title',.72,6.02,11.9,.43,item.sourceTitle,item.sourceTitle.length>110?12:14,palette.ink,{bold:true}),
    textBox(11,'Publication and original page',.72,6.53,12,.3,citation,12,palette.muted,{lang}),
    textBox(12,'Publisher hyperlink',.72,7.02,3.25,.28,t.open,11,palette.accent,{link:'rId3',lang}),
    textBox(13,'Library hyperlink',4.12,7.02,3.4,.28,t.catalog,11,palette.accent,{link:'rId4',lang}),
  ];
  const slide=XML+'<p:sld '+ns+'><p:cSld name="'+esc(item.title)+'"><p:bg><p:bgPr>'+solid(palette.bg)+
    '<a:effectLst/></p:bgPr></p:bg><p:spTree>'+groupStart+artwork.join('')+'</p:spTree></p:cSld>'+overrideMap+'</p:sld>';
  const notesText=[t.notes,t.prompt,item.body];
  if(item.translationOrigin){
    if(supplied) notesText.push(provenance+'. '+(item.reviewed?'Caller reports that the translation was reviewed.':'Human review has not been confirmed.'));
    notesText.push('Parallel English source summary: '+item.publishedEnglishSummary);
  }
  notesText.push(t.reference+': '+item.sourceTitle,citation,item.publisherUrl,item.libraryUrl);
  const notePlaceholder='<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide image"/><p:cNvSpPr/><p:nvPr><p:ph type="sldImg" idx="2"/></p:nvPr></p:nvSpPr><p:spPr/></p:sp>';
  const notes=XML+'<p:notes '+ns+'><p:cSld><p:spTree>'+groupStart+notePlaceholder+
    textBox(3,'Speaker notes',.6,3.8,6.2,5.4,notesText.join('\n'),12,palette.ink,{placeholder:'body',lang})+'</p:spTree></p:cSld>'+overrideMap+'</p:notes>';
  return {slide, notes, slideRels:rels([relationship('rId1','slideLayout','../slideLayouts/slideLayout1.xml'),
    relationship('rId2','notesSlide','../notesSlides/notesSlide'+n+'.xml'),relationship('rId3','hyperlink',item.publisherUrl,true),
    relationship('rId4','hyperlink',item.libraryUrl,true)]),
    notesRels:rels([relationship('rId1','notesMaster','../notesMasters/notesMaster1.xml'),relationship('rId2','slide','../slides/slide'+n+'.xml')])};
}

function themePart(palette) {
  const values={dk1:palette.ink,lt1:'FFFFFF',dk2:palette.muted,lt2:palette.bg,
    accent1:palette.accent,accent2:'8F683F',accent3:'4B7775',accent4:'586C9E',accent5:'9A7650',accent6:'76866D',hlink:palette.accent,folHlink:'754C85'};
  const scheme=Object.entries(values).map(([k,v])=>'<a:'+k+'><a:srgbClr val="'+v+'"/></a:'+k+'>').join('');
  const font=(name,family)=>'<a:'+name+'><a:latin typeface="'+family+'"/><a:ea typeface="Microsoft YaHei"/><a:cs typeface="Arial"/></a:'+name+'>';
  const fill='<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>';
  const lines=[6350,12700,19050].map(width=>'<a:ln w="'+width+'" cap="flat" cmpd="sng" algn="ctr">'+fill+'<a:prstDash val="solid"/></a:ln>').join('');
  return XML+'<a:theme xmlns:a="'+A+'" name="Evidence brief"><a:themeElements><a:clrScheme name="Evidence">'+scheme+
    '</a:clrScheme><a:fontScheme name="Presentation typography">'+font('majorFont','Aptos Display')+font('minorFont','Aptos')+
    '</a:fontScheme><a:fmtScheme name="Evidence shapes"><a:fillStyleLst>'+fill.repeat(3)+'</a:fillStyleLst><a:lnStyleLst>'+
    lines+'</a:lnStyleLst><a:effectStyleLst>'+'<a:effectStyle><a:effectLst/></a:effectStyle>'.repeat(3)+
    '</a:effectStyleLst><a:bgFillStyleLst>'+fill.repeat(3)+'</a:bgFillStyleLst></a:fmtScheme></a:themeElements><a:objectDefaults/><a:extraClrSchemeLst/></a:theme>';
}
function notesMaster() {
  const image='<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide image"/><p:cNvSpPr/><p:nvPr><p:ph type="sldImg" idx="2"/></p:nvPr></p:nvSpPr><p:spPr>'+
    xfrm(.6,.5,6.3,3.54)+'</p:spPr></p:sp>';
  return XML+'<p:notesMaster '+ns+'><p:cSld><p:spTree>'+groupStart+image+
    textBox(3,'Notes',.6,4.25,6.2,4.9,'',12,'22333E',{placeholder:'body'})+'</p:spTree></p:cSld>'+colourMap+'<p:notesStyle/></p:notesMaster>';
}
function deckFiles(selection) {
  const files=new Map();
  const palette=themes[selection.theme], pages=selection.pages;
  const slideMaster=XML+'<p:sldMaster '+ns+'><p:cSld name="Evidence"><p:spTree>'+groupStart+'</p:spTree></p:cSld>'+
    colourMap+'<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>'+
    '<p:txStyles><p:titleStyle/><p:bodyStyle/><p:otherStyle/></p:txStyles></p:sldMaster>';
  const blankLayout=XML+'<p:sldLayout '+ns+' type="blank" preserve="1"><p:cSld name="Blank"><p:spTree>'+groupStart+'</p:spTree></p:cSld>'+overrideMap+'</p:sldLayout>';
  files.set('_rels/.rels',rels([relationship('rId1','officeDocument','ppt/presentation.xml')]));
  files.set('ppt/slideMasters/slideMaster1.xml',slideMaster);
  files.set('ppt/slideMasters/_rels/slideMaster1.xml.rels',rels([
    relationship('rId1','slideLayout','../slideLayouts/slideLayout1.xml'),relationship('rId2','theme','../theme/theme1.xml')]));
  files.set('ppt/slideLayouts/slideLayout1.xml',blankLayout);
  files.set('ppt/slideLayouts/_rels/slideLayout1.xml.rels',rels([relationship('rId1','slideMaster','../slideMasters/slideMaster1.xml')]));
  files.set('ppt/notesMasters/notesMaster1.xml',notesMaster());
  files.set('ppt/notesMasters/_rels/notesMaster1.xml.rels',rels([relationship('rId1','theme','../theme/theme1.xml')]));
  files.set('ppt/theme/theme1.xml',themePart(palette));
  const parts={'/ppt/presentation.xml':'presentation.main','/ppt/slideMasters/slideMaster1.xml':'slideMaster',
    '/ppt/slideLayouts/slideLayout1.xml':'slideLayout','/ppt/notesMasters/notesMaster1.xml':'notesMaster'};
  const presentationRels=[relationship('rId1','slideMaster','slideMasters/slideMaster1.xml'),
    relationship('rId2','notesMaster','notesMasters/notesMaster1.xml')];
  const pageIds=[];
  pages.forEach((page,index)=>{
    const n=index+1, p=slideParts(page,n,pages.length,palette);
    files.set('ppt/slides/slide'+n+'.xml',p.slide);
    files.set('ppt/notesSlides/notesSlide'+n+'.xml',p.notes);
    files.set('ppt/slides/_rels/slide'+n+'.xml.rels',p.slideRels);
    files.set('ppt/notesSlides/_rels/notesSlide'+n+'.xml.rels',p.notesRels);
    parts['/ppt/slides/slide'+n+'.xml']='slide';
    parts['/ppt/notesSlides/notesSlide'+n+'.xml']='notesSlide';
    pageIds.push('<p:sldId id="'+(256+index)+'" r:id="rId'+(3+index)+'"/>');
    presentationRels.push(relationship('rId'+(3+index),'slide','slides/slide'+n+'.xml'));
  });
  files.set('ppt/_rels/presentation.xml.rels',rels(presentationRels));
  files.set('ppt/presentation.xml',XML+'<p:presentation '+ns+'><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'+
    '<p:notesMasterIdLst><p:notesMasterId r:id="rId2"/></p:notesMasterIdLst><p:sldIdLst>'+pageIds.join('')+
    '</p:sldIdLst><p:sldSz cx="12192000" cy="6858000" type="screen16x9"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>');
  const cts=Object.entries(parts).map(([file,type])=>'<Override PartName="'+file+'" ContentType="application/vnd.openxmlformats-officedocument.presentationml.'+type+'+xml"/>').join('');
  files.set('[Content_Types].xml',XML+'<Types xmlns="'+X+'package/2006/content-types">'+
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'+
    '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>'+cts+'</Types>');
  return files;
}

const crcTable = Uint32Array.from({length:256},(_,i)=>{
  let n=i;
  for (let j=0;j<8;j++) n=(n>>>1)^((n&1)?0xedb88320:0);
  return n>>>0;
});
function crc32(bytes) {
  let crc=0xffffffff;
  for (const b of bytes) crc=crcTable[(crc^b)&255]^(crc>>>8);
  return (crc^0xffffffff)>>>0;
}
function zip(files) {
  const entries=[], directory=[];
  let offset=0, centralSize=0;
  for (const [name,xml] of files) {
    const filename=encoder.encode(name), data=encoder.encode(xml), hash=crc32(data);
    const local=new Uint8Array(30+filename.length), lv=new DataView(local.buffer);
    lv.setUint32(0,0x04034b50,true); lv.setUint16(4,20,true); lv.setUint16(6,0x0800,true);
    lv.setUint16(12,0x0021,true); lv.setUint32(14,hash,true); lv.setUint32(18,data.length,true);
    lv.setUint32(22,data.length,true); lv.setUint16(26,filename.length,true); local.set(filename,30);
    const central=new Uint8Array(46+filename.length), cv=new DataView(central.buffer);
    cv.setUint32(0,0x02014b50,true); cv.setUint16(4,20,true); cv.setUint16(6,20,true);
    cv.setUint16(8,0x0800,true); cv.setUint16(14,0x0021,true); cv.setUint32(16,hash,true);
    cv.setUint32(20,data.length,true); cv.setUint32(24,data.length,true); cv.setUint16(28,filename.length,true);
    cv.setUint32(42,offset,true); central.set(filename,46);
    entries.push(local,data); directory.push(central); centralSize+=central.length; offset+=local.length+data.length;
  }
  const end=new Uint8Array(22), ev=new DataView(end.buffer);
  ev.setUint32(0,0x06054b50,true); ev.setUint16(8,files.size,true); ev.setUint16(10,files.size,true);
  ev.setUint32(12,centralSize,true); ev.setUint32(16,offset,true);
  const output=new Uint8Array(offset+centralSize+end.length);
  let cursor=0;
  for(const part of [...entries,...directory,end]) { output.set(part,cursor); cursor+=part.length; }
  return output;
}
function renderDeck(selection) {
  return zip(deckFiles(selection));
}
function manifest(selection, origin, bytes, corpus) {
  const ids=selection.pages.map(p=>p.evidenceId);
  const link=new URL('/api/v1/deck.pptx',origin);
  link.searchParams.set('ids',ids.join(','));link.searchParams.set('theme',selection.theme);link.searchParams.set('locale',selection.requestedLanguage);
  return {format:'pptx',downloadUrl:link.href,fileName:'AMR_Evidence_Brief.pptx',byteLength:bytes.length,slideCount:ids.length,
    pageIds:ids,theme:selection.theme,requestedLanguage:selection.requestedLanguage,outputLanguage:selection.outputLanguage,
    warnings:selection.warnings,sourcesVerifiedAt:corpus.verifiedAt,pages:selection.pages.map(
      ({evidenceId,sourceId,originalPage,title,body,sourceTitle,publisher,issued,publisherUrl,libraryUrl,language,originalLanguage})=>
      ({evidenceId,sourceId,originalPage,title,summary:body,sourceTitle,publisher,issued,publisherUrl,libraryUrl,language,originalLanguage}))};
}
const selectionSchema={type:'object',additionalProperties:false,required:['pageIds'],properties:{
  pageIds:{type:'array',minItems:1,maxItems:20,uniqueItems:true,items:{type:'string'},description:'Complete ordered list of public editorial evidence IDs returned by the library, such as E001. A verified sourceId:page alias is also accepted.'},
  theme:{type:'string',enum:['slate','teal','sand'],default:'slate'},
  locale:{type:'string',default:'en',description:'Language tag. The output uses available public summaries and reports fallback per page. Use source for English or buildTranslatedPublicDeck for an uncatalogued language.'},
}};
const translatedSchema={type:'object',additionalProperties:false,required:['pageIds','locale','translations'],properties:{
  ...selectionSchema.properties,
  translationOrigin:{type:'string',enum:['agent','user'],default:'agent',description:'Who supplied the translations.'},
  reviewed:{type:'boolean',description:'Optional. True only when the caller confirms actual human review.'},
  translations:{type:'array',minItems:1,maxItems:20,description:'Translate only the public English evidence title and summary returned for each ID. Preserve numbers, units, direction, qualifiers and scope. Do not supply private information, new claims, or source URLs.',
    items:{type:'object',additionalProperties:false,required:['evidenceId','title','body'],properties:{
      evidenceId:{type:'string'},title:{type:'string',minLength:1,maxLength:140},body:{type:'string',minLength:1,maxLength:600}}}}
}};
export const deckTools=[
  {name:'buildPublicDeck',description:'Build an editable PowerPoint from 1–20 confirmed public evidence IDs. Returns a verified download URL, source pages, dates and language warnings. Use only editorial summaries. No private content or template upload.', inputSchema:selectionSchema},
  {name:'revisePublicDeck',description:'Build a revised public PowerPoint. Send the complete revised ordered pageIds with desired theme and locale. Remove, add, or reorder IDs before calling. Use the previously returned ordered pageIds to retain the selection during a theme change.', inputSchema:selectionSchema},
  {name:'buildTranslatedPublicDeck',description:'Return the actual editable PPTX as a file resource in the requested language, using caller-supplied translations of verified public evidence. First retrieve the English sources; translate only those titles and summaries, exactly retaining sources, numeric facts and units. No public download link is created. IDs and explicit numerals are checked; semantic accuracy and units need review. Report human review only if confirmed. Attach the returned file when supported; never print the base64 to the user.',inputSchema:translatedSchema},
];
function validateKeys(obj,extra=[]) {
  if(!obj || typeof obj!=='object' || Array.isArray(obj)) throw httpError(400,'Expected a JSON object.');
  if(Object.keys(obj).some(key=>!['pageIds','theme','locale',...extra].includes(key))) {
    throw httpError(400,'Unexpected argument. Public links accept only public page IDs, theme and locale.');
  }
}
export function callDeckTool(name,args,origin,corpus) {
  if(!deckTools.some(t=>t.name===name)) throw httpError(404,'Unknown deck tool.');
  if(name==='buildTranslatedPublicDeck') {
    validateKeys(args,['reviewed','translations','translationOrigin']);
    const selection=useTranslations(resolveSelection(args,origin,corpus),args);
    const bytes=renderDeck(selection);
    let data='';
    for(let pos=0;pos<bytes.length;pos+=24576) data+=btoa(String.fromCharCode(...bytes.subarray(pos,pos+24576)));
    const {downloadUrl, ...metadata}=manifest(selection,origin,bytes,corpus);
    return {...metadata,fileName:'AMR_Evidence_Brief_'+selection.requestedLanguage+'.pptx',fileUri:'urn:uuid:'+crypto.randomUUID(),
      mimeType:PPT,contentBase64:data,translationOrigin:selection.pages[0].translationOrigin,
      reviewStatus:args.reviewed===true?'caller-reported-human-review':'human-review-unconfirmed',
      checks:{evidenceIds:true,numericFacts:true,semanticAccuracy:'not automatically verified',originalEnglishInNotes:true}};
  }
  validateKeys(args);
  const chosen=resolveSelection(args,origin,corpus);
  return manifest(chosen,origin,renderDeck(chosen),corpus);
}

async function readJson(request) {
  if (!(request.headers.get('content-type')||'').toLowerCase().startsWith('application/json')) {
    throw httpError(415,'Send application/json.');
  }
  if (Number(request.headers.get('content-length'))>BODY_LIMIT) throw httpError(413,'Request body is too large.');
  if (!request.body) throw httpError(400,'A JSON payload is required.');
  const reader=request.body.getReader(), chunks=[];
  let length=0;
  try {
    while(true){
      const {done,value}=await reader.read();
      if(done) break;
      length+=value.length;
      if(length>BODY_LIMIT){await reader.cancel();throw httpError(413,'Request body is too large.');}
      chunks.push(value);
    }
  } finally {reader.releaseLock();}
  const all=new Uint8Array(length);let offset=0;
  for(const b of chunks){all.set(b,offset);offset+=b.length;}
  try{return JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(all));}
  catch{throw httpError(400,'Body must contain valid UTF-8 JSON.');}
}
function numericFacts(value,locale) {
  const mapDigits=(start,char)=>String(char.codePointAt(0)-start);
  const text=value.normalize('NFKC').replace(/[٠-٩]/g,c=>mapDigits(0x660,c)).replace(/[۰-۹]/g,c=>mapDigits(0x6f0,c))
    .replace(/[०-९]/g,c=>mapDigits(0x966,c)).replace(/[০-৯]/g,c=>mapDigits(0x9e6,c))
    .replace(/٫/g,'.').replace(/٬/g,'').replace(/(?<=\d)[\u00a0\u202f ](?=\d{3}(?:\D|$))/g,'');
  const decimal=new Intl.NumberFormat(locale).formatToParts(1.1).find(part=>part.type==='decimal')?.value||'.';
  const found=[];
  for(const m of text.matchAll(/\d+(?:[.,]\d+)*/g)) {
    let raw=m[0];
    const dot=raw.lastIndexOf('.'), comma=raw.lastIndexOf(',');
    if(dot>=0 && comma>=0){
      const last=Math.max(dot,comma);
      raw=raw.slice(0,last).replace(/[.,]/g,'')+'.'+raw.slice(last+1);
    }else if(dot>=0 || comma>=0){
      const sep=dot>=0?'.':',', seg=raw.split(sep);
      const grouping=seg.slice(1).every(v=>v.length===3) && sep!==decimal && seg[0]!=='0';
      raw=grouping?seg.join(''):raw.replace(',','.');
    }
    const [whole,frac='']=raw.split('.');
    let val=(whole.replace(/^0+(?=\d)/,'')||'0')+(frac.replace(/0+$/,'')?'.'+frac.replace(/0+$/,''):'');
    if(/(?:^|[^\p{L}\d])[-−]$/u.test(text.slice(0,m.index)))val='-'+val;
    found.push(val);
  }
  return [...new Set(found)].sort();
}
function useTranslations(selection,args) {
  if(args.reviewed!==undefined && typeof args.reviewed!=='boolean') throw httpError(400,'reviewed must be a Boolean when supplied.');
  if(args.translationOrigin!==undefined && !['user','agent'].includes(args.translationOrigin)) throw httpError(400,'Use user or agent for translationOrigin.');
  if(!Array.isArray(args.translations) || args.translations.length!==selection.pages.length) {
    throw httpError(400,'Supply one public evidence translation for every selected page.');
  }
  if(!args.locale||selection.requestedLanguage==='source') throw httpError(400,'Specify the language of the translation.');
  const texts=new Map();
  for(const t of args.translations){
    if(!t||typeof t!=='object'||Object.keys(t).some(k=>!['evidenceId','title','body'].includes(k))||
      typeof t.evidenceId!=='string'||texts.has(t.evidenceId)||typeof t.title!=='string'||!t.title.trim()||
      t.title.trim().length>140||typeof t.body!=='string'||!t.body.trim()||t.body.trim().length>600 ||
      /[\x00-\x08\x0B\x0C\x0E-\x1F]/.test(t.title+t.body)){
      throw httpError(400,'Use distinct evidence IDs, a title of 1–140 characters and a body of 1–600 characters.');
    }
    texts.set(t.evidenceId,t);
  }
  return {...selection,outputLanguage:selection.requestedLanguage,warnings:selection.warnings.filter(w=>!w.startsWith('The collection has no approved summary')),pages:selection.pages.map(p=>{
    const tx=texts.get(p.evidenceId);
    if(!tx)throw httpError(400,'A selected page lacks its own reviewed translation.');
    const ref=numericFacts(p.publishedEnglishTitle+' '+p.publishedEnglishSummary,'en');
    const given=numericFacts(tx.title+' '+tx.body,selection.requestedLanguage);
    if(ref.join('|')!==given.join('|')) throw httpError(422,'The translation of '+p.evidenceId+' changes or omits numeric facts. Keep the source numbers as numerals, including years and numeric ranges.');
    return {...p,translationOrigin:args.translationOrigin||'agent',reviewed:args.reviewed===true,title:tx.title.trim().replace(/\s+/g,' '),body:tx.body.trim().replace(/\s+/g,' '),language:selection.requestedLanguage};
  })};
}
const knownPaths = new Set(['/api/v1/decks/build','/api/v1/decks/revise','/api/v1/decks/translate','/api/v1/deck.pptx']);
export async function buildDeckRoute(request,url,corpus) {
  if(!knownPaths.has(url.pathname)) return null;
  const json=(data,status=200,headers={})=>new Response(JSON.stringify(data),{status,
    headers:{'content-type':'application/json; charset=utf-8','cache-control':'no-store',...headers}});
  try {
    if(url.pathname!=='/api/v1/deck.pptx'){
      if(request.method!=='POST')return json({error:'Use POST.'},405,{Allow:'POST'});
      const args=await readJson(request);
      if(url.search)throw httpError(400,'Send selection fields in the POST body.');
      const name = url.pathname.endsWith('/translate')?'buildTranslatedPublicDeck':url.pathname.endsWith('/build')?'buildPublicDeck':'revisePublicDeck';
      return json(callDeckTool(name,args,url.origin,corpus));
    }
    let selection;
    if(request.method==='GET'||request.method==='HEAD'){
      for(const key of url.searchParams.keys()){
        if(!['ids','theme','locale'].includes(key)||url.searchParams.getAll(key).length!==1) throw httpError(400,'Invalid public query parameters.');
      }
      const ids=url.searchParams.get('ids');
      if(!ids || ids.length>3500) throw httpError(400,'Provide an ordered list of eligible public evidence IDs.');
      selection=resolveSelection({pageIds:ids.split(','),theme:url.searchParams.get('theme')??'slate',
        locale:url.searchParams.get('locale')??'en'},url.origin,corpus);
    } else if(request.method==='POST'){
      if (url.search) throw httpError(400,'Send review fields in the JSON body only.');
      const args=await readJson(request);
      validateKeys(args,['reviewed','translations','translationOrigin']);
      selection=resolveSelection(args,url.origin,corpus);
      if('translations' in args || 'reviewed' in args || 'translationOrigin' in args)selection=useTranslations(selection,{...args,translationOrigin:args.translationOrigin||'user'});
    } else return json({error:'Use GET or POST.'},405,{Allow:'GET, HEAD, POST'});
    const bytes=renderDeck(selection);
    return new Response(request.method==='HEAD'?null:bytes,{headers:{
      'content-type':PPT,'content-disposition':'attachment; filename="AMR_Evidence_Brief.pptx"',
      'content-length':String(bytes.length),'x-content-type-options':'nosniff',
      'cache-control':request.method==='POST'?'private, no-store':'public, max-age=300',
      'x-deck-content-language':selection.outputLanguage,
    }});
  }catch(err){
    if(Number.isInteger(err.status))return json({error:err.message},err.status);
    throw err;
  }
}
export function deckOpenApiPaths(origin,version='3'){
  const v2=String(version).startsWith('2');
  const manifestResponse={type:'object',required:['downloadUrl','slideCount','requestedLanguage','outputLanguage','pageIds','pages'],properties:{
    downloadUrl:{type:'string',format:'uri'},byteLength:{type:'integer'},slideCount:{type:'integer'},
    pageIds:{type:'array',items:{type:'string'}},theme:{type:'string'},requestedLanguage:{type:'string'},
    outputLanguage:{type:'string'},warnings:{type:'array',items:{type:'string'}},
    pages:{type:'array',items:{type:'object',properties:{evidenceId:{type:'string'},sourceId:{type:'string'},title:{type:'string'},
      originalPage:{type:'integer'},summary:{type:'string'},sourceTitle:{type:'string'},publisher:{type:'string'},
      language:{type:'string'},publisherUrl:{type:'string'},libraryUrl:{type:'string'}}}},
  }};
  const result={};
  for(const t of deckTools){
    const inline=t.name==='buildTranslatedPublicDeck';
    const schema=inline?{type:'object',required:['fileName','mimeType','contentBase64','fileUri','slideCount','outputLanguage'],properties:{
      fileName:{type:'string'},mimeType:{type:'string'},contentBase64:{type:'string',format:'byte'},fileUri:{type:'string'},
      slideCount:{type:'integer'},outputLanguage:{type:'string'},reviewStatus:{type:'string'},warnings:{type:'array',items:{type:'string'}}}}:manifestResponse;
    const response=v2?{description:'Deck output and sources.',schema}:
      {description:'Deck download and sources.',content:{'application/json':{schema}}};
    const op={operationId:t.name,summary:inline?'Generate a translated editable PowerPoint':t.name==='buildPublicDeck'?'Build an editable public PowerPoint':'Revise a public PowerPoint',
      description:t.description,responses:{200:response,400:{description:'Invalid selection.'},422:{description:'The source page has no approved summary.'}}};
    if(v2){op.consumes=['application/json'];op.produces=['application/json'];op.parameters=[{in:'body',name:'selection',required:true,schema:t.inputSchema}];}
    else op.requestBody={required:true,content:{'application/json':{schema:t.inputSchema}}};
    result[inline?'/api/v1/decks/translate':t.name==='buildPublicDeck'?'/api/v1/decks/build':'/api/v1/decks/revise']={post:op};
  }
  const parameters=[['ids',true],['theme',false],['locale',false]].map(([name,required])=>({
    in:'query',name,required,...(v2?{type:'string'}:{schema:{type:'string'}})
  }));
  const download={operationId:'downloadPublicDeck',summary:'Download the selected public evidence PowerPoint',parameters,
    responses:{200:v2?{description:'Editable presentation.',schema:{type:'file'}}:
      {description:'Editable presentation.',content:{[PPT]:{schema:{type:'string',format:'binary'}}}},422:{description:'No verified public summary.'}}};
  if(v2)download.produces=[PPT];
  result['/api/v1/deck.pptx']={get:download};
  return result;
}
