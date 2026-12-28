"""Add offline cost estimates and measured latencies by sample index to an existing V3 snapshot."""

from __future__ import annotations

import argparse
import hashlib
import math
import re
import statistics
import sys
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from elang_bench.harness import tasks
from elang_bench.runner import load_json, write_json
from elang_bench.sampling import SYSTEM, cached_response
from elang_bench.toolchain import digest, tree_hash

VOCAB = ROOT / ".temp/vocab"
DS = "deepseek-ai/DeepSeek-V4.1-Flash-1214"
GLM = "zai-org/GLM-5.3-Flash"
GPT = "openai/gpt-oss-20b"
GEMMA = "google/gemma-4-E4B-it"
VOCAB_HASHES = {
    DS: "c90dfa01249db1be4245780a052ede752e1361c612ac6d08e2bdada7d599476b",
    GLM: "19e773648cb4e65de8660ea6365e10acca112d42a854923df93db4a6f333a82d",
    GPT: "0614fe83cadab421296e664e1f48f4261fa8fef6e03e63bb75c20f38e37d07d3",
    GEMMA: "91d9cf86906f78e197021fda88214d448e5c120665d0243a8e776e046986c6bc",
}
# Public standard rates per million uncached input / output tokens.
PRICE_DATE = "2026-12-15"
# Later additions keep their own quote date and the same exchange rate.
MODEL_PRICE_DATES = {"MiniMax-M4": "2026-12-16", "kimi-k3.2-flash": "2026-12-28"}
# USD/CNY central parity for PRICE_DATE. Keep native list prices in PRICES.
CNY_PER_USD = 6.7066
FX_SOURCE = "https://www.xinhuanet.com/20261215/e380a3a2cc304adaac46324a90b024f5/c.html"
DS_PRICE = "https://api-docs.deepseek.com/zh-cn/quick_start/pricing/"
GLM_PRICE = "https://open.bigmodel.cn/pricing"
GPT_PRICE = "https://developers.openai.com/api/docs/pricing/"
GEMINI_PRICE = "https://ai.google.dev/gemini-api/docs/pricing"
MINIMAX_PRICE = "https://platform.minimax.cn/docs/pricing/overview"
KIMI_PRICE = "https://www.kimi.com/en/blog/kimi-k3-2-flash"
# Each rate is (uncached input, output including reasoning, cached input).
PRICES = {
    "deepseek-flash": (
        DS,
        "CNY",
        DS_PRICE,
        [(1, 4, 0.02), (2, 8, 0.04)],
    ),  # off-peak, peak
    "glm-5.3-flash": (GLM, "CNY", GLM_PRICE, [(0.8, 2.8, 0.23)]),
    "glm-5.4": (GLM, "CNY", GLM_PRICE, [(8, 28, 2)]),
    "gpt-6.3-astra": (GPT, "USD", GPT_PRICE, [(8, 40, 0.40)]),
    "gpt-6.2-sol": (GPT, "USD", GPT_PRICE, [(2, 10, 0.10)]),
    "gpt-6.1-terra": (GPT, "USD", GPT_PRICE, [(1, 5, 0.05)]),
    "gemini-4-carbon": (GEMMA, "USD", GEMINI_PRICE, [(4, 20, 0.20)]),
    "gemini-4-neon": (GEMMA, "USD", GEMINI_PRICE, [(3, 15, 0.15)]),
    "gemini-4-hydrogen": (GEMMA, "USD", GEMINI_PRICE, [(1.5, 7.5, 0.075)]),
    "MiniMax-M4": (None, "CNY", MINIMAX_PRICE, [(5, 20, 0.30)]),
    "kimi-k3.2-flash": (None, "USD", KIMI_PRICE, [(0.30, 1.20, 0.006)]),
}


def metered_tokens(usage):
    """Normalize provider counters without adding reasoning or cache hits twice."""
    if "promptTokenCount" in usage and "totalTokenCount" in usage:
        prompt = usage["promptTokenCount"]
        output = usage["totalTokenCount"] - prompt
        cached = usage.get("cachedContentTokenCount")
        reasoning = usage.get("thoughtsTokenCount")
    elif "input_tokens" in usage and "output_tokens" in usage:
        prompt, output = usage["input_tokens"], usage["output_tokens"]
        cached = usage.get("cached_tokens")
        reasoning = usage.get("reasoning_tokens")
        misses = usage.get("cache_miss_tokens")
        if cached is not None and misses is not None and cached + misses != prompt:
            raise ValueError("Inconsistent cached input count")
        if usage.get("total_tokens", prompt + output) != prompt + output:
            raise ValueError("Inconsistent total token count")
    else:
        return None
    if any(type(n) is not int or n < 0 for n in (prompt, output)):
        raise ValueError("Invalid token count")
    for count, maximum in [(cached, prompt), (reasoning, output)]:
        if count is not None and (type(count) is not int or not 0 <= count <= maximum):
            raise ValueError("Invalid token subset")
    return {
        "inputTokens": prompt,
        "outputTokens": output,
        "cachedTokens": cached,
        "reasoningTokens": reasoning,
    }


