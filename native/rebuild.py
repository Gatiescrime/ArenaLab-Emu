"""Reconfigure and build the x64 Android Emulator headless target on Windows."""
import argparse
import json
import os
from pathlib import Path
import subprocess as sp

HERE = Path(__file__).resolve().parent
CORE = "qemu-system-x86_64-headless"
PATCHES = ["0001-stream-stats.patch", "0002-mmap-events.patch"]


def run(cmd, **kw):
    sp.run([str(x) for x in cmd], check=True, **kw)


def inspect(root):
    projects = json.loads((HERE / "projects.json").read_text("utf-8-sig"))
    for project in projects:
        path = root / project["path"]
        revision = sp.check_output(["git", "-C", str(path), "rev-parse", "HEAD"], text=True).strip()
        if revision != project["revision"]:
            raise RuntimeError(f"Unexpected revision in {path}")
    print(f"{len(projects)} revisions OK", flush=True)


def environment(root, jdk):
    # Load the MSVC environment in a child shell, without changing user settings.
    vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    vs = sp.check_output([vswhere, "-products", "*", "-latest", "-version", "[17.0,18.0)",
                          "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                          "-property", "installationPath"], text=True).strip()
    vc = Path(vs) / "VC/Auxiliary/Build/vcvars64.bat"
    if not vs or not vc.is_file():
        raise FileNotFoundError("Visual Studio 2022 C++ Build Tools")
    env = os.environ.copy()
    env["AE_VCVARS"] = str(vc)
    text = sp.check_output('cmd.exe /d /u /c call "%AE_VCVARS%" >nul && set',
                           env=env, encoding="utf-16le")
    env.update({k.upper(): v for line in text.splitlines() if "=" in line and not line.startswith("=")
                for k, v in [line.split("=", 1)]})
    for k in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        env.pop(k, None)
    if (root/"atl/include/atlbase.h").is_file():
        env["INCLUDE"] = str(root/"atl/include") + ";" + env["INCLUDE"]
        env["LIB"] = str(root/"atl/lib/x64") + ";" + env["LIB"]
    (root/"tmp").mkdir(exist_ok=True)
    env.update(JAVA_HOME=str(jdk), TEMP=str(root/"tmp"), TMP=str(root/"tmp"))
    env["PATH"] = ";".join([str(root/"py/Scripts"), str(jdk/"bin"),
                            str(root/"prebuilts/clang/host/windows-x86/clang-r596125/bin"), env["PATH"]])
    return env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    parser.add_argument("--jdk", type=Path)
    parser.add_argument("--jobs", type=int, default=4, choices=range(1, 33))
    parser.add_argument("--apply", action="store_true", help="Apply both patches once on a clean build tree")
    parser.add_argument("--configure", action="store_true")
    parser.add_argument("--check", action="store_true", help="Check all revisions without building")
    opt = parser.parse_args()
    root = opt.tree.resolve(strict=True)
    if opt.jdk:
        opt.jdk=opt.jdk.resolve()
    os.chdir(root)
    src = root/"external/qemu"
    inspect(root)
    if opt.check:
        return
    if not opt.jdk or not (opt.jdk/"bin/java.exe").is_file():
        parser.error("--jdk must point to a JDK")
    if opt.apply:
        for name in PATCHES:
            run(["git", "-C", src, "apply", "--whitespace=error", HERE/name])
    controller = src/"android/android-grpc/services/emulator-controller/server/src/android/emulation/control"
    service = (controller/"EmulatorService.cpp").read_text("utf-8")
    if any(flag not in service for flag in ["ARENAEMU_MMAP_EVENTS", "ARENAEMU_STREAM_STATS"]):
        raise RuntimeError("Missing ArenaLab patches")
    env = environment(root, opt.jdk)
    tools = root/"py/Scripts"
    ninja = tools/"ninja.exe"
    out = root/"out"
    if opt.configure or not (out/"build.ninja").exists():
        flags = [f"-DCMAKE_TOOLCHAIN_FILE={(src/'android/build/cmake/toolchain-windows_msvc-x86_64.cmake').as_posix()}",
                 "-DOPTION_MINBUILD=TRUE", "-DOPTION_BAZEL=FALSE", "-DWEBRTC=FALSE",
                 "-DQTWEBENGINE=FALSE", "-DCMAKE_BUILD_TYPE=Release",
                 f"-DPython_EXECUTABLE={(tools/'python.exe').as_posix()}",
                 f"-DPython3_EXECUTABLE={(tools/'python.exe').as_posix()}",
                 "-DOPTION_SDK_TOOLS_REVISION=37.4.4", "-DOPTION_SDK_TOOLS_BUILD_NUMBER=410001",
                 f"-DCMAKE_MAKE_PROGRAM={ninja.as_posix()}"]
        if (root/"atl/include/atlbase.h").is_file():
            flags.extend([f"-DATL_INCLUDE_DIR={(root/'atl/include').as_posix()}",
                          f"-DATL_LIBRARY={(root/'atl/lib/x64/atls.lib').as_posix()}"])
        run([tools/"cmake.exe", "-S", src, "-B", out, "-G", "Ninja", *flags], env=env)
    asm = out/"generated-sources/qemu2-auto-generated/asm"
    expected = src/"linux-headers/asm-x86"
    if not asm.exists():
        # Both paths come from validated local directories. No system policy change.
        run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
             "New-Item -ItemType Junction -Path $env:AE_LINK -Target $env:AE_TARGET | Out-Null"],
            env=dict(env, AE_LINK=str(asm), AE_TARGET=str(expected)))
    if asm.resolve() != expected.resolve():
        raise RuntimeError("Unexpected asm junction")
    run([ninja, "-C", out, "-j", opt.jobs, CORE, "gfxstream_backend", "lib64/libandroid-emu-shared.dll", "lib64/libimage_converter.dll"], env=env, creationflags=sp.BELOW_NORMAL_PRIORITY_CLASS)
    exe = out/"qemu/windows-x86_64"/(CORE+".exe")
    if not exe.is_file():
        raise FileNotFoundError(exe)
    print(exe)


if __name__ == "__main__":
    main()
