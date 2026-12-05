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

    def test_wider_pair_and_other_catalogs_untouched(self):
        far = dict(A, ra=A["ra"] + 2.5 / 3600 / math.cos(math.radians(A["dec"])))   # 2.5" apart: two stars
        self.assertEqual(len(core.merge_close_gaia_pairs([far, dict(B)])), 2)
        a3, b3 = dict(A, catalog="Gaia DR3"), dict(B, catalog="Gaia DR3")   # DR3 lists: left as they are
        self.assertEqual(len(core.merge_close_gaia_pairs([a3, b3])), 2)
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

    def test_esa_half_merges_dr4_only_and_cache_asks_again(self):
        src = inspect.getsource(core._gaia_esa)
        self.assertIn('if release == "DR4":\n        stars = merge_close_gaia_pairs(stars)', src)
        k4 = core.catalog_cache_key("Gaia DR4", 2.8, 50.9, 60.0, "V", {"max_rows": 3000, "glimit": 17.0})
        self.assertEqual(k4.get("var"), 2)   # fields cached before the merge are asked again

    def test_deep_dr3_twin_of_a_merged_pair_dropped(self):
        # combine_gaia: VizieR's DR3 star at the pair (G 13.40) is the merged DR4 star, not a third star
        pair = core.merge_close_gaia_pairs([dict(A), dict(B)])
        dr3 = dict(B, auid="Gaia DR3 439075232525528064", catalog="Gaia DR3", bright=13.402096,
                   ra=41.85332445221825, dec=50.75250876761448)
        out = core.combine_gaia(pair, [dr3], 3000)
        self.assertEqual(len(out), 1)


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
