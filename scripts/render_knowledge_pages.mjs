// Render only the selected source ordinals, directly from the publisher's PPTX.
import fs from 'node:fs/promises';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

const [modulePath, sourcePath, outputPath, ...ordinals] = process.argv.slice(2);
const {FileBlob, PresentationFile} = await import(pathToFileURL(path.resolve(modulePath)));
const deck = await PresentationFile.importPptx(await FileBlob.load(sourcePath));
for (const value of ordinals) {
  const ordinal = Number(value);
  if (!Number.isInteger(ordinal) || ordinal < 1 || ordinal > deck.slides.items.length) {
    throw new Error('Invalid original slide ordinal');
  }
  const png = await deck.export({slide: deck.slides.items[ordinal - 1], format: 'png', scale: 1});
  await fs.writeFile(path.join(outputPath, value + '.png'), new Uint8Array(await png.arrayBuffer()));
}
