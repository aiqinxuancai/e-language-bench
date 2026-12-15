from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .runner import load_json
from .toolchain import MAIN, header


def sources(base):
    return {
        file.relative_to(base).as_posix(): file.read_text(encoding="utf-8-sig")
        for file in sorted((base / "src").glob("*.txt"))
    }


@dataclass
class Task:
    folder: Path
    meta: dict
    cases: list
    seed: dict

    @property
    def id(self):
        return self.folder.name

    @classmethod
    def load(cls, folder):
        meta = load_json(folder / "task.json")
        cases = load_json(folder / "tests.json")
        if folder.name != meta["id"] or not cases or not any(x["group"] != "example" for x in cases):
            raise ValueError(f"invalid task {folder}")
        if meta["kind"] != "prediction" and not set(meta["allowed_files"]):
            raise ValueError(folder)
        return cls(folder, meta, cases, sources(folder / "seed"))

    def prompt(self):
        chunks = [(self.folder / "prompt.md").read_text(encoding="utf8").strip()]
        if self.meta["kind"] == "prediction":
            return "\n\n".join(
                chunks + ["只返回程序的标准输出原文，保留每行空格，不加解释、标题或代码围栏。"]
            )
        for filename, code in self.seed.items():
            chunks.append(f"已有文件 {filename}\n{code}")
        allowed = self.meta["allowed_files"]
        chunks.append("仅交付以下文件，每个文件均须给出完整源码，禁止使用 _评测_ 前缀。")
        chunks.extend(f"<<<FILE {path}>>>\n完整源码\n<<<END FILE>>>" for path in allowed)
        return "\n\n".join(chunks)

    def workspace(self, files):
        if self.meta["kind"] in ("program", "prediction"):
            return self.seed | files
        intro = header() + '.局部变量 _评测_参数, 文本型, , "0"\n.局部变量 _评测_编号, 整数型\n'
        intro += self.meta.get("locals", "") + "\n"
        intro += "取命令行 (_评测_参数)\n_评测_编号 ＝ 到整数 (_评测_参数 [1])\n"
        for i, case in enumerate(self.cases, 1):
            intro += f".如果真 (_评测_编号 ＝ {i})\n"
            for line in case["call"].splitlines():
                intro += "    " + line + "\n"
            intro += "    返回 (0)\n.如果真结束\n"
        helper = self.folder.parents[1] / "harness/_评测工具.txt"
        return (
            self.seed
            | files
            | {MAIN: intro + "返回 (0)\n", "src/_评测工具.txt": helper.read_text(encoding="utf8")}
        )


def tasks(root, config):
    path = root / config["dataset"]
    suite = load_json(path)
    if suite["version"] != "v3-deep" or len(set(suite["tasks"])) != len(suite["tasks"]):
        raise ValueError("invalid V3 suite")
    return [Task.load(path.parent / "tasks" / key) for key in suite["tasks"]]
