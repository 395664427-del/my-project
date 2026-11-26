import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required','--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1600,height:950}});
const errs=[];page.on('console',m=>{if(m.text().includes('error'))errs.push(m.text().slice(0,120));});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0&t=90',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(9000);
await page.evaluate(()=>window.__PARIS__.ui.openCamera('cam-07'));
await page.waitForTimeout(2500);
const r=await page.evaluate(()=>({cam:document.getElementById('monCam')?.textContent,persons:document.getElementById('monPersons')?.textContent,risk:document.getElementById('monRisk')?.textContent,report:document.getElementById('monReportSum')?.textContent,obs:document.getElementById('monReportObs')?.innerText,advice:document.getElementById('monReportAdvice')?.textContent,dets:document.getElementById('monDets')?.innerText,errs:window.__PARIS__.getState().errors}));
console.log(JSON.stringify(r).slice(0,1500));
console.log('ERR',errs.slice(0,3));
await page.screenshot({path:'/tmp/cam_report.png',timeout:12000}).catch(e=>console.log('SHOT',String(e).slice(0,50)));
const [popup]=await Promise.all([page.waitForEvent('popup',{timeout:5000}).catch(()=>null),page.click('#monReportBtn')]);
if(popup){await popup.waitForTimeout(700);console.log('POPUP',popup.url(),(await popup.content()).length);await popup.screenshot({path:'/tmp/cam_report_page.png',timeout:8000}).catch(e=>console.log('PSHOT',String(e).slice(0,50)));}
await browser.close();
