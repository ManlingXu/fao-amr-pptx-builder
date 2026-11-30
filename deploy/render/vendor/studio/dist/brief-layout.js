/* The export and the review screen share the PowerPoint's own slide objects.
   Artwork is indexed by publisher deck AND slide number to prevent a cross-source match. */
(() => {
  'use strict';
  const publicFigures = new Map([[3,[1495,823]], [4,[1449,754]], [6,[1654,885]], [12,[1541,849]]]);
  const source = 'vmd-uk-varss-2025';
  const report = {
    2: [['Sales','Which antibiotics were sold for animals?'],['Use','How did use vary between sectors?'],['Resistance','What did surveillance find?']],
    14: [['6,921','Isolates tested in England and Wales in 2025'],['Diagnostic samples','Results reflect animals submitted for testing.'],['Cats and dogs','New verified data came from the University of Liverpool.']]
  };
  const labels={en:'Original slide',zh:'原始页码',fr:'Diapositive originale',es:'Diapositiva original',ar:'الشريحة الأصلية'};
  const isUK = row => row.sourceId===source;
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
    const sourceLabel=isUK(row)?'UK-VARSS 2025':row.sourceTitle;
    if(plain){
      rect('Section rule',header,.065,.027,.006,accent);
      text('Source series',sourceLabel,header+.04,.044,.79,.055,12,true,accent);
      text('Slide number',String(index+1).padStart(2,'0')+' / '+String(total).padStart(2,'0'),.86,.044,.10,.055,11,false,accent);
    }
    const titleSize=row.title.length>68?25:31;
    text('Presentation title',row.title,header,titleTop,.89,.135,titleSize,true);
    if(!row.summary)return shapes;
    const fig=isUK(row)&&publicFigures.get(row.page), details=isUK(row)&&language==='en'&&report[row.page];
    if(fig){
      const original='figures/'+source+'/'+row.page+'.png';
      if(side){
        rect('Summary rule',header,visualTop+.06,.040,.006,accent);
        text('Evidence',row.summary,header,visualTop+.10,.27,.47,row.summary.length>240?15:19);
        fitPic('Publisher figure, slide '+row.page,original,...fig,.364,visualTop,.59,.86-visualTop);
      }else{
        // PowerPoint can wrap a title that fits on one line in the HTML preview.
        // Reserve physical line height and a visible gap above the evidence text.
        const titleLines=Math.max(2,Math.ceil(row.title.length/55),row.title.split(/\r?\n/).length);
        const summaryTop=Math.max(visualTop-.045,titleTop+(titleLines*1.25*Math.round(titleSize*scale)+9*scale)/heightPt);
        const figureTop=summaryTop+.15;
        text('Evidence',row.summary,header,summaryTop,.90,.13,row.summary.length>265?13:16);
        fitPic('Publisher figure, slide '+row.page,original,...fig,.055,figureTop,.89,.875-figureTop);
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
    }else if(details){
      text('Evidence',row.summary,header,visualTop,.87,.16,18);
      const top=visualTop+.195;
      if(side){
        for(let k=0;k<details.length;k++){
          const x=header+k*.302;
          rect('Rule '+(k+1),x,top,.258,.005,accent);
          text('Heading '+(k+1),details[k][0],x,top+.03,.265,.073,18,true);
          text('Description '+(k+1),details[k][1],x,top+.139,.259,.175,15);
        }
      }else{
        details.forEach(([title,body],k)=>{
          const y=top+k*.12;
          rect('Row '+(k+1),header,y,.89,.0025,light);
          text('Heading '+(k+1),title,header,y+.015,.275,.094,16,true);
          text('Description '+(k+1),body,header+.29,y+.015,.594,.095,16);
        });
      }
    }else{
      rect('Evidence rule',header,visualTop+.045,.061,.008,accent);
      text('Evidence',row.summary,header,visualTop+.115,side?.71:.87,.44,row.summary.length>300?17:22);
    }
    const label=labels[language]||labels.en;
    const shortSource=(sourceLabel||'').length>70?sourceLabel.slice(0,67)+'…':sourceLabel;
    text('Original source',(isUK(row)?'© VMD  ·  ':'')+shortSource+'  ·  '+label+' '+row.page,header,.884,.89,.052,11,false,plain?'385865':'tx1',row.citationUrl||row.url);
    return shapes;
  }
  window.BriefLayout={compose};
})();
