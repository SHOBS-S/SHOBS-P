"""2.4.0, John's list of 22 Dec 2026, on the real window: the comp survey held for a catalog, Run pressed meanwhile, a
night near the donut limit, and the period search that waits for its button."""
import math
import os
import sys
import time
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
os.environ["SHOBS_P_NO_UPDATE_CHECK"] = "1"

import photometry_core as core  # noqa: E402
import test_240_s as S  # noqa: E402

HAVE_TK = S.HAVE_TK and S.fits is not None
if HAVE_TK:
    import clearv_app as ca  # noqa: E402
    import test_240_m as M  # noqa: E402
    from test_240_fitin3_c import CAT, find_button  # noqa: E402
    PeriodBase = M.AppCase
else:
    PeriodBase = unittest.TestCase
_Survey = S.TestSurveyInTheApp


@unittest.skipUnless(HAVE_TK, "needs a display and astropy")
class TestHeldSurvey(unittest.TestCase):
    setUpClass = classmethod(_Survey.setUpClass.__func__)
    tearDownClass = classmethod(_Survey.tearDownClass.__func__)
    _setup = _Survey._setup

    def page(self):
        app = self._setup()
        app._preview_token = getattr(app, "_preview_token", 0) + 1
        app._survey_declined = app._survey_hold_state = app._cats_out = None
        app._defocus_asking = app._defocus_asked = None
        app._run_after_survey = False
        for r in ca.COMP_ROLES:
            setattr(app, f"{r}_xy", None)
        app.check_xy = None
        return app

    def until(self, app, cond, timeout=60.0):
        t0 = time.time()
        while time.time() - t0 < timeout:
            app.update()
            if cond():
                return True
            time.sleep(0.02)
        return False

    ESA = {"gaia_depth": {"status": {"esa": "still running"}}}

    def held(self):
        app = self.page()
        app._note_catalogs_out(self.ESA)
        app._suggest_comps()
        self.assertTrue(self.until(app, app._survey_held, 20))
        self.assertIsNone(app._survey_cache)
        self.assertEqual(app.suggested_comps, [])
        return app

    def test_the_catalog_comes_and_the_night_is_read_once(self):
        app = self.held()
        self.assertIn("waiting for Gaia (the ESA archive)", app._suggestions_coming())
        app._catalog_came("Gaia DR4", ("esa",))
        self.assertTrue(self.until(app, lambda: (app._survey_cache or {}).get("state") == "done"))
        self.assertEqual(len(app.suggested_comps), 4)
        # solved again: every star 0.1 px off and one new star: the same survey, the new star offered on the button
        cache = app._survey_cache
        app.chart_placed = [(x + 0.1, y, st) for x, y, st in app.chart_placed]
        new = dict(app.chart_placed[1][2], label="LATE STAR")
        app.chart_placed.append((130.0, 130.0, new))
        with mock.patch.object(app, "_survey_start", side_effect=AssertionError("read again")):
            app._suggest_comps()
        self.assertIs(app._survey_cache, cache)

    def test_run_waits_during_the_hold_and_then_starts(self):
        app = self.held()
        with mock.patch.object(app, "_lights", side_effect=AssertionError("the run started")):
            app.run_photometry()
        self.assertTrue(app._run_after_survey)
        self.assertEqual(app._run_gate()[:14], "Your press is ")
        self.assertEqual(str(app.run_button.cget("text")), "Waiting for comps…")
        started = []
        with mock.patch.object(app, "run_photometry", side_effect=lambda *a, **k: started.append(1)):
            app._catalog_came("Gaia DR4", ("esa",))
            self.assertTrue(self.until(app, lambda: started))
        self.assertFalse(app._run_after_survey)
        app._run_gate()
        self.assertNotEqual(str(app.run_button.cget("text")), "Waiting for comps…")

    def test_run_starts_when_no_survey_comes_of_the_hold(self):
        app = self.held()
        app._run_after_survey = True
        started = []
        with mock.patch.object(app, "run_photometry", side_effect=lambda *a, **k: started.append(1)), \
                mock.patch.object(app, "_suggest_comps", side_effect=RuntimeError("made to fail")):
            app._catalog_came("Gaia DR4", ("esa",))
            self.assertTrue(self.until(app, lambda: started, 20))

    def test_another_image_calls_the_waiting_run_off(self):
        app = self.held()
        app._run_after_survey = True
        app._preview_token += 1
        self.assertFalse(app._survey_held())
        self.assertTrue(self.until(app, lambda: not app._run_after_survey, 20))
        self.assertTrue(any("the page changed while it waited" in t for t in self.lines))

    def test_run_with_comps_and_check_marked_ends_the_hold_for_good(self):
        app = self.held()
        app.comp_xy, app.check_xy = (90.0, 80.0), (270.0, 80.0)
        try:
            self.assertTrue(app._run_without_survey())
            self.assertFalse(app._survey_held())
            app._catalog_came("Gaia DR4", ("esa",))
            with mock.patch.object(app, "_survey_start", side_effect=AssertionError("read by itself")):
                app._suggest_comps()
                self.until(app, lambda: False, 1.5)
            self.assertIsNone(app._survey_cache)
            self.assertEqual(app._recheck_words()[0], "Check comps on the night's frames")
            app.check_comps_again()
            self.assertTrue(self.until(app, lambda: (app._survey_cache or {}).get("state") == "done"))
        finally:
            app.comp_xy = app.check_xy = None

    def test_a_night_near_the_limit_is_decided_before_the_survey(self):
        app = self.page()
        near = {"donut": False, "near": True, "n": 15, "rings": 6, "apart": 0.8, "radius": 6.0, "r95": 12.0}
        core.seed_field_defocus(app.preview, dict(near))
        reads = []
        start = app._survey_start

        def answer(ref, *_a, **_k):
            time.sleep(0.3)
            out = dict(near, donut=True, asked=5, said=3)
            core.seed_field_defocus(ref, out)
            return out
        with mock.patch.object(app, "_night_defocus", side_effect=answer), \
                mock.patch.object(app, "_survey_start",
                                  side_effect=lambda cache, *a, **k: (reads.append(cache["key"]), start(cache, *a, **k))):
            app._suggest_comps()
            self.assertTrue(self.until(app, app._survey_held, 20))
            self.assertTrue(self.until(app, lambda: (app._survey_cache or {}).get("state") == "done"))
            app._suggest_comps()
        self.assertEqual(len(reads), 1)         # one read, with the donut answer
        self.assertIsNotNone(app._donut_apertures())


