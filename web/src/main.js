import { createIcons, Search, X, ArrowUpRight, ChevronRight, ChevronDown, ChevronUp, ArrowDownUp,
  CheckCheck, Terminal, Trophy, Grid2X2, Info, ExternalLink } from "lucide";
import openaiLogo from "@lobehub/icons-static-svg/icons/openai.svg?no-inline";
import geminiLogo from "@lobehub/icons-static-svg/icons/gemini-color.svg?no-inline";
import deepseekLogo from "@lobehub/icons-static-svg/icons/deepseek-color.svg?no-inline";
import zhipuLogo from "@lobehub/icons-static-svg/icons/zhipu-color.svg?no-inline";
import minimaxLogo from "@lobehub/icons-static-svg/icons/minimax-color.svg?no-inline";
import kimiLogo from "@lobehub/icons-static-svg/icons/kimi-color.svg?no-inline";
import "./styles.css";

const logos = new Map([
  ["gpt",openaiLogo], ["gemini",geminiLogo], ["deepseek",deepseekLogo], ["glm",zhipuLogo],
  ["minimax",minimaxLogo], ["kimi",kimiLogo],
]);
const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => [...document.querySelectorAll(sel)];
const icon = (name) => `<i data-lucide="${name}" aria-hidden="true"></i>`;
const esc = (text) => String(text ?? "").replace(/[<>"'&]/g, c =>
  ({"<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;","&":"&amp;"})[c]);
const draw = () => createIcons({icons:{Search,X,ArrowUpRight,ChevronRight,ChevronDown,ChevronUp,ArrowDownUp,
  CheckCheck,Terminal,Trophy,Grid2X2,Info,ExternalLink},attrs:{"stroke-width":1.8}});
const pct = v => v == null ? "—" : (v*100).toFixed(1)+"%";
const score = v => v == null ? "—" : v.toFixed(2);
const bar = (v) => `<div class="track"><div style="width:${Math.min(100,Math.max(0,v))}%"></div></div>`;
const seconds = u => (u.medianMs/1000).toFixed(2)+" 秒";
const cost = u => u.estimatedCost == null ? "—" : "$"+u.estimatedCost.toFixed(u.estimatedCost<1?3:2);
const state = {data:null, sort:"total", desc:true, query:""};
function baselineDelta(m){
  const base=state.data.models.find(row=>row.model==="deepseek-flash");
  if (!base) return "";
  const delta=m.total-base.total;
  const label=base===m?"基准":(delta>0?"+":"")+score(delta);
  return `<small class="delta ${delta>0?"above":delta<0?"below":""}" title="相对 deepseek-flash 的综合分差">${label}</small>`;
}
function identity(m) {
  const family = m.model.toLowerCase().split("-",1)[0];
  const logo = logos.get(family);
  const mark = logo ? `<img src="${logo}" alt="">` : esc(m.model[0].toUpperCase());
  return `<span class="mark" aria-hidden="true">${mark}</span><span class="id"><b>${esc(m.model)}</b><small>${esc(m.provider || "API")}<em>·</em>${esc(m.effort)}</small></span>`;
}
function paintMetrics(){
  const {models} = state.data;
  const cards = [
    ["总分最高","total","trophy",score],["严格通过率最高","passAt1","check-check",pct],["编译成功率最高","compileRate","terminal",pct],
  ];
  $("#metrics").innerHTML = cards.map(([label,key,symbol,fmt],i)=>{
    const ranked = models.toSorted((a,b)=>b[key]-a[key]);
    const lead = ranked[0];
    const tied = lead && ranked.filter(m=>m[key]===lead[key]).length;
    return `<article class="metric metric-${i}"><div class="metric-top">${icon(symbol)}${label}</div>
      <strong>${fmt(lead?.[key])}${!i && lead ? "<small> / 100</small>" : ""}</strong>
      <div class="metric-id">${esc(lead?.model || "等待完整记录")}${tied>1?` 等 ${tied} 个模型`:""}</div>
      <div class="histogram" aria-hidden="true">${ranked.reverse().map(m=>
        `<span style="height:${Math.max(4,m[key]*(i?100:1))}%"></span>`).join("")}</div></article>`;
  }).join("");
}
function compareModels(a,b){
  const key=state.sort;
  const value=m=>["medianMs","estimatedCost"].includes(key)?m.usage[key]:m[key];
  const x=value(a),y=value(b);
  if(x==null || y==null)return Number(x==null)-Number(y==null) || a.rank-b.rank;
  return (state.desc?-1:1)*(x-y) || a.rank-b.rank;
}
function paintRanking(){
  const {models} = state.data;
  const q = state.query.trim().toLowerCase();
  const rows = models.filter(m=>[m.model,m.provider,m.effort,m.model.replace(/^kimi-k/,"kimi-")].join(" ").toLowerCase().includes(q))
    .toSorted(compareModels);
  const fields = [["total","综合得分","得分"],["passAt1","严格通过率","通过率"],["compileRate","编译成功率","编译率"],
    ["contractRate","契约失败率","契约失败"],["divergences","工具链分歧","分歧"],
    ["medianMs","中位耗时","耗时"],["estimatedCost","三轮估费","估费"]];
  $("#count").textContent=rows.length;
  $("#ranking thead").innerHTML=`<tr><th>排名</th><th>模型</th>${fields.map(([key,label,short],i)=>
     `<th class="field-${i}" aria-sort="${key===state.sort?(state.desc?"descending":"ascending"):"none"}"><button data-sort="${key}" aria-label="${label}"><span class="full-label">${label}</span><span class="short-label">${short}</span>${icon(key===state.sort?(state.desc?"chevron-down":"chevron-up"):"arrow-down-up")}</button></th>`).join("")}<th><span class="sr">详情</span></th></tr>`;
  $("#leaderboard-body").innerHTML=rows.map(m=>`<tr data-rank="${m.rank}">
    <td><span class="rank pos-${m.rank}">${String(m.rank).padStart(2,"0")}</span></td>
    <td><button class="model-button">${identity(m)}</button></td>
    <td class="field-0"><div class="total">${bar(m.total)}<div><b>${score(m.total)}</b>${baselineDelta(m)}</div></div></td>
    <td class="field-1">${pct(m.passAt1)}</td><td class="field-2">${pct(m.compileRate)}</td>
    <td class="field-3">${pct(m.contractRate)}</td>
    <td class="field-4">${m.divergences}</td>
    <td class="field-5">${seconds(m.usage)}</td>
    <td class="field-6" title="${m.usage.estimatedCost==null?"缺少推理用量":"三轮估算费用（USD）"}">${cost(m.usage)}</td>
    <td>${icon("chevron-right")}</td></tr>`).join("");
  $("#empty-state").hidden = !!rows.length;
  $("#empty-state").textContent=models.length?"没有匹配的模型":"正在评测，完整成绩将在这里展示。";
  $("#note").innerHTML=icon("info")+`<span>耗时为单次请求中位数。三轮估费覆盖 ${state.data.meta.samplesPerModel} 份回答，单位为 USD。缺少用量时显示「—」。<a href="#scoring">查看估算方法 ↗</a></span>`;
  draw();
}
function matrix(){
  const {models,categories}=state.data;
  const tint = n=>`style="background: hsl(226 77% ${98-n*.45}%);color:${n>=68?"white":"#142b53"}"`;
  $('[data-view="matrix"]').innerHTML=`<div class="panel-head"><h2>能力矩阵</h2><div class="legend">低 <span></span> 高</div></div>
    <div class="scroll"><table class="matrix"><thead><tr><th>模型</th>${categories.map(c=>`<th>${esc(c.label)}</th>`).join("")}</tr></thead><tbody>
    ${models.map(m=>`<tr data-rank="${m.rank}"><td><button class="model-button">${identity(m)}</button></td>
      ${m.categories.map(c=>`<td><div ${tint(c.score)}>${c.score?.toFixed(1)??"—"}</div></td>`).join("")}</tr>`).join("")}</tbody></table></div>
    <div class="panel-foot">${icon("grid-2x2")}${models.length?"各维度按百分制取题目平均分。横向滚动可查看所有维度。":"等待完整评测结果"}</div>`;
}
function method(){
  const {meta,reviewCount,models}=state.data;
  const scored=models.filter(m=>m.usage.meter?.source==="scored").map(m=>m.model).join("、");
  const direct=scored?`${esc(scored)} 按三轮 ${meta.samplesPerModel} 份评分样本的接口用量估费。`:"";
  const partial=models.filter(m=>m.usage.meter?.cacheSamples).map(m=>{
    const {cacheSamples,samples}=m.usage.meter;
    return `${esc(m.provider)} 有 ${samples-cacheSamples} 份回答未返回缓存明细，这部分输入按未命中估算。`;
  }).join("");
  const extra=models.filter(m=>m.usage.meter?.source==="supplemental");
  const brands=[...new Set(extra.map(m=>m.provider))].join("、");
  const basis=brands?`${esc(brands)} 按补测一轮 ${meta.taskCount} 题的接口用量乘以 3 估费。`:"";
  const carbon=models.find(m=>m.model==="gemini-4-carbon" && m.usage.calibration);
  const rough=carbon?`Gemini 4 Carbon 根据 ${carbon.usage.usageSamples} 份历史用量记录和请求耗时粗估。`:"";
  const weights=[["功能正确性",70,"隐藏、边界、对抗用例分别按 1、1.5、2 加权。示例不计分。"],
    ["结构约束",20,"检查参数属性、递归、禁用命令与改动范围。无约束时按功能通过率折算。"],
    ["工程规范",10,"预检零错误 4 分，往返一致 3 分，改动局部性 3 分。"]];
  $('[data-view="scoring"]').innerHTML=`<article class="panel method"><h2>评分构成</h2>
    <p>程序题须通过易语言 IDE 编译。输出预测题按逐行精确匹配率单独计分。</p>
    <div class="segments">${weights.map(([_,n])=>`<span style="width:${n}%">${n}</span>`).join("")}</div>
    <div class="weights">${weights.map(([label,n,text])=>`<div><b>${label} · ${n} 分</b><p>${text}</p></div>`).join("")}</div></article>
    <article class="panel method"><h2>如何阅读成绩</h2>
    <h3>严格通过率与综合得分</h3><p>每题独立采样 3 次，先对同题取平均，再对 54 道题等权平均。通过编译、通过所有计分用例且满足所有结构约束才算严格通过。契约失败计零分，接口和环境故障等待补测。</p>
    <h3>基准与契约失败</h3><p>以官方接口返回的 deepseek-flash 为基准。分差按未四舍五入的综合得分计算。能力分仅统计响应契约合格的样本，便于单独观察格式错误的影响。编译率仅统计 50 道程序题。</p>
    <h3>采样设置</h3><p>DeepSeek、MiniMax 和 Kimi 使用 max，GLM 和 Gemini 使用 high，OpenAI 的 GPT 系列使用 xhigh。Gemini 每次输出上限为 16,384 token，包含推理开销。模型完成请求但未返回正文时按空答计零。</p>
    <h3>耗时与三轮估费</h3><p>耗时取每款模型 ${meta.samplesPerModel} 份回答的单次请求中位数。${direct}${basis}${rough}</p>
    <p>按公开单价分别计算普通输入、缓存命中和含推理的输出。${partial}DeepSeek 采用高峰价。美元折算统一采用 ${esc(meta.priceDate)} 的<a class="fx-source" href="${esc(meta.exchangeRateSource)}" target="_blank" rel="noopener noreferrer">汇率中间价 ↗</a>。估费不含失败尝试，实际扣费以账单为准。</p>
    <p>用量不足以估算费用时显示「—」。耗时和费用均不参与评分。</p>
    <h3>工具链差异</h3><p>使用易语言 5.95 IDE 静态编译并运行，e-packager ${esc(meta.ePackagerVersion)} 做差分。${meta.featureCount} 个探针中，${meta.verifiedFeatures} 个双链一致。Kimi 评测时更新了 AutoLinker，全部探针的输出和状态与原榜一致，已重新验证 ${meta.taskCount} 道题。</p>
    <h3>候选题库</h3><p>当前为校准成绩。${reviewCount} 道题触发饱和、全零或低相关复核条件。题目修订后的成绩将独立建榜。</p>
    <div class="links"><a href="/conformance.json">一致性报告 ${icon("arrow-up-right")}</a><a href="/calibration.json">校准数据 ${icon("arrow-up-right")}</a></div></article>`;
}
function showModel(rank){
  const m=state.data.models.find(x=>x.rank===Number(rank));
  if(!m)return;
  $("#dialog-title").textContent=m.model;
  const breakdown=[["功能",m.components.functional,70],["约束",m.components.constraints,20],["工程",m.components.engineering,10]];
  const stats=[["综合得分",score(m.total)],["严格通过率",pct(m.passAt1)],["编译成功率",pct(m.compileRate)],
    ["标准误",pct(m.error)],["契约失败率",pct(m.contractRate)],["工具链分歧",m.divergences+" 次"]];
  const reasons={empty_answer:"空答",invalid_json:"响应格式",file_set_mismatch:"文件集合不符",file_block:"文件块错误",unexpected_text:"额外文本",invalid_source:"保留名称",compile:"编译失败",pack:"回包失败",timeout:"运行超时",wrong_answer:"答案错误",constraint:"约束违规",crash:"程序崩溃",restricted_command:"指令受限",output_limit:"输出超限",invalid_gbk:"输出编码"};
  const list = (name, data) => `<h3>${name}</h3>${data.map(([k,n,max])=>`<div class="breakdown"><span>${esc(k)}</span>${bar(n/max*100)}<b>${score(n)}</b></div>`).join("")}`;
  $("#dialog-body").innerHTML=`<p>${esc(m.provider)} · ${esc(m.effort)} · ${state.data.meta.samplesPerModel} 个样本</p>
    <p class="ability">契约合格样本的能力分 <b>${score(m.ability)}</b> · API 返回 ${esc(m.observedModels.join("、")||"未声明")}</p>
    ${m.emptyAnswers?`<p class="ability">共 ${m.emptyAnswers} 次空答，其中 ${m.confirmedTokenLimitedEmpty} 次确认达到输出上限。${m.emptyAnswers>m.confirmedTokenLimitedEmpty?"其余未记录结束原因。":""}</p>`:""}
    <div class="stats">${stats.map(([k,v])=>`<div>${k}<b>${v}</b></div>`).join("")}</div>
    <p class="ability">单次中位耗时 ${seconds(m.usage)} · 三轮估费 ${m.usage.estimatedCost==null?"暂无数据":cost(m.usage)+" USD"}</p>
    ${list("程序题分项",breakdown)+list("难度得分",Object.entries(m.difficulty).map(([k,v])=>[k,v,100]))}
    ${list("能力分布",m.categories.map(c=>[c.label,c.score,100]))}
    <h3>失败原因</h3><div class="chips">${Object.entries(m.reasons).filter(([k])=>k!=="passed").map(([k,n])=>`<span>${esc(reasons[k]||k)} ${n}</span>`).join("")||"全部严格通过"}</div>
    <div class="links"><a href="/${esc(m.reportUrl)}" target="_blank" rel="noopener">逐题报告 ${icon("external-link")}</a>
    <a href="/${esc(m.reportUrl.replace("report.md","scorecard.json"))}" target="_blank" rel="noopener">评分数据 ${icon("external-link")}</a>
    <a href="/${esc(m.reportUrl.replace("report.md","manifest.json"))}" target="_blank" rel="noopener">运行配置 ${icon("external-link")}</a></div>`;
  draw();
  $("#model-dialog").showModal();
  $("#model-dialog").scrollTop=0;
}
function view(){
  const tab=["matrix","scoring"].includes(location.hash.slice(1))?location.hash.slice(1):"leaderboard";
  $$("[data-view]").forEach(el=>el.hidden=el.dataset.view!==tab);
  $$("[data-tab]").forEach(el=>el.setAttribute("aria-current",el.dataset.tab===tab?"page":"false"));
}
function render(){
  const {meta,incomplete=[]}=state.data;
  $("#status").innerHTML=[meta.modelCount+" 个模型",meta.taskCount+" 道题",meta.samplesPerModel+" 样本 / 模型","易语言 IDE 5.95"].map(v=>`<span>${v}</span>`).join("");
  $("#progress").innerHTML=incomplete.length?`<div class="panel method"><h2>待补齐评测</h2><p>以下模型尚未完成全部样本，暂不参与排名。</p><div class="chips">${incomplete.map(m=>`<span>${esc(m.model)} · ${m.count} / ${meta.samplesPerModel}</span>`).join("")}</div></div>`:"";
  $("#updated").textContent="更新于 "+new Date(meta.latestResultAt).toLocaleDateString("zh-CN",{timeZone:"Asia/Shanghai"});
  paintMetrics();
  matrix();
  method();
  paintRanking();
  view();
}
document.addEventListener("click",event=>{
  const button=event.target.closest("button");
  if(button?.dataset.sort){
    const key=button.dataset.sort;
    state.desc=key===state.sort?!state.desc:!["contractRate","divergences","medianMs","estimatedCost"].includes(key);
    state.sort=key;
    paintRanking();
  }else if(event.target.closest("[data-rank]")){
    showModel(event.target.closest("[data-rank]").dataset.rank);
  }
});
$("#model-search").addEventListener("input",e=>{state.query=e.target.value;paintRanking()});
$("#close").onclick=()=>$("#model-dialog").close();
$("#model-dialog").onclick=e=>{if(e.target===$("#model-dialog"))e.target.close()};
window.addEventListener("hashchange",view);
async function init(){
  const res=await fetch("/v3.json",{cache:"no-cache"});
  if(!res.ok)throw Error("Unable to load benchmark");
  state.data=await res.json();
  if(state.data.meta.benchmarkVersion!=="v3-deep")throw Error("Unexpected benchmark version");
  render();
}
init().catch(()=>{$("#status").textContent="评测数据加载失败，请刷新页面重试。";});
