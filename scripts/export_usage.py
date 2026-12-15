"""Add offline cost estimates and measured latencies by sample index to an existing V3 snapshot."""

from __future__ import annotations

import argparse
import hashlib
import math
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
# USD/CNY central parity for PRICE_DATE. Keep native list prices in PRICES.
CNY_PER_USD = 6.7066
FX_SOURCE = "https://www.xinhuanet.com/20261215/e380a3a2cc304adaac46324a90b024f5/c.html"
PRICES = {
    "deepseek-flash": (DS, "CNY", [(1, 4), (2, 8)]),  # off-peak, peak
    "glm-5.3-flash": (GLM, "CNY", [(0.8, 2.8)]),
    "glm-5.4": (GLM, "CNY", [(8, 28)]),
    "gpt-6.3-astra": (GPT, "USD", [(8, 40)]),
    "gpt-6.2-sol": (GPT, "USD", [(2, 10)]),
    "gpt-6.1-terra": (GPT, "USD", [(1, 5)]),
    "gemini-4-carbon": (GEMMA, "USD", [(4, 20)]),
    "gemini-4-neon": (GEMMA, "USD", [(3, 15)]),
    "gemini-4-hydrogen": (GEMMA, "USD", [(1.5, 7.5)]),
}


def usd_rates(model):
    _, currency, native = PRICES[model]
    if currency == "USD":
        return native
    if currency != "CNY":
        raise ValueError(f"Unsupported rate currency: {currency}")
    return [(i / CNY_PER_USD, o / CNY_PER_USD) for i, o in native]


def publish_prices(snapshot):
    """Price the existing token totals in USD without changing usage or scores."""
    snapshot["meta"].update(
        priceDate=PRICE_DATE, cnyPerUsd=CNY_PER_USD, exchangeRateSource=FX_SOURCE
    )
    for row in snapshot["models"]:
        usage = row["usage"]
        inputs = usage["estimatedInputTokens"]
        outputs = usage["estimatedVisibleTokens"]
        usage["currency"] = "USD"
        usage["rates"] = [
            {
                "inputPerMillion": i,
                "outputPerMillion": o,
                "estimatedTextCost": round((inputs * i + outputs * o) / 1_000_000, 10),
            }
            for i, o in usd_rates(row["model"])
        ]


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
    known = [s for s in samples if s["usage"]]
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
    tokenizer = encoder(repo)

    def count(text):
        return len(tokenizer.encode(text, add_special_tokens=False))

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
    system = count(SYSTEM)
    for task in items:
        prompt = system + count(task.prompt())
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
            visible = count(response["content"])
            blank = not response["content"].strip()
            empty += blank
            usage = response.get("usage", {})
            samples.append(
                {
                    "index": index,
                    "ms": record["elapsed_ms"],
                    "retried": response["attempts"] > 1,
                    "blank": blank,
                    "visible": visible,
                    "prompt": prompt,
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
    if row["model"] == "gemini-4-carbon":
        calibration = carbon_estimate(samples, *usd_rates(row["model"])[0])
    return {
        **summary(samples),
        "rounds": [
            summary([s for s in samples if s["index"] == index])
            for index in range(1, manifest["samples_per_task"] + 1)
        ],
        "calibration": calibration,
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
    for row in snapshot["models"]:
        row["usage"] = summarize(row, meta, items)
    publish_prices(snapshot)
    write_json(path, snapshot)


if __name__ == "__main__":
    main()
