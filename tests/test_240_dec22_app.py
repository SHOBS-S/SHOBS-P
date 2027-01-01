"""2.4.0, John's list of 22 Dec 2026, on the real window: the comp survey held for a catalog, Run pressed meanwhile, a
night near the donut limit, and the period search that waits for its button."""
import math
import os
import shutil
import sys
import tempfile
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

    def test_on_the_output_page_it_waits_for_the_photometry_page(self):   # John, 31 Dec: it read while he was saving
        app = self.page()
        app._survey_due = None
        try:
            app.current_step = ca.STEP_OUTPUT
            with mock.patch.object(app, "_survey_start", side_effect=AssertionError("read on the Output page")):
                app._suggest_comps()
                self.until(app, lambda: False, 1.0)
            self.assertIsNone(app._survey_cache)
            self.assertEqual(app.suggested_comps, [])
            self.assertIsNotNone(app._survey_due)
            app.busy = True                         # Fable: a job still runs: it starts when that ends
            app.show_step(ca.STEP_PHOTO)
            self.until(app, lambda: False, 1.0)
            self.assertIsNone(app._survey_cache)
            app.busy = False
            self.assertTrue(self.until(app, lambda: (app._survey_cache or {}).get("state") == "done"))
            self.assertEqual(len(app.suggested_comps), 4)
            self.assertIsNone(app._survey_due)
            # another image by then: nothing is read for the old one
            app._survey_cache, app._survey_due = None, ("another.fits", 0)
            with mock.patch.object(app, "_suggest_comps", side_effect=AssertionError("the old image")):
                app._survey_when_shown()
            self.assertIsNone(app._survey_due)
        finally:
            app.current_step, app.busy = 0, False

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


