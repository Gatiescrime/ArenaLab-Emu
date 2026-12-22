"""ArenaLab Android runtime for Windows. No device or SDK actions on import."""
from __future__ import annotations

import ctypes
if __package__:
    from . import engine as native
else:
    import engine as native
import os
from contextlib import contextmanager
from pathlib import Path
import socket
import subprocess
import time

_LOCAL = Path(__file__).resolve().parent / "local"
_IMAGE = Path("system-images/android-36/default/x86_64")
_PORT, _ADB, _GRPC = 5610, 5041, 8560
_SERIAL = f"emulator-{_PORT}"
_AVD_PORTS = {_PORT, _PORT + 1, _GRPC}
_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def profiles() -> dict[str, dict]:
    """Each profile owns a separate writable disk. Only one runs at a time."""
    return {
        key: dict(name=key.capitalize(), avd=f"ArenaLabV1_{key}", width=w, height=h,
                  density=dpi, orientation="landscape" if w > h else "portrait",
                  cpu=4, ram=4096, gpu="host", api=36)
        for key, w, h, dpi in [
            ("portrait", 1080, 1920, 320), ("paysage", 1920, 1080, 320),
            ("compact", 720, 1280, 240), ("play", 720, 1280, 240)]
    }


def _image(cfg):
    if cfg["profile"] == "play":
        return Path("system-images/android-36/google_apis_playstore/x86_64")
    return _IMAGE


def _config(profile):
    specs = profiles()
    if profile not in specs:
        raise ValueError(f"Profil inconnu : {profile}")
    configured=_LOCAL / 'sdk-path.txt'
    sdk=Path(os.environ.get('ARENALAB_SDK') or (configured.read_text('utf-8-sig').strip()
             if configured.is_file() else _LOCAL/'sdk')).expanduser().resolve()
    home = Path(os.environ.get("ARENALAB_EMU_HOME") or _LOCAL / "emu-v1").expanduser().resolve()
    engine, directory = native.engine_for(sdk, _LOCAL)
    return dict(specs[profile], engine=engine, engine_dir=str(directory), profile=profile, sdk=str(sdk), home=str(home),
                port=_PORT, adb=_ADB, grpc=_GRPC, serial=_SERIAL,
                running=False, booted=False, error="")


def _environment(cfg):
    home = Path(cfg["home"])
    env = os.environ.copy()
    for key in ("ADB_SERVER_SOCKET", "ANDROID_ADB_SERVER_ADDRESS", "ANDROID_SERIAL",
                "ANDROID_SDK_HOME", "ADB_VENDOR_KEYS"):
        env.pop(key, None)
    # AEMU accepts explicitly assigned even console ports above the default
    # discovery range. Its adb registration targets ANDROID_ADB_SERVER_PORT.
    env.update(ANDROID_HOME=cfg["sdk"], ANDROID_SDK_ROOT=cfg["sdk"],
               ANDROID_USER_HOME=str(home / "user"), ANDROID_EMULATOR_HOME=str(home / "user"),
               ANDROID_AVD_HOME=str(home / "avd"), ANDROID_ADB_SERVER_PORT=str(_ADB),
               ADB_LOCAL_TRANSPORT_MAX_PORT=str(_PORT + 1), ADB_MDNS_AUTO_CONNECT="0")
    if cfg["engine"] == native.BUILD:
        env.setdefault("ARENAEMU_MMAP_EVENTS", "1")
    return env


def _device(cfg):
    return Path(cfg["home"]) / "avd" / (cfg["avd"] + ".avd")


