import { mkdir, readFile } from "node:fs/promises";
import { existsSync } from "node:fs";
import { resolve } from "node:path";
import { chromium, expect } from "@playwright/test";

const out = resolve("web/test-artifacts");
await mkdir(out,{recursive:true});
const base=process.env.WEB_BASE_URL || "http://127.0.0.1:4198";
const v3=JSON.parse(await readFile("web/public/v3.json","utf8"));
const v2=JSON.parse(await readFile("web/public/data.json","utf8"));
const localChrome="C:/Program Files/Google/Chrome/Application/chrome.exe";
const browser=await chromium.launch(existsSync(localChrome)?{executablePath:localChrome}:{});
const errors=[];
try {
  for(const width of [1440,1024,768,390,320]){
    const page=await browser.newPage({viewport:{width,height:970}});
    page.on("pageerror",e=>errors.push(e.message));
    page.on("console",msg=>{if(msg.type()==="error")errors.push(msg.text())});
    await page.goto(base,{waitUntil:"networkidle"});
    const actual=await page.evaluate(async()=> (await fetch("/v3.json",{cache:"no-store"})).json());
    expect(actual).toEqual(v3);
    for(const [version,data] of [["v3",v3],["v2",v2]]){
      await page.locator(`[data-version=${version}]`).click();
      await expect(page.locator("#version-label")).toContainText(version.toUpperCase());
      for(const tab of ["leaderboard","matrix","scoring"]){
        await page.locator(`[data-tab=${tab}]`).click();
        await expect(page.locator(`[data-view=${tab}]`)).toBeVisible();
        expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
        await page.screenshot({path:resolve(out,`${version}-${width}-${tab}.png`),fullPage:true});
      }
      await page.locator("[data-tab=leaderboard]").click();
      const rows=page.locator("#leaderboard-body tr");
      await expect(rows).toHaveCount(data.models.length);
      await page.locator("#model-search").fill("not-a-model");
      await expect(page.locator("#empty-state")).toBeVisible();
      await page.locator("#model-search").fill("");
      if(!data.models.length)continue;
      await page.locator("[data-sort=passAt1]").click();
      const first=data.models.toSorted((a,b)=>b.passAt1-a.passAt1)[0];
      await expect(rows.first()).toContainText(first.model);
      await rows.first().locator("button").click();
      await expect(page.locator("#model-dialog")).toBeVisible();
      await expect(page.locator("#dialog-body")).toContainText(`${data.meta.samplesPerModel} 个样本`);
      if(version==="v3"){
        await expect(page.locator("#dialog-body .ability")).toBeVisible();
        await expect(page.locator("#dialog-body a")).toHaveCount(3);
        await expect(page.locator("#leaderboard-body .delta")).toHaveCount(data.models.length);
        if(width===1440||width===390)await page.screenshot({path:resolve(out,`${version}-${width}-details.png`)});
      }
      await page.keyboard.press("Escape");
      await expect(page.locator("#model-dialog")).not.toBeVisible();
    }
    await page.close();
  }
  expect(errors).toEqual([]);
  console.log("V2 and V3 browser checks passed at five viewport widths");
}finally{await browser.close()}
