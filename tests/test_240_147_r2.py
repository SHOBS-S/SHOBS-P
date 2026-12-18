"""2.4.0 #147/#148, Fable review R2 fixes and the three items John added to the build on 17 Dec 2026.

R2 M1: two different VSX variables inside the match radius were merged into one entry, and only one of the two
measured stars was marked known. M2: a star could match a merged entry by one member's position and another member's
brightness. M3: the late field check compared the field check's entries with the scan's copies by object, so after a
re-solve it could tie an already-matched variable to a second star. N4: the late check's twins were worked out mark by
mark. N5: the late check writes no refusal note on the entries the scan's own check made.
(a) one field, two slow Gaia DR4 asks (fov 49 and 41); (b) 'VizieR request failed., 138 s'; (c) a Discovery 'Best
period' longer than the run can test."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

import photometry_core as core  # noqa: E402

ARCSEC = 1.0 / 3600.0
RA0, DEC0 = 79.81283, 37.71725


def offset(east_arcsec, north_arcsec=0.0, ra=RA0, dec=DEC0):
    return ra + east_arcsec * ARCSEC / np.cos(np.radians(dec)), dec + north_arcsec * ARCSEC


def vsx(name, east, mx, mn, typ="EW"):
    ra, dec = offset(east)
    return {"name": name, "type": typ, "source": "VSX", "desc": f"VSX {typ}", "ra": ra, "dec": dec,
            "max": mx, "min": mn}


def simbad(name, east):
    ra, dec = offset(east)
    return {"name": name, "type": "EB*", "source": "SIMBAD", "desc": "eclipsing", "ra": ra, "dec": dec}


class TwoVariablesInOneEntry(unittest.TestCase):
    """M1 and M2."""

    def setUp(self):
        self.faint = vsx("ZTF A", 0.0, "18.80 V", "19.20 V")      # at the origin
        self.bright = vsx("V3 Aur", 5.0, "15.60 V", "16.40 V")    # 5" east
        self.merged = core.merge_known_variables([dict(self.faint), dict(self.bright)], 7.4)
        self.assertEqual(len(self.merged), 1)

    def test_both_measured_stars_are_known_each_under_its_own_name(self):
        stars = [offset(0.2), offset(5.1)]
        got = core.match_known_variables(stars, [18.9, 15.9], self.merged, 7.4)
        self.assertEqual([m["name"] for m in got["matches"]], ["ZTF A", "V3 Aur"])
        self.assertEqual(got["split"][id(self.merged[0])], got["matches"])
        self.assertEqual(core.apply_known_split(self.merged, got["split"]), got["matches"])

    def test_one_measured_keeps_the_merged_entry(self):
        got = core.match_known_variables([offset(5.1)], [15.9], self.merged, 7.4)
        self.assertIs(got["matches"][0], self.merged[0])
        self.assertEqual(got["split"], {})

    def test_member_position_and_brightness_are_never_mixed(self):
        """M2: a V 15.9 star 3" west of the faint variable (8" from the bright one, out of reach) is neither."""
        got = core.match_known_variables([offset(-3.0)], [15.9], self.merged, 7.4)   # 8" from V3 Aur
        self.assertEqual(got["matches"], [None])
        ref = got["refused"][id(self.merged[0])]
        self.assertEqual(ref["side"], "brighter")
        self.assertIn("18.80", ref["text"])
        self.assertAlmostEqual(ref["sep"], 3.0, places=1)

    def test_a_duplicate_vsx_name_never_marks_a_second_star(self):
        dup = [vsx("ZTF A", 0.0, "18.80 V", "19.20 V"), vsx("ASASSN-V A", 0.4, "18.75 V", "19.10 V")]
        merged = core.merge_known_variables(dup, 7.4)
        got = core.match_known_variables([offset(0.1), offset(3.0)], [18.9, 18.9], merged, 7.4)
        self.assertIs(got["matches"][0], merged[0])
        self.assertIsNone(got["matches"][1])

    def test_a_simbad_twin_is_judged_by_its_vsx_member_and_marks_no_second_star(self):
        merged = core.merge_known_variables([dict(self.faint), simbad("V* XX Aur", 0.1)], 7.4)
        got = core.match_known_variables([offset(0.2), offset(2.5)], [18.9, 18.95], merged, 7.4)
        self.assertIs(got["matches"][0], merged[0])
        self.assertIsNone(got["matches"][1])
        got = core.match_known_variables([offset(0.15)], [15.0], merged, 7.4)    # by the twin's position: still too bright
        self.assertEqual(got["matches"], [None])

    def test_a_vsx_variable_without_a_magnitude_is_never_judged_by_its_neighbor(self):
        """Fable R3 2: VSX B (no magnitude) 5" from VSX A (V 12): the star on B is B's, by position."""
        a = vsx("A", 0.0, "12.0 V", "12.5 V")
        b = dict(vsx("B", 5.0, "", ""), max="", min="")
        merged = core.merge_known_variables([a, b], 7.4)
        got = core.match_known_variables([offset(5.0)], [17.0], merged, 7.4)
        self.assertIsNotNone(got["matches"][0])
        self.assertEqual(got["refused"], {})
        got = core.match_known_variables([offset(0.1), offset(5.0)], [12.2, 17.0], merged, 7.4)   # both measured
        self.assertEqual([m["name"] for m in got["matches"]], ["A", "B"])

    def test_a_simbad_twin_far_from_its_vsx_star_still_borrows(self):
        """A SIMBAD position can sit a few arcsec off VSX's (an old catalog): still that star's twin."""
        merged = core.merge_known_variables([vsx("A", 0.0, "18.8 V", "19.2 V"), simbad("V* A", 4.0)], 7.4)
        self.assertEqual(core.match_known_variables([offset(4.0)], [15.0], merged, 7.4)["matches"], [None])

    def test_split_keeps_a_member_without_a_position(self):
        """Fable R3 9: a member whose position cannot be read is not dropped from its part."""
        m = core.merge_known_variables([dict(self.faint), dict(self.bright)], 7.4)[0]
        m["members"].append({"name": "odd", "source": "SIMBAD", "ra": None, "dec": None})
        got = core.match_known_variables([offset(0.2), offset(5.1)], [18.9, 15.9], [m], 7.4)
        names = [n for part in got["split"][id(m)] for n in part["name"].split(" / ")]
        self.assertIn("odd", names)

    def test_simbad_only_entry_is_position_only(self):
        s = simbad("V* YY Aur", 0.0)
        self.assertIs(core.match_known_variables([offset(0.5)], [12.0], [s], 7.4)["matches"][0], s)

    def test_scan_check_splits_the_known_list(self):
        import clearv_app as ca
        sol = {"scale": 0.27}
        n = 2
        r = {"labels": ["S1", "S2"], "radec": [offset(0.2), offset(5.1)], "mag": np.array([18.9, 15.9]),
             "calibrated": True, "saturated": [], "scatter": np.full(n, 0.01)}
        with mock.patch.object(core, "sky_to_pixel", return_value=(100.0, 100.0)):
            ca.App._scan_match_known(r, [dict(self.faint), dict(self.bright)], sol, 11.0, "V",
                                     ([], (400, 400), 18.0, False, 800))
        self.assertEqual([k["name"] for k in r["known"]], ["ZTF A", "V3 Aur"])
        self.assertIs(r["vsx"][0], r["known"][0])          # the Known variables window finds each by its entry
        self.assertIs(r["vsx"][1], r["known"][1])


