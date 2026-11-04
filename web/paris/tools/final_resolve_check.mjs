import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required','--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1600,height:950}});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0&t=430',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(14000);
console.log(JSON.stringify(await page.evaluate(()=>({s:window.__PARIS__.getState(),drawer:document.getElementById('reportDrawer')?.hidden,title:(document.getElementById('rdFrame')?.srcdoc||'').match(/<title>([^<]*)<\/title>/)?.[1],html:(document.getElementById('rdFrame')?.srcdoc||'').length,previews:Object.keys(window.__PARIS__.evidencePreviews||{}).length})),null,1));
await browser.close();
