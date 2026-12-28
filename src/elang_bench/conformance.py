from __future__ import annotations

import shutil
from concurrent.futures import ThreadPoolExecutor

from .runner import load_json, write_json
from .sandbox import run_case
from .toolchain import MAIN, Pipeline, header, tree_hash
from .workspace import sha256_file


def archive_validation(results):
    """Retain the matched probe and suite reports for runs already scored."""
    report = results / "conformance-report.json"
    verified = results / "verified.json"
    if not report.exists() or not verified.exists():
        return
    if load_json(report)["identity"] != load_json(verified)["identity"]:
        return
    folder = results / "toolchains" / sha256_file(report)
    folder.mkdir(parents=True, exist_ok=True)
    for source in (report, verified):
        target = folder / source.name
        if not target.exists():
            shutil.copyfile(source, target)


def probes(directory):
    fixtures = load_json(directory / "fixtures.json")
    for group, items in load_json(directory / "probes.json").items():
        for key, expression in items.items():
            files = {}
            start, end = header(), ""
            if key == "split":
                start += '.局部变量 分段, 文本型, , "0"\n分段 ＝ 分割文本 (“a,,c,”, “,”, )\n'
            if group in ("data", "flow"):
                start += fixtures[group] + "\n"
                end = fixtures.get(group + "_end", "")
                if group == "data" and key not in ("resize", "multidim"):
                    start = start.partition("重定义数组")[0]
            if key == "argv":
                start += fixtures[key] + "\n"
            if group == "scope":
                if key == "cross_assembly":
                    files["src/辅助.txt"] = fixtures[key]
                elif key == "class":
                    files["src/方块.txt"] = fixtures[key]
                    start += ".局部变量 对象, 方块\n"
                elif key == "struct":
                    files["src/.数据类型.txt"] = fixtures[key]
                    start += ".局部变量 记录, 项目记录\n记录.键值 ＝ 19\n"
                else:
                    end = fixtures[key]
                    if key == "assembly_var":
                        start = start.replace(".程序集 程序集1", ".程序集 程序集1\n.程序集变量 总数, 整数型")
            stream = 2 if key == "stderr" else 1
            code = 3 if key == "exit_mapping" else 0
            files[MAIN] = start + f"标准输出 ({stream}, 到文本 ({expression}))\n返回 ({code})\n\n{end}\n"
            yield key, files


def conformance(pipe: Pipeline):
    if pipe.portable:
        raise ValueError("conformance requires both compilers")
    directory = pipe.root / "benchmarks/v3/conformance"
    pipe.preflight()

    def measure(item):
        key, files = item
        path, steps = pipe.build(files, full=False)
        if any(s.get("infra") for s in steps.values()):
            path, steps = pipe.build(files, full=False, fresh=True)
        if any(s.get("infra") for s in steps.values()):
            raise RuntimeError((key, steps))
        if not all(s["ok"] for s in steps.values()):
            print(key, "compile_failed", path.name, flush=True)
            return key, {"status": "compile_failed", "failed": [k for k, s in steps.items() if not s["ok"]]}
        runs = [
            run_case(
                path / (compiler + ".exe"),
                ["1", "参数二"],
                stdin=b"abc\r\n" if key == "pipe" else b"",
                **pipe.sandbox,
            )
            for compiler in ("ide", "ep")
        ]
        field = {"exit_mapping": "exit_code", "stderr": "stderr"}.get(key, "stdout")
        same = (
            all(r["status"] == "ok" for r in runs)
            and runs[0][field] == runs[1][field]
            and runs[0][field] != ""
        )
        status = "passed" if same else "divergence"
        print(key, status, *(repr(r[field]) for r in runs), flush=True)
        return key, {"status": status, "ide": runs[0], "ep": runs[1]}

    with ThreadPoolExecutor(pipe.cfg.get("parallel_cases", 3)) as pool:
        results = dict(pool.map(measure, probes(directory)))
    if pipe.identity != pipe.fingerprint():
        raise RuntimeError("toolchain changed")
    report = {"identity": pipe.identity, "probes_sha256": tree_hash(directory), "probes": results}
    archive_validation(pipe.root / "results")
    write_json(pipe.root / "results/conformance-report.json", report)
    print(sum(x["status"] == "passed" for x in results.values()), "/", len(results))
    return report


def checked_features(pipe):
    directory = pipe.root / "benchmarks/v3/conformance"
    report = load_json(pipe.root / "results/conformance-report.json")
    if report["probes_sha256"] != tree_hash(directory):
        raise ValueError("probes changed, rerun conformance")
    identity = report["identity"]
    if pipe.portable:
        if any(identity["tool_hashes"].get(k) != v for k, v in pipe.identity["tool_hashes"].items()):
            raise ValueError("portable toolchain mismatch")
    elif identity != pipe.identity:
        raise ValueError("toolchain changed, rerun conformance")
    if {k for k, _ in probes(directory)} != set(report["probes"]):
        raise ValueError("incomplete conformance report")
    return {key for key, data in report["probes"].items() if data["status"] == "passed"}