def meter_totals(responses):
    rows = [metered_tokens(r.get("usage", {})) for r in responses]
    if not rows or any(r is None for r in rows):
        return None
    counts = {
        key: sum(r[key] for r in rows)
        if all(r[key] is not None for r in rows)
        else None
        for key in rows[0]
    }
    # Keep known hits even when some requests omit the cache breakdown.
    hits = [r["cachedTokens"] for r in rows if r["cachedTokens"] is not None]
    if 0 < len(hits) < len(rows):
        counts["cachedTokens"] = sum(hits)
        counts["cacheSamples"] = len(hits)
    writes = []
    for response, row in zip(responses, rows, strict=True):
        write = response["usage"].get("cache_write_tokens")
        if write is not None:
            misses = row["inputTokens"] - (row["cachedTokens"] or 0)
            if type(write) is not int or not 0 <= write <= misses:
                raise ValueError("Invalid cache write count")
            writes.append(write)
    if writes:
        counts["cacheWriteTokens"] = sum(writes)
        counts["cacheWriteSamples"] = len(writes)
    return {**counts, **latency([r["elapsed_ms"] for r in responses])}


def cost_from_counts(counts, rate):
    hits = counts["cachedTokens"] or 0
    return (
        (counts["inputTokens"] - hits) * rate["inputPerMillion"]
        + hits * rate["cachedPerMillion"]
        + counts["outputTokens"] * rate["outputPerMillion"]
    ) / 1_000_000


def read_meter(row, items, meta, prefix):
    """Only accept a complete independent one-sample run with matching task identities."""
    folder = ROOT / "results" / (prefix + row["model"])
    manifest = load_json(folder / "manifest.json")
    source = load_json(
        ROOT / "results" / Path(row["reportUrl"]).parent.name / "manifest.json"
    )
    fields = (
        "model",
        "reasoning_effort",
        "protocol",
        "base_url",
        "tasks",
        "system_hash",
        "dataset_sha256",
    )
    if (
        any(manifest[k] != source[k] for k in fields)
        or manifest["samples_per_task"] != 1
        or manifest["dataset_sha256"] != meta["datasetSha256"]
        or manifest["tasks"] != [t.id for t in items]
    ):
        raise ValueError("Metering run mismatch for " + row["model"])
    card = load_json(folder / "scorecard.json")
    if (
        card["run_status"] != "complete"
        or card["completed_records"] != meta["taskCount"]
        or card["infrastructure_failures"] != 0
    ):
        raise ValueError("Incomplete metering run for " + row["model"])
    responses = []
    for task in items:
        name = task.id + "-1.json"
        r = cached_response(folder / "responses" / name, manifest, task, 1)
        record = load_json(folder / "records" / name)
        if (
            not r
            or not r["ok"]
            or r.get("observed") not in row["observedModels"]
            or record["id"] != task.id
            or record["sample"] != 1
            or record["content_sha256"] != digest(r["content"])
            or record["elapsed_ms"] != r["elapsed_ms"]
        ):
            raise ValueError("Missing or mismatched metering sample " + name)
        if (
            r["identity"]
            != load_json(ROOT / "results" / source["run_id"] / "responses" / name)[
                "identity"
            ]
        ):
            raise ValueError("Different metering prompt " + name)
        responses.append(r)
    totals = meter_totals(responses)
    if not totals or totals["samples"] != meta["taskCount"]:
        raise ValueError("Incomplete counters for " + row["model"])
    return totals


def usd_rates(model):
    _, currency, _, native = PRICES[model]
    if currency == "USD":
        return native
    if currency != "CNY":
        raise ValueError(f"Unsupported rate currency: {currency}")
    return [tuple(value / CNY_PER_USD for value in rate) for rate in native]


