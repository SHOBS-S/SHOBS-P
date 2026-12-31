"""2.4.0 step 9b-data, GitHub #121 (John 4 Dec, WASP-43 b MOBS 6-7 Feb 2020):

noise    one meaning of a noisy comp (photometry_core.comp_noisy), shared by Comp health's "SUSPECT: noisier than the
         others tonight" and the comp survey; the survey judges noise BEFORE the color tiers (comp_survey.noisiest_pick)
         and lets the least noisy back when fewer than 3 would be left.
zp       the ensemble zero-point words name the comps far from the target's brightness and say brighter or fainter
         (they always said "much fainter"); on a Transits night the line is a plain note (depth and Tc are relative).
color    a saved color term is used only on frames like the ones it was made on: never on mono frames, never from
         another camera or Bayer pattern."""
import inspect
from unittest import mock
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

    def test_wasp43_noisiest_pick(self):
        # the issue's night: S3/S4 at about half the target's SNR against S1/S2
        picks = {"S1": 0.0090, "S2": 0.0060, "S3": 0.0215, "S4": 0.0225}
        name, sc, ref, by = cs.noisiest_pick(picks, core.comp_noisy)
        self.assertEqual((name, by), ("S4", 0))
        self.assertAlmostEqual(ref, 0.0090)   # median of the other three
        picks.pop("S4")
        picks["BMP362"] = 0.0062
        self.assertEqual(cs.noisiest_pick(picks, core.comp_noisy)[0], "S3")
        picks.pop("S3")
        picks["3768540"] = 0.0074
        self.assertIsNone(cs.noisiest_pick(picks, core.comp_noisy))

    def test_pair_not_judged(self):
        self.assertIsNone(cs.noisiest_pick({"a": 0.005, "b": 0.05}, core.comp_noisy))
        self.assertIsNone(cs.noisiest_pick({"a": 0.005, "b": 0.05, "c": float("nan")}, core.comp_noisy))

    def test_equal_stars_rarely_called_noisy(self):
        # Fable S2: 4 equally good 12 mmag stars, 16 frames each: the pick-against-the-others rule (Comp health's)
        rng = np.random.default_rng(7)
        hits = 0
        for _ in range(2000):
            sc = {k: float(np.std(rng.normal(0, 0.012, 16), ddof=1)) for k in "abcd"}
            hits += cs.noisiest_pick(sc, core.comp_noisy, n_frames=16) is not None
        self.assertLess(hits / 2000, 0.05)

    def test_wasp43_still_caught_with_the_margin(self):
        picks = {"S1": 0.0090, "S2": 0.0060, "S3": 0.0215, "S4": 0.0225}
        self.assertEqual(cs.noisiest_pick(picks, core.comp_noisy, n_frames=16)[0], "S4")
        self.assertAlmostEqual(cs.noise_margin(16), 1.0 + 1.0 / (30 ** 0.5))   # John 4 Dec: about 1.8 x
        self.assertAlmostEqual(core.COMP_NOISY_FACTOR * cs.noise_margin(16), 1.77, places=2)
        # Fable r2 S2: 11 mmag beside three at 6 is caught now (it passed at 2 x)
        self.assertEqual(cs.noisiest_pick({"a": 0.006, "b": 0.006, "c": 0.006, "d": 0.011}, core.comp_noisy,
                                          n_frames=16)[0], "d")

    def test_majority_noisy_caught_by_a_steadier_spare(self):
        # Fable r2 S1: three faint picks look normal beside each other; a steadier spare shows them up
        picks = {"a": 0.006, "b": 0.020, "c": 0.020, "d": 0.021}
        self.assertIsNone(cs.noisiest_pick(picks, core.comp_noisy, n_frames=16))
        name, sc, ref, n_sp = cs.noisiest_pick(picks, core.comp_noisy, n_frames=16, spares={"S": 0.007, "d": 0.001})
        self.assertEqual((name, n_sp, ref), ("d", 1, 0.007))   # a pick listed as a spare is not its own spare
        # a loaded series' comp is judged beside the other picks only (Fable r3 S2); kept ones are skipped (N2)
        self.assertIsNone(cs.noisiest_pick(picks, core.comp_noisy, n_frames=16, spares={"S": 0.007},
                                           own_only={"b", "c", "d"}))
        self.assertIn(cs.noisiest_pick(picks, core.comp_noisy, n_frames=16, spares={"S": 0.007},
                                       skip={"d"})[0], {"b", "c"})

    def test_equal_stars_with_many_spares_rarely_noisy(self):
        # Fable r3 S1: the steadiest spare (the luckiest of many) called good picks noisy on 35-63 % of nights
        rng = np.random.default_rng(11)
        for true in (0.012, 0.020):
            hits = 0
            for _ in range(1000):
                draw = lambda: float(np.std(rng.normal(0, true, 16), ddof=1))  # noqa: E731
                picks = {k: draw() for k in "abcd"}
                spares = {f"s{i}": draw() for i in range(36)}
                hits += cs.noisiest_pick(picks, core.comp_noisy, n_frames=16, spares=spares) is not None
            self.assertLess(hits / 1000, 0.05, true)

    def test_wasp43_with_the_issue_spares(self):
        picks = {"S1": 0.0090, "S2": 0.0060, "S3": 0.0215, "S4": 0.0225}
        spares = {"TYC13": 0.0079, "TYC153": 0.0077, "BMP362": 0.0062, "3768540": 0.0074, "BMP363": 0.0093,
                  "3768595418": 0.0082, "3768595105": 0.0095}
        self.assertIn(cs.noisiest_pick(picks, core.comp_noisy, n_frames=16, spares=spares)[0], {"S3", "S4"})
        self.assertEqual(cs.noise_margin(None), 1.0)

    def test_small_frames_read_every_light(self):
        # MOBS: 65 frames of 650 x 500 are read in full; John's 26 MP frames keep every 10th (at most 24)
        self.assertEqual(cs.first_pass_plan(65, 650 * 500), (1, 65))
        self.assertEqual(len(cs.sample_indices(65, *cs.first_pass_plan(65, 650 * 500))), 65)
        self.assertEqual(cs.first_pass_plan(232, 6248 * 4176), (cs.SURVEY_EVERY, cs.SURVEY_MAX))
        self.assertEqual(len(cs.sample_indices(232, *cs.first_pass_plan(232, 6248 * 4176))), 24)
        self.assertEqual(cs.first_pass_plan(65, 0), (cs.SURVEY_EVERY, cs.SURVEY_MAX))   # unknown size: as before
        # Fable r6 S2: graduated, no cliff, capped; John's short 26 MP nights unchanged
        self.assertEqual(cs.first_pass_plan(104, 6_000_000), (1, 104))
        self.assertEqual(cs.first_pass_plan(105, 6_000_000), (1, 104))
        self.assertEqual(cs.first_pass_plan(5000, 650 * 500), (1, cs.SURVEY_ALL_MAX))
        self.assertEqual(cs.first_pass_plan(20, 6248 * 4176), (cs.SURVEY_EVERY, cs.SURVEY_MAX))

    def test_comp_health_uses_the_shared_rule(self):
        src = inspect.getsource(core)
        self.assertIn('elif others and comp_noisy(sc, float(np.median(others)), floor=noise_floor):', src)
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
        # N2: binning does not change a color term
        self.assertIs(core.saved_color_for(self.SAVED, "ZWO ASI2600MC Duo", "RGGB", 2)[0], self.SAVED)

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
        self.assertIn("cs.noisiest_pick(", src)
        # Fable r2 M1: the set finally chosen (flip nights) is judged again
        self.assertGreater(src.index("worst_of(picks, series_kept)"), src.index("self._survey_final_picks("))
        self.assertIn("if noise and name in noisy:", src)
        # Fable M1: a faint target's narrow window emptied by noise does not open the wider (fainter) one
        self.assertIn("survey_ok(g[0], noise=False)", src)

    def test_check_star_never_noisy(self):
        self.assertIn("or name in noisy_:", inspect.getsource(ca.App._best_check_star))

    def test_run_and_scan_filter_saved_term(self):
        self.assertIn("core.saved_color_for(", inspect.getsource(ca.App.run_photometry))
        # Fable P4-7: a Discovery scan has no comp, so no saved colour term is read there any more
        self.assertNotIn("saved_cal", inspect.getsource(ca.App.scan_field))
        self.assertIn("Color: not measured on monochrome frames", inspect.getsource(ca.App.run_photometry))
        self.assertIn("saved = {}", inspect.getsource(ca.App._record_color_calibration))


