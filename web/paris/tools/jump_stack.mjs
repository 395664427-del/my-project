import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required','--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1400,height:900}});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0&t=150',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(9000);
console.log(JSON.stringify(await page.evaluate(()=>window.__PARIS__.getState().errors),null,1));
await browser.close();
