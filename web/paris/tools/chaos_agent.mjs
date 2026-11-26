import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required','--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1400,height:850}});
await page.goto('http://127.0.0.1:18898/web/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000}); await page.waitForTimeout(5000); await page.mouse.click(600,500);
await page.evaluate(()=>window.__PARIS__.agent.jumpTo('clash')); await page.waitForTimeout(4000);
console.log(JSON.stringify(await page.evaluate(()=>({seg:window.__PARIS__.agent.getState().segmentId,chaos:window.__PARIS__.runtime.audio.state().chaos,amb:window.__PARIS__.runtime.audio.state().ambience,lastSfx:window.__PARIS__.runtime.audio.state().lastSfx}))));
await browser.close();
