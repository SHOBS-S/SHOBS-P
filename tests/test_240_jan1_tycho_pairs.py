"""2.4.0 #173 (John, 1 Jan 2027): Tycho-2 stars under 2 arcsec apart count as one star, their light added up, as Gaia's
pairs do. HD 219134's LCO comp TYC 4006-454-1 (V 7.109) with TYC 4006-454-2 (V 9.120) is V 6.950."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import photometry_core as core  # noqa: E402
import star_record as sr  # noqa: E402
import test_240_dec31 as D  # noqa: E402
import test_240_m as M  # noqa: E402
import test_240_n as N  # noqa: E402
from test_240_dec31_nits import RA, DEC, app_with  # noqa: E402

A, B = "TYC 4006-454-1", "TYC 4006-454-2"


def t(name, v, dra=0.0, ddec=0.0, b=True, cat="Tycho-2", **kw):
    """A catalog row as fetch_tycho2 makes it: V = VT - 0.09 (BT - VT), B - V = 0.85 (BT - VT), here BT - VT = 1."""
    ra, dec = RA + dra / 3600 / 0.538, DEC + ddec / 3600
    mags = {"V": v, "B": v + 0.85} if b else {}
    return dict({"auid": name, "label": f"{v:.1f}" if b else "", "ra": ra, "dec": dec, "mag": mags.get("V"), "mags": mags,
                 "band": "V", "catalog": cat, "bright": v + 0.09, "service": "VizieR I/259", "pm": (6.4, -23.8),
                 "pos0": (ra, dec, 2000.0)}, **kw)


def pair(sep=1.1, **kw):
    return [t(A, 7.10865), t(B, 9.11998, ddec=sep, **kw)]


class TychoPairs(unittest.TestCase):
    def one(self, by, band="V"):
        stars = core.merge_catalogs(by, band)
        self.assertEqual(len(stars), 1)
        return stars[0]

    def test_the_light_of_both(self):
        for rows in (pair(), pair()[::-1]):
            s = self.one({"Tycho-2": rows})
            self.assertEqual(s["auid"], A)
            self.assertAlmostEqual(s["mag"], 6.9505, 3)
            self.assertAlmostEqual(s["mags"]["B"] - s["mags"]["V"], 0.85, 6)
            src = s["sources"]["Tycho-2"]
            self.assertEqual(src["pair"]["names"], [B])
            self.assertAlmostEqual(src["pair"]["sep"], 1.1, 2)
            self.assertNotIn("mag_kind", src)
            self.assertNotIn("Gaia", src["service"])
            self.assertIn(B, core.star_names(s))

    def test_only_under_two_arcsec(self):
        self.assertEqual(len(core.merge_catalogs({"Tycho-2": pair(1.9)})), 1)
        two = core.merge_catalogs({"Tycho-2": pair(2.1)})
        self.assertEqual(sorted(round(s["mag"], 3) for s in two), [7.109, 9.12])

    def test_the_fainter_without_bt(self):   # it is taken to have the brighter star's color
        s = self.one({"Tycho-2": pair(b=False)})
        self.assertAlmostEqual(s["mag"], 6.9505, 3)
        self.assertAlmostEqual(s["mags"]["B"] - s["mags"]["V"], 0.85, 6)

    def test_the_brighter_without_bt(self):   # no V, as for a lone star without BT
        self.assertIsNone(self.one({"Tycho-2": [t(A, 7.10865, b=False), t(B, 9.11998, ddec=1.1)]})["mag"])

    def test_mixes(self):
        def g(v, ddec=0.0):
            return t("Gaia DR3 1", v, ddec=ddec, cat="Gaia DR3", service="VizieR I/355 (V from G)")
        s = self.one({"Gaia DR3": [g(7.17)], "Tycho-2": pair()})   # Gaia has one of the two: its V, as before
        self.assertAlmostEqual(s["mag"], 7.17, 6)
        chain = pair(1.5) + [t("TYC 4006-454-3", 10.0, ddec=3.0)]
        self.assertEqual(self.one({"Tycho-2": chain})["sources"]["Tycho-2"]["pair"]["names"], [B, "TYC 4006-454-3"])
        zero = [dict(r, ra=ra, pos0=(ra, r["dec"], 2000.0)) for r, ra in zip(pair(0.0), (359.9999, 0.0001))]
        s = self.one({"Tycho-2": zero})   # 0.72 arcsec x cos(Dec) apart across 0h
        self.assertTrue(s["ra"] > 359.9 or s["ra"] < 0.1)
        self.assertAlmostEqual(self.one({"Tycho-2": pair()}, "B")["mag"], 7.8005, 3)
        self.assertIsNone(self.one({"Tycho-2": pair()}, core.SLOAN_BANDS[1])["mag"])
        self.assertIsNone(self.one({"Tycho-2": [t(A, 7.1, b=False), t(B, 9.1, ddec=1.1, b=False)]})["mag"])

    def test_gaia_comes_first(self):
        def g(name, v, ddec):
            return t(name, v, ddec=ddec, cat="Gaia DR3", service="VizieR I/355 (V from G)")
        s = self.one({"Gaia DR3": [g("Gaia DR3 1", 7.17, 0.0), g("Gaia DR3 2", 9.15, 1.1)], "Tycho-2": pair()})
        self.assertAlmostEqual(s["mag"], core._sum_mags([7.17, 9.15]), 6)
        self.assertAlmostEqual(s["cat_mags"]["Tycho-2"]["V"], 6.9505, 3)
        self.assertEqual(s["auid"], A)

    def test_the_rows_are_not_changed(self):   # the field cache keeps the catalog's own rows
        rows = core.CatalogRows(pair())
        rows.incomplete = "cut"
        out = core.merge_close_tycho_pairs(rows)
        self.assertEqual((len(out), out.incomplete), (1, "cut"))
        self.assertEqual([r["mag"] for r in rows], [7.10865, 9.11998])
        lone = [t(A, 7.10865)]
        self.assertIs(core.merge_close_tycho_pairs(lone), lone)

    def test_a_series_of_either_half_finds_it(self):
        for sep in (1.1, 1.9):   # at 1.9 the fainter half's own place is over 1 arcsec from the pair's
            stars = core.merge_catalogs({"Tycho-2": pair(sep)})
            app = app_with(*stars)
            for key, off, used in ((A, 0.0, 7.109), (B, sep, 9.12)):
                rec = sr.new_record(key, RA, DEC + off / 3600, "comp", (), {"Tycho-2": used}, used, "Tycho-2")
                self.assertIs(app._chart_star_for_record(rec), stars[0], (sep, key))
                app._record_learn(rec, stars[0])
                self.assertEqual((rec["names"], rec["v_used"]), ([key], used))
                self.assertAlmostEqual(rec["v"]["Tycho-2"], used, 3)
                self.assertAlmostEqual(rec["v"]["Tycho-2 (pair counted as one)"], stars[0]["mag"], 6)


@unittest.skipUnless(D.HAVE_TK, "needs a display")
class InTheApp(N.PlaceBase):
    """The real page with the one star merge_catalogs makes of the two."""

    def _page(self, key="", used=None, source="Tycho-2", v=None, names=(), at=0.0, sep=1.1):
        app, _f = self._setup(extra=[(300.0, 300.0, 7.0)])
        ra, dec = self._rd(300.0, 300.0)
        rows = [dict(r, ra=ra, dec=dec + k * sep / 3600, pos0=(ra, dec + k * sep / 3600, 2000.0)) for k, r in enumerate(pair())]
        star, = core.merge_catalogs({"Tycho-2": rows})
        app.chart_placed.append((*app._project_to_frame(star["ra"], star["dec"]), star))
        c1 = self.ca.COMP_ROLES[0]
        app.star_records, app.comps_used, app.comp_coords, app.comp_catalog_mags = [], [], {}, {}
        app.series_path, app.night_bin, app._v_disagree = "", {}, {}
        app.star_bands.pop(c1, None)
        setattr(app, f"{c1}_xy", None)
        for part in ("name", "mag"):
            getattr(app, f"{c1}_{part}").set("")
        if key:
            rd = (ra, dec + at * sep / 3600)
            app.series_path = os.path.join(HERE, "none.cvseries")
            app.star_records = [sr.new_record(key, *rd, "comp", names, v or {"Tycho-2": used}, used, source)]
            app.comp_coords, app.comp_catalog_mags, app.comps_used = {key: rd}, {key: used}, [key]
            app.night_bin = {"JD2461402": {"comps": [key]}}
            getattr(app, f"{c1}_name").set(key)
            getattr(app, f"{c1}_mag").set(f"{used:.3f}")
        self.addCleanup(self._clean)
        return app, c1, star, lambda: (getattr(app, f"{c1}_name").get(), getattr(app, f"{c1}_mag").get())

    def _clean(self):
        app = self.app
        app.series_path, app.night_bin, app.star_records, app.comps_used = "", {}, [], []
        app.comp_catalog_mags, app._v_disagree, app._series_catalog_before, app.observations = {}, {}, {}, []

    def test_a_new_series(self):
        for how in (A, B, "click"):
            for before in ((), (B,)):   # also after the companion's name was left there
                app, c1, star, got = self._page()
                app.comp_coords = {n: self._rd(300.0, 300.0) for n in before}
                if how == "click":
                    said, _lines = self._logged(lambda: app._fill_from_chart(c1, app._project_to_frame(star["ra"], star["dec"])))
                    self.assertIn(f"{A}  V = 6.950 (Tycho-2, pair counted as one)", said)
                else:
                    getattr(app, f"{c1}_name").set(how)
                    app._slot_lookup(c1)
                self.assertEqual(got(), (A, "6.950"), (how, before))
                self.assertEqual(app.star_bands[c1]["source"], "Tycho-2 (pair counted as one)")

    def test_a_saved_series_keeps_its_star(self):
        for key, used, source, at in ((A, 7.109, "Tycho-2", 0), (A, 6.950, "typed", 0), (B, 9.120, "Tycho-2", 1)):
            app, c1, star, got = self._page(key, used, source, at=at)
            _o, lines = self._logged(app._auto_place_named_slots)
            # the same star picked again offers the pair's magnitude, by its own name
            app.observations = M._points([key], {key: used})
            app._series_catalog_before = {"comps": {key: used}}
            _o, more = self._logged(lambda: (app._fill_from_chart(c1, getattr(app, f"{c1}_xy")), app._series_v_reconcile()))
            app.observations = []
            self.assertEqual(bool([ln for ln in lines + more if "Tycho-2 (pair counted as one) says 6.950" in ln]),
                             used != 6.950, lines + more)
            lines += more
            app._sync_star_records()
            self.assertEqual(got(), (key, f"{used:.3f}"))
            rec, = app.star_records
            self.assertEqual((rec["key"], rec["names"], rec["v_used"], rec["v_source"]), (key, [key], used, source))
            self.assertEqual(app.comp_catalog_mags, {key: used})
            own = 7.10865 if key == A else 9.11998
            self.assertAlmostEqual(rec["v"]["Tycho-2"], own, 5)
            self.assertAlmostEqual(rec["v"]["Tycho-2 (pair counted as one)"], 6.9505, 3)
            self.assertFalse([ln for ln in lines if "; Tycho-2 says" in ln], lines)

    def test_a_record_with_the_companions_name_and_magnitude_is_put_right(self):
        app, c1, star, got = self._page(A, 7.109, v={"Tycho-2": 9.11998}, names=(B, "my comp"))
        app.star_records[0]["v"]["Tycho-2"] = 9.11998
        app._auto_place_named_slots()
        app._sync_star_records()
        rec, = app.star_records
        self.assertEqual(rec["names"], [A, "my comp"])
        self.assertAlmostEqual(rec["v"]["Tycho-2"], 7.10865, 5)
        self.assertEqual((rec["v_used"], got()), (7.109, (A, "7.109")))

    def test_the_source_inside_parentheses(self):
        pair_ = "Tycho-2 (pair counted as one)"
        self.assertEqual(sr.v_words(sr.new_record(A, RA, DEC, v_used=6.950, v_source=pair_)),
                         "V 6.950 (Tycho-2, pair counted as one)")
        self.assertEqual(sr.disagreement_text(6.950, pair_, 7.006, "Gaia DR3 (pair counted as one)"),
                         "Series uses 6.950 (Tycho-2, pair counted as one); Gaia DR3 (pair counted as one) says 7.006")

    def test_a_spare_saved_under_the_other_name_keeps_it(self):
        app, _c1, star, _got = self._page()
        app.comp_coords = {B: self._rd(300.0, 300.0)}
        self.assertEqual(app._slot_name_for(star), A)
        keep, app.spare_catalog = app.spare_catalog, {B: {"mag": 9.12}}
        try:
            self.assertEqual(app._slot_name_for(star), B)
        finally:
            app.spare_catalog = keep

    def test_the_panel_names_the_other_star(self):
        for key, other, used in ((A, B, 7.109), (B, A, 9.120)):
            app, c1, star, got = self._page(key, used, at=float(key == B))
            app._auto_place_named_slots()
            app.update_star_panel()
            text = self._panel_text(app)
            self.assertIn(f"(with {other} 1.1\u2033 away, counted as one)", text)
            self.assertNotIn(f"(with {key} ", text)

    def _panel_text(self, app):
        """Every text on the page (labels and text boxes)."""
        out, todo = [], [app]
        while todo:
            w = todo.pop()
            todo += w.winfo_children()
            try:
                out.append(w.get("1.0", "end") if w.winfo_class() == "Text" else str(w.cget("text")))
            except Exception:
                pass
        return "\n".join(out)


if __name__ == "__main__":
    unittest.main()
