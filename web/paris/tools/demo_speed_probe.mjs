import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--use-angle=metal','--ignore-gpu-blocklist','--enable-unsafe-swiftshader']});
const page=await browser.newPage({viewport:{width:1400,height:880}});
const errs=[];page.on('console',m=>{const t=m.text();if(t.includes('error')||t.includes('失败'))errs.push(t.slice(0,100));});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(6000);
const init=await page.evaluate(()=>({s:window.__PARIS__.getState(),glb:window.__PARIS__.runtime.scene?.getStats?.().usingGlb,audit:window.__PARIS__.runtime.scene?.getAudit?.()}));
console.log('INIT',JSON.stringify(init).slice(0,400));
await page.evaluate(()=>window.__PARIS__.runtime.audio?.setMuted?.(true));
for(let i=0;i<8;i++){await page.waitForTimeout(5000);console.log('T',JSON.stringify(await page.evaluate(()=>({t:window.__PARIS__.runtime.t|0,ph:window.__PARIS__.runtime.phaseIndex,msgs:document.querySelectorAll('.msg').length,ev:!!document.querySelector('#evImg')?.getAttribute('src')}))));}
console.log('ERRS',JSON.stringify(errs.slice(0,4)));
await browser.close();
