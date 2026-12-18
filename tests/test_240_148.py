"""2.4.0 (#148, John 16 Dec 2026, S033's flat-topped maximum of 15-16 Dec): Time of max/min refused with "not covered
on both sides (4 points before, 3 after)" and a typed Half-window could not get past it, because the coverage test
counted the points inside the AUTOMATIC window. Now the points are counted inside the half-window used (typed or
automatic), and the refusal says what to do (or that the night itself is too short on that side).

The automatic window itself is as in 2.3.6 (John 16 Dec): every automatic rule tried for flat-topped maxima (a 0.25 P
floor, a curvature-gated floor or warning, a window centered between the shoulders) hurt another kind of star, so
flat-top timing is a study of its own; on a broad flat top the user types a Half-window of about a quarter period."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

import photometry_core as core  # noqa: E402

P = 0.10294                      # S033's series period (d)
T0 = 2461390.669                 # its predicted maximum on 15-16 Dec (JD)


def flat_night(seed, clip=2.5, noise=0.005, start_h=3.3, end_h=5.2, cadence_min=3.4, sign=-1.0):
    """A 2 h night at ~3.4 min cadence over a broad, flat-topped ~0.03 mag maximum (sign=+1: a flat minimum)."""
    rng = np.random.default_rng(seed)
    t = np.arange(2461390.5 + start_h / 24, 2461390.5 + end_h / 24, cadence_min / 1440.0)
    shape = sign * 0.015 * np.clip(np.cos(2 * np.pi * (t - T0) / P) * clip, -1, 1)
    return t, 13.407 + shape + rng.normal(0, noise, t.size)


def counts(t, t0, hw):
    return int(np.sum((t >= t0 - hw) & (t < t0))), int(np.sum((t > t0) & (t <= t0 + hw)))


class CoverageUsesTheHalfWindowUsed(unittest.TestCase):
    def test_typed_half_window_counts_its_own_points(self):
        t, m = flat_night(9)
        hw = 50.0 / 1440.0
        r = core.measure_extremum(t, m, "max", half_width=hw, n_boot=50)
        self.assertAlmostEqual(r["half_width"], hw)
        self.assertEqual((r["n_before"], r["n_after"]), counts(t, r["window"]["t0"], hw))
        self.assertGreaterEqual(min(r["n_before"], r["n_after"]), core.EXTREMUM_MIN_SIDE)

    def test_typed_window_gets_past_a_narrow_automatic_one(self):
        """The #148 bug itself: with the automatic window too narrow, a typed Half-window used to be refused with
        the automatic window's counts. A minimum keeps the old (nearer-side) window, so it still shows it."""
        t, m = flat_night(2, sign=+1.0)        # the automatic window holds 4 points a side here
        win = core.extremum_window(t, m, "min")
        self.assertLess(min(win["n_before"], win["n_after"]), core.EXTREMUM_MIN_SIDE)
        with self.assertRaises(ValueError) as cm:
            core.measure_extremum(t, m, "min", n_boot=50)
        text = str(cm.exception)
        self.assertIn("within the automatic half-window of", text)
        self.assertIn("type a wider Half-window (min) and press Measure again", text)
        self.assertIn(f"{core.EXTREMUM_MIN_SIDE} needed on each side", text)
        r = core.measure_extremum(t, m, "min", half_width=50.0 / 1440.0, n_boot=50)
        self.assertGreaterEqual(min(r["n_before"], r["n_after"]), core.EXTREMUM_MIN_SIDE)

    def test_too_narrow_typed_window_says_so_with_its_counts(self):
        t, m = flat_night(9)
        hw = 8.0 / 1440.0
        with self.assertRaises(ValueError) as cm:
            core.measure_extremum(t, m, "max", half_width=hw, n_boot=50)
        text = str(cm.exception)
        nb, na = counts(t, core.extremum_window(t, m, "max")["t0"], hw)
        self.assertIn(f"{nb} point{'' if nb == 1 else 's'} before, {na} after within the typed Half-window of 8 min",
                      text)
        self.assertIn("type a wider Half-window (min) and press Measure again", text)

    def test_one_point_is_singular(self):
        t, m = flat_night(9)
        with self.assertRaises(ValueError) as cm:
            core.measure_extremum(t, m, "max", half_width=4.0 / 1440.0, n_boot=50)
        self.assertRegex(str(cm.exception), r"\((0 points|1 point) before")

    def test_night_too_short_on_one_side_does_not_ask_for_a_wider_window(self):
        """Fable R1 m8: when the whole night has too few points on that side, a wider window cannot help."""
        t, m = flat_night(0, clip=1.0, noise=0.001, start_h=(T0 - 2461390.5) * 24 - 0.17)   # starts ~10 min before
        with self.assertRaises(ValueError) as cm:
            core.measure_extremum(t, m, "max", half_width=40.0 / 1440.0, n_boot=50)
        text = str(cm.exception)
        self.assertIn("the night starts only", text)
        self.assertNotIn("wider", text)
        # Fable R2 m2: the count is the whole night's on the short side, said as such (not a window's counts)
        self.assertRegex(text, r"\(the whole night has \d+ points? before it; 5 needed on each side\)")
        self.assertNotIn(" after;", text)


