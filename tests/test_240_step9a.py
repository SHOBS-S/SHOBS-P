"""2.4.0 step 9a (2 Dec 2026): beta feedback and the 1 Dec bugs, before Gaia DR4.

#120 Use suggested comps (with the survey's best check star, CK); positions typed anywhere (sexagesimal, J-names,
the solved image's catalogs) and no raw Python errors; the Photometry Target box + Enter; watch stars that strayed
or measured sky; one element set per times CSV and a realistic time-of-extremum error; a variable target's steps
from the check star; the archive's web page / busy answer in plain words; the startup pause (hidden pages' plots)."""
import math
import os
import sys
import types
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import photometry_core as core    # noqa: E402
import ui_watch                   # noqa: E402
import clearv_app                 # noqa: E402

App = clearv_app.App
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(name="clearv_app.py"):
    with open(os.path.join(HERE, name), encoding="utf-8") as fh:
        return fh.read()


def _obs(night, jd, mag, seg="", jump=0, check=None):
    o = core.Obs(jd=jd, mag=mag, merr=0.003, cmag=11.0, kmag=None, airmass=None, path=f"f{jd:.4f}.fit",
                 exptime=60.0, flux_var=1.0, flux_comp=1.0, night=night)
    o.segment, o.jump, o.check_std, o.flag = seg, jump, check, ""
    return o


# ---- positions typed anywhere ----------------------------------------------------------------------------------

class TestPositions(unittest.TestCase):
    def test_ra_hours_decimal_and_sexagesimal(self):
        self.assertAlmostEqual(core.parse_ra_hours("2.803389"), 2.803389)
        h = 2 + 48 / 60 + 12.2 / 3600
        for text in ("02 48 12.2", "02:48:12.2", "2h48m12.2s", " 02 48 12.2 "):
            self.assertAlmostEqual(core.parse_ra_hours(text), h, places=7, msg=text)
        self.assertAlmostEqual(core.parse_ra_hours("02 48"), 2.8)

    def test_dec_decimal_and_sexagesimal(self):
        d = 50 + 52 / 60 + 55 / 3600
        for text in ("+50 52 55", "50:52:55", "50d52m55s", "+50°52'55\""):
            self.assertAlmostEqual(core.parse_dec_deg(text), d, places=7, msg=text)
        self.assertAlmostEqual(core.parse_dec_deg("-05 03 12"), -(5 + 3 / 60 + 12 / 3600))
        self.assertAlmostEqual(core.parse_dec_deg("-0 30 00"), -0.5)   # the sign of a zero-degree Dec is kept
        self.assertAlmostEqual(core.parse_dec_deg("50.881944"), 50.881944)

    def test_plain_sentences_not_python(self):
        for bad, fn in (("abc", core.parse_ra_hours), ("25 00 00", core.parse_ra_hours), ("-2 00", core.parse_ra_hours),
                        ("02 61 00", core.parse_ra_hours), ("91 00 00", core.parse_dec_deg), ("", core.parse_dec_deg)):
            with self.assertRaises(ValueError) as cm:
                fn(bad)
            self.assertNotIn("could not convert", str(cm.exception))

    def test_positions_in_names(self):
        ra, dec, how = core.parse_position("APASS J024812.2+505255")
        self.assertEqual(how, "name")
        self.assertAlmostEqual(ra, 15 * (2 + 48 / 60 + 12.2 / 3600), places=4)
        self.assertAlmostEqual(dec, 50 + 52 / 60 + 55 / 3600, places=4)
        ra2, dec2, _h = core.parse_position("2MASS J02481220+5052548")
        self.assertLess(core.sky_separation_arcsec(ra, dec, ra2, dec2), 2.0)
        self.assertEqual(core.parse_position("02 48 12.2 +50 52 55")[2], "typed")
        self.assertIsNone(core.parse_position("GSC 03308-00462"))

    def test_plain_error(self):
        txt = clearv_app.plain_error(ValueError("could not convert string to float: '02 48 12.2'"))
        self.assertIn("'02 48 12.2' is not a number", txt)
        self.assertIn("02 48 12.2 / +50 52 55", txt)
        self.assertEqual(clearv_app.plain_error(ValueError("Aperture r is not a number. Type a number in that box.")),
                         "Aperture r is not a number. Type a number in that box.")
        self.assertIn("details are in the Log", clearv_app.plain_error(KeyError("x")))

    def test_every_ra_dec_read_accepts_sexagesimal(self):
        src = _src()
        self.assertNotIn("float(self.ra_hours.get())", src)
        self.assertNotIn("float(self.dec_deg.get())", src)
        self.assertNotIn("float(app.ra_hours.get())", src)
        self.assertNotIn("float(app.dec_deg.get())", src)

    def test_app_reads_and_tidies_the_boxes(self):
        fake = types.SimpleNamespace(ra_hours=_Var("02 48 12.2"), dec_deg=_Var("+50 52 55"),
                                     status=_Var(""))
        self.assertAlmostEqual(App._ra_h(fake), 2.803389, places=5)
        self.assertAlmostEqual(App._dec_d(fake), 50.881944, places=5)
        App._radec_box_tidy(fake, fake.ra_hours, "ra")
        App._radec_box_tidy(fake, fake.dec_deg, "dec")
        self.assertEqual(fake.ra_hours.get(), "2.803389")
        self.assertEqual(fake.dec_deg.get(), "+50.88194")
        fake.ra_hours.set("12.5")
        App._radec_box_tidy(fake, fake.ra_hours, "ra")
        self.assertEqual(fake.ra_hours.get(), "12.5")   # a decimal is left exactly as typed
        fake.dec_deg.set("north")
        App._radec_box_tidy(fake, fake.dec_deg, "dec")
        self.assertEqual(fake.dec_deg.get(), "north")
        self.assertIn("not an angle", fake.status.get())


