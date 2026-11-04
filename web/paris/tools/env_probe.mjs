import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1280,height:800}});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(5000);
const r=await page.evaluate(()=>{const s=window.__PARIS__?.runtime?.scene;const e=s?.env;return {sun:e?.sun?.intensity, sunPos:e?.sun?.position?.toArray?.(), hemi:e?.hemi?.intensity, exposure:s?.renderer?.toneMappingExposure, p:e?.progress, glb:!!s?.cityData};});
console.log(JSON.stringify(r));
await browser.close();
