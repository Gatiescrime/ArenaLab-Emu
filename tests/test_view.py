"""Mode visuel. Le double de Tk ne crée ni fenêtre ni processus Android."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import app


class View(unittest.TestCase):
    def setUp(self):
        def replace(target, **kw):
            swap = patch(target, **kw)
            self.addCleanup(swap.stop)
            return swap.start()

        self.tk = replace('app.tk')
        self.root = self.tk.Tk.return_value
        self.root.winfo_screenwidth.return_value = 1920
        self.root.winfo_screenheight.return_value = 1080
        self.tk.Canvas.return_value.winfo_width.return_value = 416
        self.tk.Canvas.return_value.winfo_height.return_value = 738
        replace('app.runtime._config', return_value={'engine':'sdk'})
        self.work = replace('app.App.work')
        self.stop = replace('app.runtime.stop')
        self.start = replace('app.runtime.start')
        self.probe = replace('app.runtime.discovery')
        self.display = replace('app.Display')
        self.screen = self.display.return_value
        self.screen.error = ''
        self.dialog = replace('app.messagebox.askyesnocancel')

    def make_view(self, profile='portrait'):
        ui = app.App(self.root, profile, view=True)
        self.work.assert_called_once()
        launch, callback, _ = self.work.call_args.args
        self.start.return_value = dict(ui.profiles[profile], running=True, booted=True)
        callback(launch())
        self.start.assert_called_once()
        self.assertEqual(self.start.call_args.args, (profile,))
        self.display.assert_called_once()
        self.screen.start.assert_called_once()
        return ui

    def test_cli_profiles(self):
        with patch('app.App') as window:
            app.main(['--view','--profile','paysage'])
            window.assert_called_once_with(self.root, 'paysage', view=True)
            window.reset_mock()
            app.main([])
            window.assert_called_once_with(self.root, 'portrait', view=False)

    def test_normal_window_keeps_manual_start(self):
        with patch.object(app.App, 'inspect_active') as probe:
            app.App(self.root)
        probe.assert_called_once()
        self.work.assert_not_called()
        self.root.minsize.assert_called_once_with(800,600)

    def test_compact_profile_and_gestures(self):
        ui = self.make_view('compact')
        self.assertIn('Compact', self.root.title.call_args.args[0])
        self.assertIn('SDK Google', self.root.title.call_args.args[0])
        self.root.minsize.assert_called_once_with(360,250)
        ui.viewport = app.Viewport(1,1,414,736,720,1280)
        ui.press(SimpleNamespace(x=1,y=1))
        ui.drag(SimpleNamespace(x=414,y=736))
        ui.on_close()
        self.assertEqual([c.args for c in self.screen.touch.call_args_list],
                         [(0,0,True), (719,1279,True), (719,1279,False)])
        self.dialog.assert_not_called()
        self.stop.assert_not_called()
        self.screen.close.assert_called_once()
        self.root.destroy.assert_called_once()

    def test_explicit_stop_only(self):
        ui = self.make_view('paysage')
        ui.stop_view()
        stop, callback, _ = self.work.call_args.args
        callback(stop())
        self.stop.assert_called_once_with('paysage')
        self.screen.close.assert_called_once()
        self.root.destroy.assert_called_once()

    def test_external_shutdown(self):
        ui = self.make_view()
        self.screen.error = 'Flux interrompu'
        self.root.after.reset_mock()
        ui.frame()
        ui.frame()
        self.root.after.assert_called_once()
        self.probe.side_effect = [True, RuntimeError('Appareil arrêté')]
        self.root.after.call_args.args[1]()
        self.root.destroy.assert_not_called()
        self.root.after.call_args.args[1]()
        self.root.destroy.assert_called_once()
        self.screen.close.assert_called_once()
        self.stop.assert_not_called()

    def test_dismiss_while_booting_does_not_open_a_stream(self):
        ui = app.App(self.root, view=True)
        ui.busy = True
        ui.on_close()
        self.root.withdraw.assert_called_once()
        self.root.destroy.assert_not_called()
        ui.events.put(('done',ui.attach,{}))
        ui.tick()
        self.root.destroy.assert_called_once()
        self.display.assert_not_called()
        self.stop.assert_not_called()


if __name__ == '__main__':
    unittest.main()
