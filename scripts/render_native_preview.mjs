// Render a session-owned editable PPTX for the staging viewer. Output is preview-only.
import fs from 'node:fs/promises';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

const [modulePath, input, out] = process.argv.slice(2);
const {PresentationFile, FileBlob} = await import(pathToFileURL(path.resolve(modulePath)));
const deck = await PresentationFile.importPptx(await FileBlob.load(input));
if (!deck.slides.items.length || deck.slides.items.length > 20) throw Error('Invalid preview slide count');
for (const [n, slide] of deck.slides.items.entries()) {
  const image = await deck.export({slide, format:'png', scale:1});
  await fs.writeFile(path.join(out, (n + 1) + '.png'), new Uint8Array(await image.arrayBuffer()));
}
