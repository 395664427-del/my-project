import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal','--ignore-gpu-blocklist','--enable-unsafe-swiftshader'] });
const page=await browser.newPage({viewport:{width:1600,height:950}});
const errs=[]; page.on('console',m=>{const t=m.text();if(t.includes('error')||t.includes('失败'))errs.push(t.slice(0,120));});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(9000);
await page.evaluate(async()=>{const a=window.__PARIS__.runtime.agent; if(a.jumpTo) await a.jumpTo(495);});
await page.waitForTimeout(6000);
let r=await page.evaluate(()=>{const d=document.querySelector('#reportDrawer');const f=document.querySelector('#rdFrame');return {state:window.__PARIS__.getState(), drawer:d?{hidden:d.hidden,w:d.getBoundingClientRect().width}:null, title:(f?.srcdoc||'').match(/<title>([^<]*)<\/title>/)?.[1], hasReport:(f?.srcdoc||'').includes('事件摘要'), msgs:document.querySelectorAll('.msg').length, ev:document.querySelectorAll('.msg .sev-l4, .msg.sev-l4').length};});
console.log('RESOLVE',JSON.stringify(r).slice(0,700));
if(!r.drawer||r.drawer.hidden){await page.click('#btnReport').catch(()=>{});await page.waitForTimeout(1000);r=await page.evaluate(()=>{const d=document.querySelector('#reportDrawer');const f=document.querySelector('#rdFrame');return {hidden:d?.hidden,title:(f?.srcdoc||'').match(/<title>([^<]*)<\/title>/)?.[1],hasReport:(f?.srcdoc||'').includes('事件摘要')};});console.log('CLICKED',JSON.stringify(r));}
await page.screenshot({path:'/tmp/resolve_report.png',timeout:10000}).catch(e=>console.log('SHOTERR',String(e).slice(0,60)));
console.log('ERRS',JSON.stringify(errs.slice(0,5)));
await browser.close();
