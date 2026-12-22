import unittest
from unittest.mock import patch

import runtime
import single_app as solo


class SingleAppTests(unittest.TestCase):
    def test_acknowledged_crash_is_not_success(self):
        lost = "mCurrentFocus=Window{u0 other.app/.Main}"
        with patch.object(runtime, "_require_name"), patch.object(solo.time, "sleep"), \
             patch.object(runtime, "_adb", side_effect=[
                 "com.example/.Main", "Status: ok", lost, lost, lost]):
            with self.assertRaisesRegex(RuntimeError, "premier plan"):
                solo.launch({}, "com.example")

    def test_focus_must_match_exactly(self):
        with patch.object(runtime, "_adb", return_value="mCurrentFocus=Window{u0 other.com.example/.Main}"):
            self.assertFalse(solo.is_foreground({}, "com.example"))

    def test_wrong_instance_and_unsafe_input_never_touch_android(self):
        with patch.object(runtime, "_listeners", return_value={runtime._GRPC: 799}), \
             patch.object(runtime, "_adb") as adb:
            with self.assertRaises(RuntimeError):
                solo.launch({"instance_pid": 721}, "com.example")
            with self.assertRaises(RuntimeError):
                solo.launch({}, "com.example;other")
            adb.assert_not_called()
