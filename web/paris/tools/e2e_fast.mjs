import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal','--ignore-gpu-blocklist','--enable-unsafe-swiftshader'] });
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
const errs=[];
page.on('console', m => { const t=m.text(); if(t.includes('error')||t.includes('失败')||t.includes('降级')) errs.push(t.slice(0,180)); });
page.on('pageerror', e => errs.push('PAGEERROR '+e.message.slice(0,180)));
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0&speed=8', { waitUntil:'load', timeout:30000 });
await page.waitForTimeout(5000);
const st=await page.evaluate(()=>({s:window.__PARIS__?.getState?.(), glb:window.__PARIS__?.runtime?.scene?.getStats?.().usingGlb}));
console.log('INIT',JSON.stringify(st).slice(0,300));
if(!st.s?.sceneReal||!st.s?.agentReal){ console.log('NOTREAL',errs.slice(0,4)); await browser.close(); process.exit(0); }
await page.evaluate(()=>window.__PARIS__.runtime.audio?.setMuted?.(true));
for(let i=0;i<14;i++){
  await page.waitForTimeout(4000);
  const s=await page.evaluate(()=>{const P=window.__PARIS__,r=P.runtime;
    return {t:+r.t.toFixed(1),ph:r.phaseIndex,msgs:document.querySelectorAll('.msg').length,ev:!!document.querySelector('#evImg')?.getAttribute('src'),
      rep:!!document.querySelector('#reportSheet, #reportModal, .report-sheet, .report-modal') && document.querySelector('#reportSheet, #reportModal, .report-sheet, .report-modal').offsetParent!==null,
      threat:document.querySelector('#threatLevel')?.textContent?.trim(), err:P.errors?.slice(0,2)};});
  console.log('T',JSON.stringify(s));
  if(i===9){ try{await page.screenshot({path:'/tmp/e2e_fast_mid.png',timeout:6000});console.log('SHOT mid');}catch(e){console.log('SHOTERR',String(e).slice(0,80));} }
}
// report panel
const rep=await page.evaluate(async()=>{try{const a=window.__PARIS__.runtime.agent; const p=await Promise.race([a.generateReport(),new Promise(r=>setTimeout(()=>r({timeout:true}),6000))]); return {ok:!!p, timeout:p?.timeout, hasHtml:!!p?.html, ev:p?.evidenceCount};}catch(e){return {err:String(e).slice(0,200)};}});
console.log('REPORT',JSON.stringify(rep));
await page.evaluate(()=>window.__PARIS__.ui?.openReport?.());
await page.waitForTimeout(1200);
try{await page.screenshot({path:'/tmp/e2e_report.png',timeout:6000});console.log('SHOT report');}catch(e){console.log('SHOTERR2',String(e).slice(0,80));}
const repVisible=await page.evaluate(()=>Array.from(document.querySelectorAll('[id*="report" i],[class*="report" i]')).filter(e=>e.offsetParent!==null).map(e=>({id:e.id,cls:String(e.className).slice(0,50),h:e.getBoundingClientRect().height})).slice(0,6));
console.log('REPUI',JSON.stringify(repVisible));
// command
const cmd=await page.evaluate(async()=>{try{const a=window.__PARIS__.runtime.agent; const r=await Promise.race([a.command('预测未来十分钟人流并给出警力建议'),new Promise(res=>setTimeout(()=>res({timeout:true}),6000))]); return {timeout:r?.timeout, text:r?.text?.slice(0,200), intent:r?.intent};}catch(e){return {err:String(e).slice(0,200)};}});
console.log('CMD',JSON.stringify(cmd));
await page.waitForTimeout(1200);
const after=await page.evaluate(()=>({n:document.querySelectorAll('.msg').length, txt:(document.querySelector('#agentList')?.innerText||'').slice(-300)}));
console.log('AFTER',before=>before, JSON.stringify(after).slice(0,500));
console.log('ERRORS',JSON.stringify(errs.slice(0,8)));
await browser.close();