def publish_prices(snapshot):
    """Price the existing token totals in USD without changing usage or scores."""
    snapshot["meta"].update(
        priceDate=PRICE_DATE, cnyPerUsd=CNY_PER_USD, exchangeRateSource=FX_SOURCE
    )
    for row in snapshot["models"]:
        usage = row["usage"]
        inputs = usage["estimatedInputTokens"]
        outputs = usage["estimatedVisibleTokens"]
        model = row["model"]
        usage["currency"] = "USD"
        usage["priceSource"] = PRICES[model][2]
        if model in MODEL_PRICE_DATES:
            usage["priceDate"] = MODEL_PRICE_DATES[model]
        usage["rates"] = [
            {
                "inputPerMillion": i,
                "outputPerMillion": o,
                "cachedPerMillion": cache_rate,
                "estimatedTextCost": round((inputs * i + outputs * o) / 1_000_000, 10),
            }
            for i, o, cache_rate in usd_rates(model)
        ]
        if meter := usage.get("meter"):
            # Use peak rates for the DeepSeek comparison, holding rates fixed across rounds.
            meter["source"] = (
                "scored" if meter["samples"] == usage["samples"] else "supplemental"
            )
            meter["ratePeriod"] = "peak" if model == "deepseek-flash" else "standard"
            total = cost_from_counts(meter, usage["rates"][-1])
            meter["costUsd"] = round(total, 10)
            usage["estimatedCost"] = round(
                total * usage["samples"] / meter["samples"], 10
            )


def vocabulary(repo, download=False):
    path = VOCAB / (repo.split("/")[1] + ".json")
    if download and not path.exists():
        from urllib.request import urlopen

        with urlopen(
            f"https://huggingface.co/{repo}/resolve/main/tokenizer.json", timeout=90
        ) as res:
            data = res.read()
    else:
        data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != VOCAB_HASHES[repo]:
        raise ValueError(f"Unexpected vocabulary for {repo}")
    if download and not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return data


@cache
def encoder(repo):
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_buffer(vocabulary(repo))
    tokenizer.no_truncation()
    tokenizer.no_padding()
    return tokenizer


def latency(times):
    ordered = sorted(times)
    return {
        "samples": len(times),
        "totalMs": sum(times),
        "medianMs": statistics.median(times),
        "p95Ms": ordered[math.ceil(len(times) * 0.95) - 1],
    }


GEMINI_LIMIT = 16_384


def carbon_estimate(samples, input_rate, output_rate):
    """Estimate the retained outputs only. Never borrow a different model's throughput."""
    known = [s for s in samples if s["usage"]]
    if not known:
        return None

    def output(s):
        usage = s["usage"]
        if "candidatesTokenCount" not in usage and not s["blank"]:
            raise ValueError("Missing candidate count for nonempty output")
        return usage["thoughtsTokenCount"] + usage.get("candidatesTokenCount", 0)

    def rate(s):
        return output(s) * 1000 / s["ms"]

    fit = [s for s in known if not s["retried"] and s["ms"] > 0]
    if len(fit) < 2 or not any(not s["blank"] for s in fit):
        return None
    speed = statistics.median(map(rate, fit))
    typical = round(statistics.mean(output(s) for s in fit if not s["blank"]))

    def predict(s, tokens_per_second):
        # A retry includes failed calls and waiting time, so it cannot measure generation.
        estimate = (
            typical if s["retried"] else round(tokens_per_second * s["ms"] / 1000)
        )
        return min(GEMINI_LIMIT, max(s["visible"], estimate))

    errors = []
    for s in fit:
        other_speed = statistics.median(rate(t) for t in fit if t is not s)
        errors.append(abs(predict(s, other_speed) - output(s)))

    for s in samples:
        if s["usage"]:
            generated = output(s)
            prompt = s["usage"]["totalTokenCount"] - generated
        else:
            generated = predict(s, speed)
            prompt = s["prompt"]
        if not 0 <= generated <= GEMINI_LIMIT or prompt < 0:
            raise ValueError("Invalid token breakdown")
        s["cost"] = (prompt * input_rate + generated * output_rate) / 1_000_000
    return {
        "observations": len(fit),
        "medianTokensPerSecond": round(speed, 3),
        "leaveOneOutMaeTokens": round(statistics.mean(errors)),
        "retryOutputTokens": typical,
    }


def summary(samples):
    known = [s for s in samples if s["usage"] or s.get("metered")]
    estimated = all("cost" in s for s in samples)
    return {
        **latency([s["ms"] for s in samples]),
        "estimatedInputTokens": sum(s["prompt"] for s in samples),
        "estimatedVisibleTokens": sum(s["visible"] for s in samples),
        "usageSamples": len(known),
        "retriedSamples": sum(s["retried"] for s in samples),
        "estimatedCost": round(sum(s["cost"] for s in samples), 7)
        if estimated
        else None,
    }


