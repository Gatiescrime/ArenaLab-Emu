"""Tests hors ligne du chemin court. Aucun appareil ni fenêtre Tk."""
from contextlib import nullcontext
import queue
import threading
import unittest
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch

import grpc

import app
from display import Display
from session import Viewport

INFO = dict(grpc=8560, port=5610, width=1080, height=1920)
META = (('authorization', 'Bearer demo'),)


class Keyboard(Obj):
    keypress = 2


PB = Obj(KeyboardEvent=Keyboard, Touch=Obj, TouchEvent=Obj, InputEvent=Obj)


class Screen(unittest.TestCase):
    def setUp(self):
        self.d = Display(INFO, 2, 1)
        self.addCleanup(self.d.close)
        self.d._publish(Obj(format=Obj(width=2, height=1), image=b'abcdef', timestampUs=0), None)

    def test_resize_restarts_only_video(self):
        calls = []

        def read(client, pb, metadata, name, buf):
            calls.append((name, self.d.width, self.d.height))
            if len(calls)==1:
                self.d._stream = Mock()
                self.assertFalse(self.d.resize(2, 1))
                self.assertTrue(self.d.resize(9, 16))
                self.d._stream.cancel.assert_called_once()
                self.d.resize(18, 32)
                self.d._stream = None
                raise RuntimeError('interruption pour adaptation')
            self.assertTrue(self.d.key('home'))

        self.d._read = read
        with patch('display.os', Obj(name='nt')), patch('display._mapping') as mm:
            mm.return_value.__enter__.return_value = ('m', b'')
            mm.return_value.__exit__.return_value = False
            self.d._video(None, PB, META)
        self.assertEqual(calls, [('m', 2, 1), ('m', 18, 32)])
        self.assertEqual([x.args[0] for x in mm.call_args_list], [6, 18*32*3])
        self.assertEqual(self.d.latest()[:4], (1, 2, 1, b'abcdef'))
        for size in [(1, 0), (9999, 9999)]:
            with self.assertRaises(ValueError):
                self.d.resize(*size)

    def test_order_and_explicit_lift_on_close(self):
        events = []
        client = Mock()

        def stream(messages, metadata):
            self.assertEqual(metadata, META)
            for msg in messages:
                events.append(msg)
                if len(events)==3:
                    self.d.close()

        client.streamInputEvent.side_effect = stream
        self.d.touch(100, 200, True)
        self.d.touch(101, 201, True)
        self.d.touch(102, 202, True)
        self.d.key('home')
        with patch.dict('os.environ', ARENALAB_UNARY_INPUT='0'):
            self.d._inputs(client, PB, META)
        self.assertEqual(self.d.input_transport, 'streamInputEvent')
        self.assertEqual(events[2].key_event.key, 'GoHome')
        fingers = [m.touch_event.touches[0] for m in events if hasattr(m, 'touch_event')]
        self.assertEqual([(t.x,t.y,t.pressure) for t in fingers],
                         [(100,200,512), (102,202,512), (102,202,0)])
        self.assertEqual(self.d.error, '')
        client.sendTouch.assert_not_called()

    def test_unimplemented_before_first_event(self):
        class Missing(grpc.RpcError):
            def code(self):
                return grpc.StatusCode.UNIMPLEMENTED

        self.d.key('back')
        client = Mock()
        client.streamInputEvent.side_effect = Missing()
        client.sendKey.side_effect = lambda *a, **k: self.d.close()
        with patch.dict('os.environ', ARENALAB_UNARY_INPUT='0'):
            self.d._inputs(client, PB, META)
        self.assertEqual(self.d.input_transport, 'sendTouch')
        self.assertEqual(client.sendKey.call_args.args[0].key, 'GoBack')
        self.assertEqual(self.d.error, '')

    def test_transport_error_releases_without_replaying(self):
        client = Mock()

        def fail(messages, metadata):
            next(messages)
            raise OSError('erreur locale')

        client.streamInputEvent.side_effect = fail
        self.d.touch(10, 20, True)
        self.d.touch(10, 20, False)
        with patch.dict('os.environ', ARENALAB_UNARY_INPUT='0'):
            self.d._inputs(client, PB, META)
        client.sendTouch.assert_called_once()
        self.assertEqual(client.sendTouch.call_args.args[0].touches[0].pressure, 0)
        self.assertTrue(self.d.error)


class VideoFormat(Obj):
    RGB888 = 2

    def __init__(self, **kw):
        super().__init__(transport=Obj(), **kw)


