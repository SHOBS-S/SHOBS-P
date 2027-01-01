"""2.4.0, John's nits of 31 Dec 2026 (TOI-2364 b and LCO Texas sq41): the Transit fit page's result line wraps in the
page's width; the robustness window's last line says no number its cautions give already; a comp that is a close double
keeps its own name and magnitude in the series' star record (TYC 4006-454-1, V 7.11, and -2, V 9.12)."""
import os
import sys
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
os.environ["SHOBS_P_NO_UPDATE_CHECK"] = "1"

import clearv_app as ca  # noqa: E402
import photometry_core as core  # noqa: E402
import star_record as sr  # noqa: E402
import test_240_dec31 as D  # noqa: E402
import test_240_n as N  # noqa: E402
import transit_core as tc  # noqa: E402
import transit_ui as tu  # noqa: E402

RA, DEC = 347.53960786, 57.44820566


def tyc(name, v, dra=0.0, ddec=0.0, cat="Tycho-2", **kw):
    """A chart star as merge_catalogs makes it (offsets in arcsec)."""
    ra, dec = RA + dra / 3600 / 0.538, DEC + ddec / 3600
    return dict({"auid": name, "aka": [], "label": f"{v:.1f}", "ra": ra, "dec": dec, "mag": v, "mags": {"V": v},
                 "band": "V", "sources": {cat: {"auid": name}}, "cat_mags": {cat: {"V": v}}, "seq": None}, **kw)


METHODS = ("_chart_star_for_record", "_chart_stars_within", "_companions", "_record_drop_companions", "_star_meant", "_record_learn")


def app_with(*stars):
    app = types.SimpleNamespace(chart_placed=[(k, k, s) for k, s in enumerate(stars)])
    for n in METHODS:
        setattr(app, n, types.MethodType(getattr(ca.App, n), app))
    return app


class Double(unittest.TestCase):
    """The two stars are under 1 arcsec apart; the record's position lies nearer the companion."""

    def setUp(self):
        self.a = tyc("TYC 4006-454-1", 7.10865, 0.5)
        self.b = tyc("TYC 4006-454-2", 9.11998, 0.1)
        self.app = app_with(self.b, self.a)

    def rec(self, key="TYC 4006-454-1", names=(), v=None, used=7.109):
        return sr.new_record(key, RA, DEC, "comp", names, v, used, "Tycho-2" if used else "")

    def test_its_own_star_by_name(self):
        for order in (1, -1):
            self.app.chart_placed = self.app.chart_placed[::order]
            self.assertIs(self.app._chart_star_for_record(self.rec()), self.a)
            self.assertIs(self.app._chart_star_for_record(self.rec("TYC 4006-454-2", used=9.12)), self.b)

    def test_by_magnitude_without_its_name(self):
        self.assertIs(self.app._chart_star_for_record(self.rec("23:10:09.5 +57:26:53")), self.a)

    def test_nearest_when_nothing_else_tells(self):
        self.assertIs(self.app._chart_star_for_record(self.rec("my star", used=None)), self.b)

    def test_no_chart(self):
        for chart in (None, []):
            self.app.chart_placed = chart
            self.assertIsNone(self.app._chart_star_for_record(self.rec()))
            self.assertIsNone(self.app._star_meant((RA, DEC), "x"))

    def test_companions(self):
        self.assertEqual(self.app._companions(self.a, "TYC 4006-454-1"), [self.b])
        self.assertEqual(self.app._companions(self.a, "my star"), [])   # not known by its name
        self.assertEqual(self.app._companions(None, "my star"), [])
        g = tyc("Gaia DR3 123", 9.5, 0.2, cat="Gaia DR3")   # another catalog: it may be the same star, unmerged
        self.assertEqual(app_with(self.a, g)._companions(self.a, "TYC 4006-454-1"), [])

    def test_its_magnitudes_go_too(self):   # of a catalog that has none for the star itself
        self.b["cat_mags"]["APASS DR9"] = {"V": 9.3}
        rec = self.rec(names=["TYC 4006-454-2"], v={"APASS DR9": 9.3, "Gaia DR3": 7.15})
        self.app._record_drop_companions(rec, self.a, set())
        self.assertEqual(rec["names"], ["TYC 4006-454-1"])
        self.assertEqual(rec["v"], {"Gaia DR3": 7.15, "Tycho-2": 7.109})
        rec = self.rec(v={"APASS DR9": 8.1})   # not the companion's number: kept
        self.app._record_drop_companions(rec, self.a, set())
        self.assertIn("APASS DR9", rec["v"])

    def test_the_fainter_half_of_a_gaia_pair(self):   # Fable: it took the pair's light and lost its own TYC name
        def g(name, v, dra):
            return dict(tyc(name, v, dra, cat="Gaia DR3"), catalog="Gaia DR3", bright=v - 0.1)

        def t(name, v, dra):
            return dict(tyc(name, v, dra), catalog="Tycho-2", bright=v + 0.1)   # (as fetch_tycho2: VT)
        stars = core.merge_catalogs({"Gaia DR3": [g("Gaia DR3 111", 7.11, 0.0), g("Gaia DR3 222", 9.12, 0.8)],
                                     "Tycho-2": [t("TYC 4006-454-1", 7.10865, 0.02), t("TYC 4006-454-2", 9.11998, 0.78)]})
        self.assertEqual(len(stars), 1)   # 2.4.0 #173: Tycho-2's pair is one star too
        app = app_with(*stars)
        ra, dec = RA + 0.8 / 3600 / 0.538, DEC
        rec = sr.new_record("Gaia DR3 222", ra, dec, "comp", ["TYC 4006-454-2"], {"Tycho-2": 9.11998}, 9.12, "Gaia DR3")
        star = app._chart_star_for_record(rec)
        self.assertIs(star, stars[0])
        app._record_drop_companions(rec, star, set())
        app._record_learn(rec, star)
        self.assertEqual(rec["v"]["Tycho-2"], 9.11998, "its own magnitude stays")
        self.assertAlmostEqual(rec["v"]["Tycho-2 (pair counted as one)"], 6.950, 3)
        self.assertEqual(rec["names"], ["Gaia DR3 222", "TYC 4006-454-2"])
        self.assertEqual(rec["v_used"], 9.12)

