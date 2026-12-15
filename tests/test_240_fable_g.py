"""2.4.0 Fable review, G items (Gaia DR4), SHOBS-P parts.

G-2 / G-10 (John 6 Dec 2026, after live tests on the S033 and HAT-P-32 b fields): a flagged star with no named
class and a G spread of 20 up to 100 mmag whose G photometry Gaia's own indicators tie to the instrument
(|IPD| or |flux excess| correlation >= 0.5) only fills in; 100 mmag or more stays out; the 20 mmag cut is unchanged.
Gaia's non-single-star bit 4 (eclipsing) is out; any other bit is a plain note."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import photometry_core as core  # noqa: E402


def gv(flag="VARIABLE", cls="", iqr=None, nss=None, ipd=None, exf=None, details=True):
    d = {"flag": flag, "score": 0.6, "release": "DR4", "cls": cls, "iqr": iqr, "details": details}
    for k, v in (("nss", nss), ("ipd", ipd), ("exf", exf)):
        if v is not None:
            d[k] = v
    return {"gaia_var": d}


class TestG2Spurious(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(core.GAIA_GATE_IQR, 0.020)   # John 6 Dec: unchanged
        self.assertEqual(core.GAIA_SPURIOUS_CORR, 0.5)
        self.assertEqual(core.GAIA_SPURIOUS_MAX_IQR, 0.100)

    def test_instrumental_spread_fills(self):
        for kw in ({"ipd": -0.82}, {"exf": 0.62}, {"ipd": 0.5}):
            tier, words = core.gaia_gate(gv(iqr=0.045, **kw))
            self.assertEqual(tier, "fill", kw)
            self.assertIn("spread may be instrumental", words)

    def test_big_spread_stays_out(self):
        tier, words = core.gaia_gate(gv(iqr=0.18, ipd=0.70, exf=0.96))
        self.assertEqual(tier, "out")
        self.assertNotIn("instrumental", words)

    def test_no_signature_stays_out(self):
        self.assertEqual(core.gaia_gate(gv(iqr=0.045, ipd=0.2, exf=-0.49))[0], "out")
        self.assertEqual(core.gaia_gate(gv(iqr=0.045))[0], "out")   # extra answer missing: as before

    def test_named_class_not_rescued(self):
        self.assertEqual(core.gaia_gate(gv(cls="ECL", iqr=0.03, ipd=0.9))[0], "out")
        self.assertEqual(core.gaia_gate(gv(cls="LPV", iqr=0.01, exf=0.9))[0], "out")

    def test_fill_classes_rescued(self):
        for cls in ("SOLARLIKE", "S"):
            self.assertEqual(core.gaia_gate(gv(cls=cls, iqr=0.03, exf=0.7))[0], "fill")

    def test_small_spread_unchanged(self):
        tier, words = core.gaia_gate(gv(iqr=0.006, ipd=0.9))
        self.assertEqual(tier, "fill")
        self.assertNotIn("instrumental", words)   # said only where it changed the verdict

    def test_nan_correlation_ignored(self):
        self.assertEqual(core.gaia_gate(gv(iqr=0.03, ipd=float("nan"), exf="x"))[0], "out")


class TestG10Binaries(unittest.TestCase):
    def test_eclipsing_bit_out(self):
        for nss in (4, 5, 12):
            tier, words = core.gaia_gate(gv("POSSIBLE", iqr=0.004, nss=nss))
            self.assertEqual(tier, "out", nss)
            self.assertIn("eclipsing", words)

    def test_other_bits_plain_note(self):
        tier, words = core.gaia_gate(gv(cls="SOLARLIKE", iqr=0.008, nss=2))
        self.assertEqual(tier, "fill")
        self.assertIn("in Gaia's binary tables (spectroscopic)", words)
        tier, words = core.gaia_gate(gv("POSSIBLE", iqr=0.004, nss=9))
        self.assertEqual(tier, "fill")
        self.assertIn("astrometric, resolved pair", words)

    def test_no_bits(self):
        self.assertNotIn("binary tables", core.gaia_gate(gv(cls="S", iqr=0.008, nss=0))[1])


class TestExtraQuestion(unittest.TestCase):
    def setUp(self):
        core._GAIA_TRANSITS["t"] = {}   # G-9 (a): the transit table known (empty), so it is not fetched here

    def tearDown(self):
        core._GAIA_TRANSITS.clear()

    DETAILS = ("source_id,phot_variable_best_class,iqr_mag_g_fov\n"
               "11,,0.045\n12,ECL,0.05\n13,SOLARLIKE,0.008\n")
    EXTRA = ("source_id,non_single_star,phot_g_corr_ipd,phot_g_corr_exf\n"
             "11,0,-0.8214,0.4918\n13,4,0.05,0.10\n")

    def test_extra_ids_and_query(self):
        d = core.parse_gaia_var_details(self.DETAILS)
        self.assertEqual(sorted(core.gaia_var_extra_ids(d)), ["11", "13"])   # not the named class
        q = core.gaia_var_extra_adql(["11", "13"])
        self.assertIn("gaiadr4.all_source_flags AS f LEFT OUTER JOIN gaiadr4.spurious_signal", q)
        self.assertIn("IN (11,13)", q)
        with self.assertRaises(ValueError):
            core.gaia_var_extra_adql(["11; DROP"])

    def test_parse_extra_refuses_non_answer(self):
        with self.assertRaises(ValueError):
            core.parse_gaia_var_extra("<html>503</html>")
        self.assertEqual(core.parse_gaia_var_extra(self.EXTRA)["13"], (4, 0.05, 0.10))

    def _stars(self):
        return core.CatalogRows([
            {"auid": f"Gaia DR4 {sid}", "gaia_var": {"flag": "VARIABLE", "score": 0.6, "release": "DR4"}}
            for sid in ("11", "12", "13")])

    def test_end_to_end(self):
        with mock.patch.object(core, "_http_get", return_value=self.DETAILS.encode()), \
                mock.patch.object(core, "_http_post", return_value=self.EXTRA.encode()) as post:
            answer = core._start_gaia_var_details(42.0, 50.9, 0.3, 17.0, 5.0).result(5.0)
        self.assertIn(b"QUERY=", post.call_args[0][1])
        stars = core.add_gaia_var_details(self._stars(), answer)
        self.assertEqual(stars.var_missing, "")
        self.assertEqual(stars.var_extra_missing, "")
        self.assertEqual(core.gaia_gate(stars[0])[0], "fill")   # 45 mmag, IPD -0.82: instrumental
        self.assertEqual(core.gaia_gate(stars[1])[0], "out")    # ECL
        self.assertEqual(core.gaia_gate(stars[2])[0], "out")    # eclipsing bit

    def test_extra_fails_keeps_details_not_cached(self):
        with mock.patch.object(core, "_http_get", return_value=self.DETAILS.encode()):
            answer = core._start_gaia_var_details(42.0, 50.9, 0.3, 17.0, 5.0).result(5.0)   # conftest: no POST
        stars = core.add_gaia_var_details(self._stars(), answer)
        self.assertEqual(stars.var_missing, "")
        self.assertIn("no network", stars.var_extra_missing)
        self.assertEqual(core.gaia_gate(stars[0])[0], "out")   # judged by class and spread alone, as before
        self.assertFalse(core._cacheable("Gaia DR4", stars, {}))

    def test_slow_extra_does_not_cost_the_details(self):
        import threading
        gate = threading.Event()

        def slow_post(url, data, timeout=None):
            gate.wait(5)
            raise OSError("late")
        with mock.patch.object(core, "_http_get", return_value=self.DETAILS.encode()), \
                mock.patch.object(core, "_http_post", side_effect=slow_post):
            got, why = core._start_gaia_var_details(42.0, 50.9, 0.3, 17.0, 5.0).result(5.0, after=0.5)
        gate.set()
        self.assertIsNotNone(got)
        self.assertEqual(why, "")
        self.assertEqual(got.extra_why, "no answer yet")
        stars = core.add_gaia_var_details(self._stars(), (got, why))
        self.assertEqual(stars.var_extra_missing, "no answer yet")

    def test_no_fill_candidates_no_question(self):
        details = "source_id,phot_variable_best_class,iqr_mag_g_fov\n12,ECL,0.05\n"
        with mock.patch.object(core, "_http_get", return_value=details.encode()), \
                mock.patch.object(core, "_http_post") as post:
            got, _why = core._start_gaia_var_details(42.0, 50.9, 0.3, 17.0, 5.0).result(5.0)
        post.assert_not_called()
        self.assertEqual(got.extra_why, "")


if __name__ == "__main__":
    unittest.main()


class TestG3Flags(unittest.TestCase):
    HEAD = ("source_id,ra,dec,pmra,pmdec,ref_epoch,phot_g_mean_mag,bp_rp,phot_variable_flag,phot_variable_score,"
            "unreliable_g_photometry,v_jkc_mag,b_jkc_mag,r_jkc_mag,i_jkc_mag,v_jkc_flag,b_jkc_flag,r_jkc_flag,"
            "i_jkc_flag\n")

    def test_query_asks_flags_i_and_unreliable(self):
        q = core.gaia_adql(42.0, 50.9, 0.3, 17.0, release="DR4")
        for col in ("s.i_jkc_mag", "s.v_jkc_flag", "s.b_jkc_flag", "s.r_jkc_flag", "s.i_jkc_flag",
                    "g.unreliable_g_photometry"):
            self.assertIn(col, q)
        q3 = core.gaia_adql(42.0, 50.9, 0.3, 17.0, release="DR3")
        self.assertIn("s.v_jkc_flag", q3)
        self.assertNotIn("unreliable_g_photometry", q3)   # DR3 has no such column
        self.assertIn("s.g_sdss_flag", core.gaia_adql(42.0, 50.9, 0.3, 17.0, sloan=True, release="DR4"))

    def test_out_of_range_note_and_i(self):
        text = self.HEAD + ("1,42.0,50.9,,,2017.5,12.0,0.9,NON_VARIABLE,0.01,false,12.3,13.1,11.9,11.5,"
                            "true,false,true,true\n")
        st = core.parse_gaia_csv(text, "V", release="DR4")[0]
        self.assertEqual(st["mags"]["I"], 11.5)
        self.assertEqual(st["mag_notes"], {"B": core.GAIA_OUT_OF_RANGE})
        self.assertEqual(st["mag"], 12.3)   # still used
        self.assertNotIn("gaia_unreliable_g", st)

    def test_dr3_flags_are_numbers(self):
        self.assertTrue(core.gaia_flag_false("0"))
        self.assertTrue(core.gaia_flag_false("false"))
        self.assertFalse(core.gaia_flag_false(""))
        self.assertFalse(core.gaia_flag_false("1"))

    def test_v_from_g_drops_gspc_notes(self):
        text = self.HEAD + "1,42.0,50.9,,,2017.5,17.9,0.9,NON_VARIABLE,0.01,false,,,,,,,,\n"
        st = core.parse_gaia_csv(text, "V", release="DR4")[0]
        self.assertNotIn("mag_notes", st)
        self.assertIn("V from G", st["service"])


class TestG3DR3B(unittest.TestCase):
    def _stars(self):
        return core.CatalogRows([
            {"auid": "Gaia DR4 11", "mags": {"V": 10.49, "R": 10.3}, "band": "B", "mag": None, "service": "x"},
            {"auid": "Gaia DR4 12", "mags": {"V": 12.0, "B": 12.6}, "band": "B", "mag": 12.6, "service": "x"},
            {"auid": "Gaia DR4 13", "mags": {"V": 17.9}, "band": "B", "mag": None,
             "service": "ESA Gaia archive (DR4) (V from G, DR3 relation)"},
        ])

    def test_query(self):
        q = core.dr3_b_adql(["11"])
        self.assertIn("gaiadr4.dr3_neighbourhood", q)
        self.assertIn("probable_match = 'true'", q)
        self.assertIn("gaiadr3.synthetic_photometry_gspc", q)

    def test_fills_blue_b_only(self):
        answer = b"source_id,b_jkc_mag,b_jkc_flag\n11,10.768,0\n11,10.9,1\n"
        with mock.patch.object(core, "_http_post", return_value=answer) as post:
            out = core.add_dr3_b(self._stars(), 5.0)
        self.assertIn(b"11", post.call_args[0][1])
        self.assertNotIn(b"12", post.call_args[0][1].split(b"QUERY")[1].split(b"IN")[-1])
        self.assertEqual(out[0]["mags"]["B"], 10.768)   # the first probable match
        self.assertEqual(out[0]["mag"], 10.768)        # a B night
        self.assertEqual(out[0]["mag_notes"]["B"], core.GAIA_OUT_OF_RANGE)   # #144: named Gaia DR3 by mag_from
        self.assertEqual(core.mag_from(out[0], "B", "Gaia DR4"), "Gaia DR3")
        self.assertNotIn("B", out[2]["mags"])          # V from G: not asked
        self.assertEqual(out.b_missing, "")

    def test_failure_kept_not_cached(self):
        out = core.add_dr3_b(self._stars(), 5.0)   # conftest: no POST
        self.assertNotIn("B", out[0]["mags"])
        self.assertIn("no network", out.b_missing)
        self.assertFalse(core._cacheable("Gaia DR4", out, {}))

    def test_nothing_to_ask(self):
        with mock.patch.object(core, "_http_post") as post:
            core.add_dr3_b([self._stars()[1]], 5.0)
        post.assert_not_called()


class TestG14(unittest.TestCase):
    def test_unreliable_g_out(self):
        st = {"gaia_unreliable_g": True, "gaia_var": {"flag": "NON_VARIABLE", "release": "DR4"}}
        tier, words = core.gaia_gate(st)
        self.assertEqual(tier, "out")
        self.assertIn("unreliable", words)
        merged = {"sources": {"Gaia DR4": st}}
        self.assertEqual(core.gaia_gate(merged)[0], "out")
        self.assertEqual(core.gaia_gate({"gaia_var": {"flag": "NON_VARIABLE", "release": "DR4"}})[0], "clean")

    def test_parse_unreliable(self):
        text = TestG3Flags.HEAD + ("1,42.0,50.9,,,2017.5,12.0,0.9,NON_VARIABLE,0.01,true,12.3,13.1,11.9,11.5,"
                                   "true,true,true,true\n")
        self.assertTrue(core.parse_gaia_csv(text, "V", release="DR4")[0]["gaia_unreliable_g"])

    def _star(self, sid, ra, dec, g, cat="Gaia DR4"):
        return {"auid": f"{cat} {sid}", "catalog": cat, "ra": ra, "dec": dec, "bright": g, "mag": g + 0.3,
                "mags": {"V": g + 0.3}, "band": "V", "service": "s"}

    def test_duplicate_not_summed(self):
        d = 0.05 / 3600.0
        stars = [self._star(1, 42.0, 50.9, 13.00), self._star(2, 42.0, 50.9 + d, 13.04)]
        out = core.merge_close_gaia_pairs(stars)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["auid"], "Gaia DR4 1")
        self.assertAlmostEqual(out[0]["mags"]["V"], 13.30)   # not 0.75 mag brighter
        self.assertNotIn("pair", out[0])

    def test_real_close_pair_still_summed(self):
        d = 0.44 / 3600.0
        stars = [self._star(1, 42.0, 50.9, 13.44), self._star(2, 42.0, 50.9 + d, 13.87)]
        out = core.merge_close_gaia_pairs(stars)
        self.assertEqual(len(out), 1)
        self.assertIn("pair", out[0])
        self.assertLess(out[0]["mags"]["V"], 13.44 + 0.3)

    def test_unequal_or_cross_release_not_duplicates(self):
        d = 0.05 / 3600.0
        out = core.merge_close_gaia_pairs([self._star(1, 42.0, 50.9, 13.0), self._star(2, 42.0, 50.9 + d, 13.5)])
        self.assertIn("pair", out[0])   # 0.5 mag apart: a real pair, summed
        out = core.merge_close_gaia_pairs([self._star(1, 42.0, 50.9, 13.0),
                                           self._star(2, 42.0, 50.9 + d, 13.02, cat="Gaia DR3")])
        self.assertIn("pair", out[0])   # other release: left to combine_gaia's twin rule, as before

    def test_cache_version_dr4_only(self):
        self.assertGreaterEqual(core.CATALOG_CACHE_VERSION_BY.get("Gaia DR4"), 2)   # 3 since #144
        self.assertEqual(core.CATALOG_CACHE_VERSION_BY.get("APASS DR9", core.CATALOG_CACHE_VERSION), 1)


class TestG4Constant(unittest.TestCase):
    def _star(self, **kw):
        st = {"auid": "TYC 1-2-3", "catalog": "Tycho-2",
              "sources": {"Gaia DR4": {"auid": "Gaia DR4 77", "gaia_var": {"flag": "NON_VARIABLE", "release": "DR4"}}}}
        st["sources"]["Gaia DR4"]["gaia_var"].update(kw)
        return st

    def test_clean(self):
        c = core.gaia_constant_record(self._star(), asked="2026-12-06")
        self.assertEqual(c["value"], True)
        self.assertEqual(c["tier"], "clean")
        self.assertEqual(c["source"], "Gaia DR4 77")
        self.assertEqual(core.gaia_constant_words(c), "not flagged variable (Gaia DR4, asked 2026-12-06)")

    def test_not_assessed_is_not_constant(self):
        # independent review R1-3: NOT_AVAILABLE / no flag = Gaia gave no verdict
        for flag in ("NOT_AVAILABLE", ""):
            c = core.gaia_constant_record(self._star(flag=flag), asked="2026-12-06")
            self.assertIsNone(c["value"])
            self.assertEqual(core.gaia_constant_words(c), "not assessed (Gaia DR4, asked 2026-12-06)")

    def test_half_known_is_not_frozen(self):
        # independent review R1-3: a flagged star whose details did not come back is asked again next solve
        st = self._star(flag="VARIABLE", details=False)
        self.assertIn("not known tonight", core.gaia_gate(st)[1])
        self.assertIsNone(core.gaia_constant_record(st, asked="2026-12-06"))

    def test_fill(self):
        c = core.gaia_constant_record(self._star(flag="VARIABLE", cls="SOLARLIKE", iqr=0.008, details=True),
                                      asked="2026-12-06")
        self.assertFalse(c["value"])
        self.assertEqual(c["tier"], "fill")
        self.assertIn("solar-like", core.gaia_constant_words(c))

    def test_dr3_or_nothing(self):
        self.assertIsNone(core.gaia_constant_record({"auid": "x", "gaia_var": {"flag": "VARIABLE", "release": "DR3"}}))
        self.assertIsNone(core.gaia_constant_record(None))
        self.assertEqual(core.gaia_constant_words(None), "")

    def test_record_roundtrip(self):
        import star_record
        rec = star_record.new_record("TYC 1-2-3", 42.0, 50.9)
        rec["constant"] = core.gaia_constant_record(self._star(), asked="2026-12-06")
        recs, conv = star_record.from_meta({star_record.META_KEY: star_record.to_meta([rec])})
        self.assertFalse(conv)
        self.assertEqual(recs[0]["constant"]["source"], "Gaia DR4 77")


try:
    import tkinter
    tkinter.Tk().destroy()
    import clearv_app as ca
    HAVE_TK = True
except Exception:
    HAVE_TK = False


@unittest.skipUnless(HAVE_TK, "needs Tk")
class TestG4Learn(unittest.TestCase):
    def test_set_once(self):
        rec = {"band": "V"}
        star = {"auid": "Gaia DR4 5", "catalog": "Gaia DR4", "cat_mags": {"Gaia DR4": {"V": 12.0}},
                "gaia_var": {"flag": "NON_VARIABLE", "release": "DR4"}, "sources": {}}
        ca.App._record_learn(type("F", (), {})(), rec, star)
        self.assertTrue(rec["constant"]["value"])
        star["gaia_var"] = {"flag": "VARIABLE", "release": "DR4", "cls": "ECL", "iqr": 0.05, "details": True}
        ca.App._record_learn(type("F", (), {})(), rec, star)
        self.assertTrue(rec["constant"]["value"], "never changed by a later night")

    def test_dr3_series_stays_none(self):
        rec = {"band": "V"}
        star = {"auid": "Gaia DR3 5", "catalog": "Gaia DR3", "cat_mags": {"Gaia DR3": {"V": 12.0}},
                "gaia_var": {"flag": "VARIABLE", "release": "DR3"}, "sources": {}}
        ca.App._record_learn(type("F", (), {})(), rec, star)
        self.assertIsNone(rec.get("constant"))


import numpy as np  # noqa: E402

import outside_data as od  # noqa: E402


def gaia_get(cls="DSCT|SXPHE", st_freq="", eb_freq="", ipd="0.05", exf="0.1", epoch=True, P=0.1029705, extra_rows=""):
    def get(url, timeout=60, data=None):
        if "tap-server" in url:
            q = data.decode()
            if "CONTAINS" in q:
                return ("source_id,phot_g_mean_mag,phot_variable_flag,phot_variable_best_class,dist\n"
                        f"440531844917447552,13.63,VARIABLE,{cls},2.4e-5\n" + extra_rows).encode()
            return ("source_id,iqr_mag_g_fov,phot_g_corr_ipd,phot_g_corr_exf,p0,p1,p2,p3,p4,p5\n"
                    f"440531844917447552,0.03,{ipd},{exf},{eb_freq},,,,,{st_freq}\n").encode()   # review R3-2 order
        if "data-server" in url:
            if not epoch:
                return b""
            rng = np.random.default_rng(3)
            t = np.sort(rng.uniform(1700, 3660, 90))
            m = 13.6 + 0.02 * np.sin(2 * np.pi * t / P) + rng.normal(0, 0.002, t.size)
            rows = ["source_id,transit_id,g_obs_time,g_flux,g_flux_error,g_mag,rejected_by_photometry"]
            rows += [f"1,{k},{ti:.6f},10000,10,{mi:.5f},{'true' if k < 3 else 'false'}" for k, (ti, mi)
                     in enumerate(zip(t, m))]
            return "\n".join(rows).encode()
        raise AssertionError(url)
    return get


class TestG5Gaia(unittest.TestCase):
    def test_in_surveys(self):
        self.assertEqual(od.SURVEYS[-1], "Gaia")

    def test_class_period_counts(self):
        r = od.gaia(42.05083, 50.88189, 0.0146123, 0.2, 1.0, get=gaia_get(cls="S", st_freq="68.43515"), held=lambda: 0)
        self.assertEqual(r["status"], "ok")
        self.assertAlmostEqual(r["period"], 1 / 68.43515)
        self.assertEqual(r["relation"], "same")
        self.assertTrue(od.counts(r))
        self.assertIn("short timescale period", r["detail"])   # (now the last table asked: review R3-2)
        self.assertIn("TCB", r["note"])

    def test_epoch_search(self):
        r = od.gaia(42.05083, 50.88189, 0.1029705, 0.05, 1.0, get=gaia_get(), held=lambda: 0)
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["n"], 87)   # 3 rejected transits dropped
        self.assertEqual(r["relation"], "same")
        self.assertIn("epoch photometry 87 points", r["detail"])

    def test_instrumental_never_counts(self):
        r = od.gaia(42.05083, 50.88189, 0.0146123, 0.2, 1.0,
                    get=gaia_get(cls="S", st_freq="68.43515", exf="0.918"), held=lambda: 0)
        self.assertFalse(od.counts(r))
        self.assertIn("instrument", r["note"])
        res = od.check(42.05083, 50.88189, 0.0146123, min_period=0.2, max_period=1.0,
                       get=gaia_get(cls="S", st_freq="68.43515", exf="0.918"), surveys=("Gaia",))
        self.assertEqual(res["agree"], [])
        self.assertIn("Gaia ties its variation to the instrument", res["summary"])

    def test_none_and_down_and_held(self):
        def empty(url, timeout=60, data=None):
            return b"source_id,phot_g_mean_mag,phot_variable_flag,phot_variable_best_class,dist\n"
        self.assertEqual(od.gaia(1.0, 2.0, 0.1, 0.05, 1.0, get=empty, held=lambda: 0)["status"], "none")

        def down(url, timeout=60, data=None):
            raise od.ServiceDown("HTTP 503")
        self.assertEqual(od.gaia(1.0, 2.0, 0.1, 0.05, 1.0, get=down, held=lambda: 0)["status"], "down")
        r = od.gaia(1.0, 2.0, 0.1, 0.05, 1.0, get=down, held=lambda: 120)
        self.assertEqual(r["status"], "down")
        self.assertIn("busy", r["detail"])

    def test_overloaded_page_is_down_not_error(self):
        def page(url, timeout=60, data=None):
            return b"<html>Server overloaded: synchronous job rejected</html>"
        self.assertEqual(od.gaia(1.0, 2.0, 0.1, 0.05, 1.0, get=page, held=lambda: 0)["status"], "down")

    def test_more_stars_named(self):
        # independent review R3-5: within 0.5″ of the nearest the brighter is asked; the other is named with G, flag
        # and class
        r = od.gaia(42.05083, 50.88189, 0.1029705, 0.05, 1.0,
                    get=gaia_get(extra_rows="440531844917447424,13.35,POSSIBLE,,5.8e-5\n"), held=lambda: 0)
        self.assertTrue(r["detail"].startswith("Gaia DR4 440531844917447424, G 13.35"), r["detail"])
        self.assertIn("Gaia lists more stars here: Gaia DR4 440531844917447552 (0.09″, G 13.63, variable, class "
                      "DSCT|SXPHE); the brightest of the nearest is the one asked.", r["note"])
        far = od.gaia(42.05083, 50.88189, 0.1029705, 0.05, 1.0,
                      get=gaia_get(extra_rows="440531844917447424,12.35,POSSIBLE,,4.0e-4\n"), held=lambda: 0)
        self.assertTrue(far["detail"].startswith("Gaia DR4 440531844917447552"))   # 1.4″ away: not tied
        self.assertIn("the nearest is the one asked", far["note"])

    def test_epoch_search_wins_over_an_alias_class_period(self):
        # independent review R3-2: class S at an alias of our period, the epochs give ours: ours is confirmed
        r = od.gaia(42.05083, 50.88189, 0.1029705, 0.005, 1.0, get=gaia_get(cls="S", st_freq="68.43515"),
                    held=lambda: 0)
        self.assertEqual(r["relation"], "same")
        self.assertAlmostEqual(r["period"], 0.1029705, places=4)
        self.assertIn("class table gives 0.0146", r["note"])

    def test_unreadable_epochs_keep_the_catalog_answer(self):
        # independent review R3-10
        base = gaia_get(cls="RRAB")

        def get(url, timeout=60, data=None):
            if "data-server" in url:
                return b"<html>Service Unavailable</html>"
            return base(url, timeout, data)
        r = od.gaia(42.05083, 50.88189, 0.1029705, 0.05, 1.0, get=get, held=lambda: 0)
        self.assertNotEqual(r.get("status"), "error")
        self.assertIn("epoch photometry", r["detail"])

    def test_epoch_parse_refuses_wrong_table(self):
        with self.assertRaises(od.BadAnswer):
            od.parse_gaia_epoch_csv("a,b\n1,2\n")

    def test_scan_note_keeps_new_mark(self):
        result = {"vsx": [None], "vsx_sources": ["VSX", "SIMBAD"], "gaia_var": ["Gaia DR4: variable, short-timescale"],
                  "xy": [(1, 1)], "labels": ["S033"]}
        with mock.patch.object(core, "scan_cautions", return_value=[]):
            kind, why = core.scan_candidate_kind(result, 0)
        self.assertEqual(kind, "new")
        self.assertIn("Gaia DR4: variable, short-timescale (Outside data gives its period)", why)

    def test_scan_words(self):
        st = {"gaia_var": {"flag": "VARIABLE", "cls": "S", "release": "DR4"}}
        self.assertEqual(core.gaia_scan_words(st), "Gaia DR4: variable, short-timescale")
        self.assertEqual(core.gaia_scan_words({"gaia_var": {"flag": "NON_VARIABLE", "release": "DR4"}}), "")
        self.assertEqual(core.gaia_scan_words(None), "")


class TestG7Mirror(unittest.TestCase):
    MAIN = ('source_id,ra,dec,pmra,pmdec,ref_epoch,phot_g_mean_mag,bp_rp,phot_variable_flag,phot_variable_score,'
            'phot_variable_best_class,unreliable_g_photometry\n'
            '11,42.0,50.9,1,1,2017.5,12.0,0.8,"NON_VARIABLE",0.01,,0\n'
            '12,42.01,50.9,1,1,2017.5,12.5,0.9,"VARIABLE",0.6,,0\n'
            '13,42.02,50.9,1,1,2017.5,13.0,0.9,"NON_VARIABLE",0.01,,1\n'
            '14,42.03,50.9,1,1,2017.5,13.2,0.9,"VARIABLE",0.9,"ECL",0\n'
            '15,42.04,50.9,1,1,2017.5,13.4,0.9,"POSSIBLE",0.1,,0\n')
    EXTRA = "source_id,non_single_star,phot_g_corr_ipd,phot_g_corr_exf\n12,0,-0.8,0.1\n15,4,0.0,0.0\n"

    def _post(self, url, data, timeout=None):
        self.assertEqual(url, core.GAIA_MIRROR_TAP)
        q = data.decode()
        if "CONTAINS" in q:
            self.assertNotIn("ORDER+BY+g.", q)   # ARI's ADQL wants an unqualified ORDER BY
            return self.MAIN.encode()
        self.assertIn("all_source_flags", q)
        self.assertNotIn("vari_summary", q)   # ARI's does not answer by source_id
        return self.EXTRA.encode()

    def test_mirror_answer(self):
        with mock.patch.object(core, "_http_post", side_effect=self._post):
            stars = core.gaia_dr4_mirror(42.0, 50.9, 0.2, "V", 17.0, 3000, 15.0)
        self.assertEqual(stars.mirror, core.GAIA_MIRROR_NAME)
        self.assertEqual(len(stars), 5)
        self.assertIn("ARI Heidelberg mirror", stars[0]["service"])
        self.assertIn("V from G", stars[0]["service"])
        self.assertEqual(core.gaia_gate(stars[0])[0], "clean")
        tier, words = core.gaia_gate(stars[1])
        self.assertEqual(tier, "fill")   # unclassified, spread not known: fills in only
        self.assertIn("not known tonight", words)
        self.assertEqual(core.gaia_gate(stars[2])[0], "out")    # unreliable G (1)
        self.assertEqual(core.gaia_gate(stars[3])[0], "out")    # a named class
        self.assertEqual(core.gaia_gate(stars[4])[0], "out")    # eclipsing bit
        self.assertIn("ARI", stars.var_missing)
        self.assertFalse(core._cacheable("Gaia DR4", stars, {}))   # never cached

    def test_esa_busy_asks_mirror(self):
        def busy(*a, **k):
            raise core.GaiaArchiveBusy("the Gaia ESA archive is busy (too many requests)")
        with mock.patch.object(core, "_gaia_esa_main", side_effect=busy), \
                mock.patch.object(core, "_http_post", side_effect=self._post):
            status = {}
            stars = core.fetch_gaia(42.0, 50.9, 0.2, glimit=15.0, max_rows=3000, status=status, release="DR4")
        self.assertEqual(status.get("release"), "DR4")
        self.assertEqual(status.get("mirror"), core.GAIA_MIRROR_NAME)
        self.assertEqual(stars[0]["catalog"], "Gaia DR4")

    def test_both_down_keeps_archive_error(self):
        def busy(*a, **k):
            raise core.GaiaArchiveBusy("busy")
        with mock.patch.object(core, "_gaia_esa_main", side_effect=busy):
            with self.assertRaises(core.GaiaArchiveBusy):
                core._gaia_esa(42.0, 50.9, 0.2, "V", 15.0, 3000, 5.0, "DR4")

    def test_refused_and_dr3_never_mirror(self):
        def refused(*a, **k):
            raise core.GaiaQueryRefused("refused")
        with mock.patch.object(core, "_gaia_esa_main", side_effect=refused), \
                mock.patch.object(core, "gaia_dr4_mirror") as mir:
            with self.assertRaises(core.GaiaQueryRefused):
                core._gaia_esa(42.0, 50.9, 0.2, "V", 15.0, 3000, 5.0, "DR4")
        mir.assert_not_called()

        def down(*a, **k):
            raise RuntimeError("down")
        with mock.patch.object(core, "_gaia_esa_main", side_effect=down), \
                mock.patch.object(core, "gaia_dr4_mirror") as mir:
            with self.assertRaises(RuntimeError):
                core._gaia_esa(42.0, 50.9, 0.2, "V", 15.0, 3000, 5.0, "DR3")
        mir.assert_not_called()


class TestG8G9(unittest.TestCase):
    def test_offsets_named_not_applied(self):
        self.assertEqual(core.GAIA_DR4_V35_OFFSETS, {"G": 0.0036, "BP": 0.0060, "RP": 0.0})
        self.assertAlmostEqual(core.v_from_gaia_g(12.0, 0.8), 12.0 + 0.02704 - 0.01424 * 0.8 + 0.2156 * 0.64
                               - 0.01426 * 0.512)

    def setUp(self):
        core._GAIA_TRANSITS.clear()

    def tearDown(self):
        core._GAIA_TRANSITS.clear()

    def test_transit_candidate_out_even_if_constant(self):
        st = {"gaia_var": {"flag": "NON_VARIABLE", "release": "DR4", "transit": {"period": 3.2, "depth": 8.4}}}
        tier, words = core.gaia_gate(st)
        self.assertEqual(tier, "out")
        self.assertIn("transit candidate (P 3.2 d, depth 8 mmag)", words)

    def test_table_attached_from_memory(self):
        core._GAIA_TRANSITS["t"] = {"77": (3.2, 8.4)}
        stars = core.CatalogRows([{"auid": "Gaia DR4 77", "gaia_var": {"flag": "NON_VARIABLE", "release": "DR4"}},
                                  {"auid": "Gaia DR4 78", "gaia_var": {"flag": "NON_VARIABLE", "release": "DR4"}}])
        details = core.GaiaVarDetails()
        details.extra_why = ""
        out = core.add_gaia_var_details(stars, (details, ""))
        self.assertEqual(out[0]["gaia_var"]["transit"], {"period": 3.2, "depth": 8.4})
        self.assertNotIn("transit", out[1]["gaia_var"])

    def test_table_file_and_fetch(self):
        import tempfile
        rows = "source_id,transit_period,transit_depth\n" + "".join(f"{k},{1 + k / 1000:.4f},5.0\n" for k in range(120))
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(core, "GAIA_TRANSITS_FILE", os.path.join(d, "t.json")):
            self.assertIsNone(core.gaia_transit_table(fetch=False))
            self.assertIsNone(core.gaia_transit_table(fetch=True))   # conftest: no POST: not remembered as empty
            core._GAIA_TRANSITS.pop("failed", None)   # (review R1-5: a failed fetch waits an hour; not in this test)
            with mock.patch.object(core, "_http_post", return_value=rows.encode()):
                t = core.gaia_transit_table(fetch=True)
            self.assertEqual(len(t), 120)
            core._GAIA_TRANSITS.clear()
            self.assertEqual(len(core.gaia_transit_table(fetch=False)), 120)   # from the file
            core._GAIA_TRANSITS.clear()
            with mock.patch.object(core, "_http_post", return_value=rows[:200].encode()):
                os.remove(os.path.join(d, "t.json"))
                self.assertIsNone(core.gaia_transit_table(fetch=True))   # cut short: never the whole table


class TestG9Lookup(unittest.TestCase):
    def tearDown(self):
        core._GAIA_TRANSITS.clear()

    def test_cached_star_looked_up_in_gate(self):
        core._GAIA_TRANSITS["t"] = {"77": (3.2, 8.4)}
        st = {"auid": "TYC 1", "catalog": "Tycho-2",
              "sources": {"Gaia DR4": {"auid": "Gaia DR4 77", "gaia_var": {"flag": "NON_VARIABLE", "release": "DR4"}}}}
        self.assertEqual(core.gaia_gate(st)[0], "out")
        core._GAIA_TRANSITS["t"] = {}
        self.assertEqual(core.gaia_gate(st)[0], "clean")


class TestG14HighPM(unittest.TestCase):
    """G-14 pitfall 3: a fast star (1"/yr) listed by DR4 at J2017.5 and by the deep DR3 half at J2016.0 is one star once
    both are moved to tonight (combine_gaia), never a twin pair 1.5" apart."""

    def test_fast_star_is_one(self):
        head = ("source_id,ra,dec,pmra,pmdec,ref_epoch,phot_g_mean_mag,bp_rp,phot_variable_flag,phot_variable_score\n")
        dec = 50.9
        ra17 = 42.0
        pm = 1000.0   # mas/yr in RA*cos(dec)
        ra16 = ra17 - pm * 1.5 / (3_600_000.0 * math.cos(math.radians(dec)))
        dr4 = core.parse_gaia_csv(head + f"1,{ra17},{dec},{pm},0,2017.5,12.0,0.8,NON_VARIABLE,0.01\n", "V",
                                  release="DR4")
        dr3 = core.parse_gaia_vizier_rows([{"Source": "2", "RA_ICRS": str(ra16), "DE_ICRS": str(dec), "pmRA": str(pm),
                                            "pmDE": "0", "Gmag": "12.01", "BP-RP": "0.8"}], "V", 17.0, 3000)
        self.assertLess(core.sky_separation_arcsec(dr4[0]["ra"], dr4[0]["dec"], dr3[0]["ra"], dr3[0]["dec"]), 0.01)
        out = core.combine_gaia(dr4, dr3, 3000)
        self.assertEqual([s["auid"] for s in out], ["Gaia DR4 1"])


import math  # noqa: E402
