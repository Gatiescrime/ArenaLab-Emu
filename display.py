"""Affichage interactif du seul AVD local sélectionné. Ne dépend pas de Tk."""
from collections import deque
from contextlib import contextmanager
import importlib
import mmap
import os
from pathlib import Path
import secrets
import sys
import threading
import time

_LOCAL = Path(__file__).resolve().parent / 'local'
_PROTO_LOCK = threading.Lock()
_KEYS = {'back': 'GoBack', 'home': 'GoHome', 'appswitch': 'AppSwitch'}


def _bindings(sdk):
    """Compiler le contrat livré avec le SDK local, dans le cache uniquement."""
    cache = Path(os.environ.get('ARENALAB_PROTO_DIR') or _LOCAL / 'gen').resolve()
    src = Path(sdk) / 'emulator/lib/emulator_controller.proto'
    names = ('emulator_controller_pb2', 'emulator_controller_pb2_grpc')
    with _PROTO_LOCK:
        targets = [cache / (n + '.py') for n in names]
        if not all(p.is_file() for p in targets) or (
                src.is_file() and any(p.stat().st_mtime < src.stat().st_mtime for p in targets)):
            if not src.is_file():
                raise FileNotFoundError('Contrat gRPC du SDK AEMU absent.')
            import grpc_tools
            from grpc_tools import protoc
            cache.mkdir(parents=True, exist_ok=True)
            include = Path(grpc_tools.__file__).parent / '_proto'
            code = protoc.main(['protoc', f'-I{src.parent}', f'-I{include}',
                                f'--python_out={cache}', f'--grpc_python_out={cache}', str(src)])
            if code or not all(p.is_file() for p in targets):
                raise RuntimeError('Échec de compilation du contrat gRPC AEMU.')
            importlib.invalidate_caches()
        sys.path.insert(0, str(cache))
        try:
            pb, rpc = (importlib.import_module(n) for n in names)
            from google.protobuf.empty_pb2 import Empty
            return pb, rpc.EmulatorControllerStub, Empty
        finally:
            sys.path.remove(str(cache))


def _auth(info, directory=None):
    """N’accepter qu’un profil local identifié. Le secret ne quitte jamais le client."""
    if directory is None and info.get('profile'):
        # Le lanceur confirme également le processus du SDK, le disque et les sockets.
        if __package__:
            from .runtime import discovery
        else:
            from runtime import discovery
        records = [discovery(info['profile'])]
    else:
        directory = directory or Path(os.environ['LOCALAPPDATA']) / 'Temp/avd/running'
        records = directory.glob('pid_*.ini')
    matches = []
    port = str(info['port'])
    for f in records:
        try:
            pairs = dict(s.split('=', 1) for s in f.read_text(encoding='utf-8-sig').splitlines() if '=' in s)
        except (OSError, UnicodeError):
            continue
        if pairs.get('avd.id') != info['avd'] or pairs.get('grpc.port') != str(info['grpc']):
            continue
        if pairs.get('port.serial') not in (port, 'emulator-' + port):
            continue
        token = pairs.get('grpc.token', '')
        if token and all(32 < ord(c) < 127 for c in token):
            matches.append(token)
    if len(matches) != 1:
        raise RuntimeError('Profil AEMU authentifié absent ou ambigu.')
    return (('authorization', 'Bearer ' + matches[0]),)


@contextmanager
def _mapping(size):
    name = 'ArenaLab_' + secrets.token_hex(16)
    with mmap.mmap(-1, size, tagname='SHM_' + name) as buf:
        yield name, buf