@unittest.skipUnless(D.HAVE_TK, "needs a display")
class PlacedAndSaved(N.PlaceBase):
    SEP = 0.4   # the two stars' distance, px
    """Two entries of a catalog whose pairs are not counted as one (#173: Tycho-2's are, test_240_jan1_tycho_pairs).
    After a solve: the marker lies nearer the companion's catalog spot (Fable: its name came back that way)."""

    def _run(self, data_names=(), off=0.0, click=False):
        def star(name, v):
            return {k: x for k, x in tyc(name, v, cat="AAVSO sequence", catalog="AAVSO sequence").items() if k not in ("ra", "dec")}
        app, _field = self._setup(extra=[(300.0, 300.0, 7.1)], chart_extra=[
            (300.1 - self.SEP, 300.0, star("000-BBB-111", 7.10865)),
            (300.1, 300.0, star("000-BBB-222", 9.11998))])
        c1, rd, one = self.ca.COMP_ROLES[0], self._rd(300.0 - off, 300.0), "000-BBB-111"
        app.series_path = os.path.join(HERE, "none.cvseries")
        app.star_records = [sr.new_record(one, rd[0], rd[1], "comp", ["000-BBB-222", "my comp"],
                                          {"AAVSO sequence": 9.11998}, 7.109)]
        app.comp_coords, app.comp_catalog_mags, app.comps_used = {one: rd}, {one: 7.109}, [one]
        app.night_bin = {"JD2461402": {"comps": [one, *data_names]}}
        app.star_bands.pop(c1, None)
        getattr(app, f"{c1}_name").set(one)
        getattr(app, f"{c1}_mag").set("7.109")
        try:
            if click:
                _filled, lines = self._logged(lambda: app._fill_from_chart(c1, (300.1, 300.0)))
                self.assertEqual(getattr(app, f"{c1}_name").get(), one)
                self.assertEqual(getattr(app, f"{c1}_mag").get(), "7.109")
            else:
                _placed, lines = self._logged(app._auto_place_named_slots)
            app._sync_star_records()
            return app._series_star_for(one), lines, dict(app.comp_catalog_mags), app.star_bands.get(c1)
        finally:
            app.series_path, app.night_bin = "", {}

    def _check(self, **kw):
        rec, lines, mags, bands = self._run(**kw)
        self.assertEqual(rec["names"], ["000-BBB-111", "my comp"])
        self.assertEqual(rec["v"]["AAVSO sequence"], 7.10865)
        self.assertEqual((rec["v_used"], mags), (7.109, {"000-BBB-111": 7.109}))
        self.assertFalse([t for t in lines if "BBB-222" in t], lines)
        self.assertAlmostEqual(bands["mags"]["V"], 7.10865)

    def test_its_own_name_and_magnitude(self):
        self._check()

    def test_the_stored_position_on_the_far_side(self):   # Fable: the companion just over 1 arcsec from it
        app, _f = self._setup(extra=[(300.0, 300.0, 7.1)])
        px = sr.separation_arcsec(*self._rd(300.0, 300.0), *self._rd(301.0, 300.0))
        if self.SEP * px > 1.0:
            return   # Wide has the two over 1 arcsec apart
        off = 1.1 / px - 0.1   # so the companion, at 300.1, is 1.1 arcsec from the stored position
        self.assertLess((off - 0.3) * px, 1.0)
        self._check(off=off)

    def test_a_click_on_it(self):
        self._check(click=True)

    def _new(self, coords=None):
        """No series: John's first night of a new camera (LCO sq46), C1 empty."""
        def star(name, v):
            return {k: x for k, x in tyc(name, v, cat="AAVSO sequence", catalog="AAVSO sequence").items() if k not in ("ra", "dec")}
        app, _f = self._setup(extra=[(300.0, 300.0, 7.1)], chart_extra=[
            (300.1 - self.SEP, 300.0, star("000-BBB-111", 7.10865)), (300.1, 300.0, star("000-BBB-222", 9.11998))])
        app.series_path, app.star_records, app.comps_used, app.check_used = "", [], [], ""
        app.comp_coords = {n: self._rd(300.1, 300.0) for n in coords or ()}
        c1 = self.ca.COMP_ROLES[0]
        setattr(app, f"{c1}_xy", None)
        return app, c1, lambda: (getattr(app, f"{c1}_name").get(), getattr(app, f"{c1}_mag").get())

    def test_typed_into_a_new_series(self):
        for before in ((), ("000-BBB-222",)):   # also after the companion was put there once
            for name, mag in (("000-BBB-111", "7.109"), ("000-BBB-222", "9.120")):
                app, c1, got = self._new(before)
                getattr(app, f"{c1}_name").set(name)
                app._slot_lookup(c1)
                self.assertEqual(got(), (name, mag), before)

    def test_the_other_half_typed_into_a_series(self):   # Fable: the series' name came with the other's magnitude
        for mine, typed, mag in (("000-BBB-111", "000-BBB-222", "7.109"),
                                 ("000-BBB-222", "000-BBB-111", "9.120")):
            app, c1, got = self._new()
            rd = self._rd(300.0, 300.0)
            app.star_records = [sr.new_record(mine, rd[0], rd[1], "comp", v_used=float(mag))]
            app.comp_coords = {mine: rd}
            getattr(app, f"{c1}_name").set(typed)
            app._slot_lookup(c1)
            self.assertEqual(got(), (mine, mag))
            app.star_records = []

    def test_a_record_no_longer_used_does_not_win(self):   # John's sq46 file: -1 in use, the old -2 left behind
        app, c1, got = self._new()
        rd = self._rd(300.0, 300.0)
        app.star_records = [sr.new_record("000-BBB-222", rd[0], rd[1], "", ["000-BBB-111"], v_used=7.109),
                            sr.new_record("000-BBB-111", rd[0], rd[1], "comp", v_used=7.109)]
        app.comp_coords = {"000-BBB-111": rd, "000-BBB-222": rd}
        app.comps_used = ["000-BBB-111"]
        app._fill_from_chart(c1, (300.1, 300.0))
        self.assertEqual(got(), ("000-BBB-111", "7.109"))
        for order in (1, -1):   # Fable: by name the old record won, and a save made it a comp again
            app.star_records = [sr.new_record("000-BBB-222", rd[0], rd[1], "", ["000-BBB-111"], v_used=7.109),
                                sr.new_record("000-BBB-111", rd[0], rd[1], "comp", v_used=7.109)][::order]
            app.comp_catalog_mags = {"000-BBB-111": 7.109}
            self.assertEqual(app._series_star_for("000-BBB-111")["key"], "000-BBB-111")
            app._sync_star_records()
            recs = {r["key"]: r for r in app.star_records}
            self.assertEqual((recs["000-BBB-111"]["role"], recs["000-BBB-222"]["role"]), ("comp", ""))
            self.assertEqual(recs["000-BBB-111"]["v_used"], 7.109)
            self.assertEqual(recs["000-BBB-222"]["names"], ["000-BBB-222"])
        app.star_records, app.comps_used, app.comp_catalog_mags = [], [], {}

    def test_clicked_in_a_new_series(self):
        app, c1, got = self._new(["000-BBB-222"])
        app._fill_from_chart(c1, (300.1, 300.0))
        self.assertEqual(got(), ("000-BBB-111", "7.109"))

    def test_a_name_a_night_uses_stays(self):
        rec, *_rest = self._run(["000-BBB-222"])
        self.assertIn("000-BBB-222", rec["names"])


