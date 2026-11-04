import { chromium } from 'playwright-core';
import fs from 'fs';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required','--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1600,height:950}});
for (let attempt=0; attempt<2; attempt++) {
  await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0&t=250',{waitUntil:'load',timeout:30000});
  await page.waitForTimeout(11000);
  const st=await page.evaluate(()=>({s:window.__PARIS__.getState(),using:window.__PARIS__.scene?.getStats?.().usingGlb,previews:Object.keys(window.__PARIS__?.evidencePreviews||{}).length}));
  console.log('STATE',attempt,JSON.stringify(st));
  if (st.s.feedsReal && st.using) break;
}
await page.evaluate(async()=>{const a=window.__PARIS__.runtime.agent;await a.generateReport();window.__PARIS__.ui.openReport();});
await page.waitForTimeout(1200);
const info=await page.evaluate(()=>{const f=document.getElementById('rdFrame');const html=f?.srcdoc||'';const m=[...html.matchAll(/data:image\/jpeg;base64,([^"']+)/g)];if(m[0])window.__evb64=m[0][1];return {imgs:m.length,lens:m.map(x=>x[1].length),previews:Object.keys(window.__PARIS__?.evidencePreviews||{}).length};});
console.log('INFO',info);
const b64=await page.evaluate(()=>window.__evb64||''); if(b64) fs.writeFileSync('/tmp/evreal.jpg',Buffer.from(b64,'base64'));
await page.evaluate(()=>{const f=document.getElementById('rdFrame');try{f.contentWindow.scrollTo(0,1100);}catch(e){}});
await page.waitForTimeout(500);
await page.screenshot({path:'/tmp/report_real2.png',timeout:12000}).catch(e=>console.log('SHOT',String(e).slice(0,50)));
await browser.close();
