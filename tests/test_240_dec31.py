"""2.4.0, John 31 Dec 2026 (TOI-2364 b, night of 30-31 Dec):

#168  a comp that drifts all night is no steady comp (Comp health and the comp survey); the noise floor comes from the
      night; the verdict never says "steady" beside a pier column that does not.
#170  with Auto detrend, every robustness refit of other data chooses its own detrend.
#171  every refit in a results window (as the NEB check's), in the Log and in the settings file."""
import inspect
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np  # noqa: E402

import comp_survey as cs  # noqa: E402
import photometry_core as core  # noqa: E402
import transit_core as tc  # noqa: E402
from test_240_u import PLANET, night  # noqa: E402

try:
    import tkinter
    tkinter.Tk().destroy()
    HAVE_TK = True
except Exception:
    HAVE_TK = False


class NightDrift(unittest.TestCase):
    def setUp(self):
        self.t = 2461405.65 + np.arange(200) * 60.0 / 86400
        self.rng = np.random.default_rng(3)

    def test_a_line_is_measured(self):
        x = (self.t - self.t[0]) / np.ptp(self.t)
        d, e = core.night_drift(self.t, 0.020 * x + self.rng.normal(0, 0.004, 200))
        self.assertAlmostEqual(d, 0.020, delta=4 * e)
        self.assertLess(e, 0.002)

    def test_a_flip_step_is_no_drift(self):
        after = np.arange(200) >= 90
        d, e = core.night_drift(self.t, 0.030 * after + self.rng.normal(0, 0.003, 200), after)
        self.assertLess(abs(d), 4 * e)
        # without the sides the same step would read as a drift
        self.assertGreater(core.night_drift(self.t, 0.030 * after + self.rng.normal(0, 0.003, 200))[0], 0.015)

    def test_a_few_bad_points_make_none(self):
        v = self.rng.normal(0, 0.003, 200)
        v[-12:] += 0.2
        self.assertLess(abs(core.night_drift(self.t, v)[0]), 0.006)

    def test_too_little_is_not_judged(self):
        self.assertFalse(np.isfinite(core.night_drift(self.t[:11], np.zeros(11))[0]))
        self.assertFalse(np.isfinite(core.night_drift(self.t[:20], np.arange(20.0))[0]))   # 20 min
        self.assertFalse(np.isfinite(core.night_drift(self.t, np.full(200, np.nan))[0]))

    def test_the_error_is_honest_on_few_points(self):   # Fable S4
        for n, lim in ((16, 1.35), (24, 1.25), (70, 1.2), (300, 1.2)):
            t = 2461405.65 + np.linspace(0, 0.16, n)
            after = np.arange(n) >= n // 2
            z = []
            for _ in range(300):
                d, e = core.night_drift(t, self.rng.normal(0, 0.005, n), after)
                z.append(d / e)
            self.assertLess(1.4826 * float(np.median(np.abs(z))), lim, n)

    def test_order_does_not_matter(self):
        v = 0.02 * (self.t - self.t[0]) / np.ptp(self.t) + self.rng.normal(0, 0.003, 200)
        p = self.rng.permutation(200)
        self.assertAlmostEqual(core.night_drift(self.t, v)[0], core.night_drift(self.t[p], v[p])[0], places=9)

    def test_rule(self):
        self.assertTrue(core.comp_drifts(-0.020, 0.0013, 0.002))
        self.assertFalse(core.comp_drifts(0.012, 0.0013, 0.002))     # John's good fourth comp
        self.assertFalse(core.comp_drifts(0.020, 0.0013, 0.011))     # everything drifts tonight
        self.assertFalse(core.comp_drifts(0.020, 0.0060, 0.002))     # not significant
        self.assertTrue(core.survey_drifts(0.020, 0.0060, 0.002))    # enough for the survey
        for bad in ((float("nan"), 0.001, 0.002), (0.02, float("nan"), 0.002), (0.02, 0.001, float("nan"))):
            self.assertFalse(core.comp_drifts(*bad))


