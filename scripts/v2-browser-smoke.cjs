// Browser regression against the isolated server created by backend.http_smoke.
const { chromium } = require(process.env.V2_PLAYWRIGHT_MODULE || "playwright");
const path = require("node:path");
const fs = require("node:fs");
(async()=>{
  const browser=await chromium.launch({channel:"msedge",headless:true});
  const page=await browser.newPage({viewport:{width:1440,height:1000}});
  const errors=[];
  page.on("pageerror",error=>errors.push(error.message));
  try {
    await page.goto(process.env.V2_SMOKE_URL+"/copilot");
    await page.getByRole("button",{name:"開一段料理討論"}).click();
    const input=page.getByRole("textbox",{name:"料理討論訊息"});
    await input.fill("想做茴香味噌羊肉，濃郁但清爽，這次不加奶。");
    await page.getByRole("button",{name:"送出訊息"}).click();
    await page.getByText("不加奶，保留清爽的收尾。",{exact:true}).waitFor();
    await page.getByRole("button",{name:"留成新料理",exact:true}).click();
    await page.getByRole("button",{name:"這一版已保存",exact:true}).waitFor();
    await input.fill("也許加鮮奶油會比較好？先聊聊。");
    await page.getByRole("button",{name:"送出訊息"}).click();
    await page.getByText("還在考慮 · 不覆蓋已定方向",{exact:true}).waitFor();
    await page.screenshot({path:path.join("outputs","v2-copilot-desktop.png"),fullPage:true});
    await input.fill("幫我找上次的味噌羊肉草稿。");
    await page.getByRole("button",{name:"送出訊息"}).click();
    await page.getByRole("button",{name:"對，就是這個 · 作為參考"}).click();
    await page.getByText("這段討論的參考",{exact:true}).waitFor();
    await page.getByRole("button",{name:"打開工作台"}).click();
    await page.getByRole("button",{name:"評估案例",exact:true}).click();
    await page.getByRole("button",{name:"執行流程回歸評估 · 無 API 費用"}).click();
    await page.getByRole("heading",{name:/10\/10/}).waitFor();
    await page.screenshot({path:path.join("outputs","v2-evals-desktop.png"),fullPage:true});
    await page.getByRole("button",{name:"關閉工作台"}).click();
    await page.setViewportSize({width:390,height:844});
    await page.reload();
    await page.getByRole("textbox",{name:"料理討論訊息"}).waitFor();
    const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth);
    if(overflow) throw new Error("Mobile page has horizontal overflow");
    await page.screenshot({path:path.join("outputs","v2-copilot-mobile.png"),fullPage:true});
    if(errors.length)throw new Error(errors.join("; "));
    fs.writeFileSync(path.join("outputs","v2-browser-smoke.json"),JSON.stringify({passed:true,checks:["draft forms","save and continue","tentative change preserved","retrieval approval","eval dashboard","mobile overflow","no page errors"]},null,2));
    console.log("Browser flow passed; desktop, eval, and mobile screenshots saved.");
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
