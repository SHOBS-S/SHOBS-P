"""2.4.0 step 9c fix (John 4 Dec 2026, 20:44): Gaia DR4 close pairs and isolated comps.

The 9c regression (S033, 2Dec26) suggested S4 = Gaia DR4 439075232527136896 "V 14.18 ... 0.3 mag brighter than the
target": it is half of a 0.44" pair Gaia DR4 resolves (...136896 G 13.87, BP-RP 1.23; ...137024 G 13.44, BP-RP 1.47);
Gaia DR3 listed ONE star there (G 13.40). Both halves fall in one aperture, so the half's own V was about a magnitude
fainter than what was measured. John chose both fixes:
  A  DR4 stars closer than GAIA_PAIR_MERGE_ARCSEC become one catalog star (summed light), as DR3 gave them;
  B  a suggested comp is isolated, as the check star is (no catalog star adding light in its aperture)."""
import inspect
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import photometry_core as core  # noqa: E402

try:
    import tkinter  # noqa: F401
    tkinter.Tk().destroy()
    HAVE_TK = True
except Exception:
    HAVE_TK = False


def dr4(sid, ra, dec, g, bp_rp, var=None, release="DR4"):
    v = core.v_from_gaia_g(g, bp_rp)
    st = {"auid": f"Gaia {release} {sid}", "label": f"{v:.1f}", "ra": ra, "dec": dec, "mag": v, "mags": {"V": v},
          "band": "V", "catalog": core.gaia_catalog(release), "bright": g, "service": f"ESA Gaia archive ({release})",
          "pm": (1.0, -2.0), "pos0": (ra - 1e-6, dec + 1e-6, 2017.5)}
    if var:
        st["gaia_var"] = dict(var, release=release)
    return st


# the real pair (Gaia DR4, ESA archive, 4 Dec 2026) and a lone star 20" away
A = dr4("439075232527136896", 41.853374553199934, 50.75261679365913, 13.868084, 1.2296505)
B = dr4("439075232527137024", 41.85334548273813, 50.75249647525009, 13.439697, 1.4687824)
LONE = dr4("439075163804582144", 41.858285185202234, 50.75101120821783, 16.4753, 1.050333)


