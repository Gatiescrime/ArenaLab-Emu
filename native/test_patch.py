# SPDX-License-Identifier: Apache-2.0
"""Check a pinned AEMU patch, then compile its isolated host metrics helper."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

BASE = Path(__file__).resolve().parent
REVISION = "6903ee982ca2367a4610f78a8c6a0c91bcab92e1"
SERVICE = Path("android/android-grpc/services/emulator-controller/server/src/android/emulation/control/EmulatorService.cpp")
PATCH = BASE / "0001-stream-stats.patch"


def run(*args, **kw):
    return subprocess.run(args, check=True, **kw)


def require(condition, detail):
    if not condition:
        raise RuntimeError(detail)


def compile_helper(folder, source):
    env = dict(os.environ, TMP=str(folder), TEMP=str(folder))
    if os.name == "nt":
        # Drive only a fixed .cmd file in a newly-created private build directory.
        vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
        vs = run(vswhere, "-latest", "-products", "*", "-requires",
                 "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                 "-property", "installationPath", "-utf8",
                 capture_output=True, encoding="utf-8").stdout.strip()
        require(bool(vs), "MSVC x64 introuvable")
        toolchain = Path(vs) / "VC/Auxiliary/Build/vcvars64.bat"
        require(toolchain.is_file(), "vcvars64.bat introuvable")
        env["A4_TOOLCHAIN"] = str(toolchain)
        (folder / "test.cmd").write_text(
            '@echo off\ncall "%A4_TOOLCHAIN%" >nul || exit /b 1\n'
            'cl /nologo /EHsc /std:c++17 /W4 /WX /utf-8 test.cpp /Fe:probe.exe\n'
            'exit /b %errorlevel%\n', encoding="ascii")
        run("cmd.exe", "/d", "/c", "test.cmd", cwd=folder, env=env)
        return folder / "probe.exe"
    run("c++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
        source.name, "-o", "probe", cwd=folder, env=env)
    return folder / "probe"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--qemu", type=Path, default=BASE.parent / "local/sources/external/qemu")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    qemu = args.qemu.resolve()
    git = ("git", "--no-optional-locks", "-C", qemu)
    head = run(*git, "rev-parse", "HEAD", capture_output=True, text=True).stdout.strip()
    require(head == REVISION, f"Révision attendue {REVISION}, lecture {head}")
    require(not run(*git, "status", "--porcelain", capture_output=True).stdout,
            "Arbre modifié, vérifier sur une copie de travail propre")
    run(*git, "apply", "--check", "--whitespace=error", PATCH)
    print("OK git apply --check", head, flush=True)
    if args.check_only:
        return
    with tempfile.TemporaryDirectory(prefix="test-", dir=BASE) as folder_name:
        folder = Path(folder_name)
        dest = folder / SERVICE
        dest.parent.mkdir(parents=True)
        shutil.copyfile(qemu / SERVICE, dest)
        # Isolate the temporary tree even inside another Git repository.
        run("git", "init", "--quiet", cwd=folder)
        run("git", "apply", "--whitespace=error", PATCH, cwd=folder)
        shutil.copyfile(dest.with_name("ArenaEmuStreamStats.h"), folder / "ArenaEmuStreamStats.h")
        source = folder / "test.cpp"
        source.write_text(r"""// SPDX-License-Identifier: Apache-2.0
#include "ArenaEmuStreamStats.h"
#include <optional>
int main() {
    std::optional<arenaemu::StreamStats> off;
    {
        std::optional<arenaemu::StreamStats> stats;
        stats.emplace(0u, 2, true);
        stats->onCapture(0);
        stats->onWrite(true, true, 10, 14);
        stats->onCapture(3);
        stats->onWrite(true, false, 20, 32);
        stats->onCapture(1);
        stats->onPrecondition();
        stats->onCapture(2);
        stats->onWrite(false, false, 99, 150);
    }
    arenaemu::StreamStats second(1u, 1, false);
    second.onCapture(4294967297ULL);
    second.onWrite(true, false, 30, 20);
    return 0;
}
""", encoding="ascii")
        exe = compile_helper(folder, source)
        lines = run(exe, cwd=folder, capture_output=True, text=True).stderr.splitlines()
        require(len(lines) == 2, lines)
        expected = [
            [1, 0, 2, 1, 4, 6, 3, 1, 2, 1, 1, 30, 20, 16, 12],
            [1, 1, 1, 0, 1, 4294967297, 4294967296, 0, 1, 0, 0, 30, 30, 0, 0],
        ]
        names = ("v display format mmap attempts events coalesced preconditions writes "
                 "empty write_errors prepare_us prepare_peak_us write_us write_peak_us").split()
        for line, values in zip(lines, expected):
            require(line == "ARENAEMU_STREAM_STATS " + " ".join(
                f"{k}={v}" for k, v in zip(names, values)), line)
            print(line)
        print("OK C++17 - independent streams, retries, empty writes, errors and 64-bit counters")


if __name__ == "__main__":
    main()