def _prepare(cfg):
    home = Path(cfg["home"])
    device = _device(cfg)
    (home / "user").mkdir(parents=True, exist_ok=True)
    device.mkdir(parents=True, exist_ok=True)
    avd = cfg["avd"]
    ini = device.with_suffix(".ini")
    config = device / "config.ini"
    values = {
        "AvdId": avd, "avd.ini.displayname": "ArenaLab " + cfg["name"],
        "abi.type": "x86_64", "hw.cpu.arch": "x86_64", "hw.cpu.ncore": cfg["cpu"],
        "hw.ramSize": cfg["ram"], "hw.gpu.enabled": "yes", "hw.gpu.mode": cfg["gpu"],
        "hw.audioInput": "no", "hw.audioOutput": "no", "hw.keyboard": "yes",
        "hw.mainKeys": "no", "hw.camera.back": "none", "hw.camera.front": "none",
        "hw.gps": "no", "hw.battery": "yes", "hw.sdCard": "no",
        "disk.dataPartition.size": "8G", "hw.lcd.vsync": 60,
        "hw.lcd.width": cfg["width"], "hw.lcd.height": cfg["height"],
        "hw.lcd.density": cfg["density"], "hw.initialOrientation": cfg["orientation"],
        "image.sysdir.1": str(_image(cfg)) + os.sep, "tag.id": _image(cfg).parent.name,
        "tag.display": "Google Play" if cfg["profile"]=="play" else "Default",
        "PlayStore.enabled": "true" if cfg["profile"]=="play" else "false",
        "showDeviceFrame": "no", "fastboot.forceColdBoot": "yes",
    }
    # Only create brand-new descriptors. Never reset an existing profile.
    if not config.exists():
        with config.open("x", encoding="utf-8", newline="\n") as f:
            f.writelines(f"{k}={v}\n" for k, v in values.items())
    if not ini.exists():
        with ini.open("x", encoding="utf-8", newline="\n") as f:
            f.write(f"avd.ini.encoding=UTF-8\npath={device}\ntarget=android-36\n")
    if _read_ini(config).get("AvdId") != avd or Path(_read_ini(ini).get("path", "")) != device:
        raise RuntimeError("Profil existant différent. Vérifier le dossier des appareils.")


def _read_ini(path):
    return dict(s.split("=", 1) for s in path.read_text(encoding="utf-8-sig").splitlines()
                if "=" in s and not s.startswith(("#", ";")))


def _listeners():
    """Map only the four reserved TCP listeners to their Windows owner PIDs."""
    if os.name != "nt":
        raise RuntimeError("Le gestionnaire AEMU requiert Windows.")
    owners = {}
    api = ctypes.windll.iphlpapi.GetExtendedTcpTable
    # TCP_TABLE_OWNER_PID_LISTENER, MIB_TCPROW_OWNER_PID and MIB_TCP6ROW_OWNER_PID.
    for family, stride, offset, local in (
        (socket.AF_INET, 24, 8, slice(4, 8)), (socket.AF_INET6, 56, 20, slice(0, 16))
    ):
        size = ctypes.c_uint32(0)
        buf = None
        for _ in range(4):
            err = api(buf, ctypes.byref(size), False, family, 3, 0)
            if err == 0 and buf is not None:
                break
            if err != 122:
                raise ctypes.WinError(err)
            buf = ctypes.create_string_buffer(size.value)
        else:
            raise RuntimeError("Table TCP instable.")
        data = buf.raw
        for n in range(int.from_bytes(data[:4], "little")):
            pos = 4 + stride * n
            row = data[pos:pos + stride]
            port = int.from_bytes(row[offset:offset+2], "big")
            if port not in _AVD_PORTS and port != _ADB:
                continue
            pid = int.from_bytes(row[-4:], "little")
            addr = socket.inet_ntop(family, row[local])
            if addr not in ("127.0.0.1", "::1") or owners.get(port, pid) != pid:
                raise RuntimeError(f"Conflit de port local {port}.")
            owners[port] = pid
    return owners


