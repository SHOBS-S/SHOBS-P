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

    def test_named_class_out_whatever_the_flag(self):
        # John 4 Dec (review S11): POSSIBLE with a named class is out too
        self.assertEqual(core.gaia_gate(gv("POSSIBLE", "ECL", 0.003))[0], "out")
        self.assertEqual(core.gaia_gate(gv("POSSIBLE", "SOLARLIKE", 0.003))[0], "fill")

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

    def test_parse_details_refuses_a_non_answer(self):
        # review M3: an empty or garbled answer is never "no star varies here"
        for bad in ("", "<html>Service unavailable</html>", "foo,bar\n1,2\n"):
            with self.assertRaises(ValueError):
                core.parse_gaia_var_details(bad)
        self.assertEqual(core.parse_gaia_var_details("source_id,phot_variable_best_class,iqr_mag_g_fov\n"), {})

    def test_details_cut_short(self):
        # review M3: a flagged star the answer does not list is not "no class, no spread"; nothing is cached
        stars = core.add_gaia_var_details(self._stars(), ({"11": ("SOLARLIKE", 0.0067)}, ""))
        self.assertFalse(stars[1]["gaia_var"]["details"])
        self.assertEqual(stars.var_missing, "the answer left out 1 flagged star")
        self.assertFalse(core._cacheable("Gaia DR4", stars, {"release": "DR4"}))
        with mock.patch.object(core, "GAIA_VAR_DETAILS_ROWS", 2):
            full = core.add_gaia_var_details(self._stars(), ({"11": ("", 0.001), "12": ("", 0.002)}, ""))
        self.assertIn("stopped at 2 rows", full.var_missing)

    def test_details_query_left_join_ordered(self):
        q = core.gaia_var_details_adql(42.05, 50.88, 0.5, 17.0)
        self.assertIn("LEFT OUTER JOIN gaiadr4.vari_summary", q)
        self.assertTrue(q.endswith("ORDER BY g.phot_g_mean_mag"))

    def test_slow_details_do_not_hold_the_answer(self):
        import threading
        import time
        gate = threading.Event()
        job = core._GaiaVarJob(lambda _partial=None: gate.wait(5) and {})
        t0 = time.monotonic()
        got, why = job.result(25.0, after=0.3)
        self.assertLess(time.monotonic() - t0, 1.5)
        self.assertIsNone(got)
        self.assertIn("no answer within", why)
        gate.set()

    def test_details_http_error_in_plain_words(self):
        import urllib.error

        def http(url, timeout=None):
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, None)
        with mock.patch.object(core, "_http_get", side_effect=http):
            got, why = core._start_gaia_var_details(42.0, 50.9, 0.3, 17.0, 5.0).result(5.0)
        self.assertIsNone(got)
        self.assertEqual(why, "the Gaia ESA archive is busy (too many requests)")
        self.assertNotIn("HTTP Error", why)

    def test_spares_gated_on_new_nights(self):
        placed = [(50.0, 50.0, dict(gv("VARIABLE", "ECL", 0.05), mag=12.0, label="E")),
                  (150.0, 150.0, dict(gv("POSSIBLE", "", 0.005), mag=12.1, label="P")),
                  (100.0, 30.0, {"mag": 12.2, "label": "C"})]
        reasons = {}
        got = core.pick_spare_comps(placed, [], (200, 200), 3.0, 8.0, (11.0, 13.0), reasons=reasons, gaia_gate=True)
        self.assertEqual([st["label"] for _x, _y, st in got], ["P", "C"])
        self.assertEqual(reasons, {"varies in Gaia DR4": 1})
        got = core.pick_spare_comps(placed, [], (200, 200), 3.0, 8.0, (11.0, 13.0))   # a loaded series: as before
        self.assertEqual(len(got), 3)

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
        # #143: the keep rule (var_missing among it) is one helper for a half on time and a late one
        self.assertIn("_half_keepable(got)", src)
        self.assertIn('getattr(got[1], "var_missing", "")', inspect.getsource(core._half_keepable))
        rows = core.CatalogRows([{"ra": 1.0}])
        rows.var_missing = "no answer"
        self.assertFalse(core._half_keepable(("ok", rows)))
        self.assertTrue(core._half_keepable(("ok", core.CatalogRows([{"ra": 1.0}]))))
        self.assertIn('if k != "var"}', src)   # review S8: the DR3 fallback key is the DR3 half's own


