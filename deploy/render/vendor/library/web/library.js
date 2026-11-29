(() => {
  const form = document.getElementById('browse-filters');
  if (!form) return;
  const rows = Array.from(document.querySelectorAll('[data-source-id]'));
  const sourceById = new Map();
  const query = form.elements.namedItem('q');
  const topic = form.elements.namedItem('topic');
  const coverage = form.elements.namedItem('coverage');
  const count = document.getElementById('result-count');
  const empty = document.getElementById('no-results');
  const normalize = value => String(value || '').normalize('NFKD').replace(/[\u0300-\u036f]/g,'').toLocaleLowerCase();
  function apply() {
    const words = normalize(query.value).trim().split(/\s+/).filter(Boolean);
    let visible = 0;
    for (const row of rows) {
      const text = sourceById.get(row.dataset.sourceId) || normalize(row.textContent);
      const keep = words.every(word => text.includes(word)) && (!topic.value || row.dataset.topic === topic.value) && (!coverage.value || row.dataset.coverage === coverage.value);
      row.hidden = !keep; if (keep) visible++;
    }
    count.textContent=visible+' of '+rows.length+' source'+(rows.length === 1 ? '' : 's');
    empty.hidden = visible !== 0;
    const url = new URL(location.href);
    for (const field of [query, topic, coverage]) {
      if (field.value) url.searchParams.set(field.name,field.value);
      else url.searchParams.delete(field.name);
    }
    if (url.href !== location.href) history.replaceState(null,'',url);
  }
  const params = new URLSearchParams(location.search);
  for (const field of [query,topic,coverage]) field.value=params.get(field.name)||'';
  form.hidden = false;
  form.addEventListener('submit',e=>{e.preventDefault();apply();});
  query.addEventListener('input',apply);
  for (const field of [topic,coverage]) field.addEventListener('change',apply);
  form.querySelector('[data-clear]').addEventListener('click',()=>{query.value=topic.value=coverage.value='';apply();query.focus();});
  apply();
  fetch('/assets/search.json').then(r => {if(!r.ok)throw Error();return r.json();}).then(records=>{
    for (const item of records) sourceById.set(item.id,normalize(item.text));
    apply();
  }).catch(()=>{ /* All source records remain discoverable and searchable in the HTML. */ });
})();
