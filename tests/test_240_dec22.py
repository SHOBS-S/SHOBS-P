"""2.4.0, John's list of 22 Dec 2026: donut nights near the limit (#151), a donut's second lobe is no neighbor, the period
verdict and the search that waits for its button, the first transit fit, the comp survey (catalogs, re-solves, Run), and
the stale or wrong words."""
import math
import os
import sys
import time
import types
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["SHOBS_P_NO_UPDATE_CHECK"] = "1"

import clearv_app as ca  # noqa: E402
import photometry_core as core  # noqa: E402
import transit_ui as tu  # noqa: E402

App = ca.App


def field(shape="sharp", n=24, size=700, seed=3, bright=0.0, noise=4.0):
    """A star field: "sharp" (Gaussian, FWHM 4 px), "ring" (clear donuts) or "knot" (a disc with a bright spot on
    one side: its brightest point well off its middle)."""
    rng = np.random.default_rng(seed)
    img = 200.0 + rng.normal(0, noise, (size, size))
    yy, xx = np.mgrid[0:size, 0:size]
    spots = []
    while len(spots) < n:
        x, y = rng.uniform(50, size - 50, 2)
        if all(math.hypot(x - a, y - b) > 60 for a, b in spots):
            spots.append((x, y))
    for k, (x, y) in enumerate(spots):
        amp = 3000.0 * (1.0 + 0.1 * k)
        dx, dy = xx - x, yy - y
        r = np.hypot(dx, dy)
        if shape == "sharp":
            img += amp * np.exp(-r ** 2 / (2 * 1.7 ** 2))
        else:
            tilt = 1.0 + 0.55 * np.clip(dx / 6.5, -1, 1)
            soft = 1.0 / (1.0 + np.exp(np.minimum((r - 6.5) / 0.9, 60)))
            hole = (1.0 - 0.75 * np.exp(-r ** 2 / (2 * 2.5 ** 2))) if shape == "ring" else 1.0
            img += amp * 0.4 * soft * hole * tilt
            if shape == "knot":   # a bright spot on one side of the disc, as the real night's donuts have
                img += amp * 0.8 * np.exp(-((dx - 5.0) ** 2 + dy ** 2) / (2 * 1.4 ** 2))
    return img.astype(np.float32), spots