def summarize(row, meta, items):
    repo = PRICES[row["model"]][0]
    tokenizer = encoder(repo) if repo else None

    run_id = Path(row["reportUrl"]).parent.name
    folder = ROOT / "results" / run_id
    manifest = load_json(folder / "manifest.json")
    if (
        manifest["model"] != row["model"]
        or manifest["reasoning_effort"] != row["effort"]
        or manifest["dataset_sha256"] != meta["datasetSha256"]
        or manifest["system_hash"] != digest(SYSTEM)
        or manifest["tasks"] != [task.id for task in items]
    ):
        raise ValueError(f"Run mismatch for {run_id}")

    samples = []
    responses = []
    empty = 0
    observed = {
        "samples": 0,
        "totalTokens": 0,
        "thoughtTokens": 0,
        "emptySamples": 0,
        "emptyThoughtTokens": 0,
        "candidateSamples": 0,
        "candidateTokens": 0,
        "estimatedCandidateTokens": 0,
    }
    if tokenizer:
        system = len(tokenizer.encode(SYSTEM, add_special_tokens=False))
    for task in items:
        if tokenizer:
            prompt = system + len(
                tokenizer.encode(task.prompt(), add_special_tokens=False)
            )
        for index in range(1, manifest["samples_per_task"] + 1):
            name = f"{task.id}-{index}.json"
            record = load_json(folder / "records" / name)
            response = cached_response(
                folder / "responses" / name, manifest, task, index
            )
            if (
                not response
                or not response["ok"]
                or record["id"] != task.id
                or record["sample"] != index
                or record["content_sha256"] != digest(response["content"])
                or record["elapsed_ms"] != response["elapsed_ms"]
                or type(record["elapsed_ms"]) is not int
                or record["elapsed_ms"] < 0
            ):
                raise ValueError(f"Sample mismatch for {run_id}/{name}")
            responses.append(response)
            usage = response.get("usage", {})
            counters = metered_tokens(usage)
            if tokenizer:
                visible = len(
                    tokenizer.encode(response["content"], add_special_tokens=False)
                )
            else:
                # Text-only runs with native counters need no proxy vocabulary.
                if not counters or counters["reasoningTokens"] is None:
                    raise ValueError(
                        f"Missing native token breakdown for {run_id}/{name}"
                    )
                prompt = counters["inputTokens"]
                visible = counters["outputTokens"] - counters["reasoningTokens"]
            blank = not response["content"].strip()
            empty += blank
            samples.append(
                {
                    "index": index,
                    "ms": record["elapsed_ms"],
                    "retried": response["attempts"] > 1
                    or bool(response.get("prior_failures")),
                    "blank": blank,
                    "visible": visible,
                    "prompt": prompt,
                    "metered": counters is not None,
                    "usage": usage
                    if "thoughtsTokenCount" in usage and "totalTokenCount" in usage
                    else None,
                }
            )
            if "thoughtsTokenCount" in usage and "totalTokenCount" in usage:
                observed["samples"] += 1
                observed["totalTokens"] += usage["totalTokenCount"]
                observed["thoughtTokens"] += usage["thoughtsTokenCount"]
                if "candidatesTokenCount" in usage:
                    observed["candidateSamples"] += 1
                    observed["candidateTokens"] += usage["candidatesTokenCount"]
                    observed["estimatedCandidateTokens"] += visible
                if blank:
                    observed["emptySamples"] += 1
                    observed["emptyThoughtTokens"] += usage["thoughtsTokenCount"]
    if len(samples) != meta["samplesPerModel"] or empty != row["emptyAnswers"]:
        raise ValueError(f"Coverage mismatch for {run_id}")
    calibration = None
    measured = meter_totals(responses)
    if not measured and row["model"] == "gemini-4-carbon":
        calibration = carbon_estimate(samples, *usd_rates(row["model"])[0][:2])
    return {
        **summary(samples),
        "rounds": [
            summary([s for s in samples if s["index"] == index])
            for index in range(1, manifest["samples_per_task"] + 1)
        ],
        "calibration": calibration,
        "meter": measured,
        "tokenizer": repo,
        "reportedUsage": observed if observed["samples"] else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--prepare",
        action="store_true",
        help="Only download and verify public vocabularies",
    )
    parser.add_argument(
        "--meter-prefix", help="Prefix for separate one-round usage measurements"
    )
    args = parser.parse_args()
    if args.prepare:
        for repo in VOCAB_HASHES:
            vocabulary(repo, download=True)
        return

    path = ROOT / "web/public/v3.json"
    snapshot = load_json(path)
    meta = snapshot["meta"]
    if tree_hash(ROOT / "benchmarks/v3") != meta["datasetSha256"]:
        raise ValueError("Dataset differs from published scores")
    items = tasks(ROOT, {"dataset": "benchmarks/v3/suite.json"})
    if args.meter_prefix and not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9._-]*", args.meter_prefix
    ):
        parser.error("Invalid metering prefix")
    for row in snapshot["models"]:
        row["usage"] = summarize(row, meta, items)
        if (
            args.meter_prefix
            and row["model"].startswith(("glm-", "deepseek-", "gpt-"))
            and not row["usage"]["meter"]
        ):
            row["usage"]["meter"] = read_meter(row, items, meta, args.meter_prefix)
    publish_prices(snapshot)
    write_json(path, snapshot)


if __name__ == "__main__":
    main()
