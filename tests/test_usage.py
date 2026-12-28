"""Synthetic usage tests. No API calls, vocabularies or archived samples required."""

import io
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from elang_bench.api import ApiResponse
from elang_bench.sampling import SYSTEM, streamed, usage_counts
from elang_bench.sampling import sample as request_sample
from elang_bench.toolchain import digest
from scripts.export_usage import (
    carbon_estimate,
    meter_totals,
    metered_tokens,
    publish_prices,
    summarize,
    summary,
)


def sample(ms, usage=None, *, retried=False, blank=False):
    return {
        "ms": ms,
        "usage": usage,
        "prompt": 100,
        "visible": 0 if blank else 50,
        "blank": blank,
        "retried": retried,
    }


class CostTest(unittest.TestCase):
    def test_kimi_keeps_partial_cache_hits_and_bills_reasoning_once(self):
        def measured(details):
            usage = usage_counts(
                {
                    "usage": {
                        "prompt_tokens": 300,
                        "completion_tokens": 700,
                        "total_tokens": 1000,
                        "prompt_tokens_details": details,
                        "completion_tokens_details": {"reasoning_tokens": 600},
                    }
                }
            )
            return {"usage": usage, "elapsed_ms": 1000}

        responses = [
            measured({}),
            measured({"cached_tokens": 0, "cache_write_tokens": 256}),
            measured({"cached_tokens": 200}),
        ]
        meter = meter_totals(responses)
        self.assertEqual(meter["cacheSamples"], 2)
        self.assertEqual(meter["cachedTokens"], 200)
        self.assertEqual(meter["cacheWriteTokens"], 256)
        self.assertEqual(meter["cacheWriteSamples"], 1)
        usage = {
            "meter": meter,
            "samples": 3,
            "estimatedInputTokens": 900,
            "estimatedVisibleTokens": 300,
        }
        publish_prices(
            {"meta": {}, "models": [{"model": "kimi-k3.2-flash", "usage": usage}]}
        )
        self.assertEqual(meter["source"], "scored")
        self.assertEqual(usage["priceDate"], "2026-12-28")
        self.assertAlmostEqual(
            usage["estimatedCost"], (700 * 0.30 + 200 * 0.006 + 2100 * 1.20) / 1e6
        )
        with self.assertRaises(ValueError):
            meter_totals([measured({"cached_tokens": 257, "cache_write_tokens": 44})])

    def test_minimax_bills_all_three_rounds_from_native_counters(self):
        task = Mock(id="test")
        model = "MiniMax-M4"
        fields = {
            "model": model,
            "reasoning_effort": "max",
            "protocol": "openai_chat",
            "base_url": "https://example.invalid",
        }
        manifest = dict(
            **fields,
            dataset_sha256="sha",
            tasks=[task.id],
            samples_per_task=3,
            system_hash=digest(SYSTEM),
        )
        row = {
            "model": model,
            "effort": "max",
            "reportUrl": "reports/test/report.md",
            "emptyAnswers": 0,
        }
        meta = {"datasetSha256": "sha", "samplesPerModel": 3}
        raw = {
            "model": model,
            "choices": [
                {"finish_reason": "stop", "message": {"reasoning_content": "private"}}
            ],
            "usage": {
                "prompt_tokens": 400,
                "completion_tokens": 1024,
                "total_tokens": 1424,
                "prompt_tokens_details": {"cached_tokens": 128},
                "completion_tokens_details": {"reasoning_tokens": 900},
            },
        }
        task.prompt.return_value = "test"
        client = Mock(api_key="dummy-secret")
        client.complete.return_value = ApiResponse(True, 200, "ok", raw, 1000, 1)
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("scripts.export_usage.ROOT", Path(directory)),
        ):
            folder = Path(directory) / "results/test"
            (folder / "records").mkdir(parents=True)
            (folder / "manifest.json").write_text(json.dumps(manifest))
            for index in (1, 2, 3):
                filename = f"test-{index}.json"
                if index == 3:
                    client.complete.side_effect = [
                        TimeoutError(),
                        client.complete.return_value,
                    ]
                    failed = request_sample(
                        client, fields, task, index, folder / "responses" / filename
                    )
                    self.assertFalse(failed["ok"])
                response = request_sample(
                    client, fields, task, index, folder / "responses" / filename
                )
                self.assertEqual(response["finish_reason"], "stop")
                self.assertNotIn("private", json.dumps(response))
                record = {
                    "id": task.id,
                    "sample": index,
                    "content_sha256": digest("ok"),
                    "elapsed_ms": 1000,
                }
                (folder / "records" / filename).write_text(json.dumps(record))
            usage = row["usage"] = summarize(row, meta, [task])
            publish_prices({"meta": meta, "models": [row]})
        self.assertIsNone(usage["tokenizer"])
        self.assertEqual(usage["meter"]["source"], "scored")
        self.assertEqual(usage["usageSamples"], 3)
        self.assertEqual(usage["priceDate"], "2026-12-16")
        self.assertEqual(usage["retriedSamples"], 1)
        self.assertEqual(usage["rounds"][2]["retriedSamples"], 1)
        self.assertEqual(usage["estimatedVisibleTokens"], 3 * 124)
        self.assertAlmostEqual(
            usage["estimatedCost"], 3 * (272 * 5 + 128 * 0.3 + 1024 * 20) / 6.7066e6
        )

    def test_usd_prices_are_idempotent_and_preserve_unknown_costs(self):
        def model(name):
            return {
                "model": name,
                "usage": {
                    "estimatedInputTokens": 40035,
                    "estimatedVisibleTokens": 25754,
                    "estimatedCost": None,
                },
            }

        snapshot = {
            "meta": {},
            "models": [
                model(name)
                for name in (
                    "deepseek-flash",
                    "glm-5.4",
                    "glm-5.3-flash",
                    "gpt-6.3-astra",
                )
            ],
        }
        for _ in range(2):
            publish_prices(snapshot)
            for item in snapshot["models"]:
                self.assertEqual(item["usage"]["currency"], "USD")
                self.assertIsNone(item["usage"]["estimatedCost"])
            ds, glm, flash, gpt = [m["usage"]["rates"] for m in snapshot["models"]]
            self.assertEqual(len(ds), 2)
            self.assertAlmostEqual(ds[0]["estimatedTextCost"], 0.143051 / 6.7066)
            self.assertAlmostEqual(ds[1]["estimatedTextCost"], 0.286102 / 6.7066)
            self.assertAlmostEqual(glm[0]["outputPerMillion"], 28 / 6.7066)
            self.assertAlmostEqual(flash[0]["inputPerMillion"], 0.8 / 6.7066)
            self.assertEqual(gpt[0]["inputPerMillion"], 8)
            self.assertEqual(gpt[0]["outputPerMillion"], 40)

    def test_meter_scales_only_the_sampled_round(self):
        raw = {
            "usage": {
                "input_tokens": 1000,
                "output_tokens": 600,
                "total_tokens": 1600,
                "input_tokens_details": {"cached_tokens": 400},
                "output_tokens_details": {"reasoning_tokens": 500},
                "private": "do not save",
            }
        }
        usage = usage_counts(raw)
        self.assertNotIn("private", usage)
        meter = meter_totals([{"usage": usage, "elapsed_ms": 120}] * 54)
        self.assertEqual(meter["reasoningTokens"], 54 * 500)
        data = {
            "meter": meter,
            "estimatedInputTokens": 20,
            "estimatedVisibleTokens": 10,
            "samples": 162,
        }
        publish_prices(
            {"meta": {}, "models": [{"model": "gpt-6.3-astra", "usage": data}]}
        )
        self.assertAlmostEqual(
            data["estimatedCost"], 162 * (600 * 8 + 400 * 0.4 + 600 * 40) / 1e6
        )

    def test_scored_usage_needs_no_extrapolation(self):
        meter = meter_totals(
            [{"usage": {"input_tokens": 100, "output_tokens": 200}, "elapsed_ms": 40}]
            * 162
        )
        self.assertIsNone(meter["cachedTokens"])
        self.assertIsNone(meter["reasoningTokens"])
        usage = {
            "meter": meter,
            "samples": 162,
            "estimatedInputTokens": 0,
            "estimatedVisibleTokens": 0,
        }
        publish_prices(
            {"meta": {}, "models": [{"model": "deepseek-flash", "usage": usage}]}
        )
        self.assertEqual(summary([sample(40) | {"metered": True}])["usageSamples"], 1)
        self.assertEqual(meter["source"], "scored")
        self.assertEqual(meter["ratePeriod"], "peak")
        self.assertEqual(meter["costUsd"], usage["estimatedCost"])
        self.assertAlmostEqual(
            usage["estimatedCost"], 162 * (100 * 2 + 200 * 8) / 6.7066e6
        )

    def test_usage_semantics(self):
        counts = usage_counts(
            {
                "usage": {
                    "prompt_tokens": 123,
                    "completion_tokens": 55,
                    "completion_tokens_details": {"reasoning_tokens": 43},
                    "prompt_cache_hit_tokens": 12,
                    "prompt_cache_miss_tokens": 111,
                }
            }
        )
        self.assertEqual(
            metered_tokens(counts),
            {
                "inputTokens": 123,
                "outputTokens": 55,
                "cachedTokens": 12,
                "reasoningTokens": 43,
            },
        )
        with self.assertRaises(ValueError):
            metered_tokens(counts | {"total_tokens": 179})
        with self.assertRaises(ValueError):
            metered_tokens(counts | {"cached_tokens": 124})
        with self.assertRaises(ValueError):
            metered_tokens(counts | {"cache_miss_tokens": 112})
        self.assertEqual(usage_counts({"usageMetadata": "invalid", "usage": []}), {})
        meta = usage_counts(
            {
                "usageMetadata": {
                    "promptTokenCount": 120,
                    "cachedContentTokenCount": 60,
                    "totalTokenCount": 500,
                    "thoughtsTokenCount": 380,
                    "thoughts": "private",
                }
            }
        )
        self.assertNotIn("thoughts", meta)
        self.assertEqual(metered_tokens(meta)["outputTokens"], 380)
        self.assertIsNone(metered_tokens({}))
        self.assertIsNone(meter_totals([{"usage": counts}, {"usage": {}}]))
        self.assertEqual(
            usage_counts({"usage": {"input_tokens": False, "cached_tokens": -1}}), {}
        )

    def test_metering_preserves_failed_request_and_reuses_success(self):
        client = Mock(api_key="dummy-secret")
        client.complete.side_effect = [
            ApiResponse(False, 503, "", {"usage": {"input_tokens": 10}}, 480, 2),
            ApiResponse(True, 200, "ok", {"usage": {"output_tokens": 20}}, 80, 1),
        ]
        task = Mock()
        task.prompt.return_value = "test"
        cfg = {
            "model": "test",
            "protocol": "openai_chat",
            "reasoning_effort": "high",
            "base_url": "https://example.invalid",
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "response.json"
            self.assertFalse(request_sample(client, cfg, task, 1, path)["ok"])
            saved = request_sample(client, cfg, task, 1, path)
            self.assertEqual(request_sample(client, cfg, task, 1, path), saved)
            self.assertEqual(client.complete.call_count, 2)
            self.assertEqual(
                datetime.fromisoformat(saved["started_at"]).utcoffset(), timedelta(0)
            )
            self.assertEqual(saved["elapsed_ms"], 80)
            self.assertEqual(saved["usage"], {"output_tokens": 20})
            (prior,) = saved["prior_failures"]
            self.assertEqual(prior["status"], 503)
            self.assertEqual(prior["attempts"], 2)
            self.assertEqual(prior["elapsed_ms"], 480)
            self.assertEqual(prior["usage"], {"input_tokens": 10})

    def test_stream_usage_after_finish(self):
        events = [
            {"choices": [{"delta": {"content": "done"}, "finish_reason": "stop"}]},
            {
                "choices": [],
                "usage": {
                    "prompt_tokens": 26,
                    "completion_tokens": 37,
                    "prompt_tokens_details": {"cached_tokens": 0},
                },
            },
        ]
        stream = io.BytesIO(
            b"".join(b"data: " + json.dumps(e).encode() + b"\n" for e in events)
            + b"data: [DONE]\n"
        )
        stream.status = 200
        client = Mock(
            model="test",
            endpoint="https://example.invalid",
            api_key="example",
            reasoning_effort="high",
            retry_count=0,
            total_timeout_seconds=60,
        )
        client._open.return_value = stream
        result = streamed(client, "sys", "task")
        self.assertEqual(result.content, "done")
        self.assertEqual(
            usage_counts(result.raw),
            {"input_tokens": 26, "output_tokens": 37, "cached_tokens": 0},
        )

    def test_missing_usage_is_unknown(self):
        rows = [sample(1000), sample(2000)]
        self.assertIsNone(carbon_estimate(rows, 4, 20))
        self.assertIsNone(summary(rows)["estimatedCost"])

    def test_estimation_and_retry_handling(self):
        rows = [
            sample(
                1000,
                {
                    "totalTokenCount": 250,
                    "thoughtsTokenCount": 60,
                    "candidatesTokenCount": 40,
                },
            ),
            sample(
                2000, {"totalTokenCount": 300, "thoughtsTokenCount": 200}, blank=True
            ),
            sample(4000),
            sample(200000, retried=True),
            sample(200000),
            sample(10),
        ]
        result = carbon_estimate(rows, 4, 20)
        self.assertEqual(result["medianTokensPerSecond"], 100)
        self.assertEqual(result["leaveOneOutMaeTokens"], 0)
        # Reported token counts override local estimates. A retried sample uses
        # nonempty outputs only. Missing outputs are clamped to the visible count and cap.
        for row, prompt, out in zip(
            rows, [150] + [100] * 5, [100, 200, 400, 100, 16384, 50]
        ):
            self.assertAlmostEqual(row["cost"], (prompt * 4 + out * 20) / 1e6)
        total = summary(rows)
        self.assertEqual(total["usageSamples"], 2)
        self.assertEqual(total["retriedSamples"], 1)
        self.assertAlmostEqual(
            total["estimatedCost"],
            summary(rows[:3])["estimatedCost"] + summary(rows[3:])["estimatedCost"],
        )