@unittest.skipUnless(HAVE_TK, "needs Tk")
class TestAppWiring(unittest.TestCase):
    def test_wired(self):
        src = inspect.getsource(ca.App._suggest_comps)
        self.assertIn("tier, g_words = core.gaia_gate(st)", src)
        self.assertIn("(c[0] in gaia_soft) == soft_pass", src)
        self.assertIn("self._gaia_out_words(gaia_out, faint)", src)
        self.assertIn("best.append((soft, sc,", inspect.getsource(ca.App._best_check_star))
        self.assertIn("pool = clean", inspect.getsource(ca.App._survey_final_picks))
        self.assertIn("self._gaia_pick_check(role, xy)", inspect.getsource(ca.App._vet_choice))
        self.assertIn("self._gaia_pick_check(role, getattr(self, f\"{role}_xy\", None), say=False)",
                      inspect.getsource(ca.App._auto_place_named_slots))
        self.assertIn("not hits and not self._gaia_series_quiet()", inspect.getsource(ca.App.update_star_panel))

    def test_fill_line_keeps_raw_peak_without_survey(self):
        # review M1: the Gaia note no longer takes the raw-peak words' elif
        app = mock.MagicMock()
        app.mode_key = "variables"
        app.suggested_comps = [("P", 0.2, 10.0, 10.0)]
        app.suggested_info = {"P": {"mag": 12.0, "band": "V", "dm": 0.2, "peak": 30000.0, "linear": 60000.0,
                                    "survey": None, "gaia": "Gaia DR4: possibly variable, G spread 5 mmag"}}
        app.suggested_check = None
        for r in ca.COMP_ROLES:
            setattr(app, f"{r}_xy", None)
        line = ca.App._suggested_lines(app)[1]
        self.assertIn(", raw peak 30,000 ADU (50% of the linear limit); Gaia DR4: possibly variable, G spread 5 mmag "
                      "(too few stars Gaia calls constant are left)", line)

    def _final(self, picks, soft, choose_set_answers):
        import numpy as np
        import comp_survey as cs
        app = mock.MagicMock()
        app.observations = []
        app._suggest_gaia_soft = {n: "Gaia DR4: possibly variable" for n in soft}
        names = ["C1", "S1", "S2", "S3"]
        survey = {"flip": True, "index": {n: k for k, n in enumerate(names)}, "scatter": np.full(4, 0.005),
                  "step": np.zeros(4), "dist": np.zeros(4), "ref_scatter": 0.005, "tdiffs": np.zeros((5, 4)),
                  "b_rows": [], "a_rows": []}
        cands = [(n, 0.0, 0.0, 0.0, 0.6) for n in names]
        choose = lambda pool, gate: [(c[0], 0.0) for c in pool]  # noqa: E731
        with mock.patch.object(cs, "choose_set", side_effect=choose_set_answers) as cset:
            out = ca.App._survey_final_picks(app, picks, survey, choose, cands, set(names), set(), 0.6)
        return out, cset

    def test_flip_night_never_swaps_a_constant_star_for_a_soft_one(self):
        # review M2 / S-A: 1 constant + 3 soft picks; choose_set's best set drops the only constant star
        picks = [("C1", 0.0), ("S1", 0.0), ("S2", 0.0), ("S3", 0.0)]
        out, cset = self._final(picks, {"S1", "S2", "S3"}, [(["S1", "S2", "S3"], 0.001, 0.0005)])
        self.assertEqual([n for n, _d in out[0]], ["C1", "S1", "S2", "S3"])   # the picks stay
        self.assertNotEqual(out[1], out[1])   # set step NaN
        self.assertEqual(cset.call_count, 1)   # one constant star: no retry among them

    def test_flip_night_set_keeping_every_constant_star_is_taken(self):
        picks = [("C1", 0.0), ("S1", 0.0), ("S2", 0.0), ("S3", 0.0)]
        out, _c = self._final(picks, {"S1", "S2", "S3"}, [(["C1", "S2"], 0.001, 0.0005)])
        self.assertEqual([n for n, _d in out[0]], ["C1", "S2"])
        self.assertAlmostEqual(out[1], 0.001)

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

        def test_panel_warns_and_finding_goes_with_the_slot(self):
            app = self._setup({"STEADY A": ("VARIABLE", "ECL", 0.05), "STEADY B": ("POSSIBLE", "", 0.006)})
            self._wait(app)
            app.field_check_sources = ["VSX", "SIMBAD"]
            role = ca.COMP_ROLES[0]
            xy = next((x, y) for x, y, st in app.chart_placed if st["label"] == "STEADY A")
            getattr(app, f"{role}_name").set("STEADY A")
            setattr(app, f"{role}_xy", xy)
            app.update_star_panel()
            text = app.star_status[role].get()
            self.assertTrue(text.startswith("⚠ Gaia DR4: variable, eclipsing binary, G spread 50 mmag: a varying "
                                            "comp shifts every measurement it touches"), text)
            self.assertIn("not listed as a variable (", text)        # review S5
            self.assertNotIn("not a known or suspected variable", text)
            app._vet_choice(role, xy)
            self.assertEqual(sum("STEADY A" in f.text for f in app.findings.items), 1)
            app._place_finding(role, None)   # the slot marked again or cleared
            self.assertFalse([f for f in app.findings.items if "STEADY A" in f.text])
            # a fill star: a plain note on the panel
            xy_b = next((x, y) for x, y, st in app.chart_placed if st["label"] == "STEADY B")
            getattr(app, f"{role}_name").set("STEADY B")
            setattr(app, f"{role}_xy", xy_b)
            app.update_star_panel()
            text = app.star_status[role].get()
            self.assertNotIn("⚠ Gaia", text)
            self.assertIn("Gaia DR4: possibly variable, G spread 6 mmag", text)
            getattr(app, f"{role}_name").set("")
            setattr(app, f"{role}_xy", None)

        def test_gate_names_an_empty_field(self):
            # review S4: every star of the right brightness varies in Gaia DR4: said, not "no labeled star"
            out = {n: ("VARIABLE", "ECL", 0.05) for n in ("STEADY A", "STEADY B", "STEADY C", "STEADY D", "PEAKY", "WOBBLY")}
            app = self._setup(out)
            app._suggest_comps()   # (nothing to survey: no candidate is left; the drift is read first)
            import time
            t0 = time.time()
            while getattr(app, "_suggest_drift_pending", False) and time.time() - t0 < 60:
                app.update()
                time.sleep(0.02)
            app.update()
            said = " ".join(self.lines)
            self.assertIn("Gaia DR4", said)
            self.assertNotIn("No labeled star within 1 mag of the target here (closest", said)
            self.assertEqual(app.suggested_comps, [])

        def test_series_not_gated(self):
            # review S7 / S-B: an established series (it has a file) is never gated; a new night's unsaved run is
            app = self._setup({"STEADY A": ("VARIABLE", "ECL", 0.05)}, observations=[object()])
            app.series_path = "x.cvseries"
            try:
                with mock.patch.object(app, "_series_no_survey", return_value=False):
                    app._suggest_comps()
                self.assertEqual(app._suggest_gaia_out, {})
            finally:
                app.series_path = ""
                app.observations = []
            app = self._setup({"STEADY A": ("VARIABLE", "ECL", 0.05)}, observations=[object()])
            self.assertFalse(app._gaia_series_quiet())   # Run before Save: still a new night
            app.observations = []

        def test_ck_prefers_a_constant_star(self):
            app = self._setup({"STEADY A": ("POSSIBLE", "", 0.003), "STEADY B": ("POSSIBLE", "", 0.003),
                               "STEADY C": ("POSSIBLE", "", 0.003), "STEADY D": ("POSSIBLE", "", 0.003)})
            self._wait(app)
            ck = app.suggested_check
            if ck is not None:
                note = app.suggested_check_note
                soft = ck[0] in app._suggest_gaia_soft
                self.assertEqual(soft, "(no star Gaia calls constant qualifies)" in note, note)

        def test_replace_keeps_the_finding(self):
            # review S-C: Solve again re-places the slot (no vet): the Findings entry comes back quietly
            app = self._setup({"STEADY A": ("VARIABLE", "ECL", 0.05)})
            self._wait(app)
            role = ca.COMP_ROLES[0]
            xy = next((x, y) for x, y, st in app.chart_placed if st["label"] == "STEADY A")
            app._vet_choice(role, xy)
            app._place_finding(role, None)
            self.lines.clear()
            app._gaia_pick_check(role, xy, say=False)
            self.assertEqual(sum("STEADY A" in f.text for f in app.findings.items), 1)
            self.assertFalse([t for t in self.lines if "STEADY A" in t])   # no second Log line
            app._place_finding(role, None)

        def test_series_says_nothing(self):
            app = self._setup({"STEADY A": ("VARIABLE", "ECL", 0.05)}, observations=[object()])
            app.series_path = "x.cvseries"
            role = ca.COMP_ROLES[0]
            xy = next((x, y) for x, y, st in app.chart_placed if st["label"] == "STEADY A")
            self.lines.clear()
            try:
                app._vet_choice(role, xy)
                self.assertFalse([t for t in self.lines if "Gaia DR4" in t])
            finally:
                app.series_path = ""
                app.observations = []


