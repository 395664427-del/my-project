import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required','--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1600,height:950}});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(3500); await page.fill('#cmdInput','现在广场什么情况？哪一路最值得关注？'); await page.press('#cmdInput','Enter'); await page.waitForTimeout(8000);
console.log(JSON.stringify(await page.evaluate(()=>{const m=[...document.querySelectorAll('#agentList .msg')].slice(-3).map(n=>({src:n.querySelector('.src-chip')?.textContent,text:n.querySelector('.msg-body')?.innerText.slice(0,1000),html:n.querySelector('.msg-body')?.innerHTML.slice(0,1200)}));const el=document.querySelector('#agentList .msg:last-child .msg-body');return {m, style:el?{white:getComputedStyle(el).whiteSpace,wrap:getComputedStyle(el).overflowWrap,word:getComputedStyle(el).wordBreak,width:el.getBoundingClientRect().width}:null,app:getComputedStyle(document.querySelector('.app')).gridTemplateColumns,sw:document.documentElement.scrollWidth};}),null,1).slice(0,6000));
await browser.close();
