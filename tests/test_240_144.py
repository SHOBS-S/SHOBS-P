"""2.4.0 #144 (15 Dec 2026): Gaia DR3 GSPC Johnson magnitudes for DR4 stars brighter than DR4's GSPC limit.

The DR4 GSPC gives JKC V, R, I only for G 10.0-18.8 (Bellazzini et al. 2026, arXiv 2612.05304, Table 1); the paper
sends users to DR3's standardized photometry for the bright regime. The DR3 side question (add_dr3_b) asks DR3 GSPC
V, R, I, B for DR4 stars brighter than G 10 whose V would come from G; they take the Gaia-synthetic place in the #135
order (before APASS DR9) and are named Gaia DR3. Fable R1: stars in DR4's range that DR4's cuts left out are NOT asked
(S1); answers are kept by DR4 source id so a failed side question does not flip V between solves (S2); the source is
named Gaia DR3 (M1); the nearest probable match is used and a G mismatch over 0.1 mag is refused (M2)."""
import os
import sys
import unittest
import urllib.parse
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import photometry_core as core    # noqa: E402

HEAD = ("source_id,ra,dec,pmra,pmdec,ref_epoch,phot_g_mean_mag,bp_rp,phot_variable_flag,phot_variable_score,"
        "v_jkc_mag,b_jkc_mag,r_jkc_mag,i_jkc_mag,v_jkc_flag,b_jkc_flag,r_jkc_flag,i_jkc_flag\n")
# 21: bright (G 9.0), V from G; 22: GSPC V, blue (no B); 23: faint V from G (G 18.2); 24: full GSPC;
# 25: G 12.7, V from G (left out by DR4's cuts: not asked); 26: G 18.0 blue (beyond DR3's GSPC: B not asked)
DR4 = HEAD + ("21,348.30,57.16,0,0,2017.5,9.0,1.0,NON_VARIABLE,0.01,,,,,,,,\n"
              "22,348.31,57.17,0,0,2017.5,11.0,0.3,NON_VARIABLE,0.01,11.1,,11.0,10.9,true,,true,true\n"
              "23,348.32,57.18,0,0,2017.5,18.2,1.0,NON_VARIABLE,0.01,,,,,,,,\n"
              "24,348.33,57.19,0,0,2017.5,12.0,0.9,NON_VARIABLE,0.01,12.3,12.9,12.0,11.6,true,true,true,true\n"
              "25,348.34,57.20,0,0,2017.5,12.7,1.0,VARIABLE,0.5,,,,,,,,\n"
              "26,348.35,57.21,0,0,2017.5,18.0,0.3,NON_VARIABLE,0.01,18.1,,18.0,17.9,true,,true,true\n")
COLS = (b"source_id,angular_distance,magnitude_difference,v_jkc_mag,v_jkc_flag,b_jkc_mag,b_jkc_flag,r_jkc_mag,"
        b"r_jkc_flag,i_jkc_mag,i_jkc_flag\n")
DR3_ANSWER = COLS + (b"21,0.005,0.01,9.31,0,10.05,0,8.95,0,8.60,1\n"
                     b"21,0.900,0.02,9.50,1,10.2,1,9.1,1,8.8,1\n"
                     b"22,0.004,0.00,11.12,1,11.40,1,11.01,1,10.92,1\n")


def _stars(band="V"):
    return core.parse_gaia_csv(DR4, band, release="DR4")


def _asked_ids(post):
    q = urllib.parse.parse_qs(post.call_args[0][1].decode())["QUERY"][0]
    return q.split("IN (")[1].split(")")[0]


def _filled(band="V", answer=DR3_ANSWER):
    with mock.patch.object(core, "_http_post", return_value=answer):
        return core.add_dr3_b(_stars(band), 5.0)


