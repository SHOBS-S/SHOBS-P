"""2.4.0 step 9b (#69, 2 Dec 2026): Gaia DR4 plumbing.

DR4 for new work, DR3 kept for a series made with it; the query per release (schema, ref_epoch, variability columns);
DR4 stars named and labelled "Gaia DR4"; proper motion from each row's own ref_epoch (DR4 2017.5); the deep part still
VizieR's DR3, combined by POSITION (DR4 identifiers are not DR3's); DR3 when DR4 does not answer, said; the release
in series files, night records and settings files; cache keys per release."""
import os
import sys
import types
import unittest

import numpy as np
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import photometry_core as core    # noqa: E402
import star_record                # noqa: E402
import clearv_app                 # noqa: E402

App = clearv_app.App
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# the first real DR4 answer (John, 2 Dec 2026, S033 field), as the archive's CSV would give it (ra/dec/pm added)
DR4_CSV = ("source_id,ra,dec,pmra,pmdec,ref_epoch,phot_g_mean_mag,bp_rp,phot_variable_flag,phot_variable_score,"
           "v_jkc_mag,b_jkc_mag,r_jkc_mag\n"
           "440531741836581248,42.0501,50.8812,10.0,-5.0,2017.5,16.82201,1.163761,NON_VARIABLE,6.181131E-5,"
           "17.086153,17.92708,\n"
           "440578745958665344,42.0530,50.8830,0,0,2017.5,19.540537,1.199468,NON_VARIABLE,2.502616E-5,,,\n")


def _src(name="clearv_app.py"):
    with open(os.path.join(HERE, name), encoding="utf-8") as fh:
        return fh.read()


class TestReleases(unittest.TestCase):
    def tearDown(self):
        core.set_gaia_release("DR4")

    def test_dr4_is_the_default_and_dr3_can_be_set(self):
        self.assertEqual(core.GAIA_RELEASE, "DR4")
        self.assertIn("Gaia DR4", core.CATALOGS)
        core.set_gaia_release("DR3")
        self.assertIn("Gaia DR3", core.CATALOGS)
        self.assertNotIn("Gaia DR4", core.CATALOGS)
        core.set_gaia_release("nonsense")
        self.assertEqual(core.GAIA_RELEASE, "DR4")

    def test_names(self):
        self.assertTrue(core.is_gaia("Gaia DR4") and core.is_gaia("Gaia DR3"))
        self.assertFalse(core.is_gaia("APASS DR9"))
        self.assertEqual(core.gaia_release_of("Gaia DR4"), "DR4")
        self.assertEqual(star_record.name_kind("Gaia DR4 440531741836581248"), "gaia")

    def test_query_per_release(self):
        q4 = core.gaia_adql(42.05, 50.88, 0.2, release="DR4")
        self.assertIn("FROM gaiadr4.gaia_source", q4)
        self.assertIn("gaiadr4.synthetic_photometry_gspc", q4)
        self.assertIn("g.ref_epoch", q4)
        self.assertIn("g.phot_variable_score", q4)
        q3 = core.gaia_adql(42.05, 50.88, 0.2, release="DR3")
        self.assertIn("FROM gaiadr3.gaia_source", q3)
        self.assertNotIn("phot_variable_score", q3)   # not a DR3 gaia_source column


class TestParse(unittest.TestCase):
    def test_dr4_rows(self):
        stars = core.parse_gaia_csv(DR4_CSV, "V", release="DR4")
        a, b = stars
        self.assertEqual(a["auid"], "Gaia DR4 440531741836581248")
        self.assertEqual(a["catalog"], "Gaia DR4")
        self.assertAlmostEqual(a["mags"]["V"], 17.086153, places=5)
        self.assertEqual(a["pos0"][2], 2017.5)   # its own epoch, not 2016.0
        self.assertEqual(a["gaia_var"]["flag"], "NON_VARIABLE")
        self.assertAlmostEqual(a["gaia_var"]["score"], 6.181131e-5)
        self.assertIn("DR4", a["service"])
        self.assertIn("V from G, DR3 relation", b["service"])   # no GSPC at G 19.5: the DR3 relation, said

    def test_proper_motion_from_the_rows_epoch(self):
        with mock.patch.object(core, "_pm_to_now", side_effect=lambda ra, dec, pa, pd, ep: (ep, ep)) as pm:
            core.parse_gaia_csv(DR4_CSV, "V", release="DR4")
        self.assertEqual({c.args[4] for c in pm.call_args_list}, {2017.5})

    def test_dr3_rows_unchanged(self):
        text = DR4_CSV.replace(",2017.5,", ",2016.0,")
        a = core.parse_gaia_csv(text, "V")[0]
        self.assertEqual(a["auid"], "Gaia DR3 440531741836581248")
        self.assertEqual(a["pos0"][2], 2016.0)


