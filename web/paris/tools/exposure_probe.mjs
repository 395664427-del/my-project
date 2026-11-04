import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1400,height:900}});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(7000);
await page.evaluate(()=>{const s=window.__PARIS__.scene;s.renderer.toneMappingExposure=1.0;if(s.env?.sun)s.env.sun.intensity=2.2;if(s.env?.hemi)s.env.hemi.intensity=1.1;if(s.env?.ambient)s.env.ambient.intensity=0.2;});
await page.waitForTimeout(1200);
await page.screenshot({path:'/tmp/exposure_low.png',timeout:10000}).catch(e=>console.log('SHOT',String(e).slice(0,50)));
await browser.close();