class TestDonutsNearTheLimit(unittest.TestCase):
    def test_sharp_field_stays_sharp(self):
        img, _ = field("sharp")
        fd = core.field_defocus(img)
        self.assertFalse(fd["donut"])
        self.assertFalse(fd["near"])
        self.assertLess(fd["apart"], 0.3)

    @staticmethod
    def _few_rings(k):
        """The strict ring test says yes for the first k stars only: a night near the limit."""
        real, asked = core._ring_star, []

        def test(*a, **kw):
            if kw.get("strict", True):
                asked.append(1)
                if len(asked) > k:
                    return None
            return real(*a, **kw)
        return mock.patch.object(core, "_ring_star", side_effect=test)

    def test_soft_donuts_with_hardly_a_ring_are_defocused(self):
        img, spots = field("knot")
        with self._few_rings(4):
            fd = core.field_defocus(img)
        self.assertEqual(fd["rings"], 4)
        self.assertGreater(fd["apart"], core.DONUT_APART)
        self.assertTrue(fd["donut"])
        self.assertTrue(math.isfinite(fd["radius"]) and math.isfinite(fd["r95"]))
        self.assertIsNotNone(core.donut_apertures(fd))
        off = []
        for x, y in spots:
            info = core.recenter_info(img, x + 1.0, y, 13.0)
            off.append(math.hypot(info["x"] - x, info["y"] - y))
        self.assertLess(np.median(off), 1.8)   # the light's own middle (the tilt moves it a little), not the bright edge

    def test_a_few_blends_on_a_sharp_field_change_nothing(self):
        real = core._ring_star
        img, _ = field("sharp")
        ring = {"x": 28.0, "y": 28.0, "r_half": 5.0, "region": None}
        count = []

        def test(*a, **kw):
            if kw.get("strict", True):
                count.append(1)
                return ring if len(count) <= 5 else None
            return real(*a, **kw)
        with mock.patch.object(core, "_ring_star", side_effect=test):
            fd = core.field_defocus(img)
        self.assertEqual(fd["rings"], 5)
        self.assertTrue(fd["near"])        # other frames are asked ...
        self.assertFalse(fd["donut"])      # ... but the centers agree: in focus

    def test_near_the_limit_more_frames_are_asked(self):
        ref = np.zeros((50, 50), np.float32)
        near = {"donut": False, "near": True, "n": 15, "rings": 6, "apart": 0.8, "radius": 6.0, "r95": 12.0}
        yes = dict(near, donut=True, rings=9)
        answers = {0: near, 1: yes, 2: yes, 3: near, 4: yes}
        imgs = {k: np.full((50, 50), k, np.float32) for k in answers}
        with mock.patch.object(core, "field_defocus", side_effect=lambda im: near if im is ref else answers[int(im[0, 0])]):
            got = core.night_defocus(ref, [1, 2, 3, 4], lambda k: imgs[k])
        self.assertTrue(got["donut"])
        self.assertEqual((got["asked"], got["said"]), (5, 3))
        self.assertEqual(core.field_defocus(ref), got)   # kept: the comp check, the aperture test and the run agree

    def test_a_sharp_reference_asks_no_other_frame(self):
        img, _ = field("sharp")
        load = mock.Mock()
        self.assertFalse(core.night_defocus(img, ["a", "b", "c"], load)["donut"])
        load.assert_not_called()

    def test_the_minority_does_not_decide(self):
        ref = np.zeros((40, 40), np.float32)
        near = {"donut": False, "near": True, "n": 15, "rings": 4, "apart": 0.6, "radius": 6.0, "r95": 12.0}
        with mock.patch.object(core, "field_defocus", return_value=near):
            self.assertFalse(core.night_defocus(ref, [1, 2, 3], lambda k: np.zeros((40, 40)))["donut"])

    def test_one_trailed_reference_frame_does_not_decide(self):
        ref = np.zeros((45, 45), np.float32)
        gap = {"donut": True, "near": True, "n": 15, "rings": 0, "apart": 2.2, "radius": 6.0, "r95": 12.0}
        sharp = dict(gap, donut=False, near=False, apart=0.1)
        with mock.patch.object(core, "field_defocus", side_effect=lambda im: gap if im is ref else sharp):
            got = core.night_defocus(ref, ["ref", 2, 3, 4], lambda k: np.zeros((45, 45)), ref_path="ref")
        self.assertFalse(got["donut"])
        self.assertEqual((got["asked"], got["said"]), (4, 1))        # the reference frame votes once

    def test_a_trailed_reference_and_one_sharp_frame(self):
        ref = np.zeros((47, 47), np.float32)
        gap = {"donut": True, "near": True, "n": 15, "rings": 0, "apart": 2.2, "radius": 6.0, "r95": 12.0}
        with mock.patch.object(core, "field_defocus", side_effect=lambda im: gap if im is ref else dict(gap, donut=False)):
            self.assertFalse(core.night_defocus(ref, [1], lambda k: np.zeros((47, 47)))["donut"])

    def test_called_off(self):
        ref = np.zeros((46, 46), np.float32)
        near = {"donut": False, "near": True, "n": 15, "rings": 6, "apart": 0.8, "radius": 6.0, "r95": 12.0}
        load = mock.Mock()
        with mock.patch.object(core, "field_defocus", return_value=near):
            core.night_defocus(ref, [1, 2, 3], load, stop=lambda: True)
        load.assert_not_called()

    def test_the_log_line_says_what_decided(self):
        w = App._defocus_words
        self.assertIn("rings on 12 of 15", w({"r95": 12.0, "n": 15, "rings": 12, "near": False}))
        self.assertIn("3.4 px off", w({"r95": 12.0, "n": 15, "rings": 6, "near": True, "apart": 3.4}))
        self.assertIn("3 of 5 frames", w({"r95": 12.0, "n": 15, "rings": 6, "asked": 5, "said": 3}))


