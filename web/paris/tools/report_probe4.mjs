import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal','--ignore-gpu-blocklist'] });
const page = await browser.newPage({ viewport: { width: 1400, height: 950 } });
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0&speed=8',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(16000);
const r=await page.evaluate(async()=>{
 const a=window.__PARIS__.runtime.agent; const p=await a.generateReport(); await new Promise(r=>setTimeout(r,800));
 const f=document.querySelector('#rdFrame'); const s=f?.srcdoc||'';
 return {htmlLen:(p?.html||'').length, sLen:s.length, title:(s.match(/<title>([^<]*)<\/title>/)||[])[1], hasPending:s.includes('尚未生成'), head:s.slice(0,180), bodyText:s.replace(/<[^>]+>/g,' ').replace(/\s+/g,' ').slice(0,300)};
});
console.log(JSON.stringify(r,null,1));
await page.screenshot({path:'/tmp/report_shot2.png', timeout:8000}).catch(e=>console.log('SHOTERR',String(e).slice(0,60)));
await browser.close();
