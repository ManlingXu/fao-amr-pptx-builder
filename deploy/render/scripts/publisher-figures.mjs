import {createHash} from 'node:crypto';
import {readFile} from 'node:fs/promises';
import path from 'node:path';

// The same catalogue drives the model, the original page record and both preview and export.
export async function attachPublisherFigures(folder, sources, originalPages) {
  const catalog=JSON.parse(await readFile(path.join(folder,'catalog.json'),'utf8'));
  const signature=Buffer.from('89504e470d0a1a0a','hex');
  let count=0;
  for (const [sourceId,deck] of Object.entries(catalog)) {
    const original=sources.get(sourceId);
    if (!/^[a-z0-9-]+$/.test(sourceId) || !original || original.expectedSha256!==deck.sourceSha256 ||
        !deck.shortTitle || !deck.credit || !deck.attribution || !deck.licenseUrl?.startsWith('https://') ||
        !Object.keys(deck.pages).length) throw Error('Invalid publisher figure source: '+sourceId);
    for (const [page,figure] of Object.entries(deck.pages)) {
      const locator=sourceId+'#'+page;
      const record=originalPages.get(locator);
      if (!/^[1-9]\d*$/.test(page) || !record || !['chart','table'].includes(figure.kind) ||
          !/^[0-9a-f]{64}$/.test(figure.slideXmlSha256) ||
          (record.slideXmlSha256 && record.slideXmlSha256!==figure.slideXmlSha256)) {
        throw Error('Unverified original slide for publisher figure: '+locator);
      }
      if (figure.panels && (figure.panels.length<2 ||
          new Set(figure.panels.map(panel=>panel.anchor)).size!==figure.panels.length ||
          figure.panels.some(panel=>!panel.anchor || !panel.label || !panel.chartShape))) {
        throw Error('Invalid chart panel mapping: '+locator);
      }
      const filename=page+'.png';
      const bytes=await readFile(path.join(folder,sourceId,filename));
      if (!bytes.subarray(0,8).equals(signature) || bytes.readUInt32BE(16)!==figure.width ||
          bytes.readUInt32BE(20)!==figure.height || createHash('sha256').update(bytes).digest('hex')!==figure.sha256) {
        throw Error('Publisher figure differs from reviewed image: '+locator);
      }
      record.publisherFigure={kind:figure.kind,path:'/figures/'+sourceId+'/'+filename,credit:deck.credit,
        attribution:deck.attribution,licenseUrl:deck.licenseUrl};
      count++;
    }
  }
  return {reusablePublisherFigures:count,publisherFigureSources:Object.keys(catalog).length};
}
