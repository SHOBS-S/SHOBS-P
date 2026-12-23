"""2.4.0, John's list of 23 Dec 2026, on the real window: #153 (setup of the lights in the box), #155 (status strip),
#156 (NEB window) and #157 (Discovery opens with the known variables hidden)."""
import os
import sys
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
os.environ["SHOBS_P_NO_UPDATE_CHECK"] = "1"

import test_240_m as M  # noqa: E402
import test_240_fitin3_a as A  # noqa: E402

HAVE_TK = M._have_tk()
SetupBase = next(c for c in vars(A).values() if isinstance(c, type) and hasattr(c, "_lights_box"))


@unittest.skipUnless(HAVE_TK, "needs a display")
class TestSetupStays(unittest.TestCase):
    """#153"""
    FAR, HOME = SetupBase.FAR, SetupBase.HOME
    setUpClass = classmethod(SetupBase.setUpClass.__func__)
    tearDownClass = classmethod(SetupBase.tearDownClass.__func__)
    setUp, tearDown, pump, _lights_box = SetupBase.setUp, SetupBase.tearDown, SetupBase.pump, SetupBase._lights_box

    def far(self):
        self._lights_box()
        self.app._header_setup(dict(self.FAR))
        self.assertEqual(self.app.lat.get(), "31.6800")

    def test_every_way_to_change_the_star_keeps_the_lights_setup(self):
        app = self.app
        for go in (lambda: app.new_reduction(ask=True), lambda: app.new_reduction(why="another name"),
                   lambda: app._switch_star("the planet X b orbits X, not Y", keep_planet=True)):
            self.far()
            app.star_id.set("Y")
            self.assertTrue(go())
            self.assertEqual((app.lat.get(), app.lon.get()), ("31.6800", "-110.8800"))
            self.assertAlmostEqual(float(app.focal_mm.get()), 6800.0)
            self.assertEqual(app._frames_setup["kind"], "frames")
            self.assertEqual(app._setup_strip_parts()[1], ["save", "own"])

    def test_own_setup_back_with_other_lights_or_none(self):
        app = self.app
        self.far()
        app.new_reduction()
        self._lights_box("mine")
        app._header_setup({"EXPTIME": 60, "FOCALLEN": 2900, "XPIXSZ": 3.76, "SITELAT": float(self.HOME["site_lat"]),
                           "SITELONG": float(self.HOME["site_lon"])})
        self.assertEqual(app.lat.get(), self.HOME["site_lat"])
        self.assertIsNone(app._own_setup)
        self.far()
        app._loading_meta = True
        app.light_dir.set("")
        app._loading_meta = False
        app.new_reduction()
        self.assertEqual(app.lat.get(), self.HOME["site_lat"])
        self.assertIsNone(app._own_setup)

    def test_a_typed_site_is_tied_to_the_lights_in_the_box(self):
        app = self.app
        folder = self._lights_box()
        app._own_setup = app._setup_snapshot()
        app._typed_borrow, app._frames_setup = "", {"kind": "typed", "folder": ""}
        app.lat.set("10.0")
        app.new_reduction()
        self.assertEqual(app.lat.get(), "10.0")
        self.assertEqual((app._typed_borrow, app._frames_setup["folder"]), (folder, folder))
        self._lights_box("next night")
        app._header_setup({"EXPTIME": 60})      # another folder that names no site: yours are back
        self.assertEqual(app.lat.get(), self.HOME["site_lat"])

    def test_candidate_name_is_no_new_reduction(self):
        app = self.app
        app.star_id.set("toi-3711.01")
        with mock.patch.object(app, "new_reduction") as new:
            app._object_verdict("TOI-3711", "toi-3711.01", None, None, None)
        new.assert_not_called()


Case = M.AppCase if HAVE_TK else unittest.TestCase


@unittest.skipUnless(HAVE_TK, "needs a display")
class TestStrip(Case):
    """#155"""

    def test_long_line_is_cut_in_the_strip_only(self):
        app, ca = self.app, self.ca
        app.log = self.real_log
        long = ("Photon noise: the headers give no EGAIN (camera gain in e-/ADU), so the gain is measured from the "
                "night's sky: 1.97 electrons per image unit (from 24 frame pairs, 1.96-1.99). Method: background model "
                "and source mask, idea by Mike Fitzgerald. Photon-transfer check across the night: 2.08 +/- 0.044.")
        app.log(long, short="Camera gain measured from the sky: 1.97 e-/ADU.")
        self.assertEqual(app.status.get(), "Camera gain measured from the sky: 1.97 e-/ADU.")
        self.assertIn(long, app.log_box.get("1.0", "end"))
        app.log(long)
        self.assertLessEqual(len(app.status.get()), ca.STRIP_CHARS)
        self.assertTrue(app.status.get().endswith("(more in the Log)"))
        self.assertEqual(app.status.get().count("("), app.status.get().count(")"))
        warn = "⚠ " + "The site is not set, so this cannot run. " * 7 + "Type your site once."
        app.log(warn)
        self.assertEqual(app.status.get(), warn)      # Fable R1-5: a warning keeps what to do about it
        app.log("Short line.")
        self.assertEqual(app.status.get(), "Short line.")

    def test_strip_words_never_cuts_a_word_or_a_number(self):
        ca = self.ca
        for text in ("⚠ " + "word " * 60, "One sentence here that is long enough. " * 8,
                     "Depth 1.234567 % " * 20, "(" + "bracket " * 40 + ")"):
            got = ca.strip_words(text)
            self.assertLessEqual(len(got), ca.STRIP_CHARS)
            self.assertIn("(more in the Log)", got)
        for text in ("Saved C:/Users/x/" + "a b" * 60, r"Saved W:\Exoplanet\\" + "a b" * 60, "Saved /home/x/" + "a b" * 60):
            self.assertEqual(ca.strip_words(text), text)      # a file's path stays whole
        self.assertTrue(ca.strip_words("One sentence here that is long enough. " * 8).startswith("One sentence here"))