if __name__ == "__main__":
    unittest.main()


if HAVE_TK:
    import test_234 as T234  # noqa: E402

    class TestReplaceAfterSolve(unittest.TestCase):
        """Review S-C (round 3): a name kept from an earlier run on a new night, placed by the solve
        (_auto_place_named_slots): its Gaia DR4 Findings entry comes back; an established series: none."""
        setUpClass = T234.TestMarkersAfterSolve.__dict__["setUpClass"]
        tearDownClass = T234.TestMarkersAfterSolve.__dict__["tearDownClass"]
        _solved = T234.TestMarkersAfterSolve._solved

        def _run(self, series_path=""):
            img, pts = T234._field()
            app = self._solved(img, pts)
            app.series_path = series_path
            app.observations = []
            app.findings.clear()
            for r in list(self.ca.COMP_ROLES) + ["check"]:
                setattr(app, f"{r}_xy", None)
                getattr(app, f"{r}_name").set("")
                getattr(app, f"{r}_mag").set("")
            app.comp_coords = {}
            app.chart_placed[5][2].update(gv("VARIABLE", "ECL", 0.05))
            app.check_name.set("TYC 1-5-1")
            app.check_mag.set("9.786")
            try:
                placed = app._auto_place_named_slots()
            finally:
                app.series_path = ""
            self.assertIn("check", placed)
            return [f for f in app.findings.items if "TYC 1-5-1" in f.text and "Gaia DR4" in f.text]

        def test_new_night_finding_comes_back(self):
            got = self._run()
            self.assertEqual(len(got), 1)
            self.assertTrue(got[0].text.startswith("⚠ Check TYC 1-5-1: Gaia DR4: variable, eclipsing binary"))

        def test_established_series_quiet(self):
            self.assertEqual(self._run("x.cvseries"), [])

        def test_saved_series_clears_entries(self):
            self._run()
            self.app._gaia_findings_off()
            self.assertFalse([f for f in self.app.findings.items if "Gaia DR4" in f.text])
