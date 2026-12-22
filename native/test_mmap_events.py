# SPDX-License-Identifier: Apache-2.0
"""Apply both ArenaLab patches on a copy and test the mapped event loop."""
import argparse
from pathlib import Path
import shutil
import tempfile

from test_patch import BASE, PATCH, REVISION, SERVICE, compile_helper, require, run

EVENTS_PATCH = BASE / "0002-mmap-events.patch"
WAITER = Path("android/android-grpc/event-waiter")
UTIL = Path("android/emulation/control/utils")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu", type=Path, default=BASE.parent / "local/sources/external/qemu")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    qemu = args.qemu.resolve()
    git = ("git", "--no-optional-locks", "-C", qemu)
    head = run(*git, "rev-parse", "HEAD", capture_output=True, text=True).stdout.strip()
    require(head == REVISION, f"Révision attendue {REVISION}, lecture {head}")
    paths = (SERVICE, WAITER / "include" / UTIL / "EventWaiter.h",
             WAITER / "src" / UTIL / "EventWaiter.cpp")
    require(not run(*git, "status", "--porcelain", "--", *paths, capture_output=True).stdout,
            "Vérifier sur les fichiers amont intacts")
    with tempfile.TemporaryDirectory(prefix="arenaemu-events-") as tmp:
        folder = Path(tmp)
        service = folder / SERVICE
        service.parent.mkdir(parents=True)
        shutil.copyfile(qemu / SERVICE, service)
        run("git", "init", "--quiet", cwd=folder)
        for patch in (PATCH, EVENTS_PATCH):
            run("git", "apply", "--whitespace=error", patch, cwd=folder)
        print("OK 0001 + 0002", head, flush=True)
        if args.check_only:
            return

        # Use the upstream waiter only as a control, never modify its checkout.
        (folder / UTIL).mkdir(parents=True)
        shutil.copyfile(qemu / paths[1], folder / UTIL / "EventWaiter.h")
        shutil.copyfile(qemu / paths[2], folder / "EventWaiter.cpp")
        shutil.copyfile(service.with_name("ArenaEmuMappedEvents.h"), folder / "ArenaEmuMappedEvents.h")
        source = folder / "test.cpp"
        shutil.copyfile(BASE / "test_mmap_events.cpp", source)
        exe = compile_helper(folder, source)
        run(exe, cwd=folder, timeout=30)
        print("OK C++17 - idle, wake, sensor coalescing, concurrent producers, cleanup")


if __name__ == "__main__":
    main()
