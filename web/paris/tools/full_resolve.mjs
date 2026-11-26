import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--use-angle=metal','--ignore-gpu-blocklist','--enable-unsafe-swiftshader']});
const page=await browser.newPage({viewport:{width:1400,height:880}});
const errs=[]; page.on('console',m=>{const t=m.text();if(t.includes('error')||t.includes('失败'))errs.push(t.slice(0,120));});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0&speed=8',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(5000);
await page.evaluate(()=>window.__PARIS__.runtime.audio?.setMuted?.(true));
for(let i=0;i<14;i++){await page.waitForTimeout(4000);const s=await page.evaluate(()=>({t:window.__PARIS__.runtime.t|0,ph:window.__PARIS__.runtime.phaseIndex,msgs:document.querySelectorAll('.msg').length,ev:!!document.querySelector('#evImg')?.getAttribute('src'),drawer:document.querySelector('#reportDrawer')?{hidden:document.querySelector('#reportDrawer').hidden}:null,title:(document.querySelector('#rdFrame')?.srcdoc||'').match(/<title>([^<]*)<\/title>/)?.[1]}));if(i%3===0)console.log('T',JSON.stringify(s));}
const r=await page.evaluate(()=>({state:window.__PARIS__.getState(),drawer:document.querySelector('#reportDrawer')?{hidden:document.querySelector('#reportDrawer').hidden,w:document.querySelector('#reportDrawer').getBoundingClientRect().width}:null,title:(document.querySelector('#rdFrame')?.srcdoc||'').match(/<title>([^<]*)<\/title>/)?.[1],hasSummary:(document.querySelector('#rdFrame')?.srcdoc||'').includes('事件摘要'),msgs:document.querySelectorAll('.msg').length}));
console.log('FINAL',JSON.stringify(r).slice(0,700));
console.log('ERRS',JSON.stringify(errs.slice(0,5)));
await browser.close();
