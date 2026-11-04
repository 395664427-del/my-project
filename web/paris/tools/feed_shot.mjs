import { chromium } from 'playwright-core'; import fs from 'fs';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal','--ignore-gpu-blocklist'] });
const page=await browser.newPage({viewport:{width:1280,height:800}});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(8000);
const arr=await page.evaluate(()=>Array.from(document.querySelectorAll('.feed-canvas')).map(c=>c.toDataURL('image/jpeg',0.85)));
arr.forEach((d,i)=>{ if(d) fs.writeFileSync(`/tmp/f_${i}.jpg`, Buffer.from(d.split(',')[1],'base64')); });
console.log('feeds',arr.length,arr.map(d=>d.length));
await browser.close();
