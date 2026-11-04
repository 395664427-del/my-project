import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal','--ignore-gpu-blocklist','--enable-unsafe-swiftshader'] });
const page=await browser.newPage({viewport:{width:1600,height:900}});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(12000);
const cams=[['E',[210,85,280],[50,6,0]],['F',[230,75,300],[52,7,0]],['G',[180,70,260],[50,8,0]]];
for(const [n,pos,target] of cams){await page.evaluate(({pos,target})=>{const s=window.__PARIS__.runtime.scene;s.camera.position.set(...pos);s.controls.target.set(...target);s.controls.update();s.camera.lookAt(...target);},{pos,target});await page.waitForTimeout(800);await page.screenshot({path:`/tmp/cam_${n}2.png`,timeout:8000});console.log('shot',n);}
await browser.close();