class Display:
    """Un flux sans historique d’images et un doigt piloté par l’utilisateur."""

    def __init__(self, info: dict, width: int, height: int):
        self.info = dict(info)
        self.width, self.height = width, height
        self.native = (int(info['width']), int(info['height']))
        if min(width, height, *self.native) < 1 or width * height > 16_777_216:
            raise ValueError('Dimensions de rendu hors limites.')
        if any(not 1 <= int(info[k]) <= 65535 for k in ('grpc', 'port')):
            raise ValueError('Port AEMU incorrect.')
        self.error = ''
        self.transport = 'Connexion'
        self._cv = threading.Condition()
        self._stop = False
        self._worker = self._stream = None
        self._events = deque()
        self._times = deque(maxlen=256)
        self._last = self._down = None
        self._sequence = 0

    def start(self):
        with self._cv:
            if self._worker is None and not self._stop:
                self._worker = threading.Thread(target=self._run, name='AEMU-écran', daemon=True)
                self._worker.start()
        return self

    def latest(self):
        with self._cv:
            if self._last is None:
                return None
            seq, width, height, rgb, t = self._last
        return seq, width, height, rgb, max(0., (time.monotonic() - t) * 1000)

    @property
    def fps(self):
        with self._cv:
            if len(self._times) < 2 or time.monotonic() - self._times[-1] > 1:
                return 0.
            dt = self._times[-1] - self._times[0]
            return (len(self._times) - 1) / dt if dt > 0 else 0.

    def touch(self, x: int, y: int, pressed: bool):
        """Coordonnées Android natives. Seuls les déplacements contigus sont fusionnés."""
        with self._cv:
            if self._stop or self._last is None or (not pressed and self._down is None):
                return False
            if pressed and self._down is None and len(self._events) >= 60:
                return False
            w, h = self.native
            pos = (min(w-1, max(0, int(x))), min(h-1, max(0, int(y))))
            op = ('move' if self._down is not None else 'down') if pressed else 'up'
            if op == 'move' and self._events and self._events[-1][0] == 'move':
                self._events.pop()
            self._events.append((op, pos))
            self._down = pos if pressed else None
            self._cv.notify_all()
            return True

    def key(self, name: str):
        with self._cv:
            if self._stop or self._last is None or name not in _KEYS or len(self._events) >= 60:
                return False
            self._events.append(('key', _KEYS[name]))
            self._cv.notify_all()
            return True

    def _inputs(self, client, pb, metadata):
        held = None
        try:
            while True:
                with self._cv:
                    self._cv.wait_for(lambda: self._events or self._stop)
                    if self._stop:
                        break
                    op, data = self._events.popleft()
                if op == 'key':
                    event = pb.KeyboardEvent(key=data, eventType=pb.KeyboardEvent.keypress)
                    client.sendKey(event, metadata=metadata, timeout=.6)
                else:
                    if op != 'up':
                        held = data
                    self._send(client, pb, metadata, data, op != 'up')
                    if op == 'up':
                        held = None
        except Exception:
            self._halt('Transmission des commandes Android interrompue.')
        finally:
            # La fermeture d’un flux gRPC ne relève pas le doigt dans Android.
            if held is not None:
                try:
                    self._send(client, pb, metadata, held, False)
                except Exception:
                    if not self.error:
                        self.error = 'Fin du contact Android non confirmée.'

    @staticmethod
    def _send(client, pb, metadata, point, pressed):
        finger = pb.Touch(x=point[0], y=point[1], identifier=0, pressure=512 if pressed else 0)
        client.sendTouch(pb.TouchEvent(touches=[finger]), metadata=metadata, timeout=.6)

    def _publish(self, reply, buf):
        width, height = reply.format.width, reply.format.height
        if width == 0 or height == 0:
            return
        n = width * height * 3
        if n > self.width * self.height * 3:
            raise ValueError('Taille de trame inattendue.')
        if buf is not None and reply.image:
            raise ValueError('Transport MMAP non accepté.')
        # Copie immuable avant la prochaine notification et avant remise à Tk.
        rgb = bytes(buf[:n]) if buf is not None else reply.image
        if len(rgb) != n:
            raise ValueError('Trame RGB incomplète.')
        now = time.monotonic()
        age = (time.time_ns() // 1000 - reply.timestampUs) / 1e6 if reply.timestampUs else 0.
        with self._cv:
            if self._stop:
                return
            self._sequence += 1
            self.transport = 'MMAP' if buf is not None else 'gRPC'
            self._last = self._sequence, width, height, rgb, now - max(age, 0.)
            self._times.append(now)
            while self._times and now - self._times[0] > 1:
                self._times.popleft()

    def _read(self, client, pb, metadata, name=None, buf=None):
        fmt = pb.ImageFormat(format=pb.ImageFormat.RGB888, width=self.width, height=self.height)
        if buf is not None:
            fmt.transport.channel = pb.ImageTransport.MMAP
            fmt.transport.handle = name
        stream = client.streamScreenshot(fmt, metadata=metadata)
        with self._cv:
            if self._stop:
                stream.cancel()
                return
            self._stream = stream
        try:
            for reply in stream:
                if self._stop:
                    return
                self._publish(reply, buf)
            if not self._stop:
                raise RuntimeError('Flux AEMU fermé.')
        finally:
            stream.cancel()
            with self._cv:
                self._stream = None

    def _video(self, client, pb, metadata):
        if os.name == 'nt':
            try:
                with _mapping(self.width * self.height * 3) as (name, buf):
                    self._read(client, pb, metadata, name, buf)
                    return
            except Exception:
                # Si le serveur ou le système refuse la mémoire partagée, redemander
                # explicitement les pixels inline. Même adresse et authentification.
                if self._stop:
                    return
        if not self._stop:
            self._read(client, pb, metadata)

    def _run(self):
        stage = 'Serveur AEMU authentifié indisponible.'
        try:
            if not self.info.get('running'):
                raise RuntimeError()
            metadata = _auth(self.info)
            stage = 'Contrat gRPC Android introuvable. Vérifier le SDK et grpcio-tools.'
            import grpc
            pb, Controller, Empty = _bindings(self.info['sdk'])
            if self._stop:
                return
            stage = 'Accès au serveur gRPC local refusé ou indisponible.'
            options = [('grpc.enable_http_proxy', 0),
                       ('grpc.max_receive_message_length', self.width * self.height * 3 + 65536)]
            with grpc.insecure_channel('127.0.0.1:' + str(int(self.info['grpc'])), options=options) as channel:
                client = Controller(channel)
                client.getStatus(Empty(), metadata=metadata, timeout=3)
                if self._stop:
                    return
                stage = 'Rendu RGB AEMU interrompu.'
                sender = threading.Thread(target=self._inputs, args=(client, pb, metadata),
                                          name='AEMU-entrées', daemon=True)
                sender.start()
                try:
                    self._video(client, pb, metadata)
                finally:
                    self._halt(stage)
                    sender.join(1.4)
        except Exception:
            # Ne jamais exposer le contenu des métadonnées AEMU dans une erreur.
            self._halt(stage)

    def _halt(self, error=''):
        with self._cv:
            if not self._stop:
                self.error = error
            self._stop = True
            self._last = self._down = None
            self._times.clear()
            self._events.clear()
            self._cv.notify_all()
            active = self._stream
        if active is not None:
            active.cancel()

    def close(self):
        self._halt()
        if self._worker and self._worker is not threading.current_thread():
            self._worker.join(1.6)
