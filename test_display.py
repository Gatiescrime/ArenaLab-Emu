"""Tests hors ligne du lecteur et des entrées. Aucun émulateur ni SDK requis."""
from contextlib import nullcontext
import sys
import threading
import time
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

import display


INFO = dict(avd='Demo', grpc=8560, port=5610, running=True, width=1080, height=1920, sdk='fake')
META = (('authorization', 'Bearer demo'),)


def frame(raw=b'abcdef', width=2, height=1):
    return Obj(format=Obj(width=width, height=height), image=raw, timestampUs=time.time_ns() // 1000)


class Keyboard(Obj):
    keypress = 2


class Format(Obj):
    RGB888 = 2

    def __init__(self, **kw):
        super().__init__(transport=Obj(), **kw)


PB = Obj(KeyboardEvent=Keyboard, Touch=Obj, TouchEvent=Obj, ImageFormat=Format, ImageTransport=Obj(MMAP=1))


class Reader(unittest.TestCase):
    def setUp(self):
        self.d = display.Display(INFO, 2, 1)
        self.addCleanup(self.d.close)

    def test_exact_profile_and_port(self):
        def ad(name='Demo', grpc=8560, port=5610, token='demo'):
            return Mock(read_text=Mock(return_value=(
                f'avd.id={name}\ngrpc.port={grpc}\nport.serial={port}\ngrpc.token={token}')))
        folder = Mock()
        folder.glob.return_value = [ad('Other'), ad(grpc=8561), ad(port=5611), ad(token=''), ad()]
        self.assertEqual(display._auth(INFO, folder), META)
        for files in ([], [ad(), ad(token='second')], [ad(token='bad token')]):
            folder.glob.return_value = files
            with self.assertRaises(RuntimeError):
                display._auth(INFO, folder)

    def test_managed_profile_uses_listener_verification(self):
        ini = Mock(read_text=Mock(return_value=(
            'avd.id=Demo\nport.serial=5610\ngrpc.port=8560\ngrpc.token=demo')))
        resolver = Mock(return_value=ini)
        with patch.dict(sys.modules, {'runtime': Obj(discovery=resolver)}):
            self.assertEqual(display._auth(dict(INFO, profile='portrait')), META)
            resolver.assert_called_once_with('portrait')
            resolver.side_effect = RuntimeError('port occupé')
            with self.assertRaises(RuntimeError):
                display._auth(dict(INFO, profile='portrait'))

    def test_input_validation(self):
        for config in (dict(INFO, grpc=0), dict(INFO, port=66536), dict(INFO, height=0)):
            with self.assertRaises(ValueError):
                display.Display(config, 2, 1)
        self.assertFalse(self.d.touch(100, 100, True))
        self.assertFalse(self.d.key('home'))

    def test_latest_rgb_and_age(self):
        self.assertIsNone(self.d.latest())
        self.d._publish(frame(width=0, height=0, raw=b''), None)
        self.assertIsNone(self.d.latest())
        self.d._publish(frame(), None)
        first = self.d.latest()
        self.assertEqual(first[:4], (1, 2, 1, b'abcdef'))
        self.assertGreaterEqual(first[4], 0)
        self.d._publish(frame(b'zyxwvu'), None)
        self.assertEqual(self.d.latest()[:4], (2, 2, 1, b'zyxwvu'))
        self.assertGreater(self.d.fps, 0)
        self.d.close()
        self.assertIsNone(self.d.latest())
        self.assertEqual(self.d.fps, 0)

    def test_shared_copy(self):
        buf = bytearray(b'abcdef')
        self.d._publish(frame(b''), memoryview(buf))
        buf[:] = b'123456'
        self.assertEqual(self.d.latest()[3], b'abcdef')

    def test_bad_frame(self):
        for bad in (frame(b'a'), frame(b'abcde'), frame(b'abcdef', width=3)):
            with self.assertRaises(ValueError):
                self.d._publish(bad, None)
        with self.assertRaises(ValueError):
            self.d._publish(frame(), b'abcdef')
        self.assertIsNone(self.d.latest())

    def test_fallback(self):
        self.d._read = Mock()
        with patch.object(display, 'os', Obj(name='nt')), patch.object(display, '_mapping', side_effect=OSError):
            self.d._video(123, PB, META)
        self.d._read.assert_called_once_with(123, PB, META)

    def test_fallback_after_rpc_failure(self):
        self.d._read = Mock(side_effect=[RuntimeError('défaut de mémoire partagée'), None])
        with patch.object(display, 'os', Obj(name='nt')), patch.object(
                display, '_mapping', return_value=nullcontext(('a', b'abcdef'))):
            self.d._video(123, PB, META)
        self.assertEqual(self.d._read.call_count, 2)
        self.d._read.assert_called_with(123, PB, META)

    def test_manual_input(self):
        self.d._publish(frame(), None)
        self.assertFalse(self.d.touch(1, 1, False))
        self.d.touch(1, 2, True)
        self.d.touch(3, 4, True)
        self.d.touch(5, 6, True)
        self.d.touch(-5, 3000, False)
        self.assertFalse(self.d.key('unused'))
        for name in ('back', 'home', 'appswitch'):
            self.assertTrue(self.d.key(name))
        client = Mock()
        client.sendKey.side_effect = lambda v, **k: self.d.close() if v.key == 'AppSwitch' else None
        self.d._inputs(client, PB, META)
        touches = [c.args[0].touches[0] for c in client.sendTouch.call_args_list]
        self.assertEqual([(t.x,t.y,t.pressure) for t in touches],
                         [(1,2,512), (5,6,512), (0,1919,0)])
        self.assertEqual({t.identifier for t in touches}, {0})
        self.assertEqual([(c.args[0].key,c.args[0].eventType) for c in client.sendKey.call_args_list],
                         [('GoBack',2), ('GoHome',2), ('AppSwitch',2)])
        for call in client.sendTouch.call_args_list + client.sendKey.call_args_list:
            self.assertEqual(call.kwargs['metadata'], META)

    def test_close_releases_pressed_finger(self):
        self.d._publish(frame(), None)
        self.d.touch(75, 110, True)
        client = Mock()
        client.sendTouch.side_effect = lambda *a, **k: self.d.close()
        self.d._inputs(client, PB, META)
        self.assertEqual([x.args[0].touches[0].pressure for x in client.sendTouch.call_args_list], [512, 0])

    def test_local_authenticated_lifecycle(self):
        arrived, stopped = threading.Event(), threading.Event()

        class Stream:
            def __iter__(self):
                yield frame()
                arrived.set()
                stopped.wait(2)

            def cancel(self):
                stopped.set()

        fake = Mock()
        fake.insecure_channel.return_value = nullcontext('local')
        client = Mock()
        client.streamScreenshot.return_value = Stream()
        with patch.dict(sys.modules, {'grpc': fake}), patch.object(display, '_auth', return_value=META), \
                patch.object(display, '_bindings', return_value=(PB,lambda _: client,Obj)), \
                patch.object(display, '_mapping', side_effect=OSError):
            self.d.start().start()
            self.assertTrue(arrived.wait(1))
            self.assertEqual(self.d.transport,'gRPC')
            self.assertEqual(self.d.latest()[3],b'abcdef')
            self.d.close()
            self.assertFalse(self.d._worker.is_alive())
            self.assertTrue(stopped.is_set())
            self.assertEqual(self.d.error,'')
            self.assertEqual(fake.insecure_channel.call_args.args[0], '127.0.0.1:8560')
            self.assertIn(('grpc.enable_http_proxy',0), fake.insecure_channel.call_args.kwargs['options'])
            self.assertEqual(client.getStatus.call_args.kwargs['metadata'],META)
            self.assertEqual(client.streamScreenshot.call_args.kwargs['metadata'],META)

    def test_error_does_not_expose_metadata(self):
        with patch.object(display, '_auth', side_effect=RuntimeError('secret de démonstration')):
            self.d.start()
            self.d._worker.join(1)
            self.assertTrue(self.d.error)
            self.assertNotIn('secret', self.d.error)
            self.assertIsNone(self.d.latest())


if __name__ == '__main__':
    unittest.main()