class PlacedAndSavedWide(PlacedAndSaved):
    """The same, the two 1.1 and 1.6 arcsec apart (Gaia has 000-BBB-111's companion at 1.1)."""

    def setUp(self):
        super().setUp()
        self.SEP = 1.1 / sr.separation_arcsec(*self._scale())

    def _scale(self):
        self._setup(extra=[(300.0, 300.0, 7.1)])
        return (*self._rd(300.0, 300.0), *self._rd(301.0, 300.0))


class PlacedAndSavedWider(PlacedAndSavedWide):
    def setUp(self):
        super().setUp()
        self.SEP *= 1.6 / 1.1


class MagnitudeLabels(unittest.TestCase):
    def test_what_is_one(self):
        for n in ("7.1", "12.4"):
            self.assertTrue(sr.is_mag_label(n))
        for n in ("71", "127", "TYC 4006-454-1", "000-BJR-417", "", None, "7.10"):
            self.assertFalse(sr.is_mag_label(n))

    def test_never_learned_as_a_name(self):
        rec = sr.new_record("TYC 1-2-1", RA, DEC)
        ca.App._record_learn(types.SimpleNamespace(), rec, tyc("TYC 1-2-1", 7.1))
        self.assertEqual(rec["names"], ["TYC 1-2-1"])
        # an AAVSO label still is
        ca.App._record_learn(types.SimpleNamespace(), rec, tyc("TYC 1-2-1", 7.1, label="71",
                                                               seq={"label": "71", "auid": "000-AAA-111"}))
        self.assertIn("71", rec["names"])

    def test_left_out_of_a_saved_series(self):
        rec = sr.new_record("TYC 4006-454-1", RA, DEC, "comp", ["7.1", "Gaia DR3 5"], v_used=7.109)
        got = sr.from_meta({"stars": sr.to_meta([rec])})[0][0]
        self.assertEqual(got["names"], ["TYC 4006-454-1", "Gaia DR3 5"])
        # a typed name of that shape that a night uses stays
        got = sr.from_meta({"stars": sr.to_meta([rec]), "night_binning": {"n": {"comps": ["7.1"]}}})[0][0]
        self.assertIn("7.1", got["names"])


