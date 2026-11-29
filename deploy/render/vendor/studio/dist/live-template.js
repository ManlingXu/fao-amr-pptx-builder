/* Client-side editing of a three-exemplar PowerPoint. No selected file bytes leave this tab. */
(() => {
  const P='http://schemas.openxmlformats.org/presentationml/2006/main';
  const A='http://schemas.openxmlformats.org/drawingml/2006/main';
  const R='http://schemas.openxmlformats.org/officeDocument/2006/relationships';
  const PK='http://schemas.openxmlformats.org/package/2006/relationships';
  const CT='http://schemas.openxmlformats.org/package/2006/content-types';
  // Shared with the public AMR Library's proven three-exemplar renderer.
  const scriptBase = new URL(document.currentScript?.src || 'live-template.js',document.baseURI);
  let zipLibrary;
  function ensureZip(){
    if(window.JSZip)return Promise.resolve(window.JSZip);
    if(!zipLibrary)zipLibrary=new Promise((resolve,reject)=>{
      const script=document.createElement('script');
      script.src=new URL('vendor/jszip.min.js',scriptBase).href;
      script.onload=()=>window.JSZip ? resolve(window.JSZip) : reject(Error('The local template reader could not be initialized.'));
      script.onerror=()=>reject(Error('The local template reader could not be loaded. Please retry.'));
      document.head.append(script);
    }).catch(e=>{zipLibrary=null;throw e;});
    return zipLibrary;
  }
  const labels={
    en:['Evidence','Original source','Original slide','Thank you'],
    zh:['证据摘要','原始来源','原始页码','谢谢'],
    fr:['Éléments probants','Source originale','Diapositive originale','Merci'],
    es:['Evidencia','Fuente original','Diapositiva original','Gracias'],
    ar:['الأدلة','المصدر الأصلي','الشريحة الأصلية','شكراً لكم']
  };
  const words=lang=>labels[String(lang||'en').toLowerCase().split(/[-_]/)[0]]||labels.en;
  function safeURL(value){
    try{const url=new URL(value);if(['http:','https:'].includes(url.protocol)&&!url.username&&!url.password)return url.href;}catch{}
    return '';
  }
  const kind='application/vnd.openxmlformats-officedocument.presentationml.';
  const xmlSafe=v=>String(v??'').replace(/[<>&"']/g,c=>({'<':'&lt;','>':'&gt;','&':'&amp;','"':'&quot;',"'":'&apos;'}[c]));
  const elements=(el,ns,name)=>Array.from(el.getElementsByTagNameNS(ns,name));
  const first=(el,ns,name)=>elements(el,ns,name)[0];
  const parse=s=>{
    if(/<!DOCTYPE|<!ENTITY/i.test(s))throw Error('XML entities are unsupported in a presentation template.');
    const doc=new DOMParser().parseFromString(s,'application/xml');
    if(doc.getElementsByTagName('parsererror').length)throw Error('The template contains invalid XML.');
    return doc;
  };
  const encode=doc=>'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'+new XMLSerializer().serializeToString(doc.documentElement);
  const fileRel=(path)=>path.replace(/([^/]+)$/,'_rels/$1.rels');
  function resolve(base,relative){
    const url=new URL(relative,'https://file.invalid/'+base);
    if(url.origin!=='https://file.invalid')throw Error('Template must use standard internal PowerPoint part names.');
    return decodeURIComponent(url.pathname.slice(1));
  }
  async function read(zip,path){
    const file=zip.file(path);if(!file)throw Error('Template is missing '+path+'.');
    return parse(await file.async('string'));
  }
  const named=(s)=>first(s,P,'cNvPr')?.getAttribute('name')?.toLowerCase()||'';
  const ph=(s)=>first(s,P,'ph');
  const type=(s)=>ph(s)?.getAttribute('type')||'obj';
  const shapes=(slide)=>elements(slide,P,'sp');
  const titleShape=(slide)=>shapes(slide).find(s=>['title','ctrTitle'].includes(type(s))||['presentation title','closing title'].includes(named(s)));
  function write(shape,value,{size,link,language='en'}={}){
    const body=first(shape,P,'txBody');
    if(!body)throw Error('An expected template text box has no editable text frame.');
    const doc=shape.ownerDocument;
    const previous=first(body,A,'rPr')||first(body,A,'defRPr')||first(body,A,'endParaRPr');
    const oldPara=first(body,A,'pPr');
    for(const para of elements(body,A,'p'))if(para.parentNode===body)body.removeChild(para);
    for(const line of String(value).split(/\r?\n/)){
      const p=doc.createElementNS(A,'a:p');
      if(oldPara)p.append(oldPara.cloneNode(true));
      if(/^ar(?:-|$)/i.test(language)){
        const pr=first(p,A,'pPr')||doc.createElementNS(A,'a:pPr');pr.setAttribute('rtl','1');
        if(!pr.hasAttribute('algn')||pr.getAttribute('algn')==='l')pr.setAttribute('algn','r');
        if(!pr.parentNode)p.append(pr);
      }
      const r=doc.createElementNS(A,'a:r'),props=doc.createElementNS(A,'a:rPr');
      if(previous){
        for(const a of previous.attributes)props.setAttributeNS(a.namespaceURI,a.name,a.value);
        for(const child of previous.children)if(child.localName!=='hlinkClick')props.append(child.cloneNode(true));
      }
      if(size)props.setAttribute('sz',String(size*100));props.setAttribute('lang',language);
      if(link){const l=doc.createElementNS(A,'a:hlinkClick');l.setAttributeNS(R,'r:id',link);props.append(l);}
      r.append(props);const t=doc.createElementNS(A,'a:t');t.textContent=line;r.append(t);p.append(r);body.append(p);
    }
  }
  function relAdd(doc,id,type,target,external=false){
    const r=doc.createElementNS(PK,'Relationship');r.setAttribute('Id',id);r.setAttribute('Type',R+'/'+type);r.setAttribute('Target',target);
    if(external)r.setAttribute('TargetMode','External');doc.documentElement.append(r);
  }
  function freshRel(doc,prefix='rIdLibrary'){
    const ids=new Set(elements(doc,PK,'Relationship').map(r=>r.getAttribute('Id')));
    let i=1;while(ids.has(prefix+i))i++;return prefix+i;
  }
  function contentPart(doc,path,ctype){
    const existing=elements(doc,CT,'Override').find(n=>n.getAttribute('PartName')==='/'+path);
    if(existing)return;
    const el=doc.createElementNS(CT,'Override');el.setAttribute('PartName','/'+path);el.setAttribute('ContentType',kind+ctype+'+xml');doc.documentElement.append(el);
  }
  function addNotes(zip,types,slidePath,relDoc,n,lines,masterPath){
    const notes='ppt/notesSlides/notesSlide'+n+'.xml';
    const noteXml='<p:notes xmlns:p="'+P+'" xmlns:a="'+A+'"><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/><p:sp><p:nvSpPr><p:cNvPr id="2" name="Notes"/><p:cNvSpPr/><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/>'+lines.map(t=>'<a:p><a:r><a:t>'+xmlSafe(t)+'</a:t></a:r></a:p>').join('')+'</p:txBody></p:sp></p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>';
    zip.file(notes,noteXml);
    const nr=parse('<Relationships xmlns="'+PK+'"/>');relAdd(nr,'rId1','slide','../slides/'+slidePath.split('/').pop());relAdd(nr,'rId2','notesMaster','../notesMasters/'+masterPath.split('/').pop());
    zip.file(fileRel(notes),encode(nr));contentPart(types,notes,'notesSlide');
    relAdd(relDoc,freshRel(relDoc),'notesSlide','../notesSlides/notesSlide'+n+'.xml');
  }
  function newTextBox(doc,name,x,y,w,h,box){
    const tree=first(doc,P,'spTree'),id=Math.max(1,...elements(tree,P,'cNvPr').map(n=>Number(n.getAttribute('id'))||0))+1;
    const xml='<p:sp xmlns:p="'+P+'" xmlns:a="'+A+'"><p:nvSpPr><p:cNvPr id="'+id+'" name="'+xmlSafe(name)+'"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x="'+Math.round(x*box.width)+'" y="'+Math.round(y*box.height)+'"/><a:ext cx="'+Math.round(w*box.width)+'" cy="'+Math.round(h*box.height)+'"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr><p:txBody><a:bodyPr wrap="square"/><a:lstStyle/><a:p><a:r><a:rPr><a:solidFill><a:schemeClr val="tx1"/></a:solidFill></a:rPr><a:t/></a:r></a:p></p:txBody></p:sp>';
    const shape=doc.importNode(parse(xml).documentElement,true);tree.append(shape);return shape;
  }
  function actualBody(body,data,rels,locale,box){
    const title=titleShape(body);if(!title)throw Error('The body exemplar needs an editable title placeholder.');
    const all=shapes(body);
    const byIdx=(a,b)=>Number(ph(a)?.getAttribute('idx')||0)-Number(ph(b)?.getAttribute('idx')||0);
    const objects=all.filter(s=>ph(s)&&type(s)==='obj').sort(byIdx);
    const labels=all.filter(s=>ph(s)&&type(s)==='body').sort(byIdx);
    const sourceId=freshRel(rels);relAdd(rels,sourceId,'hyperlink',data.url,true);
    const [evidenceLabel,sourceLabel,pageLabel]=words(locale);
    const cite=data.sourceTitle+' · '+pageLabel+' '+data.page;
    write(title,data.title,{size:data.title.length>88?23:28,language:locale});
    if(objects.length===2&&labels.length===2){
      write(labels[0],evidenceLabel,{size:17,language:locale});write(labels[1],sourceLabel,{size:17,language:locale});
      write(objects[0],data.summary,{size:data.summary.length>310?14:18,language:locale});write(objects[1],cite,{size:15,link:sourceId,language:locale});
    }else{
      const area=objects[0]||labels[0]||newTextBox(body,'Evidence and original source',.08,.28,.84,.6,box);
      write(area,data.summary+'\n\n'+cite,{size:17,language:locale});
      const textFrame=first(area,P,'txBody');
      const last=elements(textFrame,A,'p').at(-1),rp=first(last,A,'rPr');
      const hyperlink=body.createElementNS(A,'a:hlinkClick');hyperlink.setAttributeNS(R,'r:id',sourceId);rp.append(hyperlink);
      for(const other of [...objects,...labels].filter(s=>s!==area))write(other,'');
    }
  }
  async function inspect(file){
    await ensureZip();
    if(!file || typeof file.arrayBuffer!=='function' || !file.name)throw Error('Choose a PowerPoint template file.');
    if(file.size>32*1024*1024||!file.name.toLowerCase().endsWith('.pptx'))throw Error('Choose a .pptx template up to 32 MB.');
    const zip=await window.JSZip.loadAsync(await file.arrayBuffer());
    const entries=Object.values(zip.files);
    const names=entries.map(x=>x.name);
    if(entries.length>10000 || entries.reduce((n,f)=>n+(f._data?.uncompressedSize||0),0)>256*1024*1024)throw Error('This template exceeds the supported decompressed package size.');
    if(names.some(n=>/vbaproject|\/activex\/|\/embeddings\/|\/comments\//i.test(n)))throw Error('Use a three-slide template without macros, comments, ActiveX or embedded packages.');
    const pres=await read(zip,'ppt/presentation.xml'),rels=await read(zip,'ppt/_rels/presentation.xml.rels'),types=await read(zip,'[Content_Types].xml');
    const slideList=first(pres,P,'sldIdLst'),oldIDs=slideList?elements(slideList,P,'sldId'):[];
    if(oldIDs.length!==3)throw Error('Use exactly three exemplar slides in this order: cover, content, closing.');
    const prels=elements(rels,PK,'Relationship');
    const originals=oldIDs.map(n=>{
      const rid=n.getAttributeNS(R,'id'),rel=prels.find(r=>r.getAttribute('Id')===rid);
      if(!rel)throw Error('The template has a broken slide relationship.');
      const path=resolve('ppt/presentation.xml',rel.getAttribute('Target'));
      if(!/^ppt\/slides\/slide\d+\.xml$/.test(path))throw Error('Unsupported slide-part naming.');
      return {node:n,rel,path};
    });
    for(const rec of originals){
      rec.slide=await read(zip,rec.path);rec.rels=await read(zip,fileRel(rec.path));
      if(elements(rec.rels,PK,'Relationship').some(r=>r.getAttribute('Type')===R+'/slide'))throw Error('Remove internal navigation links between template exemplars before importing.');
    }
    if(originals.some(r=>!titleShape(r.slide)))throw Error('Each exemplar needs an editable title: cover, content and closing.');
    return {zip,names,pres,rels,types,slideList,prels,originals};
  }
  async function validate(file){
    const state=await inspect(file);
    return {name:file.name,slides:3,layouts:state.names.filter(n=>/^ppt\/slideLayouts\/slideLayout\d+\.xml$/.test(n)).length,
      cover:true,closing:true,maxBytes:32*1024*1024};
  }
  async function build(file,selected,options={}){
    if(!Array.isArray(selected)||!selected.length||selected.length>40)throw Error('Select between 1 and 40 evidence slides.');
    const clean=value=>String(value??'').replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g,'').trim();
    const slides=selected.map((row,i)=>{
      const title=clean(row.title), summary=clean(row.summary||row.evidence||row.body);
      const url=safeURL(row.sourceUrl||row.url||row.publisherUrl||row.citationUrl);
      const page=Number(row.page??row.originalPage);
      if(!title||!summary||!url||!Number.isInteger(page)||page<1)throw Error('Slide '+(i+1)+' needs a title, evidence, original page and publisher link.');
      return {title,summary,url,page,sourceTitle:clean(row.sourceTitle||row.source||row.publisher||'Source'),
        recordUrl:safeURL(row.recordUrl||row.citationUrl),notes:clean(row.notes),original:clean(row.original)};
    });
    const opts={...options,locale:clean(options.language||options.locale||'en'),title:clean(options.title),
      closingTitle:clean(options.closingTitle),subtitle:clean(options.subtitle)};
    const {zip,names,pres,rels,types,slideList,prels,originals}=await inspect(file);
    const noteMaster=prels.find(r=>r.getAttribute('Type')===R+'/notesMaster');
    const masterPath=noteMaster?resolve('ppt/presentation.xml',noteMaster.getAttribute('Target')):'ppt/notesMasters/notesMaster1.xml';
    if(!noteMaster){
      const theme=names.find(n=>/^ppt\/theme\/theme\d+\.xml$/.test(n));
      if(!theme)throw Error('The template needs a regular PowerPoint theme.');
      const notesMaster='<p:notesMaster xmlns:p="'+P+'" xmlns:a="'+A+'"><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/><p:sp><p:nvSpPr><p:cNvPr id="2" name="Notes body"/><p:cNvSpPr/><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/><a:p/></p:txBody></p:sp></p:spTree></p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/></p:notesMaster>';
      zip.file(masterPath,notesMaster);const nr=parse('<Relationships xmlns="'+PK+'"/>');
      relAdd(nr,'rId1','theme','../theme/'+theme.split('/').pop());zip.file(fileRel(masterPath),encode(nr));contentPart(types,masterPath,'notesMaster');
      const masterId=freshRel(rels);relAdd(rels,masterId,'notesMaster','notesMasters/notesMaster1.xml');
      const list=pres.createElementNS(P,'p:notesMasterIdLst'),member=pres.createElementNS(P,'p:notesMasterId');member.setAttributeNS(R,'r:id',masterId);list.append(member);
      pres.documentElement.insertBefore(list,first(pres,P,'handoutMasterIdLst')||slideList);
    }
    if(!/^ppt\/notesMasters\/[^/]+\.xml$/.test(masterPath)||!zip.file(masterPath))throw Error('The template has an unsupported notes master.');
    const size=first(pres,P,'sldSz');const box={width:Number(size?.getAttribute('cx')),height:Number(size?.getAttribute('cy'))};
    if(!box.width||!box.height)throw Error('The presentation is missing its slide size.');
    for(const f of names.filter(n=>/^ppt\/notesSlides\//.test(n)))zip.remove(f);
    for(const el of elements(types,CT,'Override'))if(/^\/ppt\/notesSlides\//.test(el.getAttribute('PartName')))el.remove();
    for(const rec of originals){
      rec.node.remove();rec.rel.remove();zip.remove(rec.path);zip.remove(fileRel(rec.path));
      for(const el of elements(types,CT,'Override'))if(el.getAttribute('PartName')==='/'+rec.path)el.remove();
      for(const nr of elements(rec.rels,PK,'Relationship'))if(nr.getAttribute('Type')===R+'/notesSlide')nr.remove();
    }
    for(const node of [...elements(pres,P,'custShowLst'),...Array.from(pres.getElementsByTagNameNS('*','sectionLst'))])node.remove();
    const titleText=opts.title||slides[0].title;
    const wanted=[...(opts.cover?[{role:'cover',ex:0}]:[]),...slides.map(record=>({role:'body',ex:1,record})),...(opts.closing?[{role:'closing',ex:2}]:[])];
    for(const [i,item] of wanted.entries()){
      const nr=i+1,rec=originals[item.ex],slide=rec.slide.cloneNode(true),sr=rec.rels.cloneNode(true);
      const target='ppt/slides/slide'+nr+'.xml';
      let notes=[];
      if(item.role==='cover'){
        write(titleShape(slide),titleText,{language:opts.locale});
        for(const shape of shapes(slide)){
          if(named(shape)==='presentation subtitle'||(ph(shape)&&type(shape)==='subTitle'))write(shape,opts.subtitle||'',{language:opts.locale});
          if(['presenter','webinar'].includes(named(shape)))write(shape,'');
        }
        notes=[titleText];
      }else if(item.role==='closing'){
        const endTitle=opts.closingTitle||words(opts.locale)[3];
        write(titleShape(slide),endTitle,{language:opts.locale});notes=[endTitle];
      }else{
        const d=item.record;actualBody(slide,d,sr,opts.locale,box);
        notes=[d.title,d.notes,d.summary,d.sourceTitle+' · '+words(opts.locale)[2]+' '+d.page,d.url,d.recordUrl].filter(Boolean);
        notes=[...new Set(notes)];
        if(opts.translated)notes.push((opts.reviewed?'User-reviewed translation (':'User-supplied translation (')+opts.locale+'). Original English summary: '+d.original);
      }
      addNotes(zip,types,target,sr,nr,notes,masterPath);
      zip.file(target,encode(slide));zip.file(fileRel(target),encode(sr));contentPart(types,target,'slide');
      const relation=freshRel(rels);relAdd(rels,relation,'slide','slides/slide'+nr+'.xml');
      const sid=pres.createElementNS(P,'p:sldId');sid.setAttribute('id',String(255+nr));sid.setAttributeNS(R,'r:id',relation);slideList.append(sid);
    }
    zip.file('ppt/presentation.xml',encode(pres));zip.file('ppt/_rels/presentation.xml.rels',encode(rels));zip.file('[Content_Types].xml',encode(types));
    return zip.generateAsync({type:'blob',compression:'DEFLATE',mimeType:'application/vnd.openxmlformats-officedocument.presentationml.presentation'});
  }
  window.StudioTemplates=Object.freeze({validate,build});
})();