class _Var:
    def __init__(self, v):
        self.v = v

    def get(self):
        return self.v

    def set(self, v):
        self.v = v


class TestStarIdFallbacks(unittest.TestCase):
    def _fake(self, chart=()):
        f = types.SimpleNamespace(chart_placed=list(chart))
        f._found_from_position = lambda *a: App._found_from_position(f, *a)
        f._chart_star_named = lambda name: next((st for _x, _y, st in f.chart_placed if st.get("name") == name), None)
        return f

    def test_a_j_name_simbad_does_not_know(self):
        got = App._position_for_name(self._fake(), "APASS J024812.2+505255")
        self.assertAlmostEqual(got["ra_hours"], 2 + 48 / 60 + 12.2 / 3600, places=5)
        self.assertEqual(got["source"], "the position in its name")
        self.assertFalse(got["in_vsx"])

    def test_the_solved_images_catalog_first(self):
        st = {"name": "APASS J024812.2+505255", "ra": 42.05083, "dec": 50.88194}
        got = App._position_for_name(self._fake([(10, 10, st)]), "APASS J024812.2+505255")
        self.assertEqual(got["source"], "the solved image's catalogs")
        self.assertAlmostEqual(got["dec_deg"], 50.88194)

    def test_an_unknown_name(self):
        self.assertIsNone(App._position_for_name(self._fake(), "My favourite star"))

    def test_lookup_of_a_typed_position_asks_no_service(self):
        src = _src()
        i = src.index("    def lookup_star(self, quiet: bool = False):")
        part = src[i:i + 1500]
        self.assertLess(part.index("core.parse_coordinates(name)"), part.index("core.lookup_target(name)"))
        j = src.index("    def _lookup_done(self, found, error, name: str = \"\", quiet: bool = False):")
        self.assertIn("alt = self._position_for_name(name)", src[j:j + 2500])


# ---- #120 Use suggested comps + CK -------------------------------------------------------------------------

class _App(types.SimpleNamespace):
    pass