class HelperBits(unittest.TestCase):
    def test_entry_keys(self):
        m = core.merge_known_variables([vsx("A", 0, "15 V", "16 V"), simbad("B", 0.1)], 5.0)[0]
        self.assertEqual(core.known_entry_keys(m), {("VSX", "A"), ("SIMBAD", "B")})
        self.assertEqual(core.known_entry_key({"source": "VSX", "name": "A"}), ("VSX", "A"))

    def test_merge_with_its_own_distance(self):
        a, b, c = {"name": "a", "source": "VSX"}, {"name": "b", "source": "SIMBAD"}, {"name": "c", "source": "VSX"}
        where = {"a": 0.0, "b": 2.0, "c": 50.0}
        out = core.merge_known_variables([a, b, c], 5.0, pos=lambda x: (where[x["name"]], 0.0))
        self.assertEqual([k["name"] for k in out], ["a / b", "c"])


class NightEdgeWords(unittest.TestCase):
    """R2 m2: the night-edge refusal gives the whole night's count on the short side."""

    def test_words(self):
        t = 2461390.5 + np.arange(0, 0.12, 0.002)
        m = 12.0 - 0.3 * np.exp(-((t - t[3]) / 0.01) ** 2)    # maximum 3 points after the start
        with self.assertRaises(ValueError) as cm:
            core.measure_extremum(t, m, "max", half_width=0.02, n_boot=20)
        text = str(cm.exception)
        self.assertRegex(text, r"\(the whole night has \d+ points? before it; 5 needed on each side\): the night starts "
                               r"only \d+ min before it")
        import findings
        self.assertTrue(findings.match_hint(text, findings.load_hints()))