class TestMergePairs(unittest.TestCase):
    def test_the_s033_pair_is_one_star(self):
        out = core.merge_close_gaia_pairs([dict(A), dict(B), dict(LONE)])
        self.assertEqual(len(out), 2)
        pair = out[0]
        # the brightest member's name (...137024, G 13.44) and the summed light
        self.assertEqual(pair["auid"], B["auid"])
        g = -2.5 * math.log10(10 ** (-0.4 * A["bright"]) + 10 ** (-0.4 * B["bright"]))
        self.assertAlmostEqual(pair["bright"], g, places=6)
        self.assertAlmostEqual(pair["bright"], 12.88, places=2)   # DR3 said 13.40 for its one star; brighter both
        v = -2.5 * math.log10(10 ** (-0.4 * A["mag"]) + 10 ** (-0.4 * B["mag"]))
        self.assertAlmostEqual(pair["mag"], v, places=6)
        self.assertAlmostEqual(pair["mags"]["V"], v, places=6)
        self.assertLess(pair["mag"], A["mag"] - 0.8)   # the half alone was ~1 mag too faint
        self.assertEqual(pair["label"], f"{v:.1f}")
        self.assertEqual(pair["pair"]["names"], [A["auid"]])
        self.assertAlmostEqual(pair["pair"]["sep"], 0.44, places=2)
        self.assertIn("counted as one", pair["service"])
        self.assertIn(A["auid"], pair["service"])
        # position: between the two, nearer the brighter; pos0 moved by the same offset
        self.assertTrue(min(A["dec"], B["dec"]) <= pair["dec"] <= max(A["dec"], B["dec"]))
        self.assertLess(abs(pair["dec"] - B["dec"]), abs(pair["dec"] - A["dec"]))
        self.assertAlmostEqual(pair["pos0"][1] - pair["dec"], B["pos0"][1] - B["dec"], places=9)
        self.assertEqual(pair["pm"], B["pm"])
        self.assertIs(out[1]["auid"], LONE["auid"])   # a lone star untouched

    def test_wider_pair_and_other_catalogs(self):
        far = dict(A, ra=A["ra"] + 2.5 / 3600 / math.cos(math.radians(A["dec"])))   # 2.5" apart: two stars
        self.assertEqual(len(core.merge_close_gaia_pairs([far, dict(B)])), 2)
        a3, b3 = dict(A, catalog="Gaia DR3"), dict(B, catalog="Gaia DR3")   # DR3 too (John 21:40)
        self.assertEqual(len(core.merge_close_gaia_pairs([a3, b3])), 1)
        tyc = dict(A, catalog="Tycho-2")
        self.assertEqual(len(core.merge_close_gaia_pairs([tyc, dict(B)])), 2)

    def test_chain_is_one_star(self):
        c = dict(A, auid="Gaia DR4 3", ra=A["ra"] + 1.5 / 3600 / math.cos(math.radians(A["dec"])), bright=15.0)
        out = core.merge_close_gaia_pairs([dict(A), dict(B), c])
        self.assertEqual(len(out), 1)
        self.assertEqual(sorted(out[0]["pair"]["names"]), sorted([A["auid"], "Gaia DR4 3"]))

    def test_band_one_member_lacks_is_dropped(self):
        a = dict(A, mags={"V": A["mag"], "B": 14.9})
        b = dict(B, mags={"V": B["mag"]})
        out = core.merge_close_gaia_pairs([a, b])
        self.assertEqual(set(out[0]["mags"]), {"V"})
        self.assertIsNone(core.catalog_bv(out[0]))
        b_band = dict(B, band="B", mag=None)
        out = core.merge_close_gaia_pairs([dict(A, band="B", mag=14.9), b_band])
        self.assertIsNone(out[0]["mag"])
        self.assertEqual(out[0]["label"], "")

    def test_worst_variability_kept(self):
        a = dict(A, gaia_var={"flag": "VARIABLE", "cls": "ECL", "iqr": 0.05, "details": True, "release": "DR4"})
        b = dict(B, gaia_var={"flag": "NON_VARIABLE", "release": "DR4"})
        out = core.merge_close_gaia_pairs([a, b])
        self.assertEqual(core.gaia_gate(out[0])[0], "out")   # a varying half varies the pair
        out = core.merge_close_gaia_pairs([dict(A), dict(B, gaia_var={"flag": "POSSIBLE", "iqr": 0.006,
                                                                        "details": True, "release": "DR4"})])
        self.assertEqual(core.gaia_gate(out[0])[0], "fill")

    def test_keeps_list_notes(self):
        rows = core.CatalogRows([dict(A), dict(B)])
        rows.incomplete, rows.var_missing = "cut", "no answer"
        out = core.merge_close_gaia_pairs(rows)
        self.assertIsInstance(out, core.CatalogRows)
        self.assertEqual((out.incomplete, out.var_missing), ("cut", "no answer"))
        lone = core.CatalogRows([dict(LONE)])
        self.assertIs(core.merge_close_gaia_pairs(lone), lone)

    def test_merged_in_merge_catalogs_not_in_the_cache(self):
        # every Gaia list goes through merge_catalogs (cached or not); the archive half keeps its own rows
        self.assertNotIn("merge_close_gaia_pairs", inspect.getsource(core._gaia_esa))
        k4 = core.catalog_cache_key("Gaia DR4", 2.8, 50.9, 60.0, "V", {"max_rows": 3000, "glimit": 17.0})
        self.assertEqual(k4.get("var"), 1)
        stars = core.merge_catalogs({"Gaia DR4": [dict(A), dict(B), dict(LONE)]}, "V")
        self.assertEqual(len(stars), 2)
        pair = next(s_ for s_ in stars if s_["auid"] == B["auid"])
        self.assertAlmostEqual(pair["mag"], -2.5 * math.log10(10 ** (-0.4 * A["mag"]) + 10 ** (-0.4 * B["mag"])), 6)
        self.assertEqual(pair["sources"]["Gaia DR4"]["pair"]["names"], [A["auid"]])
        # the other half's name still finds it (Fable r1 N5)
        self.assertIn(A["auid"], core.star_names(pair))

    def test_dr3_lists_merged_too(self):
        # Fable r1 S4 / John 21:40: a pair DR3 itself resolves is one star too
        a3 = dr4("1", A["ra"], A["dec"], 13.9, 1.2, release="DR3")
        b3 = dr4("2", B["ra"], B["dec"], 13.5, 1.4, release="DR3")
        stars = core.merge_catalogs({"Gaia DR3": [a3, b3]}, "V")
        self.assertEqual(len(stars), 1)
        self.assertEqual(stars[0]["auid"], "Gaia DR3 2")

    def test_deep_dr3_twin_of_a_pair_dropped(self):
        # combine_gaia drops VizieR's DR3 twins star by star on the archive's own rows; the merge comes after
        for dr3_rows in (
                # DR3 had one star (the S033 case)
                [dict(B, auid="Gaia DR3 9", catalog="Gaia DR3", bright=13.402096, ra=41.85332445221825,
                      dec=50.75250876761448)],
                # DR3 resolved the pair itself (unequal halves: Fable r1 S1's ghost)
                [dict(A, auid="Gaia DR3 8", catalog="Gaia DR3", bright=13.90),
                 dict(B, auid="Gaia DR3 9", catalog="Gaia DR3", bright=13.45)]):
            out = core.combine_gaia([dict(A), dict(B)], dr3_rows, 3000)
            stars = core.merge_catalogs({"Gaia DR4": out}, "V")
            self.assertEqual(len(stars), 1, [s_["auid"] for s_ in stars])
            self.assertEqual(stars[0]["auid"], B["auid"])

    def test_twin_never_summed(self):
        # Fable r2 S1: three equal DR4 stars 0.3" apart with ONE bright DR3 entry; and a DR3 twin 1.5" off
        cosd = math.cos(math.radians(A["dec"]))
        t = [dr4(str(70 + k), A["ra"] + k * 0.3 / 3600 / cosd, A["dec"], 13.0, 0.8) for k in range(3)]
        faint_end = dr4("79", A["ra"] + 60 / 3600 / cosd, A["dec"], 16.9, 0.8)   # the archive list goes to G 16.9
        twin = dict(t[1], auid="Gaia DR3 80", catalog="Gaia DR3", bright=11.81)
        stars = core.merge_catalogs({"Gaia DR4": core.combine_gaia([dict(x) for x in t] + [faint_end], [twin], 3000)},
                                    "V")
        pair = [s_ for s_ in stars if s_["auid"] != faint_end["auid"]]
        self.assertEqual(len(pair), 1)
        self.assertTrue(pair[0]["auid"].startswith("Gaia DR4"))
        self.assertAlmostEqual(pair[0]["bright"], 13.0 - 2.5 * math.log10(3), places=3)
        one = dr4("81", A["ra"], A["dec"], 13.0, 0.8)
        off = dict(one, auid="Gaia DR3 82", catalog="Gaia DR3", bright=13.02, ra=A["ra"] + 1.5 / 3600 / cosd)
        stars = core.merge_catalogs({"Gaia DR4": core.combine_gaia([one, dict(faint_end)], [off], 3000)}, "V")
        main = next(s_ for s_ in stars if s_["auid"] == one["auid"])
        self.assertAlmostEqual(main["bright"], 13.0, places=6)
        # a genuine companion fainter than the archive list goes is still summed
        comp = dict(one, auid="Gaia DR3 83", catalog="Gaia DR3", bright=17.3, ra=A["ra"] + 0.8 / 3600 / cosd)
        stars = core.merge_catalogs({"Gaia DR4": core.combine_gaia([one, dict(faint_end)], [comp], 3000)}, "V")
        main = next(s_ for s_ in stars if s_["auid"] == one["auid"])
        self.assertLess(main["bright"], 13.0)

    def test_twin_rule_edges(self):
        # Fable r3 N1: a companion at the list's faint limit is summed, not taken for a twin
        cosd = math.cos(math.radians(A["dec"]))
        lim = dr4("90", A["ra"] + 60 / 3600 / cosd, A["dec"], 16.99, 0.8)
        prim = dr4("91", A["ra"], A["dec"], 16.90, 0.8)
        comp = dict(prim, auid="Gaia DR3 92", catalog="Gaia DR3", bright=16.95, ra=A["ra"] + 1.5 / 3600 / cosd)
        self.assertEqual(len(core.combine_gaia([prim, lim], [comp], 3000)), 3)
        # Fable r3 N2: near the pole a 1.9" east-west twin is still found
        dec = 88.5
        far = dr4("93", 10.0, 86.8, 16.9, 0.8)   # the field reaches south, so one cos(Dec) is too big here
        one = dr4("94", 100.0, dec, 13.0, 0.8)
        twin = dict(one, auid="Gaia DR3 95", catalog="Gaia DR3", bright=13.0,
                    ra=100.0 + 1.9 / 3600 / math.cos(math.radians(dec)))
        self.assertEqual(len(core.combine_gaia([far, one], [twin], 3000)), 2)

    def test_unequal_dr3_resolved_pair_and_triple(self):
        # Fable r1 S1 cases: a 1.2" pair G 13.0 / 13.8 and three equal stars, in DR4 and resolved in DR3 too
        cosd = math.cos(math.radians(A["dec"]))
        p1 = dr4("10", A["ra"], A["dec"], 13.0, 0.8)
        p2 = dr4("11", A["ra"] + 1.2 / 3600 / cosd, A["dec"], 13.8, 0.8)
        d1 = dict(p1, auid="Gaia DR3 20", catalog="Gaia DR3")
        d2 = dict(p2, auid="Gaia DR3 21", catalog="Gaia DR3")
        stars = core.merge_catalogs({"Gaia DR4": core.combine_gaia([p1, p2], [d1, d2], 3000)}, "V")
        self.assertEqual(len(stars), 1)
        t = [dr4(str(30 + k), A["ra"] + k * 0.8 / 3600 / cosd, A["dec"], 13.0, 0.8) for k in range(3)]
        dr3_one = dict(t[1], auid="Gaia DR3 40", catalog="Gaia DR3", bright=13.0 - 1.19)
        stars = core.merge_catalogs({"Gaia DR4": core.combine_gaia([dict(x) for x in t], [dr3_one], 3000)}, "V")
        self.assertEqual(len(stars), 1, [s_["auid"] for s_ in stars])

    def test_high_declination_and_across_0h(self):
        # Fable r1 S2: one cos(Dec) for a field from Dec 87 to 89 still finds a 1.9" pair near the pole edge
        rows = [dr4("50", 10.0, 87.0, 12.0, 0.8)]
        dec = 88.9
        rows += [dr4("51", 200.0, dec, 13.0, 0.8),
                 dr4("52", 200.0 + 1.9 / 3600 / math.cos(math.radians(dec)), dec, 13.5, 0.8)]
        self.assertEqual(len(core.merge_close_gaia_pairs(rows)), 2)
        # a pair across RA 0h
        a = dr4("60", 359.99995, 10.0, 12.0, 0.8)
        b = dr4("61", 0.0002, 10.0, 12.5, 0.8)   # 0.89" apart
        out = core.merge_close_gaia_pairs([a, b])
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0]["ra"] > 359.9 or out[0]["ra"] < 0.1, out[0]["ra"])

    def test_notes_carry_over(self):
        # Fable r1 N3: a member with a magnitude from G and BP-RP keeps the note, and the service says so
        a = dict(A, mags={"V": A["mag"], "SG": 14.2}, mag_notes={"SG": "from Gaia G and BP-RP, ±0.07"})
        b = dict(B, mags={"V": B["mag"], "SG": 13.9}, service="ESA Gaia archive (DR4) (V from G, DR3 relation)")
        out = core.merge_close_gaia_pairs([a, b])[0]
        self.assertEqual(out["mag_notes"], {"SG": "from Gaia G and BP-RP, ±0.07"})
        self.assertIn("V from G", out["service"])
        a2 = dict(A, service="ESA Gaia archive (DR4) (V from G, DR3 relation)")
        out = core.merge_close_gaia_pairs([a2, dict(B)])[0]   # the brightest from GSPC, the other from G
        self.assertIn("(V from G for part of the pair)", out["service"])
        # Fable r1 N4: the varying member is named
        a3 = dict(A, gaia_var={"flag": "VARIABLE", "cls": "ECL", "iqr": 0.05, "details": True, "release": "DR4"})
        out = core.merge_close_gaia_pairs([a3, dict(B)])[0]
        self.assertEqual(out["gaia_var"]["of"], A["auid"])


