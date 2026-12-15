"""Build the upstream AutoLinkerTest headless-compile entry in a VS developer shell."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

REVISION = "99c51eff75b01f06a1fb761bf5ac933a07348bda"
OUTPUT = Path(__file__).resolve().parents[1] / ".temp/headless/AutoLinkerTest.exe"


def headless_only(source):
    # The rest of the upstream test application links MFC-based UI tests.
    start, separator, _ = source.partition("\nstd::string JoinArguments(")
    if not separator or "int RunHeadlessCompile(" not in start:
        raise ValueError("unrecognized AutoLinkerTest source")
    lines = [s for s in start.splitlines() if not s.startswith('#include "..\\\\src\\\\')]
    return (
        "\n".join(lines)
        + """
void PrintUsage() {std::cerr<<"headless-compile";}
}
int main(int argc,char**argv){return argc>=2 && std::string(argv[1])=="headless-compile"?RunHeadlessCompile(argc,argv):2;}
"""
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path, help="Local AutoLinkerP Git checkout")
    args = parser.parse_args()
    if not shutil.which("cl.exe"):
        parser.error("Open an x64 Visual Studio developer shell first")

    def upstream(name):
        return subprocess.check_output(["git", "-C", args.checkout, "show", f"{REVISION}:{name}"])

    OUTPUT.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=OUTPUT.parent) as tmp:
        base = Path(tmp)
        (base / "thirdparty").mkdir()
        (base / "thirdparty/json.hpp").write_bytes(upstream("thirdparty/json.hpp"))
        src = base / "AutoLinkerTest/Headless.cpp"
        src.parent.mkdir()
        source = upstream("AutoLinkerTest/AutoLinkerTest.cpp").decode("utf-8-sig").replace("\r\n", "\n")
        src.write_text(headless_only(source), encoding="utf8")
        target = base / "AutoLinkerTest.exe"
        subprocess.run(
            [
                "cl.exe",
                "/nologo",
                "/EHsc",
                "/std:c++20",
                "/utf-8",
                "/MT",
                "/DUNICODE",
                "/D_UNICODE",
                "/DNOMINMAX",
                src,
                "/Fe:" + str(target),
                "user32.lib",
                "winhttp.lib",
            ],
            cwd=base,
            check=True,
        )
        target.replace(OUTPUT)
    print(OUTPUT)


if __name__ == "__main__":
    main()
