"""Local authoring gate. Never calls a model or modifies reviewed outputs by default."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from .conformance import checked_features
from .evaluation import evaluate, execute
from .harness import sources, tasks
from .runner import write_json
from .scoring_v3 import grade
from .toolchain import tree_hash


def verify(pipe, task, features, generate=False):
    missing = set(task.meta["features"]) - features
    if missing:
        raise ValueError(f"unverified features {sorted(missing)}")
    folder = task.folder
    ref = sources(folder / "reference")
    pred = task.meta["kind"] == "prediction"
    if set(ref) != set(task.meta["allowed_files"]):
        raise ValueError("invalid reference file set")
    result = execute(pipe, task, ref, trusted=True, repetitions=3)
    if (
        not result.get("compile_ok")
        or not result.get("validate_ok")
        or not result.get("roundtrip_ok")
        or result.get("divergence")
        or result.get("infra")
    ):
        write_json(pipe.root / "results/verify" / (task.id + ".json"), result)
        raise ValueError(f"{result.get('reason')} {result.get('denied', '')} see results/verify")
    if generate:
        for case, actual in zip(task.cases, result["cases"], strict=True):
            if actual["ide"]["status"] != "ok":
                raise ValueError("reference failed")
            case["expected"] = actual["ide"]["stdout"]
            actual["passed"] = True
        write_json(folder / "tests.json", task.cases)
    if not all(r["passed"] for r in result["cases"]) or not all(result["constraints"].values()):
        raise ValueError("reference answer or constraint failed")
    if pred:
        answer = task.cases[0]["expected"]
        if generate:
            for i, candidate in enumerate([answer, answer + "\n0", answer.split("\n")[0], "0\n" + answer]):
                path = folder / ("alternates" if i == 0 else "mutants") / str(i or 1) / "stdout.txt"
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_text(candidate, encoding="utf8")
        for category, want, count in (("alternates", True, 1), ("mutants", False, 3)):
            candidates = list((folder / category).glob("*/stdout.txt"))
            if len(candidates) < count or any(
                evaluate(pipe, task, p.read_text(encoding="utf8"))["score"]["passed"] != want
                for p in candidates
            ):
                raise ValueError(category)
        return
    prompt = task.prompt()
    for case in task.cases:
        if case["group"] != "example":
            for field in ("call", "expected"):
                if len(case.get(field, "")) > 6 and case[field] in prompt:
                    raise ValueError(f"leaked {field}")
    for category, minimum in (("alternates", 1), ("mutants", 3)):
        variants = sorted(p for p in (folder / category).iterdir() if p.is_dir())
        if len(variants) < minimum:
            raise ValueError(category)
        for variant in variants:
            files = sources(variant)
            if set(files) != set(ref) or ref == files:
                raise ValueError("duplicate or incomplete variant")
            rec = execute(pipe, task, files, trusted=True)
            rec["kind"] = task.meta["kind"]
            if rec.get("infra"):
                raise RuntimeError(f"{category}/{variant.name} infrastructure failure")
            if category == "alternates":
                valid = grade(rec)["total"] == 100 and not rec["divergence"]
            else:
                valid = rec["compile_ok"] and not grade(rec)["passed"]
            if not valid:
                write_json(pipe.root / "results/verify" / (task.id + ".json"), rec)
                raise ValueError(f"{category}/{variant.name} {rec['reason']} {rec.get('denied', '')}")


def verify_suite(pipe, only=None, generate=False):
    if pipe.portable:
        raise ValueError("verification requires both compilers")
    features = checked_features(pipe)
    selected = [t for t in tasks(pipe.root, pipe.cfg) if not only or only == t.id]
    if not selected:
        raise ValueError("no matching task")

    def check(task):
        try:
            verify(pipe, task, features, generate)
        except (ValueError, RuntimeError, OSError, KeyError, TypeError) as exc:
            print("FAIL", task.id, type(exc).__name__, str(exc)[:260], flush=True)
            return False
        print("PASS", task.id, flush=True)
        return True

    with ThreadPoolExecutor(pipe.cfg.get("parallel_cases", 4)) as pool:
        passed = list(pool.map(check, selected))
    if all(passed) and not only:
        write_json(
            pipe.root / "results/verified.json",
            {
                "identity": pipe.identity,
                "dataset_sha256": tree_hash((pipe.root / pipe.cfg["dataset"]).parent),
                "tasks": [t.id for t in selected],
            },
        )
    return all(passed)
