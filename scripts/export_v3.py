"""Build a public, credential-free calibration snapshot from verified local runs."""

from __future__ import annotations

import argparse
import datetime
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from elang_bench.conformance import checked_features
from elang_bench.runner import load_json, write_json
from elang_bench.sampling import cached_response, resolve_route
from elang_bench.toolchain import Pipeline, digest
from elang_bench.v3 import expected_manifest, prepare, report
from elang_bench.workspace import sha256_file

DIMENSIONS = [
    "核心库语义",
    "类型与数据",
    "算法与流程",
    "面向对象",
    "多文件工程",
    "系统互操作",
    "阅读与修复",
    "跨语言迁移",
]


def calibration(all_runs):
    if not all_runs:
        return []
    findings = []
    for task in next(iter(all_runs.values()))["tasks"]:
        outcomes, others, rates = [], [], []
        for card in all_runs.values():
            rates.append(card["tasks"][task]["pass_at_1"])
            others.extend([statistics.mean(t["score"] for k, t in card["tasks"].items() if k != task)] * 3)
            outcomes.extend([int(i < round(rates[-1] * 3)) for i in range(3)])
        corr = (
            statistics.correlation(others, outcomes)
            if len(set(others)) > 1 and len(set(outcomes)) > 1
            else None
        )
        flags = []
        if min(rates) > 0.9:
            flags.append("saturated")
        if max(rates) == 0:
            flags.append("zero_review")
        if corr is not None and corr < 0.1:
            flags.append("low_correlation")
        findings.append(
            {
                "id": task,
                "passAt1": round(statistics.mean(outcomes), 5),
                "correlation": round(corr, 5) if corr is not None else None,
                "flags": flags,
            }
        )
    return findings


def comparable_probes(probe):
    """Allow only the AutoLinker plugin and process timings to differ."""
    identity = probe["identity"]
    hashes = {k: v for k, v in identity["tool_hashes"].items() if k != "autolinker"}
    outcomes = {}
    for name, result in probe["probes"].items():
        outcomes[name] = {
            k: {field: value for field, value in v.items() if field != "elapsed_ms"}
            if k in ("ide", "ep") else v
            for k, v in result.items()
        }
    return identity | {"tool_hashes": hashes}, probe["probes_sha256"], outcomes


