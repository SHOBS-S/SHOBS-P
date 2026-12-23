"""2.4.0, John's list of 23 Dec 2026, found on another observer's TOI-3711.01 night: #152 (transit fit), #154
(derotator), #155 (status strip), #156 (NEB check) and the star names of #153."""
import csv
import math
import os
import sys
import unittest
import unittest.mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import photometry_core as core  # noqa: E402
import transit_core as tc  # noqa: E402

TOI = dict(name="TOI-3711.01", period=3.0108217, period_err=0.0008003, t0=2458836.56062, t0_err=0.0034103, k=0.09402,
           depth=0.0088397604, t14=0.0717916666666667, teff=5983, ld_band="SG")
TC_REAL = 2461395.6004   # John's fit with the T0 box emptied, 23 Dec 2026


def night():
    with open(os.path.join(HERE, "data_toi3711_20dec26.csv"), encoding="utf-8") as fh:
        rows = list(csv.DictReader(ln for ln in fh if not ln.startswith("#")))
    return tuple(np.array([float(r[k]) for r in rows]) for k in ("bjd", "flux", "err", "airmass"))


def fit(t, f, e, am, planet=TOI, **kw):
    np.random.seed(1)
    return tc.fit_transit(t, f, e, am, planet, mcmc_steps=500, **kw)


