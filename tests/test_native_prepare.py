"""Offline checks for native/prepare.py using throwaway Git repositories."""
import io
import json
from pathlib import Path
import subprocess as sp
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from native import prepare as p


class PrepareTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def test_manifest(self):
        projects = p.manifest()
        self.assertEqual(len(projects), 44)
        self.assertEqual(sum("sparse" in item for item in projects), 5)
        for key, bad in [("repo", "one/../two"), ("revision", "main"), ("path", "../checkout"),
                         ("sparse", ["/../../"]), ("path", projects[1]["path"].upper())]:
            file = self.root / "bad.json"
            file.write_text(json.dumps([dict(projects[0], **{key: bad}), *projects[1:]]))
            with self.assertRaises(RuntimeError):
                p.manifest(file)

    def test_materialize_once(self):
        src, dest = self.root / "alias", self.root / "original"
        dest.write_text("real data")
        src.write_text("original")
        p.file_link(self.root, src, "original", True)
        self.assertTrue(src.samefile(dest))
        p.file_link(self.root, src, "original", True)
        p.file_link(self.root, src, "original", False)

    def test_refuse_modified_placeholder_and_path_escape(self):
        tree = self.root / "project"
        tree.mkdir()
        (tree / "real").write_text("data")
        (self.root / "outside").write_text("unrelated")
        src = tree / "stub"
        src.write_text("local edits")
        for value in ("real", "../outside", "D:/sys", "/abs"):
            with self.assertRaises(RuntimeError):
                p.file_link(tree, src, value, True)
        self.assertEqual(src.read_text(), "local edits")

    def test_zip_confined(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("Contents/atlmfc/include/atlbase.h", "header")
            archive.writestr("Contents/unrelated.dll", "ignored")
            archive.writestr("Contents/atlmfc/../escape", "bad")
        folder = self.root / "atl"
        folder.mkdir()
        with zipfile.ZipFile(buf) as archive, self.assertRaises(RuntimeError):
            p.extract_atl(archive, folder)
        self.assertFalse((folder/"unrelated.dll").exists())
        self.assertFalse((self.root/"escape").exists())
        self.assertEqual((folder/"include/atlbase.h").read_text(), "header")

    def test_checksum_rejected_before_extraction(self):
        def different(args, **kw):
            Path(args[args.index("--output") + 1]).write_bytes(b"bad")
        with patch.object(p.sp, "run", different), self.assertRaisesRegex(RuntimeError, "digest"):
            p.local_atl(self.root)
        self.assertFalse((self.root/"atl").exists())

    def test_full_and_sparse_checkout_at_old_commit(self):
        repo = self.root / "remote"
        repo.mkdir()

        def run(*args):
            return p.git(repo, *args).stdout.decode().strip()

        run("init", "--quiet")
        run("config", "uploadpack.allowFilter", "true")
        (repo / "chosen").mkdir()
        (repo / "chosen/value").write_bytes(b"first\n")
        (repo / "other").mkdir()
        (repo / "other/value").write_bytes(b"outside\n")
        author = ("-c", "user.name=Test", "-c", "user.email=test@example.invalid")
        run("add", ".")
        run(*author, "commit", "-qm", "first")
        revision = run("rev-parse", "HEAD")
        (repo / "chosen/value").write_bytes(b"second\n")
        run(*author, "commit", "-qam", "second")
        original = sp.run

        def local_only(*args, **kwargs):
            # The fixture has no network access. Production accepts HTTPS only.
            kwargs["env"]["GIT_ALLOW_PROTOCOL"] = "file"
            return original(*args, **kwargs)

        with patch.object(p, "BASE", self.root.as_uri()+"/"), patch.object(sp, "run", local_only):
            for folder in ("full", "sparse"):
                item = dict(path=folder, repo="remote", revision=revision)
                if folder == "sparse":
                    item["sparse"] = ["/chosen/"]
                p.project(self.root, item, True)
                dest = self.root / folder
                self.assertEqual((dest / "chosen/value").read_bytes(), b"first\n")
                self.assertEqual((dest / "other/value").exists(), folder == "full")
                p.project(self.root, item, False)
                with self.assertRaisesRegex(RuntimeError, "revision"):
                    p.project(self.root, dict(item, revision="a"*40), True)
                self.assertEqual((dest / "chosen/value").read_bytes(), b"first\n")

    def test_link_from_git_object(self):
        run = lambda *a, **kw: p.git(self.root, *a, **kw).stdout.decode().strip()
        run("init", "--quiet")
        sha = run("hash-object", "-w", "--stdin", data=b"target")
        run("update-index", "--add", "--cacheinfo", f"120000,{sha},alias")
        run("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
            "commit", "-qm", "link")
        self.assertEqual(list(p.entries(self.root)), [("alias", "target")])


if __name__ == "__main__":
    unittest.main()