class TestCombineByPosition(unittest.TestCase):
    def test_a_dr3_deep_star_on_a_dr4_star_is_the_same_star(self):
        dr4 = [{"auid": "Gaia DR4 1", "catalog": "Gaia DR4", "ra": 42.0, "dec": 50.0, "bright": 15.0}]
        dr3 = [{"auid": "Gaia DR3 9", "catalog": "Gaia DR3", "ra": 42.0 + 0.3 / 3600, "dec": 50.0, "bright": 15.0},
               {"auid": "Gaia DR3 8", "catalog": "Gaia DR3", "ra": 42.01, "dec": 50.0, "bright": 18.0}]
        out = core.combine_gaia(dr4, dr3, 100)
        self.assertEqual([s["auid"] for s in out], ["Gaia DR4 1", "Gaia DR3 8"])

    def test_same_release_still_by_id(self):
        a = [{"auid": "Gaia DR3 1", "catalog": "Gaia DR3", "ra": 42.0, "dec": 50.0, "bright": 15.0}]
        b = [{"auid": "Gaia DR3 2", "catalog": "Gaia DR3", "ra": 42.0 + 0.3 / 3600, "dec": 50.0, "bright": 15.1}]
        self.assertEqual(len(core.combine_gaia(a, b, 100)), 2)   # as before 9b: two DR3 IDs are two entries


class TestFallback(unittest.TestCase):
    def test_dr4_down_gives_dr3_and_says_so(self):
        dr3 = [{"auid": "Gaia DR3 5", "catalog": "Gaia DR3", "ra": 1.0, "dec": 2.0, "bright": 12.0,
                "service": "VizieR I/355 (ESA archive unavailable; V from G only)"}]
        status = {}
        with mock.patch.object(core, "_gaia_esa", side_effect=RuntimeError("the Gaia ESA archive is busy")), \
                mock.patch.object(core, "fetch_gaia_dr3_vizier", return_value=dr3):
            got = core.fetch_gaia(1.0, 2.0, 0.2, status=status, release="DR4")
        self.assertEqual(got, dr3)
        self.assertEqual(status["release"], "DR3")
        self.assertIn("Gaia DR4 did not answer", status["fallback"])

    def test_deep_dr4_with_the_archive_down(self):
        dr3 = [{"auid": "Gaia DR3 5", "catalog": "Gaia DR3", "ra": 1.0, "dec": 2.0, "bright": 18.0}]
        status = {}
        with mock.patch.object(core, "_gaia_esa", side_effect=RuntimeError("busy")), \
                mock.patch.object(core, "fetch_gaia_dr3_vizier", return_value=dr3):
            got = core.fetch_gaia(1.0, 2.0, 0.2, glimit=19.0, max_rows=5000, status=status, release="DR4")
        self.assertEqual(got, dr3)
        self.assertEqual(status["release"], "DR3")
        self.assertFalse(core._cacheable("Gaia DR4", got, status))   # never kept as tonight's DR4 field

    def test_dr4_answer_names_its_release(self):
        status = {}
        with mock.patch.object(core, "_gaia_esa",
                               side_effect=lambda *a, **k: core.parse_gaia_csv(DR4_CSV, "V", release=a[7])):
            got = core.fetch_gaia(42.05, 50.88, 0.2, status=status, release="DR4")
        self.assertEqual({s["catalog"] for s in got}, {"Gaia DR4"})
        self.assertEqual(status["release"], "DR4")

    def test_field_catalogs_keep_each_stars_release(self):
        src = _src("photometry_core.py")
        self.assertTrue('if not (is_gaia(cat) and is_gaia(st.get("catalog"))):' in src, 'if not (is_gaia(cat) and is_gaia(st.get("catalog"))):')

    def test_cache_keys_per_release(self):
        k4 = core.catalog_cache_key("Gaia DR4", 1.0, 2.0, 30.0, "V", {"max_rows": 3000, "glimit": 19.0})
        k3 = core.catalog_cache_key("Gaia DR3", 1.0, 2.0, 30.0, "V", {"max_rows": 3000, "glimit": 19.0})
        self.assertNotEqual(core._cache_path(k4), core._cache_path(k3))
        self.assertIn("glimit", k4)


