"""Offline suite. A real ADB invocation or emulator launch fails every test."""
from contextlib import nullcontext
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

if __package__:
    from . import runtime as r
else:
    import runtime as r


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name).resolve()
        self.sdk, self.home = base / "SDK local", base / "profiles"
        self.path = base / "Temp"
        self.patch_env = patch.dict(os.environ, {
            "ARENALAB_ENGINE": "sdk", "ARENALAB_SDK": str(self.sdk), "ARENALAB_EMU_HOME": str(self.home),
            "TEMP": str(self.path), "TMP": str(self.path), "LOCALAPPDATA": str(base),
            "ADB_SERVER_SOCKET": "tcp:other:1234", "ANDROID_SERIAL": "foreign",
        })
        self.patch_env.start()
        self.addCleanup(self.patch_env.stop)
        self.cfg = r._config("portrait")
        self.listeners = self.mock(r, "_listeners", return_value={})
        self.exe = self.mock(r, "_executable", side_effect=lambda pid:
            r._adb_path(self.cfg) if pid == 40 else self.sdk / "emulator/qemu/qemu.exe")
        self.launch = self.mock(r.subprocess, "Popen", side_effect=AssertionError("real Popen"))
        self.run = self.mock(r.subprocess, "run", side_effect=AssertionError("real command"))
        self.mock(r, "_exclusive", side_effect=lambda cfg: nullcontext())
        self.mock(r.time, "sleep", side_effect=AssertionError("unexpected wait"))
        self.live = {5041: 40, 5610: 41, 5611: 41, 8560: 41}

    def mock(self, owner, name, **kwargs):
        p = patch.object(owner, name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def files(self):
        for f in (r._adb_path(self.cfg), self.sdk / "emulator/emulator.exe",
                  self.sdk / r._IMAGE / "system.img"):
            f.parent.mkdir(parents=True, exist_ok=True)
            f.touch()

    def discovery_file(self, **overrides):
        p = self.path / "avd/running/pid_41.ini"
        p.parent.mkdir(parents=True, exist_ok=True)
        fields = {"launcher.dir": self.sdk / "emulator", "port.serial": 5610,
                  "port.adb": 5611, "grpc.port": 8560, "grpc.token": "test-sentinel",
                  "avd.id": self.cfg["avd"], "avd.dir": r._device(self.cfg)}
        fields.update(overrides)
        p.write_text("".join(f"{key}={value}\n" for key, value in fields.items()), "utf-8")
        return p

    def test_profiles_unique_and_immutable(self):
        specs = r.profiles()
        sizes = [(s["width"], s["height"], s["density"]) for s in specs.values()]
        self.assertEqual(sizes, [(1080, 1920, 320), (1920, 1080, 320), (720, 1280, 240), (720, 1280, 240)])
        self.assertEqual(len(set(s["avd"] for s in specs.values())), 4)
        specs["portrait"]["width"] = 1
        self.assertEqual(r.profiles()["portrait"]["width"], 1080)
        for func in (r.status, r.start, r.stop, r.discovery):
            with self.assertRaises(ValueError):
                func("../other")

    def test_isolated_directories_and_unchanged_data(self):
        for key in r.profiles():
            cfg = r._config(key)
            r._prepare(cfg)
            device = r._device(cfg)
            ini = r._read_ini(device / "config.ini")
            self.assertEqual(ini["hw.gpu.mode"], "host")
            self.assertEqual(ini["hw.cpu.ncore"], "4")
            self.assertEqual(ini["hw.ramSize"], "4096")
            self.assertEqual(ini["hw.lcd.height"], str(cfg["height"]))
            self.assertEqual(ini["hw.lcd.width"], str(cfg["width"]))
            self.assertEqual(ini["PlayStore.enabled"], "true" if key=="play" else "false")
            marker = device / "userdata.img"
            marker.write_bytes(b"persist")
            r._prepare(cfg)
            self.assertEqual(marker.read_bytes(), b"persist")
            device.with_suffix(".ini").write_text("path=foreign\n", "utf-8")
            with self.assertRaises(RuntimeError):
                r._prepare(cfg)

    def test_idle_status_and_stop_do_not_invoke_adb(self):
        state = r.status("portrait")
        self.assertFalse(state["running"] or state["booted"] or state["error"])
        self.assertEqual(state["serial"], "emulator-5610")
        self.assertFalse(self.home.exists())
        r.stop("portrait")
        self.run.assert_not_called()

    def test_missing_sdk_cannot_launch(self):
        with self.assertRaises(FileNotFoundError):
            r.start("portrait")

    def test_conflict_fails_closed(self):
        self.files()
        for ports in ({5610: 67}, {5611: 52}, {8560: 23}, {5041: 701}, self.live):
            self.listeners.return_value = ports
            self.assertTrue(r.status("portrait")["error"])
            with self.assertRaises(RuntimeError):
                r.start("portrait")
            if 5041 not in ports or len(ports) > 1:
                with self.assertRaises(RuntimeError):
                    r.stop("portrait")
        self.run.assert_not_called()

    def test_discovery_matches_pid_paths_and_auth(self):
        self.listeners.return_value = self.live
        path = self.discovery_file()
        self.assertEqual(r.discovery("portrait"), path)
        with self.assertRaises(RuntimeError):
            r.discovery("compact")
        for field in ("avd.dir", "launcher.dir", "avd.id", "grpc.port",
                      "port.adb", "port.serial", "grpc.token"):
            self.discovery_file(**{field: ""})
            with self.assertRaises(RuntimeError):
                r.discovery("portrait")

    def test_resume_existing_profile(self):
        self.files()
        self.listeners.return_value = self.live
        self.discovery_file()
        self.run.side_effect = [Mock(returncode=0, stdout=self.cfg["avd"] + "\nOK\n"),
                                Mock(returncode=0, stdout="1\n")]
        result = r.start("portrait", log=lambda msg: None)
        self.assertTrue(result["running"] and result["booted"])
        self.assertFalse(result["started_here"])
        self.assertEqual(result["instance_pid"], self.live[r._GRPC])
        self.assertNotIn("test-sentinel", repr(result))
        self.launch.assert_not_called()

    def test_new_launch_is_local_and_no_global_environment_change(self):
        self.files()
        self.discovery_file()
        self.listeners.side_effect = [{}, {5041: 40}, {5041: 40}, self.live]
        self.launch.side_effect = None
        self.launch.return_value.poll.return_value = None
        self.run.side_effect = [Mock(returncode=0, stdout=""),
                                Mock(returncode=0, stdout=self.cfg["avd"] + "\nOK\n"),
                                Mock(returncode=0, stdout="1\n")]
        result = r.start("portrait", log=lambda msg: None)
        self.assertTrue(result["booted"] and result["started_here"])
        self.assertEqual(result["instance_pid"], self.live[r._GRPC])
        cmd = self.launch.call_args.args[0]
        self.assertTrue({"-no-window", "-grpc-use-token", "5610", "8560"}.issubset(cmd))
        self.assertNotIn("-wipe-data", cmd)
        env = self.launch.call_args.kwargs["env"]
        self.assertEqual(env["ANDROID_ADB_SERVER_PORT"], "5041")
        self.assertNotIn("ADB_SERVER_SOCKET", env)
        self.assertNotIn("ANDROID_SERIAL", env)
        self.assertEqual(os.environ["ANDROID_SERIAL"], "foreign")
        for command in self.run.call_args_list:
            self.assertEqual(command.args[0][1:3], ["-P", "5041"])

    def test_replacement_is_left_running(self):
        self.listeners.return_value = self.live
        r.stop("portrait", expected_pid=self.live[r._GRPC]+1)
        self.run.assert_not_called()

    def test_wrong_name_never_killed(self):
        self.listeners.return_value = self.live
        self.discovery_file()
        self.run.side_effect = [Mock(returncode=0, stdout="OtherDevice\nOK\n")]
        with self.assertRaises(RuntimeError):
            r.stop("portrait")
        self.assertEqual(self.run.call_count, 1)
        self.assertNotIn("kill", self.run.call_args.args[0])

    def test_pid_change_blocks_stop(self):
        self.discovery_file()
        self.listeners.side_effect = [self.live, self.live | {5610: 333}]
        self.run.side_effect = [Mock(returncode=0, stdout=self.cfg["avd"])]
        with self.assertRaises(RuntimeError):
            r.stop("portrait")
        self.assertEqual(self.run.call_count, 1)

    def test_stop_selected_instance_only(self):
        self.discovery_file()
        self.listeners.side_effect = [self.live, self.live, self.live, {5041: 40}]
        self.run.side_effect = [Mock(returncode=0, stdout=self.cfg["avd"]),
                                Mock(returncode=0, stdout=""),
                                Mock(returncode=0, stdout="OK")]
        r.stop("portrait")
        self.assertEqual(self.run.call_args_list[-2].args[0][-2:], ["shell","sync"])
        self.assertEqual(self.run.call_args.args[0][1:],
                         ["-P", "5041", "-s", "emulator-5610", "emu", "kill"])


if __name__ == "__main__":
    unittest.main()