class FlatMaximumTypedWindow(unittest.TestCase):
    def test_s033_like_night_refused_automatically_then_timed_with_a_typed_window(self):
        """The #148 night itself: the automatic window holds too few points on a flat top; a typed Half-window of
        about a quarter period (here 37 min, 0.25 x 0.10294 d) times it, and the count follows the typed window."""
        t, m = flat_night(9)
        with self.assertRaises(ValueError) as cm:
            core.measure_extremum(t, m, "max", period=P, tune_period=True, n_boot=50)
        self.assertIn("within the automatic half-window of", str(cm.exception))
        r = core.measure_extremum(t, m, "max", period=P, tune_period=True, half_width=0.25 * P, n_boot=60)
        self.assertEqual((r["n_before"], r["n_after"]), counts(t, r["window"]["t0"], 0.25 * P))
        self.assertLessEqual(abs(r["t"] - T0), 3.0 * r["err"])

    def test_typed_quarter_period_is_honest_on_flat_tops(self):
        """What ch 14 advises: over 30 noisy flat-topped nights a typed quarter-period window times the maximum within
        3 sigma nearly every time."""
        good = total = 0
        for seed in range(30):
            t, m = flat_night(seed)
            try:
                r = core.measure_extremum(t, m, "max", period=P, tune_period=True, half_width=0.25 * P, n_boot=60)
            except ValueError:
                continue
            total += 1
            good += abs(r["t"] - T0) <= 3.0 * r["err"]
        self.assertGreaterEqual(total, 28)
        self.assertGreaterEqual(good / total, 0.9, (good, total))

    def test_automatic_window_is_the_old_one(self):
        """No automatic widening or re-centering: the window is the brightest smoothed point, nearer shoulder."""
        t, m = flat_night(3, clip=1.0)
        w = core.extremum_window(t, m, "max", None, P)
        tt, _mm = core._clean_sorted(t, m)
        self.assertTrue(np.any(np.isclose(tt, w["t0"], rtol=0, atol=1e-9)))
        r = core.measure_extremum(t, m, "max", period=P, tune_period=True, n_boot=50)
        self.assertAlmostEqual(r["half_width"], w["half_width"])
        self.assertFalse(any("widened" in n for n in r["notes"]))


class InTheWindow(unittest.TestCase):
    def test_measure_work_with_a_typed_half_window(self):
        import clearv_app as ca
        t, m = flat_night(2, sign=+1.0)
        base = dict(kind="min", period=None, epoch=None, t=t, vals=m, guesses=[None],
                    noise=(None, "none", "", None), source_words="", coords=(None, None, None, None), use_bjd=False)
        results, problems = ca.ExtremumWindow._measure_work(dict(base, hw=None))
        self.assertEqual(results, [])
        self.assertTrue(any("automatic half-window" in p for p in problems), problems)
        results, problems = ca.ExtremumWindow._measure_work(dict(base, hw=50.0 / 1440.0))
        self.assertEqual(problems, [])
        self.assertEqual(len(results), 1)
        self.assertAlmostEqual(results[0]["half_width"] * 1440.0, 50.0)

    def test_measure_work_times_the_flat_maximum_with_a_typed_window(self):
        import clearv_app as ca
        t, m = flat_night(9)
        job = dict(kind="max", period=P, epoch=T0 - 120 * P, t=t, vals=m,
                   guesses=core.predicted_extrema(float(t.min()), float(t.max()), P, T0 - 120 * P, margin=0.1 * P),
                   noise=(P, "series", "", None), source_words="series period", hw=0.25 * P,
                   coords=(None, None, None, None), use_bjd=False)
        results, problems = ca.ExtremumWindow._measure_work(job)
        self.assertEqual(len(results), 1, problems)

class HelpRows(unittest.TestCase):
    """Fable R1 m7: every form of the #148 and #147 messages finds its chapter 23 row; loose fragments do not."""
    def test_messages_find_their_rows(self):
        import findings
        h = findings.load_hints()
        msgs = [
            "the maximum is not covered on both sides (1 point before, 3 after within the automatic half-window of "
            "10 min; 5 needed on each side): type a wider Half-window (min) and press Measure again",
            "the minimum is not covered on both sides (4 points before, 2 after within the automatic half-window of "
            "7 min; 5 needed on each side): type a wider Half-window (min) and press Measure again",
            "the maximum is not covered on both sides (2 points before, 2 after within the typed Half-window of 8 min; "
            "5 needed on each side): type a wider Half-window (min) and press Measure again",
            "the maximum is not covered on both sides (the whole night has 3 points after it; 5 needed on each "
            "side): the night ends only 4 min after it",
            "not measured: S12, 3.1\u2033 away, is a fainter star (V 17.00; this variable is V 12.50 at its "
            "brightest), so it was not taken for this one",   # Fable R2 N1: VSX gave no faintest magnitude
            "the minimum is at the end of the night: not covered on both sides",
            "not measured: S286, 5.4\u2033 away, is a brighter star (V 15.80; this variable is r 18.80 at its "
            "brightest), so it was not taken for this one; the variable itself: not detected on the reference frame",
            "not measured: S12, 3.1\u2033 away, is a fainter star (i\u2032 17.00; this variable is V 12.50 at its "
            "faintest), so it was not taken for this one",
        ]
        for m in msgs:
            self.assertTrue(findings.match_hint(m, h), m)
        for loose in ("the night starts only 8 min before it", "this variable is V 12.50 at its faintest"):
            self.assertFalse(findings.match_hint(loose, h), loose)

    def test_code_messages_match_the_words_tested(self):
        t, m = flat_night(2, sign=+1.0)
        try:
            core.measure_extremum(t, m, "min", n_boot=30)
        except ValueError as exc:
            import findings
            self.assertTrue(findings.match_hint(str(exc), findings.load_hints()), str(exc))
        else:
            self.fail("expected a refusal")


if __name__ == "__main__":
    unittest.main()