class NoiseFloor(unittest.TestCase):
    def test_from_the_night(self):
        self.assertAlmostEqual(core.comp_noise_floor([0.0042] * 8), 0.0084)
        self.assertEqual(core.comp_noise_floor([0.002] * 8), core.COMP_FLOOR_MIN)
        self.assertEqual(core.comp_noise_floor([0.020] * 8), core.COMP_NOISY_FLOOR)   # a noisy night: as before
        self.assertEqual(core.comp_noise_floor([]), core.COMP_NOISY_FLOOR)

    def test_the_issue_night(self):
        sc = [0.0039, 0.0044, 0.0091, 0.0045, 0.0041, 0.0045, 0.0046]
        self.assertTrue(core.comp_noisy(0.0091, 0.0044, floor=core.comp_noise_floor(sc)))
        self.assertFalse(core.comp_noisy(0.0091, 0.0044))   # the old fixed floor passed it

    def test_wasp43_unchanged(self):   # #121's night: every star is noisy, so the floor stays 10 mmag
        sc = [0.0090, 0.0060, 0.0215, 0.0225, 0.0079, 0.0077, 0.0062, 0.0074, 0.0093]
        self.assertEqual(core.comp_noise_floor(sc), core.COMP_NOISY_FLOOR)


def _series(drift=None, step=None, nights=1, n=150, seed=5, noise=0.004):
    """comp_health input: six stars at 4 mmag; star 2 drifts (mag over the night), star 4 steps at the flip."""
    rng = np.random.default_rng(seed)
    out = []
    for k in range(nights):
        for i in range(n):
            x = i / (n - 1)
            flip = i >= 60
            m = 10.0 + rng.normal(0, noise, 6)
            m[2] += (drift or 0.0) * x
            m[4] += (step or 0.0) * flip
            o = core.Obs(jd=2461405.65 + k + i * 90.0 / 86400, mag=12.0, merr=0.004, cmag=10.0, kmag=None, airmass=1.2,
                         path="", exptime=60.0, flux_var=1.0, flux_comp=1.0, night=f"JD{2461405 + k}")
            o.segment = "flip" if flip else ""
            o.comp_insts = list(m[:4])
            o.spare_insts = {"S5": m[4], "S6": m[5]}
            out.append(o)
    return out


