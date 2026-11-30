import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';

test('a two-line title clears the summary and original sector table in stacked template exports',()=>{
  const runtime={window:{}};
  runInNewContext(readFileSync(new URL('../dist/brief-layout.js',import.meta.url),'utf8'),runtime);
  const row={
    sourceId:'vmd-uk-varss-2025',page:6,sourceTitle:'UK-VARSS 2025',
    title:'Use fell in pigs and broilers but rose in salmon and gamebirds',
    summary:'2025 use (change from 2024):\n• Pigs and broilers\n• Salmon and gamebirds',
    citationUrl:'https://example.org/sources/vmd-uk-varss-2025/#slide-6'
  };
  const catalog=JSON.parse(readFileSync(new URL('../dist/figures/catalog.json',import.meta.url),'utf8'));
  row.publisherFigure=runtime.window.BriefLayout.figureFor(row,catalog);
  for(const [template,widthPt,heightPt] of [['nsa',960,540],['custom',720,540]]){
    const shapes=runtime.window.BriefLayout.compose(row,{width:widthPt*12700,height:heightPt*12700},{template,layout:'stacked'},0,5);
    const title=shapes.find(s=>s.name==='Presentation title');
    const summary=shapes.find(s=>s.name==='Evidence');
    const image=shapes.find(s=>s.type==='image');
    const footer=shapes.find(s=>s.name==='Original source');
    const lineBottom=title.y*heightPt+2*1.2*title.pt;
    assert.ok(summary.y*heightPt>=lineBottom+6,template+' needs a gap below the wrapped title');
    assert.ok(image.y>=summary.y+summary.h,template+' figure must clear the summary');
    assert.ok(image.y+image.h<footer.y,template+' figure must clear the original citation');
    assert.equal(footer.link,row.citationUrl);
  }
});
