"""2.4.0 #144 (15 Dec 2026): Gaia DR3 GSPC Johnson magnitudes for DR4 stars that have no DR4 GSPC V.

The DR4 GSPC gives JKC V, R, I only for G 10.0-18.8 and leaves out stars its quality cuts drop (Bellazzini et al.
2026, arXiv 2612.05304, Table 1); the paper sends users to DR3's standardized photometry for them. Live 15 Dec, HD
219134 field: 18 stars brighter than G 11 got V from G; DR3 GSPC had V for them. The DR3 side question (add_dr3_b) now
also asks DR3 GSPC V, R, I, B for the DR4 stars whose V would come from G (within DR3's G <= 17.65), and they take the
Gaia DR3 GSPC place in the #135 order (before APASS DR9)."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import photometry_core as core    # noqa: E402

HEAD = ("source_id,ra,dec,pmra,pmdec,ref_epoch,phot_g_mean_mag,bp_rp,phot_variable_flag,phot_variable_score,"
        "v_jkc_mag,b_jkc_mag,r_jkc_mag,i_jkc_mag,v_jkc_flag,b_jkc_flag,r_jkc_flag,i_jkc_flag\n")
# 21: bright (G 9.0), no DR4 GSPC -> V from G; 22: GSPC V, blue (no B); 23: faint V from G (G 18.2); 24: full GSPC
DR4 = HEAD + ("21,348.30,57.16,0,0,2017.5,9.0,1.0,NON_VARIABLE,0.01,,,,,,,,\n"
              "22,348.31,57.17,0,0,2017.5,11.0,0.3,NON_VARIABLE,0.01,11.1,,11.0,10.9,true,,true,true\n"
              "23,348.32,57.18,0,0,2017.5,18.2,1.0,NON_VARIABLE,0.01,,,,,,,,\n"
              "24,348.33,57.19,0,0,2017.5,12.0,0.9,NON_VARIABLE,0.01,12.3,12.9,12.0,11.6,true,true,true,true\n")
DR3_ANSWER = (b"source_id,v_jkc_mag,v_jkc_flag,b_jkc_mag,b_jkc_flag,r_jkc_mag,r_jkc_flag,i_jkc_mag,i_jkc_flag\n"
              b"21,9.31,0,10.05,0,8.95,0,8.60,1\n"
              b"21,9.50,1,10.2,1,9.1,1,8.8,1\n"
              b"22,11.12,1,11.40,1,11.01,1,10.92,1\n")


def _stars(band="V"):
    return core.parse_gaia_csv(DR4, band, release="DR4")


def _query(post):
    return post.call_args[0][1].decode().split("IN%20%28")[-1] if b"IN%20%28" in post.call_args[0][1] else \
        post.call_args[0][1].decode()


class TestAsk(unittest.TestCase):
    def test_who_is_asked(self):
        st = _stars()
        self.assertEqual([core._dr3_gspc_wanted(s) for s in st], ["all", "B", "", ""])

    def test_no_g_known_not_asked(self):
        self.assertEqual(core._dr3_gspc_wanted({"mags": {"V": 9.0}, "mag_kind": {"V": core.GAIA_FROM_G}}), "")

    def test_query_has_every_band_and_flag(self):
        q = core.dr3_b_adql(["21", "22"])
        for col in ("v_jkc_mag", "v_jkc_flag", "b_jkc_mag", "r_jkc_mag", "i_jkc_mag", "i_jkc_flag"):
            self.assertIn(col, q)
        self.assertIn("gaiadr4.dr3_neighbourhood", q)
        self.assertIn("probable_match = 'true'", q)
        self.assertIn("IN (21,22)", q)

    def test_asked_ids(self):
        with mock.patch.object(core, "_http_post", return_value=DR3_ANSWER) as post:
            core.add_dr3_b(_stars(), 5.0)
        import urllib.parse
        q = urllib.parse.parse_qs(post.call_args[0][1].decode())["QUERY"][0]
        self.assertIn("IN (21,22)", q)   # not 23 (fainter than DR3's GSPC), not 24 (has all)


class TestFill(unittest.TestCase):
    def _filled(self, band="V"):
        with mock.patch.object(core, "_http_post", return_value=DR3_ANSWER):
            return core.add_dr3_b(_stars(band), 5.0)

    def test_bright_star_gets_dr3_gspc(self):
        st = self._filled()[0]
        self.assertEqual(st["mags"], {"V": 9.31, "B": 10.05, "R": 8.95, "I": 8.60})   # the first probable match
        self.assertEqual(st["mag"], 9.31)
        self.assertEqual(st["mag_kind"]["V"], core.GAIA_SYNTH_OUT)
        self.assertEqual(st["mag_kind"]["I"], core.GAIA_SYNTH)
        self.assertEqual(st["mag_notes"]["V"], "from Gaia DR3, " + core.GAIA_OUT_OF_RANGE)
        self.assertEqual(st["mag_notes"]["I"], "from Gaia DR3")
        self.assertNotIn("V from G", st["service"])
        self.assertIn("Johnson from Gaia DR3 GSPC", st["service"])
        self.assertEqual(core.gaia_slot_kind(st, "V"), core.GAIA_SYNTH)

    def test_blue_star_gets_b_only(self):
        st = self._filled()[1]
        self.assertEqual(st["mags"]["V"], 11.1)            # DR4's own V kept
        self.assertEqual(st["mags"]["B"], 11.40)
        self.assertEqual(st["mag_notes"]["B"], "B from Gaia DR3")
        self.assertNotIn("V", st.get("mag_notes", {}))

    def test_faint_and_full_unchanged(self):
        out = self._filled()
        self.assertEqual(out[2]["mag_kind"]["V"], core.GAIA_FROM_G)
        self.assertEqual(out[3]["mags"]["B"], 12.9)

    def test_b_night_mag(self):
        st = self._filled("B")[0]
        self.assertEqual(st["mag"], 10.05)
        self.assertEqual(st["label"], "10.1")

    def test_no_dr3_v_keeps_v_from_g(self):
        answer = (b"source_id,v_jkc_mag,v_jkc_flag,b_jkc_mag,b_jkc_flag,r_jkc_mag,r_jkc_flag,i_jkc_mag,i_jkc_flag\n"
                  b"21,,0,10.0,0,,,,\n")
        with mock.patch.object(core, "_http_post", return_value=answer):
            st = core.add_dr3_b(_stars(), 5.0)[0]
        self.assertEqual(st["mag_kind"]["V"], core.GAIA_FROM_G)
        self.assertNotIn("B", st["mags"])

    def test_failure_kept_not_cached(self):
        out = core.add_dr3_b(_stars(), 5.0)   # conftest: no POST
        self.assertEqual(out[0]["mag_kind"]["V"], core.GAIA_FROM_G)
        self.assertIn("no network", out.b_missing)
        self.assertFalse(core._cacheable("Gaia DR4", out, {}))


class TestOrder(unittest.TestCase):
    def test_dr3_gspc_beats_apass_for_a_bright_star(self):
        with mock.patch.object(core, "_http_post", return_value=DR3_ANSWER):
            gaia = core.add_dr3_b(_stars(), 5.0)
        for s in gaia:
            s["catalog"] = "Gaia DR4"
        apass = [{"auid": "APASS 1", "ra": gaia[0]["ra"], "dec": gaia[0]["dec"], "mag": 9.40, "mags": {"V": 9.40},
                  "band": "V", "catalog": "APASS DR9", "service": "APASS DR9"}]
        merged = core.merge_catalogs({"Gaia DR4": gaia, "APASS DR9": apass}, "V")
        star = min(merged, key=lambda s: abs(s["ra"] - gaia[0]["ra"]) + abs(s["dec"] - gaia[0]["dec"]))
        self.assertEqual(star["mags"]["V"], 9.31)
        self.assertEqual(star["mag_source"]["V"], "Gaia DR4")

    def test_before_the_fill_apass_won(self):
        gaia = _stars()
        for s in gaia:
            s["catalog"] = "Gaia DR4"
        apass = [{"auid": "APASS 1", "ra": gaia[0]["ra"], "dec": gaia[0]["dec"], "mag": 9.40, "mags": {"V": 9.40},
                  "band": "V", "catalog": "APASS DR9", "service": "APASS DR9"}]
        merged = core.merge_catalogs({"Gaia DR4": gaia, "APASS DR9": apass}, "V")
        star = min(merged, key=lambda s: abs(s["ra"] - gaia[0]["ra"]) + abs(s["dec"] - gaia[0]["dec"]))
        self.assertEqual(star["mag_source"]["V"], "APASS DR9")

    def test_cached_dr4_answers_are_asked_again(self):
        self.assertEqual(core.CATALOG_CACHE_VERSION_BY["Gaia DR4"], 3)


if __name__ == "__main__":
    unittest.main()