class CompHealth(unittest.TestCase):
    NAMES = ["C1", "C2", "C3", "C4"]

    def _rows(self, **kw):
        h = core.comp_health(_series(**kw), self.NAMES, spare_names=["S5", "S6"])
        return h, {r["label"]: r for r in h["summary"]}

    def test_a_drifter_is_suspect_and_leaves_the_reference(self):
        h, rows = self._rows(drift=0.022)
        self.assertRegex(rows["C3"]["verdict"], r"^SUSPECT: drifts \+0\.02\d through the night$")
        self.assertEqual(h["excluded"], ["C3"])
        for n in ("C1", "C2", "C4", "S5", "S6"):
            self.assertEqual(rows[n]["verdict"], "steady tonight (one night)", n)

    def test_a_steady_night_has_none(self):
        h, rows = self._rows()
        self.assertFalse(h["excluded"])
        self.assertTrue(all(r["verdict"] == "steady tonight (one night)" for r in rows.values()))

    def test_verdict_agrees_with_the_pier_column(self):
        _h, rows = self._rows(step=0.013, noise=0.006)   # over the 10 mmag of "steady", under the 15 of "jumps"
        self.assertNotEqual(rows["S5"]["pier_kind"], "steady")
        self.assertRegex(rows["S5"]["verdict"], r"^steady on each side, but steps \+0\.01\d at the flip \(one night\)$")
        for r in rows.values():
            if r["verdict"].startswith("steady tonight"):
                self.assertEqual(r["pier_kind"], "steady")

    def test_a_drifter_left_out_is_never_called_steady(self):
        # three drift one way and one the other: with all four out, the reference moves towards the one
        obs = _series(drift=0.017)
        for i, o in enumerate(obs):
            x = i / (len(obs) - 1)
            o.spare_insts.update({f"D{k}": 10.0 + 0.001 * ((i * (k + 3)) % 5) - 0.024 * x for k in range(3)})
        h = core.comp_health(obs, self.NAMES, spare_names=["S5", "S6", "D0", "D1", "D2"])
        rows = {r["label"]: r for r in h["summary"]}
        self.assertTrue(h["excluded"])
        for n in h["excluded"]:
            self.assertTrue(rows[n]["verdict"].startswith("SUSPECT"), (n, rows[n]["verdict"]))

    def test_left_out_as_noisy_is_never_called_steady(self):   # Fable S2
        for seed in range(25):
            rng = np.random.default_rng(seed)
            obs = _series(n=100, seed=seed)
            for i, o in enumerate(obs):
                m = [10 + rng.normal(0, 0.004), 10 + rng.normal(0, 0.004), 10 + rng.normal(0, 0.0082),
                     10 + rng.normal(0, 0.004) + 0.045 * i / 99]
                o.comp_insts, o.spare_insts = m, {}
            h = core.comp_health(obs, self.NAMES)
            for r in h["summary"]:
                if r["label"] in h["excluded"]:
                    self.assertTrue(r["verdict"].startswith("SUSPECT"), (seed, r["verdict"]))

    def test_three_stars(self):   # Fable S3: the drifter's echo in the other two does not hide it
        hits = 0
        for seed in range(30):
            obs = _series(drift=0.022, seed=seed)
            for o in obs:
                o.comp_insts, o.spare_insts = o.comp_insts[:3], {}
            rows = {r["label"]: r["verdict"] for r in core.comp_health(obs, ["C1", "C2", "C3"])["summary"]}
            hits += rows["C3"].startswith("SUSPECT: drifts")
            self.assertFalse(rows["C1"].startswith("SUSPECT") or rows["C2"].startswith("SUSPECT"), rows)
        self.assertGreaterEqual(hits, 28)

    def test_two_against_two_is_not_guessed(self):   # Fable round 2 A
        for seed in range(30):
            obs = _series(n=100, seed=seed)
            for i, o in enumerate(obs):
                o.comp_insts, o.spare_insts = list(o.comp_insts), {}
                o.comp_insts[2] += 0.027 * i / 99
                o.comp_insts[3] += 0.027 * i / 99
            for r in core.comp_health(obs, self.NAMES)["summary"]:
                self.assertNotIn("through the night", r["verdict"], seed)

    @unittest.skipUnless(HAVE_TK, "needs a display")
    def test_no_suspect_among_the_good_comps(self):
        import clearv_app as ca
        pier = {"pier_kind": "steady", "pier": "steady +0.006 (1 night)"}
        text = ca.CompHealthWindow._pier_text([
            dict(pier, label="C1", verdict="steady tonight (one night)"),
            dict(pier, label="C3", verdict="SUSPECT: drifts +0.014 through the night")])
        self.assertNotIn("C3", text)
        self.assertIn("C1", text)

    def test_several_nights_keep_their_verdicts(self):
        # the night-to-night verdict stands; the drift is shown, not judged (a campaign's comps are the record)
        _h, rows = self._rows(drift=0.022, nights=3)
        self.assertEqual(rows["C3"]["verdict"], "steady")
        self.assertGreater(rows["C3"]["drift"], 0.015)


class Survey(unittest.TestCase):
    def test_drifting_pick(self):
        d = {"C1": 0.002, "C2": -0.001, "C3": 0.020, "C4": 0.012}
        e = dict.fromkeys(d, 0.003)
        spare = {"s1": 0.003, "s2": -0.002, "s3": 0.001}
        name, got, _ref, n = cs.drifting_pick(d, e, core.survey_drifts, others=spare)
        self.assertEqual((name, got, n), ("C3", 0.020, 6))
        self.assertIsNone(cs.drifting_pick(d, e, core.survey_drifts, others=spare, skip={"C3"}))
        self.assertIsNone(cs.drifting_pick({"a": 0.05}, {"a": 0.001}, core.survey_drifts))   # nothing to compare with

    def test_ensemble_drift(self):
        rng = np.random.default_rng(1)
        jd = 2461405.65 + np.linspace(0, 0.16, 70)
        m = 10 + rng.normal(0, 0.004, (70, 8)) + rng.normal(0, 0.05, 70)[:, None]   # clouds cancel
        m[:, 2] += np.linspace(0, 0.024, 70)
        d, e = cs.ensemble_drift(m, jd, [False] * 70, np.ones(8, bool), core.night_drift)
        self.assertEqual(int(np.argmax(np.abs(d))), 2)
        self.assertTrue(core.survey_drifts(d[2], e[2], core.steadier_quarter(np.abs(np.delete(d, 2)))))
        d, _e = cs.ensemble_drift(m, jd[:5], None, np.ones(8, bool), core.night_drift)
        self.assertFalse(np.isfinite(d).any())


