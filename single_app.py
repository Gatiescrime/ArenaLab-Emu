"""Launch a single Android application and confirm its actual foreground state."""
import re
import time

import runtime

PACKAGE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+")


def _check(info, package):
    if not isinstance(package, str) or len(package) > 200 or not PACKAGE.fullmatch(package):
        raise RuntimeError("Identifiant de paquet Android invalide")
    pid = info.get("instance_pid")
    if pid is not None and runtime._listeners().get(runtime._GRPC) != pid:
        raise RuntimeError("Instance Android remplacée ou arrêtée.")


def is_foreground(info, package):
    _check(info, package)
    line = runtime._adb(info, "shell", "dumpsys window | grep -m 1 'mCurrentFocus='")
    return "mCurrentFocus=" in line and " " + package + "/" in line


def launch(info, package):
    _check(info, package)
    runtime._require_name(info)
    intent = ["-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER"]
    resolved = runtime._adb(info, "shell", "cmd", "package", "resolve-activity",
                            "--brief", *intent, "-p", package)
    component = resolved.splitlines()[-1].strip() if resolved else ""
    if not re.fullmatch(re.escape(package) + r"/\.?[A-Za-z_][A-Za-z_0-9.]*", component):
        raise RuntimeError("Application absente ou sans activité de lancement identifiable.")
    _check(info, package)
    result = runtime._adb(info, "shell", "am", "start", "-W", *intent, "-n", component)
    if "Status: ok" not in result.splitlines():
        raise RuntimeError("Application indisponible ou démarrage non confirmé.")
    # Android can acknowledge launch before a native library has finished loading.
    time.sleep(2)
    for attempt in range(3):
        if is_foreground(info, package):
            return
        if attempt < 2:
            time.sleep(.5)
    raise RuntimeError("Application absente du premier plan après démarrage.")