class TestDonutLobeIsNoNeighbor(unittest.TestCase):
    def _app(self, img, xy, radius="13"):
        app = types.SimpleNamespace(
            target_xy=None, comp_xy=xy, preview=img, preview_is_debayered=True, _preview_token=1, _slot_notes={},
            radius=types.SimpleNamespace(get=lambda: radius), comp_name=types.SimpleNamespace(get=lambda: "A"),
            said=[], update_star_panel=lambda: None, _pick_listed=lambda r: False,
            _pick_finding=lambda *a: None)
        app.log = lambda t, **k: app.said.append(t)
        app.status = types.SimpleNamespace(set=lambda t: None)
        return app

    def test_own_lobe_is_not_another_star(self):
        img, spots = field("ring")
        self.assertTrue(core.field_defocus(img)["donut"])
        for xy in spots[:6]:
            app = self._app(img, xy)
            App._neighbor_at_pick(app, "comp")
            self.assertEqual(app.said, [], xy)

    def test_a_real_neighbor_is_still_said(self):
        img, spots = field("ring")
        xy = spots[0]
        app = self._app(img, xy, "20")
        app._pick_sources = (1, [xy, (xy[0] + 15.0, xy[1])])
        App._neighbor_at_pick(app, "comp")
        self.assertEqual(len(app.said), 1)


class TestPeriodVerdict(unittest.TestCase):
    def test_one_night_is_never_reliable(self):
        state, why = ca.period_verdict(0.1, {"fap": 1e-6, "one_night": True})
        self.assertEqual(state, "doubtful")
        self.assertIn("one night only", why[0])

    def test_a_rival_outside_the_range(self):
        state, why = ca.period_verdict(0.108, {"fap": 1e-3, "rival": "a peak at 0.299 d, outside the range you searched, "
                                                                     "is as strong (power 0.47 against 0.47)"})
        self.assertEqual(state, "doubtful")
        self.assertIn("0.299 d", why[0])

    def test_period_rival(self):
        r = ca.period_rival
        self.assertEqual(r({"power": 0.47}, {"period_days": 0.299, "power": 0.47}, 0.02, 0.12)["period"], 0.299)
        self.assertIsNone(r({"power": 0.47}, {"period_days": 0.10, "power": 0.47}, 0.02, 0.12))     # inside
        self.assertIsNone(r({"power": 0.47}, {"period_days": 0.299, "power": 0.40}, 0.02, 0.12))    # weaker
        self.assertIsNone(r(None, {}, 0.02, 0.12))

    def _job(self, lo, hi, known=()):
        rng = np.random.default_rng(5)
        jd = 2461396.5 + np.sort(np.concatenate([d + rng.uniform(0, 0.3, 40) for d in range(6)]))
        y = 0.05 * np.sin(2 * np.pi * jd / 0.37) + 0.02 * np.sin(2 * np.pi * jd / 0.06) + rng.normal(0, 0.003, jd.size)
        nights = [str(int(t)) for t in jd]
        return {"jd": jd, "values": y, "nights": nights, "note": "", "bins_note": "", "minutes": None, "range": (lo, hi),
                "point_jd": jd, "point_values": y, "point_nights": nights, "point_note": "", "night_am": {},
                "corrected": list(y), "usable_nights": nights, "labels": {}, "coords": None, "known": list(known)}

    def test_the_search_looks_past_a_narrow_range(self):
        out = App._period_job(self._job(0.02, 0.1))
        self.assertAlmostEqual(out["period"]["rival"]["period"], 0.37, delta=0.1)
        self.assertNotIn("rival", App._period_job(self._job(0.02, 20.0))["period"])
        p = out["period"]["period_days"]
        self.assertNotIn("rival", App._period_job(self._job(0.02, 0.1, known=[p]))["period"])   # VSX's period

    def test_the_gray_bands_words_stay_inside(self):
        from matplotlib.figure import Figure
        for lo_, hi_, narrow in ((0.02, 0.12, True), (0.02, 20.0, False)):
            ax = Figure().add_subplot()
            self.assertTrue(ca.shade_long_periods(ax, 0.23, np.geomspace(lo_, hi_, 50)))
            self.assertEqual(ax.texts[0].get_ha(), "right" if narrow else "center")


