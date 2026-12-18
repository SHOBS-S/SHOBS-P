"""2.4.0 (#147, John 16 Dec 2026, Discovery scan of the Auriga field, 0.27"/px): known variables were tied to scan stars
by position only, within a fixed 8" (~30 px). VSX's r 18.8 EW ZTF J051915.07+374302.0 was matched to S286, a V 15.8
star 5.4" away (Gaia DR3 187534803477133568, G 15.62), and reported "steady tonight, within the noise". Now a match
needs the brightness too (VSX's range, with its band, limits and amplitude flag, against the scan's catalog magnitude
in the scan's band), the radius comes from the seeing (4" to 8", never under 3 px), a refused variable says which
star was measured near it instead, and the scan star keeps its own status (not KNOWN). The same rule in the scan's
own check and in the late field check (Fable review R1: S1, S2, M1-M4, m1-m5, m9, m10)."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

import photometry_core as core  # noqa: E402

# The Auriga pair (VSX and Gaia DR3 positions, 16 Dec 2026)
EW = {"name": "ZTF J051915.07+374302.0", "type": "EW", "source": "VSX", "desc": "VSX EW, P = 0.27478 d",
      "ra": 79.81283, "dec": 37.71725, "period": 0.2747804, "max": "18.798 r", "min": "(0.443) r"}
SIMBAD_TWIN = {"name": "V* XX Aur", "type": "EW", "source": "SIMBAD", "desc": "eclipsing", "ra": EW["ra"],
               "dec": EW["dec"]}
ARCSEC = 1.0 / 3600.0


def offset(ra, dec, east_arcsec, north_arcsec=0.0):
    return ra + east_arcsec * ARCSEC / np.cos(np.radians(dec)), dec + north_arcsec * ARCSEC


S286 = offset(EW["ra"], EW["dec"], 5.4)        # the V 15.8 neighbor, 5.4" away
EW_STAR = offset(EW["ra"], EW["dec"], 0.2)     # the variable itself, when it is measured


class VsxMagnitudes(unittest.TestCase):
    def test_parse(self):
        p = core.parse_vsx_mag
        self.assertEqual(p("18.798 r"), (18.798, "r", False, ""))
        self.assertEqual(p("(0.443) r"), (0.443, "r", True, ""))
        self.assertEqual(p("<15.2 V"), (15.2, "V", False, "<"))
        self.assertEqual(p("15.2: V"), (15.2, "V", False, ""))
        self.assertEqual(p("11.20"), (11.2, "", False, ""))
        self.assertEqual(p(""), (None, "", False, ""))
        self.assertEqual(p(None), (None, "", False, ""))
        self.assertEqual(p("V"), (None, "", False, ""))

    def test_vizier_columns_are_joined_as_the_api_gives_them(self):
        """Fable R1 M1: VizieR keeps the band, the amplitude flag (f_min = Y) and the limits in their own columns."""
        self.assertEqual(core._vsx_mag_text("18.798", "r"), "18.798 r")
        self.assertEqual(core._vsx_mag_text("0.443", "r", amplitude=True), "(0.443) r")
        self.assertEqual(core._vsx_mag_text("14.0", "V", "<"), "<14.0 V")
        self.assertEqual(core._vsx_mag_text("", "r"), "")
        rows = [{"Name": EW["name"], "Type": "EW", "Period": "0.2747804", "max": "18.798", "n_max": "r", "l_max": "",
                 "min": "0.443", "n_min": "r", "l_min": "", "f_min": "Y", "RAJ2000": "79.81283",
                 "DEJ2000": "37.71725"}]
        with mock.patch.object(core, "_vizier_query", return_value=rows) as q, mock.patch("lookup_cache.put"):
            out = core.fetch_vsx_cone(79.8, 37.7, 0.1)
        cols = q.call_args[0][4]
        for c in ("n_max", "l_max", "n_min", "l_min", "f_min"):
            self.assertIn(c, cols)
        self.assertEqual((out[0]["max"], out[0]["min"]), ("18.798 r", "(0.443) r"))
        # the same star from either server gives the same answer
        self.assertEqual(core.known_mag_range(dict(EW, **{"max": out[0]["max"], "min": out[0]["min"]})),
                         core.known_mag_range(EW))

    def test_field_variables_carry_the_magnitudes(self):
        vsx = [{"name": EW["name"], "type": "EW", "period": 0.27478, "max": "18.798 r", "min": "(0.443) r",
                "ra": EW["ra"], "dec": EW["dec"]}]
        with mock.patch.object(core, "fetch_vsx_cone", return_value=vsx), \
                mock.patch.object(core, "fetch_simbad_variables", return_value=[]):
            found, _sources = core.field_variables(79.8, 37.7, 0.1)
        self.assertEqual((found[0]["max"], found[0]["min"]), ("18.798 r", "(0.443) r"))

    def test_merge_keeps_a_magnitude(self):
        merged = core.merge_known_variables([dict(SIMBAD_TWIN), dict(EW)], 6.0)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["max"], "18.798 r")

    def test_range(self):
        r = core.known_mag_range(EW)
        self.assertAlmostEqual(r["bright"], 18.798)
        self.assertAlmostEqual(r["faint"], 18.798 + 0.443)
        self.assertTrue(r["faint_known"])
        self.assertEqual(core.known_mag_range({"max": "12.0 V", "min": "12.5 V"}),
                         {"bright": 12.0, "faint": 12.5, "faint_known": True, "band": "V"})
        self.assertIsNone(core.known_mag_range({"source": "SIMBAD"}))
        self.assertIsNone(core.known_mag_range({"max": "(0.3) V"}))
        self.assertIsNone(core.known_mag_range({"max": "11.2"}))           # Fable R1 m3: no band, nothing to judge by

    def test_limits(self):
        """Fable R1 M2: '<14.0' on the minimum = fainter than 14: no faint-side test; a limit on the maximum: none."""
        r = core.known_mag_range({"max": "9.0 V", "min": "<14.0 V"})
        self.assertIsNone(r["faint"])
        self.assertTrue(core.known_mag_check(16.0, {"max": "9.0 V", "min": "<14.0 V"})[0])
        self.assertIsNone(core.known_mag_range({"max": ">9.0 V"})["bright"])
        self.assertTrue(core.known_mag_check(5.0, {"max": ">9.0 V", "min": "10.0 V"})[0])


class MagnitudeCheck(unittest.TestCase):
    def test_the_auriga_pair(self):
        ok, side, text = core.known_mag_check(15.80, EW)
        self.assertFalse(ok)
        self.assertEqual(side, "brighter")
        self.assertEqual(text, "r 18.80 at its brightest")
        self.assertTrue(core.known_mag_check(18.7, EW)[0])      # the EW itself (G 18.72)
        self.assertTrue(core.known_mag_check(19.6, EW)[0])      # at its faint end, within the tolerance

    def test_a_faint_star_is_not_a_bright_variable(self):
        v = {"max": "12.0 V", "min": "12.5 V"}
        ok, side, text = core.known_mag_check(16.0, v)
        self.assertEqual((ok, side), (False, "fainter"))
        self.assertIn("12.50 at its faintest", text)
        self.assertTrue(core.known_mag_check(13.9, v)[0])

    def test_tolerance_follows_the_bands(self):
        self.assertTrue(core.known_mag_check(8.0, {"max": "10.6 I"})[0])      # B, U, I: 3 mag
        self.assertFalse(core.known_mag_check(7.5, {"max": "10.6 I"})[0])
        self.assertTrue(core.known_mag_check(9.2, {"max": "10.6 V"})[0])      # V-like: 1.5 mag
        self.assertFalse(core.known_mag_check(9.0, {"max": "10.6 V"})[0])
        self.assertTrue(core.known_mag_check(3.0, {"max": "6.0 K"})[0])       # infrared: not judged
        self.assertTrue(core.known_mag_check(13.0, {"max": "10.6 V"})[0])     # no faint limit: 1 more mag of room
        self.assertFalse(core.known_mag_check(13.2, {"max": "10.6 V"})[0])

    def test_scan_band_counts_too(self):
        """Fable R1 M3: an I-band scan of a red variable given in V: 3 mag allowed, and the words name I."""
        v = {"max": "14.0 V", "min": "14.6 V", "type": "EA"}
        self.assertFalse(core.known_mag_check(11.0, v, "V")[0])
        self.assertTrue(core.known_mag_check(11.0, v, "I")[0])
        self.assertTrue(core.known_mag_check(11.0, v, "SI")[0])
        ref = {"sep": 3.0, "side": "brighter", "text": "V 14.00 at its brightest"}
        self.assertIn("(i′ 11.00;", core.known_refused_why(ref, "S9", 11.0, "", "SI"))

    def test_red_long_period_variables_get_more_room(self):
        """Fable R1 m1: a Gaia LPV given in G reads V mags fainter."""
        lpv = {"max": "13.5 G", "min": "14.2 G", "type": "SR"}
        self.assertTrue(core.known_mag_check(16.0, lpv)[0])
        self.assertFalse(core.known_mag_check(16.0, dict(lpv, type="EA"))[0])
        self.assertFalse(core.known_mag_check(16.0, dict(lpv, type="MISC"))[0])     # not a Mira
        self.assertTrue(core.known_mag_check(16.0, dict(lpv, type="SRB:"))[0])
        self.assertTrue(core.known_mag_check(16.0, dict(lpv, type="M|SR"))[0])

    def test_band_spellings(self):
        """Fable R1 m2: primes and a plate number are the band itself; photographic is blue-like."""
        self.assertFalse(core.known_mag_check(9.0, {"max": "10.6 r'"})[0])
        self.assertFalse(core.known_mag_check(9.0, {"max": "10.6 R1"})[0])
        self.assertTrue(core.known_mag_check(8.0, {"max": "10.6 pg"})[0])

    def test_no_magnitude_means_no_check(self):
        self.assertTrue(core.known_mag_check(15.8, SIMBAD_TWIN)[0])
        self.assertTrue(core.known_mag_check(float("nan"), EW)[0])
        self.assertTrue(core.known_mag_check(None, EW)[0])
        self.assertTrue(core.known_mag_check(13.0, {"max": "6.0"})[0])       # Fable R1 m3: a band-less cached row

    def test_radius_from_the_seeing(self):
        self.assertAlmostEqual(core.known_match_radius(0.27, 11.0), 2.5 * 11.0 * 0.27)
        self.assertEqual(core.known_match_radius(0.27, 4.0), 4.0)             # never under 4"
        self.assertEqual(core.known_match_radius(0.27, 60.0), 8.0)            # never over 8"
        self.assertEqual(core.known_match_radius(0.27, None), 8.0)            # seeing unknown: as before
        self.assertEqual(core.known_match_radius(3.5, 2.0), 10.5)             # never under 3 px


class Matching(unittest.TestCase):
    def test_neighbor_is_refused_and_keeps_its_own_status(self):
        got = core.match_known_variables([S286], [15.80], [EW], 7.4)
        self.assertEqual(got["matches"], [None])
        ref = got["refused"][id(EW)]
        self.assertEqual(ref["star"], 0)
        self.assertAlmostEqual(ref["sep"], 5.4, places=1)
        self.assertEqual(ref["side"], "brighter")

    def test_the_variable_itself_is_matched_when_measured(self):
        got = core.match_known_variables([S286, EW_STAR], [15.80, 18.72], [EW], 7.4)
        self.assertEqual(got["matches"], [None, EW])
        self.assertEqual(got["refused"], {})                  # matched: nothing to explain

    def test_next_nearest_that_fits_is_taken(self):
        bright = {"name": "V1", "source": "VSX", "ra": EW["ra"], "dec": EW["dec"], "max": "15.6 V", "min": "16.0 V"}
        ra, dec = offset(EW["ra"], EW["dec"], 3.0)
        faint = dict(EW, ra=offset(ra, dec, 1.0)[0])           # the EW 1" away, V1 3" away
        got = core.match_known_variables([(ra, dec)], [15.8], [faint, bright], 7.4)
        self.assertIs(got["matches"][0], bright)
        self.assertIn(id(faint), got["refused"])

    def test_without_magnitudes_position_alone_as_before(self):
        got = core.match_known_variables([S286], None, [EW], 7.4)
        self.assertEqual(got["matches"], [EW])

    def test_saturated_star_is_matched_by_position(self):
        """Fable R1 m4: a clipped star reads fainter than it is: its magnitude is not judged."""
        v = {"name": "V2", "source": "VSX", "ra": EW["ra"], "dec": EW["dec"], "max": "9.0 V", "min": "9.4 V"}
        self.assertEqual(core.match_known_variables([EW_STAR], [12.0], [v], 7.4)["matches"], [None])
        self.assertEqual(core.match_known_variables([EW_STAR], [12.0], [v], 7.4, skip=[0])["matches"], [v])

    def test_merged_entry_with_simbad_is_judged_by_its_vsx_member(self):
        merged = core.merge_known_variables([dict(SIMBAD_TWIN), dict(EW)], 6.0)
        got = core.match_known_variables([S286], [15.8], merged, 7.4)
        self.assertEqual(got["matches"], [None])
        self.assertEqual(got["refused"][id(merged[0])]["side"], "brighter")

    def test_two_vsx_variables_merged_keep_both_known(self):
        """Fable R1 M4: two different variables inside the radius are merged; the star that fits either one is known."""
        other = {"name": "V3", "type": "RRAB", "source": "VSX", "desc": "", "ra": S286[0], "dec": S286[1],
                 "max": "15.6 V", "min": "16.4 V"}
        merged = core.merge_known_variables([dict(EW), other], 7.4)
        self.assertEqual(len(merged), 1)
        got = core.match_known_variables([S286, EW_STAR], [15.8, 18.72], merged, 7.4)
        # Fable R2 M1: both measured stars are known, each under its own name (the merged entry is split)
        self.assertEqual(got["matches"][0]["name"], "V3")
        self.assertEqual(got["matches"][1]["name"], EW["name"])
        self.assertEqual(got["split"][id(merged[0])], [got["matches"][0], got["matches"][1]])
        self.assertEqual(got["refused"], {})

    def test_one_entry_marks_one_star(self):
        """Fable R1 m9: a second star of like brightness nearby is not marked known too."""
        near2 = offset(EW["ra"], EW["dec"], -2.0)
        got = core.match_known_variables([near2, EW_STAR], [18.9, 18.72], [EW], 7.4)
        self.assertEqual(got["matches"], [None, EW])

    def test_refused_words(self):
        ref = {"sep": 5.4, "side": "brighter", "text": "r 18.80 at its brightest"}
        text = core.known_refused_why(ref, "S286", 15.80, "not measured: fainter than the brightest 800 stars the "
                                                         "scan measured (raise Most stars to measure), or not detected")
        self.assertTrue(text.startswith("not measured: S286, 5.4″ away, is a brighter star (V 15.80; this "
                                        "variable is r 18.80 at its brightest), so it was not taken for this one"),
                        text)
        self.assertIn("; the variable itself: fainter than the brightest 800 stars", text)
        self.assertNotIn("nan", core.known_refused_why(ref, "S286", None))
        self.assertNotIn("a another", core.known_refused_why({"sep": 1.0}, "S1", 12.0))


class InTheApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import tkinter as tk
            tk.Tk().destroy()
        except Exception:
            raise unittest.SkipTest("no display")
        import clearv_app as ca
        ca.LOG_FILE = os.path.join(tempfile.gettempdir(), "shobs_p_147.log")
        cls.ca = ca
        cls.app = ca.App()
        cls.app.set_mode("discovery")
        cls.app.update()

    @classmethod
    def tearDownClass(cls):
        cls.app.destroy()

    def _result(self, calibrated=True):
        n = 3
        return {"labels": ["S285", "S286", "S287"], "xy": [(100.0, 100.0), (200.0, 200.0), (300.0, 100.0)],
                "mag": np.array([14.0, 15.80, 16.5]), "calibrated": calibrated, "known": None, "vsx": None,
                "ref_path": "x.fits", "known_why": ([], (400, 400), 18.0, True, 800), "scan_band": "V",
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

    def test_scan_check_refuses_the_brighter_neighbor(self):
        """Fable R1 m10: the scan's own check (the block that crashed every scan in R1, S1)."""
        sol = {"scale": 0.27, "ra_deg": EW["ra"], "dec_deg": EW["dec"]}
        r = self._result()
        r["radec"] = [offset(EW["ra"], EW["dec"], -20.0), S286, offset(EW["ra"], EW["dec"], 25.0)]
        field = [dict(EW), dict(SIMBAD_TWIN)]
        with mock.patch.object(self.ca.core, "sky_to_pixel", return_value=(220.0, 200.0)):
            self.ca.App._scan_match_known(r, field, sol, 11.0, "V", ([], (400, 400), 18.0, True, 800))
        self.assertEqual(r["vsx"], [None, None, None])
        self.assertEqual(len(r["known"]), 1)                  # VSX + SIMBAD: one star
        why = r["known"][0]["why_not"]
        self.assertIn("not measured: S286, 5.4″ away, is a brighter star (V 15.80; this variable is r 18.80 at "
                      "its brightest)", why)
        self.assertIn("the variable itself: fainter than the brightest 800 stars", why)
        self.assertNotIn("why_not", field[0])                 # the field check's own entries are untouched

    def test_scan_check_matches_the_variable_itself(self):
        sol = {"scale": 0.27, "ra_deg": EW["ra"], "dec_deg": EW["dec"]}
        r = self._result()
        r["mag"] = np.array([14.0, 15.80, 18.72])
        r["radec"] = [offset(EW["ra"], EW["dec"], -20.0), S286, EW_STAR]
        with mock.patch.object(self.ca.core, "sky_to_pixel", return_value=(300.0, 100.0)):
            self.ca.App._scan_match_known(r, [dict(EW)], sol, 11.0, "V", ([], (400, 400), 18.0, True, 800))
        self.assertIsNone(r["vsx"][1])
        self.assertEqual(r["vsx"][2]["name"], EW["name"])

    def test_late_field_check_refuses_the_brighter_neighbor(self):
        r = self._result()
        self._refresh(r, [(220.0, 200.0, dict(EW))])          # 20 px = 5.4" from S286
        self.assertEqual(r["vsx"], [None, None, None])
        why = r["known"][0]["why_not"]
        self.assertIn("S286, 5.4″ away, is a brighter star (V 15.80; this variable is r 18.80 at its brightest)", why)
        self.assertIn("the variable itself: fainter than the brightest 800 stars", why)

    def test_late_field_check_judges_the_simbad_twin_with_its_vsx_entry(self):
        """Fable R1 S2: the SIMBAD entry (no magnitude) at the same spot tied S286 back to the variable."""
        r = self._result()
        self._refresh(r, [(220.0, 200.0, dict(EW)), (220.0, 200.0, dict(SIMBAD_TWIN))])
        self.assertEqual(r["vsx"], [None, None, None])

    def test_late_field_check_after_the_scans_own_refusal(self):
        r = self._result()
        r["known"] = [dict(EW, why_not="not measured: S286 …", refused_star=1)]
        r["vsx"] = [None, None, None]
        marks = [(220.0, 200.0, dict(EW)), (220.0, 200.0, dict(SIMBAD_TWIN))]
        self._refresh(r, marks)
        self.assertEqual(r["vsx"], [None, None, None])
        self.assertNotIn("why_not", marks[0][2])              # Fable R1 m5: no notes on the field check's entries

    def test_late_field_check_still_matches_by_position_when_instrumental(self):
        r = self._result(calibrated=False)
        v = dict(EW)
        self._refresh(r, [(220.0, 200.0, v)])
        self.assertEqual(r["vsx"][1]["name"], v["name"])     # a copy (Fable R1 m5): never the field check's own
        self.assertIsNot(r["vsx"][1], v)

    def test_a_stale_refusal_note_does_not_block_a_new_one(self):
        v = dict(EW, refused_star=2, why_not="old words")
        r = self._result()
        self._refresh(r, [(220.0, 200.0, v)])
        self.assertIn("S286", r["known"][0]["why_not"])
        self.assertEqual(r["known"][0]["refused_star"], 1)

    def test_known_variables_window_says_why(self):
        r = self._result()
        r.update({"jd": np.linspace(0, 1, 5), "light_curves": np.zeros((5, 3)), "expected": np.full(3, 0.01),
                  "n_good": np.full(3, 5), "frames": 5, "period_range": (0.02, 2.0), "near": [],
                  "watched": [], "near_sat": [], "names": [""] * 3, "radec": [(0, 0)] * 3,
                  "aperture": (6.0, 10.0, 15.0), "periods": {}, "suspect_by": {}})
        self._refresh(r, [(220.0, 200.0, dict(EW))])
        import tkinter as tk
        top = tk.Toplevel(self.app)
        try:
            view = self.ca.ScanView(top, self.app, r, on_close=top.destroy)
            w = self.ca.KnownVariablesWindow(view)
            rows = [w.tree.item(i, "values") for i in w.tree.get_children()]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0][3], "")                  # no scan star: S286 is not this variable
            self.assertIn("S286", rows[0][-1])
            self.assertNotIn("steady", rows[0][-1])
            w.win.destroy()
        finally:
            top.destroy()


if __name__ == "__main__":
    unittest.main()
