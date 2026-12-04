const fs=require('node:fs'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const {checkPreviewViewports}=require('./check_preview_viewports.cjs');
const origin=process.env.STUDIO_URL || 'http://127.0.0.1:17144';
const out=path.resolve(process.argv[2] || 'native-teams-browser-run');
const cases={
 en:{count:5,topic:'Prepare a five-slide One Health briefing for extension advisers comparing public awareness and education about antimicrobial stewardship for farmers and veterinarians.'},
 ar:{count:10,topic:'حوكمة استخدام المضادات الحيوية في الماشية وتنسيق جمع البيانات والتوعية البيطرية في نهج الصحة الواحدة',audience:'مسؤولو الصحة العامة والبيطرية'},
 zh:{count:5,topic:'英国 UK-VARSS 2022 畜牧业兽用抗菌药物销售和使用监测简报',audience:'农业政策与监测团队'}
};
const lang=process.env.STUDIO_BENCH_LANGUAGE || 'en', testCase=cases[lang];
if(!testCase) throw Error('Use en, ar, or zh for STUDIO_BENCH_LANGUAGE');
if(process.env.STUDIO_BENCH_COUNT) testCase.count=Number(process.env.STUDIO_BENCH_COUNT);
if(process.env.STUDIO_BENCH_AUDIENCE) testCase.audience=process.env.STUDIO_BENCH_AUDIENCE;
const target=new URL(origin);
const staging=target.origin===process.env.PPT_ACCEPTANCE_STAGING_ORIGIN && target.origin===origin &&
  target.protocol==='https:' && /^amr-teams-controlled-staging(?:-[a-z0-9]+)?\.onrender\.com$/.test(target.hostname);
if(!['127.0.0.1','localhost','[::1]'].includes(target.hostname)&&!staging) throw Error('Use a loopback candidate or the explicitly selected staging origin');
if(staging&&!process.env.PPT_STUDIO_USER_PASSWORD) throw Error('The staging browser test needs its ordinary participant password');
fs.mkdirSync(out,{recursive:true});
(async()=>{
const profileRoot=path.resolve(process.env.STUDIO_BROWSER_PROFILE_ROOT||require('node:os').tmpdir());
const profile=fs.mkdtempSync(path.join(profileRoot,'amr-teams-edge-'));
const ctx=await chromium.launchPersistentContext(profile,{executablePath:process.env.CHROMIUM_EXECUTABLE || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',timeout:45000,headless:true,viewport:{width:1440,height:960},deviceScaleFactor:1,acceptDownloads:true,args:['--disable-background-networking','--disable-sync','--no-first-run','--disable-gpu']});
const page=ctx.pages()[0],r={responses:[],errors:[],external:[],networkFailures:[]};page.setDefaultTimeout(45000);
page.on('requestfailed',req=>r.networkFailures.push({method:req.method(),path:new URL(req.url()).pathname,error:req.failure()?.errorText}));
page.on('pageerror',e=>r.errors.push(String(e)));
page.on('response',x=>{const p=new URL(x.url()).pathname;if(p.startsWith('/api/'))r.responses.push([x.request().method(),p,x.status()])});
await ctx.route('**/*',route=>{const u=new URL(route.request().url());if(!['blob:','data:'].includes(u.protocol)&&u.origin!==origin){r.external.push(u.origin);return route.abort()}return route.continue()});
const snap=async n=>page.screenshot({path:path.join(out,n+'.png'),animations:'disabled'});
const read=pathname=>page.request.get(origin+pathname,{maxRetries:5});
const state=async()=>await (await read('/api/history')).json();
const save=()=>fs.writeFileSync(path.join(out,'browser.json'),JSON.stringify(r,null,2));
async function saveReports(label,publish=false) {
 let history=await state();
 if(publish){
   const response=await page.request.post(origin+'/api/export',{data:{template:history.settings.template},timeout:150000});
   if(!response.ok())throw Error('Could not export '+label+' for source verification: '+response.status());
   history=await response.json();
 }
 const files=history.versions.at(-1)?.files;
 for(const key of ['sources','qa']){
   if(!files?.[key]?.startsWith('/api/files/'))throw Error('Missing versioned '+key+' report');
   const response=await read(files[key]);
   if(!response.ok())throw Error('Could not read '+key+' report');
   fs.writeFileSync(path.join(out,label+'-'+key+'.json'),JSON.stringify(await response.json(),null,2));
 }
}
async function openDraftPreview(){
 for(let attempt=0;attempt<3;attempt++){
   await page.getByRole('button',{name:'Preview full PowerPoint',exact:true}).last().click();
   await page.locator('dialog.deck-review').waitFor();
   const result=await Promise.race([
     page.locator('dialog[data-ready-version="preview"]').waitFor({timeout:240000}).then(()=>true),
     page.locator('.review-status').filter({hasText:/failed to fetch|could not be opened|unavailable|could not be loaded|cannot be decoded/i}).waitFor({timeout:240000}).then(()=>false)
   ]);
   if(result)return;
   save();
   if(attempt===2)throw Error('Could not open draft preview: '+await page.locator('.review-status').innerText());
   await page.getByRole('button',{name:'Close full preview'}).click();
 }
}
async function waitForExportPreview(response) {
 const version=(await response.json()).versions.at(-1);
 if(!version?.id)throw Error('Missing published version');
 const ready=await page.waitForFunction(({id,count})=>{
   const dialog=document.querySelector('dialog.deck-review');
   if(dialog?.querySelector('.review-versions')?.value!==id)return false;
   const status=dialog.querySelector('.review-status');
   if(status?.querySelector('button'))return {error:status.textContent};
   const images=[...dialog.querySelectorAll('.review-page img')];
   const selected=images[Number(dialog.dataset.readyPage)-1];
   return dialog.dataset.readyVersion===id && images.length===count &&
     selected?.complete && selected.naturalWidth>0 && selected.src.includes('/'+id+'/');
 },{id:version.id,count:testCase.count},{timeout:200000});
 const result=await ready.jsonValue();
 if(result.error)throw Error('The saved export could not be previewed. '+result.error);
 const responseRows=await read(version.files.sources);
 if(!responseRows.ok())throw Error('Saved source report unavailable');
 for(const row of await responseRows.json()){
   if(!row.original_page)continue;
   await page.locator('.review-jump').nth(row.outputSlide-1).click();
   await page.locator('dialog[data-ready-page="'+row.outputSlide+'"]').waitFor({timeout:180000});
   await page.getByRole('button',{name:'Source · slide '+row.original_page,exact:true}).click();
   const sourceText=await page.locator('.review-drawer').innerText();
   if(!sourceText.includes(row.source_sha256)||
      (row.template_decision?.status==='source-preserved'&&!sourceText.includes(row.template_decision.reason))){
     throw Error('Source drawer differs from version '+version.id+', slide '+row.outputSlide);
   }
   await page.getByRole('button',{name:'Back to preview'}).click();
 }
}
try{
 await page.goto(origin+'/',{waitUntil:'domcontentloaded'});r.browser=ctx.browser().version();save();
 if(process.env.PPT_STUDIO_USER_PASSWORD){
   const gate=await read('/api/history');
   if(gate.status()!==401)throw Error('Unsigned visitor reached session history');
   await page.getByLabel('Access password').fill(process.env.PPT_STUDIO_USER_PASSWORD);
   await page.getByRole('button',{name:'Sign in',exact:true}).click();
   await page.getByLabel('Access password').waitFor({state:'hidden'});
   const participant=await (await read('/api/session')).json();
   if(participant.role!=='user'||(staging&&participant.modelAvailable)) throw Error('Expected the zero-spend participant role');
   r.participantGate=true;save();
 }
 r.start=await state();await snap('01-chat');
 await page.locator('#message').fill('Find original slides about veterinary antibiotic sales');
 const search=page.waitForResponse(x=>new URL(x.url()).pathname==='/api/chat' && x.ok());
 await page.locator('#send').click();
 const discovered=await (await search).json();
 if(!discovered.citations?.length||discovered.slides.length)throw Error('Discovery did not return standalone page citations');
 r.discovered=discovered.citations.map(c=>[c.sourceId,c.sourceSha256,c.page,c.reuseStatus]);
 if(lang!=='en'||testCase.audience||testCase.count!==5){
   await page.getByRole('button',{name:'Deck settings',exact:true}).last().click();
   await page.getByLabel('Number of slides').fill(String(testCase.count));
   await page.getByLabel('Output language').selectOption(lang);
   if(testCase.audience)await page.getByLabel('Audience',{exact:true}).fill(testCase.audience);
   await page.getByRole('button',{name:'Save settings',exact:true}).click();
 }
 const prompt=process.env.STUDIO_BRIEF || testCase.topic;
 await page.locator('#message').fill(prompt);await page.locator('#send').click();
 await page.getByRole('button',{name:'Preview full PowerPoint',exact:true}).last().waitFor();r.plan=await state();
 await page.getByRole('heading',{name:'Planned source pages'}).waitFor();
 await snap('02-native-plan');save();
 if(process.env.STUDIO_REPLACE_SLIDE_3){
   const before=(await state()).slides.map(s=>s.id);
   const reply=page.waitForResponse(x=>new URL(x.url()).pathname==='/api/chat' && x.ok());
   await page.locator('#message').fill(process.env.STUDIO_REPLACE_SLIDE_3);
   await page.locator('#send').click();
   const edited=await (await reply).json();
   const after=edited.slides.map(s=>s.id);
   r.replacement={before,after,reply:edited.reply};save();
   // The editable array contains source slides only. Output slide 3 follows the cover and first source slide.
   if(before.length!==after.length||before[1]===after[1]||before.some((id,i)=>i!==1&&after[i]!==id)||new Set(after).size!==after.length){
     throw Error('Replacement did not change exactly output slide 3');
   }
   r.initialPlan=r.plan;
   r.plan=await state();
   save();
 }
 await openDraftPreview();
 const imgs=page.locator('.review-page img');
 const draft=page.locator('.review-download');
 r.originalDownload=await draft.getAttribute('href');
 for(let i=0;i<testCase.count;i++){
   await page.locator('.review-jump').nth(i).click();
   await page.locator('dialog[data-ready-page="'+(i+1)+'"]').waitFor({timeout:180000});
 }
 r.rendered=await imgs.evaluateAll(es=>es.map(e=>({w:e.naturalWidth,h:e.naturalHeight,alt:e.alt})));
 await page.locator('.review-jump').first().click();
 if(lang==='ar' && await page.evaluate(()=>window.NATIVE_WORKSTATION_RENDERER)){
   const caption=page.locator('.review-rtl-caption p[dir="rtl"]');
   const title=await caption.innerText();
   if(title!==r.plan.topic)throw Error('Arabic preview caption differs from the planned cover');
   r.rtlCaption=title;
   await caption.scrollIntoViewIfNeeded();
   await snap('03-workstation-reading-order');
   await page.locator('.review-jump').first().click();
 }
 await snap('03-preview-cover');
 await page.locator('.review-jump').nth(1).click();await snap('04-original-slide');
 const src=page.locator('.review-controls button').filter({hasText:/Source · slide/}).first();await src.click();
 r.sourceDrawer=await page.locator('.review-drawer').innerText();await snap('05-source');
 await page.getByRole('button',{name:'Back to preview'}).click();
 r.previewFit={original:await checkPreviewViewports(page,out,'original')};
 const dlWait=page.waitForEvent('download');await page.locator('a.review-download').click();await (await dlWait).saveAs(path.join(out,'source-format.pptx'));
 await saveReports('source-format',true);
 await page.getByRole('button',{name:'Change template',exact:true}).click();
 await page.locator('.review-drawer select').selectOption('nsa');await snap('06-template');
 const exportReady=page.waitForResponse(x=>new URL(x.url()).pathname==='/api/export'&&x.status()===200,{timeout:160000});
 await page.getByRole('button',{name:'Apply & preview',exact:true}).click();await waitForExportPreview(await exportReady);
 r.previewFit.nsa=await checkPreviewViewports(page,out,'nsa');
 r.restyled=await state();
 await snap('07-nsa-preview');save();
 const nextWait=page.waitForEvent('download');await page.locator('a.review-download').click();await (await nextWait).saveAs(path.join(out,'NSA.pptx'));
 await saveReports('NSA');
 if(process.env.STUDIO_CUSTOM_TEMPLATE){
   await page.getByRole('button',{name:'Change template',exact:true}).click();
   await page.locator('.review-drawer select').selectOption('custom');
   await page.locator('.review-drawer input[type=file]').setInputFiles(process.env.STUDIO_CUSTOM_TEMPLATE);
   const customExport=page.waitForResponse(x=>new URL(x.url()).pathname==='/api/export' && x.ok(),{timeout:180000});
   await page.getByRole('button',{name:'Apply & preview',exact:true}).click();await waitForExportPreview(await customExport);
   r.previewFit.custom=await checkPreviewViewports(page,out,'custom');
   if((await state()).versions.at(-1)?.template!=='custom')throw Error('Custom design was not applied');
   const customDownload=page.waitForEvent('download');
   await page.locator('a.review-download').click();await (await customDownload).saveAs(path.join(out,'custom.pptx'));
   await saveReports('custom');
   await snap('08-custom-preview');r.customPreview=true;
 }
 const lastVersion=await page.locator('.review-versions').inputValue();
 await page.locator('.review-versions').selectOption('preview');
 await page.locator('dialog[data-ready-version="preview"]').waitFor({timeout:180000});
 if(await draft.getAttribute('href')!==r.originalDownload)throw Error('Returning to the draft changed its download');
 const restored=await (await read(r.originalDownload)).body();
 if(!restored.equals(fs.readFileSync(path.join(out,'source-format.pptx'))))throw Error('Restyling changed the original preview package');
 await page.locator('.review-versions').selectOption(lastVersion);
 await page.locator('dialog[data-ready-version="'+lastVersion+'"]').waitFor({timeout:180000});
 await page.getByRole('button',{name:'Close full preview'}).click();
 await page.getByRole('button',{name:'Shared files',exact:true}).last().click();await snap('08-files');
 if (r.errors.length || r.external.length || r.rendered.length!==testCase.count || r.rendered.some(x=>!x.w||!x.h)) throw Error('Review browser.json for preview dimensions or browser errors');
 r.ok=true;
}catch(e){r.ok=false;r.problem=String(e).split('Call log:')[0].trim();r.visible=(await page.locator('body').innerText()).slice(-1800);await snap('browser-unfinished');process.exitCode=1}
finally{
 save();console.log(JSON.stringify({ok:r.ok,error:r.problem,rendered:r.rendered?.length,slides:r.plan?.slides?.length}));
 await ctx.close();
 if(path.dirname(profile)===profileRoot&&path.basename(profile).startsWith('amr-teams-edge-')){
   fs.rmSync(profile,{recursive:true,force:true,maxRetries:4,retryDelay:200});
 }
}
})().catch(e=>{console.error(e);process.exitCode=1});