class TestSurveyKeepsItsRead(unittest.TestCase):
    S = staticmethod(lambda cache, stars, cands=(), t=0.0: App._survey_same_stars(None, cache, stars, list(cands), t))
    OLD = [("\x00target", 100.0, 100.0), ("A", 200.0, 200.0), ("B", 300.0, 300.0)]

    def _cache(self, **k):
        return dict({"stars": list(self.OLD), "result": {"_views": {1: 2}}}, **k)

    def test_the_same_list_is_the_same_survey(self):
        self.assertTrue(self.S(self._cache(), list(self.OLD)))

    def test_moved_a_tenth_of_a_pixel_and_renamed(self):
        c = self._cache()
        self.assertTrue(self.S(c, [("\x00target", 100.1, 100.0), ("A2", 200.2, 199.9), ("B", 300.1, 300.0)]))
        self.assertEqual([s[0] for s in c["stars"]], ["\x00target", "A2", "B"])
        self.assertNotIn("_views", c["result"])
        self.assertEqual(c["new"], [])

    def test_new_stars_are_offered_not_read(self):
        c = self._cache()
        stars = list(self.OLD) + [("NEW", 400.0, 400.0), ("FAINT", 500.0, 500.0)]
        self.assertTrue(self.S(c, stars, [("NEW", -9.5), ("FAINT", -5.0)], -9.0))
        self.assertEqual(c["new"], ["NEW"])

    def test_a_name_that_moved_to_another_star(self):
        c = self._cache()
        self.assertTrue(self.S(c, [("\x00target", 100, 100), ("A", 300.0, 300.0)]))
        self.assertEqual(c["stars"][2][0], "A")
        self.assertNotEqual(c["stars"][1][0], "A")   # never two columns under one name

    def test_another_target_is_another_survey(self):
        self.assertFalse(self.S(self._cache(), [("\x00target", 140, 100), ("A", 200, 200), ("B", 300, 300)]))

    def test_a_failed_survey_is_made_again_for_other_stars(self):
        self.assertFalse(self.S(self._cache(result={"error": "x"}), [("\x00target", 100, 100), ("A", 200, 200)]))


class TestSurveyWaitsForCatalogs(unittest.TestCase):
    def _app(self, **k):
        app = types.SimpleNamespace(SURVEY_HOLD_S=90, _late_key=lambda: ("t", "p"), calls=[], preview=np.zeros((3, 3)),
                                    busy=False, _solving=False, mode_key="variables", target_xy=(1, 1),
                                    suggested_comps=[], **k)
        app.after = lambda ms, fn: app.calls.append(fn)
        app.log = lambda t, **kw: app.calls.append(t)
        for n in ("_cats_waited_for", "_survey_hold", "_survey_hold_look", "_note_catalogs_out", "_catalog_came",
                  "_suggestions_coming", "_survey_held"):
            setattr(app, n, types.MethodType(getattr(App, n), app))
        app._say_suggestions_coming = lambda: None
        app._suggest_comps = lambda: app.calls.append("suggest")
        app.update_star_panel = app.refresh_preview = lambda: None
        return app

    DIAG = {"gaia_depth": {"status": {"deep": "ok", "esa": "still running"}}}

    def test_held_until_the_catalog_comes(self):
        app = self._app()
        app._note_catalogs_out(self.DIAG)
        self.assertTrue(app._survey_hold())
        self.assertIn("waiting for Gaia (the ESA archive)", app._suggestions_coming())
        app._survey_hold_look()
        self.assertNotIn("suggest", app.calls)
        app._catalog_came("Gaia DR4", ("esa",))
        app._survey_hold_look()
        self.assertIn("suggest", app.calls)
        self.assertFalse(app._survey_hold())

    def test_held_90_seconds_at_most_and_said(self):
        app = self._app()
        app._note_catalogs_out(self.DIAG)
        self.assertTrue(app._survey_hold())
        app._cats_out["since"] -= 91
        app._survey_hold_look()
        self.assertIn("suggest", app.calls)
        self.assertTrue(any("did not answer within 90 s" in str(c) for c in app.calls))

    def test_a_second_solve_does_not_restart_the_clock(self):
        app = self._app()
        app._note_catalogs_out(self.DIAG)
        first = app._cats_out["since"]
        time.sleep(0.01)
        app._note_catalogs_out(self.DIAG)
        self.assertEqual(app._cats_out["since"], first)

    def test_a_failed_catalog_is_not_waited_for(self):
        app = self._app()
        app._note_catalogs_out({"gaia_depth": {"status": {"deep": "HTTP 500", "esa": "ok"}},
                                "catalog_errors": {"APASS DR9": "timeout"}})
        self.assertFalse(app._survey_hold())


