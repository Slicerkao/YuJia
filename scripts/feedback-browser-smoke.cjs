const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');
async function runBrowser(base,password){
  const {chromium}=require(process.env.V2_PLAYWRIGHT_MODULE||'playwright');
  const browser=await chromium.launch({channel:'msedge',headless:true});
  try{
    const context=await browser.newContext({viewport:{width:390,height:844},httpCredentials:{username:'smoke',password}});
    // Test transport adapter emulates TLS termination. Chromium regenerates
    // Origin on POST, so route.fetch sends the canonical origin to the real chain.
    await context.route(base+'/**',async route=>route.fulfill({response:await route.fetch({headers:{...route.request().headers(),
      authorization:'Basic '+Buffer.from('smoke:'+password).toString('base64'),origin:'https://beta.example'}})}));
    const page=await context.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
    await page.goto(base+'/copilot');
    const created=page.waitForResponse(r=>r.url().endsWith('/action')&&r.request().postDataJSON()?.type==='create_session');
    await page.getByRole('button',{name:'新討論',exact:true}).click();
    const createResponse=await created;assert.equal(createResponse.status(),200,await createResponse.text());
    await page.waitForFunction(()=>!Array.from(document.querySelectorAll('button')).find(b=>b.textContent.trim()==='新討論')?.disabled);
    await page.getByRole('textbox',{name:'料理討論訊息'}).fill('想做羊肉，這次不加奶。');
    const sent=page.waitForResponse(r=>r.url().endsWith('/turn'));
    await page.getByRole('button',{name:'送出訊息',exact:true}).click();
    const turnResponse=await sent;
    assert.equal(turnResponse.status(),200,await turnResponse.text());
    await page.getByRole('button',{name:'這輪沒有幫助',exact:true}).click();
    await page.getByText('👎 沒有幫助 · 已記錄，尚未人工整理成 eval',{exact:true}).waitFor();
    await page.getByRole('textbox',{name:'測試回饋原因'}).fill('合成手機測試：希望直接給具體步驟。');
    const saved=page.waitForResponse(r=>r.url().endsWith('/action')&&r.request().postDataJSON()?.comment==='合成手機測試：希望直接給具體步驟。');
    await page.getByRole('button',{name:'保存原因',exact:true}).click();
    assert.equal((await saved).status(),200);
    await page.getByRole('button',{name:'查看紀錄 ↗',exact:true}).click();
    await page.getByRole('heading',{name:'模型呼叫：Prompt、輸入與輸出',exact:true}).waitFor();
    await page.getByRole('button',{name:'測試回饋',exact:true}).click();
    await page.locator('p').filter({hasText:'合成手機測試：希望直接給具體步驟。'}).waitFor();
    await page.getByRole('combobox',{name:'篩選測試回饋'}).selectOption('down');
    const downloaded=page.waitForEvent('download');
    await page.getByRole('button',{name:'匯出全部回饋與 traces',exact:true}).click();
    const exportFile=await (await downloaded).path();
    const bundle=JSON.parse(await fs.readFile(exportFile,'utf8'));
    assert.ok(bundle.episodes.some(e=>e.feedback.comment==='合成手機測試：希望直接給具體步驟。'&&e.trace.id===e.feedback.trace_id));
    await fs.mkdir('outputs',{recursive:true});
    await page.screenshot({path:path.join('outputs','feedback-mobile-smoke.png'),fullPage:true});
    assert.deepEqual(errors,[]);
    console.log('PASS: phone-width thumbs-down, freeform reason, trace detail, feedback filter and full export; no browser errors.');
  }finally{await browser.close();}
}
module.exports={runBrowser};