class TestSeriesKeepsItsRelease(unittest.TestCase):
    def tearDown(self):
        core.set_gaia_release("DR4")

    def test_wired(self):
        src = _src()
        self.assertTrue('meta["gaia_release"] = core.GAIA_RELEASE' in src, 'meta["gaia_release"] = core.GAIA_RELEASE')
        self.assertTrue('meta.get("gaia_release") if meta.get("gaia_release") in core.GAIA_RELEASES else "DR3"' in src, 'meta.get("gaia_release") if meta.get("gaia_release") in core.GAIA_RELEASES else "DR3"')
        self.assertTrue('self._set_gaia_release("DR4", why="new work")' in src, 'self._set_gaia_release("DR4", why="new work")')
        self.assertTrue("self._clear_series_state(reset_release=False)" in src, "self._clear_series_state(reset_release=False)")
        self.assertTrue('"gaia_release": (getattr(self, "_gaia_used", None)' in src, '"gaia_release": (getattr(self, "_gaia_used", None)')
        self.assertTrue("f\"Gaia release ({'this series' if self.series_path else 'new work'}): {core.GAIA_RELEASE}\"" in src, "f\"Gaia release ({'this series' if self.series_path else 'new work'}): {core.GAIA_RELEASE}\"")
        self.assertTrue("Careful: that file was made with Gaia {their_rel}" in src, "Careful: that file was made with Gaia {their_rel}")

    def test_set_release_moves_the_catalog_choice(self):
        said, later = [], []
        fake = types.SimpleNamespace(catalog=_Var("Gaia DR4"), catalog_box=None, chart_placed=[], preview=None,
                                     log=lambda t, **k: said.append(t), after=lambda ms, fn: later.append(fn))
        App._set_gaia_release(fake, "DR3", why="HD219134.cvseries was made with it")
        self.assertEqual(core.GAIA_RELEASE, "DR3")
        self.assertEqual(fake.catalog.get(), "Gaia DR3")
        self.assertIn("Gaia DR3 is used", said[0])
        self.assertIn("new work uses Gaia DR4", said[0])
        App._set_gaia_release(fake, "DR3")
        self.assertEqual(len(said), 1)   # no change, nothing said
        App._set_gaia_release(fake, "DR4", why="new work")
        self.assertEqual(fake.catalog.get(), "Gaia DR4")
        self.assertEqual(said[1], "Gaia DR4 is used for catalog magnitudes from now on (new work).")
        self.assertEqual(later, [])   # nothing solved on the page: nothing solved again

    def test_a_solved_image_is_solved_again_on_a_change(self):
        later, resolved, refreshed = [], [], []
        fake = types.SimpleNamespace(catalog=_Var("Gaia DR4"), catalog_box=None, chart_placed=[(1, 2, {})],
                                     preview=object(), _gaia_used="DR4", log=lambda t, **k: None,
                                     after=lambda ms, fn: later.append(fn), _late_key=lambda: (7, "a.fits"),
                                     refresh_preview=lambda: refreshed.append(1),
                                     _late_resolve=lambda k, kind: resolved.append((k, kind)))
        App._set_gaia_release(fake, "DR3", resolve=False)   # a series load: its own step solves the image
        self.assertEqual(later, [])
        self.assertEqual(len(fake.chart_placed), 1)
        core.set_gaia_release("DR4")
        fake._preview_foreign = "GSC 03308-00462"   # another field's image is left alone
        App._set_gaia_release(fake, "DR3")
        self.assertEqual((later, len(fake.chart_placed)), ([], 1))
        core.set_gaia_release("DR4")
        fake._preview_foreign = ""
        fake.variable_marks = [1]
        fake._gaia_used = "DR4"
        App._set_gaia_release(fake, "DR3")
        self.assertIsNone(fake._gaia_used)
        self.assertEqual(fake.chart_placed, [])   # the other release's stars are off the page at once
        self.assertEqual(fake.variable_marks, [])
        self.assertEqual(refreshed, [1])
        later[0]()
        self.assertEqual(resolved, [((7, "a.fits"), "release")])

    def test_release_resolve_skipped_when_a_new_solve_ran(self):
        said, solved = [], []
        fake = types.SimpleNamespace(_cat_retry=None, _late_key=lambda: (7, "a.fits"), preview=object(),
                                     preview_is_debayered=True, busy=False, _solving=False, _gaia_used="DR3",
                                     _gaia_used_for=(4, "a.fits"), _solve_token=(4, "a.fits"),
                                     log=lambda t, **k: said.append(t), label_aavso=lambda auto: solved.append(auto))
        App._late_resolve(fake, (7, "a.fits"), "release")
        self.assertEqual(solved, [])
        fake._gaia_used = None
        App._late_resolve(fake, (7, "a.fits"), "release")
        self.assertEqual(solved, [True])
        self.assertIn("other Gaia release", said[0])

    def test_names_of_two_releases_never_match_by_number(self):
        self.assertNotEqual(clearv_app.name_core("Gaia DR4 4405317418365"), clearv_app.name_core("Gaia DR3 4405317418365"))
        self.assertEqual(clearv_app.name_core("Gaia DR3 4405317418365"), clearv_app.name_core("4405317418365"))

    def test_load_names_the_file_and_new_work_resets(self):
        src = _src()
        self.assertTrue("self._meta_file_name = os.path.basename(path)" in src)
        self.assertTrue('resolve=not getattr(self, "_meta_from_load", False) or self.mode_key == "discovery")' in src)
        self.assertTrue('self._set_gaia_release(their_rel, why=f"{os.path.basename(path)} was made with it")' in src)
        self.assertTrue('if not self.observations and core.GAIA_RELEASE != "DR4":' in src)
        self.assertTrue("This new series uses Gaia {core.GAIA_RELEASE}, as tonight's solve did" in src)

    def test_times_text_and_bar_use_the_solves_catalogs(self):
        text = App._catalog_times_text({"times": {"Gaia DR3": 2.0}}, {"Gaia DR3": [{}]}, {},
                                       ["AAVSO sequence", "Gaia DR3"])
        self.assertNotIn("Gaia DR4", text)
        fake = types.SimpleNamespace(_solve_token=None, _CAT_ORDER=App._CAT_ORDER, _solving=False)
        App._catalog_progress(fake, None, "start", ["AAVSO sequence", "Gaia DR3"])
        self.assertEqual(list(fake._cat_progress), ["AAVSO sequence", "Gaia DR3"])

    def test_suspects_match_by_position_across_releases(self):
        a = {"gaia_dr3": "Gaia DR4 440531741836581248", "ra_deg": 42.0, "dec_deg": 50.0}
        b = {"gaia_dr3": "Gaia DR3 4405789864768277776", "ra_deg": 42.0 + 0.5 / 3600, "dec_deg": 50.0}
        self.assertTrue(core.same_suspect(a, b))
        c = dict(b, gaia_dr3="Gaia DR3 1")
        self.assertFalse(core.same_suspect(dict(a, gaia_dr3="Gaia DR3 2"), c))   # same release: the IDs decide


