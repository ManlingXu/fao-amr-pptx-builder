/* Render our exported PowerPoint package locally, including the selected master.
   Coordinates, pictures, text, notes references and run styles come from the ZIP. */
(() => {
  'use strict';
  const SVG='http://www.w3.org/2000/svg',HTML='http://www.w3.org/1999/xhtml',R='http://schemas.openxmlformats.org/officeDocument/2006/relationships';
  const children=(node,name)=>Array.from(node?.children||[]).filter(x=>x.localName===name);
  const child=(node,name)=>children(node,name)[0];
  const named=(n,s)=>n?.getElementsByTagNameNS('*',s)?.[0];
  const value=(node,attr,def=0)=>Number(node?.getAttribute(attr)??def);
  const svg=(tag,atts={})=>{
    const node=document.createElementNS(SVG,tag);
    for(const [key,val] of Object.entries(atts))node.setAttribute(key,val);
    return node;
  };
  const point=x=>x/12700;
  const resolve=(path,target)=>new URL(target,'https://package.invalid/'+path).pathname.slice(1);
  const relFile=path=>path.replace(/([^/]+)$/,'_rels/$1.rels');
  const schemeDefault={tx1:'1F2833',bg1:'FFFFFF',dk1:'000000',lt1:'FFFFFF',accent1:'176E70',hlink:'174B78'};
  function color(fill,colors,fallback){
    const node=fill?.firstElementChild;
    if(!node)return fallback;
    const val=node.getAttribute('val');
    if(node.localName==='schemeClr')return colors[val]?'#'+colors[val]:fallback;
    const code=node.localName==='sysClr'?node.getAttribute('lastClr'):val;
    return /^[a-f\d]{6}$/i.test(code)?'#'+code:fallback;
  }
  async function open(url) {
    const response=await fetch(url);if(!response.ok)throw Error('This PowerPoint file could not be opened.');
    const Zip=await window.StudioTemplates.ensureZip(), zip=await Zip.loadAsync(await response.arrayBuffer());
    const xmls=new Map(),relations=new Map(),media=new Map();
    let closed=false;
    function xml(path){
      if(!xmls.has(path))xmls.set(path,(async()=>{
        const part=zip.file(path);if(!part)return null;
        return new DOMParser().parseFromString(await part.async('string'),'application/xml').documentElement;
      })());
      return xmls.get(path);
    }
    async function rels(path){
      if(!relations.has(path))relations.set(path,(async()=>{
        const rs=await xml(relFile(path));
        return Array.from(rs?.children||[]).map(r=>({id:r.getAttribute('Id'),type:r.getAttribute('Type').split('/').at(-1),external:r.getAttribute('TargetMode')==='External',target:r.getAttribute('Target')}))
          .map(r=>({...r,path:r.external?r.target:resolve(path,r.target)}));
      })());
      return relations.get(path);
    }
    async function imageHref(path){
      if(!media.has(path))media.set(path,(async()=>{
        const file=zip.file(path);if(!file)return '';
        const bytes=await file.async('uint8array');
        const ext=path.split('.').at(-1).toLowerCase(), type=({png:'image/png',jpg:'image/jpeg',jpeg:'image/jpeg',svg:'image/svg+xml',gif:'image/gif',webp:'image/webp'})[ext];
        if(closed||!type)return '';
        return URL.createObjectURL(new Blob([bytes],{type}));
      })());return media.get(path);
    }
    const pp='ppt/presentation.xml',pres=await xml(pp),pr=await rels(pp),sz=child(pres,'sldSz');
    const width=point(value(sz,'cx')),height=point(value(sz,'cy'));
    const paths=children(child(pres,'sldIdLst'),'sldId').map(n=>pr.find(r=>r.id===n.getAttributeNS(R,'id'))?.path);
    if(!width||!height||!paths.length||paths.some(p=>!p))throw Error('PowerPoint has no readable slide sequence.');
    async function render(path,position) {
      const slide=await xml(path),srels=await rels(path),lp=srels.find(r=>r.type==='slideLayout')?.path;
      const layout=lp&&await xml(lp),lr=lp?await rels(lp):[],mp=lr.find(r=>r.type==='slideMaster')?.path;
      const master=mp&&await xml(mp),mr=mp?await rels(mp):[],theme=mr.find(r=>r.type==='theme')?.path;
      const scheme=named(theme&&await xml(theme),'clrScheme'), colors={...schemeDefault};
      for(const el of Array.from(scheme?.children||[])){
        const c=el.firstElementChild;if(c)colors[el.localName]=c.getAttribute('lastClr')||c.getAttribute('val');
      }
      const map=named(master,'clrMap');
      for(const key of ['tx1','tx2','bg1','bg2'])colors[key]=colors[map?.getAttribute(key)||({tx1:'dk1',tx2:'dk2',bg1:'lt1',bg2:'lt2'})[key]]||colors[key];
      const paper=svg('svg',{viewBox:'0 0 '+width+' '+height,role:'img','aria-label':'Slide '+position,xmlns:SVG});
      paper.classList.add('review-paper');
      paper.append(svg('rect',{width,height,fill:'#fff'}));
      async function picture(blipFill,x,y,w,h,rs,container){
        const b=named(blipFill,'blip'), target=rs.find(r=>r.id===b?.getAttributeNS(R,'embed')&&!r.external)?.path;
        if(!target)return;
        const href=await imageHref(target);if(!href)return;
        const crop=child(blipFill,'srcRect'),left=value(crop,'l')/100000,top=value(crop,'t')/100000,right=value(crop,'r')/100000,bottom=value(crop,'b')/100000;
        const clip=svg('svg',{x,y,width:w,height:h,viewBox:[left,top,Math.max(.001,1-left-right),Math.max(.001,1-top-bottom)].join(' '),preserveAspectRatio:'none',overflow:'hidden'});
        clip.append(svg('image',{href,x:0,y:0,width:1,height:1,preserveAspectRatio:'none'}));container.append(clip);
      }
      async function paintTree(tree,rs,container,inherited){
        for(const shape of Array.from(tree?.children||[])){
          if(inherited&&named(shape,'ph'))continue;
          const tag=shape.localName,sp=child(shape,tag==='grpSp'?'grpSpPr':'spPr'),xf=child(sp,'xfrm');
          const off=child(xf,'off'),ext=child(xf,'ext');
          if(!off||!ext)continue;
          const x=point(value(off,'x')),y=point(value(off,'y')),w=point(value(ext,'cx')),h=point(value(ext,'cy'));
          const grp=svg('g');container.append(grp);
          const rotation=value(xf,'rot')/60000;if(rotation)grp.setAttribute('transform','rotate('+rotation+' '+(x+w/2)+' '+(y+h/2)+')');
          if(tag==='grpSp'){
            const co=child(xf,'chOff'),ce=child(xf,'chExt'),inner=svg('g',{transform:'translate('+x+' '+y+') scale('+(w/(point(value(ce,'cx'))||w))+' '+(h/(point(value(ce,'cy'))||h))+') translate('+(-point(value(co,'x')))+' '+(-point(value(co,'y')))+')'});
            grp.append(inner);await paintTree(shape,rs,inner,inherited);continue;
          }
          if(tag==='pic'){await picture(child(shape,'blipFill'),x,y,w,h,rs,grp);continue;}
          if(tag!=='sp'&&tag!=='cxnSp')continue;
          const fill=color(child(sp,'solidFill'),colors,null),ln=child(sp,'ln'),stroke=color(child(ln,'solidFill'),colors,null);
          if(fill)grp.append(svg('rect',{x,y,width:w,height:h,fill}));
          if(stroke)grp.append(svg('line',{x1:x,y1:y,x2:x+w,y2:y+h,stroke,'stroke-width':point(value(ln,'w',12700))}));
          if(child(sp,'blipFill'))await picture(child(sp,'blipFill'),x,y,w,h,rs,grp);
          const tx=child(shape,'txBody');if(!tx)continue;
          const bp=child(tx,'bodyPr'), padx=point(value(bp,'lIns',91440)),pady=point(value(bp,'tIns',45720));
          const box=svg('foreignObject',{x:x+padx,y:y+pady,width:Math.max(1,w-padx-point(value(bp,'rIns',91440))),height:Math.max(1,h-pady+2),overflow:'visible'});
          const outer=document.createElementNS(HTML,'div');outer.style.cssText='font-family:Arial,sans-serif;line-height:1.16;overflow-wrap:break-word;white-space:pre-wrap;';
          for(const par of children(tx,'p')){
            const line=document.createElementNS(HTML,'div'),pPr=child(par,'pPr');
            if(pPr?.getAttribute('rtl')==='1')line.dir='rtl';
            const align=pPr?.getAttribute('algn');if(align)line.style.textAlign=({ctr:'center',r:'right',l:'left'})[align]||'start';
            for(const run of Array.from(par.children)){
              if(run.localName==='br'){line.append(document.createElementNS(HTML,'br'));continue;}
              if(run.localName!=='r'&&run.localName!=='fld')continue;
              const rp=child(run,'rPr'),span=document.createElementNS(HTML,'span');
              span.textContent=child(run,'t')?.textContent||'';
              span.style.fontSize=(value(rp,'sz',1800)/100)+'px';span.style.fontWeight=rp?.getAttribute('b')==='1'?'700':'400';
              span.style.color=color(child(rp,'solidFill'),colors,'#'+colors.tx1);
              if(child(rp,'hlinkClick')){span.style.textDecoration='underline';span.style.color='#'+(colors.hlink||'174B78');}
              line.append(span);
            }
            if(line.textContent)outer.append(line);
          }
          box.append(outer);grp.append(box);
        }
      }
      const layers=[[master,mr],[layout,lr],[slide,srels]].filter(([l])=>l);
      for(const [layer,rs] of [...layers].reverse()){
        const bg=child(child(layer,'cSld'),'bg');if(!bg)continue;
        const bgPr=child(bg,'bgPr'),fg=color(child(bgPr,'solidFill'),colors,null)||color(child(bg,'bgRef'),colors,null);
        if(fg)paper.append(svg('rect',{width,height,fill:fg}));
        if(child(bgPr,'blipFill'))await picture(child(bgPr,'blipFill'),0,0,width,height,rs,paper);
        break;
      }
      for(const [layer,rs] of layers){
        if(layer===master&&(slide.getAttribute('showMasterSp')==='0'||layout?.getAttribute('showMasterSp')==='0'))continue;
        await paintTree(child(child(layer,'cSld'),'spTree'),rs,paper,layer!==slide);
      }
      const list=Array.from(named(slide,'spTree')?.children||[]).filter(el=>el.localName==='sp');
      const titleShape=list.find(x=>named(x,'cNvPr')?.getAttribute('name')==='Presentation title')||list.find(x=>named(x,'t'));
      const title=named(titleShape,'t')?.textContent||'Slide '+position;
      const sourceLink=srels.find(r=>r.external&&r.type==='hyperlink'&&/^https?:\/\//.test(r.target))?.target;
      return {paper,title,sourceLink};
    }
    return {count:paths.length,render:i=>render(paths[i],i+1),close:()=>{closed=true;for(const v of media.values())v.then(url=>{if(url)URL.revokeObjectURL(url);}).catch(()=>{});}};
  }
  window.DeckReader={open};
})();