def _executable(pid):
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = ctypes.c_void_p
    proc = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not proc:
        raise RuntimeError("Impossible de confirmer le propriétaire du port.")
    try:
        path = ctypes.create_unicode_buffer(32768)
        size = ctypes.c_uint32(len(path))
        if not kernel.QueryFullProcessImageNameW(ctypes.c_void_p(proc), 0, path, ctypes.byref(size)):
            raise RuntimeError("Exécutable du processus non identifié.")
        return Path(path.value).resolve()
    finally:
        kernel.CloseHandle(ctypes.c_void_p(proc))


def _adb_path(cfg):
    return Path(cfg["sdk"]) / "platform-tools" / "adb.exe"


def _server_ready(cfg, listeners):
    if _ADB not in listeners:
        return False
    if _executable(listeners[_ADB]) != _adb_path(cfg).resolve():
        raise RuntimeError(f"Port ADB {_ADB} occupé par un autre programme.")
    return True


def _discovery(cfg, listeners):
    """Match the SDK, AVD disk, authenticated local endpoints and live PID."""
    pid = listeners.get(_GRPC)
    if not pid or any(listeners.get(p) != pid for p in _AVD_PORTS):
        raise RuntimeError("Ports AEMU indisponibles ou utilisés par une autre instance.")
    sdk_dir = Path(cfg["engine_dir"])
    owner = _executable(pid)
    if cfg["engine"] == native.BUILD and owner != (sdk_dir / native.CORE).resolve():
        raise RuntimeError("Le processus ne correspond pas au moteur ArenaLab sélectionné.")
    if not owner.is_relative_to(sdk_dir.resolve()):
        raise RuntimeError("Processus étranger au SDK sélectionné.")
    roots = [Path(os.environ[k]) for k in ("TEMP", "TMP") if os.environ.get(k)]
    if os.environ.get("LOCALAPPDATA"):
        roots.append(Path(os.environ["LOCALAPPDATA"]) / "Temp")
    for root in dict.fromkeys(roots):
        path = root / "avd" / "running" / f"pid_{pid}.ini"
        if not path.is_file():
            continue
        data = _read_ini(path)
        if (data.get("avd.id") == cfg["avd"] and data.get("grpc.token")
                and data.get("port.serial") == str(_PORT)
                and data.get("port.adb") == str(_PORT + 1)
                and data.get("grpc.port") == str(_GRPC)
                and Path(data.get("launcher.dir", "")) == sdk_dir
                and Path(data.get("avd.dir", "")) == _device(cfg)):
            return path
    raise RuntimeError("Un autre profil occupe les ports ou le démarrage est en cours.")


def discovery(profile: str) -> Path:
    return _discovery(_config(profile), _listeners())


def _adb(cfg, *args, server=False):
    cmd = [str(_adb_path(cfg)), "-P", str(_ADB)]
    if not server:
        cmd.extend(["-s", _SERIAL])
    result = subprocess.run(cmd + list(args), env=_environment(cfg), stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=12,
                            encoding="utf-8", errors="replace", creationflags=_HIDDEN)
    if result.returncode:
        raise RuntimeError(f"ADB local indisponible sur {_ADB}.")
    return result.stdout.strip()


def _require_name(cfg):
    if cfg["avd"] not in _adb(cfg, "emu", "avd", "name").splitlines():
        raise RuntimeError("Identité AVD non confirmée par la console.")


def status(profile: str) -> dict:
    cfg = _config(profile)
    try:
        ports = _listeners()
        ready = _server_ready(cfg, ports)
        if _AVD_PORTS & ports.keys():
            _discovery(cfg, ports)
            cfg["instance_pid"] = ports[_GRPC]
            cfg["running"] = True
            if not ready:
                raise RuntimeError("Serveur ADB dédié absent. Relancer le profil pour le rétablir.")
            _require_name(cfg)
            cfg["booted"] = _adb(cfg, "shell", "getprop", "sys.boot_completed") == "1"
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        cfg["error"] = str(exc)
    return cfg


