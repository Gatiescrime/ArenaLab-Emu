import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import engine
import runtime


class BuildTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.local = Path(folder.name)
        self.sdk = self.local / "sdk"
        core = self.sdk / "emulator" / engine.CORE
        core.parent.mkdir(parents=True)
        core.write_bytes(b"reference")
        (self.sdk / "emulator" / engine.LAUNCHER).write_bytes(b"launcher")
        self.core = self.local / engine.CORE.name
        self.core.write_bytes(b"compiled")
        env = patch.dict(os.environ, {"ARENALAB_ENGINE": "", "ARENALAB_SDK": str(self.sdk)})
        env.start()
        self.addCleanup(env.stop)
        location = patch.object(runtime, "_LOCAL", self.local)
        location.start()
        self.addCleanup(location.stop)

    def test_isolated_and_reversible(self):
        self.assertEqual(runtime._config("portrait")["engine"], "sdk")
        engine.stage(self.sdk, self.core, self.local)
        self.assertEqual(runtime._config("portrait")["engine"], "sdk")
        engine.activate(engine.BUILD, self.local)
        cfg = runtime._config("portrait")
        self.assertEqual(cfg["engine"], engine.BUILD)
        self.assertEqual((Path(cfg["engine_dir"]) / engine.CORE).read_bytes(), b"compiled")
        self.assertEqual((self.sdk / "emulator" / engine.CORE).read_bytes(), b"reference")
        with patch.dict(os.environ, {"ARENALAB_ENGINE": "sdk"}):
            self.assertEqual(runtime._config("portrait")["engine"], "sdk")
        with patch.dict(os.environ, {"ARENAEMU_MMAP_EVENTS": "0"}):
            self.assertEqual(runtime._environment(cfg)["ARENAEMU_MMAP_EVENTS"], "0")
        engine.activate("sdk", self.local)
        self.assertEqual(runtime._config("portrait")["engine"], "sdk")

    def test_hash_and_owner(self):
        engine.stage(self.sdk, self.core, self.local)
        engine.activate(engine.BUILD, self.local)
        cfg = runtime._config("portrait")
        with patch.object(runtime, "_executable", return_value=self.sdk/"emulator"/engine.CORE):
            with self.assertRaisesRegex(RuntimeError, "sélectionné"):
                runtime._discovery(cfg, {p: 500 for p in runtime._AVD_PORTS})
        (Path(cfg["engine_dir"]) / engine.CORE).write_bytes(b"changed")
        with self.assertRaisesRegex(RuntimeError, "altéré"):
            runtime._launch(cfg)

    def test_reject_reference_and_unknown(self):
        with self.assertRaises(ValueError):
            engine.stage(self.sdk, self.sdk/"emulator"/engine.CORE, self.local)
        with patch.dict(os.environ, {"ARENALAB_ENGINE": "../foreign"}):
            with self.assertRaises(ValueError):
                runtime._config("portrait")
