"""2.4.0 step 9b-data, GitHub #121 (John 4 Dec, WASP-43 b MOBS 6-7 Feb 2020):

noise    one meaning of a noisy comp (photometry_core.comp_noisy), shared by Comp health's "SUSPECT: noisier than the
         others tonight" and the comp survey; the survey judges noise BEFORE the colour tiers (comp_survey.noisy_names)
         and lets the least noisy back when fewer than 3 would be left.
zp       the ensemble zero-point words name the comps far from the target's brightness and say brighter or fainter
         (they always said "much fainter"); on a Transits night the line is a plain note (depth and Tc are relative).
color    a saved color term is used only on frames like the ones it was made on: never on mono frames, never from
         another camera, Bayer pattern or binning."""
import inspect
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

import comp_survey as cs  # noqa: E402
import photometry_core as core  # noqa: E402

try:
    import tkinter  # noqa: F401
    tkinter.Tk().destroy()
    HAVE_TK = True
except Exception:
    HAVE_TK = False

if HAVE_TK:
    import clearv_app as ca  # noqa: E402


class TestNoisyComp(unittest.TestCase):
    def test_shared_rule(self):
        self.assertTrue(core.comp_noisy(0.022, 0.008))
        self.assertFalse(core.comp_noisy(0.011, 0.008))            # under 1.5 x
        self.assertFalse(core.comp_noisy(0.009, 0.004))            # under the 0.01 floor
        self.assertFalse(core.comp_noisy(float("nan"), 0.008))
        self.assertFalse(core.comp_noisy(0.03, float("nan")))

    def test_wasp43_faint_pair_left_out(self):
        # the issue's night: S3/S4 at about half the target's SNR, the spares 6-10 mmag
        sc = {"S1": 0.0090, "S2": 0.0060, "S3": 0.0215, "S4": 0.0225, "BMP362": 0.0062, "3768540": 0.0074,
              "TYC13": 0.0079, "TYC153": 0.0077}
        out = cs.noisy_names(sc, core.comp_noisy)
        self.assertEqual(set(out), {"S3", "S4"})
        sc_, ref = out["S3"]
        self.assertAlmostEqual(sc_, 0.0215)
        self.assertAlmostEqual(ref, float(np.median([0.0060, 0.0062, 0.0074, 0.0077])))

    def test_let_back_to_three(self):
        sc = {"a": 0.005, "b": 0.006, "c": 0.030, "d": 0.040}
        out = cs.noisy_names(sc, core.comp_noisy)
        self.assertEqual(set(out), {"d"})   # c, the least noisy, is let back so there are 3

    def test_unmeasured_not_judged_but_counted(self):
        sc = {"a": 0.005, "b": 0.006, "x": float("nan"), "c": 0.030}
        self.assertEqual(set(cs.noisy_names(sc, core.comp_noisy)), {"c"})

    def test_too_few_to_judge(self):
        self.assertEqual(cs.noisy_names({"a": 0.05}, core.comp_noisy), {})

    def test_comp_health_uses_the_shared_rule(self):
        src = inspect.getsource(core)
        self.assertIn('elif others and comp_noisy(sc, float(np.median(others))):', src)
        self.assertNotIn("sc > 0.01 and sc > 1.5 * float(np.median(others))", src)


def _obs(t_inst, comp_insts, spares=None, night="JD2458886"):
    o = core.Obs(jd=2458886.5, mag=12.2, merr=0.01, cmag=0.0, kmag=None, airmass=1.2, path="", exptime=60.0,
                 flux_var=1.0, flux_comp=1.0, night=night)
    o.target_inst = t_inst
    o.comp_insts = list(comp_insts)
    o.spare_insts = dict(spares or {})
    return o


