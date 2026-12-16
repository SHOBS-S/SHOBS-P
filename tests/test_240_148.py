"""2.4.0 (#148, John 16 Dec 2026, S033's flat-topped maximum of 15-16 Dec): Time of max/min refused with "not covered
on both sides (4 points before, 3 after)" and a typed Half-window could not get past it, because the coverage test
counted the points inside the AUTOMATIC window. Now the points are counted inside the half-window used (typed or
automatic), the refusal says what to do (with the automatic half-width), and (John 16 Dec, "Floor 0.25 P always") a
maximum's automatic window is at least EXTREMUM_FLOOR_FRACTION of the period when one is known, short of where the night
ends: inside a flat top the fit follows the noise and its error comes out too small."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

import photometry_core as core  # noqa: E402

P = 0.10294                      # S033's series period (d)
T0 = 2461390.669                 # its predicted maximum on 15-16 Dec (JD)


def flat_night(seed, clip=4.0, noise=0.005, start_h=3.3, end_h=5.2, cadence_min=3.4, sign=-1.0):
    """A 2 h night at ~3.4 min cadence over a broad, flat-topped ~0.03 mag maximum (sign=+1: a flat minimum)."""
    rng = np.random.default_rng(seed)
    t = np.arange(2461390.5 + start_h / 24, 2461390.5 + end_h / 24, cadence_min / 1440.0)
    shape = sign * 0.015 * np.clip(np.cos(2 * np.pi * (t - T0) / P) * clip, -1, 1)
    return t, 13.407 + shape + rng.normal(0, noise, t.size)


def counts(t, t0, hw):
    return int(np.sum((t >= t0 - hw) & (t < t0))), int(np.sum((t > t0) & (t <= t0 + hw)))


class CoverageUsesTheHalfWindowUsed(unittest.TestCase):
    def setUp(self):
        self.t, self.m = flat_night(9)          # the automatic window holds 3 points a side here

    def test_automatic_window_refuses_with_advice(self):
        with self.assertRaises(ValueError) as cm:
            core.measure_extremum(self.t, self.m, "max", n_boot=50)
        text = str(cm.exception)
        self.assertIn("not covered on both sides", text)
        self.assertIn("within the automatic half-window of", text)
        self.assertIn("type a wider Half-window (min)", text)
        self.assertIn(f"{core.EXTREMUM_MIN_SIDE} needed on each side", text)

    def test_typed_half_window_gets_past_the_check(self):
        hw = 50.0 / 1440.0
        r = core.measure_extremum(self.t, self.m, "max", half_width=hw, n_boot=50)
        self.assertTrue(r["half_width_typed"])
        self.assertAlmostEqual(r["half_width"], hw)
        self.assertEqual((r["n_before"], r["n_after"]), counts(self.t, r["window"]["t0"], hw))
        self.assertGreaterEqual(min(r["n_before"], r["n_after"]), core.EXTREMUM_MIN_SIDE)
        self.assertIsNone(r["half_width_widened_from"])
        # the counts follow the typed window, not the automatic one (the #148 bug)
        self.assertNotEqual((r["n_before"], r["n_after"]), (r["window"]["n_before"], r["window"]["n_after"]))

    def test_too_narrow_typed_window_says_so_with_its_counts(self):
        hw = 8.0 / 1440.0
        with self.assertRaises(ValueError) as cm:
            core.measure_extremum(self.t, self.m, "max", half_width=hw, n_boot=50)
        text = str(cm.exception)
        win = core.extremum_window(self.t, self.m, "max")
        nb, na = counts(self.t, win["t0"], hw)
        self.assertIn(f"{nb} point{'' if nb == 1 else 's'} before, {na} after within the typed Half-window of 8 min",
                      text)
        self.assertIn("type a wider Half-window, unless the night ends on that side", text)

    def test_one_point_is_singular(self):
        t, m = flat_night(12)                   # the automatic window holds 1 point a side here
        with self.assertRaises(ValueError) as cm:
            core.measure_extremum(t, m, "max", n_boot=50)
        self.assertIn("(1 point before, 1 after", str(cm.exception))


class PeriodFloorForFlatMaxima(unittest.TestCase):
    def test_widened_to_a_fraction_of_the_period_with_a_note(self):
        t, m = flat_night(9)
        r = core.measure_extremum(t, m, "max", period=P, tune_period=True, n_boot=50)
        self.assertAlmostEqual(r["half_width"], core.EXTREMUM_FLOOR_FRACTION * P, places=6)
        self.assertIsNotNone(r["half_width_widened_from"])
        self.assertLess(r["half_width_widened_from"], r["half_width"])
        self.assertTrue(any("automatic half-window widened from" in n and "flat top" in n for n in r["notes"]),
                        r["notes"])

    def test_elements_period_also_sets_the_floor(self):
        t, m = flat_night(9)
        r = core.measure_extremum(t, m, "max", period=None, t_guess=T0, window_period=P, n_boot=50)
        self.assertAlmostEqual(r["half_width"], core.EXTREMUM_FLOOR_FRACTION * P, places=6)

    def test_a_wide_enough_window_is_not_widened(self):
        t, m = flat_night(3, clip=1.0)          # a rounded maximum
        auto = core.extremum_window(t, m, "max")["half_width"]
        r = core.measure_extremum(t, m, "max", period=3.0 * auto, n_boot=50)   # 0.25 P below the automatic window
        self.assertIsNone(r["half_width_widened_from"])
        self.assertAlmostEqual(r["half_width"], auto)
        self.assertFalse(any("widened" in n for n in r["notes"]))

    def test_rounded_maximum_is_widened_too(self):
        # "always": not only when the automatic window is too thin to measure
        t, m = flat_night(3, clip=1.0)
        r = core.measure_extremum(t, m, "max", period=P, tune_period=True, n_boot=50)
        self.assertAlmostEqual(r["half_width"], core.EXTREMUM_FLOOR_FRACTION * P, places=6)

    def test_floor_stops_where_the_night_ends(self):
        t, m = flat_night(0, clip=1.0, noise=0.001, start_h=(T0 - 2461390.5) * 24 - 0.6)   # starts ~31 min before
        r = core.measure_extremum(t, m, "max", period=P, tune_period=True, n_boot=50)
        self.assertLess(r["half_width"], core.EXTREMUM_FLOOR_FRACTION * P)
        self.assertAlmostEqual(r["half_width"], r["window"]["t0"] - t[0], places=9)
        self.assertTrue(any("to where the night starts" in n for n in r["notes"]), r["notes"])

    def test_refusal_at_the_night_edge_does_not_ask_for_a_wider_window(self):
        t, m = flat_night(3, start_h=(T0 - 2461390.5) * 24 - 0.45)   # the noisy flat top runs into the start
        with self.assertRaises(ValueError) as cm:
            core.measure_extremum(t, m, "max", period=P, tune_period=True, n_boot=50)
        text = str(cm.exception)
        self.assertIn("the night starts only", text)
        self.assertNotIn("wider", text)

    def test_typed_window_is_never_widened(self):
        t, m = flat_night(9)
        hw = 50.0 / 1440.0
        r = core.measure_extremum(t, m, "max", period=P, tune_period=True, half_width=hw, n_boot=50)
        self.assertAlmostEqual(r["half_width"], hw)
        self.assertIsNone(r["half_width_widened_from"])

    def test_minimum_is_not_widened(self):
        # a total eclipse's flat bottom is narrower than 0.15 P: no floor for minima, the refusal stands
        t, m = flat_night(1, sign=+1.0)        # the automatic window holds 2 points a side here
        with self.assertRaises(ValueError) as cm:
            core.measure_extremum(t, m, "min", period=P, tune_period=True, n_boot=50)
        self.assertIn("minimum is not covered on both sides", str(cm.exception))


class TimesComeOutRight(unittest.TestCase):
    def test_flat_maxima_time_within_their_errors(self):
        """Over 30 noisy flat-topped nights, the typed 50 min window and the period floor both time the maximum
        within 3 sigma nearly every time (the error is honest, not just the refusal gone; at the old automatic
        window about 72% were)."""
        for kw in ({"half_width": 50.0 / 1440.0}, {"period": P, "tune_period": True}):
            good = total = 0
            for seed in range(30):
                t, m = flat_night(seed, clip=2.5)
                try:
                    r = core.measure_extremum(t, m, "max", n_boot=60, **kw)
                except ValueError:
                    continue
                total += 1
                good += abs(r["t"] - T0) <= 3.0 * r["err"]
            self.assertGreaterEqual(total, 27, kw)
            self.assertGreaterEqual(good / total, 0.9, (kw, good, total))


class InTheWindow(unittest.TestCase):
    def test_measure_work_with_a_typed_half_window(self):
        import clearv_app as ca
        t, m = flat_night(9)
        base = dict(kind="max", period=None, epoch=None, t=t, vals=m, guesses=[None],
                    noise=(None, "none", "", None), source_words="", coords=(None, None, None, None), use_bjd=False)
        results, problems = ca.ExtremumWindow._measure_work(dict(base, hw=None))
        self.assertEqual(results, [])
        self.assertTrue(any("automatic half-window" in p for p in problems), problems)
        results, problems = ca.ExtremumWindow._measure_work(dict(base, hw=50.0 / 1440.0))
        self.assertEqual(problems, [])
        self.assertEqual(len(results), 1)
        self.assertAlmostEqual(results[0]["half_width"] * 1440.0, 50.0)

    def test_measure_work_widens_with_elements(self):
        import clearv_app as ca
        t, m = flat_night(9)
        job = dict(kind="max", period=P, epoch=T0 - 120 * P, t=t, vals=m,
                   guesses=core.predicted_extrema(float(t.min()), float(t.max()), P, T0 - 120 * P, margin=0.1 * P),
                   noise=(P, "series", "", None), source_words="series period", hw=None,
                   coords=(None, None, None, None), use_bjd=False)
        results, problems = ca.ExtremumWindow._measure_work(job)
        self.assertEqual(len(results), 1, problems)
        self.assertTrue(any("widened" in n for n in results[0]["notes"]))


if __name__ == "__main__":
    unittest.main()
