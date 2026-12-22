"""ArenaLab local JSON-lines control. No server, shell commands or desktop input."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import re
import struct
import subprocess as sp
import sys
import time

import display
import runtime
import session

HERE = Path(__file__).resolve().parent
KEYS = {"back": "GoBack", "home": "GoHome", "appswitch": "AppSwitch"}
PACKAGE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+")
PUBLIC = ("profile", "width", "height", "running", "booted", "engine", "error")


class Invalid(Exception):
    pass


def number(data, key, upper, lower=0):
    value = data.get(key)
    if type(value) is not int or not lower <= value <= upper:
        raise Invalid(f"{key} doit être un entier de {lower} à {upper}")
    return value


def point(data, info, end=""):
    return (number(data, "x"+end, info["width"]-1), number(data, "y"+end, info["height"]-1))


def gesture(start, end, ms):
    steps = max(1, round(ms * 120 / 1000))
    origin = time.monotonic()
    yield start, True
    for i in range(1, steps+1):
        time.sleep(max(0, origin+ms*i/(1000*steps)-time.monotonic()))
        if start != end:
            yield tuple(round(a+(b-a)*i/steps) for a,b in zip(start,end)), True
    yield end, False


class Control:
    """One local client. Revalidate the live AVD, launcher and ports on each request."""
    def __init__(self):
        self.identity = self.channel = self.panel = None

    def close(self):
        if self.channel is not None:
            self.channel.close()
        self.channel = self.identity = self.client = self.metadata = None

    def attach(self, profile):
        identity = runtime.discovery(profile)
        if self.identity == identity and self.channel is not None:
            return self.info
        self.close()
        info = runtime.status(profile)
        if not info["booted"] or info["error"]:
            raise Invalid("Appareil non prêt")
        import grpc
        self.pb, stub, empty = display._bindings(info["sdk"])
        self.metadata = display._auth(info)
        self.channel = grpc.insecure_channel(
            "127.0.0.1:"+str(info["grpc"]),
            options=[("grpc.enable_http_proxy", 0), ("grpc.enable_retries", 0),
                     ("grpc.max_receive_message_length", 12*1024*1024)])
        self.client = stub(self.channel)
        self.client.getStatus(empty(), metadata=self.metadata, timeout=4)
        if identity != runtime.discovery(profile):
            raise Invalid("L'appareil a changé")
        self.info = info
        self.identity = identity
        return info

    def command(self, data):
        if not isinstance(data, dict):
            raise Invalid("Objet JSON attendu")
        action = data.get("action")
        profile = data.get("profile", "portrait")
        if not isinstance(profile,str) or profile not in runtime.profiles():
            raise Invalid("Profil inconnu")
        if action in ("status", "start", "stop", "view"):
            if action == "stop":
                self.close()
                runtime.stop(profile)
            if action in ("start", "view"):
                info = runtime.start(profile, log=lambda _: None)
            else:
                info = runtime.status(profile)
            result = {k: info[k] for k in PUBLIC}
            if action == "view":
                if self.panel is None or self.panel.poll() is not None:
                    self.panel = sp.Popen([str(Path(sys.executable).with_name("pythonw.exe")),
                        "-B", "-X", "utf8", str(HERE/"app.py"), "--view", "--profile", profile],
                        cwd=HERE, stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL,
                        creationflags=runtime._HIDDEN)
                result["view_pid"] = self.panel.pid
            return result
        if action not in ("tap", "swipe", "frame", "key", "launch", "install"):
            raise Invalid("Action inconnue")
        info = self.attach(profile)
        pb, client, md = self.pb, self.client, self.metadata
        if action == "frame":
            # A single on-demand observation for an operator. The live GUI uses MMAP.
            fmt = pb.ImageFormat(format=pb.ImageFormat.PNG, width=info["width"], height=info["height"])
            image = client.getScreenshot(fmt, metadata=md, timeout=4)
            if (not image.image.startswith(b"\x89PNG\r\n\x1a\n") or
                    struct.unpack(">II", image.image[16:24]) != (info["width"],info["height"])):
                raise Invalid("Image absente ou orientation différente du profil")
            return dict(width=info["width"],height=info["height"],
                        png_base64=base64.b64encode(image.image).decode("ascii"))
        if action == "key":
            key = data.get("key")
            if key not in KEYS:
                raise Invalid("Touche inconnue")
            client.sendKey(pb.KeyboardEvent(key=KEYS[key], eventType=pb.KeyboardEvent.keypress),
                           metadata=md, timeout=2)
            return {"key":key}
        if action in ("tap", "swipe"):
            start = point(data, info)
            end, ms = (start, 0) if action=="tap" else (point(data, info, "2"), number(data,"ms",5000,10))
            def events():
                for xy, down in gesture(start,end,ms):
                    yield pb.InputEvent(touch_event=display.Display._contact(pb,xy,down))
            try:
                client.streamInputEvent(events(), metadata=md, timeout=2+ms/1000)
            except Exception:
                # The original action is never replayed after an ambiguous acknowledgement.
                try:
                    display.Display._send(client,pb,md,end,False)
                except Exception:
                    pass
                raise
            return {"from":start, "to":end, "ms":ms, "delivery":"rpc"}
        if action == "launch":
            pkg = data.get("package")
            if not isinstance(pkg,str) or len(pkg)>200 or not PACKAGE.fullmatch(pkg):
                raise Invalid("Identifiant de paquet Android invalide")
            runtime._require_name(info)
            intent = ["-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER"]
            resolved = runtime._adb(info, "shell", "cmd", "package", "resolve-activity",
                                    "--brief", *intent, "-p", pkg)
            component = resolved.splitlines()[-1].strip() if resolved else ""
            if not re.fullmatch(re.escape(pkg) + r"/\.?[A-Za-z_][A-Za-z_0-9.]*", component):
                raise Invalid("Activité de lancement non identifiée pour cette application")
            result = runtime._adb(info, "shell", "am", "start", "-W", *intent, "-n", component)
            if "Status: ok" not in result.splitlines():
                raise Invalid("Application indisponible ou démarrage non confirmé")
            # ActivityManager can acknowledge an activity before its native code fails.
            time.sleep(2)
            for attempt in range(3):
                windows=runtime._adb(info,"shell","dumpsys","window")
                if any("mCurrentFocus=" in line and " "+pkg+"/" in line for line in windows.splitlines()):
                    return {"package":pkg}
                if attempt<2:
                    time.sleep(.5)
            raise Invalid("Application absente du premier plan après démarrage")
        name=data.get("path")
        if not isinstance(name,str) or not re.match(r"^[A-Za-z]:[\\/]",name) or ":" in name[2:]:
            raise Invalid("Chemin local absolu requis")
        path=Path(name).resolve(strict=True)
        if path.suffix.lower()!=".apk" or path.drive.startswith("\\\\"):
            raise Invalid("Seuls les APK locaux sont acceptés")
        return {"installed":session.install_apk(info,path)}

    def handle(self, data):
        try:
            return dict(ok=True, **self.command(data))
        except Invalid as exc:
            return {"ok":False, "error":str(exc)}
        except Exception as exc:
            self.close()
            # Avoid disclosing auth metadata, local paths and adb output to the host.
            return {"ok":False, "error":"Commande non confirmée. Vérifier le profil et son état.",
                    "kind":type(exc).__name__}


def main():
    ctrl=Control()
    try:
        for line in sys.stdin:
            try:
                data=json.loads(line)
            except (ValueError,RecursionError):
                data=None
            print(json.dumps(ctrl.handle(data),ensure_ascii=True),flush=True)
    finally:
        ctrl.close()


if __name__=="__main__":
    main()
