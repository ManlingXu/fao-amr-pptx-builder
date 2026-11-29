import notes from './evidence/notes.json' with {type:'json'};
import {createLibrary} from './evidence/knowledge.mjs';
import {callDeckTool} from './evidence/deck.mjs';

// Pinned to the published AMR Presentation Library. Keep the publisher's original
// page numbers and note translations even if the live service is unreachable.
import {LIBRARY_ORIGIN as origin} from './origins.mjs';
let library;

export async function evidenceFallback(urlString, init = {}) {
  const url = new URL(urlString);
  const method = (init.method || 'GET').toUpperCase();
  if (url.origin !== origin) return new Response(null, {status:404});
  try {
    if (method === 'GET' && url.pathname === '/api/v1/assess') {
      library ??= createLibrary(notes);
      return Response.json(library.run('assessEvidenceCoverage', Object.fromEntries(url.searchParams), origin));
    }
    if (method === 'POST' && url.pathname === '/api/v1/decks/build') {
      const args = JSON.parse(init.body);
      return Response.json(callDeckTool('buildPublicDeck', args, origin, notes));
    }
    return new Response(null, {status:404});
  } catch (error) {
    return Response.json({error:'Could not match the request with the archived public notes.'}, {status:error.status || 400});
  }
}
