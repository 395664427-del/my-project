import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal','--ignore-gpu-blocklist','--enable-unsafe-swiftshader'] });
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
const errs=[];
page.on('console', m => { const t=m.text(); if(t.includes('error')||t.includes('失败')||t.includes('降级')) errs.push(t.slice(0,200)); });
page.on('pageerror', e => errs.push('PAGEERROR '+e.message.slice(0,200)));
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0&speed=8', { waitUntil:'load', timeout:30000 });
await page.waitForTimeout(3500);
await page.evaluate(()=>{ try{ window.__PARIS__.runtime.audio?.setMuted?.(true); }catch(e){} });
let last=null;
for (let i=0;i<18;i++){
  await page.waitForTimeout(4000);
  const s=await page.evaluate(()=>{
    const P=window.__PARIS__; const r=P?.runtime;
    return {
      t:+(r?.t||0).toFixed(1), phase:r?.phaseIndex, state:P?.getState?.(),
      msgs:document.querySelectorAll('#agentList .msg, .agent-list .msg').length,
      ev:!!document.querySelector('#evImg')?.getAttribute('src'),
      threat:document.querySelector('#threatLevel')?.textContent?.trim(),
      coverage:document.querySelector('#statCoverage')?.textContent?.trim(),
      report:!!document.querySelector('#reportModal, #reportSheet'),
      errs:P?.errors?.slice(0,3),
    };
  });
  if(JSON.stringify(s)!==JSON.stringify(last)){ console.log('T',JSON.stringify(s)); last=s; }
  if(i===8) await page.screenshot({path:'/tmp/e2e_mid.png'});
}
await page.screenshot({path:'/tmp/e2e_end.png'});
// command test
try {
  const before=await page.evaluate(()=>document.querySelectorAll('.msg').length);
  await page.evaluate(()=>window.__PARIS__.runtime.agent?.command?.('预测未来十分钟人流并给出警力建议'));
  await page.waitForTimeout(4000);
  const after=await page.evaluate(()=>({n:document.querySelectorAll('.msg').length, txt:(document.querySelector('#agentList')?.innerText||'').slice(-600)}));
  console.log('CMD',before,after.n,after.txt.replace(/\s+/g,' ').slice(-400));
} catch(e){ console.log('CMD ERR',String(e).slice(0,200)); }
console.log('ERRORS',JSON.stringify(errs.slice(0,10)));
await browser.close();
