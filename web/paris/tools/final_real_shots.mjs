import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required','--use-angle=metal','--ignore-gpu-blocklist','--enable-unsafe-swiftshader']});
for (const [name,t] of [['main',0],['tension',150],['clash',250]]) {
  const page=await browser.newPage({viewport:{width:1920,height:1080}});
  await page.goto(`http://127.0.0.1:8899/paris/?intro=0&modal=0${t?`&t=${t}`:''}`,{waitUntil:'load',timeout:30000});
  await page.waitForTimeout(14000);
  const st=await page.evaluate(()=>({state:window.__PARIS__.getState(),collab:document.getElementById('collabCard')?.innerText.slice(0,220),feeds:Array.from(document.querySelectorAll('#feedRow canvas')).length,drawer:document.getElementById('reportDrawer')?.hidden}));
  console.log(name,JSON.stringify(st));
  await page.screenshot({path:`/tmp/final_real_${name}.png`,timeout:15000}).catch(e=>console.log('SHOT',String(e).slice(0,50)));
  await page.close();
}
// report at resolve
const page=await browser.newPage({viewport:{width:1600,height:950}});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0&t=430',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(12000);
console.log('RESOLVE',JSON.stringify(await page.evaluate(()=>({state:window.__PARIS__.getState(),drawer:document.getElementById('reportDrawer')?.hidden,title:(document.getElementById('rdFrame')?.srcdoc||'').match(/<title>([^<]*)<\/title>/)?.[1],has:!!(document.getElementById('rdFrame')?.srcdoc||'').length}))));
await page.screenshot({path:'/tmp/final_real_resolve.png',timeout:12000}).catch(e=>console.log('SHOT',String(e).slice(0,50)));
await browser.close();
