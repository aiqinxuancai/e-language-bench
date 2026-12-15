"""Windows dual-compiler pipeline, shared by authoring and evaluation."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..runner import load_json, write_json
from ..sandbox import run_case
from ..workspace import decode_output, sha256_file, write_source


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def tree_hash(root: Path) -> str:
    return digest(
        {p.relative_to(root).as_posix(): sha256_file(p) for p in sorted(root.rglob("*")) if p.is_file()}
    )


def invoke(args, folder, timeout=90):
    try:
        p = subprocess.run(
            list(map(str, args)),
            cwd=folder,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            env=dict(os.environ, TEMP=str(folder), TMP=str(folder)),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "infra": type(exc).__name__}
    out = decode_output(p.stdout)
    err = decode_output(p.stderr)
    data = {}
    for line in (out + "\n" + err).splitlines():
        if line.startswith("{"):
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if "ok" in data:
                break
    info = {
        "ok": p.returncode == 0 and data.get("ok", True),
        "exit_code": p.returncode,
        "diagnostics": data.get("diagnostics", []),
    }
    if (
        data.get("status") == "unavailable"
        or p.returncode >= 0xC0000000
        or ("--diagnostics" in args and "ok" not in data)
    ):
        info["infra"] = "tool_unavailable"
        info["ok"] = False
    if not info["ok"]:
        info["detail"] = (out + err)[:1500]
    return info


class Pipeline:
    def __init__(self, root: Path, config: dict):
        self.root = root.resolve()
        self.cfg = config
        self.portable = config.get("authority", "ide") == "e-packager"
        tools = {k: (root / path).resolve() for k, path in config["tools"].items() if path}
        self.ep = tools["e_packager"]
        self.template = tools["template_root"] / "e-console-exe-new-proj.e"
        self.adapter = tools["blackmoon_x86_dir"]
        self.ide_slots = threading.BoundedSemaphore(int(config.get("ide_workers", 2)))
        self.tmp = (root / config.get("temp_root", ".temp") / "v3").resolve()
        self.tmp.mkdir(parents=True, exist_ok=True)
        self.sandbox = config.get("sandbox", {})
        libs = self.adapter / "static_lib/x86"
        self.paths = {
            "e_packager": self.ep,
            "template": self.template,
            "adapter": libs / "krnln_adapter.json",
            "primary": libs / "krnln_static.lib",
            "adapter_metadata": self.adapter / "lib/x86/krnln.fne",
            "fallback": libs / "krnln_fallback.lib",
        }
        if not self.portable:
            self.eide = tools["eide"]
            self.launcher = tools["autolinker_test"]
            base = self.eide.parent
            self.paths.update(
                eide=self.eide,
                autolinker_test=self.launcher,
                autolinker=base / "lib/AutoLinker.fne",
                krnln=base / "lib/krnln.fne",
                krnln_static=base / "static_lib/krnln_static.lib",
                linker=tools["linker"],
            )
        self.identity = self.fingerprint()
        self.cache = self.tmp / digest(self.identity)[:20]
        self.base = self.cache / "template"
        self.locks = [threading.Lock() for _ in range(97)]
        if not (self.base / "info.json").is_file():
            self.cache.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=self.cache) as scratch:
                new = Path(scratch) / "template"
                result = invoke([self.ep, "unpack", self.template, new, "--main-only"], scratch)
                if not result["ok"]:
                    raise RuntimeError(result)
                if not self.base.exists():
                    new.rename(self.base)

    def fingerprint(self):
        missing = [str(p) for p in self.paths.values() if not p.is_file()]
        if missing:
            raise FileNotFoundError("missing dependencies: " + ", ".join(missing))
        version = subprocess.check_output([str(self.ep), "--version"], cwd=self.tmp, timeout=15)
        return {
            "authority": "e-packager" if self.portable else "ide",
            "e_packager_version": decode_output(version).strip().removeprefix("e-packager "),
            "linker": str(self.paths.get("linker", "")),
            "tool_hashes": {k: sha256_file(p) for k, p in self.paths.items()},
        }

    def _ide(self, folder):
        exe = folder / "ide.exe"
        result = folder / "ide.json"
        timeout = self.cfg.get("ide_timeout_seconds", 150)
        with self.ide_slots:
            cmd = invoke(
                [
                    self.launcher,
                    "headless-compile",
                    self.eide,
                    folder / "candidate.e",
                    exe,
                    "--target",
                    "win_console_exe",
                    "--static",
                    "--result",
                    result,
                    "--timeout",
                    timeout,
                ],
                folder,
                timeout + 30,
            )
        try:
            data = load_json(result)
        except (OSError, ValueError):
            return dict(cmd, ok=False, infra="missing_ide_result")
        comp = data.get("compile_result") or {}
        verified = comp.get("artifact_verified") is True and exe.exists() and exe.stat().st_size > 0
        ok = bool(cmd["ok"] and data.get("ok") and verified)
        info = {"ok": ok, "diagnostics": comp.get("diagnostics", []), "artifact_verified": verified}
        if not ok:
            info["detail"] = comp.get("output_window_text", cmd.get("detail", ""))[:1400]
            if data.get("launcher_timed_out") or not (
                comp.get("compile_failure_detected") or info["diagnostics"]
            ):
                info["infra"] = "ide_unavailable"
        return info

    def _compile(self, ws, folder):
        exe = folder / "ep.exe"
        cmd = invoke(
            [
                self.ep,
                "compile",
                ws,
                exe,
                "--arch",
                "x86",
                "--subsystem",
                "console",
                "--blackmoon-x86-dir",
                self.adapter,
                "--diagnostics",
                "json",
            ],
            folder,
            self.cfg.get("compile_timeout_seconds", 120),
        )
        if cmd["ok"] and not (exe.is_file() and exe.stat().st_size):
            cmd.update(ok=False, infra="missing_ep_artifact")
        return cmd

    def _build(self, sources, folder, full):
        ws, packed, unpacked = folder / "ws", folder / "candidate.e", folder / "unpacked"
        shutil.copytree(self.base, ws, ignore=shutil.ignore_patterns("tool", "AGENTS.md"))
        for name, source in sources.items():
            if not name.startswith("src/") or Path(name).parent != Path("src") or not name.endswith(".txt"):
                raise ValueError("invalid source path")
            write_source(ws / name, source)

        def validate(path):
            return invoke([self.ep, "validate", path, "--level", "semantic", "--diagnostics", "json"], folder)

        steps = {}
        if full:
            steps["validate"] = validate(ws)
        steps["pack"] = invoke([self.ep, "pack", ws, packed], folder)
        if not steps["pack"]["ok"]:
            return steps
        if not packed.is_file() or not packed.stat().st_size:
            steps["pack"].update(ok=False, infra="missing_bundle")
            return steps
        with ThreadPoolExecutor(2) as pool:
            ide = None if self.portable else pool.submit(self._ide, folder)
            ep = pool.submit(self._compile, ws, folder)
            if full:
                steps["unpack"] = invoke([self.ep, "unpack", packed, unpacked, "--main-only"], folder)
                if steps["unpack"]["ok"]:
                    steps["revalidate"] = validate(unpacked)
                steps["compare"] = invoke([self.ep, "compare-bundle", packed, ws], folder)
            if ide:
                steps["ide"] = ide.result()
            steps["ep"] = ep.result()
        return steps

    def build(self, sources, full=True, fresh=False):
        key = digest([sources, full])
        dest = self.cache / key
        with self.locks[int(key, 16) % len(self.locks)]:
            saved = dest / "build.json"
            if not fresh and saved.exists():
                entry = load_json(saved)
                if all(
                    (dest / name).is_file() and sha256_file(dest / name) == expected
                    for name, expected in entry["artifacts"].items()
                ):
                    return dest, entry["steps"]
            with tempfile.TemporaryDirectory(dir=self.cache) as scratch:
                folder = Path(scratch)
                steps = self._build(sources, folder, full)
                dest.mkdir(exist_ok=True)
                artifacts = {}
                for name in ("ide", "ep"):
                    if steps.get(name, {}).get("ok"):
                        exe = name + ".exe"
                        shutil.copyfile(folder / exe, dest / exe)
                        artifacts[exe] = sha256_file(dest / exe)
                if not any(s.get("infra") for s in steps.values()):
                    write_json(saved, {"steps": steps, "artifacts": artifacts})
                return dest, steps

    def preflight(self):
        source = {MAIN: header() + "标准输出 (1, “ok”)\n返回 (0)\n"}
        folder, steps = self.build(source, fresh=True)
        for k, step in steps.items():
            if not step["ok"]:
                raise RuntimeError(f"preflight {k}: {step}")
        for compiler in ["ep"] if self.portable else ["ide", "ep"]:
            r = run_case(folder / (compiler + ".exe"), **self.sandbox)
            if r["status"] != "ok" or r["stdout"] != "ok":
                raise RuntimeError(f"runtime_unavailable {compiler}: {r}")
        return True


MAIN = "src/程序集1.txt"


def header():
    return ".版本 2\n\n.程序集 程序集1\n\n.子程序 _启动子程序, 整数型\n"
