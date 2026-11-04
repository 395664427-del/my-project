import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal','--ignore-gpu-blocklist'] });
const page=await browser.newPage({viewport:{width:1600,height:900}});
const errs=[]; page.on('console',m=>{if(m.text().includes('error'))errs.push(m.text().slice(0,120));});
await page.goto('http://127.0.0.1:8899/paris/',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(2500);
const intro=await page.evaluate(()=>({intro:!!document.querySelector('#intro')&&!document.querySelector('#intro').hidden, enter:!!document.querySelector('#introEnter'), text:(document.querySelector('#intro')?.innerText||'').slice(0,200)}));
console.log('INTRO',JSON.stringify(intro));
const btn=page.locator('#introEnter'); if(await btn.count()){await btn.click(); console.log('clicked enter');}
await page.waitForTimeout(9000);
const r=await page.evaluate(()=>({state:window.__PARIS__.getState(), muted:window.__PARIS__.runtime.audio?.isMuted?.(), audio:window.__PARIS__.runtime.audioReal, subtitle:document.querySelector('#subtitle')?.textContent?.trim(), introHidden:document.querySelector('#intro')?.hidden, audioEls:Array.from(document.querySelectorAll('audio')).map(a=>({paused:a.paused,src:a.currentSrc.slice(-30),t:a.currentTime})).slice(0,3)}));
console.log('AFTER',JSON.stringify(r).slice(0,900));
console.log('ERRS',JSON.stringify(errs.slice(0,5)));
await browser.close();