class TestWeakEphemeris(unittest.TestCase):
    """#152: the predicted time is uncertain by 16 h on a 3.7-hour run."""

    def found(self, r):
        # found and timed; one broad dip on a short run is not a detection when the time had to be searched for
        self.assertEqual(r["verdict"]["state"], "inconclusive" if r["tc_search"] else "detected", r["verdict"]["reason"])
        self.assertFalse(r["verdict"].get("partial"))
        if r["tc_search"]:
            self.assertRegex(r["verdict"]["reason"], "had to be searched for|a smooth trend without a transit fits about")
            self.assertEqual(r["verdict"]["tc_unmeasured"], r["verdict"]["dbic_any"] < 10)
            self.assertEqual("Neither Tc nor the depth" in r["verdict"]["note"], r["verdict"]["tc_unmeasured"])
        self.assertGreater(r["verdict"]["dbic"], 80)
        self.assertLess(abs(r["summary"]["tc"][0] - TC_REAL) * 1440, 5)
        self.assertTrue(0.005 < r["summary"]["depth"][0] < 0.010)

    def test_real_night_auto(self):
        r = fit(*night(), detrend_auto=True)
        self.found(r)
        self.assertTrue(r["tc_search"]["whole"])
        self.assertEqual(r["tc_search"]["why"], "weak")
        text = " ".join(x for _l, x in r["flags"])
        self.assertIn("uncertain by ±16 h, so the whole run was searched", text)
        self.assertIn("a second night", text)

    def test_a_whole_transit_is_detected_with_a_weak_ephemeris(self):
        t, _f, _e, am = night()
        g = np.random.default_rng(8)
        x = (t - t.mean()) / np.ptp(t)
        f = 1 + g.normal(0, 0.0031, t.size) + 0.004 * x + 0.003 * (am - am.mean())
        f *= tc.occultation(tc.separation(t, TC_REAL, TOI["period"], 14.0, 0.2), 0.094, 0.5, 0.28)
        r = fit(t, f, np.full(t.size, 0.0031), am, detrend_auto=True)
        self.assertEqual(r["verdict"]["state"], "detected", r["verdict"]["reason"])
        self.assertLess(abs(r["summary"]["tc"][0] - TC_REAL) * 1440, 5)

    def test_real_night_every_hand_detrend(self):
        for kw in ({"detrend_airmass": False}, {"detrend_airmass": True}, {"detrend_airmass": False, "detrend_time": True}):
            self.found(fit(*night(), **kw))

    def test_real_night_without_an_ephemeris(self):
        r = fit(*night(), planet={k: v for k, v in TOI.items() if k not in ("t0", "t0_err")}, detrend_auto=True)
        self.found(r)
        self.assertIn("the whole run was searched for the dip", " ".join(x for _l, x in r["flags"]))

    def test_least_squares_refits_find_it_too(self):
        r = tc.lsq_fit(*night(), TOI, detrend_auto=True)   # comp check, robustness check
        self.assertLess(abs(r["p"]["tc"] - TC_REAL) * 1440, 5)

    def test_a_good_ephemeris_is_not_searched(self):
        t, f, e, am = night()
        r = fit(t, f, e, am, planet=dict(TOI, t0=TC_REAL, t0_err=0.002, period_err=1e-6))
        self.assertIsNone(r["tc_search"])
        self.found(r)

    def test_a_flat_night_stays_none_and_says_what_it_means(self):
        t, f, e, am = night()
        f = 1 + np.random.default_rng(3).normal(0, 0.0031, t.size)
        r = fit(t, f, e, am, detrend_auto=True)
        self.assertEqual(r["verdict"]["state"], "none")
        self.assertIn("may have fallen outside the run", r["verdict"]["reason"])

    def test_a_window_shorter_than_the_run(self):
        t, f, e, am = night()
        S = tc._setup_fit(t, f, e, am, dict(TOI, t0=TC_REAL + 0.02, t0_err=0.015, period_err=0.0))
        sr = S["tc_search"]
        self.assertFalse(sr["whole"])
        self.assertLess(abs(sr["best"]["tc"] + S["t_ref"] - TC_REAL) * 1440, 15)
        self.assertIn("the part of the run it allows", tc.tc_search_text(sr))
        # off the run even at 3 sigma: no search, the fit as before
        S = tc._setup_fit(t, f, e, am, dict(TOI, t0=TC_REAL + 0.5, t0_err=0.03, period_err=0.0))
        self.assertIsNone(S["tc_search"])

    def test_across_a_meridian_flip(self):
        t, f, e, am = night()
        after = t > t[95]
        f = f * np.where(after, 1.006, 1.0)
        r = fit(t, f, e, am, detrend_auto=True, after_flip=after)
        self.found(r)

    def test_a_partial_dip_is_not_a_detection(self):
        t, f, e, am = night()     # Fable R1-3: cut at the true middle: "detected", Tc 83 min after the last frame
        k = t < TC_REAL
        r = fit(t[k], f[k], e[k], am[k], detrend_auto=True)
        self.assertNotEqual(r["verdict"]["state"], "detected", r["verdict"]["reason"])

    def test_red_noise_is_not_a_detection(self):   # Fable R1-2
        t, f, e, am = night()
        P = {**TOI}
        for seed in range(3):
            g = np.random.default_rng(100 + seed)
            red = np.convolve(g.normal(0, 1, t.size + 40), np.exp(-0.5 * (np.arange(-20, 21) / 9.0) ** 2), "same")
            red = red[20:20 + t.size]
            r = fit(t, 1 + g.normal(0, 0.003, t.size) + 0.0015 * red / red.std(), e, am, planet=P, detrend_auto=True)
            self.assertNotEqual(r["verdict"]["state"], "detected", (seed, r["verdict"]["reason"]))

    def test_refits_start_at_the_main_tc(self):
        t, f, e, am = night()
        with unittest.mock.patch.object(tc, "search_tc", side_effect=AssertionError("searched again")):
            r = tc.lsq_fit(t, f, e, am, TOI, tc_from=TC_REAL + 0.003)
        self.assertLess(abs(r["p"]["tc"] - TC_REAL) * 1440, 5)

    def test_nothing_found_is_said(self):
        t, f, e, am = night()
        S = tc._setup_fit(t, f, e, am, dict(TOI, t0=TC_REAL + 0.5, t0_err=0.03, period_err=0.0))
        self.assertIn("is not on this run", tc.tc_search_text(S["tc_not_found"]))
        # Fable R2-1: every allowed time is on the run, and nothing is there
        flat = 1 + np.random.default_rng(3).normal(0, 0.0005, t.size)
        S = tc._setup_fit(t, flat, np.full(t.size, 0.0031), am, dict(TOI, t0=float(t.mean()), t0_err=0.015, period_err=0.0))
        self.assertIsNone(S["tc_search"])
        r = {"verdict": {"state": "none", "dbic": 0.0, "reason": "x."}, "t": t, "rchi2": 1.0, "detrend_choice": None,
             "tc_search": S["tc_not_found"]}
        tc._missed_dip_words(r, lambda _t: None)
        self.assertIn("All of the times it allows are on this run", r["verdict"]["reason"])
        self.assertNotIn("outside the run", r["verdict"]["reason"])

    def test_flat_dbic_is_the_verdicts(self):
        t, f, e, am = night()
        ch = tc._setup_and_detrend(t, f, e, am, TOI, True, False, False, True, None, None, None)[3]
        rows = {r["key"]: r for r in ch["rows"]}
        self.assertGreater(rows["none"]["dbic_flat"], 80)
        # the same sum as the verdict's, on the same error bars
        S = tc._setup_fit(t, f, e, am, TOI)
        p = tc.TransitProblem(S["t"], S["flux"], S["err"], S["am"], S["period"], S["priors"], S["free"], S["start"],
                              True, False, S["ld"])
        x, _c = tc.best_fit(p, S["starts"])
        b = p.full(x)
        r = {"best": b, "model": p.model(b), "summary": {"tc": (b["tc"], 0.001), "t14": (0.09, 0)}, "planet": TOI,
             "t_ref": 0.0, "rchi2": 1.0}
        self.assertAlmostEqual(tc._flat_dbic(p, x), tc.transit_verdict(r, p)["dbic"], delta=0.5)
        self.assertLess(abs(rows["none"]["tc"] - TC_REAL) * 1440, 5)

    def test_none_with_a_bad_flat_line_says_so(self):
        r = {"verdict": {"state": "none", "dbic": -9.9, "reason": "A flat line fits about as well as a transit."},
             "t": np.array([1.0, 2.0]), "rchi2": 2.9, "detrend_choice": None, "tc_search": None}
        tc._missed_dip_words(r, lambda _t: None)
        self.assertIn("neither the flat line nor the transit fits well (reduced χ² 2.9)", r["verdict"]["reason"])
        ch = {"key": "curve", "label": "time curve (quadratic)", "rows": [
            {"key": "curve", "label": "time curve (quadratic)", "dbic": 0.0, "dbic_flat": 1.0, "depth": 0.001, "tc": 1.5},
            {"key": "none", "label": "none", "dbic": 3.0, "dbic_flat": 40.0, "depth": 0.008, "tc": 1.5}]}
        r = {"verdict": {"state": "none", "dbic": 1.0, "reason": "x."}, "t": np.array([1.0, 2.0]), "rchi2": 1.0,
             "detrend_choice": ch, "tc_search": None}
        tc._missed_dip_words(r, lambda _t: None)
        self.assertIn("With detrend none there is a dip of 0.80 %", r["verdict"]["reason"])


