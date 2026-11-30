// A slide's chart parts and its text boxes can be stored in different orders.
export function nativeChartPanels(input, bindings=[], split=value=>[value]) {
  const native=Array.isArray(input)?input.filter(Boolean):[];
  if (native.length<2) return {charts:native.flatMap(split),ambiguous:false,captions:[]};
  const panels=native.map(chart=>chart.split(/\n+/).map(s=>s.trim()).filter(Boolean));
  const seriesKey=line=>line.match(/^([^:]+):\s/)?.[1];
  const keys=panels.map(lines=>new Set(lines.map(seriesKey).filter(Boolean)));
  const heading=lines=>lines.length>1 && !seriesKey(lines[0]) && /\p{L}/u.test(lines[0]) ? lines[0] : '';
  const titles=panels.map(heading);
  const matches=(lines,binding)=>lines.some(line=>line===binding.anchor || line.startsWith(binding.anchor+';'));
  const charts=[],captions=[];
  let ambiguous=false;
  for (const [i,lines] of panels.entries()) {
    const bound=bindings.filter(b=>matches(lines,b) && panels.filter(other=>matches(other,b)).length===1);
    const binding=bound.length===1?bound[0]:null;
    const title=titles[i] && titles.indexOf(titles[i])===titles.lastIndexOf(titles[i]) ? titles[i] : '';
    const label=binding?.label || title;
    if (binding?.caption) captions.push({label,caption:binding.caption});
    for (const line of lines) {
      const key=seriesKey(line);
      const shared=key && keys.some((other,j)=>j!==i && other.has(key));
      if (shared && !label) { ambiguous=true; continue; }
      if (line===label && lines.length>1) continue;
      for (const part of split(line)) charts.push(label && !part.startsWith(label+': ')?label+' | '+part:part);
    }
  }
  return {charts,captions,ambiguous};
}
