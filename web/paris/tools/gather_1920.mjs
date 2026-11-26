import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required','--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1920,height:1080}});
await page.goto('http://127.0.0.1:18898/web/paris/?intro=0&modal=0&t=100',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(14000);
console.log(JSON.stringify(await page.evaluate(()=>({s:window.__PARIS__.getState(),using:window.__PARIS__.scene?.getStats?.().usingGlb,kind:document.getElementById('evKind')?.textContent,ev:!!document.getElementById('evImg')?.src,audio:window.__PARIS__.runtime.audio?.state?.()})),null,1).slice(0,900));
await page.screenshot({path:'/tmp/gather_1920.png',timeout:12000}).catch(e=>console.log('SHOT',String(e).slice(0,50)));
await browser.close();
