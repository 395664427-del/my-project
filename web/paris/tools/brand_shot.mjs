import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required','--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1920,height:1080}});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(9000);
console.log(JSON.stringify(await page.evaluate(()=>{const l=document.querySelector('.brand-logo');const r=l?.getBoundingClientRect();return {logo:l?.src,dims:r?[r.width,r.height]:null,natural:l?[l.naturalWidth,l.naturalHeight]:null,brand:document.querySelector('.tb-left')?.innerText,bg:getComputedStyle(document.querySelector('.topbar')).backgroundColor};})));
await page.screenshot({path:'/tmp/brand_1920.png',timeout:12000}).catch(e=>console.log('SHOT',String(e).slice(0,50)));
await page.close();
// intro
const p2=await browser.newPage({viewport:{width:1600,height:950}});
await p2.goto('http://127.0.0.1:8899/paris/',{waitUntil:'load',timeout:30000});
await p2.waitForTimeout(2500);
await p2.screenshot({path:'/tmp/brand_intro.png',timeout:12000}).catch(e=>console.log('SHOT2',String(e).slice(0,50)));
await browser.close();
