"""2.4.0 step 9c (#69): the Gaia DR4 constancy gate for the comp survey's S1-S4 and its check star (CK).

John, 4 Dec 2026 (19:24), after the S033 field's numbers (1 deg, G < 14: 1323 NON_VARIABLE, 141 POSSIBLE ~6 mmag,
229 SOLARLIKE ~8 mmag, 191 unclassified ~36 mmag, 51 S, 30 LPV, 17 ECL, 6 DSCT):
  tiered   out = a named periodic class or a G spread >= 20 mmag; fill = POSSIBLE / SOLARLIKE / S / no class under
           20 mmag, used only when the clean stars run short; clean first.
  picks    a comp or check you pick that the gate would leave out: kept, ⚠ (star panel, Log, Findings); a fill star:
           a plain note.
  series   an established series: nothing said."""
import inspect
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import photometry_core as core  # noqa: E402

try:
    import tkinter  # noqa: F401
    tkinter.Tk().destroy()
    HAVE_TK = True
except Exception:
    HAVE_TK = False

if HAVE_TK:
    import clearv_app as ca  # noqa: E402


def gv(flag, cls="", iqr=None, release="DR4", details=True):
    return {"gaia_var": {"flag": flag, "score": 0.5, "release": release, "cls": cls, "iqr": iqr,
                         "details": details}}


class TestGate(unittest.TestCase):
    def test_clean(self):
        for star in (None, {}, gv("NON_VARIABLE"), gv("NOT_AVAILABLE"), gv(""),
                     gv("VARIABLE", "ECL", 0.05, release="DR3")):   # DR3's flag has no class or spread: not used
            self.assertEqual(core.gaia_gate(star), ("clean", ""), star)

    def test_fill(self):
        self.assertEqual(core.gaia_gate(gv("POSSIBLE", "", 0.006)),
                         ("fill", "Gaia DR4: possibly variable, G spread 6 mmag"))
        self.assertEqual(core.gaia_gate(gv("VARIABLE", "SOLARLIKE", 0.0079)),
                         ("fill", "Gaia DR4: variable, solar-like (starspots), G spread 8 mmag"))
        self.assertEqual(core.gaia_gate(gv("VARIABLE", "S", 0.012))[0], "fill")
        self.assertEqual(core.gaia_gate(gv("VARIABLE", "", 0.0199))[0], "fill")
        self.assertEqual(core.gaia_gate(gv("POSSIBLE"))[0], "fill")   # POSSIBLE with no spread

    def test_out(self):
        self.assertEqual(core.gaia_gate(gv("VARIABLE", "ECL", 0.003)),   # a named class, whatever its spread
                         ("out", "Gaia DR4: variable, eclipsing binary, G spread 3 mmag"))
        self.assertEqual(core.gaia_gate(gv("VARIABLE", "LPV", 0.049))[0], "out")
        self.assertEqual(core.gaia_gate(gv("VARIABLE", "DSCT|SXPHE", 0.016))[1],
                         "Gaia DR4: variable, δ Scuti / SX Phe, G spread 16 mmag")
        self.assertEqual(core.gaia_gate(gv("VARIABLE", "", 0.036))[0], "out")          # the spread
        self.assertEqual(core.gaia_gate(gv("VARIABLE", "SOLARLIKE", 0.020))[0], "out")  # 20 mmag is out
        self.assertEqual(core.gaia_gate(gv("POSSIBLE", "", 0.12))[1], "Gaia DR4: possibly variable, G spread 0.12 mag")
        self.assertEqual(core.gaia_gate(gv("VARIABLE", "NEWCLASS", 0.001))[1], "Gaia DR4: variable, newclass, "
                                                                                 "G spread 1 mmag")

    def test_no_details_only_fills(self):
        tier, words = core.gaia_gate(gv("VARIABLE", details=False))
        self.assertEqual(tier, "fill")
        self.assertIn("(class and spread not known tonight)", words)

    def test_merged_star(self):
        star = {"auid": "APASS J024812.2+505255", "sources": {"APASS DR9": {}, "Gaia DR4": gv("VARIABLE", "ECL", .05)}}
        self.assertEqual(core.gaia_gate(star)[0], "out")
        star["sources"]["Gaia DR4"] = {}
        star["sources"]["Gaia DR3"] = gv("VARIABLE", "ECL", 0.05, release="DR3")
        self.assertEqual(core.gaia_gate(star)[0], "clean")


