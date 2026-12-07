"""2.4.0 independent code review of the Fable-findings build, R4 (the window and the manual): one class per finding
fixed, exercising the real widgets and gates where it can."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import photometry_core as core  # noqa: E402

try:
    import tkinter
    tkinter.Tk().destroy()
    _HAVE_TK = True
except Exception:   # pragma: no cover
    _HAVE_TK = False


class R4_3_QuotedTitlesKept(unittest.TestCase):
    def test_credits_quote_the_published_words(self):
        text = core.credits_text() if hasattr(core, "credits_text") else ""
        if not text:
            with open(os.path.join(ROOT, "photometry_core.py"), encoding="utf-8") as fh:
                text = fh.read()
        for words in ("VizieR catalogue access tool", "The Hipparcos and Tycho Catalogues",
                      "Gaia Synthetic Photometry Catalogue"):
            self.assertIn(words, text)
        with open(os.path.join(ROOT, "README.txt"), encoding="utf-8") as fh:
            readme = fh.read()
        self.assertIn("VizieR catalogue access tool", readme)


class R4_7_NoSeeTheLog(unittest.TestCase):
    def test_read_error_words(self):
        self.assertNotIn("log", core.READ_ERR_UNSURE)


class R4_10_NoDiaryWords(unittest.TestCase):
    def test_manual_chapters(self):
        import glob
        import re
        for p in glob.glob(os.path.join(ROOT, "docs", "manual", "[0-9]*.md")):
            with open(p, encoding="utf-8") as fh:
                text = fh.read()
            self.assertIsNone(re.search(r"Fable review|GitHub #\d|John \d+ (Nov|Dec)|Joanna's", text),
                              os.path.basename(p))


@unittest.skipUnless(_HAVE_TK, "needs a display")
class R4_InTheApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import clearv_app as ca
        ca.LOG_FILE = os.path.join(tempfile.gettempdir(), "shobs_p_review_r4.log")
        cls.ca = ca
        cls.app = ca.App()
        cls.app.set_mode("variables")
        cls.app.update()

    @classmethod
    def tearDownClass(cls):
        cls.app.destroy()

    def _ready(self, roles=("comp",)):
        return (mock.patch.object(self.app, "_masters_why", return_value=""),
                mock.patch.object(self.app, "_aperture_problems", return_value=("", [])),
                mock.patch.object(self.app, "_comp_roles_marked", return_value=list(roles)))

    def test_r4_5_more_reasons_before_the_click(self):
        app = self.app
        app.lat.set("35.37")
        app.lon.set("-81.96")
        a, b, c = self._ready()
        with a, b, c:
            app.comp_mag.set("10.1")
            app.comp_xy, app.check_xy, app.target_xy = (50.0, 50.0), None, None
            app.radius.set(4)
            self.assertIn("Mark the target", app._run_why())
            app.target_xy = (52.0, 50.0)
            self.assertIn("on top of the target", app._run_why())
            app.target_xy = (90.0, 90.0)
            app.comp_mag.set("abc")
            self.assertIn("is not a number", app._run_why())
            app.comp_mag.set("10.1")
            app.lat.set("north")
            self.assertIn("Latitude box is not a number", app._run_why())
            app.lat.set("35.37")
            self.assertEqual(app._run_why(), "")
            app.update()
            app.gates.refresh() if hasattr(app.gates, "refresh") else None
            self.assertEqual(app.gates.reason(app.run_button), "")

    def test_r4_1_sample_night_runs_without_a_site(self):
        app = self.app
        app.lat.set("")
        app.lon.set("")
        app.site_unknown.set(False)
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(self.ca.filedialog, "askdirectory", return_value=d), \
                mock.patch.object(self.ca.messagebox, "showinfo") as info:
            app.write_demo()
        self.assertTrue(app.site_unknown.get())
        self.assertIn("Site unknown is ticked", info.call_args[0][1])
        self.assertEqual(app._site_why(), "")
        app.site_unknown.set(False)
        app.lat.set("35.37")
        app.lon.set("-81.96")

    def test_r4_11_disabled_green_is_readable(self):
        from tkinter import ttk
        st = ttk.Style()
        fg = str(st.lookup("Accent.TButton", "foreground", ["disabled"]))
        self.assertEqual(fg.lower(), "#5c6e5f")

    def test_r4_14_no_output_folder_under_a_missing_lights_path(self):
        app = self.app
        with tempfile.TemporaryDirectory() as d:
            app.output_dir.set("")
            app.light_dir.set(os.path.join(d, "nonexistent", "typo"))
            self.assertEqual(app.default_output_folder(), "")
            self.assertEqual(app._out_folder(), "")
            self.assertFalse(os.path.exists(os.path.join(d, "nonexistent")))
            lights = os.path.join(d, "13Nov26", "Lights")
            os.makedirs(lights)
            app.light_dir.set(lights)
            self.assertEqual(app.default_output_folder(), os.path.join(d, "13Nov26", "Output"))
            app.light_dir.set("")

    def test_r4_6_band_cache_follows_the_drift(self):
        app = self.app
        app.sky_out.set(11)
        regs = {"v": [("a", {"dx": 0.0, "dy": 0.0}), ("b", {"dx": 0.0, "dy": 0.0})]}
        with mock.patch.object(app, "_series_drift", lambda start=False: {"regs": list(regs["v"])}), \
                mock.patch.object(core, "edge_clearance", side_effect=lambda pts, shape, r: (
                    __import__("numpy").full(len(pts), 100.0 - 50.0 * len([x for x in r if x["dx"]])), None)) as ec:
            app._comp_band_cache = None
            m1 = app._comp_safe_mask((200, 300))
            regs["v"] = [("a", {"dx": 0.0, "dy": 0.0}), ("b", {"dx": 80.0, "dy": 0.0})]   # same count, new drift
            m2 = app._comp_safe_mask((200, 300))
            self.assertEqual(ec.call_count, 2)
            self.assertIsNot(m1, m2)


if __name__ == "__main__":
    unittest.main()
