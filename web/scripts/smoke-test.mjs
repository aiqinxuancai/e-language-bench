import { mkdir, readFile } from "node:fs/promises";
import { existsSync } from "node:fs";
import { resolve } from "node:path";
import { chromium, expect } from "@playwright/test";

const out = resolve("web/test-artifacts");
await mkdir(out, { recursive: true });
const base = process.env.WEB_BASE_URL || "http://127.0.0.1:4198";
const data = JSON.parse(await readFile("web/public/v3.json", "utf8"));
const logoNames = { OpenAI:"openai", Google:"gemini-color", DeepSeek:"deepseek-color", "智谱":"zhipu-color", MiniMax:"minimax-color", Kimi:"kimi-color" };
const localChrome = "C:/Program Files/Google/Chrome/Application/chrome.exe";
const browser = await chromium.launch(existsSync(localChrome) ? { executablePath: localChrome } : {});
const errors = [];
try {
  for (const width of [1440, 1024, 768, 390, 320]) {
    const page = await browser.newPage({ viewport: { width, height: 970 } });
    page.on("pageerror", e => errors.push(e.message));
    page.on("console", msg => { if (msg.type() === "error") errors.push(msg.text()) });
    const datasets = [];
    page.on("request", request => {
      const path = new URL(request.url()).pathname;
      if (path.endsWith(".json")) datasets.push(path);
    });
    const response = page.waitForResponse(res => new URL(res.url()).pathname === "/v3.json");
    await page.goto(base, { waitUntil: "networkidle" });
    expect(await (await response).json()).toEqual(data);
    await expect(page.locator("#version-label")).toContainText("V3");
    await expect(page.locator("[data-version]")).toHaveCount(0);
    for (const tab of ["leaderboard", "matrix", "scoring"]) {
      await page.locator(`[data-tab=${tab}]`).click();
      await expect(page.locator(`[data-view=${tab}]`)).toBeVisible();
      await expect(page.locator("body")).not.toContainText("V2");
      expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false);
      await page.screenshot({path:resolve(out, `v3-${width}-${tab}.png`), fullPage:true});
    }
    expect(datasets).toEqual(["/v3.json"]);
    await expect(page.locator('[data-tab=usage],[data-view=usage],a[href="#usage"]')).toHaveCount(0);
    await expect(page.locator("#version-label")).toContainText("V3");
    await expect(page.locator(".fx-source")).toHaveAttribute("href",data.meta.exchangeRateSource);
    await page.locator("[data-tab=leaderboard]").click();
    const rows = page.locator("#leaderboard-body tr");
    await expect(rows).toHaveCount(data.models.length);
    await expect(page.locator("#note")).toContainText("USD");
    expect(await page.locator("#ranking").evaluate(table=>table.scrollWidth>table.parentElement.clientWidth)).toBe(false);
    for(const m of data.models) {
      const row=rows.nth(m.rank-1);
      const u=m.usage;
      const logo=row.locator(".mark img");
      await expect(logo).toBeVisible();
      const src=await logo.evaluate(async img=>{
        await img.decode();
        const url=new URL(img.src);
        return url.origin===location.origin ? url.pathname.split("/").pop() : "";
      });
      expect(src).toMatch(new RegExp(`^${logoNames[m.provider]}(?:-[\\w-]+)?\\.svg$`));
      await expect(row.locator(".field-5")).toBeVisible();
      await expect(row.locator(".field-5")).toHaveText((u.medianMs/1000).toFixed(2)+" 秒");
      await expect(row.locator(".field-6")).toBeVisible();
      const amount=u.estimatedCost;
      await expect(row.locator(".field-6")).toHaveText(amount==null?"—":"$"+amount.toFixed(amount<1?3:2));
    }
    for (const key of ["medianMs","estimatedCost"]) {
      for (const direction of [1,-1]) {
        await page.locator("[data-sort="+key+"]").click();
        const sorted=data.models.toSorted((a,b)=>{
          const x=a.usage[key]??direction*Infinity;
          const y=b.usage[key]??direction*Infinity;
          return direction*(x-y)||a.rank-b.rank;
        });
        expect(await rows.locator(".id b").allTextContents()).toEqual(sorted.map(m=>m.model));
      }
    }
    const search = page.locator("#model-search");
    await search.fill("not-a-model");
    await expect(page.locator("#empty-state")).toBeVisible();
    const scored=data.models.filter(m=>m.usage.meter?.source==="scored");
    for (const m of scored) {
      await search.fill(m.model.toLowerCase().replace(/^kimi-k/,"kimi-"));
      await expect(rows).toHaveCount(1);
      await expect(rows.locator(".id b")).toHaveText(m.model);
      await expect(rows.locator(".id small")).toContainText(m.effort);
      await rows.locator("button").click();
      await expect(page.locator("#dialog-title")).toHaveText(m.model);
      await expect(page.locator("#dialog-body")).toContainText("API 返回 "+m.observedModels.join("、"));
      await expect(page.locator("#dialog-body a").first()).toHaveAttribute("href","/"+m.reportUrl);
      await page.keyboard.press("Escape");
      if (m.usage.meter.cacheSamples) {
        await expect(page.locator("[data-view=scoring]")).toContainText(`${m.provider} 有 ${m.usage.samples-m.usage.meter.cacheSamples} 份回答未返回缓存明细`);
      }
    }
    if (scored.length) {
      await expect(page.locator("[data-view=scoring]")).toContainText(`${scored.map(m=>m.model).join("、")} 按三轮 ${data.meta.samplesPerModel} 份评分样本的接口用量估费`);
    }
    const gpt = data.models.filter(m => m.model.startsWith("gpt-"));
    if (gpt.length) {
      await search.fill("OpenAI");
      await expect(rows).toHaveCount(gpt.length);
      await expect(rows.first()).toContainText("OpenAI");
      await rows.first().locator("button").click();
      await expect(page.locator("#dialog-body")).toContainText("OpenAI");
      await page.keyboard.press("Escape");
    }
    await search.fill("");
    if (data.models.length) {
      const key=width>520?"passAt1":"total";
      await page.locator("[data-sort="+key+"]").click();
      const first = data.models.toSorted((a,b) => b[key] - a[key])[0];
      await expect(rows.first()).toContainText(first.model);
      await rows.first().locator("button").click();
      await expect(page.locator("#model-dialog")).toBeVisible();
      await expect(page.locator("#dialog-body")).toContainText(`${data.meta.samplesPerModel} 个样本`);
      await expect(page.locator("#dialog-body .ability").first()).toBeVisible();
      await expect(page.locator("#dialog-body a")).toHaveCount(3);
      await expect(page.locator("#dialog-body")).toContainText("三轮估费");
      await expect(page.locator("#leaderboard-body .delta")).toHaveCount(data.models.length);
      if (width === 1440 || width === 390) await page.screenshot({path:resolve(out, `v3-${width}-details.png`)});
      await page.keyboard.press("Escape");
      await expect(page.locator("#model-dialog")).not.toBeVisible();
    }
    await page.close();
  }
  expect(errors).toEqual([]);
  console.log("V3 browser checks passed at five viewport widths");
} finally {
  await browser.close();
}
