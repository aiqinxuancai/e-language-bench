import { createIcons, Search, X, ArrowUpRight, ChevronRight, ChevronDown, ChevronUp, ArrowDownUp,
  CheckCheck, Layers3, Terminal, Trophy, Grid2X2, Info, ExternalLink, ArrowRight } from "lucide";
import "./styles.css";

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => [...document.querySelectorAll(sel)];
const icon = (name) => `<i data-lucide="${name}" aria-hidden="true"></i>`;
const esc = (text) => String(text ?? "").replace(/[<>"'&]/g, c =>
  ({"<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;","&":"&amp;"})[c]);
const draw = () => createIcons({icons:{Search,X,ArrowUpRight,ChevronRight,ChevronDown,ChevronUp,ArrowDownUp,
  CheckCheck,Layers3,Terminal,Trophy,Grid2X2,Info,ExternalLink,ArrowRight},attrs:{"stroke-width":1.8}});
const pct = v => v == null ? "—" : (v*100).toFixed(1)+"%";
const score = v => v == null ? "—" : v.toFixed(2);
const bar = (v) => `<div class="track"><div style="width:${Math.min(100,Math.max(0,v))}%"></div></div>`;
const state = {version:"v3", data:{}, sort:"total", desc:true, query:""};
const current = () => state.data[state.version];
const modern = () => state.version==="v3";
function baselineDelta(m){
  const base=modern() && current().models.find(row=>row.model==="deepseek-flash");
  if (!base) return "";
  const delta=m.total-base.total;
  const label=base===m?"基准":(delta>0?"+":"")+score(delta);
  return `<small class="delta ${delta>0?"above":delta<0?"below":""}" title="相对 deepseek-flash 的综合分差">${label}</small>`;
}
function identity(m) {
  const name = m.model.toLowerCase();
  const [mark,color] = name.startsWith("gpt") ? ["G","jade"] : name.startsWith("gemini") ? ["✦","blue"] :
    name.startsWith("deepseek") ? ["D","azure"] : name.startsWith("glm") ? ["Z","indigo"] :
    name.includes("claude") ? ["C","coral"] : [name[0].toUpperCase(),"gray"];
  return `<span class="mark ${color}">${esc(mark)}</span><span class="id"><b>${esc(m.model)}</b><small>${esc(m.provider || "API")}<em>·</em>${esc(m.effort)}</small></span>`;
}
function paintMetrics(){
  const {models} = current();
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
      <div class="histogram" aria-hidden="true">${ranked.slice(0,10).reverse().map((m,j)=>
        `<span style="height:${Math.max(4,m[key]*(i?100:1))}%"></span>`).join("")}</div></article>`;
  }).join("");
}
function paintRanking(){
  const {models} = current();
  const q = state.query.trim().toLowerCase();
  const rows = models.filter(m=>[m.model,m.provider,m.effort].join(" ").toLowerCase().includes(q))
    .toSorted((a,b)=>(state.desc?-1:1)*(a[state.sort]-b[state.sort]) || a.rank-b.rank);
  const fields = [["total","综合得分"],["passAt1","严格通过率"],["compileRate","编译成功率"],
    ...(modern()?[["contractRate","契约失败率"],["divergences","工具链分歧"]]:[["effectiveFormat","格式得分"],["packFailures","回包失败"]])];
  $("#count").textContent=rows.length;
  $("#ranking thead").innerHTML=`<tr><th>排名</th><th>模型</th>${fields.map(([key,label],i)=>
     `<th class="field-${i}" aria-sort="${key===state.sort?(state.desc?"descending":"ascending"):"none"}"><button data-sort="${key}">${label}${icon(key===state.sort?(state.desc?"chevron-down":"chevron-up"):"arrow-down-up")}</button></th>`).join("")}<th><span class="sr">详情</span></th></tr>`;
  $("#leaderboard-body").innerHTML=rows.map(m=>`<tr data-rank="${m.rank}">
    <td><span class="rank pos-${m.rank}">${String(m.rank).padStart(2,"0")}</span></td>
    <td><button class="model-button">${identity(m)}</button></td>
    <td class="field-0"><div class="total">${bar(m.total)}<div><b>${score(m.total)}</b>${baselineDelta(m)}</div></div></td>
    <td class="field-1">${pct(m.passAt1)}</td><td class="field-2">${pct(m.compileRate)}</td>
    <td class="field-3">${modern()?pct(m.contractRate):score(m.effectiveFormat)}</td>
    <td class="field-4">${modern()?m.divergences:m.packFailures}</td><td>${icon("chevron-right")}</td></tr>`).join("");
  $("#empty-state").hidden = !!rows.length;
  $("#empty-state").textContent=models.length?"没有匹配的模型":"正在评测，完整成绩将在这里展示。";
  $("#note").innerHTML=icon("info")+(modern()?"分差以 deepseek-flash 为基准。点击模型查看分项和逐题报告。":"V2 成绩按当时的编译门槛与静态断言统计。点击模型查看历史报告。");
  draw();
}
function matrix(){
  const {models,categories}=current();
  const tint = n=>`style="background: hsl(226 77% ${98-n*.45}%);color:${n>=68?"white":"#142b53"}"`;
  $('[data-view="matrix"]').innerHTML=`<div class="panel-head"><h2>能力矩阵</h2><div class="legend">低 <span></span> 高</div></div>
    <div class="scroll"><table class="matrix"><thead><tr><th>模型</th>${categories.map(c=>`<th>${esc(c.label)}</th>`).join("")}</tr></thead><tbody>
    ${models.map(m=>`<tr data-rank="${m.rank}"><td><button class="model-button">${identity(m)}</button></td>
      ${m.categories.map(c=>`<td><div ${tint(c.score)}>${c.score?.toFixed(1)??"—"}</div></td>`).join("")}</tr>`).join("")}</tbody></table></div>
    <div class="panel-foot">${icon("grid-2x2")}${models.length?"各维度按百分制取题目平均分。横向滚动可查看所有维度。":"等待完整评测结果"}</div>`;
}
function method(){
  const {meta,scoring,reviewCount}=current();
  const weights=modern()?[["功能正确性",70,"隐藏、边界、对抗用例分别按 1、1.5、2 加权。示例不计分。"],
    ["结构约束",20,"检查参数属性、递归、禁用命令与改动范围。无约束时按功能通过率折算。"],
    ["工程规范",10,"预检零错误 4 分，往返一致 3 分，改动局部性 3 分。"]]:
    scoring.weights.map(w=>[w.label,w.value,""]);
  $('[data-view="scoring"]').innerHTML=`<article class="panel method"><h2>评分构成</h2>
    <p>${modern()?"程序题须通过易语言 IDE 编译。输出预测题按逐行精确匹配率单独计分。":"回包或编译失败记零分。仅检查编译与静态断言，未运行生成的程序。"}</p>
    <div class="segments">${weights.map(([_,n])=>`<span style="width:${n}%">${n}</span>`).join("")}</div>
    <div class="weights">${weights.map(([label,n,text])=>`<div><b>${label} · ${n} 分</b><p>${text}</p></div>`).join("")}</div></article>
    <article class="panel method"><h2>如何阅读成绩</h2>
    ${modern()?`<h3>严格通过率与综合得分</h3><p>每题独立采样 3 次，先对同题取平均，再对 54 道题等权平均。通过编译、通过所有计分用例且满足所有结构约束才算严格通过。契约失败计零分，接口和环境故障等待补测。</p>
    <h3>基准与契约失败</h3><p>以官方接口返回的 deepseek-flash 为基准。分差按未四舍五入的综合得分计算。能力分仅统计响应契约合格的样本，便于单独观察格式错误的影响。编译率仅统计 50 道程序题。</p>
    <h3>采样设置</h3><p>DeepSeek 使用 max，GLM 和 Gemini 使用 high，GPT 通过 aihub.dog 使用 xhigh。Gemini 每次输出上限为 16,384 token，包含推理开销。模型完成请求但未返回正文时按空答计零。</p>
    <h3>工具链差异</h3><p>使用易语言 5.95 IDE 静态编译并运行，e-packager ${esc(meta.ePackagerVersion)} 做差分。两条链的差异单独记录。${meta.featureCount} 个探针中，${meta.verifiedFeatures} 个双链一致。</p>
    <h3>候选题库</h3><p>当前为校准成绩。${reviewCount} 道题触发饱和、全零或低相关复核条件。题目修订后的成绩将独立建榜。</p>
    <div class="links"><a href="/conformance.json">一致性报告 ${icon("arrow-up-right")}</a><a href="/calibration.json">校准数据 ${icon("arrow-up-right")}</a></div>`:
    `<p>每个模型完成 20 道题，每题一次采样。格式和工程可靠性占 45 分，编译占 35 分，静态断言占 20 分。每次回包失败扣 15 分。V2 分数仅用于同版本对照。</p>`}</article>`;
}
function showModel(rank){
  const m=current().models.find(x=>x.rank===Number(rank));
  if(!m)return;
  $("#dialog-title").textContent=m.model;
  const breakdown=modern()?[["功能",m.components.functional,70],["约束",m.components.constraints,20],["工程",m.components.engineering,10]]:[];
  const stats=[["综合得分",score(m.total)],["严格通过率",pct(m.passAt1)],["编译成功率",pct(m.compileRate)],
    ...(modern()?[["标准误",pct(m.error)],["契约失败率",pct(m.contractRate)],["工具链分歧",m.divergences+" 次"]]:[])];
  const reasons={empty_answer:"空答",invalid_json:"响应格式",file_set_mismatch:"文件集合不符",file_block:"文件块错误",unexpected_text:"额外文本",invalid_source:"保留名称",compile:"编译失败",pack:"回包失败",timeout:"运行超时",wrong_answer:"答案错误",constraint:"约束违规",crash:"程序崩溃",restricted_command:"指令受限",output_limit:"输出超限",invalid_gbk:"输出编码"};
  const list = (name, data) => `<h3>${name}</h3>${data.map(([k,n,max])=>`<div class="breakdown"><span>${esc(k)}</span>${bar(n/max*100)}<b>${score(n)}</b></div>`).join("")}`;
  $("#dialog-body").innerHTML=`<p>${esc(m.provider)} · ${esc(m.effort)} · ${current().meta.samplesPerModel} 个样本</p>
    ${modern()?`<p class="ability">契约合格样本的能力分 <b>${score(m.ability)}</b> · API 返回 ${esc(m.observedModels.join("、")||"未声明")}</p>`:""}
    ${m.emptyAnswers?`<p class="ability">共 ${m.emptyAnswers} 次空答，含程序和预测题。其中 ${m.confirmedTokenLimitedEmpty} 次确认达到输出上限，其余未记录结束原因。</p>`:""}
    <div class="stats">${stats.map(([k,v])=>`<div>${k}<b>${v}</b></div>`).join("")}</div>
    ${modern()?list("程序题分项",breakdown)+list("难度得分",Object.entries(m.difficulty).map(([k,v])=>[k,v,100])):""}
    ${list("能力分布",m.categories.map(c=>[c.label,c.score,100]))}
    ${modern()?`<h3>失败原因</h3><div class="chips">${Object.entries(m.reasons).filter(([k])=>k!=="passed").map(([k,n])=>`<span>${esc(reasons[k]||k)} ${n}</span>`).join("")||"全部严格通过"}</div>`:""}
    <div class="links"><a href="/${esc(m.reportUrl)}" target="_blank" rel="noopener">逐题报告 ${icon("external-link")}</a>
    ${modern()?`<a href="/${esc(m.reportUrl.replace("report.md","scorecard.json"))}" target="_blank" rel="noopener">评分数据 ${icon("external-link")}</a>
    <a href="/${esc(m.reportUrl.replace("report.md","manifest.json"))}" target="_blank" rel="noopener">运行配置 ${icon("external-link")}</a>`:""}</div>`;
  draw();
  $("#model-dialog").showModal();
}
function view(){
  const tab=["matrix","scoring"].includes(location.hash.slice(1))?location.hash.slice(1):"leaderboard";
  $$("[data-view]").forEach(el=>el.hidden=el.dataset.view!==tab);
  $$("[data-tab]").forEach(el=>el.setAttribute("aria-current",el.dataset.tab===tab?"page":"false"));
}
function render(){
  const {meta,incomplete=[]}=current();
  $$("[data-version]").forEach(el=>el.setAttribute("aria-pressed",el.dataset.version===state.version));
  $("#version-label").textContent=modern()?"V3.0 RC  /  校准评测":"V2  /  历史归档";
  $("#subtitle").textContent=modern()?"用真实 IDE 编译和运行模型生成的程序，比较代码在隐藏用例中的表现。":"查看旧版编译与静态语义评测成绩。";
  $("#status").innerHTML=[meta.modelCount+" 个模型",meta.taskCount+" 道题",meta.samplesPerModel+" 样本 / 模型",modern()?"易语言 IDE 5.95":"e-packager 1.2.7"].map(v=>`<span>${v}</span>`).join("");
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
  if(button?.dataset.version){
    state.version=button.dataset.version;
    state.sort="total"; state.desc=true;
    state.query=$("#model-search").value="";
    render();
  }else if(button?.dataset.sort){
    const key=button.dataset.sort;
    state.desc=key===state.sort?!state.desc:!["contractRate","divergences","packFailures"].includes(key);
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
  const datasets=await Promise.all(["v3","data"].map(async key=>{
    const res=await fetch(`/${key}.json`,{cache:"no-cache"});
    if(!res.ok)throw Error(key);
    return res.json();
  }));
  [state.data.v3,state.data.v2]=datasets;
  if(state.data.v3.meta.benchmarkVersion!=="v3-deep"||state.data.v2.meta.benchmarkVersion!=="v2-compile")throw Error("wrong version");
  render();
}
init().catch(()=>{$("#status").textContent="评测数据加载失败，请刷新页面重试。";});
