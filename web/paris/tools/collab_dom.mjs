import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required','--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1600,height:950}});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(8000);
console.log(JSON.stringify(await page.evaluate(()=>{const c=document.getElementById('collabCard');const r=c?.getBoundingClientRect();return {state:window.__PARIS__.getState(),real:window.__PARIS__.runtime.realfeedsActive,card:c?{w:r.width,h:r.height,text:c.innerText.slice(0,400),html:c.innerHTML.length}:null,chain:c?.querySelector('#collabChain')?.innerHTML.slice(0,400),mPersons:document.getElementById('mPersons')?.textContent,trend:document.getElementById('threatTrend')?.textContent,feeds:Array.from(document.querySelectorAll('#feedRow video')).length};}),null,1));
await browser.close();
