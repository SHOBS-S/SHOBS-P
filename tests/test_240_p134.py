"""2.4.0 (#134, Joanna 7 Dec 2026): the period search's grid is capped. Two nights seven years apart (2,571 days) with
the 0.02-20 d range made 1,027,453 frequencies (~7 s, ~1.2 GB per search) and Use comps > Apply closed SHOBS-P.
Up to period_grid.CHUNK the grid is autopower's, as before; beyond it the same frequencies are searched a chunk at a
time, so the best peak is the whole grid's. In Transits mode the period is searched only when Variable View opens."""
import os
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from astropy.timeseries import LombScargle  # noqa: E402

import neighbors  # noqa: E402
import outside_data  # noqa: E402
import period_grid  # noqa: E402
import photometry_core as core  # noqa: E402

JOANNA_SPAN = 2571.098


def two_nights(seed=1, period=None):
    """76 + 75 points on two ~5 h nights 2,571 days apart (as Joanna's WASP-50 b series)."""
    rng = np.random.default_rng(seed)
    t = np.r_[2458767.30 + np.linspace(0, 0.22, 76), 2458767.30 + JOANNA_SPAN - 0.22 + np.linspace(0, 0.22, 75)]
    y = rng.normal(0.0, 0.006, t.size)
    if period:
        y = y + 0.05 * np.sin(2 * np.pi * t / period)
    return t, y


class TestGrid(unittest.TestCase):
    def test_short_series_unchanged(self):
        # one night, and a 60-day campaign: exactly autopower's grid and powers, as before #134
        rng = np.random.default_rng(3)
        for span, n in ((0.25, 80), (60.0, 400)):
            t = np.sort(rng.uniform(0, span, n))
            y = 0.03 * np.sin(2 * np.pi * t / 0.137) + rng.normal(0, 0.01, n)
            ls = LombScargle(t, y, normalization="standard")
            f0, p0 = ls.autopower(minimum_frequency=1 / 20.0, maximum_frequency=1 / 0.02, samples_per_peak=8)
            f1, p1, parts = period_grid.search(ls, 1 / 20.0, 1 / 0.02, samples_per_peak=8)
            self.assertEqual(parts, 1)
            np.testing.assert_array_equal(f0, f1)
            np.testing.assert_array_equal(p0, p1)

    def test_long_series_is_capped_and_finds_the_full_grid_peak(self):
        t, y = two_nights(period=0.0731)
        ls = LombScargle(t, y, normalization="standard")
        f, p, parts = period_grid.search(ls, 1 / 20.0, 1 / 0.02, samples_per_peak=8)
        self.assertEqual(parts, 11)
        self.assertLess(f.size, 3 * period_grid.PLOT_POINTS)
        self.assertTrue(np.all(np.diff(f) > 0))
        # the full grid's best peak (1,027,453 frequencies, computed once here) is found
        full_f, full_p = ls.autopower(minimum_frequency=1 / 20.0, maximum_frequency=1 / 0.02, samples_per_peak=8)
        self.assertGreater(full_f.size, 1_000_000)
        best_full = full_f[int(np.argmax(full_p))]
        best = f[int(np.argmax(p))]
        self.assertAlmostEqual(best, best_full, places=9)
        self.assertAlmostEqual(float(np.max(p)), float(np.max(full_p)), places=6)
        # the ends and the best peak's full-grid neighbors are there (the parabola refinement needs them)
        self.assertAlmostEqual(f[0], full_f[0], places=12)
        self.assertAlmostEqual(f[-1], full_f[-1], places=9)
        j = int(np.argmax(p))
        self.assertAlmostEqual(f[j + 1] - f[j], full_f[1] - full_f[0], places=12)
        self.assertAlmostEqual(f[j] - f[j - 1], full_f[1] - full_f[0], places=12)

    def test_lomb_scargle_result_carries_the_note_and_exact_power(self):
        t, y = two_nights(period=0.0731)
        res = core.lomb_scargle(t, y, 0.02, 20.0)
        self.assertLess(res["freqs"].size, 3 * period_grid.PLOT_POINTS)
        f = 1.0 / 0.5
        exact = float(LombScargle(t, y, normalization="standard").power(np.array([f]))[0])
        order = np.argsort(res["freqs"])
        self.assertAlmostEqual(core._power_at(res, f, res["freqs"][order], res["power_spectrum"][order]), exact, 9)

    def test_power_at_without_a_callable_reads_the_grid(self):
        res = {"freqs": np.array([1.0, 2.0]), "power_spectrum": np.array([0.0, 1.0])}
        self.assertAlmostEqual(core._power_at(res, 1.5, res["freqs"], res["power_spectrum"]), 0.5)

    def test_outside_data_and_neighbors_use_the_capped_grid(self):
        t, y = two_nights(period=0.0731)
        got = outside_data.search(t, y, np.full(t.size, 0.006), 0.02, 20.0)
        self.assertIsNotNone(got["period"])
        pg = neighbors.Periodogram(t, y, 0.02, 20.0)
        self.assertLess(pg.freq.size, 3 * period_grid.PLOT_POINTS)

    def test_thin_keeps_every_peak_and_short_lines(self):
        x = np.arange(10.0)
        self.assertIs(period_grid.thin(x, x)[0].size, 10)
        rng = np.random.default_rng(5)
        x = np.linspace(0.05, 50, 300_000)
        y = rng.random(x.size)
        y[123_457] = 5.0
        tx, ty = period_grid.thin(x, y)
        self.assertLessEqual(tx.size, 2 * period_grid.PLOT_POINTS + 2)   # plus both ends
        self.assertEqual(float(ty.max()), 5.0)
        self.assertEqual(float(tx[int(np.argmax(ty))]), float(x[123_457]))
        self.assertTrue(np.all(np.diff(tx) > 0))


class TestTransitsModeSearchesInVariableView(unittest.TestCase):
    def test_prepare_skips_in_transit_view_and_marks_stale(self):
        import clearv_app as ca

        class Stub:
            mode_key = "transits"
            _variable_view = False

            def _apply_cloud(self):
                pass

            def _usable(self):
                return [object()] * 151

        s = Stub()
        self.assertIsNone(ca.App._period_prepare(s))
        self.assertTrue(s._period_stale)
        self.assertIsNone(s.period)

    def test_variable_view_runs_a_stale_search(self):
        import clearv_app as ca
        calls = []

        class Stub:
            _period_stale = True
            page_frames = {ca.STEP_OUTPUT: None}

            def _refresh_period(self):
                calls.append("search")

            def _raise_page(self, frame):
                calls.append("page")

            def draw_output(self):
                calls.append("draw")

            class back_to_transit:
                @staticmethod
                def pack(**kw):
                    pass

            output_back = None

            class status:
                @staticmethod
                def set(text):
                    pass

        ca.App.show_variables_view(Stub())
        self.assertEqual(calls, ["search", "page", "draw"])


if __name__ == "__main__":
    unittest.main()