class TestEarlierSeriesFile(unittest.TestCase):
    """The magnitudes an earlier series of the star uses (HD 219134: 8.728 where tonight's catalogs say 8.704)."""

    def tree(self, files):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        for rel, (mag, n) in files.items():
            path = os.path.join(root, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            core.save_series(path, M._old_meta([M.A], {M.A: mag}), M._points([M.A], {M.A: mag}, nights=("JD2460950",), n=n))
        night = os.path.join(root, "HD219134", "21Dec26", "Lights")
        os.makedirs(night)
        return root, os.path.join(night, "f1.fits")

    def test_the_biggest_real_series_wins(self):
        root, light = self.tree({"HD219134/MC/Series/HD_219134v2.3.0.cvseries": (8.728, 60),
                                 "HD219134/MC/Series/HD_219134v2.3.0_prev.cvseries": (8.1, 90),
                                 "HD219134/MC/TEST 240 Series/HD_219134_240.cvseries": (8.2, 90),
                                 "HD219134/MM Series/HD_219134.cvseries": (8.3, 10),
                                 "HD219134/MM Series/HD_2191349.cvseries": (8.4, 99)})
        got = ca.earlier_series_mags(light, "HD 219134")
        self.assertEqual(os.path.basename(got["path"]), "HD_219134v2.3.0.cvseries")
        comp = got["stars"][0]
        self.assertEqual((comp["name"], comp["mag"], comp["check"]), (M.A, 8.728, False))
        self.assertAlmostEqual(comp["ra"], M.POS[M.A][0])
        self.assertTrue(got["stars"][-1]["check"])
        self.assertIsNone(ca.earlier_series_mags(light, "HD 219134", band="SR"))      # another band's magnitudes

    def test_none_or_damaged(self):
        root, light = self.tree({})
        self.assertIsNone(ca.earlier_series_mags(light, "HD 219134"))
        os.makedirs(os.path.join(root, "HD219134", "Series"))
        with open(os.path.join(root, "HD219134", "Series", "HD_219134.cvseries"), "w") as fh:
            fh.write('{"format": "x", "meta": {"comp')
        self.assertIsNone(ca.earlier_series_mags(light, "HD 219134"))
        self.assertIsNone(ca.earlier_series_mags("", "HD 219134"))


@unittest.skipUnless(HAVE_TK, "needs a display")
class TestTypedMagnitudes(PeriodBase):
    def open(self, saved, nights=("JD2460950",)):
        path = self.write("HD_219134.cvseries", M._old_meta([M.A], {M.A: 8.704}),
                          M._points([M.A], {M.A: 8.704}, nights=nights))
        self.load(path)
        if not saved:
            self.app.series_path = ""
        self.app.update_star_panel()

    def type_mag(self, text):
        app = self.app
        app._mag_before("comp")
        app.comp_mag.set(text)
        app._mag_key("comp")
        app._mag_box_done("comp", enter=True)
        app.update()

    def test_one_unsaved_night_takes_what_is_typed(self):
        app = self.app
        self.open(saved=False)
        before = [o.mag for o in app.observations]
        self.type_mag("8.728")
        self.assertEqual(app.comp_mag.get(), "8.728")
        self.assertEqual(app._v_disagree, {})
        for a, o in zip(before, app.observations):
            self.assertAlmostEqual(o.mag - a, 0.024, places=6)       # the points follow: one scale
        self.assertTrue(self.said("the points measured so far follow"))

    def test_a_saved_series_keeps_its_own_and_says_you_typed(self):
        app = self.app
        for saved, nights in ((True, ("JD2460950",)), (False, ("JD2460950", "JD2460951"))):
            self.open(saved, nights)
            before = [o.mag for o in app.observations]
            self.type_mag("8.728")
            self.assertEqual(app.comp_mag.get(), "8.704")
            self.assertIn("you typed 8.728", app._series_v_note("comp"))
            self.assertEqual([o.mag for o in app.observations], before)

    def test_a_catalog_value_never_moves_even_a_new_series(self):
        app = self.app
        self.open(saved=False)
        app._mag_typed = {}
        app.comp_mag.set("8.690")
        app.update_star_panel()
        self.assertEqual(app.comp_mag.get(), "8.704")
        self.assertIn("comp", app._v_disagree)

    def test_enter_and_a_decimal_comma(self):
        app = self.app
        self.open(saved=False)
        before = app.observations[0].mag
        with mock.patch.object(app, "focus_get", lambda: app.star_row_widgets["comp"][2]):   # the box keeps the keyboard
            self.type_mag("8,728")
        self.assertAlmostEqual(app.observations[0].mag - before, 0.024, places=6)

    def test_a_catalog_value_between_two_keys_is_not_typed(self):
        app = self.app
        self.open(saved=False)
        app.comp_mag.set("8.690")          # a late catalog answer, with the keyboard in the box ...
        app._mag_before("comp")            # ... then an arrow key
        app._mag_key("comp")
        self.assertEqual(app._mag_was_typed("comp", 8.690), "")

    def test_another_window_in_front_is_not_leaving_the_box(self):
        app = self.app
        self.open(saved=False)
        before = app.observations[0].mag
        app._mag_before("comp")
        app.comp_mag.set("1")
        app._mag_key("comp")
        with mock.patch.object(app, "focus_get", lambda: None):
            app._mag_box_done("comp")
            app.update()
        self.assertEqual(app.observations[0].mag, before)

    def test_a_save_takes_the_number_still_in_its_box(self):
        app = self.app
        self.open(saved=False)
        app._mag_before("comp")
        app.comp_mag.set("8.728")
        app._mag_key("comp")
        path = os.path.join(self.dir, "HD_219134_new.cvseries")
        with mock.patch.object(app, "focus_get", lambda: app.star_row_widgets["comp"][2]):
            app._write_series(path)
        meta, _pts = core.load_series(path)
        self.assertEqual((meta["comp_mag"], meta["comp_catalog_mags"][M.A]), ("8.728", 8.728))

    def test_the_check_star_and_closing(self):
        app = self.app
        self.open(saved=False)
        before = [o.mag for o in app.observations]
        app._mag_before("check")
        app.check_mag.set("9.830")
        app._mag_key("check")
        app._mag_box_done("check", enter=True)
        app.update()
        self.assertEqual(app.check_mag.get(), "9.830")
        self.assertEqual([o.mag for o in app.observations], before)     # its own magnitude: no point moves
        app._mag_key("check")                                            # Tab, an arrow: no change, nothing typed
        app.observations = []
        app._clear_series_state()
        self.assertEqual(app._mag_typed, {})
        app._mag_key("check")
        self.assertEqual(app._mag_typed, {})

    def test_one_press_takes_the_earlier_series_magnitudes(self):
        app = self.app
        app.preview = np.zeros((50, 50), np.float32)
        app.preview_path = "/x/21Dec26/Lights/f.fits"
        app.star_id.set("HD 219134")
        app.comp_name.set(M.A)
        app.comp_mag.set("8.704")
        app.comp_xy, app.check_xy = (10.0, 10.0), None
        found = {"path": "/x/MC/Series/HD_219134v2.3.0.cvseries",
                 "stars": [{"name": M.A, "names": [M.A], "ra": None, "dec": None, "mag": 8.728, "check": False}]}
        try:
            with mock.patch.object(ca, "earlier_series_mags", return_value=found):
                app._earlier_cache = None
                app.update_star_panel()
                for _ in range(200):
                    app.update()
                    if app._earlier_mags():
                        break
                    time.sleep(0.01)
                app.update_star_panel()
                self.assertTrue(app.earlier_mags_button.winfo_manager())
                self.assertIn("uses 8.728 for Comp 1 (the box has 8.704)", app._earlier_mags_tip())
                app.use_earlier_mags()
                self.assertEqual(app.comp_mag.get(), "8.728")
                self.assertEqual(app._mag_was_typed("comp", 8.728), "your series HD_219134v2.3.0")
                self.assertFalse(app.earlier_mags_button.winfo_manager())
        finally:
            app.preview, app.preview_path, app.comp_xy, app._earlier_cache = None, None, None, None
            app.star_id.set("")


@unittest.skipUnless(HAVE_TK, "needs a display")
class TestSavedUnderAnotherStarsName(PeriodBase):
    """John, 22 Dec 2026: 2MASS J0248 saved as HD219134\\MM Series\\HD_219134_No-V_MM.cvseries, with nothing said."""

    def place(self, *parts):
        path = os.path.join(self.dir, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        return path

    def test_what_belongs_to_whom(self):
        f = ca.series_name_of_another_star
        new = self.place("HD219134", "MM Series", "HD_219134_No-V_MM.cvseries")
        self.assertEqual(f(new, "2MASS J02481220+5052548"), "HD219134")
        self.assertEqual(f(new, "HD 219134"), "")
        self.assertEqual(f(self.place("HD219134", "MM Series", "my night.cvseries"), "SZ Lyn"), "")
        self.assertEqual(f(self.place("SZ Lyn", "Series", "SZ_Lyn.cvseries"), "SZ Lyn"), "")
        self.assertEqual(f(new, "HD 219134 b"), "")                                      # its planet
        self.assertEqual(f(self.place("HD219134", "MM_HD_219134.cvseries"), "SZ Lyn"), "HD219134")
        for night in ("7Dec26", "1-2Oct26", "20 Oct 26", "2026"):
            self.assertEqual(f(self.place(night, f"{night}_x.cvseries"), "SZ Lyn"), "", night)
        core.save_series(new, dict(M._old_meta([M.A], {M.A: 8.7}), star_id="HD 219134"), M._points([M.A], {M.A: 8.7}))
        self.assertEqual(f(new, "2MASS J02481220+5052548"), "HD 219134")
        self.assertEqual(f(new, "hd219134"), "")
        old = ca.series_file_star(new)
        self.assertEqual(f(new, "Gliese 892", old["ra_hours"], old["dec_deg"]), "" if old["ra_hours"] else "HD 219134")

    def test_save_series_asks_and_keeps_the_other_file(self):
        app = self.app
        theirs = self.place("HD219134", "MM Series", "HD_219134.cvseries")
        core.save_series(theirs, dict(M._old_meta([M.A], {M.A: 8.7}), star_id="HD 219134"), M._points([M.A], {M.A: 8.7}))
        before = open(theirs, "rb").read()
        self.load(self.write("SZ_Lyn.cvseries", dict(M._old_meta([M.A], {M.A: 8.7}), star_id="SZ Lyn"),
                             M._points([M.A], {M.A: 8.7})))
        app.star_id.set("SZ Lyn")
        mine = self.place("SZ Lyn", "SZ_Lyn_MM.cvseries")
        names = iter([theirs, mine])
        with mock.patch.object(ca.filedialog, "asksaveasfilename", side_effect=lambda **k: next(names)), \
                mock.patch.object(ca, "ask_choice", return_value="name") as ask:
            app.save_series()
        self.assertEqual(ask.call_count, 1)
        self.assertIn("holds a series of HD 219134, but the open series is SZ Lyn", ask.call_args[0][2])
        self.assertEqual(open(theirs, "rb").read(), before)
        self.assertTrue(os.path.isfile(mine))
        for answer in ("stop", "save"):
            app._prev_kept.add(os.path.normcase(os.path.abspath(theirs)))
            with mock.patch.object(ca.filedialog, "asksaveasfilename", return_value=theirs), \
                    mock.patch.object(ca, "ask_choice", return_value=answer):
                app.save_series()
            if answer == "stop":
                self.assertEqual(open(theirs, "rb").read(), before)
        self.assertEqual(open(theirs[:-9] + "_backup.cvseries", "rb").read(), before)   # kept for good


if __name__ == "__main__":
    unittest.main()