class TestAsk(unittest.TestCase):
    def test_who_is_asked(self):
        self.assertEqual([core._dr3_gspc_wanted(s) for s in _stars()], ["all", "B", "", "", "", ""])

    def test_no_g_known(self):
        self.assertEqual(core._dr3_gspc_wanted({"mags": {"V": 9.0}, "mag_kind": {"V": core.GAIA_FROM_G}}), "")
        self.assertEqual(core._dr3_gspc_wanted({"mags": {"V": 11.0}}), "B")   # as before #144

    def test_query(self):
        q = core.dr3_b_adql(["21", "22"])
        for col in ("v_jkc_mag", "v_jkc_flag", "b_jkc_mag", "r_jkc_mag", "i_jkc_mag", "i_jkc_flag",
                    "n.angular_distance", "n.magnitude_difference"):
            self.assertIn(col, q)
        self.assertIn("gaiadr4.dr3_neighbourhood", q)
        self.assertIn("probable_match = 'true'", q)
        self.assertIn("IN (21,22)", q)
        self.assertTrue(q.endswith("ORDER BY n.source_id, n.angular_distance"))

    def test_asked_ids(self):
        with mock.patch.object(core, "_http_post", return_value=DR3_ANSWER) as post:
            core.add_dr3_b(_stars(), 5.0)
        self.assertEqual(_asked_ids(post), "21,22")

    def test_unreliable_g_is_asked_and_stays_after_apass(self):
        # Fable R1 m2
        st = _stars()
        st[0]["gaia_unreliable_g"] = True
        with mock.patch.object(core, "_http_post", return_value=DR3_ANSWER):
            core.add_dr3_b(st, 5.0)
        self.assertEqual(st[0]["mags"]["V"], 9.31)
        self.assertEqual(core.gaia_slot_kind(st[0], "V"), core.GAIA_FROM_G)   # after APASS, as chapter 8 says


class TestFill(unittest.TestCase):
    def test_bright_star_gets_dr3_gspc(self):
        st = _filled()[0]
        self.assertEqual(st["mags"], {"V": 9.31, "B": 10.05, "R": 8.95, "I": 8.60})   # the nearest match
        self.assertEqual(st["mag"], 9.31)
        self.assertEqual(st["mag_kind"]["V"], core.GAIA_SYNTH_OUT)
        self.assertEqual(st["mag_kind"]["I"], core.GAIA_SYNTH)
        self.assertEqual(st["mag_notes"]["V"], core.GAIA_OUT_OF_RANGE)
        self.assertNotIn("I", st.get("mag_notes", {}))
        self.assertEqual(sorted(st["mag_dr3"]), ["B", "I", "R", "V"])
        self.assertEqual(st["service"], "ESA Gaia archive (DR4) (Johnson from Gaia DR3 GSPC)")
        self.assertEqual(core.gaia_slot_kind(st, "V"), core.GAIA_SYNTH)
        self.assertEqual(core.mag_from(st, "V", "Gaia DR4"), "Gaia DR3")

    def test_blue_star_gets_b_only(self):
        st = _filled()[1]
        self.assertEqual(st["mags"]["V"], 11.1)            # DR4's own V kept
        self.assertEqual(st["mags"]["B"], 11.40)
        self.assertNotIn("B", st.get("mag_notes", {}))   # Fable R2 m2: named by mag_from, no second note
        self.assertEqual(core.mag_from(st, "B", "Gaia DR4"), "Gaia DR3")
        self.assertEqual(st["mag_dr3"], ["B"])
        self.assertEqual(core.mag_from(st, "V", "Gaia DR4"), "Gaia DR4")

    def test_others_unchanged(self):
        out = _filled()
        self.assertEqual(out[2]["mag_kind"]["V"], core.GAIA_FROM_G)
        self.assertEqual(out[3]["mags"]["B"], 12.9)
        self.assertEqual(out[4]["mag_kind"]["V"], core.GAIA_FROM_G)   # Fable R1 S1: a cut star is not filled
        self.assertNotIn("B", out[5]["mags"])

    def test_b_night_mag(self):
        st = _filled("B")[0]
        self.assertEqual(st["mag"], 10.05)
        self.assertEqual(st["label"], "10.1")

    def test_no_dr3_v_keeps_v_from_g(self):
        st = _filled(answer=COLS + b"21,0.005,0.01,,0,10.0,0,,,,\n")[0]
        self.assertEqual(st["mag_kind"]["V"], core.GAIA_FROM_G)
        self.assertNotIn("B", st["mags"])

    def test_dr3_v_without_b(self):
        st = _filled(answer=COLS + b"21,0.005,0.01,9.31,1,,,8.95,1,8.60,1\n")[0]
        self.assertEqual(st["mags"], {"V": 9.31, "R": 8.95, "I": 8.60})

    def test_a_mismatched_dr3_star_is_not_used(self):
        # Fable R1 M2: |magnitude_difference| over 0.1: not the same star
        st = _filled(answer=COLS + b"21,0.050,0.28,9.31,1,10.05,1,8.95,1,8.60,1\n")[0]
        self.assertEqual(st["mag_kind"]["V"], core.GAIA_FROM_G)

    def test_failure_kept_not_cached(self):
        out = core.add_dr3_b(_stars(), 5.0)   # conftest: no POST
        self.assertEqual(out[0]["mag_kind"]["V"], core.GAIA_FROM_G)
        self.assertIn("no network", out.b_missing)
        self.assertFalse(core._cacheable("Gaia DR4", out, {}))