class TestDerotator(unittest.TestCase):
    """#154: the ROTATOR readings of the 1 m's nights (steps in 0.0001 deg)."""
    TURN_1 = (1099939, "-2,-2,-1,-4,-2,0,-1,-4,-1,1,-4,-2,0,-4,-1,0,-2,0,-4,-2,2,-5,1,-3,2,-1,-3,-2,0,-1,0,1,-2,-2,2,-3,-1,1,"
              "0,-1,-1,-1,0,-1,-1,2,1,-1,-2,1,-2,0,4,-1,-1,0,2,2,-2,0,-2,6,-3,3,0,0,3,1,1,2,2,2,-2,2,4,-3,6,0,1,3,3,0,1,"
              "3,2,4,1,1,3,1,4,0,6,3,-1,3,4,4,2,5,0,2,6,3,6,1,5,3,0,8,2,3,4,4,3,9,0,3,8,3,3,4,5,3,6,5,3,6,6,5,7,-1,8,4,"
              "7,5,5,4,8,6,4,4")
    TURN_2 = (2909277, "3,3,3,6,1,1,7,4,0,1,2,2,5,4,-1,4,1,5,-5,6,-1,0,2,1,4,-1,-2,4,-3,6,-1,3,-4,1,-1,2,-2,1,-1,-1,0,-2,-1,"
              "1,-4,0,0,-4,0,0,0,-3,-3,-2,1,-5,0,-4,-2,-3,-2,-3,-3,-2,-3,0,-6,0,-4,-5,-1,-4,-5,-2,-3,-8,1,-4,-7,1,-6,0,"
              "-7,-5,-3,-3,-6,-5,-5,-4,-4,-4,-7,-3,-5,-3,-4,-6,-4,-6,-5,-3,-6,-3,-10,-4,-5,-4,-8,-5,-3,-6,-5,-4,-8,-5,-6,"
              "-4,-7")

    @staticmethod
    def angles(rec):
        return list(np.cumsum([rec[0]] + [int(x) for x in rec[1].split(",")]) / 1e4)

    def test_turn_around(self):
        d = core.rotator_drift(self.angles(self.TURN_1))
        self.assertAlmostEqual(d["turn"], 109.988, places=2)
        self.assertAlmostEqual(d["last"], 110.0143, places=4)
        self.assertIsNotNone(core.rotator_drift(self.angles(self.TURN_2))["turn"])
        heads = [{"ROTATOR": a, "PIERSIDE": "East", "TELESCOP": "PlaneWave Interface 4 (PWI4)",
                  "ROTNAME": "PWI4 Rotator", "DATE-OBS": f"2026-12-21T{i // 60:02d}:{i % 60:02d}:00"}
                 for i, a in enumerate(self.angles(self.TURN_1))]
        m = core.detect_mount(heads)
        self.assertEqual((m["mount"], m["sure"], m["derotator"]), (core.MOUNT_ALTAZ, True, True))
        self.assertIn("and back to 110.014°", m["why"])

    def test_one_way_as_before(self):
        d = core.rotator_drift([320 + 0.001 * i for i in range(40)])
        self.assertIsNone(d["turn"])
        self.assertAlmostEqual(d["span"], 0.039, places=6)

    def test_static_and_jitter_refused(self):
        self.assertIsNone(core.rotator_drift([110.0] * 140))
        r = np.random.default_rng(5)
        for _ in range(300):
            self.assertIsNone(core.rotator_drift(list(110 + r.normal(0, 0.01, 140))))
        # two turns, and too few readings for a turn
        self.assertIsNone(core.rotator_drift(list(110 + 0.02 * np.sin(np.linspace(0, 9, 140)))))
        self.assertIsNone(core.rotator_drift([110.0, 109.98, 109.97, 109.98, 110.0]))


