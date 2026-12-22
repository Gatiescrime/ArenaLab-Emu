"""Local native AEMU selection. The SDK and virtual devices remain untouched."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil

CORE = Path("qemu/windows-x86_64/qemu-system-x86_64-headless.exe")
LAUNCHER = Path("emulator.exe")
LOCAL = Path(__file__).resolve().parent / "local"
BUILD = "arena-410001"
ACTIVATION = "engine.txt"


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def engine_for(sdk: Path, local: Path = LOCAL):
    choice = os.environ.get("ARENALAB_ENGINE")
    marker = local / ACTIVATION
    if not choice:
        choice = marker.read_text("utf-8-sig").strip() if marker.is_file() else "sdk"
    if choice == "sdk":
        return choice, sdk / "emulator"
    if choice != BUILD:
        raise ValueError(f"Moteur inconnu {choice!r}")
    root = local / "engines" / BUILD / "emulator"
    return choice, root


def verify(root):
    root = Path(root)
    manifest = json.loads((root.parent / "build.json").read_text("utf-8"))
    if manifest["id"] != BUILD:
        raise RuntimeError("Révision de moteur incorrecte")
    for path in (LAUNCHER, CORE):
        if not (root / path).resolve().is_relative_to(root.resolve()):
            raise RuntimeError("Exécutable en dehors du moteur")
        if digest(root / path) != manifest["sha256"][path.name]:
            raise RuntimeError(f"Moteur altéré ou incomplet ({path.name})")
    for name,value in manifest.get("libraries",{}).items():
        if Path(name).name != name or not name.endswith(".dll"):
            raise RuntimeError("Bibliothèque inconnue")
        if any(digest(root / folder / name) != value for folder in (CORE.parent, Path("lib64"))):
            raise RuntimeError(f"Bibliothèque modifiée ({name})")
    return manifest


def stage(sdk, core, local=LOCAL, *, launcher=None):
    """Build a local distribution from SDK support files and a new headless core."""
    src = Path(sdk) / "emulator"
    original = src / CORE
    core = Path(core)
    if core.name != CORE.name or digest(core) == digest(original):
        raise ValueError("Un nouveau moteur x86_64 headless est requis")
    if core.parent.parts[-2:] == CORE.parent.parts:
        out = core.parents[2]
        for relative in ("libgfxstream_backend.dll", "lib64/libandroid-emu-shared.dll",
                         "lib64/libimage_converter.dll"):
            if not (out / relative).is_file():
                raise FileNotFoundError(f"Bibliothèque de la même compilation requise ({relative})")
    dest = local / "engines" / BUILD
    dest.mkdir(parents=True, exist_ok=False)
    root = dest / "emulator"
    shutil.copytree(src, root, ignore=shutil.ignore_patterns("qemu-system-*.exe", "*.pdb"))
    shutil.copy2(core, root / CORE)
    if launcher:
        shutil.copy2(launcher, root / LAUNCHER)
    # The SDK launcher loads its own DLLs beside emulator.exe. Keep our engine's
    # matching imports in its application directory, ahead of the SDK on PATH.
    libraries = {}
    if core.parent.parts[-2:] == CORE.parent.parts:
        out = core.parents[2]
        for name in ("libabseil_dll", "liblibprotobuf", "libandroid-emu-agents",
                     "libandroid-emu-base-logging", "libandroid-emu-curl", "libandroid-emu-metrics",
                     "libandroid-emu-protos", "libandroid-emu-tracing", "libglib2_windows_msvc-x86_64",
                     "libemugl_common", "libgfxstream_backend", "libandroid-emu-shared", "libimage_converter"):
            basename = name + ".dll"
            candidates = [out/"lib64"/basename, out/basename]
            dll = next((p for p in candidates if p.is_file()), None)
            if dll is not None:
                for folder in (CORE.parent, Path("lib64")):
                    shutil.copy2(dll, root / folder / basename)
                libraries[basename] = digest(dll)
    meta = {"libraries":libraries, "id": BUILD, "upstream": "6903ee982ca2367a4610f78a8c6a0c91bcab92e1",
            "launcher": "built" if launcher else "sdk",
            "sha256": {p.name: digest(root / p) for p in (LAUNCHER, CORE)}}
    (dest / "build.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return verify(root)


def activate(choice, local=LOCAL):
    if choice == BUILD:
        verify(local / "engines" / BUILD / "emulator")
    elif choice != "sdk":
        raise ValueError("Moteur non reconnu")
    marker = local / ACTIVATION
    temp = marker.with_suffix(".tmp")
    temp.write_text(choice + "\n", encoding="utf-8")
    temp.replace(marker)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Gérer le moteur local, émulateur arrêté")
    parser.add_argument("--stage", type=Path, help="Fichier qemu-system-x86_64-headless.exe compilé")
    parser.add_argument("--launcher", type=Path)
    parser.add_argument("--use", choices=["sdk", BUILD])
    args = parser.parse_args()
    import runtime
    if runtime._AVD_PORTS & runtime._listeners().keys():
        parser.error("Fermer l'appareil virtuel avant de changer de moteur")
    if args.stage:
        print(stage(Path(runtime._config("portrait")["sdk"]), args.stage, launcher=args.launcher))
    if args.use:
        activate(args.use)
    print(runtime._config("portrait")["engine"])
