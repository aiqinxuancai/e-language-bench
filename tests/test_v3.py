"""Regression tests for the V3 public contract, evaluation and scorecards."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import ClassVar
from unittest.mock import Mock, patch

from elang_bench import cli, v3
from elang_bench.api import ApiResponse, GeminiGenerateContentClient
from elang_bench.conformance import archive_validation, checked_features, probes
from elang_bench.contract import ContractError, parse_response
from elang_bench.evaluation import evaluate, execute
from elang_bench.harness import sources, tasks
from elang_bench.runner import load_json, write_json
from elang_bench.sampling import (
    cached_response,
    client_for,
    resolve_route,
    sample,
    streamed,
)
from elang_bench.sandbox import normalize, run_case
from elang_bench.scoring_v3 import grade, summarize
from elang_bench.structure import constraints, parse, unsafe
from elang_bench.taskverify import verify
from elang_bench.toolchain import MAIN, Pipeline, invoke, tree_hash
from elang_bench.workspace import sha256_file
from scripts.export_v3 import checked_run

ROOT = Path(__file__).resolve().parents[1]
CONFIG = load_json(ROOT / "config/bench.v3.example.json")
TASKS = {t.id: t for t in tasks(ROOT, CONFIG)}
SOURCE = "src/解答.txt"


class ContractTests(unittest.TestCase):
    def test_blocks(self):
        src = "\ufeff<<<FILE src/解答.txt>>>\r\n.版本 2\r\n<<<END FILE>>>\n<<<NOTE>>>说明<<<END NOTE>>>"
        self.assertEqual(parse_response(src, [SOURCE]), {SOURCE: ".版本 2\r\n"})

    def test_legacy_json(self):
        body = json.dumps({"files": {SOURCE: "内容"}})
        for wrapped in ["前缀 " + body + " 附注", "```json\n" + body + "\n```"]:
            self.assertEqual(parse_response(wrapped, [SOURCE])[SOURCE], "内容")

    def test_duplicates_and_trailing_text(self):
        block = f"<<<FILE {SOURCE}>>>\n代码\n<<<END FILE>>>"
        for text in (block + "\n" + block, block + "\n附言", '{"files":{},"files":{"src/解答.txt":"X"}}'):
            with self.assertRaises(ContractError):
                parse_response(text, [SOURCE])

    def test_reserved_files_and_paths(self):
        for name in (
            "src/../x.txt",
            "src/a:b.txt",
            "/src/绝对.txt",
            MAIN,
            "src/_评测工具.txt",
            "src/x.txt/../x.txt",
            "src\\a.txt",
        ):
            with self.assertRaises(ContractError):
                parse_response(json.dumps({"files": {name: ""}}), [name])
        self.assertIn(MAIN, parse_response(json.dumps({"files": {MAIN: "code"}}), [MAIN], program=True))

    def test_source_validation(self):
        for source in ("_评测_编号 ＝ 2", "x\0", "\ud800", 123):
            with self.assertRaises(ContractError):
                parse_response(json.dumps({"files": {SOURCE: source}}), [SOURCE])


class StructureTests(unittest.TestCase):
    code: ClassVar = {
        SOURCE: ".子程序 算法，整数型，公开，说明（示意）\n.参数 值，整数型，参考\n返回 （辅助 （值））\n.子程序 辅助\n返回 (算法 (0))"
    }

    def test_graph(self):
        self.assertEqual(parse(self.code)["算法"].calls, {"返回", "辅助"})
        for sub in ("算法", "辅助", "*", "不存在"):
            self.assertFalse(
                constraints(self.code, [{"id": "r", "kind": "no_recursion", "sub": sub}], {})["r"]
            )

    def test_parameter_constraints(self):
        for param in ({"index": 0}, {"param": "值"}):
            rule = dict(id="attr", kind="param_attr", sub="算法", attr="参考", **param)
            self.assertTrue(constraints(self.code, [rule], {})["attr"])

    def test_denials_and_literals(self):
        self.assertIsNone(unsafe(self.code))
        self.assertIsNone(unsafe({SOURCE: ".子程序 甲\n返回 (“写到文件 (”)  ' 运行 ()"}))
        for cmd in (
            "运行（“x”）",
            "写到文件 (1)",
            ".dll命令 外部",
            ".支持库 扩展",
            "未知指令 ()",
            "置入代码 ({})",
        ):
            self.assertTrue(unsafe({SOURCE: cmd}))
        self.assertIsNone(unsafe({SOURCE: "返回 (取空白字节集 (8))"}))

    def test_scope_and_forbid(self):
        rules = [
            dict(kind="unchanged_subs", file=SOURCE, id="scope", **{"except": ["算法"]}),
            {"kind": "forbid_command", "command": "数组排序", "id": "sort"},
        ]
        self.assertEqual(constraints(self.code, rules, self.code), {"scope": True, "sort": True})
        changed = {SOURCE: self.code[SOURCE] + "\n数组排序 (数组)"}
        self.assertEqual(constraints(changed, rules, self.code), {"scope": False, "sort": False})

    def test_body_only(self):
        rule = {"id": "pure", "kind": "body_only", "sub": "甲", "allow": ["返回"]}
        self.assertTrue(constraints({SOURCE: ".子程序 甲\n返回 (1)"}, [rule], {})["pure"])
        self.assertFalse(constraints({SOURCE: ".子程序 甲\n值 ＝ 0\n返回 (值)"}, [rule], {})["pure"])


class ScoreTests(unittest.TestCase):
    def setUp(self):
        self.row = {
            "id": "A",
            "kind": "implementation",
            "title": "题",
            "dimension": "A",
            "difficulty": "L1",
            "contract_ok": True,
            "compile_ok": True,
            "validate_ok": True,
            "roundtrip_ok": True,
            "local": True,
            "constraints": {},
            "reason": "passed",
            "cases": [
                {"group": g, "passed": g != "example"} for g in ("example", "hidden", "edge", "adversarial")
            ],
        }

    def test_weighting_and_gates(self):
        r = self.row
        self.assertEqual(grade(r)["total"], 100)
        self.assertEqual(grade(r | {"compile_ok": False})["total"], 0)
        self.assertEqual(grade(r | {"contract_ok": False})["total"], 0)
        self.assertEqual(grade(r | {"denied": "运行"})["total"], 0)
        self.assertEqual(
            grade(r | {"validate_ok": False, "local": False, "roundtrip_ok": False})["total"], 90
        )
        r["cases"][-1]["passed"] = False
        self.assertAlmostEqual(grade(r)["total"], 60)
        r["constraints"] = {"a": True, "b": False}
        self.assertEqual(grade(r)["constraints"], 10)
        self.assertFalse(grade(r)["passed"])

    def test_empty_is_a_contract_failure(self):
        result = evaluate(None, TASKS["flow-04"], "")
        self.assertEqual(result["reason"], "empty_answer")
        self.assertEqual(result["score"]["total"], 0)

    def test_prediction(self):
        task = TASKS["G-predict1"]
        self.assertTrue(evaluate(None, task, "5\r\r\n3\r\n-1\n\n")["score"]["passed"])
        self.assertAlmostEqual(evaluate(None, task, "5 \n3\n-1")["score"]["total"], 200 / 3)
        self.assertEqual(evaluate(None, task, "5\n3\n-1\n0")["score"]["total"], 75)

    def test_incomplete_duplicate_and_infra(self):
        manifest = {"samples_per_task": 3, "tasks": ["A"]}
        rows = [self.row | {"sample": i, "score": grade(self.row)} for i in (1, 2, 3)]
        rows[2] = rows[2] | {
            "contract_ok": False,
            "score": grade({"contract_ok": False}),
            "reason": "invalid_json",
        }
        card = summarize(rows, manifest)
        self.assertEqual(card["run_status"], "complete")
        self.assertAlmostEqual(card["total_score"], 200 / 3, places=4)
        self.assertAlmostEqual(card["pass_at_1"], 2 / 3, places=4)
        self.assertEqual(card["ability"], 100)
        for missing in (rows[:2], rows + [rows[0]], rows[:2] + [rows[0]], rows[:2] + [{"infra": "missing"}]):
            self.assertIsNone(summarize(missing, manifest)["total_score"])

    def test_normalization(self):
        self.assertEqual(normalize(" 中文 \r\r\nA \r\n\r\n".encode("gbk")), " 中文 \nA ")
        with self.assertRaises(UnicodeDecodeError):
            normalize(b"\x81")

    def test_authority(self):
        task = TASKS["flow-04"]
        pipe = Mock(portable=False, sandbox={})
        stages = {
            s: {"ok": True} for s in ("ide", "ep", "pack", "validate", "unpack", "revalidate", "compare")
        }
        pipe.build.return_value = (Path("."), stages)

        def case(exe, argv, **kwargs):
            stdout = task.cases[argv[0] - 1]["expected"] if exe.name == "ide.exe" else "divergent"
            return {"stdout": stdout, "raw_hex": "", "status": "ok", "elapsed_ms": 2}

        with patch("elang_bench.evaluation.run_case", side_effect=case):
            rec = execute(pipe, task, sources(task.folder / "reference"))
        self.assertTrue(rec["divergence"])
        self.assertEqual(grade(rec | {"kind": "implementation"})["total"], 100)
        stages["ide"] = {"ok": False}
        self.assertEqual(execute(pipe, task, sources(task.folder / "reference"))["reason"], "compile")


class SuiteTests(unittest.TestCase):
    def test_archived_validation_only_allows_equivalent_plugin_update(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            results = root / "results"
            path = results / "conformance-report.json"
            old = {"tool_hashes": {"autolinker": "old", "eide": "same"}}
            new = {"tool_hashes": {"autolinker": "new", "eide": "same"}}
            probe = {"identity": old, "probes_sha256": "probes", "probes": {
                "argv": {"status": "passed", "ide": {"elapsed_ms": 123, "stdout": "ok"}}
            }}
            write_json(path, probe)
            write_json(root / CONFIG["dataset"], {"release": "v3.0-rc"})
            verified = {"identity": old, "tasks": ["flow-04"],
                        "dataset_sha256": tree_hash((root / CONFIG["dataset"]).parent)}
            write_json(results / "verified.json", verified)
            run_id = "archived"
            cfg = CONFIG | {"model": "kimi-k3.2-flash"}
            pipe = Mock(root=root, cfg=cfg, identity=old, sandbox={}, portable=False)
            with patch.object(v3, "tasks", return_value=[TASKS["flow-04"]]):
                v3.prepare(pipe, cfg, run_id, 3)
                archive_validation(results)
                archived = results / "toolchains" / sha256_file(path)
                probe["identity"] = pipe.identity = new
                probe["probes"]["argv"]["ide"]["elapsed_ms"] = 55
                write_json(path, probe)
                write_json(results / "verified.json", verified | {"identity": new})
                with self.assertRaisesRegex(ValueError, "resume identity"):
                    v3.prepare(pipe, cfg, run_id, 3)
                reports = {}
                _, _, manifest = checked_run(pipe, cfg, run_id, probe, reports)
                self.assertEqual(manifest["tool_hashes"], old["tool_hashes"])
                self.assertEqual(list(reports), [archived.name])
                probe["probes"]["argv"]["ide"]["stdout"] = "different"
                with self.assertRaisesRegex(ValueError, "incompatible"):
                    checked_run(pipe, cfg, run_id, probe, {})
                probe["probes"]["argv"]["ide"]["stdout"] = "ok"
                new["tool_hashes"]["eide"] = "changed"
                with self.assertRaisesRegex(ValueError, "incompatible"):
                    checked_run(pipe, cfg, run_id, probe, {})
                new["tool_hashes"]["eide"] = "same"
                write_json(archived / "verified.json", verified | {"identity": new})
                with self.assertRaisesRegex(ValueError, "not verified"):
                    checked_run(pipe, cfg, run_id, probe, {})

    def test_inventory(self):
        self.assertEqual(len(TASKS), 54)
        self.assertEqual(
            Counter(t.meta["dimension"] for t in TASKS.values()),
            dict(zip("ABCDEFGH", [9, 7, 8, 6, 6, 6, 8, 4])),
        )
        features = dict(probes(ROOT / "benchmarks/v3/conformance"))
        self.assertEqual(len(features), 60)
        for t in TASKS.values():
            with self.subTest(task=t.id):
                self.assertLessEqual(set(t.meta["features"]), set(features))
                self.assertEqual(len(list((t.folder / "mutants").iterdir())), 3)
                self.assertEqual(len(list((t.folder / "alternates").iterdir())), 1)
                self.assertTrue(all("expected" in c for c in t.cases))
                self.assertEqual(set(sources(t.folder / "reference")), set(t.meta["allowed_files"]))

    def test_harness(self):
        t = TASKS["flow-04"]
        ws = t.workspace(sources(t.folder / "reference"))
        self.assertIn("src/_评测工具.txt", ws)
        self.assertIn("取命令行", ws[MAIN])
        for i, c in enumerate(t.cases, 1):
            self.assertIn(f"_评测_编号 ＝ {i})", ws[MAIN])
            self.assertNotIn(c["call"], t.prompt())
        with self.assertRaisesRegex(ValueError, "unverified"):
            verify(None, t, set())

    def test_invalid_diagnostics(self):
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, b"{not json}", b"")):
            self.assertTrue(invoke(["ep", "--diagnostics", "json"], ".")["infra"])
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("ep", 2)):
            self.assertFalse(invoke(["ep"], ".")["ok"])

    def test_dataset_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)
            before = tree_hash(p)
            (p / "items").write_bytes(b"1")
            self.assertNotEqual(before, tree_hash(p))

    def test_cli_route(self):
        with patch("elang_bench.toolchain.Pipeline"), patch.object(v3, "run_many", return_value=True) as run:
            self.assertEqual(
                cli.main(
                    [
                        "--config",
                        str(ROOT / "config/bench.v3.example.json"),
                        "run",
                        "--models",
                        str(ROOT / "config/models.v3.json"),
                        "--offline",
                        "--samples",
                        "3",
                        "--run-id",
                        "cal",
                    ]
                ),
                0,
            )
        self.assertEqual(
            [m["model"] for m in run.call_args.args[1]],
            [m["model"] for m in load_json(ROOT / "config/models.v3.json")],
        )
        self.assertEqual(run.call_args.kwargs["count"], 3)
        self.assertTrue(run.call_args.kwargs["offline"])
        self.assertEqual(run.call_args.kwargs["prefix"], "cal-")

    def test_select_one_configured_model(self):
        args = [
            "--config", str(ROOT / "config/bench.v3.example.json"),
            "--model", "minimax-m4", "run", "--models", str(ROOT / "config/models.v3.json"),
            "--samples", "3", "--run-id", "cal", "--offline",
        ]
        with patch("elang_bench.toolchain.Pipeline"), patch.object(v3, "run_many", return_value=True) as run:
            self.assertEqual(cli.main(args), 0)
            model, = run.call_args.args[1]
            self.assertEqual(model["model"], "MiniMax-M4")
            self.assertEqual(model["reasoning_effort"], "max")
            self.assertEqual(model["key_file"], "minimax-key.txt")
            self.assertEqual(run.call_args.kwargs["prefix"], "cal-")
            self.assertTrue(run.call_args.kwargs["offline"])
            args[3] = "nonexistent-model"
            with patch("sys.stderr"):
                self.assertEqual(cli.main(args), 1)
            run.assert_called_once()


class SamplingTests(unittest.TestCase):
    def test_wrong_provider_rejected_before_file_access(self):
        models = load_json(ROOT / "config/models.v3.json")
        with patch.object(Path, "read_text", side_effect=AssertionError):
            for row in models:
                with self.assertRaisesRegex(ValueError, "mismatch"):
                    client_for(ROOT, row | {"base_url": "https://example.invalid"})

    def test_private_route_bound_to_its_own_key_file(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = {"model_brand": "OpenAI", "route": "gpt"}
            binding = {
                "provider": "private",
                "key_file": "test-key.txt",
                "base_url": "https://example.invalid/v1",
            }
            path = root / "config/local/routes.json"
            write_json(path, {"gpt": binding})
            resolved = resolve_route(root, config)
            self.assertEqual(resolved, config | binding)
            dedicated = binding | {"key_file": "gateway-kimi.txt"}
            write_json(path, {"kimi": dedicated, "gpt": binding})
            self.assertEqual(resolve_route(root, {"route": "kimi"})["key_file"], "gateway-kimi.txt")
            with self.assertRaisesRegex(ValueError, "mismatch"):
                client_for(root, resolved | {"base_url": "https://different.invalid"})
            for key in ["ds-key.txt", "../test-key.txt", "GEMINI-key.txt", "gateway-kimi.txt", "../gateway-gpt.txt"]:
                write_json(path, {"gpt": binding | {"key_file": key}})
                with self.assertRaises(ValueError):
                    resolve_route(root, config)

    def test_resume_and_identity(self):
        client = Mock(api_key="dummy-secret")
        client.complete.return_value = ApiResponse(True, 200, "正文", {"model": "alias"}, 42, 1)
        task = TASKS["flow-04"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "response.json"
            self.assertTrue(sample(client, CONFIG, task, 1, path)["ok"])
            self.assertEqual(sample(client, CONFIG, task, 1, path)["observed"], "alias")
            self.assertEqual(client.complete.call_count, 1)
            self.assertNotIn(client.api_key, path.read_text(encoding="utf8"))
            with self.assertRaises(ValueError):
                cached_response(path, CONFIG, task, 2)

    def test_concurrent_resumes_only_issue_one_request(self):
        client = Mock(api_key="dummy-secret")
        client.complete.return_value = ApiResponse(True, 200, "answer", {}, 42, 1)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "response.json"
            with ThreadPoolExecutor(3) as pool:
                futures = [pool.submit(sample, client, CONFIG, TASKS["flow-04"], 1, path) for _ in range(3)]
                self.assertTrue(all(f.result()["ok"] for f in futures))
            self.assertEqual(client.complete.call_count, 1)

    def test_transport_error_redaction(self):
        client = Mock(api_key="dummy-secret")
        client.complete.side_effect = OSError("dummy-secret")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "response.json"
            self.assertFalse(sample(client, CONFIG, TASKS["flow-04"], 1, path)["ok"])
            self.assertNotIn(client.api_key, path.read_text(encoding="utf8"))

    def test_streaming(self):
        client = GeminiGenerateContentClient(
            base_url="https://example.invalid",
            api_key="dummy",
            reasoning_effort="high",
            model="sample",
            retry_count=0,
            timeout_seconds=10,
        )
        parts = [{"text": "skip", "thought": True}, {"text": "answer"}]
        event = {"candidates": [{"content": {"parts": parts}, "finishReason": "STOP"}]}
        stream = io.BytesIO(b"data: " + json.dumps(event).encode() + b"\n")
        stream.status = 200
        client._open = Mock(return_value=stream)
        self.assertEqual(streamed(client, "s", "p").content, "answer")


@unittest.skipUnless(os.name == "nt", "Windows jobs")
class SandboxTests(unittest.TestCase):
    def test_timeout_and_output_limit(self):
        res = run_case(Path(sys.executable), ["-c", "import time; time.sleep(3)"], seconds=0.1)
        self.assertEqual(res["status"], "timeout")
        res = run_case(Path(sys.executable), ["-c", "print('x'*8192)"], output_limit=128)
        self.assertEqual(res["status"], "output_limit")
        self.assertEqual(len(res["stdout"]), 128)


@unittest.skipUnless(os.environ.get("ELANG_BENCH_V3_INTEGRATION") == "1", "requires both V3 toolchains")
class IntegrationTests(unittest.TestCase):
    def test_reference_alternate_and_mutants(self):
        pipe = Pipeline(ROOT, load_json(ROOT / "config/bench.json"))
        features = checked_features(pipe)
        for key in ("flow-04", "G-predict1", "E-score", "F-dpi"):
            with self.subTest(key=key):
                verify(pipe, TASKS[key], features)
