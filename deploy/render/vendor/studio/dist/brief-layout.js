/* The export and the review screen share the PowerPoint's own slide objects.
   Artwork is indexed by publisher deck AND slide number to prevent a cross-source match. */
(() => {
  'use strict';
  function figureFor(primary, catalog) {
    if (!primary || !Number.isInteger(primary.page) || !Object.hasOwn(catalog, primary.sourceId)) return null;
    const deck = catalog[primary.sourceId], page = deck.pages[primary.page];
    if (!page || (primary.sourceSha256 && primary.sourceSha256 !== deck.sourceSha256) ||
        (primary.slideXmlSha256 && primary.slideXmlSha256 !== page.slideXmlSha256)) return null;
    return {kind:page.kind, width:page.width, height:page.height, shortTitle:deck.shortTitle, credit:deck.credit,
      attribution:deck.attribution, licenseUrl:deck.licenseUrl, src:'figures/'+primary.sourceId+'/'+primary.page+'.png'};
  }
  const labels={en:'Original slide',zh:'原始页码',fr:'Diapositive originale',es:'Diapositiva original',ar:'الشريحة الأصلية'};
  function compose(row, {width,height}, options, index, total) {
    const shapes=[], plain=options.template==='briefing', side=options.layout==='split';
    const language=(options.language||'en').split('-')[0];
    const ink=plain?'183448':'tx1', accent=plain?'176E70':'accent1', light=plain?'E7EFEE':'F0F3F4';
    const widthPt=width/12700, heightPt=height/12700;
    const scale=Math.min(heightPt/540,widthPt/880);
    const header=plain?.065:.052, titleTop=plain?.114:.055, visualTop=plain?.265:.225;
    function text(name, txt, x,y,w,h,pt,bold=false,color=ink,link=''){
      if(!txt)return;
      shapes.push({type:'text',name,txt,x,y,w,h,pt:Math.max(7,Math.round(pt*scale)),bold,color,link});
    }
    function rect(name,x,y,w,h,color){shapes.push({type:'rect',name,x,y,w,h,color});}
    function fitPic(name,src,iw,ih,x,y,w,h){
      // Fit once in physical slide units. This also preserves aspect ratio on 4:3 uploads.
      const f=Math.min(w*widthPt/iw,h*heightPt/ih);
      const fw=f*iw/widthPt,fh=f*ih/heightPt;
      shapes.push({type:'image',name,src,x:x+(w-fw)/2,y:y+(h-fh)/2,w:fw,h:fh});
    }
    const fig=row.publisherFigure;
    const sourceLabel=fig?.shortTitle || row.shortSourceTitle || row.sourceTitle;
    if(plain){
      rect('Section rule',header,.065,.027,.006,accent);
      text('Source series',sourceLabel,header+.04,.044,.79,.055,12,true,accent);
      text('Slide number',String(index+1).padStart(2,'0')+' / '+String(total).padStart(2,'0'),.86,.044,.10,.055,11,false,accent);
    }
    const titleSize=row.title.length>68?25:31;
    text('Presentation title',row.title,header,titleTop,.89,.135,titleSize,true);
    if(!row.summary)return shapes;
    if(fig){
      if(side){
        rect('Summary rule',header,visualTop+.06,.040,.006,accent);
        text('Evidence',row.summary,header,visualTop+.10,.27,.47,row.summary.length>240?15:19);
        fitPic('Publisher figure, slide '+row.page,fig.src,fig.width,fig.height,.364,visualTop,.59,.86-visualTop);
      }else{
        // PowerPoint can wrap a title that fits on one line in the HTML preview.
        // Reserve physical line height and a visible gap above the evidence text.
        const titleLines=Math.max(row.title.length>45?2:1,Math.ceil(row.title.length/55),row.title.split(/\r?\n/).length);
        const summaryTop=Math.max(visualTop-.045,titleTop+(titleLines*1.25*Math.round(titleSize*scale)+9*scale)/heightPt);
        const summarySize=row.summary.length>265?13:16;
        const fontPt=Math.max(7,Math.round(summarySize*scale));
        const charsPerLine=Math.max(12,Math.floor(.90*widthPt/(.55*fontPt)));
        const summaryLines=row.summary.split(/\r?\n/).reduce((n,line)=>n+Math.max(1,Math.ceil(line.length/charsPerLine)),0);
        const summaryHeight=Math.max(.055,Math.min(.23,(summaryLines*1.3*fontPt+6*scale)/heightPt));
        const figureTop=summaryTop+summaryHeight+.018;
        text('Evidence',row.summary,header,summaryTop,.90,summaryHeight,summarySize);
        fitPic('Publisher figure, slide '+row.page,fig.src,fig.width,fig.height,.055,figureTop,.89,.875-figureTop);
      }
    }else if(row.comparison){
      const chart=row.comparison,top=side?visualTop+.02:visualTop+.195;
      const x=side?.48:header,w=side?.45:.875;
      text('Evidence',row.summary,header,visualTop+.012,side?.35:.89,side?.54:.16,row.summary.length>230?15:18);
      text('Comparison measure',chart.measure,x,top,w,.069,16,true,accent);
      const max=chart.unit==='%'?100:Math.max(...chart.points.map(p=>p.value));
      const step=Math.min(.145,(.855-top-.09)/chart.points.length);
      const number=new Intl.NumberFormat(language,{maximumFractionDigits:6});
      chart.points.forEach((p,i)=>{
        const y=top+.082+i*step;
        const label=number.format(p.value)+(chart.unit==='%'?'%':' '+chart.unit);
        text('Comparison label '+(i+1),p.label,x,y,w*.67,step*.64,p.label.length>28?12:15);
        text('Comparison value '+(i+1),label,x+w*.70,y,w*.30,step*.64,16,true);
        rect('Comparison scale '+(i+1),x,y+step*.66,w,.016,light);
        if(p.value>0)rect('Comparison bar '+(i+1),x,y+step*.66,w*p.value/max,.016,accent);
      });
    }else{
      rect('Evidence rule',header,visualTop+.045,.061,.008,accent);
      text('Evidence',row.summary,header,visualTop+.115,side?.71:.87,.44,row.summary.length>300?17:22);
    }
    const label=labels[language]||labels.en;
    const shortSource=(sourceLabel||'').length>70?sourceLabel.slice(0,67)+'…':sourceLabel;
    text('Original source',(fig?.credit?fig.credit+'  ·  ':'')+shortSource+'  ·  '+label+' '+row.page,header,.884,.89,.052,11,false,plain?'385865':'tx1',row.citationUrl||row.url);
    return shapes;
  }
  window.BriefLayout={compose,figureFor};
})();