class TestRunDoesNotWait(unittest.TestCase):
    def _app(self, check):
        app = types.SimpleNamespace(_survey_cache={"state": "loading", "key": ("p",)}, check_xy=check, target_xy=(5, 5), preview_path="p",
                                    _survey_held=lambda: False, _comp_roles_marked=lambda: ["comp"], ended=[], said=[])
        app.busy_end = app.ended.append
        app.log = lambda t, **k: app.said.append(t)
        app.update_star_panel = lambda: None
        app._marked_ready = types.MethodType(App._marked_ready, app)
        return app

    def test_comps_and_check_marked(self):
        app = self._app((9, 9))
        self.assertTrue(App._run_without_survey(app))
        self.assertIsNone(app._survey_cache)
        self.assertEqual(app._survey_declined, ("p", (5, 5)))

    def test_without_a_check_it_waits(self):
        app = self._app(None)
        self.assertFalse(App._run_without_survey(app))
        self.assertIsNotNone(app._survey_cache)


class TestWords(unittest.TestCase):
    def test_variables_in_frame(self):
        v = [{"name": f"V{i}"} for i in range(4)]
        app = types.SimpleNamespace(preview=np.zeros((100, 100)), variable_marks=[(10, 10, v[0]), (20, 20, v[1])],
                                    chart_placed=[(10, 10, {"variable": [v[0]]}), (50, 50, {"variable": [v[2]]}),
                                                  (500, 50, {"variable": [v[3]]}), (30, 30, {})])
        self.assertEqual(App._variables_in_frame(app), (3, 2))

    def test_a_dr3_value_of_a_dr4_star_is_called_dr3(self):
        """HD 219134's comp: "V = 8.704 (Gaia DR4, ...)" and, at the end of the same note, "V from Gaia DR3"."""
        def var():
            box = types.SimpleNamespace(v="")
            box.set, box.get = lambda t: setattr(box, "v", t), lambda: box.v
            return box
        star = {"label": "TYC 4006-1008-1", "mag": 8.704, "band": "V", "catalog": "Gaia DR4", "mags": {"V": 8.704},
                "mag_from": {"V": "Gaia DR3"}, "mag_notes": {"V": core.GAIA_OUT_OF_RANGE}}
        app = types.SimpleNamespace(comp_name=var(), comp_mag=var(), star_bands={}, comp_coords={}, seq_auids={}, chart_placed=[1],
                                    _chart_pick_at=lambda xy: star, _slot_name_for=lambda st: st["label"],
                                    _series_star_at=lambda ra, dec: None, _main_star=lambda st: st,
                                    _update_chart_field=lambda: None)
        said = App._fill_from_chart(app, "comp", (1.0, 1.0))
        self.assertIn("(Gaia DR3, outside Gaia's validated range)", said)
        self.assertNotIn("DR4", said)

    def test_a_typed_magnitude_is_not_the_catalogs(self):
        box = types.SimpleNamespace(comp_mag=types.SimpleNamespace(get=lambda: "12.340"))
        self.assertEqual(App._slot_mag_differs(box, "comp", {"mag": 12.367}), 12.34)
        self.assertIsNone(App._slot_mag_differs(box, "comp", {"mag": 12.3401}))
        self.assertIsNone(App._slot_mag_differs(box, "comp", {}))

    def test_ring_and_panel_use_one_test(self):
        app = types.SimpleNamespace(**{f"{r}_xy": None for r in ca.COMP_ROLES},
                                    **{f"{r}_name": types.SimpleNamespace(get=lambda: "") for r in ca.COMP_ROLES})
        app.comp4_xy, app.comp4_name = (102.6, 100.0), types.SimpleNamespace(get=lambda: "000-ABC-1")
        self.assertEqual(App._suggested_at(app, "Gaia X", 100.0, 100.0), "comp4")
        self.assertEqual(App._suggested_at(app, "000-ABC-1", 500.0, 500.0), "comp4")
        self.assertIsNone(App._suggested_at(app, "Gaia X", 110.0, 100.0))

    def test_mono_color(self):
        mono = types.SimpleNamespace(pattern=types.SimpleNamespace(get=lambda: core.MONO), MONO_NO_COLOR=App.MONO_NO_COLOR)
        self.assertIn("mono camera", App._color_why(mono))
        osc = types.SimpleNamespace(pattern=types.SimpleNamespace(get=lambda: "RGGB"), _rgb_channel=None)
        self.assertEqual(App._color_why(osc), "")

    def test_the_harvard_mirror_is_asked_last(self):
        core._SIMBAD_DOWN.clear()
        self.assertEqual([h for h, _w in core._simbad_hosts()][-1], "https://simbad.harvard.edu")


