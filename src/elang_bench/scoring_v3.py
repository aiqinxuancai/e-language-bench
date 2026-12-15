"""Pure scoring functions. Infrastructure failures are handled by the runner."""

import math
import statistics

WEIGHTS = {"hidden": 1, "edge": 1.5, "adversarial": 2, "example": 0}


def grade(record):
    result = {"total": 0.0, "functional": 0.0, "constraints": 0.0, "engineering": 0.0, "passed": False}
    if not record["contract_ok"] or record.get("denied"):
        return result
    if record["kind"] == "prediction":
        actual, expected = record["answer"].split("\n"), record["expected"].split("\n")
        hits = sum(x == y for x, y in zip(actual, expected))
        result.update(total=100 * hits / max(len(actual), len(expected)), passed=actual == expected)
        return result
    if not record["compile_ok"]:
        return result
    cases = record["cases"]
    checks = list(record["constraints"].values())
    weight = sum(WEIGHTS[x["group"]] for x in cases)
    rate = sum(WEIGHTS[x["group"]] for x in cases if x["passed"]) / weight
    points = 4 * record["validate_ok"] + 3 * record["roundtrip_ok"] + 3 * record["local"]
    result.update(
        functional=70 * rate,
        constraints=20 * (statistics.mean(checks) if checks else rate),
        engineering=points,
        passed=rate == 1 and all(checks),
    )
    result["total"] = result["functional"] + result["constraints"] + points
    return result


def summarize(records, manifest):
    expected = {(t, i) for t in manifest["tasks"] for i in range(1, manifest["samples_per_task"] + 1)}
    good = [r for r in records if r.get("score") and not r.get("infra")]
    complete = (
        len(good) == len(records) == len(expected) and {(r["id"], r["sample"]) for r in good} == expected
    )

    def avg(data):
        return round(statistics.mean(data), 5) if data else None

    def score(rows):
        return avg([r["score"]["total"] for r in rows])

    by_task = {}
    for task in manifest["tasks"]:
        rows = [r for r in good if r["id"] == task]
        if rows:
            by_task[task] = {
                "title": rows[0]["title"],
                "dimension": rows[0]["dimension"],
                "difficulty": rows[0]["difficulty"],
                "count": len(rows),
                "divergences": sum(bool(r.get("divergence")) for r in rows),
                "score": score(rows),
                "pass_at_1": avg([r["score"]["passed"] for r in rows]),
            }
    code = [r for r in good if r["kind"] != "prediction"]
    p = [statistics.mean(r["score"]["passed"] for r in good if r["id"] == task) for task in by_task]
    return {
        "run_status": "complete" if complete else "incomplete",
        "total_score": score(good) if complete else None,
        "expected_records": len(expected),
        "completed_records": len(good),
        "infrastructure_failures": len(records) - len(good),
        "pass_at_1": avg(p),
        "standard_error": round(statistics.stdev(p) / math.sqrt(len(p)), 6) if len(p) > 1 else None,
        "ability": score([r for r in good if r["contract_ok"]]),
        "compile_rate": avg([bool(r.get("compile_ok")) for r in code]),
        "contract_failure_rate": avg([not r["contract_ok"] for r in good]),
        "divergence_count": sum(bool(r.get("divergence")) for r in good),
        "components": {
            k: avg([r["score"][k] for r in code]) for k in ("functional", "constraints", "engineering")
        },
        "dimensions": {k: score([r for r in good if r["dimension"] == k]) for k in "ABCDEFGH"},
        "difficulty": {k: score([r for r in good if r["difficulty"] == k]) for k in ("L1", "L2", "L3")},
        "reasons": {k: sum(r["reason"] == k for r in good) for k in sorted({r["reason"] for r in good})},
        "observed_models": sorted({r["observed"] for r in good if r.get("observed")}),
        "tasks": by_task,
    }
