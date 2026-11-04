import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal','--ignore-gpu-blocklist','--enable-unsafe-swiftshader'] });
const page = await browser.newPage({ viewport: { width: 1600, height: 900 } });
const errs=[];
page.on('console', m => { const t=m.text(); if(t.includes('error')||t.includes('失败')||t.includes('降级')) errs.push(t.slice(0,160)); });
page.on('pageerror', e => errs.push('PAGEERROR '+e.message.slice(0,160)));
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0&speed=8', { waitUntil:'load', timeout:30000 });
await page.waitForTimeout(5000);
const st=await page.evaluate(()=>({s:window.__PARIS__?.getState?.(), glb:window.__PARIS__?.runtime?.scene?.getStats?.().usingGlb}));
console.log('INIT',JSON.stringify(st).slice(0,260));
await page.evaluate(()=>window.__PARIS__.runtime.audio?.setMuted?.(true));
for(let i=0;i<10;i++){
  await page.waitForTimeout(5000);
  const s=await page.evaluate(()=>{const P=window.__PARIS__,r=P.runtime;return {t:+r.t.toFixed(0),ph:r.phaseIndex,msgs:document.querySelectorAll('.msg').length,ev:!!document.querySelector('#evImg')?.getAttribute('src'),errs:P.errors?.length};});
  console.log('T',JSON.stringify(s));
}
const cmd=await page.evaluate(async()=>{const a=window.__PARIS__.runtime.agent;const r=await Promise.race([a.command('预测未来十分钟人流并给出警力建议'),new Promise(res=>setTimeout(()=>res({timeout:true}),8000))]);return {timeout:!!r?.timeout,text:(r?.text||'').slice(0,160),intent:r?.intent};});
console.log('CMD',JSON.stringify(cmd));
const rep=await page.evaluate(async()=>{const a=window.__PARIS__.runtime.agent;const r=await Promise.race([a.generateReport(),new Promise(res=>setTimeout(()=>res({timeout:true}),8000))]);return {timeout:!!r?.timeout,html:!!r?.html,ev:r?.evidenceCount};});
console.log('REPORT',JSON.stringify(rep));
console.log('UI',await page.evaluate(()=>({msgs:document.querySelectorAll('.msg').length, reps:Array.from(document.querySelectorAll('[id*="report" i]')).map(e=>({id:e.id,vis:e.offsetParent!==null})).slice(0,6)})));
console.log('ERRORS',JSON.stringify(errs.slice(0,8)));
await browser.close();
