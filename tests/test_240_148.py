"""2.4.0 (#148, John 16 Dec 2026, S033's flat-topped maximum of 15-16 Dec): Time of max/min refused with "not covered
on both sides (4 points before, 3 after)" and a typed Half-window could not get past it, because the coverage test
counted the points inside the AUTOMATIC window. Now the points are counted inside the half-window used (typed or
automatic), and the refusal says what to do (or that the night itself is too short on that side).

The cause of the refusal and of too-small errors on flat tops (John 16 Dec: "fix what caused it"): a maximum's window
was centered on the smoothed curve's brightest point, which on a flat top is its highest noise bump, and the fit never
left it. A maximum's automatic window is now centered midway between its two shoulders, half as wide as they are
apart (house simulation: flat tops 70% -> 100% of nights within 3 sigma; rounded 95% -> 97%; lopsided maxima get
larger, still honest errors). Minima are unchanged."""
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


def lopsided_night(seed, noise=0.008, rise=0.16, period=0.35, hours=6.0, cadence_min=2.0, amp=0.4):
    """An RR Lyrae ab-like maximum: a fast rise (rise x P) and a slow fall, smoothed to six harmonics."""
    ph = np.linspace(0, 1, 2000, endpoint=False)
    y = np.where(ph < rise, ph / rise, (1 - ph) / (1 - rise))
    y = np.roll(y, -int(rise * 2000))
    c = np.fft.rfft(y)
    c[7:] = 0
    y = np.fft.irfft(c, 2000)
    y = (y - y.min()) / (y.max() - y.min())
    pp = np.linspace(-0.2, 0.2, 40001)
    f = lambda p: np.interp(p % 1, ph, y, period=1)  # noqa: E731
    mid = 2461000.5 + hours / 48
    tmax = mid + pp[np.argmax(f(pp))] * period
    t = np.arange(2461000.5, 2461000.5 + hours / 24, cadence_min / 1440.0)
    rng = np.random.default_rng(seed)
    return t, 12 - amp * f((t - mid) / period) + rng.normal(0, noise, t.size), tmax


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


class ShoulderCenteredMaxima(unittest.TestCase):
    def test_window_is_centered_between_the_shoulders(self):
        t, m = flat_night(9)
        w = core.extremum_window(t, m, "max", None, P)
        self.assertEqual(w["short_side"], "")
        tt, mm = core._clean_sorted(t, m)
        dt = float(np.median(np.diff(tt)))
        sm = core._running_median(tt, mm, max(7.0 * dt, 0.03 * P))
        i0 = int(np.argmin(sm))
        level = 0.35 * (sm.max() - sm.min())
        k = i0
        while abs(sm[k] - sm[i0]) < level:
            k -= 1
        left = tt[k]
        k = i0
        while abs(sm[k] - sm[i0]) < level:
            k += 1
        right = tt[k]
        self.assertAlmostEqual(w["t0"], 0.5 * (left + right), places=9)
        self.assertAlmostEqual(w["half_width"], 0.5 * (right - left), places=9)
        self.assertNotAlmostEqual(w["t0"], tt[i0], places=6)   # not the brightest (noise) point any more

    def test_s033_like_night_times_without_typing(self):
        """A flat top whose old (brightest-point) window held 3 points a side, and was refused, now times by itself."""
        t, m = flat_night(9)
        r = core.measure_extremum(t, m, "max", period=P, tune_period=True, n_boot=60)
        self.assertGreaterEqual(min(r["n_before"], r["n_after"]), core.EXTREMUM_MIN_SIDE)
        self.assertLessEqual(abs(r["t"] - T0), 3.0 * r["err"])

    def test_flat_maxima_errors_are_honest(self):
        """30 noisy flat-topped nights: the time lies within 3 sigma of the truth on nearly every one (at the old
        brightest-point window about 70% did)."""
        good = total = 0
        for seed in range(30):
            t, m = flat_night(seed)
            try:
                r = core.measure_extremum(t, m, "max", period=P, tune_period=True, n_boot=60)
            except ValueError:
                continue
            total += 1
            good += abs(r["t"] - T0) <= 3.0 * r["err"]
        self.assertGreaterEqual(total, 28)
        self.assertGreaterEqual(good / total, 0.93, (good, total))

    def test_steep_lopsided_maxima_stay_honest_and_unbiased(self):
        """Fable R1 S3: an RR Lyrae ab-like maximum must not be biased by a wide window (0.25 P gave 7-12 min)."""
        d, ok = [], 0
        for seed in range(12):
            t, m, tmax = lopsided_night(seed)
            r = core.measure_extremum(t, m, "max", period=0.35, tune_period=True, n_boot=60)
            d.append((r["t"] - tmax) * 1440.0)
            ok += abs(r["t"] - tmax) <= 3.0 * r["err"]
        self.assertLess(abs(np.mean(d)), 2.0, d)
        self.assertEqual(ok, 12)

    def test_minimum_keeps_the_brightest_point_window(self):
        t, m = flat_night(9, sign=+1.0)
        w = core.extremum_window(t, m, "min", None, P)
        tt, _mm = core._clean_sorted(t, m)
        self.assertTrue(np.any(np.isclose(tt, w["t0"], rtol=0, atol=1e-9)))   # on a measured point, as before

    def test_a_maximum_at_the_night_edge_keeps_the_nearer_side(self):
        t, m = flat_night(0, clip=1.0, noise=0.001, start_h=(T0 - 2461390.5) * 24 - 0.17)
        w = core.extremum_window(t, m, "max", None, P)
        self.assertEqual(w["short_side"], "before")
        tt, _mm = core._clean_sorted(t, m)
        self.assertTrue(np.any(np.isclose(tt, w["t0"], rtol=0, atol=1e-9)))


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

    def test_measure_work_times_the_flat_maximum_with_elements(self):
        import clearv_app as ca
        t, m = flat_night(9)
        job = dict(kind="max", period=P, epoch=T0 - 120 * P, t=t, vals=m,
                   guesses=core.predicted_extrema(float(t.min()), float(t.max()), P, T0 - 120 * P, margin=0.1 * P),
                   noise=(P, "series", "", None), source_words="series period", hw=None,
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
            "the maximum is not covered on both sides (3 points before, 9 after; 5 needed on each side): the night "
            "ends only 4 min after it",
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