@contextmanager
def _exclusive(cfg):
    import msvcrt
    home = Path(cfg["home"])
    home.mkdir(parents=True, exist_ok=True)
    with (home / "runtime.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError("Une autre opération est en cours sur cet émulateur.") from exc
        yield  # Closing the file releases the Windows lock.


def _launch(cfg):
    exe = Path(cfg["engine_dir"]) / native.LAUNCHER
    if cfg["engine"] == native.BUILD:
        native.verify(exe.parent)
    rate = os.environ.get("ARENALAB_HZ", "60")
    if rate not in ("60", "90", "120"):
        raise ValueError("Fréquence acceptée de 60, 90 ou 120 Hz")
    timing = [] if rate=="60" else ["-vsync-rate",rate]
    return subprocess.Popen(
        [str(exe), "-avd", cfg["avd"], "-port", str(_PORT), "-accel", "on",
         "-gpu", "host", "-no-window", "-no-audio", "-no-snapshot", "-no-metrics",
         "-no-boot-anim", *timing, "-grpc", str(_GRPC), "-grpc-use-token"],
        env=_environment(cfg), cwd=cfg["home"], stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=_HIDDEN)


def start(profile: str, log=print) -> dict:
    cfg = _config(profile)
    sdk = Path(cfg["sdk"])
    for f in (_adb_path(cfg), Path(cfg["engine_dir"]) / native.LAUNCHER, sdk / _image(cfg) / "system.img"):
        if not f.is_file():
            raise FileNotFoundError(f"SDK Android incomplet. Fichier requis : {f}")
    with _exclusive(cfg):
        ports = _listeners()
        existing = bool(_AVD_PORTS & ports.keys())
        if existing:
            _discovery(cfg, ports)
        proc = None
        if not _server_ready(cfg, ports):
            (Path(cfg["home"]) / "user").mkdir(parents=True, exist_ok=True)
            log(f"Démarrage du serveur ADB local {_ADB}")
            _adb(cfg, "start-server", server=True)
            if not _server_ready(cfg, _listeners()):
                raise RuntimeError("Le serveur ADB dédié n'a pas démarré.")
        if existing:
            log(f"Reprise de {cfg['avd']}")
        else:
            _prepare(cfg)
            if _AVD_PORTS & _listeners().keys():
                raise RuntimeError("Les ports AEMU ont été réservés par une autre instance.")
            log(f"Démarrage de {cfg['avd']} sur {_PORT} · {cfg['engine']}")
            proc = _launch(cfg)
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            if proc and proc.poll() is not None and proc.returncode:
                raise RuntimeError(f"Échec du lancement AEMU ({proc.returncode}). Vérifier WHPX et le GPU.")
            state = status(profile)
            if state["booted"]:
                state["started_here"] = not existing
                log("Android prêt")
                return state
            time.sleep(1)
        raise TimeoutError(state["error"] or "Démarrage Android non confirmé après 300 s.")


def stop(profile: str, *, expected_pid=None) -> None:
    cfg = _config(profile)
    with _exclusive(cfg):
        ports = _listeners()
        if expected_pid is not None and ports.get(_GRPC) != expected_pid:
            return
        if not _AVD_PORTS & ports.keys():
            return
        _discovery(cfg, ports)
        if not _server_ready(cfg, ports):
            raise RuntimeError("Impossible de confirmer l'identité via ADB.")
        _require_name(cfg)
        if _listeners() != ports:
            raise RuntimeError("Les ports ont changé pendant le contrôle. Arrêt annulé.")
        # Android may still have buffered package metadata or app state.
        _adb(cfg, "shell", "sync")
        if _listeners() != ports:
            raise RuntimeError("Les ports ont changé pendant la synchronisation.")
        _adb(cfg, "emu", "kill")
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if not _AVD_PORTS & _listeners().keys():
                return
            time.sleep(0.25)
        raise TimeoutError("Arrêt demandé, mais libération des ports non confirmée.")
