import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1600,height:950}});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(4000); await page.fill('#cmdInput','现在广场什么情况？'); await page.press('#cmdInput','Enter'); await page.waitForTimeout(9000);
console.log(JSON.stringify(await page.evaluate(()=>{const l=document.getElementById('agentList');return {scroll:{top:l.scrollTop,h:l.scrollHeight,ch:l.clientHeight},msgs:[...l.children].map(n=>({src:n.querySelector('.src-chip')?.textContent,body:n.querySelector('.msg-body')?.innerText.slice(0,80)})).slice(-8)}}),null,1).slice(0,3000));
await browser.close();
