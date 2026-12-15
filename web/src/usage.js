const sources = {
  "DeepSeek":"https://api-docs.deepseek.com/zh-cn/quick_start/pricing/",
  "智谱":"https://open.bigmodel.cn/pricing",
  "OpenAI":"https://developers.openai.com/api/docs/pricing/",
  "Google":"https://ai.google.dev/gemini-api/docs/pricing",
};

const num = n => n.toLocaleString("zh-CN");
const seconds = ms => (ms / 1000).toFixed(2) + " 秒";
const money = (u, amount) => (u.currency === "CNY" ? "¥" : "$") + amount.toFixed(3);
const estimate = u => u.rates.map(rate => money(u, rate.estimatedTextCost)).join("–");

function duration(ms) {
  const s = Math.round(ms / 1000);
  return [Math.floor(s / 3600), Math.floor(s / 60) % 60, s % 60]
    .map(n => String(n).padStart(2,"0")).join(":");
}

function reported(u) {
  const r = u.reportedUsage;
  if (!r) return "";
  const reasoning = u.rates.map(rate => money(u, r.thoughtTokens * rate.outputPerMillion / 1e6));
  return `仅 ${r.samples} 份样本保留了接口用量记录，共 ${num(r.totalTokens)} 个 token。
    其中推理占 ${num(r.thoughtTokens)} 个，按公开输出价约 ${reasoning.join("–")}，未计入文本估价。
    ${r.emptySamples ? `其中 ${r.emptySamples} 次空答也消耗了 ${num(r.emptyThoughtTokens)} 个推理 token。` : ""}`;
}

export function usageDetails(u, esc) {
  const prices = u.rates.map((r,i) => (u.rates.length === 1 ? "" : i ? "高峰 " : "闲时 ") +
    `${r.inputPerMillion} / ${r.outputPerMillion}`).join("，");
  const facts = [
    ["输入 token",num(u.estimatedInputTokens)],["正文 token",num(u.estimatedVisibleTokens)],
    ["文本估价",estimate(u)],["中位耗时",seconds(u.medianMs)],
    ["平均耗时",seconds(u.totalMs / u.samples)],["P95 耗时",seconds(u.p95Ms)],
  ];
  return `<h3>费用与耗时 · ${u.samples} 份样本</h3>
    <div class="stats usage-stats">${facts.map(([label,value]) => `<div>${label}<b>${value}</b></div>`).join("")}</div>
    <p class="ability">累计请求时长 ${duration(u.totalMs)}（时、分、秒）。按 ${esc(u.tokenizer.split("/")[1])} 分词，
    每百万 token 输入 / 输出单价为 ${prices} ${u.currency === "CNY" ? "元" : "美元"}。
    文本估价不含推理，无法还原实际账单。</p>
    ${u.reportedUsage ? `<p class="ability usage-alert">${reported(u)}</p>` : ""}`;
}

export function usageRows(models, order, identity) {
  const value = m => order === "rank" ? m.rank : m.usage[order];
  return models.toSorted((a,b) => value(a) - value(b) || a.rank - b.rank).map(m => {
    const u = m.usage;
    return `<tr data-rank="${m.rank}">
      <td><button class="model-button">${identity(m)}</button></td>
      <td data-label="输入 token">${num(u.estimatedInputTokens)}</td>
      <td data-label="正文 token">${num(u.estimatedVisibleTokens)}</td>
      <td data-label="文本估价"><b>${estimate(u)}</b></td>
      <td data-label="中位耗时">${seconds(u.medianMs)}</td>
      <td data-label="P95 耗时">${seconds(u.p95Ms)}</td>
      <td data-label="累计耗时">${duration(u.totalMs)}</td></tr>`;
  }).join("");
}

export function usageMethod({meta,models}, esc) {
  const reports = models.filter(m => m.usage.reportedUsage).map(m => {
    const r = m.usage.reportedUsage;
    return `<h3>${esc(m.model)} 的部分接口记录</h3><p>${reported(m.usage)}</p>
      ${r.candidateSamples ? `<p>在保留正文计数的 ${r.candidateSamples} 份样本中，接口记录了 ${num(r.candidateTokens)} 个正文 token，本地分词得到 ${num(r.estimatedCandidateTokens)} 个。该差异仅适用于这组样本。</p>` : ""}`;
  });
  return `<h2>如何理解这些数字</h2>
    <h3>文本估价怎么算？</h3>
    <p>按 ${esc(meta.priceDate)} 的公开标准价，分别用输入和正文 token 数乘以对应的每百万单价，再相加并除以一百万。
    输入含系统指令和完整题面，按未命中缓存计价。正文只计已保存的回答。隐藏推理、消息封装、额外请求、缓存和折扣都会影响实际费用。即使正文为空，模型也能消耗推理 token。</p>
    ${reports.join("")}
    <h3>如何估算 token？</h3>
    <p>逐条在本地分词。DeepSeek 和 GLM-5.3-Flash 使用对应的公开词表。GLM-5.4 借用 GLM-5.3-Flash，GPT 系列使用 GPT-OSS 20B，Gemini 系列使用 Gemma 4 E4B 近似估算。不同词表对同一题面的计数会有差异。</p>
    <h3>耗时如何计算？</h3>
    <p>耗时取自每份样本最后保留的客户端请求记录，包含这次请求内的重试和等待。P95 表示至少 95% 的请求在该时长内结束。
    累计耗时按时、分、秒显示，各请求时长分别相加。并发请求的时长会重叠，不能用它推断整场评测历时。</p>
    <div class="links">${Object.entries(sources).map(([name,url]) =>
      `<a href="${url}" target="_blank" rel="noopener noreferrer">${name} 定价 ↗</a>`).join("")}</div>`;
}