class OneAskPerField(unittest.TestCase):
    """(a): the same frame solved with and without the target marked gives one Gaia / APASS key."""

    def test_key_has_no_width_when_the_box_is_known(self):
        poly = [(41.70, 50.60), (42.33, 50.60), (42.33, 51.20), (41.70, 51.20)]
        keys = {}
        for fov in (34.0, 42.0):
            ra_h, dec, fov_c, depth = core.canonical_field_request(42.0 / 15.0, 50.9, fov,
                                                                   {"glimit": 19.0, "max_rows": 6000,
                                                                    "polygon": poly})
            self.assertNotEqual(fov_c, keys.get("fov_c"))
            keys["fov_c"] = fov_c
            for cat in ("Gaia DR4", "APASS DR9", "Tycho-2"):
                keys.setdefault(cat, []).append(core.catalog_cache_key(cat, ra_h, dec, fov_c, "V", depth))
        self.assertEqual(keys["Gaia DR4"][0], keys["Gaia DR4"][1])
        self.assertNotIn("fov", keys["Gaia DR4"][0])
        self.assertEqual(keys["APASS DR9"][0], keys["APASS DR9"][1])
        self.assertNotEqual(keys["Tycho-2"][0], keys["Tycho-2"][1])   # Tycho asks the circle: its width counts

    def test_with_a_box_the_asks_do_not_depend_on_the_width(self):
        """Fable R3 4: what the key change rests on: with the box known, VizieR (Gaia's deep half, APASS) gets the box
        and no radius, and the archive half the circle through the frame's corners."""
        poly = [(41.70, 50.60), (42.33, 50.60), (42.33, 51.20), (41.70, 51.20)]
        sent = {}
        for fov in (34.0, 42.0):
            calls = []
            with mock.patch.object(core, "_vizier_query", side_effect=lambda *a, **k: calls.append(
                    ("viz", a[0], round(a[3], 6), k.get("box_deg"))) or []), \
                    mock.patch.object(core, "_gaia_esa", side_effect=lambda *a, **k: calls.append(
                        ("esa", round(a[2], 6))) or []):
                for cat in ("Gaia DR4", "APASS DR9"):
                    try:
                        core.fetch_comparison_stars(cat, 42.0 / 15.0, 50.9, fov, "V",
                                                    depth={"glimit": 19.0, "max_rows": 6000, "polygon": poly})
                    except Exception:
                        pass
            # sorted: Gaia's two halves are asked on two threads, in either order (Fable R4 N1)
            sent[fov] = sorted((c if c[0] == "esa" else (c[0], c[1], c[3]) for c in calls), key=str)
            self.assertTrue(all(c[0] == "esa" or c[2] for c in calls), calls)   # every VizieR ask has a box
        self.assertEqual(sent[34.0], sent[42.0])
        params = core.vizier_params("I/355/gaiadr3", 42.0, 50.9, 0.4, ["Gmag"], "Gmag", 100, box_deg=(0.4, 0.6))
        self.assertNotIn("-c.rd", params)                           # a box ask sends no radius at all
        self.assertIn("-c.bd", params)

    def test_key_keeps_the_width_without_a_box(self):
        ra_h, dec, fov_c, depth = core.canonical_field_request(3.0, 50.0, 40.0, {"glimit": 19.0, "max_rows": 3000})
        self.assertIn("fov", core.catalog_cache_key("Gaia DR4", ra_h, dec, fov_c, "V", depth))


