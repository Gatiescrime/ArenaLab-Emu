"""Paquets Windows épinglés, vérification des archives et des images Android."""
import argparse
import hashlib
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent / "local"
BASE = "https://dl.google.com/android/repository/"
AOSP = "system-images/android-36/default/x86_64"
PLAY = "system-images/android-36/google_apis_playstore/x86_64"
IMAGE_FILES = ("system.img", "vendor.img", "ramdisk.img", "kernel-ranchu")
BUNDLES = [
    dict(url=BASE + "platform-tools_r37.0.3-win.zip", size=8188601,
         dest="platform-tools", revision="37.0.3", files=("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll"),
         sha256="89d108360a3bf2924d3bea837239edaccc22fd6ff5befd3787c4348a9fe4f09d"),
    dict(url=BASE + "emulator-windows_x64-16970787.zip", size=456613348,
         dest="emulator", revision="37.3.10",
         files=("emulator.exe", "lib/emulator_controller.proto",
                "qemu/windows-x86_64/qemu-system-x86_64-headless.exe"),
         sha256="d069eab462ea1da4a18e21b0887c4f95ea240ffba26a1760db056a6f1b0c0338"),
    dict(url=BASE + "sys-img/android/x86_64-36_r02.zip", size=844217077,
         dest=AOSP, revision="2", files=IMAGE_FILES,
         sha256="e1b9d9fb665001ef27b16e57d8762a2d54aec6bff617e17506edb8676667b9da"),
    dict(url=BASE + "sys-img/google_apis_playstore/x86_64-36_r07.zip", size=1924689206,
         dest=PLAY, revision="7", files=IMAGE_FILES,
         sha256="279c419c2829627e2bb95104f47e6de02ca9d14774506195d5db93d71bd583c8"),
]


def packages(play=False, play_only=False):
    if play and play_only:
        raise ValueError("Choisir Play ou PlayOnly.")
    return [b for b in BUNDLES if (b["dest"] != PLAY or play or play_only)
            and (b["dest"] != AOSP or not play_only)]


def validate(dest, entry, pinned=False):
    """Ne pas imposer nos révisions aux SDK déjà installés par l'utilisateur."""
    for name in ("source.properties", *entry["files"]):
        file = dest / name
        if not file.is_file() or file.stat().st_size == 0:
            raise ValueError(f"SDK incomplet ou fichier vide : {file}")
    props = dict(line.split("=", 1) for line in
                 (dest / "source.properties").read_text("utf-8-sig").splitlines() if "=" in line)
    wanted = {"Pkg.Revision": entry["revision"]} if pinned else {}
    if entry["dest"] in (AOSP, PLAY):
        wanted.update({"SystemImage.TagId": dest_tag(entry), "SystemImage.Abi": "x86_64",
                       "AndroidVersion.ApiLevel": "36"})
    for key, value in wanted.items():
        if props.get(key, "").strip() != value:
            raise ValueError(f"Paquet incompatible ({key} attendu {value}) : {dest}")


def dest_tag(entry):
    return Path(entry["dest"]).parent.name


def unpack(path, dest, entry=None):
    if dest.exists():
        raise FileExistsError(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp, zipfile.ZipFile(path) as z:
        staging = Path(tmp) / "sdk"
        top = None
        for item in z.infolist():
            parts = item.filename.removesuffix("/").split("/")
            if top is None:
                top = parts[0]
            if (parts[0] != top or any(not part or part.endswith((" ", ".")) for part in parts)
                    or ":" in item.filename or "\\" in item.filename or stat.S_ISLNK(item.external_attr >> 16)):
                raise ValueError("Chemin inattendu")
            if item.is_dir():
                continue
            if len(parts) < 2:
                raise ValueError("Arborescence incorrecte")
            p = staging.joinpath(*parts[1:])
            if not p.resolve().is_relative_to(staging.resolve()):
                raise ValueError("Dossier hors SDK")
            p.parent.mkdir(parents=True, exist_ok=True)
            with z.open(item) as fi, p.open("xb") as fo:
                shutil.copyfileobj(fi, fo, 1048576)
        if entry is not None:
            validate(staging, entry, pinned=True)
        elif not (staging / "source.properties").is_file():
            raise ValueError("Paquet incomplet")
        staging.rename(dest)


def verify(path, entry):
    if not path.is_file() or path.stat().st_size != entry["size"]:
        raise ValueError(f"Archive absente ou taille incorrecte : {path}")
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != entry["sha256"]:
            raise ValueError(f"SHA-256 incorrect : {path}")


def archive(entry, archives=None, play_archive=None, offline=False):
    name = entry["url"].rsplit("/", 1)[-1]
    if entry["dest"] == PLAY and play_archive is not None:
        verify(play_archive, entry)
        return play_archive
    if archives and (archives / name).exists():
        verify(archives / name, entry)
        return archives / name
    cache = ROOT / "cache"
    path = cache / name
    if path.exists():
        try:
            verify(path, entry)
            return path
        except ValueError:
            if offline:
                raise
            print("Téléchargement de remplacement pour", name, flush=True)
    if offline:
        raise FileNotFoundError(f"Archive requise hors ligne : {name}")
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        partial = Path(tmp) / name
        subprocess.run(["curl.exe", "--disable", "--fail", "--location", "--proto", "=https",
                        "--proto-redir", "=https", "--retry", "2", "--connect-timeout", "30",
                        "--output", str(partial), entry["url"]], check=True)
        verify(partial, entry)
        partial.replace(path)
    return path


def install(*, sdk=None, play=False, play_only=False, archives=None, play_archive=None, offline=False):
    if play_archive and (sdk or not (play or play_only)):
        raise ValueError("PlayArchive exige Play ou PlayOnly et une installation locale sans Sdk.")
    if archives and not archives.is_dir():
        raise NotADirectoryError(archives)
    root = sdk if sdk is not None else ROOT / "sdk"
    for entry in packages(play, play_only):
        dest = root / entry["dest"]
        if sdk is not None or dest.exists():
            validate(dest, entry)
            continue
        print("Préparation de", entry["dest"], flush=True)
        path = archive(entry, archives, play_archive, offline)
        unpack(path, dest, entry)
    print("SDK vérifié :", root, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--accept-sdk-license", action="store_true", required=True,
                   help="Confirmer avoir accepté https://developer.android.com/studio/terms")
    modes = p.add_mutually_exclusive_group()
    modes.add_argument("--play", action="store_true", help="AOSP et Google Play")
    modes.add_argument("--play-only", action="store_true", help="Google Play sans exiger AOSP")
    p.add_argument("--sdk", type=Path, help="Vérifier un SDK existant en lecture seule")
    p.add_argument("--archives", type=Path, help="Dossier contenant les ZIP officiels")
    p.add_argument("--play-archive", type=Path, help="ZIP Google Play renommé")
    p.add_argument("--offline", action="store_true", help="Aucun téléchargement")
    opts = vars(p.parse_args())
    del opts["accept_sdk_license"]
    try:
        install(**opts)
    except (OSError, ValueError, zipfile.BadZipFile, subprocess.CalledProcessError) as e:
        p.exit(1, f"Erreur SDK : {e}\n")
