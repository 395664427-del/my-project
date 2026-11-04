import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal','--ignore-gpu-blocklist','--enable-unsafe-swiftshader'] });
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
const errs=[];
page.on('console', m => { const t=m.text(); if(t.includes('error')||t.includes('失败')||t.includes('降级')||t.includes('scene.js')) errs.push(t.slice(0,200)); });
page.on('pageerror', e => errs.push('PAGEERROR '+e.message.slice(0,200)));
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0&speed=8', { waitUntil:'load', timeout:30000 });
await page.waitForTimeout(6000);
const init=await page.evaluate(()=>({state:window.__PARIS__?.getState?.(), glb:window.__PARIS__?.runtime?.scene?.getStats?.().usingGlb}));
console.log('INIT', JSON.stringify(init).slice(0,500));
if(!init.state?.sceneReal || !init.state?.agentReal){ console.log('NOT REAL, abort'); console.log(errs); await browser.close(); process.exit(0); }
await page.evaluate(()=>{ try{ window.__PARIS__.runtime.audio?.setMuted?.(true); }catch(e){} });
let last='';
for (let i=0;i<16;i++){
  await page.waitForTimeout(4000);
  const s=await page.evaluate(()=>{
    const P=window.__PARIS__; const r=P?.runtime;
    return {t:+r.t.toFixed(1), phase:r.phaseIndex, msgs:document.querySelectorAll('.msg').length, ev:!!document.querySelector('#evImg')?.getAttribute('src'),
      report: Array.from(document.querySelectorAll('[id*="report" i], [class*="report" i]')).filter(e=>e.offsetParent!==null).map(e=>e.id||e.className).slice(0,4),
      threat:document.querySelector('#threatLevel')?.textContent?.trim(), errs:P.errors?.slice(0,2)};
  });
  const key=JSON.stringify(s); if(key!==last){ console.log('T',key); last=key; }
  if(i===8) await page.screenshot({path:'/tmp/e2e_real_mid.png'});
}
await page.screenshot({path:'/tmp/e2e_real_end.png'});
// commands
try {
  const before=await page.evaluate(()=>document.querySelectorAll('.msg').length);
  const res=await page.evaluate(()=>window.__PARIS__.runtime.agent.command('预测未来十分钟人流并给出警力建议'));
  await page.waitForTimeout(3000);
  const after=await page.evaluate(()=>({n:document.querySelectorAll('.msg').length, txt:(document.querySelector('#agentList')?.innerText||'').slice(-500)}));
  console.log('CMD', before, after.n, JSON.stringify(res).slice(0,300), after.txt.replace(/\s+/g,' ').slice(-300));
} catch(e){ console.log('CMDERR',String(e).slice(0,200)); }
console.log('ERRORS',JSON.stringify(errs.slice(0,10)));
await browser.close();