def two_periods(comps, nights, n=60, p1=0.06, p2=0.37):
    """Points with a short period and a stronger long one."""
    out = M._points(comps, CAT, nights=nights, n=n)
    rng = np.random.default_rng(1)
    for o in out:
        o.flag = ""
        o.jd = float(o.night[2:]) + 0.55 + 0.3 * rng.uniform()
    out.sort(key=lambda o: o.jd)
    for o in out:
        s = (0.05 * math.sin(2 * math.pi * o.jd / p2) + 0.02 * math.sin(2 * math.pi * o.jd / p1) + rng.normal(0, 0.003))
        o.mag, o.target_inst, o.merr = 9.0 + s, -9.0 + s, 0.003
    return out


@unittest.skipUnless(HAVE_TK, "needs a display")
class TestPeriodPage(PeriodBase):
    def open(self, nights=("JD2460950", "JD2460951", "JD2460952", "JD2460953")):
        self.app.min_period.set(core.DEFAULT_MIN_PERIOD)
        self.app.max_period.set(ca.DEFAULT_MAX_PERIOD)
        self.app.mark_periods.set("")
        self.app.skip_flagged.set(False)
        path = self.write("t.cvseries", M._old_meta([M.A, M.B], CAT), two_periods([M.A, M.B], nights))
        self.load(path)
        self.app.draw_output()
        self.app.update()

    def row(self):
        return self.app.summary_vars["period"].get().splitlines()[0]

    def narrow(self):
        app = self.app
        app.min_period.set(0.02)
        app.max_period.set(0.1)
        app.update()
        self.assertTrue(app.period_is_stale())
        app.refit_period()
        app.update()

    def test_a_cut_off_peak_and_the_marked_period_that_settles_it(self):
        app = self.app
        self.open()
        self.narrow()
        self.assertIn("at least as strong", self.row())
        self.assertEqual(app._refit_why(), app.PERIOD_UP_TO_DATE)
        app.mark_periods.set(f"{app.period['period_days']:.5f}")
        app.draw_output()
        app.gates.refresh()
        self.assertTrue(app.period_is_stale())           # a press would lift the doubt, so the button is live
        self.assertEqual(app._refit_why(), "")
        app.refit_period()
        self.assertNotIn("outside the range", self.row())
        self.assertFalse(app.period_is_stale())

    def test_the_wide_search_is_made_once(self):
        self.open()
        real, calls = core.lomb_scargle, []

        def ls(jd, mag, lo, hi, *a, **k):
            calls.append((lo, hi))
            return real(jd, mag, lo, hi, *a, **k)
        self.narrow()
        with mock.patch.object(core, "lomb_scargle", side_effect=ls):   # another narrow range, the same points
            self.app.max_period.set(0.09)
            self.app.refit_period()
        self.assertTrue(self.app.period.get("rival"))
        self.assertNotIn((core.DEFAULT_MIN_PERIOD, ca.DEFAULT_MAX_PERIOD), calls)

    def test_one_usable_night_of_two_is_one_night(self):
        app = self.app
        self.open(nights=("JD2460950", "JD2460951"))
        for o in app.observations:
            if o.night == "JD2460951":
                o.flag = "sat"
        app.skip_flagged.set(True)
        app.refit_period()
        self.assertNotIn("Reliable", self.row())

    def test_a_trim_a_night_and_the_settings_file(self):
        app = self.app
        self.open()
        before = app.period["period_days"]
        app.skip_flagged.set(True)
        for o in app.observations[:30]:
            o.flag = "sat"
        app.period_setting_changed()
        self.assertEqual(app.period["period_days"], before)          # kept, gray, and said
        self.assertEqual(self.row(), app.PERIOD_STALE_ROW)
        said = [ln for ln in app.variables_settings_lines(app.observations) if ln.startswith("Period verdict")]
        self.assertEqual(len(said), 1)
        self.assertIn("not given", said[0])
        self.assertIsNotNone(find_button(app.page_frames[-1], app.REFIT_PERIOD_STALE))
        for o in app.observations[:30]:
            o.flag = ""
        app.period_setting_changed()
        self.assertFalse(app.period_is_stale())


if __name__ == "__main__":
    unittest.main()
