import {readFile, readdir} from 'node:fs/promises';
import path from 'node:path';

const types = new Set(['content','activity','visual','section','cover','references','closing','checked']);
const discoveryTypes = new Set(['content','activity','visual']);
const roleTitles = {cover:'Opening',closing:'Closing or credits',section:'Section or agenda',references:'References',activity:'Learning activity'};

// The edition checksum binds each ordered set of descriptions to one original PPT.
export async function attachReadingNotes(directory, catalog, sources, originalEntries) {
  const searchNotes = Object.create(null);
  let describedPages = 0;
  for (const file of await readdir(directory)) {
    if (!file.endsWith('.json')) continue;
    const entry = JSON.parse(await readFile(path.join(directory, file), 'utf8'));
    const source = sources.get(entry.id);
    if (!source || source.status !== 'verified' || source.expectedSha256 !== entry.sha) continue;
    if (file !== entry.id+'.json' || typeof entry.summary !== 'string' || !entry.summary.trim() ||
        !Array.isArray(entry.pages) || entry.pages.length !== source.slideCount) {
      throw Error('Invalid presentation overview or page count for '+entry.id);
    }
    source.overview = entry.summary;
    const hints = [];
    for (const [index,record] of entry.pages.entries()) {
      const page = originalEntries.get(entry.id+'#'+(index+1));
      if (!page || !Array.isArray(record) || record.length!==2) throw Error('Invalid original slide in '+entry.id);
      const [kind,text] = record;
      if (!types.has(kind) || typeof text!=='string' || (kind==='checked' ? !page.evidenceId || !page.summary || text!=='' : !text.trim())) {
        throw Error('Invalid reading note for '+entry.id+' slide '+(index+1));
      }
      // A subsequently checked note always takes precedence over an earlier reading note.
      if (page.evidenceId && page.summary) {
        hints.push('');
      } else {
        page.readingNote = {kind,text};
        if (page.titleKind === 'topic-label' || page.titleKind === 'locator') {
          page.title = roleTitles[kind] || 'Original slide '+(index+1);
          page.titleKind = 'slide-role';
          if (!discoveryTypes.has(kind)) page.tags = [];
        }
        // Discovery terms help locate a slide. The agent cites its original evidence fields.
        hints.push(discoveryTypes.has(kind) ? text : '');
      }
      describedPages++;
    }
    searchNotes[entry.id] = hints;
  }
  catalog.coverage.presentationOverviews = Object.keys(searchNotes).length;
  catalog.coverage.describedPages = describedPages;
  return searchNotes;
}