def _slots_app(**kw):
    a = _App(mode_key="variables", preview=np.zeros((50, 50)), target_xy=(25.0, 25.0), _survey_cache=None,
             _suggest_waiting_survey=False, _suggest_from_survey=True, suggested_check=None, check_xy=None,
             check_name=_Var(""))
    for r in clearv_app.COMP_ROLES:
        setattr(a, f"{r}_xy", None)
        setattr(a, f"{r}_name", _Var(""))
    a.suggested_comps = [("A", -0.2, 10.0, 10.0), ("B", 0.1, 30.0, 12.0), ("C", 0.3, 40.0, 40.0)]
    a._series_no_survey = lambda: False
    a._use_suggested_plan = lambda: App._use_suggested_plan(a)
    for k, v in kw.items():
        setattr(a, k, v)
    return a


class TestUseSuggestedComps(unittest.TestCase):
    def test_fills_empty_boxes_in_order(self):
        a = _slots_app(suggested_check=("K", 0.2, 5.0, 45.0))
        plan = App._use_suggested_plan(a)
        self.assertEqual([(r, n) for r, n, _x, _y in plan], [("comp", "A"), ("comp2", "B"), ("comp3", "C"),
                                                             ("check", "K")])
        self.assertEqual(App._use_suggested_why(a), "")

    def test_never_replaces_the_user(self):
        a = _slots_app(suggested_check=("K", 0.2, 5.0, 45.0))
        a.comp_name.set("MY STAR")      # typed by the user, not placed yet: still theirs
        a.comp2_xy = (30.0, 12.0)       # B already marked
        a.check_name.set("MY CHECK")
        plan = App._use_suggested_plan(a)
        self.assertEqual([(r, n) for r, n, _x, _y in plan], [("comp3", "A"), ("comp4", "C")])

    def test_greyed_with_reasons(self):
        self.assertIn("still reading", App._use_suggested_why(_slots_app(_suggest_waiting_survey=True)))
        self.assertIn("catalogs only", App._use_suggested_why(_slots_app(_suggest_from_survey=False)))
        self.assertIn("already has its comps", App._use_suggested_why(_slots_app(_series_no_survey=lambda: True)))
        self.assertIn("Solve and mark the Target", App._use_suggested_why(_slots_app(target_xy=None)))
        self.assertIn("Discovery", App._use_suggested_why(_slots_app(mode_key="discovery")))
        self.assertIn("no comps to suggest", App._use_suggested_why(_slots_app(suggested_comps=[])))
        a = _slots_app()
        for r, (x, y) in zip(("comp", "comp2", "comp3"), ((10.0, 10.0), (30.0, 12.0), (40.0, 40.0))):
            setattr(a, f"{r}_xy", (x, y))
        self.assertIn("already marked", App._use_suggested_why(a))

    def test_press_places_through_set_slot(self):
        a = _slots_app(suggested_check=("K", 0.2, 5.0, 45.0))
        a._use_suggested_why = lambda: App._use_suggested_why(a)
        placed = []

        def set_slot(role, xy, name):
            placed.append((role, name))
            setattr(a, f"{role}_xy", xy)
        a._set_slot = set_slot
        a.update_star_panel = a.refresh_preview = lambda: None
        a.log = lambda *x, **k: None
        a.status = _Var("")
        App.use_suggested_comps(a)
        self.assertEqual(placed, [("comp", "A"), ("comp2", "B"), ("comp3", "C"), ("check", "K")])
        self.assertIn("Comp 1 = A", a.status.get())
        self.assertIn("Check = K", a.status.get())