if HAVE_TK:
    import clearv_app as ca  # noqa: E402
    import test_240_s as S  # noqa: E402

    @unittest.skipUnless(S.fits is not None, "needs astropy")
    class TestIsolatedComps(unittest.TestCase):
        """On test_240_s's made-up night: a catalog neighbour 2.5 FWHM from STEADY A."""
        setUpClass = S.TestSurveyInTheApp.__dict__["setUpClass"]
        tearDownClass = S.TestSurveyInTheApp.__dict__["tearDownClass"]
        _wait = S.TestSurveyInTheApp._wait

        def _setup(self, dmag=0.5, dist=10.0, **kw):
            app = S.TestSurveyInTheApp._setup(self, linear=1e9, **kw)
            x, y = next((x, y) for x, y, st in app.chart_placed if st["label"] == "STEADY A")
            app.chart_placed.append((x + dist, y, {"label": "NEIGHBOUR", "mag": 12.0 + dmag, "band": "V",
                                                   "catalog": "Gaia DR4", "ra": 30.0, "dec": 0.0,
                                                   "mags": {"V": 12.0 + dmag},
                                                   # a known variable: never a candidate, never in the
                                                   # aperture trial, but its light still counts
                                                   "variable": [{"source": "VSX", "name": "NV", "desc": "x"}]}))
            return app

        def test_blended_star_not_suggested(self):
            app = self._setup()
            names = self._wait(app)
            self.assertNotIn("STEADY A", names)
            self.assertIn("STEADY A", app._suggest_blend_out)
            said = [t for t in self.lines if t.startswith("Suggested comps")][-1]
            self.assertIn(" Left out as not isolated: STEADY A (a star 0.5 mag fainter ", said)
            self.assertIn(" away adds light in its aperture).", said)

        def test_faint_neighbour_ignored(self):
            app = self._setup(dmag=3.2)
            self.assertIn("STEADY A", self._wait(app))
            self.assertEqual(app._suggest_blend_out, {})

        def test_neighbour_beyond_reach_ignored(self):
            app = self._setup(dist=5 + 2 * 4.5 + 1.0)   # aperture 5 + 2 FWHM (4.5) = 14 px; 15 px away
            self.assertIn("STEADY A", self._wait(app))

        def test_same_star_in_another_catalog_is_no_neighbor(self):
            # Fable r1 N1: an entry under 1" (here 1 px at the made-up night's scale or none) is the star itself
            app = self._setup(dist=1.0)
            self.assertIn("STEADY A", self._wait(app))

        def test_neighbor_without_a_band_magnitude(self):
            # Fable r1 N2: judged by its V, or its Gaia G
            app = self._setup()
            nb = app.chart_placed[-1][2]
            nb["mag"] = None
            nb["mags"] = {}
            nb["bright"] = 12.4
            names = self._wait(app)
            self.assertNotIn("STEADY A", names)

        def test_field_with_only_blended_stars_says_so(self):
            app = self._setup()
            placed = list(app.chart_placed)
            for x, y, st in placed:
                if st["label"] not in ("T", "NEIGHBOUR"):
                    app.chart_placed.append((x + 9.0, y, {"label": "N " + st["label"], "mag": st["mag"] + 0.2,
                                                          "band": "V", "catalog": "Gaia DR4", "ra": 30.0, "dec": 0.0,
                                                          "mags": {"V": st["mag"] + 0.2},
                                                          "variable": [{"source": "VSX", "name": "n", "desc": "x"}]}))
            app._suggest_comps()
            import time
            t0 = time.time()
            while getattr(app, "_suggest_drift_pending", False) and time.time() - t0 < 60:
                app.update()
                time.sleep(0.02)
            app.update()
            self.assertEqual(app.suggested_comps, [])
            said = " ".join(self.lines)
            self.assertIn("has a close neighbor", said)
            self.assertIn("Left out as not isolated:", said)
            self.assertNotIn("varies in Gaia DR4", said)

        def test_panel_says_the_pair_is_one(self):
            app = self._setup()
            self._wait(app)
            app.field_check_sources = ["VSX", "SIMBAD"]
            role = ca.COMP_ROLES[0]
            x, y, st = next(p_ for p_ in app.chart_placed if p_[2]["label"] == "STEADY B")
            st.update(catalog="Gaia DR4", pair={"names": ["Gaia DR4 439075232527136896"], "sep": 0.438})
            try:
                getattr(app, f"{role}_name").set("STEADY B")
                setattr(app, f"{role}_xy", (x, y))
                app.update_star_panel()
                text = app.star_status[role].get()
                self.assertIn("V from Gaia DR4 (with Gaia DR4 439075232527136896 0.4\u2033 away, counted as one)",
                              text)
            finally:
                getattr(app, f"{role}_name").set("")
                setattr(app, f"{role}_xy", None)

        def test_merged_away_name_finds_the_pair(self):
            # Fable r2 N4: typing the fainter half's name lands on the star counted as one
            app = self._setup()
            st = next(p_[2] for p_ in app.chart_placed if p_[2]["label"] == "STEADY C")
            st.update(auid="Gaia DR4 439075232527137024", catalog="Gaia DR4",
                      pair={"names": ["Gaia DR4 439075232527136896"], "sep": 0.438})
            app.chart_placed = list(app.chart_placed)   # the name index is rebuilt for a new list
            self.assertIs(app._chart_star_named("Gaia DR4 439075232527136896"), st)
            self.assertIs(app._chart_star_named("Gaia DR4 439075232527137024"), st)

        def test_record_keeps_the_pair_apart(self):
            # Fable r2 N2: a series star's record: not the other half's name, the summed V under its own source
            rec = {"band": "V"}
            star = {"auid": "Gaia DR3 1", "cat_mags": {"Gaia DR3": {"V": 13.27}, "APASS DR9": {"V": 13.3}},
                    "sources": {"Gaia DR3": {"pair": {"names": ["Gaia DR3 2"], "sep": 0.5}}, "APASS DR9": {}}}
            import star_record
            ca.App._record_learn(type("F", (), {})(), rec, star)
            self.assertNotIn("Gaia DR3 2", rec.get("names", []))
            self.assertIn("Gaia DR3 1", rec.get("names", []))
            self.assertEqual(rec["v"], {"Gaia DR3 (pair counted as one)": 13.27, "APASS DR9": 13.3})

        def test_record_of_the_fainter_half(self):
            # Fable r3 N3: a record that is the fainter half's takes neither half's other name
            rec = {"band": "V", "names": ["Gaia DR4 2"]}
            star = {"auid": "Gaia DR4 1", "cat_mags": {"Gaia DR4": {"V": 13.2}},
                    "sources": {"Gaia DR4": {"auid": "Gaia DR4 1", "pair": {"names": ["Gaia DR4 2"], "sep": 0.4}}}}
            ca.App._record_learn(type("F", (), {})(), rec, star)
            self.assertEqual(rec["names"], ["Gaia DR4 2"])

        def test_series_not_judged(self):
            app = self._setup(observations=[object()])
            app.series_path = "x.cvseries"
            try:
                from unittest import mock
                with mock.patch.object(app, "_series_no_survey", return_value=False):
                    app._suggest_comps()
                self.assertEqual(app._suggest_blend_out, {})
            finally:
                app.series_path = ""
                app.observations = []


if __name__ == "__main__":
    unittest.main()
