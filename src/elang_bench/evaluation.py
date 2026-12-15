from __future__ import annotations

import math

from .contract import ContractError, parse_response
from .sandbox import run_case
from .scoring_v3 import grade
from .structure import constraints, unsafe
from .toolchain import digest


def execute(pipe, task, files, *, trusted=False, repetitions=1):
    rules = task.meta.get("constraints", [])
    record = {
        "contract_ok": True,
        "compile_ok": False,
        "constraints": constraints(files, rules, task.seed),
        "local": True,
        "cases": [],
        "divergence": False,
    }
    if task.meta["kind"] in ("repair", "modify"):
        for rule in rules:
            if rule["kind"] == "unchanged_subs":
                record["local"] &= record["constraints"][rule["id"]]
    allowed = task.meta.get("trusted_commands", [])
    combined = task.seed | files
    dll = combined.pop("src/.DLL声明.txt", "")
    if dll:
        # Only the benchmark-owned, fixed kernel32 declaration is allowed.
        if "src/.DLL声明.txt" in files or dll.splitlines() != [
            ".版本 2",
            "",
            '.DLL命令 缩放取整, 整数型, "kernel32.dll", "MulDiv"',
            "    .参数 被乘数, 整数型",
            "    .参数 乘数, 整数型",
            "    .参数 除数, 整数型",
        ]:
            return dict(record, denied="external_declaration", reason="restricted_command")
        allowed = [*allowed, "缩放取整"]
    bad = unsafe(combined, trusted=trusted, allowed=allowed)
    if bad:
        return dict(record, denied=bad, reason="restricted_command")
    folder, steps = pipe.build(task.workspace(files))
    record["steps"] = steps
    for stage, result in steps.items():
        if result.get("infra") and (pipe.portable or stage != "ep"):
            return dict(record, infra=result["infra"], reason=stage)
    authority = "ep" if pipe.portable else "ide"
    if not steps["pack"]["ok"]:
        return dict(record, reason="pack")
    record["divergence"] = not pipe.portable and steps["ide"]["ok"] != steps["ep"]["ok"]
    if not steps[authority]["ok"]:
        return dict(record, reason="compile")
    record.update(
        compile_ok=True,
        validate_ok=steps["validate"]["ok"],
        roundtrip_ok=all(steps.get(k, {}).get("ok") for k in ("unpack", "revalidate", "compare")),
    )
    times = {"ide": 0.0, "ep": 0.0}
    for i, case in enumerate(task.cases, 1):
        row = {"group": case["group"], "index": i}
        for compiler in ["ep"] if pipe.portable else ["ide", "ep"]:
            if not steps[compiler]["ok"]:
                continue
            limits = dict(pipe.sandbox)
            limit = min(limits.get("seconds", 5), 60 - times[compiler])
            if limit <= 0:
                row[compiler] = {"status": "timeout", "stdout": ""}
                continue
            limits["seconds"] = limit
            runs = []
            for _ in range(repetitions):
                runs.append(
                    run_case(
                        folder / (compiler + ".exe"), case.get("argv", [i]), files=case.get("files"), **limits
                    )
                )
            times[compiler] += runs[0]["elapsed_ms"] / 1000
            row[compiler] = runs[0]
            if any(r["raw_hex"] != runs[0]["raw_hex"] or r["status"] != runs[0]["status"] for r in runs):
                return dict(record, infra="nondeterministic", reason="runtime")
        result = row[authority]
        if "ep" in row and "ide" in row:
            record["divergence"] |= any(row["ide"][k] != row["ep"][k] for k in ("stdout", "status"))
        expected = case.get("expected")
        match = result["stdout"] == expected
        if case.get("tolerance") is not None:
            try:
                match = math.isclose(
                    float(result["stdout"]), float(expected), rel_tol=0, abs_tol=case["tolerance"]
                )
            except (ValueError, TypeError):
                match = False
        row["passed"] = result["status"] == "ok" and match
        record["cases"].append(row)
    reason = next(
        (
            r[authority]["status"] if r[authority]["status"] != "ok" else "wrong_answer"
            for r in record["cases"]
            if not r["passed"] and r["group"] != "example"
        ),
        None,
    )
    record["reason"] = reason or ("passed" if all(record["constraints"].values()) else "constraint")
    return record


def evaluate(pipe, task, content):
    kind = task.meta["kind"]
    try:
        if not content.strip() and kind != "prediction":
            rec = {"contract_ok": False, "reason": "empty_answer"}
        elif kind == "prediction":
            answer = content.replace("\r\r\n", "\n").replace("\r\n", "\n").rstrip("\n")
            expected = task.cases[0]["expected"]
            rec = {
                "contract_ok": True,
                "answer": answer,
                "expected": expected,
                "reason": "passed" if answer == expected else "wrong_answer",
            }
        else:
            files = parse_response(content, task.meta["allowed_files"], program=kind == "program")
            rec = execute(pipe, task, files)
    except ContractError as exc:
        rec = {"contract_ok": False, "reason": exc.code}
    rec.update(
        content_sha256=digest(content),
        kind=kind,
        id=task.id,
        title=task.meta["title"],
        dimension=task.meta["dimension"],
        difficulty=task.meta["difficulty"],
    )
    if not rec.get("infra"):
        rec["score"] = grade(rec)
    return rec