class TestBestCheckStar(unittest.TestCase):
    def _app(self, chart):
        return types.SimpleNamespace(preview=np.zeros((400, 400)), chart_placed=chart, target_xy=(200.0, 200.0),
                                     precalibrated=False, CHECK_HEADROOM=App.CHECK_HEADROOM,
                                     CHECK_MAX_DMAG=App.CHECK_MAX_DMAG, CHECK_MAX_DBV=App.CHECK_MAX_DBV)

    def _survey(self, names, scatter, peaks, out=None):
        return {"index": {n: k for k, n in enumerate(names)}, "scatter": np.array(scatter, float),
                "peak_max": np.array(peaks, float), "window": set(names), "out": out or {}, "frames": 40}

    def test_steadiest_isolated_unsaturated_non_comp(self):
        names = ["C1", "K1", "K2", "K3", "K4"]
        cands = [("C1", -10.0, 100, 100, 0.6), ("K1", -10.1, 300, 100, 0.6), ("K2", -10.2, 100, 300, 0.6),
                 ("K3", -10.0, 300, 300, 0.6), ("K4", -10.0, 320, 200, 1.5)]
        chart = [(x, y, {"mag": 11.0}) for _n, _i, x, y, _b in cands] + [(300, 112, {"mag": 12.0})]  # K1 crowded
        sv = self._survey(names, [0.001, 0.002, 0.003, 0.0035, 0.001], [10000, 10000, 50000, 10000, 10000])
        a = self._app(chart)
        star_of = {n: {"mag": 11.0} for n in names}
        got, why = App._best_check_star(a, sv, cands, {"C1"}, set(names), star_of, {}, -10.0, 0.6, 60000.0, 4.0, 15.0)
        # C1 is a comp; K1 has a neighbour inside its sky ring; K2 is past 75 % of the linear limit; K4 differs in
        # colour by 0.9 -> K3
        self.assertEqual(got[0], "K3")
        self.assertIn("isolated", why)

    def test_none_qualifies(self):
        cands = [("C1", -10.0, 100, 100, 0.6)]
        sv = self._survey(["C1"], [0.001], [1000])
        got, why = App._best_check_star(self._app([]), sv, cands, {"C1"}, {"C1"}, {}, {}, -10.0, 0.6, 60000.0,
                                        4.0, 15.0)
        self.assertIsNone(got)
        self.assertTrue(why.startswith("No check star suggested"))
        self.assertNotIn("⚠", why)

    def test_wired_into_the_page(self):
        src = _src()
        self.assertIn('text="Use suggested comps", command=self.use_suggested_comps', src)
        self.assertIn('items.append(("◯", "Suggested check star CK (thick ring)"', src)
        self.assertIn("self._suggest_from_survey = survey is not None and bool(picks)", src)


# ---- watch stars -------------------------------------------------------------------------------------------

class TestWatchStars(unittest.TestCase):
    def test_a_night_far_fainter_is_left_out(self):
        obs, mags = [], []
        for k, (night, m) in enumerate((("n1", 10.0), ("n2", 10.05), ("n3", 14.9), ("n4", 9.98))):
            for j in range(5):
                obs.append(types.SimpleNamespace(night=night))
                mags.append(m + 0.01 * j)
        o2, m2, gone = core.drop_far_faint_nights(obs, mags, 2.5)
        self.assertEqual([n for n, _d in gone], ["n3"])
        self.assertEqual(len(o2), 15)
        self.assertGreater(gone[0][1], 4.0)

    def test_two_nights_are_not_judged(self):
        obs = [types.SimpleNamespace(night=n) for n in ("a", "b")]
        o2, _m, gone = core.drop_far_faint_nights(obs, [10.0, 15.0], 2.5)
        self.assertEqual((len(o2), gone), (2, []))

    def test_a_bright_night_stays(self):   # a variable brightening is not a wrong spot
        obs = [types.SimpleNamespace(night=n) for n in ("a", "b", "c")]
        _o, _m, gone = core.drop_far_faint_nights(obs, [12.0, 12.1, 9.0], 2.5)
        self.assertEqual(gone, [])

    def test_stray_spot_put_back_before_the_run(self):
        a = types.SimpleNamespace(chart_solution={"x": 1}, preview=np.zeros((500, 500)), chart_placed=[1],
                                  _preview_foreign="", _auto_solved_for=3, _preview_token=3,
                                  watch_list=[{"name": "W", "ra": 1.0, "dec": 2.0}, {"name": "V", "ra": 3.0, "dec": 4.0}],
                                  watch_xy={"W": (100.0, 100.0), "V": (300.0, 300.0)})
        said = []
        a.log = lambda text, **k: said.append(text)
        a._project_to_frame = lambda ra, dec: (175.0, 101.0) if ra == 1.0 else (301.0, 300.0)
        with mock.patch.object(core, "sky_to_pixel", side_effect=lambda ra, dec, sol: (175.0, 101.0) if ra == 1.0
                               else (301.0, 300.5)):
            App._watch_check_spots(a, 5.0)
        self.assertEqual(a.watch_xy["W"], (175.0, 101.0))   # 75 px off: put back
        self.assertEqual(a.watch_xy["V"], (300.0, 300.0))   # within 2 apertures: left alone
        self.assertIn("W (75 px)", said[0])

    def test_not_on_a_frame_solved_before_the_reference_moved(self):
        a = types.SimpleNamespace(chart_solution={"x": 1}, preview=np.zeros((500, 500)), chart_placed=[1],
                                  _preview_foreign="", _auto_solved_for=2, _preview_token=3,
                                  watch_list=[{"name": "W", "ra": 1.0, "dec": 2.0}], watch_xy={"W": (100.0, 100.0)})
        a.log = lambda *x, **k: self.fail("nothing to say")
        App._watch_check_spots(a, 5.0)
        self.assertEqual(a.watch_xy["W"], (100.0, 100.0))