class TestQueries(unittest.TestCase):
    def test_main_query_has_no_join(self):
        q = core.gaia_adql(42.05, 50.88, 0.5, release="DR4")
        self.assertNotIn("vari_summary", q)   # 4 Dec: the join made the main query ~3x slower

    def test_details_query(self):
        q = core.gaia_var_details_adql(42.05, 50.88, 0.5, 17.0)
        self.assertIn("JOIN gaiadr4.vari_summary AS v ON v.source_id = g.source_id", q)
        self.assertIn("g.phot_variable_flag <> 'NON_VARIABLE'", q)
        self.assertIn("v.iqr_mag_g_fov", q)
        self.assertIn("g.phot_variable_best_class", q)

    def test_parse_details(self):
        d = core.parse_gaia_var_details("source_id,phot_variable_best_class,iqr_mag_g_fov\n"
                                        "11,SOLARLIKE,0.0067\n12,,0.0029\n13,ECL,\n")
        self.assertEqual(d, {"11": ("SOLARLIKE", 0.0067), "12": ("", 0.0029), "13": ("ECL", None)})

    def _stars(self):
        return core.parse_gaia_csv(
            "source_id,ra,dec,pmra,pmdec,ref_epoch,phot_g_mean_mag,bp_rp,phot_variable_flag,phot_variable_score,"
            "v_jkc_mag,b_jkc_mag,r_jkc_mag\n"
            "11,42.0,50.9,1,1,2017.5,12.0,0.8,VARIABLE,0.6,12.2,12.9,11.8\n"
            "12,42.1,50.9,1,1,2017.5,12.1,0.8,POSSIBLE,0.2,12.3,13.0,11.9\n"
            "14,42.2,50.9,1,1,2017.5,12.2,0.8,NON_VARIABLE,0.001,12.4,13.1,12.0\n", "V", release="DR4")

    def test_add_details(self):
        stars = core.add_gaia_var_details(self._stars(), ({"11": ("SOLARLIKE", 0.0067), "12": ("", 0.03)}, ""))
        self.assertEqual(stars[0]["gaia_var"]["cls"], "SOLARLIKE")
        self.assertEqual(core.gaia_gate(stars[0])[0], "fill")
        self.assertEqual(core.gaia_gate(stars[1])[0], "out")
        self.assertEqual(core.gaia_gate(stars[2])[0], "clean")
        self.assertEqual(getattr(stars, "var_missing", ""), "")
        self.assertTrue(core._cacheable("Gaia DR4", stars, {"release": "DR4"}))

    def test_details_missing(self):
        stars = core.add_gaia_var_details(self._stars(), (None, "no answer within 25 s"))
        self.assertEqual(stars.var_missing, "no answer within 25 s")
        self.assertFalse(stars[0]["gaia_var"]["details"])
        self.assertEqual(core.gaia_gate(stars[0])[0], "fill")
        self.assertEqual(core.gaia_gate(stars[2])[0], "clean")
        self.assertFalse(core._cacheable("Gaia DR4", stars, {"release": "DR4"}))   # asked again next time

    def test_parse_with_class_columns(self):
        st = core.parse_gaia_csv(
            "source_id,ra,dec,ref_epoch,phot_g_mean_mag,bp_rp,phot_variable_flag,phot_variable_score,"
            "phot_variable_best_class,iqr_mag_g_fov,v_jkc_mag\n11,42.0,50.9,2017.5,12.0,0.8,VARIABLE,0.99,ECL,0.05,12.2\n",
            "V", release="DR4")[0]
        self.assertEqual(core.gaia_gate(st)[0], "out")

    def test_esa_asks_details_for_dr4_only(self):
        main = ("source_id,ra,dec,pmra,pmdec,ref_epoch,phot_g_mean_mag,bp_rp,phot_variable_flag,phot_variable_score,"
                "v_jkc_mag,b_jkc_mag,r_jkc_mag\n11,42.0,50.9,1,1,2017.5,12.0,0.8,VARIABLE,0.9,12.2,12.9,11.8\n")
        asked = []

        def http(url, timeout=None):
            asked.append(url)
            if "vari_summary" in url:
                return b"source_id,phot_variable_best_class,iqr_mag_g_fov\n11,ECL,0.05\n"
            return main.encode()
        with mock.patch.object(core, "_http_get", side_effect=http), \
                mock.patch.object(core, "gaia_archive_held", return_value=0):
            st = core._gaia_esa(42.0, 50.9, 0.3, "V", 17.0, 3000, 5.0, "DR4")
            self.assertEqual(len(asked), 2)
            self.assertEqual(core.gaia_gate(st[0])[0], "out")
            asked.clear()
            core._gaia_esa(42.0, 50.9, 0.3, "V", 17.0, 3000, 5.0, "DR3")
            self.assertEqual(len(asked), 1)

    def test_esa_details_refused_keeps_stars(self):
        main = ("source_id,ra,dec,pmra,pmdec,ref_epoch,phot_g_mean_mag,bp_rp,phot_variable_flag,phot_variable_score,"
                "v_jkc_mag,b_jkc_mag,r_jkc_mag\n11,42.0,50.9,1,1,2017.5,12.0,0.8,VARIABLE,0.9,12.2,12.9,11.8\n")

        def http(url, timeout=None):
            if "vari_summary" in url:
                raise RuntimeError("the Gaia ESA archive answered HTTP 500")
            return main.encode()
        with mock.patch.object(core, "_http_get", side_effect=http), \
                mock.patch.object(core, "gaia_archive_held", return_value=0):
            st = core._gaia_esa(42.0, 50.9, 0.3, "V", 17.0, 3000, 5.0, "DR4")
        self.assertEqual(len(st), 1)
        self.assertIn("HTTP 500", st.var_missing)
        self.assertEqual(core.gaia_gate(st[0])[0], "fill")

    def test_cache_key(self):
        k4 = core.catalog_cache_key("Gaia DR4", 2.8, 50.9, 60.0, "V", {"max_rows": 3000, "glimit": 17.0})
        k3 = core.catalog_cache_key("Gaia DR3", 2.8, 50.9, 60.0, "V", {"max_rows": 3000, "glimit": 17.0})
        self.assertEqual(k4.get("var"), 1)     # 9b's DR4 entries (no class or spread) are not reused
        self.assertNotIn("var", k3)
        src = inspect.getsource(core.fetch_gaia)
        self.assertIn('if k not in ("release", "var")}, half="deep"', src)   # the deep half's DR3 entry kept
        self.assertIn('getattr(got[1], "var_missing", "")', src)