class FirstImage(unittest.TestCase):
    def setUp(self):
        self.d = Display(INFO, 2, 1)
        self.addCleanup(self.d.close)

    def exercise(self, first, second):
        client = Mock()
        pb = Obj(ImageFormat=VideoFormat, ImageTransport=Obj(MMAP=1))
        client.streamScreenshot.side_effect = [first, second]
        with patch('display.os', Obj(name='nt')), patch('display._FIRST_FRAME_SECONDS',.03), \
                patch('display._mapping', return_value=nullcontext(('map', b'abcdef'))):
            self.d._video(client, pb, META)
        self.assertEqual(client.streamScreenshot.call_count, 2)
        return [getattr(c.args[0].transport, 'channel', 0) for c in client.streamScreenshot.call_args_list]

    class Stream:
        def __init__(self, body):
            self.cancelled = threading.Event()
            self.body = body

        def cancel(self):
            self.cancelled.set()

        def __iter__(self):
            yield from self.body(self.cancelled)

    def stalled(self, cancelled):
        yield Obj(format=Obj(width=0, height=0), image=b'', timestampUs=0)
        self.assertTrue(cancelled.wait(2))
        # Un paquet en transit arrive après l’annulation de la requête.
        yield Obj(format=Obj(width=2, height=1), image=b'', timestampUs=0)

    def test_expiry_falls_back_once_and_static_screen_survives(self):
        def valid(cancelled):
            yield Obj(format=Obj(width=2, height=1), image=b'123456', timestampUs=0)
            self.assertFalse(cancelled.wait(.1))
            self.assertEqual(self.d.latest()[:4], (1, 2, 1, b'123456'))
            self.assertEqual(self.d.transport, 'gRPC')
            self.d.close()

        channels = self.exercise(self.Stream(self.stalled), self.Stream(valid))
        self.assertEqual(channels, [1, 0])
        self.assertEqual(self.d.error, '')

    def test_both_channels_silent(self):
        channels = self.exercise(self.Stream(self.stalled), self.Stream(self.stalled))
        self.assertEqual(channels, [1, 0])
        self.assertIsNone(self.d.latest())
        self.assertIn('première image', self.d.error)

    def test_resize_before_first_frame_keeps_mmap(self):
        def resize(cancelled):
            self.d.resize(1,1)
            self.assertTrue(cancelled.is_set())
            yield Obj(format=Obj(width=2,height=1), image=b'', timestampUs=0)

        def valid(cancelled):
            yield Obj(format=Obj(width=1,height=1), image=b'', timestampUs=0)
            self.assertFalse(cancelled.wait(.1))
            self.assertEqual(self.d.latest()[:4], (1, 1, 1, b'abc'))
            self.d.close()

        channels = self.exercise(self.Stream(resize), self.Stream(valid))
        self.assertEqual(channels, [1, 1])
        self.assertEqual(self.d.error, '')


class Surface:
    def __init__(self, im, master):
        self.size = im.size
        self.updates = 0

    def paste(self, im):
        assert self.size == im.size
        self.updates += 1

    def width(self):
        return self.size[0]

    def height(self):
        return self.size[1]


class Window(unittest.TestCase):
    def setUp(self):
        self.ui = ui = app.App.__new__(app.App)
        ui.info = INFO
        from app import RenderBudget
        ui.budget = RenderBudget()
        ui.canvas = Mock()
        ui.canvas.winfo_width.return_value = 205
        ui.canvas.winfo_height.return_value = 169
        ui.screen = Mock(error='', fps=60., transport='MMAP')
        ui.stats = Mock()
        ui.transfer = Mock()
        ui._stats_due = ui._active_until = 0.
        ui.viewport = ui._resize_due = ui._back_pic = ui.pic = ui.last_seq = None
        ui.img = 1
        ui.pressed = None
        ui.busy = False
        ui.events = queue.SimpleQueue()
        ui.root = Mock()

    def test_request_fits_profiles_without_stretch(self):
        for nw,nh in [(1080,1920), (1920,1080), (720,1280)]:
            for w,h in [(837,740),(819,960),(960,810)]:
                x,y = Viewport.stream_size(w,h,nw,nh)
                self.assertLessEqual(max(x,y),960)
                self.assertEqual(x*nh,y*nw)
                v = Viewport.for_frame(w,h,nw,nh,x,y)
                self.assertEqual((v.width,v.height),(x,y))
                self.assertEqual(v.convert(v.left,v.top),(0,0))
                self.assertEqual(v.convert(v.left+x-1,v.top+y-1),(nw-1,nh-1))
        self.assertEqual(Viewport.stream_size(1920,1080,1080,1920),(540,960))
        self.assertEqual(Viewport.stream_size(0,0,1080,1920),(540,960))
        self.assertEqual(Viewport.for_frame(2000,1500,1080,1920,540,960).height,1500)

    def test_latest_frame_double_buffer_and_cadence(self):
        ui = self.ui
        with patch('app.time', Obj(monotonic=lambda: 1.)), \
                patch('app.ImageTk.PhotoImage', side_effect=Surface) as photo, \
                patch('app.Image.Image.resize', side_effect=AssertionError('mise à l’échelle inutile')):
            for seq in [3,3,7,10,11]:
                ui.screen.latest.return_value = (seq,90,160,b'abc'*(90*160),5.)
                ui.tick()
            self.assertEqual(photo.call_count,2)
            self.assertEqual(ui.canvas.itemconfigure.call_count,4)
            self.assertEqual(ui.canvas.coords.call_count,1)
            self.assertEqual(ui.pic.updates,1)
            self.assertEqual(ui._back_pic.updates,1)
            self.assertEqual(ui.last_seq,11)
            ui.stats.configure.assert_called_once()
            self.assertEqual(ui.root.after.call_args.args[0],1)
        with patch('app.time', Obj(monotonic=lambda: 2.)):
            ui.tick()
            self.assertEqual(ui.root.after.call_args.args[0],12)
            self.assertEqual(ui.stats.configure.call_count,2)
        ui.screen.touch.return_value = False
        ui.press(Obj(x=ui.viewport.left,y=ui.viewport.top))
        self.assertIsNone(ui.pressed)

    def test_resize_is_debounced(self):
        ui = self.ui
        ui.screen.latest.return_value = None
        with patch('app.time', Obj(monotonic=lambda: 1.)):
            ui.redraw()
            ui.redraw()
            ui.frame()
            ui.screen.resize.assert_not_called()
        with patch('app.time', Obj(monotonic=lambda: 1.3)):
            ui.frame()
            ui.frame()
            ui.screen.resize.assert_called_once_with(90,160)


if __name__ == '__main__':
    unittest.main()