# ---- times of extremum -------------------------------------------------------------------------------------

class TestExtremumFile(unittest.TestCase):
    def test_element_sets(self):
        rows = [{"period_d": 0.14904, "epoch": 2461353.81255, "elements": "typed HJD"},
                {"period_d": 0.14904, "epoch": 2461353.812551, "elements": "typed HJD"},
                {"period_d": 0.149035, "epoch": 2452195.501, "elements": "VSX HJD"},
                {"period_d": float("nan"), "epoch": float("nan")}]
        sets = core.extremum_element_sets(rows)
        self.assertEqual(len(sets), 2)
        self.assertEqual(sets[0][:2], (0.14904, 2461353.81255))
        self.assertEqual(sets[1][2], "HJD")

    def test_save_asks_when_the_elements_differ(self):
        src = _src()
        i = src.index("        sets = core.extremum_element_sets(self._csv_rows())")
        part = src[i:i + 2600]
        self.assertIn('("restate", "Restate all against these elements")', part)
        self.assertIn('"Save on the file\'s elements', part)
        self.assertIn("core.rewrite_extremum_oc(path, self._star(), period, epoch, system, source)", src)

    def test_error_floor_is_half_the_method_spread(self):
        # an asymmetric maximum (fast rise, slow fall): KvW reads late; the error now covers the methods' spread
        rng = np.random.default_rng(3)
        P = 0.149
        t = np.arange(0.0, 0.3, 1.5 / 1440)
        ph = (t / P) % 1.0
        m = 12.0 - 0.08 * np.where(ph < 0.15, ph / 0.15, (1 - ph) / 0.85) ** 2 + rng.normal(0, 0.002, t.size)
        got = core.measure_extremum(t + 2461000.0, m, "max", period=P, t_guess=2461000.0 + P * 1.15, n_boot=60)
        times = [got["poly"]["t"]] + [x["t"] for x in (got["kvw"], got["fourier"]) if x]
        self.assertGreaterEqual(got["err"] + 1e-12, 0.5 * (max(times) - min(times)))


# ---- a variable target's steps --------------------------------------------------------------------------------

