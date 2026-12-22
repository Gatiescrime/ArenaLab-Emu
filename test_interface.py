"""Contrôle du rendu Tk à l’aide de trames synthétiques, sans lancer Android."""
import time
from types import SimpleNamespace
from unittest.mock import patch,Mock
import unittest
import app,runtime


class Interface(unittest.TestCase):
    def test_trois_formats(self):
        root=app.tk.Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        root.attributes('-alpha',0)
        root.geometry('1024x760+0+0')
        with patch.object(runtime,'status',return_value={'running':False}):
            ui=app.App(root)
            root.deiconify()
            end=time.monotonic()+10
            while (ui.busy or ui.canvas.winfo_width()<30) and time.monotonic()<end:
                root.update()
                time.sleep(.02)
            self.assertFalse(ui.busy)
        for profile,info in runtime.profiles().items():
            ui.select(profile)
            root.update()
            stream=Mock(fps=60.0,transport='Essai',error='')
            w,h=info['width']//10,info['height']//10
            stream.latest.return_value=(1,w,h,bytes([13,147,147])*(w*h),21.)
            with patch.object(app,'Display',return_value=stream):
                ui.attach(info)
                ui.frame()
                root.update()
                v=ui.viewport
                self.assertEqual((ui.pic.width(),ui.pic.height()),(v.width,v.height))
                event=SimpleNamespace(x=v.left+v.width//2,y=v.top+v.height//2)
                ui.press(event)
                ui.release(event)
                self.assertEqual(stream.touch.call_count,2)
                x,y,pressed=stream.touch.call_args.args
                self.assertFalse(pressed)
                self.assertLessEqual(abs(x-info['width']//2),2)
                self.assertLessEqual(abs(y-info['height']//2),2)
                ui.key('home')
                stream.key.assert_called_once_with('home')
                ui.detach()
                ui.stopped(None)

if __name__=='__main__':unittest.main()
