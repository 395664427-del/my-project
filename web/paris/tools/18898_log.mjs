import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1200,height:800}});
const logs=[];page.on('console',m=>logs.push(m.text().slice(0,260)));
await page.goto('http://localhost:18898/web/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(9000);
console.log(logs.filter(x=>/scene|GLB|model|404|fail|CSP|Security/i.test(x)).slice(-20).join('\n'));
await browser.close();