class TestReviewFixes(unittest.TestCase):
    def _pairs(self, ra0, dec0, n=400):
        import random
        rnd = random.Random(5)
        dr4, dr3 = [], []
        for i in range(n):
            ra, dec = ra0 + rnd.uniform(-0.2, 0.2), dec0 + rnd.uniform(-0.2, 0.2)
            dr4.append({"auid": f"Gaia DR4 {i}", "catalog": "Gaia DR4", "ra": ra, "dec": dec, "bright": 15.0})
            dr3.append({"auid": f"Gaia DR3 {i}", "catalog": "Gaia DR3", "dec": dec + rnd.uniform(-0.5, 0.5) / 3600,
                        "ra": ra + rnd.uniform(-0.3, 0.3) / 3600, "bright": 15.0})
        return dr4, dr3

    def test_combine_by_position_far_from_ra_zero(self):
        # review M1: a per-star cos(Dec) lost true pairs at RA 300-350 and high |Dec|
        for ra0, dec0 in ((300.0, 45.0), (350.0, -60.0), (10.0, 5.0), (359.95, 70.0)):
            dr4, dr3 = self._pairs(ra0, dec0)
            out = core.combine_gaia(dr4, dr3, 5000)
            self.assertEqual(len(out), len(dr4), (ra0, dec0))

    def test_combine_keeps_a_faint_companion_and_pairs_near_the_pole(self):
        dr4 = [{"auid": "Gaia DR4 1", "catalog": "Gaia DR4", "ra": 42.0, "dec": 50.0, "bright": 10.0}]
        comp = [{"auid": "Gaia DR3 7", "catalog": "Gaia DR3", "ra": 42.0, "dec": 50.0 + 0.8 / 3600, "bright": 18.5}]
        self.assertEqual(len(core.combine_gaia(dr4, comp, 100)), 2)   # another star, not the same one
        dr4, dr3 = self._pairs(120.0, 81.0, 2000)
        self.assertEqual(len(core.combine_gaia(dr4, dr3, 9000)), 2000)

    def test_merge_keeps_each_stars_release(self):
        # review M2: the DR4 list's DR3 deep stars stay DR3 in the merged stars (sources, mag_source, catalog)
        dr4 = {"auid": "Gaia DR4 1", "catalog": "Gaia DR4", "ra": 42.0, "dec": 50.0, "bright": 14.0,
               "mags": {"V": 14.2}, "service": "ESA Gaia archive (DR4)"}
        deep = {"auid": "Gaia DR3 2", "catalog": "Gaia DR3", "ra": 42.01, "dec": 50.0, "bright": 18.0,
                "mags": {"V": 18.3}, "service": "VizieR I/355"}
        # another star 2.6" from the DR4 one (2.4.0 step 9c fix: under 2" two Gaia stars are one, below)
        near = dict(deep, auid="Gaia DR3 3", ra=42.0 + 4.0 / 3600)
        out = {s["auid"]: s for s in core.merge_catalogs({"Gaia DR4": [dr4, deep, near]}, "V")}
        self.assertEqual(set(out), {"Gaia DR4 1", "Gaia DR3 2", "Gaia DR3 3"})   # a Gaia star never joins another
        closer = dict(deep, auid="Gaia DR3 4", ra=42.0 + 2.0 / 3600)   # 1.29": counted into the DR4 star
        out2 = {s["auid"]: s for s in core.merge_catalogs({"Gaia DR4": [dr4, deep, closer]}, "V")}
        self.assertEqual(set(out2), {"Gaia DR4 1", "Gaia DR3 2"})
        self.assertEqual(out2["Gaia DR4 1"]["catalog"], "Gaia DR4")
        self.assertIn("Gaia DR3 4", core.star_names(out2["Gaia DR4 1"]))
        d = out["Gaia DR3 2"]
        self.assertEqual(d["catalog"], "Gaia DR3")
        self.assertEqual(d["mag_source"], {"V": "Gaia DR3"})
        self.assertEqual(list(d["sources"]), ["Gaia DR3"])
        self.assertEqual(out["Gaia DR4 1"]["catalog"], "Gaia DR4")

    def test_circles_show_either_release(self):
        fake = types.SimpleNamespace(_circles_catalog=lambda: "Gaia DR4", _source_for=App._source_for)
        st3 = {"sources": {"Gaia DR3": {"label": "183"}}}
        self.assertTrue(App._circle_shown(fake, st3))
        self.assertEqual(App._circle_label(fake, st3), "183")
        self.assertFalse(App._circle_shown(fake, {"sources": {"APASS DR9": {}}}))

    def test_busy_bar_lists_only_the_release_asked(self):
        # review M3
        fake = types.SimpleNamespace(_solve_token=None, _CAT_ORDER=App._CAT_ORDER, _solving=False)
        App._catalog_progress(fake, None, "start", None)
        self.assertEqual(list(fake._cat_progress), ["AAVSO sequence", "APASS DR9", "Tycho-2", "Gaia DR4"])
        self.assertEqual(core.CATALOG_SHORT["Gaia DR4"], "Gaia")
        k4 = core.catalog_cache_key("Gaia DR4", 1.0, 2.0, 30.0, "V", {})
        self.assertTrue(os.path.basename(core._cache_path(k4)).startswith("Gaia4_"))

    def test_a_refused_dr4_query_asks_the_archives_dr3(self):
        # review S1
        asked = []

        def esa(*a):
            asked.append(a[7])
            if a[7] == "DR4":
                raise core.GaiaQueryRefused("the Gaia ESA archive refused the DR4 query (HTTP 400)")
            return core.parse_gaia_csv(DR4_CSV.replace(",2017.5,", ",2016.0,"), "V", release="DR3")
        status = {}
        with mock.patch.object(core, "_gaia_esa", side_effect=esa), \
                mock.patch.object(core, "fetch_gaia_dr3_vizier", side_effect=AssertionError("not VizieR")):
            got = core.fetch_gaia(42.05, 50.88, 0.2, status=status, release="DR4")
        self.assertEqual(asked, ["DR4", "DR3"])
        self.assertEqual(got[0]["catalog"], "Gaia DR3")
        self.assertEqual(status["release"], "DR3")
        self.assertIn("the archive's DR3 answered", status["fallback"])
        self.assertFalse(core._cacheable("Gaia DR4", got, status))

    def test_refused_deep_archive_half_not_cached_as_dr4(self):
        def esa(*a):
            if a[7] == "DR4":
                raise core.GaiaQueryRefused("refused")
            return core.parse_gaia_csv(DR4_CSV.replace(",2017.5,", ",2016.0,"), "V", release="DR3")
        saved = []
        key = core.catalog_cache_key("Gaia DR4", 2.8, 50.88, 30.0, "V", {"max_rows": 5000, "glimit": 19.0})
        status = {}
        with mock.patch.object(core, "_gaia_esa", side_effect=esa), \
                mock.patch.object(core, "fetch_gaia_dr3_vizier", return_value=[]), \
                mock.patch.object(core, "catalog_cache_load", return_value=None), \
                mock.patch.object(core, "catalog_cache_save", side_effect=lambda k, v: saved.append(k) or True):
            core.fetch_gaia(42.05, 50.88, 0.2, glimit=19.0, max_rows=5000, status=status, cache_key=key,
                            release="DR4")
        self.assertEqual(status["release"], "DR3")
        esa_saved = [k for k in saved if k.get("half") == "esa"]
        self.assertEqual([k["catalog"] for k in esa_saved], ["Gaia DR3"])   # kept as DR3's half, never DR4's

    def test_deep_half_is_one_cache_entry_for_both_releases(self):
        keys = []
        for rel in ("DR4", "DR3"):
            key = core.catalog_cache_key(f"Gaia {rel}", 2.8, 50.88, 30.0, "V", {"max_rows": 5000, "glimit": 19.0})
            with mock.patch.object(core, "_gaia_esa", return_value=[]), \
                    mock.patch.object(core, "fetch_gaia_dr3_vizier", return_value=[]), \
                    mock.patch.object(core, "catalog_cache_load", side_effect=lambda k: keys.append(k)):
                try:
                    core.fetch_gaia(42.05, 50.88, 0.2, glimit=19.0, max_rows=5000, status={}, cache_key=key,
                                    release=rel)
                except Exception:
                    pass
        deep = [core._cache_path(k) for k in keys if k.get("half") == "deep"]
        esa = [core._cache_path(k) for k in keys if k.get("half") == "esa"]
        self.assertEqual(len(set(deep)), 1)
        self.assertEqual(len(set(esa)), 2)

    def test_a_plain_answer_is_still_cached(self):
        stars = core.parse_gaia_csv(DR4_CSV, "V", release="DR4")
        self.assertTrue(core._cacheable("Gaia DR4", stars, {"release": "DR4"}))

    def test_night_setup_takes_only_this_images_release(self):
        src = _src()
        self.assertTrue("self._gaia_used_for = solve_token" in src, "self._gaia_used_for = solve_token")
        self.assertTrue("catalogs=solve_catalogs" in src, "catalogs=solve_catalogs")


