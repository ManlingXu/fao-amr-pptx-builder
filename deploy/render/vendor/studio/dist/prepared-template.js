(() => {
  'use strict';
  const STORE = 'templates';
  const TAB_KEY = 'ppt-studio.prepared-template.tab.v1';
  const DAY = 24 * 60 * 60 * 1000;
  const changed = () => window.dispatchEvent(new Event('prepared-template-change'));
  let tabPromise, releaseLock, expiryTimer;
  let queue = Promise.resolve();

  // sessionStorage is copied when a tab is duplicated. A live owner keeps
  // its own template, and the new tab receives a separate token.
  async function ownToken(token) {
    if (!navigator.locks) {
      try { return !window.opener || window.opener.sessionStorage.getItem(TAB_KEY) !== token; }
      catch { return true; }
    }
    return new Promise((resolve, reject) => {
      navigator.locks.request(TAB_KEY + '/' + token, {ifAvailable: true}, lock => {
        if (!lock) { resolve(false); return; }
        return new Promise(release => { releaseLock = release; resolve(true); });
      }).catch(reject);
    });
  }
  function tab() {
    if (!tabPromise) {
      tabPromise = (async () => {
        const previous = sessionStorage.getItem(TAB_KEY);
        if (previous && await ownToken(previous)) return previous;
        const token = crypto.randomUUID();
        sessionStorage.setItem(TAB_KEY, token);
        if (!await ownToken(token)) throw Error('Could not reserve template storage for this tab.');
        return token;
      })().catch(error => { tabPromise = undefined; throw error; });
    }
    return tabPromise;
  }

  function openDB() {
    return new Promise((resolve, reject) => {
      const request = indexedDB.open('ppt-studio-prepared-templates-v1', 1);
      request.onupgradeneeded = () => {
        request.result.createObjectStore(STORE, {keyPath: 'tab'}).createIndex('expires', 'expires');
      };
      let blocked = false;
      request.onblocked = () => { blocked = true; reject(Error('Template storage is busy in another tab.')); };
      request.onerror = () => reject(request.error);
      request.onsuccess = () => {
        if (blocked) request.result.close();
        else resolve(request.result);
      };
    });
  }
  async function transaction(mode, action) {
    const db = await openDB();
    try {
      return await new Promise((resolve, reject) => {
        const tx = db.transaction(STORE, mode);
        let result;
        tx.oncomplete = () => resolve(result);
        tx.onabort = () => reject(tx.error || Error('Template storage was interrupted.'));
        try { action(tx.objectStore(STORE), value => { result = value; }); }
        catch (error) { tx.abort(); reject(error); }
      });
    } finally { db.close(); }
  }

  // Scan expiry keys only; pruning never needs to load another tab's file.
  async function prune() {
    const now = Date.now();
    const next = await transaction('readwrite', (store, setResult) => {
      const cursor = store.index('expires').openKeyCursor();
      cursor.onsuccess = () => {
        const item = cursor.result;
        if (!item) return;
        if (item.key > now) { setResult(item.key); return; }
        store.delete(item.primaryKey);
        item.continue();
      };
    });
    clearTimeout(expiryTimer);
    if (next) expiryTimer = setTimeout(() => { prune().then(changed).catch(() => {}); }, Math.max(1, next - Date.now()));
  }

  function selection(row) {
    const file = new File([row.blob], row.name, {type: row.type, lastModified: row.modified});
    return {file, name: row.name, id: row.id, cover: row.cover, closing: row.closing};
  }
  function run(operation) {
    const result = queue.then(operation);
    queue = result.catch(() => {});
    return result;
  }

  window.preparedTemplate = Object.freeze({
    save(file, {cover = false, closing = false} = {}) {
      return run(async () => {
        if (!(file instanceof Blob) || typeof file.name !== 'string' || !/\.p(?:ptx|otx)$/i.test(file.name) ||
            file.size < 1 || file.size > 32 * 1024 * 1024) throw Error('Choose a .pptx or .potx template up to 32 MB.');
        if (typeof cover !== 'boolean' || typeof closing !== 'boolean') throw Error('Choose valid cover and closing options.');
        const row = {tab: await tab(), id: crypto.randomUUID(), name: file.name, type: file.type,
          modified: file.lastModified ?? Date.now(), expires: Date.now() + DAY, cover, closing,
          blob: file.slice(0, file.size, file.type)};
        await transaction('readwrite', store => store.put(row));
        await prune();
        changed();
        return selection(row);
      });
    },
    load() {
      return run(async () => {
        const token = await tab();
        const row = await transaction('readonly', (store, setResult) => {
          const request = store.get(token);
          request.onsuccess = () => setResult(request.result);
        });
        if (!row) return null;
        if (row.expires <= Date.now()) { await prune(); return null; }
        return selection(row);
      });
    },
    clear() {
      return run(async () => {
        const token = await tab();
        await transaction('readwrite', store => store.delete(token));
        changed();
      });
    }
  });

  const start = () => { run(async () => { await prune(); await tab(); }).catch(() => {}); };
  window.addEventListener('pagehide', () => {
    clearTimeout(expiryTimer);
    if (releaseLock) releaseLock();
    releaseLock = tabPromise = undefined;
  });
  window.addEventListener('pageshow', event => { if (event.persisted) start(); });
  start();
})();
