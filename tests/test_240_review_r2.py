"""2.4.0 independent code review of the Fable-findings build, R2 (transit, multi-night, variables): one class per
finding fixed (R2-1 and R2-2 are in test_240_fable_p.py beside P3-13 and P2-5)."""
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import photometry_core as core  # noqa: E402
import multinight as mn  # noqa: E402
import transit_core as tc  # noqa: E402


def _night(t, flux, filt="CV", err=0.002, path=None):
    return {"t": np.asarray(t, float), "flux": np.asarray(flux, float), "err": np.full(len(t), err),
            "filter": filt, "path": path, "source": path or filt}


class R2_4_SameData(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(3)
        self.t = 2461000.5 + np.arange(150) * 60 / 86400
        self.f1 = 1 + rng.normal(0, 0.002, 150)
        self.f2 = 1 + rng.normal(0, 0.002, 150)

    def test_other_filter_same_frames(self):
        self.assertFalse(mn.same_data(_night(self.t, self.f1, "TG"), _night(self.t, self.f2, "TR")))

    def test_second_observer_same_cadence(self):
        self.assertFalse(mn.same_data(_night(self.t, self.f1), _night(self.t + 10 / 86400, self.f2)))

    def test_same_data_still_same(self):
        a = _night(self.t, self.f1)
        b = _night(self.t[5:-5], self.f1[5:-5] * 1.3)   # a trimmed, renormalized copy
        self.assertTrue(mn.same_data(a, b))
        c = _night(self.t, self.f1 * (1 + 0.01 * (self.t - self.t[0])))   # a detrended copy (a smooth trend apart)
        self.assertTrue(mn.same_data(a, c))
        self.assertTrue(mn.same_data(_night(self.t, self.f1, path="x"), _night(self.t + 1, self.f2, path="x")))

    def test_no_n_by_m_matrix(self):
        big = 2461000.5 + np.arange(20000) * 2 / 86400
        idx, near = mn._nearest_within(big, big[::-1].copy(), 1 / 86400)
        self.assertTrue(near.all())


class R2_5_PageCutsEvenNone(unittest.TestCase):
    def test_page_without_trims_wins_over_old_csv(self):
        class V:
            def __init__(s, v):
                s.v = v

            def get(s):
                return s.v
        ra, dec, lat, lon = 100.0, 20.0, 35.3, -81.9

        def obs(jd, night):
            return core.Obs(jd=float(jd), mag=12.0, merr=0.003, cmag=-9.0, kmag=-8.0, airmass=1.2, path="f.fit",
                            exptime=30.0, flux_var=1.0, flux_comp=1.0, night=night, filt="CV")
        o = [obs(2461000.6 + k * 0.002, "JD2461000") for k in range(60)]
        with tempfile.TemporaryDirectory() as d:
            bjd = core.convert_times(np.array([x.jd for x in o]), "BJD_TDB", ra, dec, lat, lon)
            rows = ["BJD_TDB,rel_flux,rel_flux_err,model,residual,flag"] + [
                f"{t:.8f},1.0,0.003,1.0,0.0,{'trimmed' if k >= 50 else ''}" for k, t in enumerate(bjd)]
            csvp = os.path.join(d, "X-b_CV_01JAN2027_transit_fit.csv")
            with open(csvp, "w") as fh:
                fh.write("\n".join(rows) + "\n")
            page = type("P", (), {})()
            page.report, page.night, page._trims, page._left_out = None, V("JD2461000"), [], []
            app = type("A", (), {})()
            app.mode_key = app.series_mode = "transits"
            app.observations = o
            app._usable = lambda: o
            app.target_radec_deg = lambda: (ra, dec)
            app.lat, app.lon = V(str(lat)), V(str(lon))
            app._scint_setup = lambda: None
            app.planet_name = V("X b")
            app.night_label = lambda k, short=True: k
            app.transit_page = page
            app.reports_saved = {"JD2461000": [{"to": mn.FIT_CSV_KEY, "path": csvp}]}
            nights, _msgs = mn.nights_from_series(app)
            self.assertEqual(len(nights[0]["t"]), 60)
            page.night = V("JD2461999")   # the page shows another night: the CSV's cuts apply, dated
            nights, _msgs = mn.nights_from_series(app)
            self.assertEqual(len(nights[0]["t"]), 50)
            self.assertTrue(any("saved" in str(t) for _l, t in nights[0].get("notes", [])))


class R2_8_TimeSystems(unittest.TestCase):
    def test_plain_jd_is_not_bjd(self):
        self.assertEqual(tc.time_system_kind("JD")[0], "other")

    def test_tcb_composite_with_nothing_else_is_used_and_said(self):
        comp = (3.0, 1e-6, 2459000.5, 0.0005, "Ref A")
        rows = [{"pl_orbper": 3.0, "pl_orbpererr1": 1e-6, "pl_tranmid": 2459000.5, "pl_tranmiderr1": 0.0005,
                 "pl_refname": "Ref A", "pl_tsystemref": "BJD-TCB"}]
        with mock.patch.object(tc, "_nea_query", return_value=rows):
            best = tc.most_precise_ephemeris("X b", 2461000.0, comp)
        self.assertEqual(best["time_system"], "other")
        self.assertIn("another time system", tc.time_system_words("other"))

    def test_tcb_composite_gives_way_to_a_usable_row(self):
        comp = (3.0, 1e-7, 2459000.5, 0.0001, "Ref A")
        rows = [{"pl_orbper": 3.0, "pl_orbpererr1": 1e-7, "pl_tranmid": 2459000.5, "pl_tranmiderr1": 0.0001,
                 "pl_refname": "Ref A", "pl_tsystemref": "BJD-TCB"},
                {"pl_orbper": 3.0, "pl_orbpererr1": 2e-6, "pl_tranmid": 2459003.5, "pl_tranmiderr1": 0.001,
                 "pl_refname": "Ref B", "pl_tsystemref": "BJD-TDB"}]
        with mock.patch.object(tc, "_nea_query", return_value=rows):
            best = tc.most_precise_ephemeris("X b", 2461000.0, comp)
        self.assertEqual(best["reference"], "Ref B")


class R2_9_BoundFlagNotOrange(unittest.TestCase):
    def test_only_warning_flags_are_tagged(self):
        src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "multinight.py"),
                   encoding="utf-8").read()
        self.assertIn('tags=(("warn",) if str(flags[i]).startswith("⚠") else ())', src)
        self.assertFalse(mn.BOUND_FLAG.startswith("⚠"))


if __name__ == "__main__":
    unittest.main()