def _tilted(t, tilt=0.03):
    """A re-measured curve with its own slope: Auto's choice for the main data is not the one it wants."""
    return 1.0 + tilt * (t - t.mean()) / np.ptp(t)


class OwnDetrend(unittest.TestCase):
    def setUp(self):
        self.t, self.f, self.e, _am, self.after = night(noise=0.0015)
        self.am = 1.3 - 2.0 * (self.t - self.t[0]) + 20 * (self.t - self.t[0]) ** 2
        self.summary = {"depth": (0.01, 0.0005), "tc": (2461000.70, 0.0008)}

    def _run(self, auto):
        return tc.robustness_check(self.t, self.f, self.e, self.am, PLANET, self.summary, (False, False, False),
                                   measured=[("aperture", "aperture r 17.6 px", _tilted(self.t))], detrend_auto=auto)

    def test_auto_gives_the_refit_its_own(self):
        auto, hand = self._run(True), self._run(False)
        a = next(r for r in auto["rows"] if r["group"] == "aperture")
        h = next(r for r in hand["rows"] if r["group"] == "aperture")
        self.assertEqual(h["detrend"], "none")          # picked by hand: kept
        self.assertNotEqual(a["detrend"], "none")       # Auto: its own
        self.assertLess(a["rms"], 0.6 * h["rms"])
        self.assertLess(abs(a["tc"] - 2461000.70), abs(h["tc"] - 2461000.70) + 1e-9)
        self.assertLess(auto["spread"]["depth"], hand["spread"]["depth"])
        self.assertIn("Detrend: Auto chose another one than the fit's (none) for 1 of", auto["note"])
        self.assertNotIn("Auto chose another", hand["note"])
        self.assertTrue(tc.robustness_text(auto, ascii_only=True).isascii())

    def test_detrend_rows_keep_theirs(self):
        rob = self._run(True)
        for r in rob["rows"]:
            if r["group"] == "detrend":
                self.assertEqual(r["label"], f"detrend {r['detrend']}")

    def test_no_airmass_where_the_fit_had_none(self):
        rob = tc.robustness_check(self.t, self.f, self.e, self.am, PLANET, self.summary, (False, False, False),
                                  allow_airmass=False, detrend_auto=True,
                                  measured=[("aperture", "aperture r 17.6 px", _tilted(self.t))])
        self.assertFalse(any("airmass" in r["detrend"] for r in rob["rows"]))

    def test_cancel_inside_a_refit(self):   # Fable S6
        import threading
        ev = threading.Event()
        real = tc._choice_row
        n = [0]

        def row(*a, **k):
            n[0] += 1
            if n[0] == 9:   # in the first refit, after the six of the BIC table
                ev.set()
            return real(*a, **k)
        with mock.patch.object(tc, "_choice_row", side_effect=row):
            with self.assertRaisesRegex(RuntimeError, "Canceled"):
                tc.robustness_check(self.t, self.f, self.e, self.am, PLANET, self.summary, (False, False, False),
                                    detrend_auto=True, cancel=ev)
        self.assertLessEqual(n[0], 10)

    def test_cancel_inside_one_fit(self):   # Fable round 2 B
        import threading
        ev = threading.Event()
        real = tc.TransitProblem.residual_vector
        n = [0]

        def res(prob, x):
            n[0] += 1
            if n[0] == 40:
                ev.set()
            return real(prob, x)
        with mock.patch.object(tc.TransitProblem, "residual_vector", res):
            with self.assertRaisesRegex(RuntimeError, "Canceled"):
                tc.lsq_fit(self.t, self.f, self.e, self.am, PLANET, detrend_auto=True, cancel=ev)
        self.assertLess(n[0], 60)

    def test_the_page_passes_autos_choice(self):
        import transit_ui
        self.assertIn("detrend_auto=bool(choice)", inspect.getsource(transit_ui.TransitPage._robust_start))


