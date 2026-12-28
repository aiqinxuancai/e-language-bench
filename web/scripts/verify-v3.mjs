import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readdir, readFile } from "node:fs/promises";
import { resolve } from "node:path";

const sha256 = data => createHash("sha256").update(data).digest("hex");
const hash = /^[0-9a-f]{64}$/;
const json = async path => JSON.parse(await readFile(path, "utf8"));

function verifyUsage({model,usage:u,emptyAnswers}, meta) {
  assert.ok(u, "Missing usage snapshot. Run scripts/export_usage.py on the archived responses.");
  assert.equal(u.samples,meta.samplesPerModel);
  assert.equal(u.rounds.length,meta.samplesPerModel/meta.taskCount);
  for (const r of u.rounds) {
    assert.equal(r.samples,meta.taskCount);
    for (const field of ["usageSamples","retriedSamples","estimatedInputTokens","estimatedVisibleTokens","totalMs"]) {
      assert.ok(Number.isSafeInteger(r[field]) && r[field]>=0);
    }
    assert.ok(r.usageSamples<=r.samples && r.retriedSamples<=r.samples);
    assert.ok(r.medianMs>=0 && r.medianMs<=r.p95Ms && r.p95Ms<=r.totalMs);
    if (u.calibration) assert.ok(Number.isFinite(r.estimatedCost) && r.estimatedCost>0);
    else assert.equal(r.estimatedCost,null);
  }
  const sum = key => u.rounds.reduce((n,r)=>n+r[key],0);
  for (const k of ["samples","usageSamples","retriedSamples","estimatedInputTokens","estimatedVisibleTokens","totalMs"]) {
    assert.equal(sum(k),u[k],model+" rounds mismatch for "+k);
  }
  if (u.meter?.source==="scored") {
    assert.equal(u.usageSamples,u.samples);
    for (const k of ["medianMs","p95Ms","totalMs"]) assert.equal(u.meter[k],u[k]);
  }
  if (u.reportedUsage) assert.ok(u.usageSamples>=u.reportedUsage.samples);
  if (u.calibration) {
    const c=u.calibration;
    assert.equal(model,"gemini-4-carbon");
    assert.ok(c.observations>=2 && c.observations<=u.usageSamples);
    assert.ok(c.medianTokensPerSecond>0 && c.retryOutputTokens>0 && c.leaveOneOutMaeTokens>=0);
    assert.ok(Number.isFinite(u.estimatedCost) && Math.abs(u.estimatedCost-sum("estimatedCost"))<1e-6);
  } else if (u.meter) {
    const m=u.meter;
    assert.ok(m.samples===meta.taskCount || m.samples===meta.samplesPerModel);
    assert.equal(m.source,m.samples===u.samples?"scored":"supplemental");
    assert.equal(m.ratePeriod,model==="deepseek-flash"?"peak":"standard");
    for (const key of ["inputTokens","outputTokens","totalMs"]) {
      assert.ok(Number.isSafeInteger(m[key]) && m[key]>0);
    }
    assert.ok(m.medianMs>=0 && m.medianMs<=m.p95Ms && m.p95Ms<=m.totalMs);
    for (const [k,max] of [["cachedTokens",m.inputTokens],["reasoningTokens",m.outputTokens]]) {
      assert.ok(m[k]===null || (Number.isSafeInteger(m[k]) && m[k]>=0 && m[k]<=max));
    }
    if (m.cacheSamples!=null) {
      assert.ok(Number.isSafeInteger(m.cacheSamples) && m.cacheSamples>0 && m.cacheSamples<m.samples);
      assert.ok(Number.isSafeInteger(m.cachedTokens));
    }
    if (m.cacheWriteTokens!=null) {
      assert.ok(Number.isSafeInteger(m.cacheWriteSamples) && m.cacheWriteSamples>0 && m.cacheWriteSamples<=m.samples);
      assert.ok(Number.isSafeInteger(m.cacheWriteTokens) && m.cacheWriteTokens>=0);
      assert.ok(m.cacheWriteTokens+(m.cachedTokens??0)<=m.inputTokens);
    }
    const rate=u.rates.at(-1);
    const cached=m.cachedTokens??0;
    const billed=((m.inputTokens-cached)*rate.inputPerMillion + cached*rate.cachedPerMillion +
      m.outputTokens*rate.outputPerMillion)/1e6;
    assert.ok(Number.isFinite(m.costUsd) && Math.abs(billed-m.costUsd)<1e-8);
    assert.ok(Number.isFinite(u.estimatedCost) && Math.abs(u.estimatedCost-billed*u.samples/m.samples)<1e-8);
  } else assert.equal(u.estimatedCost,null);
  if (/^(glm|deepseek|gpt)-/.test(model)) assert.ok(u.meter,model+" needs metered usage");
  if (u.tokenizer===null) {
    assert.equal(u.meter?.source,"scored");
    assert.ok(Number.isSafeInteger(u.meter.reasoningTokens));
    assert.equal(u.estimatedInputTokens,u.meter.inputTokens);
    assert.equal(u.estimatedVisibleTokens,u.meter.outputTokens-u.meter.reasoningTokens);
  } else assert.match(u.tokenizer,/^[\w.-]+\/[\w.-]+$/);
  assert.ok(Number.isSafeInteger(u.totalMs) && u.totalMs>0);
  assert.ok(Number.isSafeInteger(u.p95Ms) && u.p95Ms<=u.totalMs);
  assert.ok(Number.isFinite(u.medianMs) && u.medianMs>=0 && u.medianMs<=u.p95Ms);
  assert.equal(u.currency,"USD");
  assert.match(u.priceDate ?? meta.priceDate,/^\d{4}-\d{2}-\d{2}$/);
  assert.equal(new URL(u.priceSource).protocol,"https:");
  assert.ok(Number.isSafeInteger(u.estimatedInputTokens) && u.estimatedInputTokens>0);
  assert.ok(Number.isSafeInteger(u.estimatedVisibleTokens) && u.estimatedVisibleTokens>=0);
  assert.equal(u.rates.length,model==="deepseek-flash" ? 2 : 1);
  for (const r of u.rates) {
    assert.ok(Number.isFinite(r.inputPerMillion) && r.inputPerMillion>0);
    assert.ok(Number.isFinite(r.cachedPerMillion) && r.cachedPerMillion>=0 && r.cachedPerMillion<=r.inputPerMillion);
    assert.ok(Number.isFinite(r.outputPerMillion) && r.outputPerMillion>0);
    const cost = (u.estimatedInputTokens*r.inputPerMillion + u.estimatedVisibleTokens*r.outputPerMillion)/1e6;
    assert.ok(Math.abs(r.estimatedTextCost-cost)<1e-8, model+" text cost mismatch");
  }
  const r=u.reportedUsage;
  if (r!==null) {
    for(const value of Object.values(r)) assert.ok(Number.isSafeInteger(value) && value>=0);
    assert.ok(r.samples>0 && r.samples<=u.samples);
    assert.ok(r.emptySamples<=emptyAnswers && r.emptySamples<=r.samples && r.candidateSamples<=r.samples);
    assert.ok(r.emptyThoughtTokens<=r.thoughtTokens && r.thoughtTokens+r.candidateTokens<=r.totalTokens);
    assert.ok(r.estimatedCandidateTokens<=u.estimatedVisibleTokens);
  }
}

