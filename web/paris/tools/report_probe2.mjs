import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal','--ignore-gpu-blocklist'] });
const page = await browser.newPage({ viewport: { width: 1200, height: 800 } });
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0&speed=8',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(8000);
const r=await page.evaluate(async()=>{
 const a=window.__PARIS__.runtime.agent;
 let gotReport=null, msg=0;
 a.on('report', r=>{gotReport=r;});
 a.on('message', ()=>{msg++;});
 const p=await a.generateReport();
 await new Promise(r=>setTimeout(r,500));
 return {hasOn:typeof a.on, reportReturned:!!p, gotReport:!!gotReport, ev:p?.evidenceCount, msg, events:Object.keys(a).slice(0,20)};
});
console.log(JSON.stringify(r,null,1));
await browser.close();
