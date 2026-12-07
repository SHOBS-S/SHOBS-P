"""2.4.0 step 9d (beta feedback, Joanna, WASP-50 b Multi-night):
#126 a Tc set by its allowed window (the corner plot's flag) gets a flag in the timing table/CSV and is left out of the
updated and comparison ephemerides by default (a tick puts it back);
#127 after the nights change, the old fit is marked out of date and its saves are grayed until Fit nights runs again;
nit: the saved PNG's O − C title never runs into the light-curve title, and the footer's ephemeris source is never cut."""
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

import matplotlib  # noqa: E402
matplotlib.use("Agg")

import multinight as mn  # noqa: E402
import transit_ui as tui  # noqa: E402
from tests.test_2220_multinight import PLANET, _FakeApp, single_fit, synth_night  # noqa: E402

try:
    import tkinter as _tk
    _r = _tk.Tk()
    _r.destroy()
    HAVE_TK = True
except Exception:
    HAVE_TK = False

P = 1.955092450
T0 = 2458411.0934200
EPH = {"t0": T0, "t0_err": 0.000055, "period": P, "period_err": 4.8e-8,
       "source": "NASA Exoplanet Archive (Yalcinkaya et al. 2024; most precise of 8 published ephemerides, under 1 "
                 "min now)"}


def joanna_nights():
    """Her three WASP-50 b mid-times (timings.csv, run 01): 09-SEP-2026 is the window-bound one (± 228.61 min)."""
    rows = [("10-OCT-2019", 2458766.926245, 0.002870), ("09-SEP-2026", 2461292.978967, 0.158759),
            ("24-OCT-2026", 2461337.864621, 0.002760)]
    return [{"label": lab, "tc": (tcv, sig), "index": i} for i, (lab, tcv, sig) in enumerate(rows)]


class TestBoundTc(unittest.TestCase):
    def test_left_out_by_default(self):
        a = mn.timing_analysis(joanna_nights(), EPH, None, P, bound={1})
        self.assertEqual(list(a["in_eph"]), [True, False, True])
        self.assertEqual(a["own"]["eph"]["dof"], 0, "the updated ephemeris is the two measured nights only")
        flags = mn.outlier_flags(a)
        self.assertEqual(flags[1], mn.BOUND_FLAG + mn.BOUND_LEFT_OUT)
        self.assertEqual(flags[0], "")
        words = " ".join(t for _l, t in a["statements"])
        self.assertIn("09-SEP-2026: Tc set by its allowed window", words)
        # the false "✔ fit a linear ephemeris (1 dof)" built on the ±229 min night is gone
        self.assertNotIn("fit a linear ephemeris", words)
        self.assertIn("Two nights", words)
        # the comparison ephemeris leaves it out too
        self.assertEqual(a["combined"]["n_points"], 2)   # the measured nights (the prior T0, P come on top)

    def test_put_back(self):
        a = mn.timing_analysis(joanna_nights(), EPH, None, P, bound={1}, use_bound=True)
        self.assertTrue(all(a["in_eph"]))
        self.assertEqual(a["own"]["eph"]["dof"], 1)
        self.assertEqual(mn.outlier_flags(a)[1], mn.BOUND_FLAG)
        self.assertIn("put back", " ".join(t for _l, t in a["statements"]))

    def test_no_bound_unchanged(self):
        a = mn.timing_analysis(joanna_nights(), EPH, None, P)
        self.assertTrue(all(a["in_eph"]))
        self.assertEqual(mn.outlier_flags(a), ["", "", ""])

    def test_bound_never_also_outlier(self):
        nights = joanna_nights()
        nights[1]["tc"] = (nights[1]["tc"][0] + 0.2, 0.001)   # far off with a small error
        a = mn.timing_analysis(nights + [{"label": "X", "tc": (T0 + 1000 * P, 0.002), "index": 3}], EPH, None, P,
                               bound={1})
        self.assertTrue(mn.outlier_flags(a)[2].startswith(mn.BOUND_FLAG))

    def test_same_label_only_the_bound_one(self):
        """Fable 9d: two nights can share a date label (one night in two filters): only the bound one is flagged."""
        nights = joanna_nights()
        nights.append({"label": "09-SEP-2026", "tc": (nights[1]["tc"][0] + 0.0005, 0.003), "index": 3})
        a = mn.timing_analysis(nights, EPH, None, P, bound={1})
        flags = mn.outlier_flags(a)
        self.assertEqual(sum(1 for f in flags if f.startswith(mn.BOUND_FLAG)), 1)
        self.assertEqual(int(np.sum(~a["in_eph"])), 1)

    def test_one_measured_night_left(self):
        """Fable 9d: two nights, one window-bound: no 'χ²ν nan' and no 'nights agree' for a single night."""
        nights = [joanna_nights()[0], joanna_nights()[1]]
        a = mn.timing_analysis(nights, EPH, None, P, bound={1})
        words = " ".join(t for _l, t in a["statements"])
        self.assertNotIn("nan", words)
        self.assertIn("only measured night", words)
        self.assertIsNone(a["own"])

    def test_wrap_footer(self):
        long = "Ephemeris used: " + "word " * 200
        out = mn._wrap_footer(long, 150)
        self.assertEqual(out.count("\n"), 2)
        self.assertTrue(all(len(x) <= 150 for x in out.split("\n")))
        self.assertTrue(out.endswith("…"))
        self.assertNotIn("…", mn._wrap_footer("Ephemeris used: short", 150))

    def test_tc_bound_nights_reads_corner_flags(self):
        fit = {"nights": joanna_nights()}
        flags = [{"name": "tc:1", "level": "warn"}, {"name": "b", "level": "info"}, {"name": "tc:0", "level": "info"}]
        with mock.patch.object(mn, "corner_result", return_value={"bound_flags": flags}):
            self.assertEqual(mn.tc_bound_nights(fit), {1})
        with mock.patch.object(mn, "corner_result", side_effect=RuntimeError("x")):
            self.assertEqual(mn.tc_bound_nights(fit), set())