class TestNames(unittest.TestCase):
    def test_candidate_and_its_star(self):   # #153
        for a, b in (("TOI-3711", "toi-3711.01"), ("TIC 355008856.01", "TIC 355008856"), ("TOI-3711.01", "TOI 3711.02"),
                     ("HAT-P-23 b", "hatp23")):
            self.assertTrue(core.same_object_name(a, b), (a, b))
        for a, b in (("TOI-371", "TOI-3711"), ("TOI-3711.01", "TOI-3712.01"), ("PSR 1257.12", "PSR 1257"),
                     ("TOI-3711.01", "TOI-371101")):
            self.assertFalse(core.same_object_name(a, b), (a, b))


class TestNeb(unittest.TestCase):
    """#156"""

    def test_blend_of_two(self):
        d = 1 / 3600.0
        a = {"ra": 77.0, "dec": 66.5, "mag": 15.0, "gaia": True}
        b = {"ra": 77.0, "dec": 66.5 + 5 * d, "mag": 15.6, "gaia": True}
        blend = {"ra": 77.0, "dec": 66.5 + 2 * d, "mag": 14.6, "gaia": False}
        self.assertEqual(tc.neb_blends([a, b, blend]), {2: [0, 1]})
        self.assertEqual(tc.neb_blends([a, b, dict(blend, mag=17.0)]), {})       # another star
        self.assertEqual(tc.neb_blends([a, blend]), {})                          # one Gaia star: not a blend
        self.assertEqual(tc.neb_blends([a, b, dict(blend, dec=66.51)]), {})      # elsewhere
        self.assertAlmostEqual(tc.mags_together([15.0, 15.0]), 14.2474, places=3)

    def test_verdicts(self):
        v = tc.neb_verdict
        self.assertEqual(v(0.0088, 12.3, 19.5, float("nan"), float("nan"))[1], "cannot")
        self.assertEqual(v(0.0088, 12.3, 15.0, float("nan"), float("nan"))[1], "check")
        self.assertEqual(v(0.0088, 12.3, 15.0, 0.008, 0.003)[1], "cleared")
        need = tc.neb_required_depth(0.0088, 12.3, 15.0)
        self.assertEqual(v(0.0088, 12.3, 15.0, need, 0.003)[1], "possible")
        # two alike in one aperture: alone 5.5 % clears it, together only half of that is needed
        alone = tc.neb_required_depth(0.0088, 12.3, 14.3)
        together = alone / 2
        # Fable R1-1: a faint eclipsing star beside a bright one in the same aperture: its drop shows 1/11 of itself
        need = tc.neb_required_depth(0.007, 12.0, 14.5) / (1 + 10 ** 1.0)
        self.assertLess(need, 0.0071)
        self.assertEqual(v(0.007, 12.0, 14.5, need, 0.0015, [12.0])[1], "possible")
        drop = together - 0.001
        self.assertEqual(v(0.0088, 12.3, 14.3, drop, 0.005)[1], "cleared")
        words, tag = v(0.0088, 12.3, 14.3, drop, 0.005, [14.3])
        self.assertEqual(tag, "possible")
        self.assertIn(f"its eclipse would show there as {together * 100:.1f}%", words)
        self.assertEqual(v(0.0088, 12.3, 15.0, 0.008, 0.001, target_held=True)[1], "noisy")


class TestShortNoise(unittest.TestCase):
    def test_gain_line(self):   # #155
        f = core.photon_noise_short
        s = {"source": "sky", "sky_method": "measured", "k_median": 1.97}
        self.assertEqual(f(s, 1, core.MONO), "Camera gain measured from the sky: 1.97 e-/ADU.")
        self.assertIn("electrons per image unit", f(s, 2, "RGGB"))
        self.assertIn("from the header: 0.243 e-/ADU", f({"source": "EGAIN", "e_per_adu": 0.243}))
        self.assertIn("1 e-/ADU assumed", f({"source": "assumed"}))
        self.assertEqual(f({"source": "old"}), "")


if __name__ == "__main__":
    unittest.main()
