// Submit one operator-authorized Teams message through the staging UI.
// The parent reconciles provider receipts. A dispatch marker prevents replay.
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const origin = 'https://amr-teams-controlled-staging-uq1u.onrender.com';

async function main() {
  const {cookie, folder, message, setup} = JSON.parse(fs.readFileSync(0,'utf8'));
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE,headless:true});
  try {
    const ctx = await browser.newContext({viewport:{width:1440,height:960},serviceWorkers:'block'});
    await ctx.addCookies([{name:'ppt_studio_session',value:cookie,url:origin,httpOnly:true,sameSite:'Strict'}]);
    await ctx.route('**/*',route=>{
      const req=route.request(), url=new URL(req.url());
      if(['blob:','data:'].includes(url.protocol))return route.continue();
      if(url.origin!==origin)return route.abort();
      if(['GET','HEAD'].includes(req.method()))return route.continue();
      if(req.method()!=='POST'||url.pathname!=='/api/chat')return route.abort();
      const body=req.postDataJSON();
      if(body.message!==message||body.settings?.model!=='openai')return route.abort();
      try {fs.writeFileSync(path.join(folder,'dispatch.json'),JSON.stringify({time:new Date().toISOString()}),{flag:'wx'});}
      catch {return route.abort();}
      return route.continue();
    });
    const page=await ctx.newPage();
    const ready=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/history'&&r.ok(),{timeout:80000});
    ready.catch(()=>{});
    for(let i=0;i<4;i++){
      try{await page.goto(origin,{waitUntil:'domcontentloaded'});break;}
      catch(error){if(i===3)throw error;}
    }
    const state=await (await ready).json();
    if(!state.nativeAgent || state.personalTrial)throw Error('Expected the dedicated acceptance session.');
    if(setup){
      await page.getByRole('button',{name:'Deck settings',exact:true}).last().click();
      await page.getByLabel('Number of slides').fill(String(setup.count));
      await page.getByLabel('Output language').selectOption(setup.language);
      await page.getByLabel('Audience',{exact:true}).fill(setup.audience);
      await page.getByLabel('Model',{exact:true}).selectOption('openai');
      await page.getByRole('button',{name:'Save settings',exact:true}).click();
    }
    const answer=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/chat'&&r.request().method()==='POST',{timeout:160000});
    answer.catch(()=>{});
    await page.locator('#message').fill(message);await page.locator('#send').click();
    const response=await answer;
    if(!response.ok())throw Error('Hosted turn returned HTTP '+response.status());
    const plan=await response.json();delete plan.sessionId;
    fs.writeFileSync(path.join(folder,'plan.json'),JSON.stringify(plan,null,2));
    await page.screenshot({path:path.join(folder,'conversation.png')});
  }finally{await browser.close();}
}
main().catch(e=>{console.error(String(e.message).split('Call log:')[0]);process.exitCode=1;});
