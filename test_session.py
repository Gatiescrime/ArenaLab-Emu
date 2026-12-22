from pathlib import Path
import tempfile,unittest,zipfile,subprocess
from unittest.mock import patch
from session import Viewport,install_apk
import sdk

class Calibration(unittest.TestCase):
    def test_portrait(self):
        v=Viewport.fit(1200,960,1080,1920)
        self.assertEqual((v.left,v.top,v.width,v.height),(330,0,540,960))
        self.assertEqual(v.convert(330,0),(0,0))
        self.assertEqual(v.convert(869,959),(1079,1919))
        self.assertIsNone(v.convert(329,0))
        self.assertIsNone(v.convert(870,959))
        self.assertEqual(v.convert(1000,1080,clamp=True),(1079,1919))

    def test_paysage(self):
        v=Viewport.fit(961,800,1920,1080)
        x,y=v.convert(480,399)
        self.assertLessEqual(abs(x-960),1)
        self.assertLessEqual(abs(y-540),2)
        self.assertIsNone(v.convert(480,0))
        self.assertIsNone(v.convert(480,799))
        self.assertEqual(v.convert(-900,20,clamp=True),(0,0))
        with self.assertRaises(ValueError):Viewport.fit(0,200,1,1)

    def test_apk_isolation(self):
        with tempfile.TemporaryDirectory() as d:
            apk=Path(d)/'app demo.apk'
            apk.write_bytes(b'')
            info=dict(booted=True,running=True,adb=5041,serial='emulator-5610',sdk=d,avd='ArenaLabV1_portrait')
            with patch('session.sp.run') as cmd:
                cmd.return_value=subprocess.CompletedProcess([],0,'other\nOK\n','')
                with self.assertRaises(RuntimeError):install_apk(info,apk)
                self.assertEqual(cmd.call_count,1)
                with self.assertRaises(RuntimeError):install_apk({**info,'adb':1},apk)
                self.assertEqual(cmd.call_count,1)
                cmd.side_effect=[subprocess.CompletedProcess([],0,info['avd']+'\nOK\n',''),
                                 subprocess.CompletedProcess([],0,'Success\n','')]
                self.assertEqual(install_apk(info,apk),apk.name)
                self.assertEqual(cmd.call_args.args[0][-1],str(apk.resolve()))
                self.assertNotIn('-g',cmd.call_args.args[0])

    def test_archive(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for name in ['a/../../out','a/C:/out','a/evil\\test','a/b/../../../out','/foo']:
                with zipfile.ZipFile(root/'a.zip','w') as archive:archive.writestr(name,b'')
                with self.assertRaises(ValueError):sdk.unpack(root/'a.zip',root/'sdk')
                self.assertFalse((root/'sdk').exists())
            with zipfile.ZipFile(root/'a.zip','w') as archive:archive.writestr('folder/source.properties',b'good')
            sdk.unpack(root/'a.zip',root/'sdk')
            self.assertEqual((root/'sdk/source.properties').read_bytes(),b'good')

if __name__=='__main__':unittest.main()