class Punctuation(unittest.TestCase):
    """(b)."""

    def test_clause(self):
        import clearv_app as ca
        self.assertEqual(ca._clause("VizieR request failed.\nhttps://… timed out"), "VizieR request failed")
        self.assertEqual(ca._clause("timed out"), "timed out")
        self.assertEqual(ca._clause("still asking..."), "still asking...")
        self.assertEqual(ca._clause(None), "")

    def test_no_stray_full_stop_in_the_deep_half_line(self):
        import inspect
        import clearv_app as ca
        src = inspect.getsource(ca)
        self.assertNotIn("({d.get('error') or 'no answer'}", src)
        self.assertIn("({_clause(d.get('error')) or 'no answer'}, {secs})", src)


class UntestablePeriod(unittest.TestCase):
    """(c)."""

    def _scan(self, span_d=0.087, period=0.3199):
        jd = 2461391.5 + np.linspace(0.0, span_d, 120)
        lc = np.zeros((120, 2))
        per = {"period": period, "power": 0.4, "ls": {"edge": None}}
        return {"jd": jd, "light_curves": lc, "periods": {0: per, 1: dict(per, period=0.02)}}

    def test_cell_and_value(self):
        import clearv_app as ca
        r = self._scan()
        span = core.scan_star_span(r, 0)
        self.assertAlmostEqual(span, 0.087, places=6)
        self.assertEqual(ca.period_cell(r["periods"][0], span), "no period (longer than the data can test)")
        self.assertEqual(ca.period_cell(r["periods"][1], span), "0.0200")
        self.assertEqual(ca.period_cell(r["periods"][0]), "0.3199")              # no span: not judged
        self.assertIsNone(core.scan_period_value(r["periods"][0], span))
        self.assertEqual(core.scan_period_value(r["periods"][1], span), 0.02)
        self.assertTrue(core.period_untestable({"period": 0.044}, 0.087))
        self.assertFalse(core.period_untestable({"period": 0.043}, 0.087))
        self.assertFalse(core.period_untestable({"period": 0.3}, None))

    def test_drift_words_come_first(self):
        import clearv_app as ca
        self.assertEqual(ca.period_cell({"period": 20.0, "ls": {"edge": "max"}}, 0.1), "no period (drift)")

    def test_check_neighbors_takes_it_as_the_trend(self):
        import neighbors_ui
        r = self._scan()
        rng = np.random.default_rng(3)
        r["light_curves"][:, 0] = 12.0 + 0.05 * np.linspace(0, 1, 120) + rng.normal(0, 0.002, 120)
        r["labels"], r["usable"] = ["S1", "S2"], np.ones(2, bool)
        p, source = neighbors_ui.scan_star_period(r, 0)
        self.assertNotEqual(source, "scan")

    def test_csv_leaves_it_blank(self):
        r = self._scan()
        n = 2
        r.update({"labels": ["S1", "S2"], "xy": [(1.0, 2.0), (3.0, 4.0)], "radec": None, "mag": np.array([12.0, 13.0]),
                  "scatter": np.full(n, 0.01), "expected": np.full(n, 0.01), "excess": np.full(n, 3.0),
                  "candidates": [0, 1], "bv": None, "usable": np.ones(n, bool), "n_good": np.full(n, 120)})
        path = os.path.join(tempfile.mkdtemp(), "s.csv")
        core.write_scan_candidates(path, r)
        with open(path, encoding="utf-8") as fh:
            rows = [ln for ln in fh.read().splitlines() if ln and not ln.startswith("#")]
        head = rows[1].split(",") if not rows[0].startswith("rank") else rows[0].split(",")
        body = [ln.split(",") for ln in rows if ln.split(",")[0] in ("1", "2")]
        col = head.index("best_period_days")
        self.assertEqual(body[0][col], "")
        self.assertEqual(float(body[1][col]), 0.02)


