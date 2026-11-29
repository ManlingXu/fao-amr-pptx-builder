/* Public publisher downloads and original slide positions. All search happens in the tab. */
(() => {
  'use strict';
  const scriptBase = document.currentScript?.src || document.baseURI;
  const pageSize = 8;
  const batchSize = 50;
  let root, loadPromise;
  const fold = value => String(value || '').normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase().trim();
  const node = (tag, text, className) => {
    const item = document.createElement(tag);
    if (text) item.textContent = text;
    if (className) item.className = className;
    return item;
  };
  function link(label, raw) {
    const url = new URL(raw);
    if (url.protocol !== 'https:' || url.username || url.password) throw Error('Unexpected publisher link.');
    const anchor = node('a', label);
    anchor.href = url.href;
    anchor.target = '_blank';
    anchor.rel = 'noopener noreferrer';
    return anchor;
  }
  const languages = new Intl.DisplayNames(['en'], {type:'language'});
  function languageName(code) {
    if (!code) return '';
    return code.split('/').map(part => languages.of(part) || part).join(' / ');
  }
  function sourceCard(source, pages) {
    const item = node('li', '', 'original-card');
    item.append(node('h3', source.title));
    item.append(node('p', [source.publisher, source.issued, languageName(source.language),
      'Original slides 1–' + source.slideCount].filter(Boolean).join(' · '), 'original-meta'));
    if (source.topic && fold(source.topic) !== fold(source.title)) item.append(node('p', source.topic, 'original-topic'));
    if (pages?.size) {
      const refs = [...pages].sort((a,b) => a-b);
      const text = (refs.length === 1 ? 'Original slide ' : 'Original slides ') + refs.join(', ');
      if (refs.length <= 10) item.append(node('p', text, 'original-pages'));
      else {
        const more = node('details', '', 'original-pages');
        more.append(node('summary', refs.length+' matching original slides'), node('p', text));
        item.append(more);
      }
    }
    const links = node('div', '', 'original-links');
    const archived = !!source.archiveMember;
    const summaries = node('a','Read slide summaries');
    summaries.href = '/sources/'+encodeURIComponent(source.id)+'/';
    summaries.target = '_blank';
    summaries.rel = 'noopener';
    links.append(summaries);
    links.append(link(archived ? 'Download ZIP' : 'Download PowerPoint', source.downloadUrl));
    if (source.url !== source.downloadUrl) links.append(link('Publisher page',source.url));
    item.append(links);
    if (archived) item.append(node('p','File inside ZIP: '+source.archiveMember,'original-member'));
    return item;
  }
  async function loadIndex() {
    if (!loadPromise) {
      loadPromise = Promise.all([
        fetch(new URL('discovery.json',scriptBase)).then(response => {
          if (!response.ok) throw Error('Source index unavailable.');
          return response.json();
        }),
        import(new URL('discovery.mjs',scriptBase).href),
      ]).then(([data,mod]) => ({data,index:mod.createDiscovery(data)})).catch(error => {
        loadPromise = undefined;
        throw error;
      });
    }
    return loadPromise;
  }

  function createFinder() {
    const section = node('section', '', 'original-finder');
    section.setAttribute('aria-labelledby','original-finder-title');
    const heading = node('h2','Find original presentations');
    heading.id = 'original-finder-title';
    const intro = node('p','Search publisher files by title, topic, country or original slide topic.','original-intro');
    const state = node('p','Loading verified source files…','original-status');
    state.setAttribute('role','status');
    section.append(heading,intro,state);

    async function open() {
      try {
        const {data,index} = await loadIndex();
        setup(section,state,data,index);
      } catch {
        state.textContent = 'The source index could not be loaded. ';
        const retry = node('button','Retry');
        retry.type='button';
        retry.onclick=()=>{state.textContent='Loading verified source files…';void open();};
        state.append(retry);
      }
    }
    void open();
    return section;
  }

  function setup(section,status,data,index) {
    const ordered = data.sources.map(source => {
      const fields = [source.title, source.topic, source.sector, source.country, source.publisher, source.issued,
        source.language, languageName(source.language),source.id,source.archiveMember];
      return {source,title:fold(source.title),text:fold(fields.join(' '))};
    }).sort((a,b) => a.source.title.localeCompare(b.source.title,'en'));
    const controls = node('div','','original-controls');
    const searchLabel = node('label','Search original presentations');
    const queryInput = node('input');
    queryInput.type='search';queryInput.autocomplete='off';queryInput.maxLength=160;
    queryInput.placeholder='Title, topic or country';
    const languageLabel = node('label','Language');
    const language = node('select');
    language.append(new Option('All languages',''));
    const allCodes = new Set(data.sources.flatMap(s=>(s.language||'').split('/').filter(Boolean)));
    for (const code of [...allCodes].sort((a,b)=>languageName(a).localeCompare(languageName(b)))) {
      language.append(new Option(languageName(code),code));
    }
    searchLabel.append(queryInput);languageLabel.append(language);controls.append(searchLabel,languageLabel);
    const list = node('ul','','original-list');
    const actions = node('div','','original-actions');
    const nextFiles = node('button','Show more presentations');
    const nextPages = node('button','Search more original pages');
    for (const btn of [nextFiles,nextPages]) btn.type='button';
    actions.append(nextFiles,nextPages);
    section.insertBefore(controls,status);section.append(list,actions);
    let query='',tokens=[],limit=pageSize,offset=0,hasMore=false,timer;
    let pagesById = new Map(), sourceMatches = new Set();
    function addMatches() {
      const results=index.search(query,{limit:batchSize,offset});
      hasMore=results.length===batchSize;
      offset+=results.length;
      for (const hit of results) {
        sourceMatches.add(hit.sourceId);
        if (!hit.matchedTopics?.length) continue;
        if (!Number.isInteger(hit.page) || hit.page<1) continue;
        const pages=pagesById.get(hit.sourceId) || new Set();
        pages.add(hit.page);pagesById.set(hit.sourceId,pages);
      }
    }
    function draw() {
      const filtered=[];
      for (const {source,title,text} of ordered) {
        if (language.value && !(source.language || '').split('/').includes(language.value)) continue;
        const metadata=tokens.every(token=>text.includes(token));
        const pages=pagesById.get(source.id);
        if (!metadata && !sourceMatches.has(source.id)) continue;
        const score = !query?0:(title.includes(fold(query))?4:metadata?2:0) + (pages?1:0);
        filtered.push({source,pages,score});
      }
      if (query) filtered.sort((a,b)=>b.score-a.score || a.source.title.localeCompare(b.source.title,'en'));
      const shown=filtered.slice(0,limit);
      list.replaceChildren(...shown.map(({source,pages})=>sourceCard(source,pages)));
      if (!shown.length) status.textContent='No matching presentations. Try another topic or clear the filters.';
      else status.textContent='Showing '+shown.length+' of '+filtered.length+(filtered.length===1?' presentation':' presentations')+
        (query || language.value?' matching your search.':' with verified publisher files.');
      nextFiles.hidden=shown.length>=filtered.length;
      nextPages.hidden=!hasMore;
    }
    function search() {
      query=queryInput.value.trim();tokens=fold(query).split(/\s+/).filter(Boolean);
      limit=pageSize;offset=0;hasMore=false;pagesById=new Map();sourceMatches=new Set();
      if (query) addMatches();
      draw();
    }
    queryInput.oninput=()=>{clearTimeout(timer);timer=setTimeout(search,120);};
    language.onchange=()=>{clearTimeout(timer);search();};
    nextFiles.onclick=()=>{limit+=pageSize;draw();};
    nextPages.onclick=()=>{addMatches();draw();};
    search();
  }
  window.mountOriginalFinder = panel => {
    if (!(panel instanceof Element)) return;
    root ||= createFinder();
    if (root.parentElement!==panel) panel.append(root);
  };
})();