def flags_of(depth=(0.00058, 0.0005), tcs=(0.00137, 0.0012), **kw):
    """A robustness result with the cautions transit_core writes for these spreads and formal errors (days)."""
    rob = {"spread": {"depth": depth[0], "tc": tcs[0]}, "formal": {"depth": depth[1], "tc": tcs[1]}, "flags": []}
    for key, what in (("depth", "depth"), ("tc", "Tc")):
        sp, fe = rob["spread"][key], rob["formal"][key]
        if sp > fe:
            rob["flags"].append(("warn", f"Robustness: the {what} moves more across reasonable reduction choices than "
                                         f"its formal error ({tc.robust_pm(key, sp)} against {tc.robust_pm(key, fe)})."))
    return dict(rob, **kw)


class LastLine(unittest.TestCase):
    def test_both_cautions_say_it_all(self):
        text = tu.RobustnessWindow.verdict_text(flags_of())
        self.assertEqual(text.count("\n"), 1)
        self.assertNotIn("across the choices", text)

    def test_one_caution_leaves_the_other_number(self):
        last = tu.RobustnessWindow.verdict_text(flags_of(tcs=(0.0005, 0.0012))).split("\n")[-1]
        self.assertTrue(last.startswith("Tc ± "), last)
        self.assertNotIn("epth", last)
        last = tu.RobustnessWindow.verdict_text(flags_of(depth=(0.0001, 0.0005))).split("\n")[-1]
        self.assertTrue(last.startswith("Depth ± "), last)
        self.assertNotIn("Tc", last)

    def test_another_caution_keeps_both(self):
        rob = flags_of((0.0001, 0.0005), (0.0005, 0.0012))
        rob["flags"] = [("warn", "Robustness: 2 of 12 refits run to a limit of the least-squares fit (b).")]
        last = tu.RobustnessWindow.verdict_text(rob).split("\n")[-1]
        self.assertIn("Depth", last)
        self.assertIn("; Tc", last)

    def test_no_caution_as_before(self):
        text = tu.RobustnessWindow.verdict_text(flags_of((0.0001, 0.0005), (0.0005, 0.0012)))
        self.assertTrue(text.startswith("Within the formal errors"))
        self.assertIn("; Tc", text)

    def test_the_real_cautions_words(self):   # the words looked for are the ones transit_core writes
        t, f, e, am, _a = D.night(noise=0.0015)
        rob = tc.robustness_check(t, f, e, am, D.PLANET, {"depth": (0.01, 0.00001), "tc": (2461000.70, 0.000001)},
                                  (False, False, False),
                                  measured=[("aperture", "aperture r 17.6 px", D._tilted(t, 0.03))])
        self.assertEqual(sum(lv == "warn" for lv, _t in rob["flags"]), 2)
        self.assertNotIn("across the choices", tu.RobustnessWindow.verdict_text(rob))


