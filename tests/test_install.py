"""Contrôles de l'installateur sans téléchargement, SDK ni appareil."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import sdk


class InstallTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.archives = self.root / "source archives"
        self.archives.mkdir()
        self.local = self.root / "local"
        self.sdk = self.local / "sdk"
        entries = [dict(entry) for entry in sdk.BUNDLES]
        self.enterContext(patch.object(sdk, "ROOT", self.local))
        self.enterContext(patch.object(sdk, "BUNDLES", entries))
        self.download = self.enterContext(patch.object(sdk.subprocess, "run",
                                     side_effect=AssertionError("Téléchargement imprévu")))
        for entry in entries:
            path = self.archives / entry["url"].split("/")[-1]
            props = "Pkg.Revision=" + entry["revision"] + "\n"
            if entry["dest"].startswith("system-images/"):
                props += ("SystemImage.TagId=" + Path(entry["dest"]).parent.name +
                          "\nAndroidVersion.ApiLevel=36\nSystemImage.Abi=x86_64\n")
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("package/source.properties", props)
                for name in entry["files"]:
                    z.writestr("package/" + name, b"simulated")
            entry["size"] = path.stat().st_size
            entry["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.play_zip = path

    def install(self, **kw):
        sdk.install(archives=self.archives, offline=True, **kw)

    def test_aosp_then_play(self):
        self.install()
        self.assertTrue((self.sdk / sdk.AOSP / "system.img").is_file())
        self.assertFalse((self.sdk / sdk.PLAY).exists())
        self.install(play=True)
        self.assertTrue((self.sdk / sdk.PLAY / "system.img").is_file())

    def test_renamed_play_only_archive(self):
        renamed = self.play_zip.rename(self.archives / "play archive.zip")
        self.install(play_only=True, play_archive=renamed)
        self.assertTrue((self.sdk / sdk.PLAY / "system.img").is_file())
        self.assertFalse((self.sdk / sdk.AOSP).exists())
        self.assertTrue(renamed.exists())
        sdk.install(sdk=self.sdk, play_only=True)
        with self.assertRaises(ValueError):
            sdk.install(sdk=self.sdk, play=True)
        self.assertFalse((self.sdk / sdk.AOSP).exists())

    def test_conflicts(self):
        with self.assertRaises(ValueError):
            sdk.install(play_only=True, play=True)
        with self.assertRaises(ValueError):
            self.install(play_archive=self.play_zip)
        with self.assertRaises(ValueError):
            sdk.install(play=True, sdk=self.sdk, play_archive=self.play_zip)

    def test_reject_same_size_corrupt_archive(self):
        data = self.play_zip.read_bytes()
        self.play_zip.write_bytes(b"X" + data[1:])
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.install(play_only=True)
        self.assertFalse((self.sdk / sdk.PLAY).exists())

    def test_incomplete_sdk_never_replaced(self):
        self.install(play_only=True)
        image = self.sdk / sdk.PLAY / "system.img"
        image.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "incomplet"):
            self.install(play_only=True)
        self.assertEqual(image.read_bytes(), b"")

    def test_mislabeled_play_image_not_published(self):
        entry = sdk.BUNDLES[-1]
        bad = self.archives / "wrong.zip"
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("image/source.properties", "Pkg.Revision=7\nSystemImage.TagId=default\n")
            for name in entry["files"]:
                z.writestr("image/" + name, b"x")
        with self.assertRaisesRegex(ValueError, "SystemImage.TagId"):
            sdk.unpack(bad, self.sdk / sdk.PLAY, entry)
        self.assertFalse((self.sdk / sdk.PLAY).exists())

    def test_offline_absent(self):
        with self.assertRaises(FileNotFoundError):
            sdk.install(offline=True)
        self.download.assert_not_called()


if __name__ == "__main__":
    unittest.main()
