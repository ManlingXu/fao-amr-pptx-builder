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
      archiveMember:row.archiveMember, sourceSha256:row.sourceSha256, slideXmlSha256:row.slideXmlSha256, page:Number(row.page ?? row.originalPage)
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

  function sameDraft(a,b) {
    if(!Array.isArray(a)||!Array.isArray(b)||a.length!==b.length)return false;
    return a.every((row,i)=>{
      const other=b[i];
      if(row.proof&&other.proof)return row.proof===other.proof;
      const fields=s=>[s.evidenceId,s.title,s.summary||s.evidence,s.notes,s.comparison,referencesFor(s).map(r=>[documentKey(r),r.page,r.citationUrl])];
      return JSON.stringify(fields(row))===JSON.stringify(fields(other));
    });
  }

  function describe(rows, options = {}) {
    const documents = new Set(), allPages = new Set(), primaryDocuments = new Set(), primaryPages = new Map();
    const cover = options.template === 'custom' && options.templateCover;
    const closing = options.template === 'custom' && options.templateClosing;
    let citationCount = 0;
    const slides = rows.map((row, index) => {
      const {primaryReference, supportingReferences} = rolesFor(row);
      const references = primaryReference ? [primaryReference, ...supportingReferences] : [];
      for (const ref of references) {
        const document = documentKey(ref), page = JSON.stringify([document,ref.page]);
        documents.add(document); allPages.add(page);
        if (ref === primaryReference) {
          primaryDocuments.add(document);
          if(!primaryPages.has(page))primaryPages.set(page,{reference:ref,slides:[]});
          primaryPages.get(page).slides.push(index+1+Number(!!cover));
        }
      }
      citationCount += references.length;
      return {slide:index + 1 + Number(!!cover), title:row.title, primaryReference, supportingReferences, references};
    });
    const counts = {outputSlides:rows.length + Number(!!cover) + Number(!!closing),
      sourcePresentations:documents.size, uniqueOriginalPages:allPages.size, citationCount};
    const primaryCounts = {sourcePresentations:primaryDocuments.size, uniqueOriginalPages:primaryPages.size};
    return {slides, counts, primaryCounts, repeatedPrimaryPages:[...primaryPages.values()].filter(item=>item.slides.length>1)};
  }

  function requireDistinctPages(rows) {
    const {repeatedPrimaryPages}=describe(rows);
    if(repeatedPrimaryPages.length){
      const positions=repeatedPrimaryPages.flatMap(group=>group.slides.slice(1)).sort((a,b)=>a-b);
      throw Error('The original page is reused on slide '+positions.join(', ')+'. To create a new version, ask the live agent to replace repeated source pages or generate a fresh draft. The saved version is still available.');
    }
  }

  window.SlideSources = {describe, rolesFor, referencesFor, documentKey, sameDraft, requireDistinctPages};
})();
