import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1400,height:900}});
const logs=[];page.on('console',m=>{if(m.text().includes('GLB')||m.text().includes('scene'))logs.push(m.text().slice(0,180));});
await page.goto('http://127.0.0.1:18898/web/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(10000);
console.log(JSON.stringify(await page.evaluate(()=>({glbSize:window.__glbSize,stats:window.__PARIS__.scene?.getStats?.(),using:window.__PARIS__.scene?.getStats?.().usingGlb})),null,1));
console.log(logs.slice(-10));
await browser.close();