class TestKept(unittest.TestCase):
    """Fable R1 S2: DR3's answer is kept by DR4 source id: a later failed side question changes nothing."""

    def test_kept_answer_used_when_the_archive_fails(self):
        with mock.patch.object(core, "catalog_cache_active", return_value=True):
            _filled()
            out = core.add_dr3_b(_stars(), 5.0)   # conftest: no POST: a failure, but nothing needs asking
            self.assertEqual(out[0]["mags"]["V"], 9.31)
            self.assertEqual(out[1]["mags"]["B"], 11.40)
            self.assertEqual(getattr(out, "b_missing", ""), "")
            path = core._dr3_gspc_store_path()
            self.assertTrue(os.path.exists(path))
            core._DR3_GSPC_MEMO.clear()   # a new run of SHOBS-P: read back from the file
            out = core.add_dr3_b(_stars(), 5.0)
            self.assertEqual(out[0]["mags"]["V"], 9.31)

    def test_none_answers_are_kept_too(self):
        with mock.patch.object(core, "catalog_cache_active", return_value=True):
            with mock.patch.object(core, "_http_post", return_value=COLS) as post:
                core.add_dr3_b(_stars(), 5.0)
                core.add_dr3_b(_stars(), 5.0)
            self.assertEqual(post.call_count, 1)

    def test_only_new_stars_are_asked(self):
        with mock.patch.object(core, "catalog_cache_active", return_value=True):
            _filled()
            more = _stars()
            more[1]["auid"] = "Gaia DR4 99"
            with mock.patch.object(core, "_http_post", return_value=COLS) as post:
                core.add_dr3_b(more, 5.0)
            self.assertEqual(_asked_ids(post), "99")


class TestStoreThreads(unittest.TestCase):
    """Fable R2 M1: two archive threads saving at once lose nothing and raise nothing."""

    def test_four_threads(self):
        import threading
        errors = []
        before = list(core.CATALOG_CACHE_ERRORS)
        with mock.patch.object(core, "catalog_cache_active", return_value=True):
            def work(t):
                try:
                    for i in range(150):
                        core._dr3_gspc_save({f"{t}{i:04d}": {"v_jkc_mag": "9.0"}})
                except Exception as exc:   # noqa: BLE001
                    errors.append(exc)
            threads = [threading.Thread(target=work, args=(t,)) for t in range(1, 5)]
            for th in threads:
                th.start()
            for th in threads:
                th.join(60)
            self.assertEqual(errors, [])
            self.assertEqual(core.CATALOG_CACHE_ERRORS, before)
            core._DR3_GSPC_MEMO.clear()
            kept = core._dr3_gspc_load()
        self.assertEqual(len([k for k in kept if k != "__loaded__"]), 600)

    def test_forget(self):
        core._dr3_gspc_save({"1": {}})
        core.dr3_gspc_forget()
        self.assertEqual(core._DR3_GSPC_MEMO, {})


