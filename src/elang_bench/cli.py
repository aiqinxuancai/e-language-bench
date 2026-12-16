from __future__ import annotations

import argparse
import datetime
import json
import sys
from pathlib import Path

from .report import write_report
from .runner import BenchmarkRunner, load_json, write_json
from .scoring import SCORING_VERSION, rescore_record
from .workspace import WorkspaceEvaluator, sha256_file


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def load_config(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def apply_overrides(config: dict, args: argparse.Namespace) -> dict:
    """Apply optional command-line values without persisting credentials or config."""
    values = {
        "model": args.model,
        "base_url": args.base_url,
        "protocol": args.protocol,
        "reasoning_effort": args.reasoning_effort,
    }
    return {**config, **{key: value for key, value in values.items() if value is not None}}


def command_check(config: dict) -> int:
    if config.get("benchmark_version") != "v2-compile":
        print("V1 is retired; use benchmark_version v2-compile and benchmarks/v2/tasks.json")
        return 1
    evaluator = WorkspaceEvaluator(config)
    try:
        missing = evaluator.check_environment()
    except ValueError as exc:
        print(str(exc))
        return 1
    if missing:
        for path in missing:
            print(f"missing: {path}")
        return 1
    print("environment: ok")
    for name in ("e_packager",):
        path = getattr(evaluator, name)
        print(f"{name}: {path} sha256={sha256_file(path)}")
    return 0


def command_report(root: Path, run_id: str, *, rescore: bool = False) -> int:
    run_root = root / "results" / run_id
    manifest_path = run_root / "manifest.json"
    manifest = load_json(manifest_path)
    if manifest.get("benchmark_version") == "v3-deep":
        from .v3 import report

        print(json.dumps(report(run_root, rescore), ensure_ascii=False, indent=2))
        return 0
    record_paths = sorted((run_root / "records").glob("*.json"))
    records = [load_json(path) for path in record_paths]
    if rescore:
        records = [rescore_record(record) for record in records]
        for path, record in zip(record_paths, records, strict=True):
            write_json(path, record)
        manifest["scoring_version"] = SCORING_VERSION
        write_json(manifest_path, manifest)
    scorecard = write_report(run_root, manifest, records)
    print(json.dumps(scorecard, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    root = project_root()
    parser = argparse.ArgumentParser(description="易语言大模型编译基准")
    parser.add_argument("--config", type=Path, default=root / "config" / "bench.json")
    parser.add_argument("--model", help="指定模型名。与 --models 同用时只运行列表中的匹配项")
    parser.add_argument("--base-url", help="覆盖配置中的 API 地址")
    parser.add_argument("--protocol", help="覆盖配置中的传输协议")
    parser.add_argument("--reasoning-effort", help="覆盖配置中的思考等级")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("check", help="检查本地工具链")
    subparsers.add_parser("conformance", help="实测双工具链一致性")
    verify_parser = subparsers.add_parser("task-verify", help="验证参考解、等价解和变异体")
    verify_parser.add_argument("--task")
    verify_parser.add_argument("--generate-expected", action="store_true")
    run_parser = subparsers.add_parser("run", help="执行基准")
    run_parser.add_argument("--run-id")
    run_parser.add_argument("--tracks", choices=("raw",), default="raw")
    run_parser.add_argument("--workers", type=int)
    run_parser.add_argument("--samples", type=int)
    run_parser.add_argument("--models", type=Path, help="批量评测的模型配置")
    run_parser.add_argument("--offline", action="store_true", help="仅使用已保存的响应")
    report_parser = subparsers.add_parser("report", help="重新生成报告")
    report_parser.add_argument("run_id")
    report_parser.add_argument("--rescore", action="store_true", help="按当前评分规则重算记录")
    args = parser.parse_args(argv)
    if args.command == "report":
        return command_report(root, args.run_id, rescore=args.rescore)
    if not args.config.is_file():
        parser.error(
            f"configuration not found: {args.config}. "
            "Copy config/bench.example.json to config/bench.json first."
        )
    config = apply_overrides(load_config(args.config), args)
    if config.get("benchmark_version") == "v3-deep":
        from . import v3
        from .conformance import conformance
        from .taskverify import verify_suite
        from .toolchain import Pipeline

        try:
            pipe = Pipeline(root, config)
            if args.command == "check":
                v3.check(pipe)
            elif args.command == "conformance":
                conformance(pipe)
            elif args.command == "task-verify":
                return 0 if verify_suite(pipe, args.task, args.generate_expected) else 1
            else:
                configs = [config]
                if args.models:
                    entries = load_config(args.models)
                    if args.model is not None:
                        entries = [m for m in entries if m["model"].casefold() == args.model.casefold()]
                        if len(entries) != 1:
                            raise ValueError("--model must match exactly one entry in --models")
                    configs = [config | m for m in entries]
                count = args.samples if args.samples is not None else config.get("samples_per_task", 1)
                prefix = args.run_id or datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
                workers = args.workers if args.workers is not None else config.get("parallel_workers", 1)
                if workers < 1 or count < 1:
                    parser.error("workers and samples must be positive")
                ok = v3.run_many(
                    pipe,
                    configs,
                    count=count,
                    prefix=prefix + "-",
                    run_id=None if args.models else args.run_id,
                    workers=workers,
                    offline=args.offline,
                )
                return 0 if ok else 1
        except (ValueError, OSError, RuntimeError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
        return 0
    if args.command in ("task-verify", "conformance") or (
        args.command == "run" and (args.samples is not None or args.models or args.offline)
    ):
        parser.error("these options require benchmark_version v3-deep")
    if args.command == "check":
        return command_check(config)
    if args.command == "run":
        tracks = tuple(item.strip() for item in args.tracks.split(",") if item.strip())
        runner = BenchmarkRunner(root, config)
        workers = args.workers if args.workers is not None else int(config.get("parallel_workers", 1))
        runner.run(run_id=args.run_id, tracks=tracks, workers=workers)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
