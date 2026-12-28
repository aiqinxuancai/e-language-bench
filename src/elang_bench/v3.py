from __future__ import annotations

import collections
import datetime
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from .conformance import checked_features
from .evaluation import evaluate
from .harness import tasks
from .runner import load_json, write_json
from .sampling import SYSTEM, cached_response, client_for, resolve_route, sample
from .scoring_v3 import grade, summarize
from .toolchain import digest, tree_hash
from .workspace import sha256_file


def report(folder, rescore=False):
    manifest = load_json(folder / "manifest.json")
    records = []
    for path in sorted((folder / "records").glob("*.json")):
        r = load_json(path)
        if rescore and not r.get("infra"):
            r["score"] = grade(r)
            write_json(path, r)
        records.append(r)
    card = summarize(records, manifest)
    write_json(folder / "scorecard.json", card)
    lines = [
        f"# {manifest['model']} · {manifest['dataset_version']}",
        "",
        f"已完成 {card['completed_records']} / {card['expected_records']} 个样本。",
        f"综合分 {card['total_score'] if card['total_score'] is not None else '待完成'}。",
        "",
    ]
    if card["run_status"] == "complete":
        lines.extend(
            [
                f"权威编译链为 {manifest['authority']}，每题采样 {manifest['samples_per_task']} 次。",
                f"严格通过率 {card['pass_at_1']:.2%}，程序题编译成功率 {card['compile_rate']:.2%}。",
                f"契约失败率 {card['contract_failure_rate']:.2%}，双链分歧 {card['divergence_count']} 次。",
                "",
            ]
        )
    lines.extend(["| 题号 | 题目 | 难度 | 均分 | 严格通过率 | 分歧样本数 |", "|---|---|---|---:|---:|---:|"])
    for key, x in card["tasks"].items():
        lines.append(
            f"| {key} | {x['title']} | {x['difficulty']} | {x['score']:.2f} | {x['pass_at_1']:.1%} | {x['divergences']} |"
        )
    (folder / "report.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    return card


def check(pipe):
    pipe.preflight()
    features = checked_features(pipe)
    for task in tasks(pipe.root, pipe.cfg):
        unknown = set(task.meta["features"]) - features
        if unknown:
            raise ValueError(f"{task.id} unsupported features {unknown}")
    print("runtime_available=true", pipe.identity["authority"], len(features), "features", flush=True)


def expected_manifest(pipe, cfg, run_id, count, validation_dir, identity):
    if not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9._-]*", run_id) or count < 1:
        raise ValueError("invalid run id or sample count")
    layout = pipe.root / cfg["dataset"]
    data = load_json(layout)
    items = tasks(pipe.root, cfg)
    sha = tree_hash(layout.parent)
    verified = load_json(validation_dir / "verified.json")
    if (
        verified["dataset_sha256"] != sha
        or verified.get("tasks") != [t.id for t in items]
        or (not pipe.portable and verified["identity"] != identity)
    ):
        raise ValueError("dataset not verified for this toolchain")
    manifest = dict(
        identity,
        run_id=run_id,
        benchmark_version="v3-deep",
        dataset_version=data.get("release", "v3.0-rc"),
        dataset_sha256=sha,
        scoring_version="v3.0",
        samples_per_task=count,
        tracks=["raw"],
        sandbox_level="L1+L2",
        runtime_available=True,
        response_contract="files+json",
        tasks=[t.id for t in items],
        system_hash=digest(SYSTEM),
        sandbox=pipe.sandbox,
        ide_workers=pipe.cfg.get("ide_workers", 2),
        conformance_hash=sha256_file(validation_dir / "conformance-report.json"),
        **{k: cfg.get(k) for k in ("model", "provider", "protocol", "reasoning_effort", "base_url")},
    )
    return manifest, items


def prepare(pipe, cfg, run_id, count):
    # New runs and resumptions always require the installed, verified toolchain.
    results = pipe.root / "results"
    manifest, items = expected_manifest(pipe, cfg, run_id, count, results, pipe.identity)
    folder = results / run_id
    path = folder / "manifest.json"
    if path.exists():
        prev = load_json(path)
        prev.pop("created_at", None)
        if prev != manifest:
            raise ValueError(f"resume identity mismatch in {run_id}")
    else:
        manifest["created_at"] = datetime.datetime.now(datetime.UTC).isoformat()
        write_json(path, manifest)
    return folder, items