class TestMergeAndNames(unittest.TestCase):
    def _merged(self, gaia):
        for s in gaia:
            s["catalog"] = "Gaia DR4"
        apass = [{"auid": "APASS 1", "ra": gaia[0]["ra"], "dec": gaia[0]["dec"], "mag": 9.40,
                  "mags": {"V": 9.40, "B": 10.2}, "band": "V", "catalog": "APASS DR9", "service": "APASS DR9"}]
        merged = core.merge_catalogs({"Gaia DR4": gaia, "APASS DR9": apass}, "V")
        return min(merged, key=lambda s: abs(s["ra"] - gaia[0]["ra"]) + abs(s["dec"] - gaia[0]["dec"]))

    def test_dr3_gspc_beats_apass_and_is_named_dr3(self):
        star = self._merged(_filled())
        self.assertEqual(star["mags"]["V"], 9.31)
        self.assertEqual(star["mag_source"]["V"], "Gaia DR4")   # the record it sits in (lookups)
        self.assertEqual(star["mag_from"]["V"], "Gaia DR3")      # what the user is told
        self.assertEqual(core.catalog_color(star, "bv"), (core.catalog_color(star, "bv")[0], "Gaia DR3"))
        self.assertAlmostEqual(core.catalog_color(star, "bv")[0], 0.74, places=3)
        self.assertEqual(core.star_colors(star)["bv"][1], "Gaia DR3")

    def test_before_the_fill_apass_won(self):
        star = self._merged(_stars())
        self.assertEqual(star["mag_source"]["V"], "APASS DR9")
        self.assertEqual(star["mag_from"]["V"], "APASS DR9")

    def test_pair_keeps_only_its_dr3_bands(self):
        a = {"auid": "Gaia DR4 1", "ra": 10.0, "dec": 20.0, "bright": 9.0, "mags": {"V": 9.3, "B": 10.0},
             "mag_dr3": ["V", "B"], "catalog": "Gaia DR4", "band": "V", "mag": 9.3}
        b = {"auid": "Gaia DR4 2", "ra": 10.0, "dec": 20.0 + 0.2 / 3600, "bright": 12.0, "mags": {"V": 12.3},
             "catalog": "Gaia DR4", "band": "V", "mag": 12.3}
        merged = core.merge_close_gaia_pairs([a, b])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].get("mag_dr3"), ["V"])

    def test_cached_dr4_answers_are_asked_again(self):
        self.assertEqual(core.CATALOG_CACHE_VERSION_BY["Gaia DR4"], 3)


if __name__ == "__main__":
    unittest.main()


class TestPanelWords(unittest.TestCase):
    """Fable R1 M1: the Stars panel and the series name a DR3 value Gaia DR3."""

    def test_band_source_text(self):
        import types
        import clearv_app
        star = {"mags": {"V": 9.31}, "mag_source": {"V": "Gaia DR4"}, "mag_from": {"V": "Gaia DR3"},
                "mag_notes": {"V": core.GAIA_OUT_OF_RANGE}, "band": "V", "catalog": "Gaia DR4"}
        fake = types.SimpleNamespace(_band=lambda: "V", _chart_star_named=lambda n: star, comp1_xy=None)
        text = clearv_app.App._band_source_text(fake, "comp1", "X")
        self.assertEqual(text, "Gaia DR3, " + core.GAIA_OUT_OF_RANGE)

    def test_band_source_counts(self):
        import types
        import clearv_app
        star = {"mags": {"V": 9.31}, "mag_source": {"V": "Gaia DR4"}, "mag_from": {"V": "Gaia DR3"}}
        fake = types.SimpleNamespace(chart_placed=[(0, 0, star)])
        self.assertEqual(clearv_app.App._band_source_counts(fake, "V"), {"Gaia DR3": 1})
