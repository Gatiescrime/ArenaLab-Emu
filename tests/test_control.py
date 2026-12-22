from unittest import TestCase
from unittest.mock import patch, Mock
import base64

import control
import runtime


class ClientTests(TestCase):
    def setUp(self):
        ctrl = self.ctrl = control.Control()
        ctrl.info = {"width": 1080, "height": 1920}
        ctrl.attach = Mock(return_value=ctrl.info)
        ctrl.client, ctrl.pb, ctrl.metadata = Mock(), Mock(), ()
        ctrl.pb.Touch.side_effect = ctrl.pb.TouchEvent.side_effect = lambda **kw: kw
        ctrl.pb.InputEvent.side_effect = lambda **kw: kw
        self.commands = []
        ctrl.client.streamInputEvent.side_effect = lambda ev, **kw: self.commands.extend(ev)

    def test_native_edges_and_ordered_release(self):
        result = self.ctrl.handle(dict(action="tap", x=1079, y=1919))
        self.assertTrue(result["ok"])
        touches = [ev["touch_event"]["touches"][0] for ev in self.commands]
        self.assertEqual([t["pressure"] for t in touches], [512, 0])
        self.assertEqual([(t["x"], t["y"]) for t in touches], [(1079, 1919)] * 2)

    def test_no_out_of_bounds_or_incomplete_touches(self):
        for x in (1080, -1, True, 0.1, "1"):
            self.assertFalse(self.ctrl.handle(dict(action="tap", x=x, y=0))["ok"])
        self.assertFalse(self.ctrl.handle(dict(action="swipe", x=0, y=0, ms=80))["ok"])
        self.assertEqual(self.commands, [])

    def test_swipe(self):
        result = self.ctrl.handle(dict(action="swipe", x=0, y=0, x2=20, y2=440, ms=30))
        self.assertTrue(result["ok"])
        touches = [ev["touch_event"]["touches"][0] for ev in self.commands]
        self.assertEqual((touches[-1]["x"], touches[-1]["y"], touches[-1]["pressure"]), (20, 440, 0))
        self.assertEqual([t["y"] for t in touches], sorted(t["y"] for t in touches))

    def test_no_command_or_input_injection(self):
        with patch.object(runtime, "_adb") as api:
            for cmd in [dict(action="shell"),dict(action="launch",package="a.b; other"),
                        dict(action="install",path=r"\\host\share\file.apk"),
                        dict(action="key",key="anything"),dict(profile="../",action="start")]:
                self.assertFalse(self.ctrl.handle(cmd)["ok"])
            api.assert_not_called()

    def test_rpc_failure_cannot_replay_or_disclose(self):
        stub = self.ctrl.client
        stub.streamInputEvent.side_effect = RuntimeError("private_rpc_metadata")
        failure = self.ctrl.handle(dict(action="tap", x=0, y=0))
        self.assertFalse(failure["ok"])
        self.assertNotIn("private_rpc_metadata", str(failure))
        stub.streamInputEvent.assert_called_once()
        stub.sendTouch.assert_called_once()
        self.assertEqual(stub.sendTouch.call_args.args[0]["touches"][0]["pressure"],0)

    def test_frame(self):
        png = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + control.struct.pack(">II",1080,1920)
        self.ctrl.client.getScreenshot.return_value.image = png
        self.assertEqual(base64.b64decode(self.ctrl.handle({"action":"frame"})["png_base64"]),png)
        self.ctrl.client.getScreenshot.return_value.image = b""
        self.assertFalse(self.ctrl.handle({"action":"frame"})["ok"])


    def test_explicit_activity(self):
        item = {"action":"launch", "package":"lab.calibration"}
        with patch.object(runtime, "_require_name"), patch.object(runtime, "_adb") as adb:
            adb.side_effect = ["priority=0\nlab.calibration/.Activity", "Status: ok", "mCurrentFocus=Window{u0 lab.calibration/.Activity}"]
            self.assertTrue(self.ctrl.handle(item)["ok"])
            self.assertEqual(adb.call_args_list[1].args[-2:], ("-n", "lab.calibration/.Activity"))
            for answer in ("other.app/.Activity","lab.calibration/.Activity;exit",""):
                adb.side_effect = [answer]
                self.assertFalse(self.ctrl.handle(item)["ok"])
