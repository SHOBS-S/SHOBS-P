"""2.4.0 beta (John 28 Nov 2026): a beta copy for testers. The marker file beside clearv_app.py turns it on:
every written file and the window say 'beta, not for submission', the submission saves (AAVSO, ExoFOP, ExoClock)
are grayed with a reason, and a beta never makes shortcuts. tools/make_release_zip.py --beta builds one."""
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
        self.assertEqual(lines[1], f"{ca.APP_VERSION} BETA - not for submission")
        self.assertTrue(lines[2].endswith(f"by SHOBS-P {ca.APP_VERSION} BETA - not for submission"), lines[2])
        self.assertIn("submission files are switched off", lines[3])

    def test_stamped_created_line_still_counts_as_a_stamp(self):
        line = "# Created 281200Z NOV 26 by SHOBS-P 2.4.0 BETA - not for submission"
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
        self._last = out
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
        with zipfile.ZipFile(self._last) as zf:
            app = zf.read("clearv_photometry_beta/clearv_app.py").decode("utf-8")
            readme = zf.read("clearv_photometry_beta/README.txt").decode("utf-8")
        self.assertIn("\nBETA_BUILD = True\n", app)       # review M2: baked in
        self.assertNotIn("\nBETA_BUILD = False\n", app)
        self.assertTrue(readme.startswith("*** THIS IS A BETA COPY, NOT A RELEASE ***"), readme[:80])   # S2
        # kit sync (Fable K1-1): the beta's own manifest drops the left-out files' rows, so its self-test's
        # shared-files check passes on the unzipped beta
        self.assertEqual(self._shared_check_of_unzipped(self._last, "clearv_photometry_beta"), [])
        with zipfile.ZipFile(self._last) as zf:
            man = zf.read("clearv_photometry_beta/shared_manifest.json").decode("utf-8")
        for gone in ("Create shortcuts.bat", "Create shortcut.command"):
            self.assertNotIn('"%s"' % gone, man)
        self.assertIn('"run_windows.bat"', man)

    def _shared_check_of_unzipped(self, zpath, top):
        import shared_check
        with tempfile.TemporaryDirectory() as d:
            with zipfile.ZipFile(zpath) as zf:
                zf.extractall(d)
            return shared_check.check(os.path.join(d, top))

    def test_release_zip_has_no_marker(self):
        names, _ = self._build()
        self.assertFalse(any(ca.BETA_MARKER in n for n in names))
        with zipfile.ZipFile(self._last) as zf:
            self.assertIn("\nBETA_BUILD = False\n", zf.read("clearv_photometry/clearv_app.py").decode("utf-8"))
        self.assertIn("clearv_photometry/Create shortcuts.bat", names)
        self.assertEqual(self._shared_check_of_unzipped(self._last, "clearv_photometry"), [])   # kit sync