class TestVariableSteps(unittest.TestCase):
    def test_from_the_check_star(self):
        pts = ([_obs("n", 1.0 + k / 100, 12.0 + 0.02 * k, check=10.0) for k in range(10)]
               + [_obs("n", 1.2 + k / 100, 12.4 - 0.02 * k, jump=1, check=10.006) for k in range(10)])
        st = core.variable_night_steps(pts, [o.mag for o in pts])["n"][0]
        self.assertEqual(st["from"], "check")
        self.assertAlmostEqual(st["offset"], 0.006, places=4)
        self.assertEqual(core.night_steps_text([st]), "re-center +0.006 (check)")

    def test_gsc_pulsation_at_a_recenter_is_not_a_step(self):
        # GSC 03308-00462 30Nov26: a delta Sct (P 0.149 d), the re-center at its minimum, ~6 points after, no check
        P, amp = 0.149, 0.03
        t = np.arange(0.0, 0.0975, 2.0 / 1440)
        mag = 12.14 + amp * np.cos(2 * np.pi * (t - 0.0975) / P - np.pi)    # faintest at the end
        pts = [_obs("n", 2461000.0 + tt, float(mm), jump=1 if tt > 0.087 else 0) for tt, mm in zip(t, mag)]
        raw = core.night_steps(pts, [o.mag for o in pts])["n"][0]
        self.assertGreater(abs(raw["offset"]), core.FLIP_STEP_MARK)       # the old reading: a "step" ⚠
        st = core.variable_night_steps(pts, [o.mag for o in pts])["n"][0]
        self.assertFalse(st["constrained"])
        text = core.night_steps_text([st])
        self.assertIn("(not constrained)", text)
        self.assertNotIn("⚠", text)
        self.assertEqual(core.constrained_steps({"n": [st]}), {"n": []})   # never lined up

    def test_a_real_step_on_a_quiet_target_still_counts(self):
        rng = np.random.default_rng(5)
        pts = [_obs("n", 1.0 + k / 100, 10.0 + 0.05 * (k >= 20) + rng.normal(0, 0.002), jump=int(k >= 20))
               for k in range(40)]
        st = core.variable_night_steps(pts, [o.mag for o in pts])["n"][0]
        self.assertTrue(st["constrained"])
        self.assertTrue(core.night_steps_text([st]).endswith("⚠"))

    def test_no_hold_from_an_unconstrained_step(self):
        P, amp = 0.149, 0.03
        t = np.arange(0.0, 0.0975, 2.0 / 1440)
        mag = 12.14 + amp * np.cos(2 * np.pi * (t - 0.0975) / P - np.pi)
        pts = [_obs("n", 2461000.0 + tt, float(mm), jump=1 if tt > 0.087 else 0) for tt, mm in zip(t, mag)]
        app = types.SimpleNamespace(_last_flip_signature=False, mode_key="variables")
        self.assertIsNone(App._flip_step_suspect(app, pts, "n"))

    def test_a_check_step_holds_the_save(self):
        pts = ([_obs("n", 1.0 + k / 100, 12.0, check=10.0) for k in range(10)]
               + [_obs("n", 1.2 + k / 100, 12.06, jump=1, check=10.05) for k in range(10)])
        app = types.SimpleNamespace(_last_flip_signature=False, mode_key="variables")
        why = App._flip_step_suspect(app, pts, "n")
        self.assertIn("the check star steps +0.050", why["text"])


# ---- archive answers ---------------------------------------------------------------------------------------

class TestArchiveAnswers(unittest.TestCase):
    def test_web_page_and_busy(self):
        page = b"<!DOCTYPE html><html><head><title>Gaia Archive closed</title>"
        self.assertIn("web page, not data", core.archive_answer_problem(page))
        self.assertIn("busy (too many requests)", core.archive_answer_problem(b"", 429))
        self.assertIn("HTTP 503", core.archive_answer_problem(b"", 503))
        self.assertEqual(core.archive_answer_problem(b"source_id,ra,dec\n1,2,3\n"), "")

    def test_the_esa_query_says_so(self):
        with mock.patch.object(core, "_http_get", return_value=b"<html><body>closed for DR4</body></html>"):
            with self.assertRaises(RuntimeError) as cm:
                core._gaia_esa(10.0, 20.0, 0.2, "V", 17.0, 100, 5.0)
        self.assertIn("answered with a web page", str(cm.exception))
        import urllib.error
        err = urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None)
        with mock.patch.object(core, "_http_get", side_effect=err):
            with self.assertRaises(RuntimeError) as cm:
                core._gaia_esa(10.0, 20.0, 0.2, "V", 17.0, 100, 5.0)
        self.assertIn("busy", str(cm.exception))


# ---- startup pause -------------------------------------------------------------------------------------------

