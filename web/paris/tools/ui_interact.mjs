import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal','--ignore-gpu-blocklist','--enable-unsafe-swiftshader'] });
const page=await browser.newPage({viewport:{width:1600,height:900}});
const errs=[]; page.on('pageerror',e=>errs.push(e.message.slice(0,120)));
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(9000);
// click a camera label/overlay
const camSel=['[data-cam="cam-03"]','.cam-marker','.cam-label','#cam-overlays .cam-chip'].join(',');
let cam=await page.locator(camSel).first();
console.log('cam count',await page.locator(camSel).count());
if(await page.locator(camSel).count()){ await page.locator(camSel).first().click({timeout:2000}).catch(()=>{}); await page.waitForTimeout(1200); }
console.log('modal',await page.evaluate(()=>({modal:Array.from(document.querySelectorAll('.modal,.camera-modal,[id*="camModal"]')).filter(e=>e.offsetParent!==null).map(e=>e.id||e.className).slice(0,4)})));
// close modal
await page.keyboard.press('Escape').catch(()=>{});
await page.waitForTimeout(400);
// quick command chip
const before=await page.evaluate(()=>document.querySelectorAll('.msg').length);
const chips=page.locator('.chip, .quick-chip, #cmdChips button, .cmd-chip');
console.log('chips',await chips.count());
if(await chips.count()){ await chips.nth(1).click({timeout:2000}).catch(()=>{}); }
await page.waitForTimeout(3500);
const after=await page.evaluate(()=>({n:document.querySelectorAll('.msg').length, last:(document.querySelector('#agentList')?.innerText||'').slice(-220)}));
console.log('CMDUI',before,after.n,after.last.replace(/\s+/g,' ').slice(-180));
console.log('ERR',errs.slice(0,3));
await browser.close();