class TestBetaFiles(unittest.TestCase):
    """Review M1/S3: a beta never writes into a release series or times CSV, and a release never opens a beta series."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.addCleanup(setattr, core, "BETA_SERIES", False)

    def test_beta_series_round_trip_and_release_refuses_it(self):
        path = os.path.join(self.dir, "X_BETA.cvseries")
        core.BETA_SERIES = True
        core.save_series(path, {"mode": "variables", "comp1_name": "C1"}, [])
        self.assertTrue(core.is_beta_series_file(path))
        meta, obs = core.load_series(path)
        self.assertEqual(meta.get("comp1_name"), "C1")
        core.BETA_SERIES = False
        with self.assertRaises(ValueError) as cm:
            core.load_series(path)
        self.assertIn("beta", str(cm.exception))
        import json
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
        self.assertEqual(raw["meta"], {})
        # re-review S1: 2.3.6 (no check) does float(raw["jd"]) on each point: this one stops it ("Could not read")
        with self.assertRaises(ValueError):
            [float(o["jd"]) for o in raw["observations"]]

    def test_release_series_is_not_beta(self):
        path = os.path.join(self.dir, "X.cvseries")
        core.save_series(path, {"mode": "variables"}, [])
        self.assertFalse(core.is_beta_series_file(path))
        self.assertEqual(ca.beta_series_path(path), os.path.join(self.dir, "X_BETA.cvseries"))
        self.assertEqual(ca.beta_series_path(os.path.join(self.dir, "X_BETA.cvseries")),
                         os.path.join(self.dir, "X_BETA.cvseries"))

    def test_times_csv_goes_to_a_beta_copy(self):
        path = os.path.join(self.dir, "times.csv")
        with open(path, "w") as fh:
            fh.write("# Created 011200Z NOV 26 by SHOBS-P\nstar,type\n")
        self.assertEqual(core.beta_write_path(path), path)     # not a beta: unchanged
        core.BETA_SERIES = True
        beta = core.beta_write_path(path)
        self.assertEqual(beta, os.path.join(self.dir, "times_BETA.csv"))
        with open(beta) as fh:
            self.assertIn("star,type", fh.read())              # started from the release file
        self.assertEqual(core.beta_write_path(beta), beta)

    def test_free_name_and_read_path(self):
        x = os.path.join(self.dir, "X.cvseries")
        self.assertEqual(ca.beta_free_path(x), os.path.join(self.dir, "X_BETA.cvseries"))
        open(os.path.join(self.dir, "X_BETA.cvseries"), "w").close()
        self.assertEqual(ca.beta_free_path(x), os.path.join(self.dir, "X_BETA2.cvseries"))
        self.assertEqual(ca.beta_free_path(os.path.join(self.dir, "X_BETA.cvseries")),
                         os.path.join(self.dir, "X_BETA2.cvseries"))        # re-review S2: never itself
        t = os.path.join(self.dir, "t.csv")
        open(t, "w").close()
        self.assertEqual(core.beta_read_path(t), t)
        core.BETA_SERIES = True
        self.assertEqual(core.beta_read_path(t), t)                         # no beta copy yet: the release file
        open(os.path.join(self.dir, "t_BETA.csv"), "w").close()
        self.assertEqual(core.beta_read_path(t), os.path.join(self.dir, "t_BETA.csv"))

    def test_release_refuses_a_beta_master(self):
        cards = core._master_cards("bias", 1, [], [], "2.4.0", {})
        self.assertNotIn("SHOBSBET", cards)
        core.BETA_SERIES = True
        self.assertIn("SHOBSBET", core._master_cards("bias", 1, [], [], "2.4.0", {}))
        self.assertIn('header.get("SHOBSBET") and not BETA_SERIES', _src("photometry_core.py"))

    def test_beta_below(self):
        self.assertEqual(ca._beta_below("2.4.0"), "2.3.999")
        self.assertEqual(ca._beta_below("2.4.1"), "2.4.0")
        import shobs_update
        self.assertTrue(shobs_update.is_newer("2.4.0", ca._beta_below("2.4.0")))
        self.assertFalse(shobs_update.is_newer("2.3.6", ca._beta_below("2.4.0")))


class TestWriterCallSites(unittest.TestCase):
    """Review S7: each submission writer has one caller, and that caller is behind the beta stop."""

    def test_one_call_site_each(self):
        import re
        src = {n: _src(n) for n in ("clearv_app.py", "transit_ui.py", "multinight.py", "transit_core.py",
                                    "photometry_core.py", "stack_ui.py", "neighbors_ui.py")}
        calls = {"core.aavso_report(": 1, "aavso_exoplanet_report(": 1, "exoclock_upload_text(": 1,
                 "_write_package_files(": 1}
        for needle, want in calls.items():
            n = sum(len(re.findall(r"(?<!def )" + re.escape(needle), text)) for text in src.values())
            self.assertEqual(n, want, needle)


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a display (xvfb-run)")
class TestBetaApp(unittest.TestCase):
    """Review S7: the real App built in a beta copy (own HOME): the submission buttons are grayed with the reason,
    the release settings are copied once, and the beta's files are its own."""

    def test_app_in_a_beta_copy(self):
        d = tempfile.mkdtemp()
        home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        self.addCleanup(shutil.rmtree, home, True)
        for path in glob.glob(os.path.join(HERE, "*.py")) + [os.path.join(HERE, "message_help.json")]:
            shutil.copy(path, d)
        with open(os.path.join(d, ca.BETA_MARKER), "w") as fh:
            fh.write("beta\n")
        with open(os.path.join(home, ".shobs_p_settings.json"), "w") as fh:
            fh.write('{"observer": "ZZZ", "check_updates": false}')
        code = r"""
import json, os, clearv_app as ca, photometry_core as core
app = ca.App()
app.update()
app.gates.refresh()
want = ["Save AAVSO report", "Open AAVSO WebObs…", "Save AAVSO exoplanet report…", "Save ExoFOP package…",
        "Save for ExoClock…", "Open AAVSO Exoplanet Database…", "Go to ExoClock…"]
seen = {}
def walk(w):
    for c in w.winfo_children():
        try:
            t = c.cget("text")
        except Exception:
            t = None
        if t in want:
            seen[t] = (c.instate(["disabled"]), app.gates.reason(c))
        walk(c)
walk(app)
import tempfile
d = tempfile.mkdtemp()
x = os.path.join(d, "X.cvseries")
core.BETA_SERIES = False
core.save_series(x, {"mode": "variables", "star": "T"}, [])
core.BETA_SERIES = True
before = open(x, "rb").read()
app.SERIES_SYNC = True
app._load_series_file(x, lambda *_a: None)
loaded_as = app.series_path
app._write_series(app.series_path)
app._write_series(x)               # Save series' dialog pointed at the release file: the open beta copy
other = os.path.join(d, "Y_BETA.cvseries")   # a release-form file that happens to be named _BETA
core.BETA_SERIES = False
core.save_series(other, {"mode": "variables"}, [])
core.BETA_SERIES = True
other_before = open(other, "rb").read()
app._write_series(other)
redirect = {"same": open(x, "rb").read() == before, "loaded_as": os.path.basename(loaded_as),
            "beta": core.is_beta_series_file(os.path.join(d, "X_BETA.cvseries")),
            "files": sorted(os.listdir(d)), "other_same": open(other, "rb").read() == other_before}
print(json.dumps({"redirect": redirect, "seen": seen, "settings": ca.SETTINGS_FILE, "log": ca.LOG_FILE, "color": core.COLOR_CAL_FILE,
                  "masters": core.MASTER_DIR, "observer": app.settings.get("observer"),
                  "title": app.title(), "why": ca.BETA_WHY}))
app.destroy()
"""
        env = dict(os.environ, HOME=home, USERPROFILE=home)
        out = subprocess.run([sys.executable, "-c", code], cwd=d, env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(out.returncode, 0, out.stderr[-3000:])
        import json
        got = json.loads(out.stdout.strip().splitlines()[-1])
        self.assertEqual(len(got["seen"]), 7, got["seen"])
        for text, (disabled, reason) in got["seen"].items():
            self.assertTrue(disabled, text)
            self.assertEqual(reason, got["why"], text)
        self.assertTrue(got["settings"].endswith(".shobs_p_settings_beta.json"))
        self.assertTrue(got["log"].endswith(".shobs_p_beta.log"))
        self.assertTrue(got["color"].endswith("_beta.json"))
        self.assertEqual(got["masters"], "SHOBS-P masters (beta)")
        self.assertEqual(got["observer"], "ZZZ")                       # copied from the release once
        self.assertIn("BETA", got["title"])
        self.assertTrue(os.path.isfile(os.path.join(home, ".shobs_p_settings_beta.json")))
        r = got["redirect"]                                              # re-review N1: through the App
        self.assertTrue(r["same"], r)                                    # the release series is untouched
        self.assertEqual(r["loaded_as"], "X_BETA.cvseries", r)
        self.assertTrue(r["beta"], r)
        self.assertNotIn("X_BETA2.cvseries", r["files"], r)              # Save onto X: into the open beta copy
        self.assertTrue(r["other_same"], r)                              # re-review S2: Y_BETA (release) kept
        self.assertIn("Y_BETA2.cvseries", r["files"], r)


if __name__ == "__main__":
    unittest.main()