if HAVE_TK:
    import test_240_s as S  # noqa: E402

    @unittest.skipUnless(S.fits is not None, "needs astropy")
    class TestNoiseInTheSurvey(unittest.TestCase):
        """On test_240_s's made-up night (STEADY A-D, WOBBLY varies, PEAKY near the linear limit)."""
        setUpClass = S.TestSurveyInTheApp.__dict__["setUpClass"]
        tearDownClass = S.TestSurveyInTheApp.__dict__["tearDownClass"]
        _setup = S.TestSurveyInTheApp._setup
        _wait = S.TestSurveyInTheApp._wait

        def _run(self, scatter, out=(), peaky_b=13.15):
            app = self._setup(linear=1e9)   # PEAKY passes the linear test here: a fifth steady star ...
            for _x, _y, st in app.chart_placed:   # ... but 0.55 redder than the target: the 0.6 colour tier only
                if st["label"] == "PEAKY":
                    st["mags"] = {"V": 12.0, "B": peaky_b}
            real = app._survey_view
            seen = []

            def view(*a, **k):
                v = real(*a, **k)
                sc = np.array(v["scatter"], dtype=float)
                for n, val in scatter.items():
                    if n in v["index"]:
                        sc[v["index"][n]] = val
                v = dict(v, scatter=sc, out=dict(v["out"]))
                for n in out:
                    v["out"][n] = "left out (test)"
                seen.append(v)
                return v
            with mock.patch.object(app, "_survey_view", side_effect=view):
                names = self._wait(app)
            return app, names, seen[-1]

        def test_noisy_star_left_out_and_slot_refilled(self):
            # the WASP-43 b shape: the tight colour tier holds a noisy star; the wider tier's steady star replaces it
            app, names, _v = self._run({"STEADY A": 0.004, "STEADY B": 0.004, "STEADY C": 0.0045,
                                        "STEADY D": 0.030, "PEAKY": 0.005})
            self.assertNotIn("STEADY D", names)
            self.assertIn("PEAKY", names)
            left = [t for t in self.lines if t.startswith("Left out by the comp survey")][-1]
            self.assertIn("STEADY D (noisy: scatters 30.0 mmag tonight, over 1.", left)
            self.assertTrue("× the other suggested comps'" in left or "× the steadier spare stars'" in left, left)
            self.assertNotEqual((app.suggested_check or ("",))[0], "STEADY D")   # Fable S3

        def test_noisy_kept_when_three_would_not_be_left(self):
            app, names, v = self._run({"STEADY A": 0.004, "STEADY B": 0.004, "STEADY C": 0.030},
                                      out=("STEADY D", "PEAKY"))
            self.assertEqual(set(names), {"STEADY A", "STEADY B", "STEADY C"})
            self.assertIn("STEADY C (30.0 mmag, over 1.", v["noise_note"])
            self.assertIn("× the other suggested comps' 4.0 mmag) is noisy, but kept: without it fewer than three "
                          "would be left", v["noise_note"])
            said = [t for t in self.lines if t.startswith("Suggested comps")][-1]
            self.assertIn("but kept: without it fewer than three would be left", said)

        def test_majority_noisy_tier_gives_way(self):
            _app, names, _v = self._run({"STEADY A": 0.004, "STEADY B": 0.020, "STEADY C": 0.020,
                                         "STEADY D": 0.021, "PEAKY": 0.005})
            self.assertIn("PEAKY", names)
            self.assertNotIn("STEADY D", names)

        def test_series_comp_not_pushed_out_by_spares(self):
            # Fable r4 S1: a loaded series' comp is judged beside the other picks only (the series is the record)
            app = self.app
            role = ca.COMP_ROLES[0]
            box = getattr(app, f"{role}_name")
            old_obs = list(app.observations)
            real_setup = self._setup

            def setup(**kw):
                a = real_setup(observations=[object()], **kw)
                box.set("STEADY C")
                return a
            self._setup = setup
            try:
                # every pick looks normal beside the others, all noisy beside the spare; C is the worst of them
                _app, names, _v = self._run({"STEADY A": 0.019, "STEADY B": 0.020, "STEADY C": 0.022,
                                             "STEADY D": 0.020, "PEAKY": 0.005})
            finally:
                self._setup = real_setup
                box.set("")
                app.observations = old_obs
            self.assertIn("STEADY C", names)   # without the protection C (the worst) would go first
            self.assertIn("PEAKY", names)

        def test_series_comp_keeps_the_fixed_floor(self):
            # 2.4.0 (#168, Fable): the night's lower noise floor (7 to 10 mmag) never pushes a loaded series' comp out
            app = self.app
            box = getattr(app, f"{ca.COMP_ROLES[0]}_name")
            old_obs, real_setup = list(app.observations), self._setup

            def setup(**kw):
                a = real_setup(observations=[object()], **kw)
                box.set("STEADY C")
                return a
            sc = {"STEADY A": 0.004, "STEADY B": 0.0042, "STEADY C": 0.0085, "STEADY D": 0.0045, "PEAKY": 0.0045}
            self._setup = setup
            try:
                _app, names, _v = self._run(sc)
            finally:
                self._setup = real_setup
                box.set("")
                app.observations = old_obs
            self.assertIn("STEADY C", names)
            _app, names, _v = self._run(sc)   # the same star on a first night gives way
            self.assertNotIn("STEADY C", names)

        def test_wasp43_shape_any_colour_fill(self):
            # John 4 Dec (WASP-43 b, B-V 1.33): the colour-matched stars are faint and noisy, the steady ones are of
            # another colour (here PEAKY, 1.1 bluer: outside every colour band)
            app, names, _v = self._run({"STEADY A": 0.009, "STEADY B": 0.006, "STEADY C": 0.022,
                                        "STEADY D": 0.025, "PEAKY": 0.006}, peaky_b=11.5)
            self.assertNotIn("STEADY C", names)
            self.assertNotIn("STEADY D", names)
            self.assertIn("PEAKY", names)
            self.assertTrue(app.suggested_info["PEAKY"]["any_colour"])
            line = [ln for ln in app._suggested_lines() if "PEAKY" in ln][0]
            self.assertIn("the stars nearer in color are noisy or drift tonight, so the steadiest of any color", line)

        def test_no_any_colour_fill_without_noise(self):
            # nothing noisy: a star outside the colour bands is never suggested (the old rule stands)
            _app, names, _v = self._run({"STEADY A": 0.004, "STEADY B": 0.0045, "STEADY C": 0.005,
                                         "PEAKY": 0.003}, out=("STEADY D",), peaky_b=11.5)
            self.assertEqual(set(names), {"STEADY A", "STEADY B", "STEADY C"})

        def test_steady_night_unchanged(self):
            _app, names, v = self._run({"STEADY A": 0.004, "STEADY B": 0.0045, "STEADY C": 0.005,
                                        "STEADY D": 0.0055, "PEAKY": 0.009})
            self.assertEqual(set(names), {"STEADY A", "STEADY B", "STEADY C", "STEADY D"})
            self.assertEqual(v["noise_note"], "")


