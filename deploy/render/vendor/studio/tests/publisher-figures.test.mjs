import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';

function loadRegistry() {
  const browser = {window:{}};
  runInNewContext(readFileSync(new URL('../dist/brief-layout.js', import.meta.url), 'utf8'), browser);
  const catalog = JSON.parse(readFileSync(new URL('../dist/figures/catalog.json', import.meta.url)));
  return {catalog, layout:browser.window.BriefLayout};
}

test('an older UK report and a separate Ethiopian survey embed artwork from their own primary page', () => {
  const {catalog, layout} = loadRegistry();
  for (const [sourceId, page, kind] of [['vmd-uk-varss-2024',7,'table'],
    ['cgiar-antimicrobial-use-in-smallholder-livestock-systems-in-3b653332',11,'chart']]) {
    const source = catalog[sourceId];
    const primary = {sourceId, page, sourceSha256:source.sourceSha256, slideXmlSha256:source.pages[page].slideXmlSha256};
    const figure = layout.figureFor(primary, catalog);
    assert.equal(figure.kind, kind);
    assert.equal(figure.src, 'figures/'+sourceId+'/'+page+'.png');
    for (const [template,widthPt] of [['briefing',960],['nsa',960],['custom',720]]) {
      const shapes = layout.compose({...primary,publisherFigure:figure,title:'Briefing',summary:'Survey evidence',citationUrl:'https://example.org/original'},
        {width:widthPt*12700,height:540*12700},{template},0,1);
      const picture=shapes.find(shape => shape.type==='image');
      assert.equal(picture.src, figure.src);
      assert.ok(Math.abs((picture.w*widthPt)/(picture.h*540)-figure.width/figure.height)<1e-6);
      assert.equal(shapes.find(shape=>shape.name==='Original source').link,'https://example.org/original');
    }
    assert.equal(layout.figureFor({...primary,sourceSha256:'changed'}, catalog), null);
    assert.equal(layout.figureFor({...primary,slideXmlSha256:'changed'}, catalog), null);
    assert.equal(layout.figureFor({sourceId:'an-unrelated-deck',page,references:[primary]}, catalog), null);
    assert.equal(layout.figureFor({...primary,page:999}, catalog), null);
  }
});

test('the four previously published UK 2025 figures remain available for older saved drafts', () => {
  const {catalog, layout} = loadRegistry();
  for (const page of [3,4,6,12]) {
    assert.ok(layout.figureFor({sourceId:'vmd-uk-varss-2025', page}, catalog));
  }
});

test('editing a slide keeps the authored message without adding fixed English facts during export', () => {
  const {layout}=loadRegistry();
  const title='Limits of the source population', summary='The selected population constrains interpretation.';
  for (const page of [2,14]) {
    const row={sourceId:'vmd-uk-varss-2025',sourceTitle:'UK-VARSS 2025',page,title,summary};
    const parts=layout.compose(row,{width:12192000,height:6858000},{language:'en',template:'nsa'},0,1);
    const content=parts.filter(p=>p.type==='text' && p.name!=='Original source').map(p=>p.txt);
    assert.equal(content.join('\n'),title+'\n'+summary);
  }
});
