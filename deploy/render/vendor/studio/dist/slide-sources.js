(() => {
  'use strict';

  function documentKey(ref) {
    if (ref.sourceId) return ref.sourceId;
    const document = ref.sourceSha256 || ref.originalDownloadUrl || ref.sourceUrl || ref.url || ref.sourceTitle || ref.source;
    return document ? JSON.stringify([document, ref.archiveMember || '']) : '';
  }

  function valid(ref) {
    return ref && documentKey(ref) && Number.isInteger(ref.page) && ref.page > 0;
  }

  function samePage(a, b) {
    if (a.page !== b.page) return false;
    if (a.sourceId && b.sourceId) return a.sourceId === b.sourceId;
    if (a.citationUrl && a.citationUrl === b.citationUrl) return true;
    if (a.evidenceId && a.evidenceId === b.evidenceId) return true;
    if (documentKey(a) === documentKey(b)) return true;
    return a.sourceUrl && a.sourceUrl === b.sourceUrl && (a.archiveMember || '') === (b.archiveMember || '');
  }

  function rolesFor(row) {
    const recorded = [];
    for (const ref of row?.references || []) {
      if (!ref) continue;
      const entry = {...ref, page: Number(ref.page ?? ref.originalPage)};
      if (valid(entry) && !recorded.some(other => samePage(entry, other))) recorded.push(entry);
    }
    // The PowerPoint footer and any publisher artwork use the row's own source and page.
    const primary = row && {
      evidenceId:row.evidenceId, sourceId:row.sourceId, sourceTitle:row.sourceTitle || row.source,
      sourceUrl:row.sourceUrl || row.url, originalDownloadUrl:row.originalDownloadUrl,
      publisherUrl:row.publisherUrl, citationUrl:row.citationUrl || row.recordUrl,
      archiveMember:row.archiveMember, sourceSha256:row.sourceSha256, page:Number(row.page ?? row.originalPage)
    };
    if (!valid(primary)) return {primaryReference:recorded.shift() || null, supportingReferences:recorded};
    const matching = recorded.find(ref => samePage(primary, ref));
    const primaryReference = {...matching, ...Object.fromEntries(Object.entries(primary).filter(([,v]) => v != null && v !== ''))};
    return {primaryReference, supportingReferences:recorded.filter(ref => ref !== matching)};
  }

  function referencesFor(row) {
    const {primaryReference, supportingReferences} = rolesFor(row);
    return primaryReference ? [primaryReference, ...supportingReferences] : [];
  }

  function describe(rows, options = {}) {
    const documents = new Set(), allPages = new Set(), primaryDocuments = new Set(), primaryPages = new Set();
    const cover = options.template === 'custom' && options.templateCover;
    const closing = options.template === 'custom' && options.templateClosing;
    let citationCount = 0;
    const slides = rows.map((row, index) => {
      const {primaryReference, supportingReferences} = rolesFor(row);
      const references = primaryReference ? [primaryReference, ...supportingReferences] : [];
      for (const ref of references) {
        const document = documentKey(ref), page = JSON.stringify([document,ref.page]);
        documents.add(document); allPages.add(page);
        if (ref === primaryReference) {primaryDocuments.add(document); primaryPages.add(page);}
      }
      citationCount += references.length;
      return {slide:index + 1 + Number(!!cover), title:row.title, primaryReference, supportingReferences, references};
    });
    const counts = {outputSlides:rows.length + Number(!!cover) + Number(!!closing),
      sourcePresentations:documents.size, uniqueOriginalPages:allPages.size, citationCount};
    const primaryCounts = {sourcePresentations:primaryDocuments.size, uniqueOriginalPages:primaryPages.size};
    return {slides, counts, primaryCounts};
  }

  window.SlideSources = {describe, rolesFor, referencesFor, documentKey};
})();