class TestZeroPointWords(unittest.TestCase):
    def _run(self, cat):
        rng = np.random.default_rng(1)
        obs = []
        for k in range(20):
            e = rng.normal(0, 0.002)
            # B's instrumental mag is off its catalog by 0.06 mag: the set moves the target's level
            obs.append(_obs(-8.0 + e, [-8.0 + e, -9.06 + e, -8.2 + e]))
        for o in obs:
            o.mag = 12.2
        return core.ensemble_zero_point_check(obs, ["A", "B", "C"], ["A", "B", "C"], cat)

    def test_brighter_comp_said_brighter(self):
        zp = self._run({"A": 12.2, "B": 11.1, "C": 12.4})
        self.assertTrue(zp and zp["warn"])
        self.assertEqual(zp["far_brighter"], ["B"])
        self.assertEqual(zp["far_fainter"], [])
        self.assertIn("B is more than 1 mag brighter than the target", zp["text"][0])
        self.assertNotIn("much fainter", zp["text"][0])

    def test_fainter_comp_said_fainter(self):
        zp = self._run({"A": 12.2, "B": 13.3, "C": 12.4})
        self.assertTrue(zp and zp["warn"])
        self.assertIn("B is more than 1 mag fainter than the target", zp["text"][0])


class TestSavedColorTerm(unittest.TestCase):
    SAVED = {"bv": {"k": 1.1, "a": 0.0}, "camera": "ZWO ASI2600MC Duo", "pattern": "RGGB", "binning": 1,
             "date": "2026-12-02"}

    def setUp(self):
        core.set_mono(False)

    def tearDown(self):
        core.set_mono(False)

    def test_mono_never(self):
        got, why = core.saved_color_for(self.SAVED, "MicroObservatory", core.MONO, 2)
        self.assertIsNone(got)
        self.assertIn("monochrome", why)
        core.set_mono(True)
        self.assertIsNone(core.saved_color_for(self.SAVED, "ZWO ASI2600MC Duo", "RGGB", 1)[0])

    def test_other_camera_pattern_binning(self):
        self.assertIn("made with ZWO", core.saved_color_for(self.SAVED, "QHY268C", "RGGB", 1)[1])
        self.assertIn("Bayer pattern", core.saved_color_for(self.SAVED, "ZWO ASI2600MC Duo", "GRBG", 1)[1])
        self.assertIn("binning 1", core.saved_color_for(self.SAVED, "ZWO ASI2600MC Duo", "RGGB", 2)[1])

    def test_same_setup_used(self):
        got, why = core.saved_color_for(self.SAVED, "ZWO ASI2600MC Duo", "RGGB", "1")
        self.assertIs(got, self.SAVED)
        self.assertEqual(why, "")

    def test_old_file_without_setup_used_on_color_frames(self):
        old = {"bv": {"k": 1.1}, "date": "2026-10-01"}
        self.assertIs(core.saved_color_for(old, "ZWO ASI2600MC Duo", "RGGB", 1)[0], old)
        self.assertEqual(core.saved_color_for(None, "x", "RGGB", 1), (None, ""))


@unittest.skipUnless(HAVE_TK, "needs Tk")
class TestAppWiring(unittest.TestCase):
    def test_suggest_judges_noise_before_colour(self):
        src = inspect.getsource(ca.App._suggest_comps)
        self.assertIn("cs.noisy_names(", src)
        self.assertIn("if name in noisy:", src)
        self.assertLess(src.index("cs.noisy_names("), src.index("picks, relaxed = pick_all()"))

    def test_report_says_noisy(self):
        self.assertIn("so Comp health would call it SUSPECT", inspect.getsource(ca.App._survey_report))

    def test_transits_zero_point_plain(self):
        src = inspect.getsource(ca.App._log_zero_point_check)
        self.assertIn('if transits:', src)
        self.assertIn("A plain note: a transit's depth and Tc", src)

    def test_run_and_scan_filter_saved_term(self):
        self.assertIn("core.saved_color_for(", inspect.getsource(ca.App.run_photometry))
        self.assertIn("core.saved_color_for(", inspect.getsource(ca.App.scan_field))


if __name__ == "__main__":
    unittest.main()
