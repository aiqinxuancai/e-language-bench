"""Synthetic usage tests. No API calls, vocabularies or archived samples required."""

import unittest

from scripts.export_usage import carbon_estimate, publish_prices, summary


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
