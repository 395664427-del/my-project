import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal','--ignore-gpu-blocklist'] });
const page = await browser.newPage({ viewport: { width: 1200, height: 800 } });
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0&speed=8',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(8000);
const r=await page.evaluate(async()=>{
 const P=window.__PARIS__, a=P.runtime.agent, ui=P.ui;
 let calls=0, last=null;
 const orig=ui.showReport;
 ui.showReport=function(p){calls++;last=p;return orig.apply(this,arguments);};
 const p=await a.generateReport();
 await new Promise(r=>setTimeout(r,800));
 return {calls, hasHtml:!!p?.html, same:ui===P.ui, reportHtmlLen:(document.querySelector('#rdFrame')?.srcdoc||'').length, pending:(document.querySelector('#rdFrame')?.srcdoc||'').includes('尚未生成')};
});
console.log(JSON.stringify(r,null,1));
await browser.close();
