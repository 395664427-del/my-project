import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required','--use-angle=metal','--ignore-gpu-blocklist','--enable-unsafe-swiftshader']});
for (const [name,t] of [['main',0],['clash',250]]) {
  const page=await browser.newPage({viewport:{width:1920,height:1080}});
  await page.goto(`http://127.0.0.1:8899/paris/?intro=0&modal=0${t?`&t=${t}`:''}`,{waitUntil:'load',timeout:30000});
  await page.waitForTimeout(14000);
  console.log(name,JSON.stringify(await page.evaluate(()=>({s:window.__PARIS__.getState(),real:window.__PARIS__.realfeedsActive,errs:window.__PARIS__.getState().errors,feed:!!window.__PARIS__.runtime.realFeeds,text:(document.getElementById('collabCard')?.innerText||'').slice(0,100)}))));
  await page.screenshot({path:`/tmp/real1920_${name}.png`,timeout:15000}).catch(e=>console.log('SHOTERR',String(e).slice(0,80)));
  await page.close();
}
await browser.close();
