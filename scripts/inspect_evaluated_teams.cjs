// Read the signed-in, already-evaluated Teams history. All HTTP writes are blocked.
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

(async () => {
  const {origin, cookie, count, directory} = JSON.parse(fs.readFileSync(0, 'utf8'));
  const target = new URL(origin);
  if (target.origin !== origin || (target.protocol !== 'https:' &&
      !['localhost', '127.0.0.1', '[::1]'].includes(target.hostname))) throw Error('Invalid staging origin');
  const browser = await chromium.launch({headless:true,
    executablePath:process.env.CHROMIUM_EXECUTABLE || undefined,
    args:['--disable-background-networking','--disable-sync','--no-first-run']});
  try {
    const ctx = await browser.newContext({serviceWorkers:'block', viewport:{width:1440,height:960}});
    await ctx.addCookies([{name:'ppt_studio_session',value:cookie,url:origin,sameSite:'Strict',httpOnly:true}]);
    const denied = [];
    await ctx.route('**/*', route => {
      const request = route.request(), url = new URL(request.url());
      if ((!['blob:','data:'].includes(url.protocol) && url.origin !== origin) ||
          !['GET','HEAD'].includes(request.method())) {
        denied.push({method:request.method(),sameOrigin:url.origin === origin});
        return route.abort();
      }
      return route.continue();
    });
    const page = await ctx.newPage();
    const history = page.waitForResponse(r => new URL(r.url()).pathname === '/api/history' && r.ok());
    await page.goto(origin+'/', {waitUntil:'domcontentloaded'});
    const snapshot = await (await history).json();
    if (snapshot.slides.length+1 !== count) throw Error('Cached history page count differs');
    await page.getByRole('button',{name:'Preview full PowerPoint',exact:true}).last().click();
    await page.locator('dialog[data-ready-version="preview"]').waitFor({timeout:180000});
    for(let i=0;i<count;i++){
      await page.locator('.review-jump').nth(i).click();
      await page.locator('dialog[data-ready-page="'+(i+1)+'"]').waitFor({timeout:180000});
    }
    await page.locator('.review-jump').first().click();
    await page.waitForFunction(n => {
      const images = [...document.querySelectorAll('.review-page img')];
      return images.length===n && images.every(i => i.complete && i.naturalWidth>0 && i.naturalHeight>0);
    }, count, {timeout:180000});
    await page.screenshot({path:path.join(directory,'browser-cover.png'),animations:'disabled'});
    const pages = await page.locator('.review-page img').evaluateAll(imgs =>
      imgs.map(i => ({width:i.naturalWidth,height:i.naturalHeight})));
    await page.locator('.review-jump').nth(1).click();
    await page.screenshot({path:path.join(directory,'browser-source-slide.png'),animations:'disabled'});
    if (denied.some(x => x.method!=='GET' && x.method!=='HEAD')) throw Error('UI attempted a write');
    fs.writeFileSync(path.join(directory,'browser.json'),JSON.stringify({
      browser:browser.version(), visiblePageCount:pages.length, pages, blockedRequests:denied,
      sourceSequence:snapshot.slides.map(s=>s.id)
    },null,2));
  } finally { await browser.close(); }
})().catch(() => { console.error('Signed-in read-only browser check failed.'); process.exitCode=1; });