@unittest.skipUnless(HAVE_TK, "needs Tk")
class TestZeroPointByMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tempfile
        ca.LOG_FILE = os.path.join(tempfile.gettempdir(), "shobs_p_test240_121.log")
        cls.app = ca.App()
        cls.app.update()

    @classmethod
    def tearDownClass(cls):
        cls.app.destroy()

    ZP = {"reference": ["A", "C"], "selection": ["A", "B", "C"], "warn": ["JD2458886"],
          "nights": {"JD2458886": {"shift": 0.040}}, "text": ["JD2458886: … much …"]}

    def _lines(self, mode):
        app = self.app
        app.set_mode(mode)
        lines = []
        with mock.patch.object(app, "_zero_point_check", return_value=self.ZP), \
                mock.patch.object(app, "log", side_effect=lambda t, *a, **k: lines.append((t, k))):
            app._log_zero_point_check()
        return lines

    def test_transits_plain(self):
        (text, kw), = self._lines("transits")
        self.assertFalse(text.lstrip().startswith("⚠"))
        self.assertEqual(ca.App._msg_level(text), "note")
        self.assertIn("put the target 0.040 mag fainter than the comp(s) nearest its brightness (A, C) do", text)
        self.assertIn("so this changes neither", text)
        self.assertTrue(kw.get("keep_status"))
        with mock.patch.object(self.app, "_zero_point_check", return_value=self.ZP):
            self.app.observations = [object()]
            self.app.active_comps = ["A", "B", "C"]
            try:
                self.assertEqual(self.app._zero_point_cautions(), [])
            finally:
                self.app.observations = []
                self.app.active_comps = []

    def test_transit_words_shared_with_comp_health(self):
        self.assertIn("app._zp_transit_words(zp, n_)", inspect.getsource(ca.CompHealthWindow))

    def test_variables_still_a_finding(self):
        (text, _kw), = self._lines("variables")
        self.assertTrue(text.startswith("⚠ Ensemble zero point, "))


if __name__ == "__main__":
    unittest.main()
