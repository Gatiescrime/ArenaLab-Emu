"""Mode mono-application, sans ouvrir de bureau ou d'appareil Android."""
import threading
import unittest
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch

import app
from display import Display
from tests import test_view


class Solo(unittest.TestCase):
    def setUp(self):
        test_view.View.setUp(self)
        self.package='org.example.viewer'
        self.info=dict(profile='play',running=True,booted=True,started_here=False,instance_pid=123)
        self.start.return_value=self.info
        self.launch=Mock()
        self.module=Obj(launch=self.launch,is_foreground=Mock(return_value=True))
        self.enterContext(patch.dict('sys.modules',{'single_app':self.module}))
        self.enterContext(patch('app.threading.Thread'))

    def boot(self):
        ui=app.App(self.root,'play',package=self.package)
        run,done,_ = self.work.call_args.args
        done(run())
        self.launch.assert_called_once_with(self.info,self.package)
        self.screen.start.assert_called_once()
        return ui

    def test_cli(self):
        with patch('app.App') as window:
            app.main(['--app',self.package,'--profile','play'])
            window.assert_called_once_with(self.root,'play',package=self.package)
            window.reset_mock()
            app.main(['--app',self.package])
            window.assert_called_once_with(self.root,'play',package=self.package)

    def test_failed_launch_never_opens_video(self):
        self.info['started_here']=True
        self.launch.side_effect=RuntimeError('Paquet absent')
        app.App(self.root,'play',package=self.package)
        run,_,_=self.work.call_args.args
        with self.assertRaisesRegex(RuntimeError,'Paquet absent'):
            run()
        self.display.assert_not_called()
        self.stop.assert_called_once_with('play',expected_pid=123)

    def test_close_releases_existing_device(self):
        ui=self.boot()
        ui.key('home')
        self.screen.key.assert_not_called()
        ui.on_close()
        self.stop.assert_not_called()
        self.screen.close.assert_called_once()
        self.root.destroy.assert_called_once()

    def test_close_owns_only_started_pid(self):
        self.info['started_here']=True
        ui=self.boot()
        ui.on_close()
        stop,done,_=self.work.call_args.args
        done(stop())
        self.stop.assert_called_once_with('play',expected_pid=123)
        self.root.destroy.assert_called_once()

    def test_dismiss_boot_releases_owned_device_without_showing_pixels(self):
        self.info['started_here']=True
        ui=app.App(self.root,'play',package=self.package)
        run,done,_=self.work.call_args.args
        ui.busy=True
        ui.on_close()
        ui.events.put(('done',done,run()))
        ui.tick()
        self.root.after_idle.call_args.args[0]()
        stop,callback,_=self.work.call_args.args
        callback(stop())
        self.stop.assert_called_once_with('play',expected_pid=123)
        self.launch.assert_not_called()
        self.display.assert_not_called()

    def test_restore_waits_for_current_foreground_check(self):
        ui=self.boot()
        event=Obj(widget=self.root)
        ui.visibility(event,False)
        ui.visibility(event,True)
        ui._presence(0,True)
        self.assertTrue(ui._solo_paused)
        self.assertTrue(ui._probe.is_set())
        ui._presence(ui._epoch,True)
        self.assertFalse(ui._solo_paused)
        self.assertEqual([x.args for x in self.screen.set_visible.call_args_list],[(False,),(True,)])
        ui.key('back')
        self.screen.key.assert_called_once_with('back')

    def test_hidden_during_startup_waits_for_confirmed_restoration(self):
        ui=app.App(self.root,'play',package=self.package)
        event=Obj(widget=self.root)
        ui.visibility(event,False)
        run,done,_=self.work.call_args.args
        done(run())
        self.assertEqual(self.screen.method_calls[0].args,(False,))
        self.assertEqual(self.screen.method_calls[1][0],'start')
        ui.visibility(event,True)
        ui.frame()
        self.screen.latest.assert_not_called()
        ui._presence(ui._epoch,True)
        self.screen.set_visible.assert_called_with(True)

    def test_missing_pid_does_not_stop(self):
        self.info['started_here']=True
        self.info.pop('instance_pid')
        ui=self.boot()
        ui.on_close()
        self.stop.assert_not_called()
        self.root.destroy.assert_called_once()

    def test_foreground_loss_masks_then_closes(self):
        ui=self.boot()
        ui._presence(ui._epoch,False)
        self.assertTrue(ui._solo_paused)
        self.root.after_idle.assert_not_called()
        ui._presence(ui._epoch,True)
        self.assertFalse(ui._solo_paused)
        ui._presence(ui._epoch,False)
        ui._presence(ui._epoch,False)
        self.root.after_idle.call_args.args[0]()
        self.screen.close.assert_called_once()
        self.stop.assert_not_called()


class Suspension(unittest.TestCase):
    def test_suspends_stream_only_and_resumes_once(self):
        d=Display(dict(width=720,height=1280,grpc=8560,port=5610),2,1)
        self.addCleanup(d.close)
        d._publish(Obj(format=Obj(width=2,height=1),image=b'abcxyz',timestampUs=0),None)
        d.touch(12,13,True)
        self.assertTrue(d.set_visible(False))
        self.assertIsNone(d.latest())
        self.assertEqual(list(d._events),[('down',(12,13)),('up',(12,13))])
        activated=threading.Event()
        d._read=Mock(side_effect=lambda *args:activated.set())
        with patch('display.os',Obj(name='test')):
            worker=threading.Thread(target=d._video,args=(None,None,None),daemon=True)
            worker.start()
            self.assertFalse(activated.wait(.05))
            d.resize(18,32)
            self.assertTrue(d.set_visible(True))
            self.assertTrue(activated.wait(2))
            worker.join(2)
            self.assertFalse(worker.is_alive())
            self.assertEqual((d.width,d.height),(18,32))
            d._read.assert_called_once()
        self.assertFalse(d.set_visible(True))