class TestStartupPause(unittest.TestCase):
    def test_slow_report_names_the_ui_thread(self):
        now = [100.0]
        said = []
        w = ui_watch.UIWatch(said.append, main_thread_id=-1, clock=lambda: now[0])
        w.stack_text = lambda: "  File \"clearv_app.py\", line 1, in _fit_photo_panel"
        w.others_text = lambda: ""
        w.last = now[0]
        now[0] += 1.5
        w.check()            # mid-pause: who is holding the window up
        w.beat()             # the pause ends: counted
        now[0] += ui_watch.SLOW_EVERY_S
        w.last = now[0]
        w.check()
        line = [s for s in said if s.startswith("UI thread slow")]
        self.assertTrue(line, said)
        self.assertIn("the UI thread during one:", line[0])
        self.assertIn("_fit_photo_panel", line[0])

    def test_hidden_page_plots_wait(self):
        pages = object()
        shown, other = types.SimpleNamespace(master=pages), types.SimpleNamespace(master=pages)
        app = types.SimpleNamespace(_shown_page=shown, pages=pages)
        on_shown = types.SimpleNamespace(master=types.SimpleNamespace(master=shown))
        on_other = types.SimpleNamespace(master=types.SimpleNamespace(master=other))
        in_window = types.SimpleNamespace(master=types.SimpleNamespace(master=None))
        self.assertFalse(App._canvas_hidden(app, on_shown))
        self.assertTrue(App._canvas_hidden(app, on_other))
        self.assertFalse(App._canvas_hidden(app, in_window))
        app._shown_page = None
        self.assertFalse(App._canvas_hidden(app, on_other))   # before any page is shown: draw as usual

    def test_pages_raised_through_one_place(self):
        src = _src()
        for bad in ("self.page_frames[index].lift()", "self.discovery_page.lift()", "self.credits_page.lift()",
                    "self.transit_page.frame.lift()", "self.page_frames[STEP_OUTPUT].lift()"):
            self.assertNotIn(bad, src)
        self.assertTrue(getattr(clearv_app.FigureCanvasTkAgg, "_shobs_lazy", False))


if __name__ == "__main__":
    unittest.main()


class TestRealWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tempfile
        clearv_app.LOG_FILE = os.path.join(tempfile.gettempdir(), "shobs_p_test_240_step9a.log")
        with mock.patch.object(App, "_save_settings", lambda *a, **k: None):
            cls.app = App()
        cls.app.withdraw()
        cls.app._save_settings = lambda *a, **k: None

    @classmethod
    def tearDownClass(cls):
        try:
            cls.app.destroy()
        except Exception:
            pass

    def test_button_greyed_until_a_survey(self):
        app = self.app
        app.update_idletasks()
        app.gates.refresh()
        self.assertIn("disabled", app.use_suggested_button.state())
        self.assertIn("Solve and mark the Target", app.gates.reason(app.use_suggested_button))

    def test_target_box_enter_without_an_image(self):
        app = self.app
        app.star_id.set("02 48 12.2 +50 52 55")
        app._target_box_enter()
        self.assertIn("Calibrate first", app.status.get())
        app.star_id.set("")

    def test_typed_position_as_star_id(self):
        app = self.app
        app.star_id.set("02 48 12.2 +50 52 55")
        app.lookup_star()
        self.assertAlmostEqual(float(app.ra_hours.get()), 2.803389, places=5)
        self.assertAlmostEqual(float(app.dec_deg.get()), 50.88194, places=4)
        self.assertIn("the position typed", app.status.get())
        app.star_id.set("")
        app.ra_hours.set("")
        app.dec_deg.set("")

    def test_output_plot_waits_for_its_page_then_draws(self):
        app = self.app
        app.show_step(clearv_app.STEP_INPUT)
        app.update_idletasks()
        self.assertTrue(app._canvas_hidden(app.out_canvas.get_tk_widget()))
        before = len(clearv_app._STALE_CANVASES)
        app.out_canvas.draw_idle()
        self.assertIn(app.out_canvas, clearv_app._STALE_CANVASES)
        with mock.patch.object(app.out_canvas, "draw") as drew:
            app.show_step(clearv_app.STEP_OUTPUT)
            app.update_idletasks()
            self.assertTrue(drew.called)
        self.assertNotIn(app.out_canvas, clearv_app._STALE_CANVASES)
        self.assertLessEqual(len(clearv_app._STALE_CANVASES), before)
        app.show_step(clearv_app.STEP_INPUT)
