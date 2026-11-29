(() => {
  'use strict';

  function documentKey(ref) {
    if (ref.sourceId) return ref.sourceId;
    const document = ref.sourceSha256 || ref.originalDownloadUrl || ref.sourceUrl || ref.url || ref.sourceTitle || ref.source;
    return document ? JSON.stringify([document, ref.archiveMember || '']) : '';
  }

  function referencesFor(row) {
    if (!row) return [];
    const records = row.references?.length ? row.references : [{
      evidenceId: row.evidenceId, sourceId: row.sourceId, sourceTitle: row.sourceTitle || row.source,
      sourceUrl: row.sourceUrl || row.url, originalDownloadUrl: row.originalDownloadUrl,
      publisherUrl: row.publisherUrl, citationUrl: row.citationUrl, archiveMember: row.archiveMember,
      sourceSha256: row.sourceSha256, page: row.page ?? row.originalPage
    }];
    const pages = new Map();
    for (const ref of records) {
      const page = Number(ref.page ?? ref.originalPage);
      const document = documentKey(ref);
      if (!document || !Number.isInteger(page) || page < 1) continue;
      const key = JSON.stringify([document, page]);
      if (!pages.has(key)) pages.set(key, {...ref, page});
    }
    return [...pages.values()];
  }

  function describe(rows, options = {}) {
    const documents = new Map();
    const cover = options.template === 'custom' && options.templateCover;
    const closing = options.template === 'custom' && options.templateClosing;
    let citationCount = 0;
    const slides = rows.map((row, index) => {
      const references = referencesFor(row);
      for (const ref of references) {
        const key = documentKey(ref);
        if (!documents.has(key)) documents.set(key, new Set());
        documents.get(key).add(ref.page);
      }
      citationCount += references.length;
      return {slide: index + 1 + Number(!!cover), title: row.title, references};
    });
    const uniqueOriginalPages = [...documents.values()].reduce((sum, pages) => sum + pages.size, 0);
    const counts = {outputSlides: rows.length + Number(!!cover) + Number(!!closing),
      sourcePresentations: documents.size, uniqueOriginalPages, citationCount};
    return {slides, counts};
  }

  window.SlideSources = {describe, referencesFor, documentKey};
})();
