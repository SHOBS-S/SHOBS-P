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
        self.assertEqual(out[0]["mag_notes"]["B"], "B from Gaia DR3, " + core.GAIA_OUT_OF_RANGE)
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
        self.assertEqual(core.CATALOG_CACHE_VERSION_BY.get("Gaia DR4"), 2)
        self.assertEqual(core.CATALOG_CACHE_VERSION_BY.get("APASS DR9", core.CATALOG_CACHE_VERSION), 1)
