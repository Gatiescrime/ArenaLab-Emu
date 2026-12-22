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
_FIRST_FRAME_SECONDS = 5.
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
        self._target = (width, height)
        self._restart = False
        self._suspended = False
        self._pixel_limit = max(width * height, 960 * 960)
        if min(width, height, *self.native) < 1 or width * height > 16_777_216:
            raise ValueError('Dimensions de rendu hors limites.')
        if any(not 1 <= int(info[k]) <= 65535 for k in ('grpc', 'port')):
            raise ValueError('Port AEMU incorrect.')
        self.error = ''
        self.transport = 'Connexion'
        self.input_transport = 'Connexion'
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

    def resize(self, width, height):
        """Modifier uniquement le flux de pixels, en gardant la session et les entrées."""
        if min(width, height) < 1 or width * height > self._pixel_limit:
            raise ValueError('Taille de flux hors limites.')
        with self._cv:
            if self._stop or self._target == (width, height):
                return False
            self._target = (width, height)
            self._restart = True
            active = self._stream
        if active is not None:
            active.cancel()
        return True

    def set_visible(self, visible):
        """Suspendre les pixels sans déconnecter le canal des entrées."""
        with self._cv:
            if self._stop or self._suspended == (not visible):
                return False
            if not visible and self._down is not None:
                self.touch(*self._down, False)
            self._suspended = not visible
            self._restart = True
            self._last = None
            self._times.clear()
            active = self._stream
            self._cv.notify_all()
        if active is not None:
            active.cancel()
        return True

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

    def _stream_inputs(self, client, pb, metadata):
        """Envoyer les gestes en ordre sur une seule requête gRPC persistante."""
        import grpc
        ended = False
        held = last_touch = None
        consumed = False

        def messages():
            # gRPC appelle cet itérateur sur son propre thread.
            nonlocal held, last_touch, consumed
            while True:
                with self._cv:
                    self._cv.wait_for(lambda: self._events or self._stop or ended)
                    if ended:
                        return
                    if self._stop:
                        if held is None:
                            return
                        op, data = 'up', held
                    else:
                        op, data = self._events.popleft()
                    consumed = True
                    if op != 'key':
                        held = data if op != 'up' else None
                        last_touch = data
                if op == 'key':
                    key = pb.KeyboardEvent(key=data, eventType=pb.KeyboardEvent.keypress)
                    yield pb.InputEvent(key_event=key)
                else:
                    yield pb.InputEvent(touch_event=self._contact(pb, data, op != 'up'))

        self.input_transport = 'streamInputEvent'
        try:
            client.streamInputEvent(messages(), metadata=metadata)
            if not self._stop:
                raise RuntimeError('Flux de commandes fermé.')
            return True
        except Exception as exc:
            with self._cv:
                ended = True
                self._cv.notify_all()
            if not consumed and isinstance(exc, grpc.RpcError) and exc.code() == grpc.StatusCode.UNIMPLEMENTED:
                return False
            # Une commande déjà consommée ne doit jamais être rejouée. Une levée
            # explicite est nécessaire même si le serveur coupe le flux en cours.
            if last_touch is not None:
                self._send(client, pb, metadata, last_touch, False)
            raise

    def _inputs(self, client, pb, metadata):
        held = None
        try:
            if (hasattr(pb, 'InputEvent') and hasattr(client, 'streamInputEvent')
                    and os.environ.get('ARENALAB_UNARY_INPUT') != '1'
                    and self._stream_inputs(client, pb, metadata)):
                return
            self.input_transport = 'sendTouch'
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
    def _contact(pb, point, pressed):
        finger = pb.Touch(x=point[0], y=point[1], identifier=0, pressure=512 if pressed else 0)
        return pb.TouchEvent(touches=[finger])

    @staticmethod
    def _send(client, pb, metadata, point, pressed):
        client.sendTouch(Display._contact(pb, point, pressed), metadata=metadata, timeout=.6)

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
            if self._stop or self._restart:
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
            if self._stop or self._restart:
                stream.cancel()
                return
            self._stream = stream
        # Limiter uniquement l'attente de la première image de cet abonnement.
        # Un délai gRPC global interromprait aussi les écrans statiques.
        pending, expired = True, False

        def expire():
            nonlocal expired
            with self._cv:
                if not pending or self._stop or self._restart or self._stream is not stream:
                    return
                expired = True
            stream.cancel()

        timer = threading.Timer(_FIRST_FRAME_SECONDS, expire)
        timer.daemon = True
        timer.start()
        try:
            for reply in stream:
                if self._stop or self._restart:
                    return
                if pending:
                    if not reply.format.width or not reply.format.height:
                        continue
                    with self._cv:
                        if expired:
                            break  # Ignorer toute réponse tardive de l'ancien flux.
                        pending = False
                    timer.cancel()
                self._publish(reply, buf)
            if not self._stop and not self._restart:
                raise RuntimeError('Flux AEMU fermé.')
        finally:
            timer.cancel()
            with self._cv:
                self._stream = None
            stream.cancel()
            if expired and buf is None and not self._restart:
                self._halt('La première image Android n’est pas arrivée dans le délai prévu.')

    def _video(self, client, pb, metadata):
        shared = os.name == 'nt'
        while not self._stop:
            with self._cv:
                self._cv.wait_for(lambda: self._stop or not self._suspended)
                if self._stop:
                    return
                self.width, self.height = self._target
                self._restart = False
            try:
                if shared:
                    with _mapping(self.width * self.height * 3) as (name, buf):
                        self._read(client, pb, metadata, name, buf)
                else:
                    self._read(client, pb, metadata)
                if not self._restart:
                    return
            except Exception:
                if self._stop:
                    return
                if self._restart:
                    continue
                if not shared:
                    raise
                # Le refus de MMAP entraîne un repli sur le même canal authentifié.
                shared = False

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
                       ('grpc.max_receive_message_length', self._pixel_limit * 3 + 65536)]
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