class CompCheckOwnDetrend(unittest.TestCase):
    """John 31 Dec: the comp check (the "(comps)" error) as the Robustness check."""

    def setUp(self):
        self.t, self.f, self.e, _am, _after = night(noise=0.0015)
        self.am = 1.3 - 2.0 * (self.t - self.t[0]) + 20 * (self.t - self.t[0]) ** 2
        x = (self.t - self.t.mean()) / np.ptp(self.t)
        # A and B drift opposite ways and cancel in the set of three: without either, the night has a slope of its own
        self.cm = np.column_stack([10 + 0.03 * x, 10 - 0.03 * x, np.full(self.t.size, 10.0)])
        self.summary = {"depth": (0.01, 0.0005), "tc": (2461000.70, 0.0008)}

    def _run(self, auto, **kw):
        return tc.leave_one_comp_out(self.t, self.f, self.e, self.am, self.cm, ["A", "B", "C"], PLANET, self.summary,
                                     detrend_airmass=False, detrend_auto=auto, **kw)

    def test_each_its_own(self):
        auto, hand = self._run(True), self._run(False)
        self.assertEqual({f["detrend"] for f in hand["fits"]}, {"none"})
        d = {f["name"]: f["detrend"] for f in auto["fits"]}
        self.assertNotEqual(d["A"], "none")
        self.assertNotEqual(d["B"], "none")
        self.assertEqual(d["C"], "none")
        self.assertEqual(auto["ref"]["detrend"], "none")
        self.assertAlmostEqual(auto["ref"]["depth"], hand["ref"]["depth"])   # the reference is the fit's own
        self.assertLess(auto["comp_err"]["tc"], hand["comp_err"]["tc"])
        self.assertIn("Auto chose another detrend than the fit's (none) without A (", auto["note"])
        self.assertNotIn("C (", auto["note"])
        self.assertNotIn("Auto chose", hand["note"])

    def test_a_night_between_two_detrends_does_not_switch(self):   # Fable: steady comps, a slope at Auto's edge
        for seed in range(100, 106):
            t, f, e, _a, _b = night(noise=0.002, seed=seed)
            rng = np.random.default_rng(seed)
            x = (t - t.mean()) / np.ptp(t)
            cm = 10 + rng.normal(0, 0.002, (t.size, 4))
            f = f * (1 + 0.0022 * x) * 10 ** (0.4 * (tc.set_ensemble(cm) - 10))
            main = tc.lsq_fit(t, f, e, self.am, PLANET, detrend_auto=True)
            da, dt, dq = main["detrend_flags"]
            r = tc.leave_one_comp_out(t, f, e, self.am, cm, list("ABCD"), PLANET,
                                      {"depth": main["depth"], "tc": (main["p"]["tc"], main["err"]["tc"])},
                                      detrend_airmass=da, detrend_time=dt, detrend_curve=dq, detrend_auto=True)
            self.assertEqual({q["detrend"] for q in r["fits"]}, {r["ref"]["detrend"]}, seed)
            self.assertNotIn("Auto chose", r["note"])

    def test_cancel(self):
        import threading
        ev = threading.Event()
        real = tc._choice_row

        def row(*a, **k):
            ev.set()
            return real(*a, **k)
        with mock.patch.object(tc, "_choice_row", side_effect=row):
            with self.assertRaisesRegex(RuntimeError, "Canceled"):
                self._run(True, cancel=ev)

    def test_the_page_passes_autos_choice(self):
        import transit_ui
        self.assertIn('detrend_auto=bool(r.get("detrend_choice"))',
                      inspect.getsource(transit_ui.TransitPage._start_comp_check))


class EveryRefit(unittest.TestCase):
    def test_rows(self):
        t, f, e, am, _a = night(noise=0.0015)
        rob = tc.robustness_check(t, f, e, am, PLANET, {"depth": (0.01, 0.0005), "tc": (2461000.70, 0.0008)},
                                  (True, False, False), measured=[("sky", "sky ring 47.5–62.5 px", _tilted(t, 0.01))])
        rows = tc.robustness_rows(rob)
        self.assertEqual(len(rows), len(rob["rows"]) + 1)
        self.assertTrue(rows[0]["ref"])
        self.assertIsNone(rows[0]["ddepth"])
        self.assertEqual(sum("depth" in r["most"] for r in rows), 1)
        self.assertEqual(sum("Tc" in r["most"] for r in rows), 1)
        for r, src in zip(rows[1:], rob["rows"]):
            self.assertAlmostEqual(r["dtc_min"], (src["tc"] - rob["ref"]["tc"]) * 1440)
            line = tc.robustness_row_text(r, flip=True)
            for bit in (src["label"], "rms", "detrend", "flip step no"):
                self.assertIn(bit, line)
        self.assertEqual(tc.robustness_rows(None), [])