@unittest.skipUnless(HAVE_TK, "needs a display")
class TestHideKnown(Case):
    """#157"""

    def result(self, vsx, candidates=(0, 1), near=()):
        n = 4
        return {"labels": [f"S{i:03d}" for i in range(n)], "mag": np.full(n, 12.0), "scatter": np.full(n, 0.05),
                "excess": np.full(n, 4.0), "candidates": list(candidates), "near": list(near), "vsx": vsx,
                "usable": [True] * n, "xy": [(10.0 * i + 5, 20.0) for i in range(n)], "saturated": [],
                "jd": np.linspace(0, 0.2, 30), "light_curves": 12 + np.zeros((30, n)), "expected": np.full(n, 0.01),
                "n_good": np.full(n, 30), "frames": 30, "period_range": (0.02, 0.1), "watched": [], "near_sat": [],
                "names": [""] * n, "radec": [(10.0, 10.0)] * n, "aperture": (6.0, 10.0, 15.0), "periods": {},
                "suspect_by": {}, "bv": None, "calibrated": True}

    def view(self, r):
        import tkinter as tk
        top = tk.Toplevel(self.app)
        self.addCleanup(top.destroy)
        return self.ca.ScanView(top, self.app, r, on_close=top.destroy)

    KNOWN = {"name": "WISE J050925.9+663456", "type": "EW", "period": None}

    def test_opens_hidden_with_the_count(self):
        v = self.view(self.result([self.KNOWN, None, None, None]))
        self.assertTrue(v.hide_known.get())
        self.assertEqual(sorted(v.rows.values()), [1])
        self.assertEqual(v.selected, 1)
        self.assertEqual(v.hidden_text.get(), "1 known variable hidden")
        v.hide_known.set(False)
        v._hide_changed()
        self.assertEqual(sorted(v.rows.values()), [0, 1])
        self.assertEqual(v.hidden_text.get(), "")

    def test_only_known_ones_found(self):
        v = self.view(self.result([self.KNOWN, dict(self.KNOWN, name="B"), None, None]))
        self.assertEqual(v.rows, {})
        self.assertNotIn(v.selected, (0, 1))
        self.assertEqual(v.hidden_text.get(), "2 known variables hidden")

    def test_none_known_and_no_check(self):
        for vsx in ([None] * 4, None):
            v = self.view(self.result(vsx))
            self.assertEqual(sorted(v.rows.values()), [0, 1])
            self.assertEqual(v.hidden_text.get(), "")

    def test_a_known_star_added_by_hand_stays_listed(self):
        r = self.result([self.KNOWN, None, None, None])
        r["suspect_by"] = {0: "by hand"}
        v = self.view(r)
        self.assertIn(0, v.rows.values())
        self.assertEqual(v.hidden_text.get(), "")

    def test_the_check_that_answers_late(self):
        r = self.result(None)
        v = self.view(r)
        r["vsx"] = [self.KNOWN, None, None, None]
        v._known_changed()
        self.assertEqual(sorted(v.rows.values()), [1])
        self.assertEqual(v.hidden_text.get(), "1 known variable hidden")


@unittest.skipUnless(HAVE_TK, "needs a display")
class TestNebWindow(Case):
    """#156"""

    def test_blend_folded_and_one_aperture_said(self):
        import transit_ui as tu
        app = self.app
        d = 1 / 3600.0

        def star(label, dy, mag, x):
            return (x, 100.0, {"label": label, "ra": 77.0, "dec": 66.5 + dy * d, "mag": mag})
        app.chart_placed = [star("Gaia DR4 1", 0, 12.3, 50.0), star("Gaia DR4 2", 60, 15.0, 100.0),
                            star("Gaia DR3 3", 65, 15.3, 108.0), star("J050847.4+663140", 62, 14.4, 104.0),
                            star("Gaia DR4 4", 100, 15.0, 150.0)]
        app.watch_list = [{"name": "Gaia DR4 2", "ra": 77.0, "dec": 66.5 + 60 * d}]
        page = mock.Mock(report=None, result={"best": {"tc": 1.0}, "summary": {"t14": (0.07, 0), "depth": (0.0088, 0.001),
                                                                              "tc": (1.0, 0.001)}})
        w = tu.NebWindow.__new__(tu.NebWindow)
        w.app, w.page, w.ra, w.dec, w.depth, w.planet = app, page, 77.0, 66.5, 0.0088, {}
        w.radius, w.summary, w.tree = mock.Mock(get=lambda: 2.5), mock.Mock(), mock.Mock()
        w.tree.get_children.return_value = ()
        w._measure = lambda name, *_a: (0.008, 0.005)
        with mock.patch.object(app, "_arcsec_per_px", return_value=0.66):
            app.radius.set(8.5)      # 5.6"
            w.update()
        rows = {r[1]: r for r in w.rows}
        self.assertEqual(set(rows), {"Gaia DR4 2", "Gaia DR3 3", "Gaia DR4 4"})
        for n in ("Gaia DR4 2", "Gaia DR3 3"):
            self.assertEqual(rows[n][7], "cleared")
            self.assertIn("one aperture: its eclipse would show there as", rows[n][6])
        self.assertIn("its light is in Gaia DR4 2's aperture", rows["Gaia DR3 3"][6])
        self.assertEqual(rows["Gaia DR4 4"][7], "check")
        self.assertIn("J050847.4+663140", w.summary.set.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
