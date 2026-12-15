import { mkdir, readFile } from "node:fs/promises";
import { existsSync } from "node:fs";
import { resolve } from "node:path";
import { chromium, expect } from "@playwright/test";

const out = resolve("web/test-artifacts");
await mkdir(out, { recursive: true });
const base = process.env.WEB_BASE_URL || "http://127.0.0.1:4198";
const data = JSON.parse(await readFile("web/public/v3.json", "utf8"));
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
    for (const tab of ["leaderboard", "matrix", "usage", "scoring"]) {
      await page.locator(`[data-tab=${tab}]`).click();
      await expect(page.locator(`[data-view=${tab}]`)).toBeVisible();
      await expect(page.locator("body")).not.toContainText("V2");
      expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false);
      await page.screenshot({path:resolve(out, `v3-${width}-${tab}.png`), fullPage:true});
    }
    expect(datasets).toEqual(["/v3.json"]);
    await page.locator("[data-tab=usage]").click();
    await expect(page.locator("#cost-overview")).toContainText("总额未知");
    await expect(page.locator("#usage-note")).toContainText("无法估算整轮费用");
    await expect(page.locator("#usage-note")).toContainText("USD");
    await expect(page.locator(".fx-source")).toHaveAttribute("href",data.meta.exchangeRateSource);
    await expect(page.locator("#usage-method")).toContainText("1 USD 兑 "+data.meta.cnyPerUsd+" CNY");
    await expect(page.locator("#usage-table")).not.toContainText(/[¥￥]/);
    const usage = page.locator("#usage-body tr");
    await expect(usage).toHaveCount(data.models.length);
    await expect(page.locator("#usage-method .links a")).toHaveCount(4);
    expect(await page.locator("#usage-table").evaluate(table =>
      table.scrollWidth > table.parentElement.clientWidth ||
      [...table.querySelectorAll("td")].some(td => td.scrollWidth > td.clientWidth + 1)
    )).toBe(false);
    for (const order of ["medianMs","p95Ms","totalMs","estimatedVisibleTokens","rank"]) {
      await page.selectOption("#usage-order",order);
      const value = m => order === "rank" ? m.rank : m.usage[order];
      const sorted = data.models.toSorted((a,b) => value(a)-value(b) || a.rank-b.rank);
      expect(await usage.locator(".id b").allTextContents()).toEqual(sorted.map(m=>m.model));
    }
    for (const m of data.models) {
      const row = usage.nth(m.rank-1);
      const u = m.usage;
      await expect(row).toContainText(u.estimatedVisibleTokens.toLocaleString("zh-CN"));
      await expect(row).toContainText((u.medianMs / 1000).toFixed(2)+" 秒");
      await expect(row).toContainText(u.estimatedCost == null ? "无法估算" : "约 $"+u.estimatedCost.toFixed(2));
      const units = row.locator(".unit-prices span");
      await expect(units).toHaveCount(u.rates.length);
      const dollars = n => n.toLocaleString("en-US",{style:"currency",currency:"USD",maximumFractionDigits:4});
      for(const [idx,rate] of u.rates.entries()) {
        await expect(units.nth(idx)).toContainText(dollars(rate.inputPerMillion)+" / "+dollars(rate.outputPerMillion));
      }
      if (u.reportedUsage || /^(deepseek|glm)-/.test(m.model)) {
        await row.locator("button").click();
        await expect(page.locator("#dialog-title")).toHaveText(m.model);
        await expect(page.locator(".usage-stats")).toContainText("含推理估价");
        await expect(page.locator("#dialog-body")).toContainText("USD");
        await expect(page.locator("#dialog-body")).not.toContainText(/[¥￥]/);
        for (const rate of u.rates) {
          await expect(page.locator("#dialog-body")).toContainText("$"+rate.estimatedTextCost.toFixed(4));
        }
        await expect(page.locator("#dialog-body")).toContainText(u.tokenizer.split("/")[1]);
        if (u.reportedUsage) {
          await expect(page.locator(".usage-alert")).toContainText(u.reportedUsage.thoughtTokens.toLocaleString("zh-CN"));
        }
        expect(await page.locator("#model-dialog").evaluate(el => el.scrollWidth > el.clientWidth)).toBe(false);
        await page.keyboard.press("Escape");
      }
    }
    for(const i of [1,2,3,0]) {
      const btn=page.locator(`[data-round="${i}"]`);
      await btn.click();
      await expect(btn).toHaveAttribute("aria-pressed","true");
      for (const m of data.models) {
        const row = usage.nth(m.rank-1);
        const s = i ? m.usage.rounds[i-1] : m.usage;
        await expect(row).toContainText(s.estimatedVisibleTokens.toLocaleString("zh-CN"));
        await expect(row).toContainText((s.medianMs/1000).toFixed(2)+" 秒");
        if(s.estimatedCost==null) {
          await expect(row.locator(".unpriced")).toHaveText("无法估算");
          if (i && /^(deepseek|glm)-/.test(m.model)) {
            await row.locator("button").click();
            for (const r of m.usage.rates) {
              const usd=(s.estimatedInputTokens*r.inputPerMillion+s.estimatedVisibleTokens*r.outputPerMillion)/1e6;
              await expect(page.locator("#dialog-body")).toContainText("$"+usd.toFixed(4));
            }
            await page.keyboard.press("Escape");
          }
        } else {
          const amount = "约 $"+s.estimatedCost.toFixed(2);
          await expect(row.locator(".priced")).toHaveText(amount);
          await expect(page.locator(".round-cost")).toContainText(amount);
          await row.locator("button").click();
          await expect(page.locator(".usage-stats")).toContainText(amount);
          await expect(page.locator(".usage-stats")).toContainText(`${s.usageSamples} / ${s.samples}`);
          await page.keyboard.press("Escape");
        }
      }
    }
    await page.locator("[data-tab=leaderboard]").click();
    const rows = page.locator("#leaderboard-body tr");
    await expect(rows).toHaveCount(data.models.length);
    const search = page.locator("#model-search");
    await search.fill("not-a-model");
    await expect(page.locator("#empty-state")).toBeVisible();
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
      await page.locator("[data-sort=passAt1]").click();
      const first = data.models.toSorted((a,b) => b.passAt1 - a.passAt1)[0];
      await expect(rows.first()).toContainText(first.model);
      await rows.first().locator("button").click();
      await expect(page.locator("#model-dialog")).toBeVisible();
      await expect(page.locator("#dialog-body")).toContainText(`${data.meta.samplesPerModel} 个样本`);
      await expect(page.locator("#dialog-body .ability").first()).toBeVisible();
      await expect(page.locator("#dialog-body a")).toHaveCount(3);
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
