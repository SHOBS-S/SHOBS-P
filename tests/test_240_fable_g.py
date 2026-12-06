"""2.4.0 Fable review, G items (Gaia DR4), SHOBS-P parts.

G-2 / G-10 (John 6 Dec 2026, 18:58, after live tests on the S033 and HAT-P-32 b fields): a flagged star with no named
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
