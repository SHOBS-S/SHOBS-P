"""Fable review D4 / X-1, X-2, X-3: shared files match shared_manifest.json; P carries profile 1.2.0 and link 1.3.0 (kit 1.0.6)."""
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import onsky_log  # noqa: E402
import shared_check  # noqa: E402
import shobs_data_link as link  # noqa: E402
import shobs_profile as sp  # noqa: E402


def manifest_rows():
    import json
    with open(os.path.join(HERE, "shared_manifest.json"), encoding="utf-8") as fh:
        return [r["file"] for r in json.load(fh)["files"]]


class TestSharedManifest(unittest.TestCase):
    def test_manifest_is_the_kits(self):
        """kit sync (2.4.0): P's shared files come from shobs-build-kit, every installer and launcher with them."""
        import json
        with open(os.path.join(HERE, "shared_manifest.json"), encoding="utf-8") as fh:
            doc = json.load(fh)
        rows = manifest_rows()
        self.assertTrue(doc.get("kit_version"))
        self.assertEqual({r["master"] for r in doc["files"]}, {"shobs-build-kit"})
        for name in ("shared_check.py", "setup_python.ps1", "shobs_setup.sh", "Create shortcuts.bat",
                     "Create shortcut.command", "Start SHOBS-P.command", "shobs_check_python.py"):
            self.assertIn(name, rows)

    def test_every_shared_file_matches(self):
        self.assertEqual(shared_check.check(), [])

    def test_versions(self):
        self.assertEqual(sp.SHOBS_PROFILE_VERSION, "1.2.0")
        self.assertEqual(onsky_log.NEEDS_PROFILE_VERSION, sp.SHOBS_PROFILE_VERSION)
        self.assertEqual(onsky_log.FORMAT_VERSION, sp.ONSKY_FORMAT_VERSION)
        self.assertEqual(link.SHOBS_DATA_LINK_VERSION, "1.3.0")
        self.assertTrue(issubclass(sp.NewerFormatError, sp.ProfileError))

    def test_a_hand_edit_is_named(self):
        with tempfile.TemporaryDirectory() as d:
            for f in ["shared_manifest.json"] + manifest_rows():   # kit sync: every carried file, not only the .py
                shutil.copy(os.path.join(HERE, f), d)
            with open(os.path.join(d, "shobs_profile.py"), "a", encoding="utf-8") as fh:
                fh.write("\n# edited\n")
            os.remove(os.path.join(d, "shobs_update.py"))
            out = shared_check.check(d)
            self.assertEqual(len(out), 2)
            self.assertTrue(any("shobs_profile.py differs" in x for x in out))
            self.assertTrue(any("shobs_update.py is missing" in x for x in out))

    def test_window_class_matches_the_menu_entry(self):
        """kit sync: the main window passes className='SHOBS-P' (the Linux menu entry's StartupWMClass)."""
        with open(os.path.join(HERE, "clearv_app.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('super().__init__(className="SHOBS-P")', src)
        with open(os.path.join(HERE, "shobs_setup.sh"), encoding="utf-8") as fh:
            self.assertIn("StartupWMClass=Shobs-p", fh.read())   # kit 1.0.3: what Tk makes of className SHOBS-P
        try:
            import tkinter
            root = tkinter.Tk(className="SHOBS-P")
        except Exception:
            self.skipTest("no Tk display here")
        try:
            self.assertEqual(root.winfo_class(), "Shobs-p")
        finally:
            root.destroy()

    def test_no_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(len(shared_check.check(d)), 1)


if __name__ == "__main__":
    unittest.main()