class TestFilesAndPlot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        nights = []
        for i, nn in enumerate((100, 102, 105)):
            t, f, e, am = synth_night(nn, 30 + i, npts=140)
            nights.append(mn._finish_night({"kind": "csv", "source": f"n{i}", "planet": "TOI-2046 b", "filter": "CV",
                                            "obsdate": f"0{i + 1}-OCT-2026", "t": t, "flux": f, "err": e,
                                            "airmass": am, "t_flip": None, "single_tc": None, "notes": []}))
        mn.check_nights(nights, "TOI-2046 b")
        cls.fit = mn.joint_fit(nights, dict(PLANET, ld_band="CV"), mcmc_steps=300, min_steps_per_param=False)
        cls.eph = {"t0": PLANET["t0"], "t0_err": PLANET["t0_err"], "period": PLANET["period"],
                   "period_err": PLANET["period_err"], "source": EPH["source"]}
        cls.dir = tempfile.mkdtemp()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_csv_flag_and_header(self):
        lab = self.fit["nights"][1]["label"]
        a = mn.timing_analysis(self.fit["nights"], self.eph, None, PLANET["period"],
                               bound={self.fit["nights"][1]["index"]})
        p = os.path.join(self.dir, "t.csv")
        mn.write_timing_csv(p, self.fit, a)
        text = open(p, encoding="utf-8").read()
        self.assertIn(f"# Left out of the updated and comparison ephemerides: {lab}", text)
        self.assertIn("Tc set by its window (left out of the updated ephemeris)", text)
        text.encode("ascii")   # the CSV stays ASCII

    def test_saved_png_titles_apart_and_footer_whole(self):
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        alt = dict(self.eph, t0=self.eph["t0"] + 0.0005, source="ExoClock - Kokori et al. 2025, a long name " * 2)
        a = mn.timing_analysis(self.fit["nights"], self.eph, alt, PLANET["period"])
        # the window is WIDER than the saved size (the overlap Joanna saw: titles fitted to the window, then shrunk)
        fig = Figure(figsize=(17, 6), dpi=100, layout="constrained")
        FigureCanvasAgg(fig)
        mn.draw(fig, self.fit, a, "WASP-50 b")
        seen = {}
        real_savefig = fig.savefig

        def spy(path, **kw):
            r = fig.canvas.get_renderer()
            fig.canvas.draw()
            titles = [(ax, ax._left_title) for ax in fig.axes if ax._left_title.get_text()]
            seen["boxes"] = [(t.get_text(), t.get_window_extent(r), ax.get_window_extent(r)) for ax, t in titles]
            seen["texts"] = [t.get_text() for t in fig.texts]
            return real_savefig(path, **kw)
        with mock.patch.object(fig, "savefig", side_effect=spy):
            mn.save_figure(fig, os.path.join(self.dir, "p.png"), self.fit, a, "WASP-50 b", "2.4.0")
        lc = [b for b in seen["boxes"] if "joint:" in b[0]]
        self.assertEqual(len(lc), 1)
        lc_left = lc[0][1].x0
        for text, tb, axb in seen["boxes"]:
            if text.startswith("vs "):
                self.assertLessEqual(tb.x1, axb.x1 + 1, f"{text!r} runs past its panel")
                self.assertLess(tb.x1, lc_left, f"{text!r} runs into the light-curve title")
        footer = [t for t in seen["texts"] if t.startswith("Ephemeris used")]
        self.assertEqual(len(footer), 1)
        self.assertNotIn("…", footer[0])
        self.assertIn("under 1 min now)", footer[0].replace("\n", " "))
        # the window's own figure is back to its size afterwards
        self.assertEqual(tuple(fig.get_size_inches()), (17.0, 6.0))

    def test_stale_banner(self):
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        a = mn.timing_analysis(self.fit["nights"], self.eph, None, PLANET["period"])
        fig = Figure(figsize=(11, 5.4), layout="constrained")
        FigureCanvasAgg(fig)
        mn.draw(fig, self.fit, a, "x", stale=True)
        self.assertIn("OUT OF DATE", fig._suptitle.get_text())
        mn.draw(fig, self.fit, a, "x")
        self.assertIsNone(fig._suptitle)

    def test_fit_inputs_sig(self):
        n = [{"source": "a", "label": "1", "t": np.zeros(5), "use": True},
             {"source": "b", "label": "2", "t": np.zeros(7), "use": True}]
        s1 = mn.fit_inputs_sig(n, "auto", False)
        self.assertEqual(s1, mn.fit_inputs_sig(list(reversed(n)), "auto", False), "order does not matter")
        n[1]["use"] = False
        self.assertNotEqual(s1, mn.fit_inputs_sig(n, "auto", False))
        n[1]["use"] = True
        self.assertNotEqual(s1, mn.fit_inputs_sig(n, "airmass", False))
        self.assertNotEqual(s1, mn.fit_inputs_sig(n, "auto", True))
        # Fable 9d: new data under the same name and count, and a planet value the fit reads
        n[0]["flux"] = np.ones(5)
        s2 = mn.fit_inputs_sig(n, "auto", False)
        n[0]["flux"] = np.ones(5) * 1.001
        self.assertNotEqual(s2, mn.fit_inputs_sig(n, "auto", False))
        pl = {"period": 1.0, "a_rs": 7.5, "t0": 5.0}
        s3 = mn.fit_inputs_sig(n, "auto", False, pl)
        self.assertNotEqual(s3, mn.fit_inputs_sig(n, "auto", False, dict(pl, a_rs=7.6)))
        self.assertNotEqual(s3, mn.fit_inputs_sig(n, "auto", False, dict(pl, period=1.0001)))
        self.assertEqual(s3, mn.fit_inputs_sig(n, "auto", False, dict(pl, t0=6.0)), "T0 only places the O − C")
        # Fable r2: values the fit never reads do not make it stale; ones it does (prior errors) do
        self.assertEqual(s3, mn.fit_inputs_sig(n, "auto", False, dict(pl, logg=4.4, feh=0.1, inc=85.0)))
        self.assertNotEqual(s3, mn.fit_inputs_sig(n, "auto", False, dict(pl, a_rs_err=0.2)))
        n[0]["flux"] = np.array([np.nan, 1, 1, 1, 1.0])
        self.assertEqual(mn.fit_inputs_sig(n, "auto", False), mn.fit_inputs_sig(n, "auto", False), "NaN-safe")


