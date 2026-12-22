"""Prepare the pinned Windows AEMU source tree. No global installation or Git settings."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
from importlib.metadata import distributions
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess as sp
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
PROJECTS = HERE / "projects.json"
PACKAGES = HERE / "build-requirements.txt"
CLANG = "prebuilts/clang/host/windows-x86"
NATIVE_LINKS = {"external/qemu": 39, CLANG: 15}
BASE = "https://android.googlesource.com/"
ATL = {"Headers": "f8d375a254b6cfdbe0e7dc4fe7342d6212052068eb6394070dd932c815adb500",
       "X64": "6dd0b7f8079c654db2b8fdaebc74900e8418b5204914a77bde93a5b01ac0998c"}
ATL_URL = "https://download.visualstudio.microsoft.com/download/pr/d2fa077f-a814-4fb2-b903-1fca7658d17e/"
FILE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]*")


def require(ok, why):
    if not ok:
        raise RuntimeError(why)


def safe_path(root, name):
    """Only plain components and real directories under the selected root."""
    path = root
    for part in name.split("/"):
        require(FILE.fullmatch(part) and not part.endswith("."), f"Invalid tree component: {part!r}")
        path /= part
        require(not path.is_symlink() and not path.is_junction(), f"Unexpected link: {path}")
    require(path.resolve().is_relative_to(root), f"Path leaves build tree: {path}")
    return path


def manifest(path=PROJECTS):
    projects = json.loads(path.read_text("utf-8-sig"))
    seen = set()
    for item in projects:
        folder, repo = item["path"], item["repo"]
        require(all(FILE.fullmatch(x) for x in (folder + "/" + repo).split("/")), "Invalid AOSP path")
        require(not set(item) - {"repo", "path", "revision", "sparse"}, "Unexpected manifest keys")
        require(folder.casefold() not in seen and re.fullmatch("[0-9a-f]{40}", item["revision"]),
                f"Duplicate project or invalid revision: {folder}")
        seen.add(folder.casefold())
        for pattern in item.get("sparse", []):
            require(re.fullmatch(r"(?:\*\*)?/(?:[A-Za-z0-9_-]+/)+", pattern), "Invalid sparse pattern")
    require(len(projects) == 44 and NATIVE_LINKS.keys() <= seen, "Incomplete project manifest")
    return projects


def git(path, *args, offline=True, data=None, check=True):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_CONFIG_NOSYSTEM="1", GIT_ALLOW_PROTOCOL="https")
    if offline:
        env.update(GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")
    return sp.run(["git", "-c", "core.longpaths=true", "-c", "core.autocrlf=false",
                   "-c", "core.symlinks=false", "-c", "core.hooksPath=NUL", "-C", path, *args],
                  input=data, stdout=sp.PIPE, env=env, check=check, timeout=3600 if not offline else 90)


def project(root, item, fetch):
    path = safe_path(root, item["path"])
    revision = item["revision"]
    url = BASE + item["repo"]
    sparse = item.get("sparse", [])
    if not path.exists():
        require(fetch, f"Missing checkout: {path}")
        path.mkdir(parents=True)
        git(path, "init", "--quiet")
        for key, value in (("core.longpaths", "true"), ("core.autocrlf", "false"),
                           ("core.symlinks", "false")):
            git(path, "config", "--local", key, value)
        git(path, "remote", "add", "origin", url)
    meta = path / ".git"
    require(meta.is_dir() and not meta.is_symlink() and not meta.is_junction(), f"Missing .git: {path}")
    remote = git(path, "remote", "get-url", "origin").stdout.decode().strip().rstrip("/")
    # The reference machine has two local mirrors. Never fetch from a mirror.
    if not fetch and re.match(r"^[A-Za-z]:[\\/]", remote) and Path(remote).is_dir():
        remote = git(Path(remote), "remote", "get-url", "origin").stdout.decode().strip().rstrip("/")
    require(remote == url, f"Wrong remote: {path}")
    head = git(path, "rev-parse", "--verify", "--quiet", "HEAD", check=False).stdout.decode().strip()
    if not head and fetch:
        require(all(p.name == ".git" for p in path.iterdir()), f"Unfinished checkout contains files: {path}")
        opts = []
        if sparse:
            git(path, "config", "--local", "remote.origin.promisor", "true")
            git(path, "config", "--local", "remote.origin.partialclonefilter", "blob:none")
            git(path, "sparse-checkout", "set", "--no-cone", *sparse)
            opts.append("--filter=blob:none")
        git(path, "fetch", "--quiet", "--depth=1", "--no-tags", *opts, "origin", revision, offline=False)
        git(path, "checkout", "--quiet", "--detach", revision, offline=False)
        head = git(path, "rev-parse", "HEAD").stdout.decode().strip()
    require(head == revision, f"Wrong revision: {path}")
    if sparse:
        patterns = (meta / "info/sparse-checkout").read_text("utf-8-sig").splitlines()
        require([v for v in patterns if v] == sparse, f"Wrong sparse checkout: {path}")
    require(not git(path, "ls-files", "-d", "-z").stdout, f"Tracked files missing: {path}")
    if fetch:
        print(f"{item['path']} {head[:12]}", flush=True)


def entries(path, prefix=None):
    """Read link targets from the pinned Git object, never from a modified stub."""
    args = ["ls-tree", "-r", "-z", "HEAD"]
    if prefix:
        args += ["--", prefix]
    links = []
    for line in git(path, *args).stdout.split(b"\0"):
        if line.startswith(b"120000 "):
            meta, name = line.split(b"\t", 1)
            links.append((name.decode(), meta.split()[2]))
    batch = git(path, "cat-file", "--batch", data=b"".join(sha + b"\n" for _, sha in links)).stdout
    for name, sha in links:
        header, _, batch = batch.partition(b"\n")
        oid, kind, size = header.split()
        require(oid == sha and kind == b"blob" and 0 < int(size) < 1024, "Invalid link object")
        yield name, batch[:int(size)].decode("utf-8")
        batch = batch[int(size)+1:]


def file_link(root, source, link, create):
    # All selected links are regular files in this revision. No developer mode.
    require("\\" not in link and ":" not in link and not PurePosixPath(link).is_absolute(), "Unsafe link")
    target = (source.parent / link).resolve(strict=True)
    require(source.resolve().is_relative_to(root) and target.is_relative_to(root)
            and target.is_file() and ".git" not in target.parts, f"Link outside source tree: {source}")
    if source.samefile(target):
        return
    require(create and source.stat().st_size < 1024 and source.read_bytes() == link.encode(),
            f"Missing hard link or modified placeholder: {source}")
    tmp = source.with_name(source.name + ".arena-tmp")
    os.link(target, tmp)
    try:
        os.replace(tmp, source)
    finally:
        tmp.unlink(missing_ok=True)


def links(root, fetch):
    for subdir, expected in NATIVE_LINKS.items():
        path = safe_path(root, subdir)
        items = list(entries(path, "clang-r596125/" if subdir == CLANG else None))
        require(len(items) == expected, f"Unexpected link count in {path}")
        for name, link in items:
            file_link(root, safe_path(path, name), link, fetch)
    print("54 QEMU / Clang hard links OK", flush=True)


def extract_atl(archive, dest):
    for row in archive.infolist():
        name = row.filename
        if row.is_dir() or "/atlmfc/" not in name.lower():
            continue
        relative = name[name.lower().index("/atlmfc/") + len("/atlmfc/"):]
        path = safe_path(dest, relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(row) as src, path.open("xb") as out:
            shutil.copyfileobj(src, out)


def local_atl(root):
    """Optional Microsoft ATL for the VS 2022 14.44 toolset, local files only."""
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        dest = Path(tmp) / "atl"
        dest.mkdir()
        for kind, digest in ATL.items():
            package = f"Microsoft.VC.14.44.17.14.ATL.{kind}.base.vsix"
            file = Path(tmp) / package
            sp.run(["curl.exe", "-q", "--fail", "--silent", "--show-error", "--retry", "3",
                    "--proto", "=https", "--max-time", "180", "--output", file,
                    f"{ATL_URL}{digest}/{package}"], check=True, timeout=780)
            with file.open("rb") as f:
                require(hashlib.file_digest(f, "sha256").hexdigest() == digest, "ATL digest mismatch")
            with zipfile.ZipFile(file) as archive:
                extract_atl(archive, dest)
        require(has_atl(dest), "Incomplete ATL archives")
        dest.rename(root / "atl")


def has_atl(path):
    return (path/"include/atlbase.h").is_file() and (path/"lib/x64/atls.lib").is_file()


def prerequisites(root, jdk, allow_atl):
    require(sys.platform == "win32" and sys.version_info[:2] == (3, 13)
            and sys.maxsize > 2**32, "Windows x64 and Python 3.13 x64 required")
    require(shutil.which("git"), "Git for Windows required")
    require((jdk / "bin/javac.exe").is_file() and (jdk / "bin/java.exe").is_file() and
            re.search(r'^JAVA_VERSION="17[."]', (jdk/"release").read_text(), re.M), "JDK 17 required")
    vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    vs = sp.check_output([vswhere, "-products", "*", "-latest", "-version", "[17.0,18.0)",
                          "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                          "-property", "installationPath", "-utf8"], encoding="utf-8").strip()
    require(vs and (Path(vs) / "DIA SDK/include/dia2.h").is_file() and
            (Path(vs) / "DIA SDK/lib/amd64/diaguids.lib").is_file(), "VS 2022 C++ with DIA required")
    version = (Path(vs)/"VC/Auxiliary/Build/Microsoft.VCToolsVersion.default.txt").read_text().strip()
    sdk = Path(os.environ["ProgramFiles(x86)"]) / "Windows Kits/10"
    require(any((sdk/"bin"/d.name/"x64/rc.exe").is_file() and (d/"um/Windows.h").is_file()
                for d in (sdk/"Include").iterdir()), "Windows SDK required")
    vc = Path(vs) / "VC/Tools/MSVC" / version
    require((vc/"bin/Hostx64/x64/ml64.exe").is_file(), "MSVC x64 required")
    if not has_atl(vc / "atlmfc") and not has_atl(safe_path(root, "atl")):
        require(allow_atl and version.startswith("14.44."), "VS ATL x64 missing. For 14.44 use --local-atl.")
        local_atl(root)
    print(f"VS 2022 / MSVC {version}, DIA, ATL, Windows SDK, JDK OK", flush=True)


def tools(root, fetch):
    venv = safe_path(root, "py")
    exe = venv / "Scripts/python.exe"
    if fetch:
        if not venv.exists():
            sp.run([sys.executable, "-B", "-m", "venv", venv], check=True)
        require((venv/"pyvenv.cfg").is_file(), "Not a virtual environment")
        sp.run([exe, "-B", "-m", "pip", "--isolated", "install", "--no-input", "--no-cache-dir",
                "--disable-pip-version-check", "--only-binary=:all:", "--no-deps", "-r", PACKAGES], check=True)
    actual = {p.name.lower(): p.version for p in distributions(path=[str(venv/"Lib/site-packages")])}
    for line in PACKAGES.read_text().splitlines():
        pkg, version = line.split("==")
        require(actual.get(pkg.lower()) == version, f"Missing dependency: {line}")
    for tool in (exe, venv/"Scripts/cmake.exe", venv/"Scripts/ninja.exe"):
        require(tool.is_file(), f"Missing build tool: {tool}")


@contextmanager
def owned_tree(root, fetch):
    if not fetch:
        require(root.is_dir(), "No source tree to check")
        yield
        return
    require(root != root.parent and not root.drive.startswith("\\\\") and
            re.fullmatch(r"[A-Za-z]:[\\/][a-zA-Z0-9_./\\-]+", str(root)), "Use a short local build path")
    root.mkdir(exist_ok=True, parents=True)
    owner = root / ".arena-native-root"
    stamp = hashlib.sha256(PROJECTS.read_text('utf-8-sig').encode()).hexdigest()
    if not any(root.iterdir()):
        owner.write_text(stamp, encoding="ascii")
    require(owner.is_file() and owner.read_text("ascii") == stamp, "Use a new empty directory")
    lock = root / ".arena-prepare.lock"
    lock.open("x").close()
    try:
        yield
    finally:
        lock.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    parser.add_argument("--jdk", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Offline inventory, no checkout")
    mode.add_argument("--fetch", action="store_true", help="Download and prepare a dedicated tree")
    parser.add_argument("--local-atl", action="store_true", help="Allow verified local ATL extraction (MSVC 14.44)")
    parser.add_argument("--jobs", type=int, default=3, choices=range(1, 7))
    args = parser.parse_args()
    root = args.tree.resolve()
    projects = manifest()
    with owned_tree(root, args.fetch):
        prerequisites(root, args.jdk.resolve(), args.fetch and args.local_atl)
        tools(root, args.fetch)
        with ThreadPoolExecutor(args.jobs) as pool:
            list(pool.map(lambda item: project(root, item, args.fetch), projects))
        links(root, args.fetch)
        for name in ("qt/windows_msvc-x86_64/bin/moc.exe", "qt/windows_msvc-x86_64/bin/uic.exe",
                     "qt/windows_msvc-x86_64/bin/rcc.exe", "common/ANGLE/windows-x86_64/lib/libEGL.dll",
                     "qemu-android-deps/windows_msvc-x86_64/lib/libpixman-1.lib"):
            require((root/"prebuilts/android-emulator-build"/name).is_file(), f"Missing prebuilt: {name}")
    print(f"{len(projects)} pinned checkouts, sparse patterns and build dependencies OK.")


if __name__ == "__main__":
    main()
