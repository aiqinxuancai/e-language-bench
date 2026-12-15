const sources = {
  "DeepSeek":"https://api-docs.deepseek.com/zh-cn/quick_start/pricing/",
  "智谱":"https://open.bigmodel.cn/pricing",
  "OpenAI":"https://developers.openai.com/api/docs/pricing/",
  "Google":"https://ai.google.dev/gemini-api/docs/pricing",
};

const num = n => n.toLocaleString("zh-CN");
const seconds = ms => (ms / 1000).toFixed(2) + " 秒";
const money = (amount, digits=4) => "$" + amount.toFixed(digits);
const unitPrice = n => "$" + n.toLocaleString("en-US",{minimumFractionDigits:2,maximumFractionDigits:4});
const pricePairs = u => u.rates.map((r,i) => (u.rates.length === 1 ? "" : i ? "高峰 " : "闲时 ") +
  `${unitPrice(r.inputPerMillion)} / ${unitPrice(r.outputPerMillion)}`);
const selected = (u, round) => round ? u.rounds[round-1] : u;
export const roundName = round => round ? `第 ${round} 轮` : "三轮合计";
const cost = s => s.estimatedCost == null ? "无法估算" : "约 " + money(s.estimatedCost,2);

export function costOverview(models, round, esc) {
  const available = models.filter(m=>selected(m.usage,round).estimatedCost != null);
  const cards = available.map(m=>{
    const s=selected(m.usage,round);
    return `<article class="panel round-cost">
      <span>${esc(m.model)} · ${roundName(round)}</span>
      <strong>${cost(s)}</strong>
      <p>含推理估算 · ${s.usageSamples} 份有用量记录，其余 ${s.samples-s.usageSamples} 份按同模型数据推算</p>
    </article>`;
  });
  const missing = models.length-available.length;
  if (missing) cards.push(`<article class="panel round-coverage">
    <span>全部 ${models.length} 个模型 · ${roundName(round)}</span>
    <strong>总额未知</strong>
    <p>有 ${missing} 个模型缺少推理用量。仅统计留存回答，未计失败尝试和其他批次的费用。</p>
  </article>`);
  return cards.join("");
}

function duration(ms) {
  const s = Math.round(ms / 1000);
  return [Math.floor(s / 3600), Math.floor(s / 60) % 60, s % 60]
    .map(n => String(n).padStart(2,"0")).join(":");
}

function reported(u) {
  const r = u.reportedUsage;
  if (!r) return "";
  const reasoning = u.rates.map(rate => money(r.thoughtTokens * rate.outputPerMillion / 1e6,3));
  return `仅 ${r.samples} 份样本保留了接口用量记录，共 ${num(r.totalTokens)} 个 token。
    其中推理占 ${num(r.thoughtTokens)} 个，按公开输出价约 ${reasoning.join("–")}，未计入文本估价。
    ${r.emptySamples ? `其中 ${r.emptySamples} 次空答也消耗了 ${num(r.emptyThoughtTokens)} 个推理 token。` : ""}`;
}

export function usageDetails(u, esc, round) {
  const s = selected(u,round);
  const textCost = u.rates.map(r=>money(
    (s.estimatedInputTokens*r.inputPerMillion + s.estimatedVisibleTokens*r.outputPerMillion)/1e6
  )).join("–");
  const prices = pricePairs(u).join("，");
  const facts = [
    ["含推理估价",cost(s)],["用量记录",`${s.usageSamples} / ${s.samples}`],["重试样本",s.retriedSamples+" 份"],
    ["中位耗时",seconds(s.medianMs)],["平均耗时",seconds(s.totalMs / s.samples)],["P95 耗时",seconds(s.p95Ms)],
  ];
  return `<h3>费用与耗时 · ${roundName(round)} · ${s.samples} 份样本</h3>
    <div class="stats usage-stats">${facts.map(([label,value]) => `<div>${label}<b>${value}</b></div>`).join("")}</div>
    <p class="ability">累计请求时长 ${duration(s.totalMs)}（时、分、秒）。含推理估价只覆盖留存回答，实际扣费未知。</p>
    <p class="ability">用 ${esc(u.tokenizer.split("/")[1])} 分词，输入约 ${num(s.estimatedInputTokens)} 个 token，正文约 ${num(s.estimatedVisibleTokens)} 个 token。每百万 token 的输入 / 输出单价（USD）为 ${prices}。仅输入和正文约 ${textCost}，不含推理。</p>
    ${u.reportedUsage && !round ? `<p class="ability usage-alert">${reported(u)}</p>` : ""}`;
}