class TestFirstTransitFit(unittest.TestCase):
    def _page(self, **k):
        app = types.SimpleNamespace(busy=False, later=[], log=lambda *a, **kw: None)
        app.after = lambda ms, fn: app.later.append(fn)
        p = types.SimpleNamespace(app=app, report=None, result=None, _fitting=False, night=types.SimpleNamespace(get=lambda: "N1"),
                                  key="airmass", fits=[], FIRST_FIT_POLLS=5, _site_fit_why=lambda: "",
                                  current_planet=lambda: {"name": "x"}, _signature=lambda: ("N1", 200))
        p.detrend_key = lambda: p.key
        p.set_detrend = lambda k_: setattr(p, "key", k_)
        p._settings_key = lambda: (p.key, False)
        p.fit = lambda auto=False: (p.fits.append(auto), setattr(p, "_fitting", True))
        p.first_fit = types.MethodType(tu.TransitPage.first_fit, p)
        for a, v in k.items():
            setattr(p, a, v)
        return p

    def test_it_starts_by_itself_on_auto(self):
        p = self._page()
        p.first_fit("N1")
        self.assertEqual((p.fits, p.key), ([True], "auto"))

    def test_not_for_another_night_a_report_or_a_shown_fit(self):
        for k in ({"night": types.SimpleNamespace(get=lambda: "N2")}, {"report": {}}, {"result": {}},
                  {"_site_fit_why": lambda: "no site"}, {"current_planet": lambda: None}, {"_signature": lambda: ("N1", 5)}):
            p = self._page(**k)
            p.first_fit("N1")
            self.assertEqual(p.fits, [], k)

    def test_it_waits_for_a_job_and_a_changed_setting_calls_it_off(self):
        p = self._page()
        p.app.busy = True
        p.first_fit("N1")
        self.assertEqual(p.fits, [])
        p.app.busy, p.key = False, "none"
        p.app.later.pop()()
        self.assertEqual(p.fits, [])


if __name__ == "__main__":
    unittest.main()