@unittest.skipUnless(HAVE_TK, "needs a display")
class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import clearv_app as ca
        cls.app = ca.App()
        cls.app.update()

    @classmethod
    def tearDownClass(cls):
        cls.app.destroy()

    def _result(self, tilt=0.03, **kw):
        t, f, e, am, after = night(noise=0.0015)
        rob = tc.robustness_check(t, f, e, am, PLANET, {"depth": (0.01, 0.0005), "tc": (2461000.70, 0.0008)},
                                  (False, False, False), measured=[("aperture", "aperture r 17.6 px",
                                                                    _tilted(t, tilt))], **kw)
        return {"summary": {"depth": (0.01, 0.0005), "tc": (2461000.70, 0.0008)}, "robust": rob, "flags": [],
                "planet": {"name": "TOI-2364 b"}}

    def test_button_and_window(self):
        import transit_ui
        tp = self.app.transit_page
        tp.result = None
        self.app.gates.refresh()
        self.assertIn("disabled", tp.robust_table_button.state())
        self.assertIsNone(tp.open_robustness_results())
        tp.result = r = self._result()
        self.app.gates.refresh()
        self.assertNotIn("disabled", tp.robust_table_button.state())
        w = tp.open_robustness_results()
        self.app.update()
        kids = w.tree.get_children()
        self.assertEqual(len(kids), len(r["robust"]["rows"]) + 1)
        self.assertEqual(w.tree.set(kids[0], "label"), "The night as fitted")
        self.assertNotIn("step", w.tree["columns"])   # no flip that night
        self.assertIn("⚠ Robustness:", w.verdict.get())
        self.assertIn("formal error", w.verdict.get())
        # a second opening replaces the first window
        w2 = tp.open_robustness_results()
        self.assertFalse(w.win.winfo_exists())
        self.assertTrue(w2.win.winfo_exists())
        w2.win.destroy()
        r["robust"] = dict(r["robust"], flags=[f for f in r["robust"]["flags"] if f[0] != "warn"])
        self.assertTrue(transit_ui.RobustnessWindow.verdict_text(r["robust"]).startswith("Within the formal errors"))
        r["robust"] = dict(r["robust"], inconclusive=True, no_transit=True)
        self.assertTrue(transit_ui.RobustnessWindow.verdict_text(r["robust"]).startswith("Inconclusive: no transit"))
        tp.result = None
        self.app.gates.refresh()

    def test_goes_with_its_fit(self):   # Fable S5
        tp = self.app.transit_page
        tp.result = self._result()
        w = tp.open_robustness_results()
        self.app.update()
        tp._update_robust_button()
        self.assertTrue(w.win.winfo_exists())
        tp.result = None
        tp.draw(placeholder="Not fitted yet: press Fit transit.")
        self.assertFalse(w.win.winfo_exists())

    def test_done_opens_it_and_logs_every_refit(self):
        tp = self.app.transit_page
        r = self._result(detrend_auto=True)
        rob = r.pop("robust")
        tp.result = r
        tp._robust_token = tok = object()
        tp._fit_signature = tp._signature()
        lines = []
        with mock.patch.object(self.app, "log", side_effect=lambda t_, *a, **k: lines.append(t_)):
            tp._robust_done(tok, r, rob, None)
        self.app.update()
        self.assertTrue(tp.robust_window.win.winfo_exists())
        every = next(t_ for t_ in lines if t_.startswith("Robustness check, every refit"))
        self.assertEqual(every.count("\n"), len(rob["rows"]) + 1)
        tp.robust_window.win.destroy()
        tp.result = None

    def test_comp_health_has_the_drift(self):
        import clearv_app as ca
        h = core.comp_health(_series(drift=0.022), CompHealth.NAMES, spare_names=["S5", "S6"])
        w = ca.CompHealthWindow(self.app, h)
        self.app.update()
        row = next(i for i in w.table.get_children() if w.table.set(i, "star") == "C3")
        self.assertRegex(w.table.set(row, "drift"), r"^\+0\.02\d$")
        w.table.winfo_toplevel().destroy()


if __name__ == "__main__":
    unittest.main()
