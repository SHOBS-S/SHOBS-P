"""2.4.0 beta (John 28 Nov 2026): a beta copy for testers. The marker file beside clearv_app.py turns it on:
every written file and the window say 'beta, not for submission', the submission saves (AAVSO, ExoFOP, ExoClock)
are greyed with a reason, and a beta never makes shortcuts. tools/make_release_zip.py --beta builds one."""
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
import zipfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import clearv_app as ca            # noqa: E402
import photometry_core as core     # noqa: E402
import transit_ui                  # noqa: E402


def _src(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as fh:
        return fh.read()


class TestReleaseIsNotBeta(unittest.TestCase):
    def test_repo_copy_is_a_release(self):
        self.assertFalse(os.path.exists(os.path.join(HERE, ca.BETA_MARKER)))
        self.assertFalse(ca.BETA)
        self.assertEqual(ca.APP_STAMP, ca.APP_VERSION)
        self.assertEqual(core.BETA_STAMP, "")
        self.assertTrue(core.created_line().endswith(" by SHOBS-P"), core.created_line())

    def test_marker_name_is_the_same_everywhere(self):
        sys.path.insert(0, os.path.join(HERE, "tools"))
        import make_release_zip as mrz
        self.assertEqual(mrz.BETA_MARKER, ca.BETA_MARKER)
        for name in ("setup_python.ps1", "shobs_setup.sh", "Create shortcut.command"):
            self.assertIn(ca.BETA_MARKER, _src(name), name)


class TestBetaCopy(unittest.TestCase):
    """The app imported from a folder that has the marker file (a fresh Python, so this test's imports stay a
    release)."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        for path in glob.glob(os.path.join(HERE, "*.py")) + [os.path.join(HERE, "message_help.json")]:
            shutil.copy(path, cls.dir)
        with open(os.path.join(cls.dir, ca.BETA_MARKER), "w") as fh:
            fh.write("beta\n")
        code = ("import clearv_app as ca, photometry_core as core\n"
                "print(ca.BETA); print(ca.APP_STAMP); print(core.created_line()); print(ca.BETA_WHY)")
        cls.out = subprocess.run([sys.executable, "-c", code], cwd=cls.dir, capture_output=True, text=True,
                                 timeout=300)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_beta_is_on_and_stamps(self):
        self.assertEqual(self.out.returncode, 0, self.out.stderr[-2000:])
        lines = self.out.stdout.strip().splitlines()
        self.assertEqual(lines[0], "True")
        self.assertEqual(lines[1], f"{ca.APP_VERSION} beta, not for submission")
        self.assertTrue(lines[2].endswith(f"by SHOBS-P {ca.APP_VERSION} beta, not for submission"), lines[2])
        self.assertIn("submission files are switched off", lines[3])

    def test_stamped_created_line_still_counts_as_a_stamp(self):
        line = "# Created 281200Z NOV 26 by SHOBS-P 2.4.0 beta, not for submission"
        self.assertTrue(transit_ui._CREATED_LINE.match(line))
        self.assertTrue(transit_ui._CREATED_LINE.match("# Created 281200Z NOV 26 by SHOBS-P"))


class TestSubmissionSavesGreyed(unittest.TestCase):
    def _page(self, beta_why):
        page = transit_ui.TransitPage.__new__(transit_ui.TransitPage)
        status = types.SimpleNamespace(v="", set=None)
        status.set = lambda v: setattr(status, "v", v)
        page.app = types.SimpleNamespace(beta_why=beta_why, status=status)
        page._save_why = lambda: ""
        page.result = {"x": 1}
        return page, status

    def test_transit_submit_why(self):
        page, _ = self._page(ca.BETA_WHY)
        self.assertEqual(page._submit_why(), ca.BETA_WHY)
        page, _ = self._page("")
        self.assertEqual(page._submit_why(), "")
        page._save_why = lambda: "No fit yet."
        self.assertEqual(page._submit_why(), "No fit yet.")

    def test_transit_backstops(self):
        for method in ("save_aavso", "save_package"):
            page, status = self._page(ca.BETA_WHY)
            page._still_checking = lambda *_a: self.fail(f"{method} went past the beta stop")
            getattr(transit_ui.TransitPage, method)(page)
            self.assertEqual(status.v, ca.BETA_WHY)

    def test_only_the_three_submission_saves_use_submit_why(self):
        src = _src("transit_ui.py")
        self.assertIn("for button in (self.save_aavso_button, self.save_package_button, self.save_exoclock_button):\n"
                      "            _gate(app, button, self._submit_why, busy=False)", src)
        self.assertIn("_gate(app, self.save_png_button, self._save_why, busy=False)", src)

    def _app(self, beta_why):
        app = ca.App.__new__(ca.App)
        status = types.SimpleNamespace(v="")
        status.set = lambda v: setattr(status, "v", v)
        app.__dict__.update(beta_why=beta_why, status=status, observations=[object()])
        app._aavso_spelling = lambda: self.fail("save_aavso went past the beta stop")
        return app, status

    def test_app_backstops(self):
        app, status = self._app(ca.BETA_WHY)
        ca.App.save_aavso(app)
        self.assertEqual(status.v, ca.BETA_WHY)
        app, status = self._app(ca.BETA_WHY)
        app.__dict__["transit_page"] = types.SimpleNamespace(result={"x": 1}, _still_checking=lambda *_a: self.fail(
            "save_exoclock went past the beta stop"))
        self.assertEqual(ca.App.save_exoclock(app), "")
        self.assertEqual(status.v, ca.BETA_WHY)

    def test_variables_save_aavso_gate(self):
        self.assertIn("lambda: self.beta_why or self._series_why(), busy=False)   # 2.4.0 beta", _src("clearv_app.py"))

    def test_chapter23_row(self):
        import json
        with open(os.path.join(HERE, "message_help.json"), encoding="utf-8") as fh:
            text = json.dumps(json.load(fh))
        self.assertIn("submission files are switched off", text)


@unittest.skipIf(shutil.which("git") is None or not os.path.isdir(os.path.join(HERE, ".git")), "needs the git checkout")
class TestBetaZip(unittest.TestCase):
    def _build(self, *extra):
        out = os.path.join(tempfile.mkdtemp(), "z.zip")
        r = subprocess.run([sys.executable, os.path.join(HERE, "tools", "make_release_zip.py"), out, *extra],
                           capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        with zipfile.ZipFile(out) as zf:
            return zf.namelist(), zf

    def test_beta_zip(self):
        names, _ = self._build("--beta")
        self.assertIn(f"clearv_photometry_beta/{ca.BETA_MARKER}", names)
        self.assertTrue(all(n.startswith("clearv_photometry_beta/") for n in names))
        for gone in ("Create shortcuts.bat", "Create shortcut.command"):
            self.assertNotIn(f"clearv_photometry_beta/{gone}", names)
        self.assertIn("clearv_photometry_beta/run_windows.bat", names)
        self.assertIn("clearv_photometry_beta/Start SHOBS-P.command", names)

    def test_release_zip_has_no_marker(self):
        names, _ = self._build()
        self.assertFalse(any(ca.BETA_MARKER in n for n in names))
        self.assertIn("clearv_photometry/Create shortcuts.bat", names)


if __name__ == "__main__":
    unittest.main()
