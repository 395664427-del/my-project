import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required','--use-angle=metal','--ignore-gpu-blocklist','--enable-unsafe-swiftshader']});
for (const [name,t] of [['tension',150],['clash',245],['resolve',430]]) {
  const page=await browser.newPage({viewport:{width:1600,height:950}});
  await page.goto(`http://127.0.0.1:8899/paris/?intro=0&modal=0&t=${t}`,{waitUntil:'load',timeout:30000});
  await page.waitForTimeout(9000);
  console.log(name,JSON.stringify(await page.evaluate(()=>({state:window.__PARIS__.getState(),real:window.__PARIS__.realfeedsActive,phase:window.__PARIS__.runtime.agent?.getState?.().segmentId,m:window.__PARIS__.runtime.realFeeds?.getMetrics?.().persons,collab:document.getElementById('collabCard')?.innerText.slice(0,160),feedText:Array.from(document.querySelectorAll('#feedRow canvas')).length}))));
  await page.screenshot({path:`/tmp/real_${name}.png`,timeout:12000}).catch(e=>console.log('SHOT',String(e).slice(0,50)));
  await page.close();
}
await browser.close();