class InTheApp(unittest.TestCase):
    """M3, N4, N5 in the late field check."""

    @classmethod
    def setUpClass(cls):
        try:
            import tkinter as tk
            tk.Tk().destroy()
        except Exception:
            raise unittest.SkipTest("no display")
        import clearv_app as ca
        ca.LOG_FILE = os.path.join(tempfile.gettempdir(), "shobs_p_147_r2.log")
        cls.ca = ca
        cls.app = ca.App()
        cls.app.set_mode("discovery")
        cls.app.update()

    @classmethod
    def tearDownClass(cls):
        cls.app.destroy()

    def _result(self):
        n = 3
        return {"labels": ["S1", "S2", "S3"], "xy": [(100.0, 100.0), (110.0, 100.0), (300.0, 300.0)],
                "mag": np.array([15.9, 15.95, 18.9]), "calibrated": True, "known": None, "vsx": None,
                "ref_path": "x.fits", "known_why": ([], (400, 400), 18.0, False, 800), "scan_band": "V",
                "scatter": np.full(n, 0.01), "excess": np.ones(n), "usable": np.ones(n, bool), "candidates": [],
                "saturated": []}

    def _refresh(self, r, marks):
        app = self.app
        old = (app.last_scan, app.variable_marks, app.preview_path, app.chart_solution)
        try:
            app.last_scan, app.preview_path, app.chart_solution = r, "x.fits", {"scale": 0.27}
            app.variable_marks = marks
            app._scan_known_refresh()
        finally:
            app.last_scan, app.variable_marks, app.preview_path, app.chart_solution = old

    def test_a_resolve_does_not_mark_a_second_star(self):
        """M3: the scan matched V3 Aur to S1; after a re-solve its mark sits on S2: not matched again."""
        v = vsx("V3 Aur", 0.0, "15.60 V", "16.40 V")
        r = self._result()
        copy_ = dict(v)
        r["known"], r["vsx"] = [copy_], [copy_, None, None]
        self._refresh(r, [(110.0, 100.0, v)])
        self.assertEqual(r["vsx"], [copy_, None, None])

    def test_twins_found_once_and_field_entries_untouched(self):
        """N4 + R1 m5: one entry per star from the marks; the field check's own entries get no notes."""
        a, b = vsx("ZTF A", 0.0, "18.80 V", "19.20 V"), simbad("V* XX Aur", 0.0)
        r = self._result()
        self._refresh(r, [(300.0, 300.0, a), (300.5, 300.0, b), (100.0, 104.0, vsx("V9", 0, "9.0 V", "9.4 V"))])
        self.assertEqual(sorted(k["name"] for k in r["known"]), ["V9", "ZTF A / V* XX Aur"])
        self.assertEqual(r["vsx"][2]["name"], "ZTF A / V* XX Aur")
        v9 = next(k for k in r["known"] if k["name"] == "V9")
        self.assertIn("is a fainter star", v9["why_not"])      # S1, V 15.90, far fainter than a V 9 star
        self.assertNotIn("why_not", a)
        self.assertNotIn("why_not", b)

    def test_simbad_twin_of_a_scan_entry_is_no_entry_of_its_own(self):
        """The scan listed the VSX variable (refused); the field check also has its SIMBAD twin: no extra entry, and
        the twin does not tie the bright neighbor back to the variable."""
        a, b = vsx("ZTF A", 0.0, "18.80 V", "19.20 V"), simbad("V* XX Aur", 0.0)
        r = self._result()
        r["known"] = [dict(a, why_not="the scan's own words", refused_star=0)]
        r["vsx"] = [None, None, None]
        self._refresh(r, [(102.0, 100.0, a), (102.0, 100.0, b)])
        self.assertEqual(r["vsx"], [None, None, None])
        self.assertEqual(len(r["known"]), 1)
        self.assertEqual(r["known"][0]["why_not"], "the scan's own words")   # N5

    def _window_rows(self, r):
        import tkinter as tk
        n = len(r["labels"])
        r.update({"jd": np.linspace(0, 1, 5), "light_curves": np.zeros((5, n)), "expected": np.full(n, 0.01),
                  "n_good": np.full(n, 5), "frames": 5, "period_range": (0.02, 2.0), "near": [], "watched": [],
                  "near_sat": [], "names": [""] * n, "radec": r.get("radec") or [(0, 0)] * n,
                  "aperture": (6.0, 10.0, 15.0), "periods": {}, "suspect_by": {}})
        top = tk.Toplevel(self.app)
        try:
            view = self.ca.ScanView(top, self.app, r, on_close=top.destroy)
            w = self.ca.KnownVariablesWindow(view)
            rows = [w.tree.item(i, "values") for i in w.tree.get_children()]
            w.win.destroy()
            return rows
        finally:
            top.destroy()

    def test_known_variables_window_shows_both_parts_of_a_split(self):
        """Fable R3 1: two VSX variables 5" apart, both measured, and no other merged entry: two rows."""
        faint, bright = vsx("ZTF A", 0.0, "18.80 V", "19.20 V"), vsx("V3 Aur", 5.0, "15.60 V", "16.40 V")
        r = self._result()
        r["radec"] = [offset(5.1), offset(30.0), offset(0.2)]
        r["mag"] = np.array([15.9, 14.0, 18.9])
        with mock.patch.object(self.ca.core, "sky_to_pixel", return_value=(100.0, 100.0)):
            self.ca.App._scan_match_known(r, [faint, bright], {"scale": 0.27}, 11.0, "V",
                                          ([], (400, 400), 18.0, False, 800))
        rows = self._window_rows(r)
        self.assertEqual(sorted(row[0] for row in rows), ["V3 Aur", "ZTF A"])
        self.assertEqual(sorted(row[3] for row in rows), ["S1", "S3"])

    def test_late_check_splits_too(self):
        """P4-19 path: two rated marks 5" (18.5 px) apart, each on its own star."""
        r = self._result()
        r["xy"] = [(100.0, 100.0), (118.5, 100.0), (300.0, 300.0)]
        r["mag"] = np.array([18.9, 15.9, 14.0])
        a, b = vsx("ZTF A", 0.0, "18.80 V", "19.20 V"), vsx("V3 Aur", 5.0, "15.60 V", "16.40 V")
        self._refresh(r, [(100.0, 100.0, a), (118.5, 100.0, b)])
        self.assertEqual([m["name"] if m else None for m in r["vsx"]], ["ZTF A", "V3 Aur", None])
        self.assertIs(r["vsx"][0], r["known"][0])
        self.assertIs(r["vsx"][1], r["known"][1])
        self.assertTrue(r["known_merged"])
        self.assertEqual(len(self._window_rows(r)), 2)

    def test_late_check_without_a_scale_writes_no_words(self):
        r = self._result()
        app = self.app
        old = (app.last_scan, app.variable_marks, app.preview_path, app.chart_solution)
        try:
            app.last_scan, app.preview_path, app.chart_solution = r, "x.fits", None
            app.variable_marks = [(102.0, 100.0, vsx("ZTF A", 0.0, "18.80 V", "19.20 V"))]
            with mock.patch.object(app, "_arcsec_per_px", return_value=None):
                app._scan_known_refresh()
        finally:
            app.last_scan, app.variable_marks, app.preview_path, app.chart_solution = old
        self.assertEqual(r["vsx"], [None, None, None])        # S1 (V 15.90) refused, by pixels alone
        self.assertNotIn("S1", r["known"][0].get("why_not", ""))

    def test_saved_neighbor_check_made_at_a_searched_period_stays(self):
        """Fable R3 7: a re-search that still lists no period keeps a check made at the night's own search."""
        r = self._result()
        r.update({"jd": 2461391.5 + np.linspace(0, 0.087, 5), "light_curves": np.zeros((5, 3)),
                  "neighbor_checks": {0: {"period": 0.03, "period_source": "search"},
                                      1: {"period": 0.03, "period_source": "scan"}}})
        per = {"period": 0.32, "power": 0.4, "ls": {"edge": None}}
        app = self.app
        old = (app.last_scan, getattr(app, "_disc_refit_gen", 0))
        try:
            app.last_scan, app._disc_refit_gen = r, 7
            with mock.patch.object(app, "_save_suspects"):
                app._disc_periods_done(r, 7, (0.02, 2.0), {0: per, 1: per})
        finally:
            app.last_scan, app._disc_refit_gen = old
        self.assertIn(0, r["neighbor_checks"])
        self.assertNotIn(1, r["neighbor_checks"])

    def test_an_entry_new_to_the_scan_is_added_and_matched(self):
        a = vsx("ZTF A", 0.0, "18.80 V", "19.20 V")
        r = self._result()
        r["known"], r["vsx"] = [], [None, None, None]
        self._refresh(r, [(300.0, 300.0, a)])
        self.assertEqual([k["name"] for k in r["known"]], ["ZTF A"])
        self.assertIs(r["vsx"][2], r["known"][0])


if __name__ == "__main__":
    unittest.main()