@unittest.skipUnless(HAVE_TK, "needs Tk")
class TestStaleWindow(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        self.root = tk.Tk()
        self.app = _FakeApp(self.root)
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        try:
            self.root.destroy()
        except Exception:
            pass
        shutil.rmtree(self.dir, ignore_errors=True)

    def pump(self, until, timeout=300):
        end = time.time() + timeout
        while time.time() < end:
            self.app.drain()
            self.root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def test_nights_change_marks_fit_stale(self):
        paths = []
        for i, nn in enumerate((100, 102, 105)):
            p = os.path.join(self.dir, f"TOI-2046b_CV_0{i + 1}-OCT-2026_SHOBS-P_transit_fit.csv")
            tui.write_fit_csv(p, single_fit(nn, i + 1), False, {"filter": "CV"})
            paths.append(p)
        page = type("P", (), {"current_planet": lambda s: dict(PLANET), "result": None,
                              "detrend_airmass": type("V", (), {"get": lambda s: True})(),
                              "detrend_time": type("V", (), {"get": lambda s: False})()})()
        w = mn.MultiNightWindow(self.app, page)
        w.add_files(paths)
        self.root.update()
        self.assertIn("disabled", w.use_bound_check.state(), "grayed until a fit has a window-bound night")
        w.mcmc.set("Quick (1,500 steps)")
        w.run_fit()
        self.assertTrue(self.pump(lambda: not w._running))
        self.assertIsNotNone(w.fit, w.prog_text.get())
        self.assertFalse(w._stale)
        self.assertEqual(w._save_why(), "")
        self.assertNotIn("disabled", w.save_csv_button.state())
        self.assertNotIn("disabled", w.corner_button.state())
        self.assertIn("disabled", w.use_bound_check.state(), "no night is window-bound in these data")
        w.pop_out()
        self.root.update()
        pop = w._popouts[0]
        self.assertNotIn("disabled", pop.save_button.state())
        w.open_corner()
        self.root.update()
        cw = w._corner_windows[-1]
        self.assertNotIn("disabled", cw.save_button.state())
        # leave a night out: the fit is out of date, its saves and the corner plot greyed
        first = w.tree.get_children()[0]
        w.tree.selection_set(first)
        w.toggle_selected()
        self.root.update()
        self.assertTrue(w._stale)
        self.assertEqual(w.prog_text.get(), mn.STALE_FIT)
        self.assertEqual(w._save_why(), mn.STALE_SAVE)
        self.assertIn("disabled", w.save_csv_button.state())
        self.assertIn("disabled", w.save_png_button.state())
        self.assertIn("disabled", w.corner_button.state())
        self.assertIn("OUT OF DATE", w.fig._suptitle.get_text())
        self.assertIn("disabled", pop.save_button.state(), "the pop-out's save is grayed too")
        self.assertIn("OUT OF DATE", pop.fig._suptitle.get_text())
        self.assertIn("disabled", cw.save_button.state(), "an open corner plot of the old fit")
        self.assertTrue(cw.stale_text.get().startswith("Out of date"))
        w.save_csv()      # the backstop: nothing written, the reason shown
        self.assertEqual(w.prog_text.get(), mn.STALE_SAVE)
        # put it back: the shown fit matches again
        w.tree.selection_set(w.tree.get_children()[0])
        w.toggle_selected()
        self.root.update()
        self.assertFalse(w._stale)
        self.assertNotIn("disabled", w.save_csv_button.state())
        self.assertNotIn("disabled", w.corner_button.state())
        self.assertIsNone(w.fig._suptitle)
        self.assertNotIn("disabled", cw.save_button.state())
        # a detrend change is a change too; a refit clears it
        w.set_detrend("slope")
        self.root.update()
        self.assertTrue(w._stale)
        w.run_fit()
        self.root.update()
        self.assertIn("disabled", w.save_csv_button.state(), "grayed while the new fit runs")
        # Fable 9d: changing back mid-run must not bring the old plots and saves back over "Fitting…"
        w.set_detrend("auto")
        self.root.update()
        self.assertIn("disabled", w.save_csv_button.state())
        self.assertIsNone(w.fig._suptitle)
        w.set_detrend("slope")
        self.root.update()
        self.assertTrue(self.pump(lambda: not w._running))
        self.assertFalse(w._stale)
        self.assertTrue(w.prog_text.get().startswith("✔"))


if __name__ == "__main__":
    unittest.main()