// Match Python tree_hash over the exact checked-out bytes, including GBK test outputs.
async function fingerprint(root) {
  const files = {};
  async function visit(dir) {
    for (const item of await readdir(resolve(root, dir), { withFileTypes: true })) {
      const name = dir + item.name;
      if (item.isDirectory()) await visit(name + "/");
      else if (item.isFile()) files[name] = sha256(await readFile(resolve(root, name)));
    }
  }
  await visit("");
  return sha256("{" + Object.keys(files).sort().map(name =>
    JSON.stringify(name) + ": " + JSON.stringify(files[name])).join(", ") + "}");
}

function comparableProbes(report) {
  const {identity,probes,probes_sha256}=structuredClone(report);
  delete identity.tool_hashes.autolinker;
  for (const result of Object.values(probes)) {
    for (const engine of ["ep","ide"]) if(result[engine]) delete result[engine].elapsed_ms;
  }
  return {identity,probes,probes_sha256};
}

export async function verifyV3(root) {
  const base = resolve(root,"web/public");
  const {meta, models, categories, reviewCount} = await json(resolve(base,"v3.json"));
  const probes = await json(resolve(base,"conformance.json"));
  const calibration = await json(resolve(base,"calibration.json"));
  const dataset = resolve(root,"benchmarks/v3");
  const suite = await json(resolve(dataset,"suite.json"));
  assert.equal(meta.benchmarkVersion, "v3-deep");
  const published = new Set(models.map(m=>m.reportUrl.split("/")[1]));
  assert.deepEqual(new Set(await readdir(resolve(base,"reports"))),published,"Only listed reports can be deployed");
  assert.ok(!(await readdir(base)).includes("data.json"),"Unexpected legacy dataset");
  assert.equal(meta.release,suite.release);
  assert.equal(meta.datasetSha256,await fingerprint(dataset),"V3 suite hash mismatch");
  assert.equal(probes.probes_sha256,await fingerprint(resolve(dataset,"conformance")));
  assert.equal(meta.verifiedFeatures,Object.values(probes.probes).filter(p=>p.status==="passed").length);
  assert.equal(meta.featureCount,Object.keys(probes.probes).length);
  assert.equal(meta.taskCount,suite.tasks.length);
  assert.equal(meta.samplesPerModel,3*meta.taskCount);
  assert.equal(meta.modelCount,models.length);
  if (models.length) assert.match(meta.priceDate ?? "",/^\d{4}-\d{2}-\d{2}$/, "Missing usage pricing date");
  if (models.length) {
    assert.ok(Number.isFinite(meta.cnyPerUsd) && meta.cnyPerUsd>0);
    assert.equal(new URL(meta.exchangeRateSource).protocol,"https:");
  }
  assert.equal(new Set(models.map(m=>m.model)).size,models.length);
  assert.deepEqual(new Set(calibration.models),new Set(models.map(m=>m.model)));
  assert.equal(reviewCount,calibration.tasks.filter(t=>t.flags.length).length);
  if (models.length) assert.deepEqual(new Set(calibration.tasks.map(t=>t.id)),new Set(suite.tasks));
  assert.match(meta.ePackagerVersion,/^v?\d+\.\d+\.\d+$/);
  assert.deepEqual(categories.map(c=>c.key),[..."ABCDEFGH"]);
  const reports=new Map();
  for (const report of [probes,...probes.additional_reports]) {
    assert.match(report.conformance_hash,hash);
    assert.ok(!reports.has(report.conformance_hash));
    assert.ok(!("linker" in report.identity));
    assert.deepEqual(comparableProbes(report),comparableProbes(probes),"Incompatible compiler probe results");
    reports.set(report.conformance_hash,report.identity);
  }
  for (const [index,model] of models.entries()) {
    verifyUsage(model,meta);
    assert.equal(model.rank,index+1);
    assert.ok(!index || model.total<=models[index-1].total);
    assert.match(model.reportUrl,/^reports\/[a-zA-Z0-9][a-zA-Z0-9._-]*\/report\.md$/);
    const folder = resolve(base,model.reportUrl,"..");
    const manifest = await json(resolve(folder,"manifest.json"));
    const card = await json(resolve(folder,"scorecard.json"));
    assert.equal(manifest.benchmark_version,meta.benchmarkVersion);
    assert.equal(manifest.dataset_version,meta.release);
    assert.equal(manifest.dataset_sha256,meta.datasetSha256);
    assert.equal(manifest.e_packager_version,meta.ePackagerVersion);
    assert.equal(manifest.model,model.model);
    assert.equal(manifest.model_brand,model.provider);
    if(model.model.startsWith("gpt-"))assert.equal(model.provider,"OpenAI");
    if(["MiniMax-M4","kimi-k3.2-flash"].includes(model.model)) {
      assert.equal(model.provider,model.model==="MiniMax-M4"?"MiniMax":"Kimi");
      assert.equal(model.effort,"max");
      assert.deepEqual(model.observedModels,[model.model]);
      assert.deepEqual(card.observed_models,model.observedModels);
      assert.equal(model.usage.meter?.source,"scored");
    }
    assert.equal(manifest.reasoning_effort,model.effort);
    assert.equal(manifest.runtime_available,true);
    assert.equal(manifest.authority,"ide");
    assert.equal(manifest.samples_per_task,3);
    assert.deepEqual(manifest.tracks,["raw"]);
    assert.deepEqual(manifest.tasks,suite.tasks);
    const identity=reports.get(manifest.conformance_hash);
    assert.ok(identity,"Missing toolchain report for "+model.model);
    assert.equal(manifest.authority,identity.authority);
    assert.equal(manifest.e_packager_version,identity.e_packager_version);
    assert.deepEqual(manifest.tool_hashes,identity.tool_hashes);
    for (const key of ["e_packager","eide","adapter","autolinker","autolinker_test","krnln","krnln_static","linker"]) {
      assert.match(manifest.tool_hashes[key],hash);
    }
    assert.match(manifest.conformance_hash,hash);
    for(const field of ["base_url","linker","api_key","key_file","provider","route"]) assert.ok(!(field in manifest));
    assert.equal(card.run_status,"complete");
    assert.equal(card.expected_records,meta.samplesPerModel);
    assert.equal(card.completed_records,card.expected_records);
    assert.equal(card.infrastructure_failures,0);
    assert.deepEqual(Object.keys(card.tasks),suite.tasks);
    for(const t of Object.values(card.tasks)) assert.equal(t.count,3);
    assert.ok(Number.isFinite(card.total_score) && card.total_score>=0 && card.total_score<=100);
    assert.equal(model.total,card.total_score);
    assert.equal(model.passAt1,card.pass_at_1);
    assert.equal(model.compileRate,card.compile_rate);
    assert.equal(model.contractRate,card.contract_failure_rate);
    assert.equal(model.divergences,card.divergence_count);
    assert.deepEqual(model.difficulty,card.difficulty);
    assert.deepEqual(model.components,card.components);
    assert.deepEqual(model.categories,categories.map(c=>({...c,score:card.dimensions[c.key]})));
    assert.ok((await readFile(resolve(base,model.reportUrl),"utf8")).includes(model.model));
  }
  console.log("Verified V3 dataset and "+models.length+" complete reports");
}