LONG = ("✔ Done: Tc 2461405.74916 ± 0.00116, depth 0.83 ± 0.05 %, Rp/R* 0.0911 ± 0.0026, rms 5.63 ppt, no detrend   "
        "Comps checked: depth ± 0.05 % (stat) ± 0.03 % (comps), Tc ± 1.67 min (stat) ± 1.97 min (comps) (reference: the "
        "night as fitted) (stand out: comp choice, Gaia DR4 3022547264211072384, Gaia DR4 3022646632574687872)   "
        "Robustness: depth ± 0.058 % (formal ± 0.047 %), Tc ± 1.97 min (formal ± 1.67 min)")


@unittest.skipUnless(D.HAVE_TK, "needs a display")
class ResultLine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ca.App()
        cls.app.set_mode("transits")
        cls.app.show_step(4)
        cls.app.update()

    @classmethod
    def tearDownClass(cls):
        cls.app.destroy()

    def _inside(self, lab):
        right = lab.winfo_x() + max(lab.winfo_width(), lab.winfo_reqwidth())
        self.assertLessEqual(right, lab.master.winfo_width())

    def test_wraps_in_the_page(self):
        tp = self.app.transit_page
        tp.prog_text.set(LONG)
        for hint in ("", "This series has 3 transit nights; Fit the series' nights… (Analysis row) fits them together."):
            tp.series_hint.set(hint)
            tp._show_progress()
            tall = []
            for width in (1200, 1700):
                self.app.geometry(f"{width}x900")
                for _k in range(3):
                    self.app.update()
                self._inside(tp.prog_label)
                tall.append(tp.prog_label.winfo_reqheight())
                self.assertEqual(bool(tp.series_hint_label.winfo_manager()), bool(hint))
                if hint:   # a line of its own: the result line keeps the full width
                    self._inside(tp.series_hint_label)
                    self.assertGreater(int(str(tp.prog_label.cget("wraplength"))), 0.6 * (width - 300))
            self.assertGreaterEqual(tall[0], tall[1])
        tp.series_hint.set("")
        tp.prog_text.set("")
        tp._show_progress()
        self.assertFalse(tp.prog_row.winfo_manager())


if __name__ == "__main__":
    unittest.main()
