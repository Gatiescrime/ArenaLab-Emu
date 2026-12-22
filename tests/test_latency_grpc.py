"""Essai de bout en bout avec un faux serveur local, sans Android ni bureau."""
from concurrent.futures import ThreadPoolExecutor
import mmap
import os
from pathlib import Path
from queue import Queue
import sys
import time
import unittest
from unittest.mock import patch

import grpc
from google.protobuf.empty_pb2 import Empty

from display import Display


CACHE = Path(__file__).resolve().parents[1] / 'local/gen'
READY = os.name == 'nt' and all((CACHE / filename).is_file() for filename in (
    'emulator_controller_pb2.py', 'emulator_controller_pb2_grpc.py'))


@unittest.skipUnless(READY, 'Nécessite Windows et les liaisons gRPC générées au premier lancement.')
class Loopback(unittest.TestCase):
    def exercise(self, shared):
        with patch.object(sys, 'path', [str(CACHE), *sys.path]):
            import emulator_controller_pb2 as pb
            import emulator_controller_pb2_grpc as rpc

        received = Queue()
        handles = set()

        class Sink(rpc.EmulatorControllerServicer):
            def getStatus(self, request, context):
                return pb.EmulatorStatus()

            def streamInputEvent(self, messages, context):
                for event in messages:
                    if event.HasField('key_event'):
                        received.put(event.key_event.key)
                    else:
                        finger = event.touch_event.touches[0]
                        received.put((finger.x, finger.y, finger.pressure))
                return Empty()

            def streamScreenshot(self, fmt, context):
                rgb = b'abc' * (fmt.width * fmt.height)
                if fmt.transport.channel == pb.ImageTransport.MMAP:
                    if not shared:
                        context.abort(grpc.StatusCode.INVALID_ARGUMENT, 'MMAP refusé')
                    name = fmt.transport.handle
                    handles.add(name)
                    with mmap.mmap(-1, len(rgb), tagname='SHM_' + name) as buf:
                        buf[:] = rgb
                    rgb = b''
                yield pb.Image(format=fmt, image=rgb, timestampUs=time.time_ns()//1000)
                while context.is_active():
                    time.sleep(.005)

        with ThreadPoolExecutor(5) as pool:
            server = grpc.server(pool)
            rpc.add_EmulatorControllerServicer_to_server(Sink(), server)
            port = server.add_insecure_port('127.0.0.1:0')
            self.assertGreater(port, 0)
            info = dict(width=1080, height=1920, port=5610, grpc=port, running=True, sdk='fake')
            d = Display(info, 414, 736)
            server.start()
            try:
                with patch('display._auth', return_value=()), \
                        patch('display._bindings', return_value=(pb, rpc.EmulatorControllerStub, Empty)), \
                        patch.dict(os.environ, ARENALAB_UNARY_INPUT='0'):
                    d.start()
                    for i,(w,h) in enumerate([(414,736), (540,960), (405,720), (736,414)]):
                        if i:
                            self.assertTrue(d.resize(w,h))
                        end = time.monotonic()+5
                        while time.monotonic()<end:
                            frame = d.latest()
                            if frame and frame[0]==i+1:
                                break
                            time.sleep(.001)
                        self.assertIsNotNone(frame, d.error)
                        self.assertEqual(frame[:3], (i+1,w,h))
                        # Éviter un diff de plusieurs millions de caractères.
                        self.assertTrue(frame[3] == b'abc'*(w*h))
                        self.assertTrue(d.touch(300,600,True))
                        self.assertEqual(received.get(timeout=5), (300,600,512))
                        self.assertTrue(d.touch(300,600,False))
                        self.assertEqual(received.get(timeout=5), (300,600,0))
                        self.assertTrue(d.key('home'))
                        self.assertEqual(received.get(timeout=5), 'GoHome')
                    self.assertTrue(d.touch(20,30,True))
                    self.assertEqual(received.get(timeout=5), (20,30,512))
                    d.close()
                    self.assertEqual(received.get(timeout=5), (20,30,0))
            finally:
                d.close()
                server.stop(0).wait(5)
            self.assertEqual(d.transport, 'MMAP' if shared else 'gRPC')
            self.assertEqual(len(handles), 4 if shared else 0)
            self.assertEqual(d.error, '')
            self.assertFalse(d._worker.is_alive())
            self.assertTrue(received.empty())

    def test_win32_mapping(self):
        self.exercise(True)

    def test_inline_fallback(self):
        self.exercise(False)


if __name__ == '__main__':
    unittest.main()