def collect(root, cfg, folder, jobs):
    client = client_for(root, cfg)
    consecutive = 0
    for task, idx in jobs:
        file = folder / "responses" / f"{task.id}-{idx}.json"
        item = sample(client, cfg, task, idx, file)
        if item["ok"]:
            consecutive = 0
        else:
            consecutive += 1
            print(cfg["model"], task.id, idx, item.get("error"), item.get("code", ""), flush=True)
            if item.get("status") in (401, 403, 400, 404) or consecutive >= 3:
                break
            time.sleep(8 if item.get("status") == 429 else 1)


def run_many(pipe, configs, *, count=3, prefix="cal-", run_id=None, workers=1, offline=False):
    if not configs or workers < 1 or len({m["model"] for m in configs}) != len(configs):
        raise ValueError("nonempty distinct model list and positive worker count required")
    if len(configs) > 1 and run_id:
        raise ValueError("use a prefix for batch runs")
    configs = [resolve_route(pipe.root, cfg) for cfg in configs]
    check(pipe)
    runs = []
    for cfg in configs:
        folder, items = prepare(pipe, cfg, run_id or prefix + cfg["model"], count)
        pending = []
        for i in range(1, count + 1):
            for t in items:
                path = folder / "records" / f"{t.id}-{i}.json"
                cached = cached_response(folder / "responses" / path.name, cfg, t, i)
                if path.exists() and not load_json(path).get("infra"):
                    if not cached or not cached["ok"]:
                        raise ValueError(f"missing original response for {path.name}")
                    if load_json(path).get("content_sha256") != digest(cached["content"]):
                        pending.append((t, i))
                else:
                    pending.append((t, i))
        runs.append((cfg, folder, pending))

    def process(folder, task, idx, response):
        try:
            record = evaluate(pipe, task, response["content"])
        except (OSError, RuntimeError) as exc:
            record = {"infra": type(exc).__name__, "id": task.id}
        record.update(sample=idx, observed=response.get("observed"), elapsed_ms=response["elapsed_ms"])
        write_json(folder / "records" / f"{task.id}-{idx}.json", record)
        print(folder.name, task.id, idx, record.get("infra") or record.get("reason"), flush=True)

    with (
        ThreadPoolExecutor(max_workers=max(1, len(runs) * workers)) as api,
        ThreadPoolExecutor(max_workers=pipe.cfg.get("parallel_cases", 4)) as evaluators,
    ):
        requests = []
        backlog = collections.deque()
        for cfg, folder, jobs in runs:
            if jobs and not offline:
                for n in range(workers):
                    requests.append(api.submit(collect, pipe.root, cfg, folder, jobs[n::workers]))
            backlog.extend((folder, task, i) for task, i in jobs)
        futures = []
        while backlog:
            active = any(not f.done() for f in requests)
            submitted = 0
            for _ in range(len(backlog)):
                folder, task, i = backlog.popleft()
                path = folder / "responses" / f"{task.id}-{i}.json"
                response = load_json(path) if path.exists() else None
                if response and response["ok"]:
                    futures.append(evaluators.submit(process, folder, task, i, response))
                    submitted += 1
                elif active:
                    backlog.append((folder, task, i))
            if active and backlog and not submitted:
                time.sleep(2)
        for f in requests:
            f.result()
        for f in as_completed(futures):
            f.result()
    if (
        pipe.identity != pipe.fingerprint()
        or tree_hash((pipe.root / pipe.cfg["dataset"]).parent)
        != load_json(runs[0][1] / "manifest.json")["dataset_sha256"]
    ):
        raise RuntimeError("toolchain or dataset changed")
    complete = True
    for cfg, folder, _ in runs:
        card = report(folder)
        print(cfg["model"], card["run_status"], card["completed_records"], card["total_score"], flush=True)
        complete &= card["run_status"] == "complete"
    return complete