class _Var:
    def __init__(self, v):
        self.v = v

    def get(self):
        return self.v

    def set(self, v):
        self.v = v



class TestRegressionFixes(unittest.TestCase):
    """9b regression (John 2 Dec 2026)."""

    def setUp(self):
        core._GAIA_BUSY_UNTIL[0] = 0.0
        core._GAIA_BUSY_LAST[0] = -1e9

    def test_a_busy_archive_is_left_alone_for_a_while(self):
        import urllib.error
        calls = []

        def http(url, timeout=None):
            if "vari_summary" not in url:   # step 9c: DR4's variability details are asked beside the main query
                calls.append(url)
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, None)
        dr3 = [{"auid": "Gaia DR3 5", "catalog": "Gaia DR3", "ra": 1.0, "dec": 2.0, "bright": 12.0}]
        with mock.patch.object(core, "_http_get", side_effect=http), \
                mock.patch.object(core, "fetch_gaia_dr3_vizier", return_value=dr3):
            st1, st2 = {}, {}
            self.assertEqual(core.fetch_gaia(1.0, 2.0, 0.2, status=st1, release="DR4"), dr3)
            self.assertEqual(core.fetch_gaia(1.0, 2.0, 0.2, status=st2, release="DR4"), dr3)
        self.assertEqual(len(calls), 1)   # the second solve did not wait on the archive again
        self.assertIn("busy (too many requests); Gaia DR3 from VizieR for the next 5 min", st1["fallback"])
        self.assertIn("asked again in about 5 min", st2["fallback"])
        self.assertEqual(st2["release"], "DR3")
        core._GAIA_BUSY_UNTIL[0] = 0.0
        with mock.patch.object(core, "_http_get", side_effect=http):
            with self.assertRaises(core.GaiaArchiveBusy) as cm:
                core._gaia_esa(1.0, 2.0, 0.2, "V", 17.0, 100, 5, "DR4")
        self.assertEqual(len(calls), 2)   # asked again once the hold is over
        self.assertIn("for the next 30 min", str(cm.exception))   # busy again within 2 h: the long hold

    def test_busy_hold_takes_the_archives_retry_after(self):
        self.assertEqual(core._gaia_busy_hold("120"), 120)
        self.assertEqual(core._gaia_busy_hold("5"), 60)
        self.assertEqual(core._gaia_busy_hold("99999"), core.GAIA_BUSY_HOLD_S)
        self.assertGreater(core.gaia_archive_held(), 0)

    def test_deep_solve_during_the_hold(self):
        import time as _t
        core._GAIA_BUSY_UNTIL[0] = _t.monotonic() + 600
        dr3 = [{"auid": "Gaia DR3 5", "catalog": "Gaia DR3", "ra": 1.0, "dec": 2.0, "bright": 18.0}]
        saved = []
        key = core.catalog_cache_key("Gaia DR4", 0.0667, 2.0, 30.0, "V", {"max_rows": 5000, "glimit": 19.0})
        st = {}
        with mock.patch.object(core, "_http_get", side_effect=AssertionError("the archive was asked")), \
                mock.patch.object(core, "fetch_gaia_dr3_vizier", return_value=dr3), \
                mock.patch.object(core, "catalog_cache_load", return_value=None), \
                mock.patch.object(core, "catalog_cache_save", side_effect=lambda k, v: saved.append(k) or True):
            got = core.fetch_gaia(1.0, 2.0, 0.2, glimit=19.0, max_rows=5000, status=st, cache_key=key,
                                  release="DR4")
        self.assertEqual(got, dr3)
        self.assertIn("busy", st["esa"])
        self.assertEqual(st["release"], "DR3")
        self.assertTrue(st.get("fallback"))
        self.assertEqual([k.get("half") for k in saved], ["deep"])
        # an archive half already kept for this field is still used during the hold
        esa = core.parse_gaia_csv(DR4_CSV, "V", release="DR4")
        st = {}
        with mock.patch.object(core, "_http_get", side_effect=AssertionError("the archive was asked")), \
                mock.patch.object(core, "fetch_gaia_dr3_vizier", return_value=dr3), \
                mock.patch.object(core, "catalog_cache_load", side_effect=lambda k: esa if k.get("half") == "esa"
                                  else None), \
                mock.patch.object(core, "catalog_cache_save", return_value=True):
            got = core.fetch_gaia(1.0, 2.0, 0.2, glimit=19.0, max_rows=5000, status=st, cache_key=key,
                                  release="DR4")
        self.assertEqual(st["release"], "DR4")
        self.assertIn("Gaia DR4 440531741836581248", [s_["auid"] for s_ in got])

    def test_esa_missing_during_hold_schedules_one_solve(self):
        src = _src()
        self.assertTrue("The image is solved again by itself in about" in src)

    def test_bjd_offsets_from_a_coarse_grid(self):
        pts = [types.SimpleNamespace(jd=2461353.6 + k * 0.002) for k in range(200)] + \
              [types.SimpleNamespace(jd=2461375.6 + k * 0.002) for k in range(200)]
        fake = types.SimpleNamespace(ra_hours=_Var("23.25"), dec_deg=_Var("57.17"), lat=_Var("35.3"),
                                     lon=_Var("-81.9"))
        asked = []
        real = core.convert_times

        def conv(jd, *a):
            asked.append(len(np.atleast_1d(jd)))
            return real(jd, *a)
        with mock.patch.object(core, "convert_times", side_effect=conv):
            off = App._frame_bjd_offsets(fake, pts)
        jd = np.array([p.jd for p in pts])
        exact = real(jd, "BJD_TDB", 23.25 * 15, 57.17, 35.3, -81.9) - jd
        self.assertLess(asked[0], 30)
        self.assertLess(np.abs(off - exact).max() * 86400, 0.5)   # under half a second

    def test_series_written_in_one_go_and_reads_back(self):
        import tempfile
        d = tempfile.mkdtemp()
        p = os.path.join(d, "s.cvseries")
        obs = [core.Obs(jd=2461353.6 + i * 0.001, mag=12.1, merr=0.003, cmag=11.0, kmag=None, airmass=1.2,
                        path=f"f{i}.fits", exptime=60.0, flux_var=1.0, flux_comp=1.0, night="JD2461353")
               for i in range(50)]
        core.save_series(p, {"gaia_release": "DR3"}, obs)
        meta, back = core.load_series(p)
        self.assertEqual(meta["gaia_release"], "DR3")
        self.assertEqual(len(back), 50)

    def test_wording_fixes(self):
        self.assertEqual(core.ascii_safe("HD 219134 · night of 25-26 Sep"), "HD 219134 - night of 25-26 Sep")
        src = _src()
        self.assertTrue('("one of them" if any(core.same_elements(period, epoch, q, f)' in src)
        i = src.index("def _use_suggested_why")
        body = src[i:src.index("def ", i + 10)]
        self.assertLess(body.index("_series_no_survey()"), body.index("Solve and mark the Target first"))

if __name__ == "__main__":
    unittest.main()