@unittest.skipUnless(HAVE_TK, "needs Tk")
class TestAppWiring(unittest.TestCase):
    def test_wired(self):
        src = inspect.getsource(ca.App._suggest_comps)
        self.assertIn("tier, g_words = core.gaia_gate(st)", src)
        self.assertIn("(c[0] in gaia_soft) == soft_pass", src)
        self.assertIn("self._gaia_out_words(gaia_out, faint)", src)
        self.assertIn("best.append((soft, sc,", inspect.getsource(ca.App._best_check_star))
        self.assertIn("pool = clean", inspect.getsource(ca.App._survey_final_picks))
        self.assertIn("core.gaia_gate(star)", inspect.getsource(ca.App._vet_choice))
        self.assertIn("not hits and not self.observations", inspect.getsource(ca.App.update_star_panel))

    def test_out_words(self):
        w = ca.App._gaia_out_words({"A": ("Gaia DR4: variable, eclipsing binary, G spread 50 mmag", 0.2),
                                    "far": ("Gaia DR4: variable, long-period variable", 3.0)})
        self.assertEqual(w, " Left out by the Gaia DR4 constancy check: A (variable, eclipsing binary, G spread "
                            "50 mmag).")
        self.assertEqual(ca.App._gaia_out_words({}), "")


if HAVE_TK:
    import test_240_s as S  # noqa: E402

    @unittest.skipUnless(S.fits is not None, "needs astropy")
    class TestGateInTheSurvey(unittest.TestCase):
        """On test_240_s's made-up night (STEADY A-D steady, WOBBLY varies, PEAKY near the linear limit)."""
        setUpClass = S.TestSurveyInTheApp.__dict__["setUpClass"]
        tearDownClass = S.TestSurveyInTheApp.__dict__["tearDownClass"]
        _wait = S.TestSurveyInTheApp._wait

        def _setup(self, flags, peaky_b=13.15, **kw):
            app = S.TestSurveyInTheApp._setup(self, linear=1e9, **kw)   # PEAKY passes the linear test here ...
            for _x, _y, st in app.chart_placed:
                if st["label"] == "PEAKY":
                    st["mags"] = {"V": 12.0, "B": peaky_b}   # ... but 0.55 redder: the 0.6 colour tier only
                if st["label"] in flags:
                    st.update(gv(*flags[st["label"]]))
            return app

        def test_out_star_never_suggested(self):
            app = self._setup({"STEADY A": ("VARIABLE", "ECL", 0.05)})
            names = self._wait(app)
            self.assertNotIn("STEADY A", names)
            self.assertIn("PEAKY", names)
            said = [t for t in self.lines if t.startswith("Suggested comps")][-1]
            self.assertIn("Left out by the Gaia DR4 constancy check: STEADY A (variable, eclipsing binary, G spread "
                          "50 mmag).", said)
            self.assertNotEqual((app.suggested_check or ("",))[0], "STEADY A")

        def test_fill_star_only_when_short(self):
            # clean first: PEAKY (the wider colour tier, clean) comes before STEADY B (tight colour, spots)
            app = self._setup({"STEADY B": ("VARIABLE", "SOLARLIKE", 0.008)})
            names = self._wait(app)
            self.assertNotIn("STEADY B", names)
            self.assertEqual(set(names), {"STEADY A", "STEADY C", "STEADY D", "PEAKY"})
            # short of clean stars: it fills in, said in a plain note on its S line
            app = self._setup({"STEADY B": ("VARIABLE", "SOLARLIKE", 0.008), "STEADY C": ("POSSIBLE", "", 0.006),
                               "PEAKY": ("VARIABLE", "LPV", 0.04)})
            names = self._wait(app)
            self.assertEqual(names[:2], ["STEADY A", "STEADY D"])
            self.assertEqual(set(names[2:]), {"STEADY B", "STEADY C"})
            line = [ln for ln in app._suggested_lines() if ln.startswith(f"S{names.index('STEADY B') + 1} =")][0]
            self.assertIn("; Gaia DR4: variable, solar-like (starspots), G spread 8 mmag (too few stars Gaia calls "
                          "constant are left)", line)
            self.assertNotIn("⚠", line)

        def test_clean_night_unchanged(self):
            app = self._setup({"STEADY A": ("NON_VARIABLE",), "STEADY B": ("NOT_AVAILABLE",)})
            self.assertEqual(set(self._wait(app)), {"STEADY A", "STEADY B", "STEADY C", "STEADY D"})

        def test_hand_pick_warns_and_keeps(self):
            app = self._setup({"STEADY A": ("VARIABLE", "ECL", 0.05), "STEADY B": ("POSSIBLE", "", 0.006)})
            self._wait(app)
            role = ca.COMP_ROLES[0]
            xy = next((x, y) for x, y, st in app.chart_placed if st["label"] == "STEADY A")
            self.lines.clear()
            app._vet_choice(role, xy)
            warn = [t for t in self.lines if "STEADY A" in t]
            self.assertTrue(warn and warn[0].startswith("⚠ "), self.lines)
            self.assertIn("Gaia DR4: variable, eclipsing binary, G spread 50 mmag: a varying comp shifts every "
                          "measurement it touches", warn[0])
            self.assertTrue(any("STEADY A" in f.text for f in app.findings.items), "not in Findings")
            # a fill star: no ⚠ line
            self.lines.clear()
            xy_b = next((x, y) for x, y, st in app.chart_placed if st["label"] == "STEADY B")
            app._vet_choice(role, xy_b)
            self.assertFalse([t for t in self.lines if "⚠" in t], self.lines)

        def test_series_says_nothing(self):
            app = self._setup({"STEADY A": ("VARIABLE", "ECL", 0.05)}, observations=[object()])
            role = ca.COMP_ROLES[0]
            xy = next((x, y) for x, y, st in app.chart_placed if st["label"] == "STEADY A")
            self.lines.clear()
            app._vet_choice(role, xy)
            self.assertFalse([t for t in self.lines if "Gaia DR4" in t])
            app.observations = []


if __name__ == "__main__":
    unittest.main()
