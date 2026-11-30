/* Build an editable deck from PowerPoint design parts inside the browser. */
(() => {
  const P='http://schemas.openxmlformats.org/presentationml/2006/main';
  const A='http://schemas.openxmlformats.org/drawingml/2006/main';
  const R='http://schemas.openxmlformats.org/officeDocument/2006/relationships';
  const PK='http://schemas.openxmlformats.org/package/2006/relationships';
  const CT='http://schemas.openxmlformats.org/package/2006/content-types';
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
    en:['Evidence','Original source','Original slide','Thank you','Primary source','Additional reference'],
    zh:['证据摘要','原始来源','原始页码','谢谢','主要来源','补充参考'],
    fr:['Éléments probants','Source originale','Diapositive originale','Merci','Source principale','Référence complémentaire'],
    es:['Evidencia','Fuente original','Diapositiva original','Gracias','Fuente principal','Referencia adicional'],
    ar:['الأدلة','المصدر الأصلي','الشريحة الأصلية','شكراً لكم','المصدر الرئيسي','مرجع إضافي']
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
  const groupFrame='<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>';
  const relationships=()=>parse('<Relationships xmlns="'+PK+'"/>');
  const slideMime=kind+'presentation.main+xml';
  const templateMime=kind+'template.main+xml';
  const fileTypes=['slideMaster','slideLayout','theme','themeOverride','image','font'];
  const cached=new WeakMap();
  async function inspect(file){
    if(!file || typeof file.arrayBuffer!=='function' || !/\.p(?:ptx|otx)$/i.test(file.name) || file.size<1 || file.size>32*1024*1024)
      throw Error('Choose a .pptx or .potx file up to 32 MB.');
    if(cached.has(file))return cached.get(file);
    const Zip=await ensureZip(), source=await Zip.loadAsync(await file.arrayBuffer()), names=Object.keys(source.files);
    if(names.length>10000||Object.values(source.files).reduce((n,f)=>n+(f._data?.uncompressedSize||0),0)>256*1024*1024)
      throw Error('The expanded PowerPoint package is too large.');
    const types=await read(source,'[Content_Types].xml'), doc=await read(source,'ppt/presentation.xml');
    const mime=elements(types,CT,'Override').find(el=>el.getAttribute('PartName')==='/ppt/presentation.xml')?.getAttribute('ContentType');
    if(![slideMime,templateMime].includes(mime))throw Error('Choose a standard, macro-free .pptx or .potx.');
    const relDoc=await read(source,'ppt/_rels/presentation.xml.rels');
    const entries=elements(relDoc,PK,'Relationship');
    const byType=t=>entries.filter(r=>r.getAttribute('Type')===R+'/'+t);
    const masters=byType('slideMaster').map(r=>resolve('ppt/presentation.xml',r.getAttribute('Target')));
    const size=first(doc,P,'sldSz'),box={width:Number(size?.getAttribute('cx')),height:Number(size?.getAttribute('cy'))};
    if(!masters.length||!box.width||!box.height)throw Error('The PowerPoint needs a slide master, a layout and a valid slide size.');
    const layouts=[];
    for(const master of masters){
      const rels=await read(source,fileRel(master));
      for(const r of elements(rels,PK,'Relationship').filter(r=>r.getAttribute('Type')===R+'/slideLayout')){
        const layoutPath=resolve(master,r.getAttribute('Target')), layout=await read(source,layoutPath);
        const placeholders=shapes(layout).filter(s=>ph(s)), hasTitle=placeholders.some(s=>['title','ctrTitle'].includes(type(s)));
        const hasContent=placeholders.some(s=>['body','obj'].includes(type(s)));
        const name=(first(layout,P,'cSld')?.getAttribute('name')||'').toLowerCase();
        const score=Number(hasTitle)*12+Number(hasContent)*12+Number(/title and content|标题和内容/i.test(name))*12+
          Number(['obj','tx'].includes(layout.documentElement.getAttribute('type')))*5-Number(/cover|closing|thank you|封面|结束/.test(name))*12;
        layouts.push({layoutPath,layout,score});
      }
    }
    if(!layouts.length)throw Error('The source contains no usable PowerPoint slide layouts.');
    const layoutsByPath=new Map(layouts.map(l=>[l.layoutPath,l]));
    // Read relationship references, never copy any user slide or notes into the destination.
    const used=new Map();
    for(const rel of byType('slide')){
      const path=resolve('ppt/presentation.xml',rel.getAttribute('Target'));
      if(!source.file(fileRel(path)))continue;
      const rels=await read(source,fileRel(path));
      const lr=elements(rels,PK,'Relationship').find(r=>r.getAttribute('Type')===R+'/slideLayout');
      if(!lr)continue;
      const lp=resolve(path,lr.getAttribute('Target'));
      if(!layoutsByPath.has(lp))continue;
      const ex=used.get(lp)||{count:0,path,rels};
      ex.count++;used.set(lp,ex);
    }
    for(const l of layouts)if(used.has(l.layoutPath))l.score+=6;
    layouts.sort((a,b)=>b.score-a.score || (used.get(b.layoutPath)?.count||0)-(used.get(a.layoutPath)?.count||0));
    const selected=layouts[0];
    const state={Zip,source,types,doc,masters,size,box,selected,exemplar:used.get(selected.layoutPath),originalCount:byType('slide').length,layouts:layouts.length};
    cached.set(file,state);return state;
  }
  async function validate(file){
    const s=await inspect(file);
    return {name:file.name,slides:s.originalCount,layouts:s.layouts,masters:s.masters.length,cover:true,closing:true,maxBytes:32*1024*1024};
  }
  function addContent(types,sourceTypes,path){
    const part=elements(sourceTypes,CT,'Override').find(n=>n.getAttribute('PartName')==='/'+path);
    if(part){types.documentElement.append(types.importNode(part,true));return;}
    const ext=path.split('.').pop().toLowerCase();
    if(elements(types,CT,'Default').some(n=>n.getAttribute('Extension')===ext))return;
    const value=elements(sourceTypes,CT,'Default').find(n=>n.getAttribute('Extension').toLowerCase()===ext);
    if(!value)throw Error('The template contains an untyped design asset.');
    types.documentElement.append(types.importNode(value,true));
  }
  async function copyDesign(state,zip,types){
    const seen=new Set();
    async function copy(path){
      if(seen.has(path))return;
      const part=state.source.file(path);
      if(!part||!/^ppt\/(?:slideMasters|slideLayouts|theme|media|fonts)\//.test(path))throw Error('The template references an unsupported design asset.');
      seen.add(path);addContent(types,state.types,path);
      let bytes=await part.async('uint8array');
      const rp=fileRel(path),rels=state.source.file(rp);
      if(rels){
        const doc=await read(state.source,rp),removed=new Set();
        for(const r of elements(doc,PK,'Relationship')){
          const kind=r.getAttribute('Type').split('/').pop();
          if(r.getAttribute('TargetMode')==='External'||!fileTypes.includes(kind)){removed.add(r.getAttribute('Id'));r.remove();continue;}
          await copy(resolve(path,r.getAttribute('Target')));
        }
        if(removed.size&&path.endsWith('.xml')){
          const original=parse(new TextDecoder().decode(bytes));
          for(const el of original.getElementsByTagName('*'))for(const a of [...el.attributes]){
            if(a.namespaceURI===R&&removed.has(a.value))el.removeAttributeNS(R,a.localName);
          }
          bytes=encode(original);
        }
        zip.file(rp,encode(doc));
      }
      zip.file(path,bytes);
    }
    for(const m of state.masters)await copy(m);
    return copy;
  }
  function placeholder(slide,source){
    const tree=first(slide,P,'spTree'),id=elements(tree,P,'cNvPr').length+1;
    const shape=parse('<p:sp xmlns:p="'+P+'" xmlns:a="'+A+'"><p:nvSpPr><p:cNvPr id="'+id+'" name="Text"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/><a:p/></p:txBody></p:sp>').documentElement;
    first(shape,P,'nvPr').append(shape.ownerDocument.importNode(ph(source),true));
    const item=slide.importNode(shape,true);tree.append(item);return item;
  }
  function emptySlide(){return parse('<p:sld xmlns:p="'+P+'" xmlns:a="'+A+'" xmlns:r="'+R+'"><p:cSld><p:spTree>'+groupFrame+'</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>');}
  function nativeFill(color){
    const type=/^[A-F0-9]{6}$/i.test(color)?'srgbClr':'schemeClr';
    return '<a:solidFill><a:'+type+' val="'+xmlSafe(color)+'"/></a:solidFill>';
  }
  let figureCatalog;
  function loadFigureCatalog() {
    if (!figureCatalog) {
      figureCatalog = fetch(new URL('figures/catalog.json',scriptBase)).then(response => {
        if (!response.ok) throw Error('The publisher figure catalogue could not be opened. Please retry.');
        return response.json();
      }).catch(error => { figureCatalog = null; throw error; });
    }
    return figureCatalog;
  }
  const figureBytes=new Map();
  function loadFigure(path){
    if(!figureBytes.has(path)){
      figureBytes.set(path,fetch(new URL(path,scriptBase)).then(response=>{
        if(!response.ok)throw Error('The original figure could not be loaded. Please retry.');
        return response.arrayBuffer();
      }).catch(err=>{figureBytes.delete(path);throw err;}));
    }
    return figureBytes.get(path);
  }
  async function paintParts(slide,rels,zip,types,spec,box,lang){
    const tree=first(slide,P,'spTree');
    let id=Math.max(1,...elements(tree,P,'cNvPr').map(el=>+el.getAttribute('id')||0));
    for(const part of spec){
      const nv='<p:cNvPr id="'+(++id)+'" name="'+xmlSafe(part.name)+'"/>';
      const frame='<a:xfrm><a:off x="'+Math.round(box.width*part.x)+'" y="'+Math.round(box.height*part.y)+'"/><a:ext cx="'+Math.round(box.width*part.w)+'" cy="'+Math.round(box.height*part.h)+'"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom>';
      let markup;
      if(part.type==='image'){
        const name='brief-'+part.src.split('/').slice(-2).join('-');
        const path='ppt/media/'+name;
        if(!zip.file(path))zip.file(path,await loadFigure(part.src));
        if(!elements(types,CT,'Default').some(el=>el.getAttribute('Extension')==='png')){
          const t=types.createElementNS(CT,'Default');t.setAttribute('Extension','png');t.setAttribute('ContentType','image/png');types.documentElement.append(t);
        }
        const rid=freshRel(rels);relAdd(rels,rid,'image','/'+path);
        markup='<p:pic><p:nvPicPr>'+nv+'<p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr><p:blipFill><a:blip r:embed="'+rid+'"/><a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr>'+frame+'</p:spPr></p:pic>';
      }else{
        let body='';
        if(part.type==='text'){
          let click='';
          if(safeURL(part.link)){
            const rid=freshRel(rels);relAdd(rels,rid,'hyperlink',part.link,true);click='<a:hlinkClick r:id="'+rid+'"/>';
          }
          const font='<a:latin typeface="Arial"/><a:ea typeface="Microsoft YaHei"/><a:cs typeface="Arial"/>';
          const lines=String(part.txt).split(/\r?\n/).map(line=>'<a:p><a:pPr'+(/^ar/.test(lang)?' rtl="1" algn="r"':'')+'><a:buNone/></a:pPr><a:r><a:rPr lang="'+xmlSafe(lang)+'" sz="'+part.pt*100+'" b="'+Number(part.bold)+'">'+nativeFill(part.color)+font+click+'</a:rPr><a:t>'+xmlSafe(line)+'</a:t></a:r></a:p>').join('');
          body='<p:txBody><a:bodyPr lIns="0" tIns="0" rIns="0" bIns="0" wrap="square" anchor="t"><a:spAutoFit/></a:bodyPr><a:lstStyle/>'+lines+'</p:txBody>';
        }
        const fill=part.type==='rect'?nativeFill(part.color):'<a:noFill/>';
        markup='<p:sp><p:nvSpPr>'+nv+'<p:cNvSpPr'+(part.type==='text'?' txBox="1"':'')+'/><p:nvPr/></p:nvSpPr><p:spPr>'+frame+fill+'<a:ln><a:noFill/></a:ln></p:spPr>'+body+'</p:sp>';
      }
      const wrapper=parse('<p:spTree xmlns:p="'+P+'" xmlns:a="'+A+'" xmlns:r="'+R+'">'+markup+'</p:spTree>');
      tree.append(slide.importNode(wrapper.documentElement.firstElementChild,true));
    }
  }
  async function branding(state,slide,rels,copy){
    if(!state.exemplar)return;
    const ex=state.exemplar,original=await read(state.source,ex.path),tree=first(slide,P,'spTree');
    const bg=first(original,P,'bg');
    // A slide-level picture is retained only when explicitly named as a logo or wordmark.
    const logos=elements(original,P,'pic').filter(pic=>/\b(?:logo|wordmark)\b|标志|徽标/i.test(named(pic)+' '+(first(pic,P,'cNvPr')?.getAttribute('descr')||'')));
    for(const item of [bg,...logos].filter(Boolean)){
      const clone=slide.importNode(item,true);
      for(const el of [clone,...clone.getElementsByTagName('*')])for(const a of [...el.attributes]){
        if(a.namespaceURI!==R)continue;
        const rel=elements(ex.rels,PK,'Relationship').find(r=>r.getAttribute('Id')===a.value);
        if(!rel||rel.getAttribute('Type')!==R+'/image'||rel.getAttribute('TargetMode')==='External'){el.removeAttributeNS(R,a.localName);continue;}
        const path=resolve(ex.path,rel.getAttribute('Target'));await copy(path);
        const rid=freshRel(rels);relAdd(rels,rid,'image','/'+path);el.setAttributeNS(R,a.name,rid);
      }
      if(item===bg)first(slide,P,'cSld').insertBefore(clone,tree);
      else {first(clone,P,'cNvPr').setAttribute('id',String(elements(tree,P,'cNvPr').length+1));tree.append(clone);}
    }
  }
  async function build(file,selected,options={}){
    if(!Array.isArray(selected)||!selected.length||selected.length>40)throw Error('Select between 1 and 40 evidence slides.');
    const s=await inspect(file),zip=new s.Zip(), presPath='ppt/presentation.xml';
    const types=parse('<Types xmlns="'+CT+'"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/></Types>');
    const pres=parse('<p:presentation xmlns:p="'+P+'" xmlns:r="'+R+'"><p:sldMasterIdLst/><p:notesMasterIdLst/><p:sldIdLst/></p:presentation>');
    const pr=relationships(),root=relationships();
    relAdd(root,'rId1','officeDocument',presPath);zip.file('_rels/.rels',encode(root));contentPart(types,presPath,'presentation.main');
    const copy=await copyDesign(s,zip,types);
    const appendID=(parent,kind,rid,id)=>{
      const elem=pres.createElementNS(P,'p:'+kind);elem.setAttributeNS(R,'r:id',rid);if(id)elem.setAttribute('id',id);
      first(pres,P,parent).append(elem);
    };
    const ids=elements(first(s.doc,P,'sldMasterIdLst'),P,'sldMasterId');
    for(const [i,m] of s.masters.entries()){
      const rid=freshRel(pr);relAdd(pr,rid,'slideMaster','/'+m);appendID('sldMasterIdLst','sldMasterId',rid,ids[i]?.getAttribute('id')||String(2147483648+i));
    }
    const noteMaster='ppt/notesMasters/notesMaster1.xml', mr=relationships();
    const firstMasterRels=await read(s.source,fileRel(s.masters[0]));
    const theme=elements(firstMasterRels,PK,'Relationship').find(r=>r.getAttribute('Type')===R+'/theme');
    if(!theme)throw Error('The first slide master has no PowerPoint theme.');
    relAdd(mr,'rId1','theme','/'+resolve(s.masters[0],theme.getAttribute('Target')));
    const notesXml='<p:notesMaster xmlns:p="'+P+'" xmlns:a="'+A+'"><p:cSld><p:spTree>'+groupFrame+'</p:spTree></p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/></p:notesMaster>';
    zip.file(noteMaster,notesXml);zip.file(fileRel(noteMaster),encode(mr));contentPart(types,noteMaster,'notesMaster');
    const nr=freshRel(pr);relAdd(pr,nr,'notesMaster','/'+noteMaster);appendID('notesMasterIdLst','notesMasterId',nr);
    pres.documentElement.append(pres.importNode(s.size,true));
    const notesSize=first(s.doc,P,'notesSz')||parse('<p:notesSz xmlns:p="'+P+'" cx="6858000" cy="9144000"/>').documentElement;pres.documentElement.append(pres.importNode(notesSize,true));
    const clean=v=>String(v??'').replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g,'').trim();
    const lang=clean(options.language||options.locale||'en');
    const figureIndex=window.BriefLayout?await loadFigureCatalog():{};
    const rows=selected.map((r,i)=>{
      const {primaryReference,supportingReferences}=window.SlideSources?.rolesFor(r)||{primaryReference:r,supportingReferences:[]};
      const primary=primaryReference||r;
      const d={sourceId:clean(primary.sourceId),title:clean(r.title),summary:clean(r.summary||r.evidence||r.body),
        url:safeURL(primary.sourceUrl||primary.url||primary.publisherUrl||r.publisherUrl),
        page:Number(primary.page??primary.originalPage),sourceTitle:clean(primary.sourceTitle||primary.source||r.publisher||'Source'),
        recordUrl:safeURL(primary.citationUrl||primary.recordUrl),publisherUrl:safeURL(primary.publisherUrl),
        archiveMember:clean(primary.archiveMember),notes:clean(r.notes),supportingReferences:[],
        shortSourceTitle:figureIndex[primary.sourceId]?.shortTitle,
        publisherFigure:r.comparison && supportingReferences.length ? null : window.BriefLayout?.figureFor(primary,figureIndex)};
      for(const ref of supportingReferences){
        const label=[words(lang)[5],clean(ref.sourceTitle||ref.source||ref.sourceId),words(lang)[2]+' '+ref.page].filter(Boolean).join(' · ');
        d.supportingReferences.push(label,safeURL(ref.citationUrl||ref.sourceUrl||ref.url));
      }
      if(!d.title||!d.summary||!d.url||!Number.isInteger(d.page)||d.page<1)throw Error('Slide '+(i+1)+' needs checked text, an original page number and a source link.');
      if(r.comparison)d.comparison=r.comparison;
      return d;
    });
    const layout=s.selected,items=[...(options.cover?[{title:clean(options.title)||rows[0].title}]:[]),...rows,...(options.closing?[{title:clean(options.closingTitle)||words(lang)[3]}]:[])];
    for(const [index,d] of items.entries()){
      const slide=emptySlide(),sr=relationships(),n=index+1,path='ppt/slides/slide'+n+'.xml';
      relAdd(sr,'rIdLayout','slideLayout','/'+layout.layoutPath);await branding(s,slide,sr,copy);
      if(window.BriefLayout){
        const parts=window.BriefLayout.compose({...d,citationUrl:d.recordUrl},s.box,options,index,items.length);
        await paintParts(slide,sr,zip,types,parts,s.box,lang);
      }else{
      const phs=shapes(layout.layout).filter(s=>ph(s));
      let title=phs.find(x=>['title','ctrTitle'].includes(type(x)));
      title=title?placeholder(slide,title):newTextBox(slide,'Presentation title',.07,.08,.86,.18,s.box);
      write(title,d.title,{size:d.title.length>88?23:28,language:lang});
      if(d.summary){
        const base=phs.find(x=>['body','obj'].includes(type(x)));
        const box=base?placeholder(slide,base):newTextBox(slide,'Evidence',.08,.30,.84,.54,s.box);
        write(box,d.summary+'\n\n'+d.sourceTitle+' · '+words(lang)[2]+' '+d.page,{size:d.summary.length>360?15:18,language:lang});
        const rp=first(elements(first(box,P,'txBody'),A,'p').at(-1),A,'rPr');
        const rid=freshRel(sr);relAdd(sr,rid,'hyperlink',d.url,true);
        const link=slide.createElementNS(A,'a:hlinkClick');link.setAttributeNS(R,'r:id',rid);rp.append(link);
      }
      }
      if(d.url&&!elements(sr,PK,'Relationship').some(r=>r.getAttribute('Target')===d.url))relAdd(sr,freshRel(sr),'hyperlink',d.url,true);
      addNotes(zip,types,path,sr,n,[...new Set([d.title,d.notes,d.summary,d.page?words(lang)[4]+' · '+d.sourceTitle+' · '+words(lang)[2]+' '+d.page:'',d.url,d.archiveMember,d.publisherUrl,d.recordUrl,
        d.publisherFigure && ('Figure cropped from original slide '+d.page+'. '+d.publisherFigure.attribution),
        d.publisherFigure?.licenseUrl,...(d.supportingReferences||[])].filter(Boolean))],noteMaster);
      zip.file(path,encode(slide));zip.file(fileRel(path),encode(sr));contentPart(types,path,'slide');
      const rid=freshRel(pr);relAdd(pr,rid,'slide', '/'+path);appendID('sldIdLst','sldId',rid,String(255+n));
    }
    zip.file(presPath,encode(pres));zip.file(fileRel(presPath),encode(pr));zip.file('[Content_Types].xml',encode(types));
    return zip.generateAsync({type:'blob',compression:'DEFLATE',mimeType:kind+'presentation'});
  }
  let bundled;
  function nsa(){
    if(!bundled)bundled=fetch(new URL('templates/nsa.pptx',scriptBase),{credentials:'same-origin'}).then(async response=>{
      if(!response.ok)throw Error('The NSA template is unavailable. Retry or upload your own PowerPoint.');
      const file=new File([await response.blob()],'NSA.pptx');await inspect(file);return file;
    }).catch(e=>{bundled=null;throw e;});
    return bundled;
  }
  let briefing;
  function builtin(choice){
    if(choice!=='briefing')return nsa();
    if(!briefing)briefing=fetch(new URL('templates/briefing.pptx',scriptBase)).then(async response=>{
      if(!response.ok)throw Error('The briefing layout could not be opened. Retry.');
      return new File([await response.blob()],'Briefing.pptx');
    }).catch(error=>{briefing=null;throw error;});
    return briefing;
  }
  window.StudioTemplates=Object.freeze({validate,build,nsa,builtin,ensureZip});
})();