def checked_run(pipe, cfg, run_id, current, reports):
    """Verify historical runs against their own gate without resuming them."""
    if not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9._-]*", run_id):
        raise ValueError("invalid run id")
    results = pipe.root / "results"
    folder = results / run_id
    if not (folder / "manifest.json").exists():
        # Preserve the zero-sample entry in an in-progress calibration.
        prepare(pipe, cfg, run_id, 3)
    manifest = load_json(folder / "manifest.json")
    key = manifest["conformance_hash"]
    if not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("invalid conformance hash")
    validation = results
    if key != sha256_file(results / "conformance-report.json"):
        validation = results / "toolchains" / key
    if key not in reports:
        path = validation / "conformance-report.json"
        probe = load_json(path)
        if sha256_file(path) != key or comparable_probes(probe) != comparable_probes(current):
            raise ValueError(f"incompatible conformance report for {run_id}")
        reports[key] = probe
    expected, items = expected_manifest(pipe, cfg, run_id, 3, validation, reports[key]["identity"])
    if {k: v for k, v in manifest.items() if k != "created_at"} != expected:
        raise ValueError(f"run identity mismatch in {run_id}")
    return folder, items, manifest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prefix", default="cal-")
    parser.add_argument("--public", action="store_true")
    args = parser.parse_args()
    cfg = load_json(ROOT / "config/bench.json")
    pipe = Pipeline(ROOT, cfg)
    features = checked_features(pipe)
    if pipe.portable or "dev" in pipe.identity["e_packager_version"].lower():
        raise SystemExit("official toolchain required")
    base = ROOT / "web/public" if args.public else ROOT / "results/snapshot"
    cards = {}
    models = []
    incomplete = []
    current = load_json(ROOT / "results/conformance-report.json")
    reports = {}
    for entry in load_json(ROOT / "config/models.v3.json"):
        brand = entry.get("model_brand") or entry["provider"]
        m = resolve_route(ROOT, entry)
        run_id = args.prefix + m["model"]
        folder, items, manifest = checked_run(pipe, cfg | m, run_id, current, reports)
        index = {t.id: t for t in items}
        empty_answers = 0
        token_limited_empty = 0
        for path in (folder / "records").glob("*.json"):
            r = load_json(path)
            task = index[r["id"]]
            response = cached_response(folder / "responses" / path.name, m, task, r["sample"])
            if (
                not response
                or not response["ok"]
                or path.name != f"{task.id}-{r['sample']}.json"
                or r.get("observed") != response.get("observed")
                or r.get("content_sha256") != digest(response["content"])
            ):
                raise ValueError("response mismatch " + str(path))
            if not response["content"].strip():
                empty_answers += 1
                token_limited_empty += response.get("finish_reason") in ("MAX_TOKENS", "length")
            if not r.get("infra") and any(
                r[k] != task.meta[k] for k in ("difficulty", "dimension", "kind", "title")
            ):
                raise ValueError("record metadata mismatch " + str(path))
        card = report(folder, rescore=True)
        print(m["model"], card["completed_records"], card["total_score"], flush=True)
        if card["run_status"] != "complete":
            incomplete.append({"model": m["model"], "count": card["completed_records"]})
            continue
        cards[m["model"]] = card
        models.append(
            {
                "model": m["model"],
                "provider": brand,
                "effort": m["reasoning_effort"],
                "total": card["total_score"],
                "compileRate": card["compile_rate"],
                "passAt1": card["pass_at_1"],
                "error": card["standard_error"],
                "contractRate": card["contract_failure_rate"],
                "divergences": card["divergence_count"],
                "components": card["components"],
                "difficulty": card["difficulty"],
                "observedModels": card["observed_models"],
                "ability": card["ability"],
                "emptyAnswers": empty_answers,
                "confirmedTokenLimitedEmpty": token_limited_empty,
                "reasons": card["reasons"],
                "categories": [
                    {"key": k, "label": label, "score": card["dimensions"][k]}
                    for k, label in zip("ABCDEFGH", DIMENSIONS)
                ],
                "reportUrl": f"reports/{run_id}/report.md",
            }
        )
        target = base / "reports" / run_id
        write_json(target / "scorecard.json", card)
        write_json(
            target / "manifest.json",
            {
                k: v
                for k, v in manifest.items()
                if k not in ("linker", "base_url", "provider", "key_file", "route")
            }
            | {"model_brand": brand},
        )
        (target / "report.md").write_text((folder / "report.md").read_text(encoding="utf8"), encoding="utf8")
    models.sort(key=lambda x: (-x["total"], x["model"]))
    for i, m in enumerate(models, 1):
        m["rank"] = i
    for key, probe in reports.items():
        probe["identity"].pop("linker", None)
        probe["conformance_hash"] = key
    probe, *additional = reports.values()
    probe["additional_reports"] = additional
    write_json(base / "conformance.json", probe)
    findings = calibration(cards)
    pass_rates = [c["pass_at_1"] for c in cards.values()]
    write_json(
        base / "calibration.json",
        {
            "models": list(cards),
            "tasks": findings,
            "bestPassAt1": max(pass_rates) if pass_rates else None,
            "medianPassAt1": statistics.median(pass_rates) if pass_rates else None,
            "review": {
                k: [t["id"] for t in findings if k in t["flags"]]
                for k in ("saturated", "zero_review", "low_correlation")
            },
        },
    )
    snapshot = {
        "meta": {
            "benchmarkVersion": "v3-deep",
            "release": manifest["dataset_version"],
            "latestResultAt": datetime.datetime.now(datetime.UTC).isoformat(),
            "taskCount": len(items),
            "samplesPerModel": len(items) * 3,
            "modelCount": len(models),
            "verifiedFeatures": len(features),
            "featureCount": len(probe["probes"]),
            "datasetSha256": manifest["dataset_sha256"],
            "ePackagerVersion": pipe.identity["e_packager_version"],
        },
        "categories": [{"key": k, "label": v} for k, v in zip("ABCDEFGH", DIMENSIONS)],
        "models": models,
        "incomplete": incomplete,
        "reviewCount": sum(bool(f["flags"]) for f in findings),
    }
    write_json(base / "v3.json", snapshot)


if __name__ == "__main__":
    main()