export function usageRows(models, order, identity, round) {
  const value = m => order === "rank" ? m.rank : selected(m.usage,round)[order];
  return models.toSorted((a,b) => value(a) - value(b) || a.rank - b.rank).map(m => {
    const u = selected(m.usage,round);
    return `<tr data-rank="${m.rank}">
      <td><button class="model-button">${identity(m)}</button></td>
      <td class="unit-prices" data-label="输入 / 输出单价">${pricePairs(m.usage).map(pair=>`<span>${pair}</span>`).join("")}</td>
      <td data-label="输入 token">${num(u.estimatedInputTokens)}</td>
      <td data-label="正文 token">${num(u.estimatedVisibleTokens)}</td>
      <td data-label="含推理估价" class="${u.estimatedCost==null?"unpriced":"priced"}">${cost(u)}</td>
      <td data-label="中位耗时">${seconds(u.medianMs)}</td>
      <td data-label="P95 耗时">${seconds(u.p95Ms)}</td>
      <td data-label="累计耗时">${duration(u.totalMs)}</td></tr>`;
  }).join("");
}

export function usageMethod({meta,models}, esc) {
  const reports = models.filter(m => m.usage.reportedUsage).map(m => {
    const r = m.usage.reportedUsage;
    const c = m.usage.calibration;
    return `<h3>${esc(m.model)} 的推理费用如何估算？</h3><p>${reported(m.usage)}</p>
      ${c ? `<p>有计数时按接口用量计价。其余样本用同模型 ${c.observations} 份记录的输出速度中位数（含推理，约 ${c.medianTokensPerSecond.toFixed(1)} token/秒）乘以请求耗时，每份最多计 16,384 个输出 token。重试样本含等待时间，改用有记录的非空回答的平均输出量 ${num(c.retryOutputTokens)} 个 token。</p>
      <p>逐一留出这 ${c.observations} 份记录检验，单份输出量的平均绝对误差约 ${num(c.leaveOneOutMaeTokens)} 个 token。记录集中在采样后期，网络耗时和服务速度会变化，整轮金额仅供参考。</p>` : ""}
      ${r.candidateSamples ? `<p>在保留正文计数的 ${r.candidateSamples} 份样本中，接口记录了 ${num(r.candidateTokens)} 个正文 token，本地分词得到 ${num(r.estimatedCandidateTokens)} 个。该差异仅适用于这组样本。</p>` : ""}`;
  });
  return `<h2>如何理解这些数字</h2>
    <h3>一轮包含哪些请求？</h3>
    <p>每个模型对 ${meta.taskCount} 道题各作答一次为一轮。轮次按样本编号划分，三轮合计 ${meta.samplesPerModel} 份。续跑时复用的回答只计一次。无法从现有记录确定额外尝试的扣费。模型详情中另列可见文本的参考价，不能用它代替整轮支出。</p>
    ${reports.join("")}
    <h3>单价如何换算？</h3>
    <p>所有金额统一显示为美元（USD）。DeepSeek 和智谱的人民币单价按 ${esc(meta.priceDate)} 的<a class="fx-source" href="${esc(meta.exchangeRateSource)}" target="_blank" rel="noopener noreferrer">汇率中间价 ↗</a>折算，1 USD 兑 ${meta.cnyPerUsd} CNY。原以美元计价的模型沿用公开美元单价。费用按未四舍五入的单价计算。</p>
    <h3>可见文本如何计价？</h3>
    <p>按 ${esc(meta.priceDate)} 的公开标准价，分别用输入和正文 token 数乘以对应的每百万单价，再相加并除以一百万。
    输入含系统指令和完整题面，按未命中缓存计价。正文只计已保存的回答。隐藏推理、消息封装、额外请求、缓存和折扣都会影响实际费用。即使正文为空，模型也能消耗推理 token。</p>
    <h3>如何估算 token？</h3>
    <p>逐条在本地分词。DeepSeek 和 GLM-5.3-Flash 使用对应的公开词表。GLM-5.4 借用 GLM-5.3-Flash，GPT 系列使用 GPT-OSS 20B，Gemini 系列使用 Gemma 4 E4B 近似估算。不同词表对同一题面的计数会有差异。</p>
    <h3>耗时如何计算？</h3>
    <p>耗时取自每份样本最后保留的客户端请求记录，包含这次请求内的重试和等待。P95 表示至少 95% 的请求在该时长内结束。
    累计耗时按时、分、秒显示，各请求时长分别相加。并发请求的时长会重叠，不能用它推断整场评测历时。</p>
    <div class="links">${Object.entries(sources).map(([name,url]) =>
      `<a href="${url}" target="_blank" rel="noopener noreferrer">${name} 定价 ↗</a>`).join("")}</div>`;
}
