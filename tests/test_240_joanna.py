"""2.4.0 2.4.0 (Joanna Puszkarska's beta report, 5 Dec 2026): the light-curve CSV's in_fit column and the fit CSV's
pointer (#122), the robustness check marked inconclusive without a measured transit (#123), the photon-transfer
disagreement note and the remembered gain keyed on the telescope (#124), and the 10-min binned rms naming what it
rests on and the plot's bin width (#125)."""
import csv
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np  # noqa: E402
import matplotlib  # noqa: E402

matplotlib.use("Agg")

import photometry_core as core  # noqa: E402
import sky_gain as sg  # noqa: E402
import transit_core as tc  # noqa: E402
import transit_ui as tu  # noqa: E402

PLANET = tc.complete_planet({"period": 2.0, "t0": 2461000.70, "k": 0.1, "a_rs": 8.0, "b": 0.3, "teff": 5600})


def _night(n=200, seed=4, noise=0.002, depth=0.1):
    rng = np.random.default_rng(seed)
    t = 2461000.62 + np.arange(n) * 0.0008
    z = tc.separation(t, 2461000.70, 2.0, 8.0, 0.3)
    f = tc.occultation(z, depth, 0.45, 0.25) + rng.normal(0, noise, n)
    am = 1.2 + 40 * (t - t.mean()) ** 2
    return t, f, np.full(n, noise), am


# ---- #122 ---------------------------------------------------------------------------------------------------------
def _obs(k, night="JD2461000", flag=""):
    o = core.Obs(jd=2461000.6 + k * 0.001, mag=11.0 + 0.001 * k, merr=0.004, cmag=-4.9, kmag=-5.7, airmass=1.3,
                 path=f"/data/{night}/f{k:03d}.fits", exptime=60.0, flux_var=1.0, flux_comp=1.0, night=night,
                 filt="CV")
    o.flag = flag
    return o


class CurveCsvInFit(unittest.TestCase):
    def _read(self, path):
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        comments = [ln for ln in lines if ln.startswith("#")]
        rows = list(csv.DictReader([ln for ln in lines if not ln.startswith("#")]))
        return comments, rows

    def test_column_and_words(self):
        obs = [_obs(k) for k in range(6)] + [_obs(k, night="JD2461001") for k in range(2)]
        st = {"night": "JD2461000", "status": {obs[0].path: "yes", obs[1].path: "trimmed", obs[2].path: "outlier",
                                               obs[3].path: "yes"}}
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x_lightcurve.csv")
            with mock.patch.object(core, "frame_labels", lambda paths: {}), \
                    mock.patch.object(core, "frame_label", lambda path, labels: ""):
                core.write_curve_csv(p, obs, fit_status=st)
            comments, rows = self._read(p)
        self.assertTrue(comments[0].startswith("# Created"))
        self.assertEqual(comments[1], core.CURVE_CSV_IN_FIT_LINE)
        self.assertTrue(all(ord(c) < 128 for c in comments[1]))
        self.assertEqual(list(rows[0].keys())[-3:], ["frame", "in_fit", "comps_in_use"])   # after frame (#140 last)
        self.assertEqual([r["in_fit"] for r in rows], ["yes", "trimmed", "outlier", "yes", "no", "no", "", ""])

    def test_no_fit_blank_column(self):
        obs = [_obs(k) for k in range(3)]
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x_lightcurve.csv")
            with mock.patch.object(core, "frame_labels", lambda paths: {}), \
                    mock.patch.object(core, "frame_label", lambda path, labels: ""):
                core.write_curve_csv(p, obs)
            _c, rows = self._read(p)
        self.assertEqual([r["in_fit"] for r in rows], ["", "", ""])
        self.assertEqual(_c[1], core.CURVE_CSV_IN_FIT_BLANK)   # Fable N10: no transit words without a fit


class FrameFitStatus(unittest.TestCase):
    def _page(self, t_frames, result, report=None):
        pg = types.SimpleNamespace(result=result, report=report, FIT_STATUS_MATCH_DAYS=tu.TransitPage.FIT_STATUS_MATCH_DAYS,
                                   _fit_signature="sig", _signature=lambda: "sig")
        pg._status_src = {"night": "N1", "paths": [f"p{k}" for k in range(len(t_frames))], "t": np.asarray(t_frames)}
        return pg

    def test_words_from_the_result(self):
        t = 2461000.6 + np.arange(10) * 0.002
        r = {"t": t[[0, 1, 2, 3, 4, 7]], "trim": {"t": t[[8, 9]], "flagged_cut": {"t": t[[6]]}},
             "left_out": {"t": t[[5]]}}
        got = tu.TransitPage.frame_fit_status(self._page(t, r))
        self.assertEqual(got["night"], "N1")
        s = got["status"]
        self.assertEqual([s[f"p{k}"] for k in range(10)],
                         ["yes"] * 5 + ["outlier", "trimmed", "yes", "trimmed", "trimmed"])

    def test_a_flagged_frame_left_out_is_no(self):
        t = 2461000.6 + np.arange(5) * 0.002
        got = tu.TransitPage.frame_fit_status(self._page(t, {"t": t[:4]}))
        self.assertEqual(got["status"]["p4"], "no")

    def test_stale_fit_gives_none(self):
        t = 2461000.6 + np.arange(5) * 0.002
        r = {"t": t + 0.0005}   # the photometry changed since this fit
        self.assertIsNone(tu.TransitPage.frame_fit_status(self._page(t, r)))

    def test_photometry_changed_with_same_times_gives_none(self):
        """Fable S1: a rerun or catalog magnitudes keep the frame times; the signature tells."""
        t = 2461000.6 + np.arange(5) * 0.002
        pg = self._page(t, {"t": t})
        pg._signature = lambda: "other"
        self.assertIsNone(tu.TransitPage.frame_fit_status(pg))

    def test_report_fit_or_no_fit_gives_none(self):
        t = 2461000.6 + np.arange(5) * 0.002
        self.assertIsNone(tu.TransitPage.frame_fit_status(self._page(t, {"t": t}, report={"t": t})))
        self.assertIsNone(tu.TransitPage.frame_fit_status(self._page(t, None)))

    def test_fit_csv_names_the_light_curve(self):
        r = {"summary": {"tc": (2461000.7, 0.001)}, "planet": {"name": "T b"}}
        lines = tu.fit_csv_comments(r, {"filter": "CV"})
        rows = [ln for ln in lines if ln.startswith("# Rows:")]
        self.assertEqual(len(rows), 1)
        self.assertIn("in_fit column", rows[0])
        self.assertIn("_lightcurve.csv", rows[0])
        self.assertNotIn("outlier", rows[0])   # no such rows in this fit
        self.assertNotIn("trimmed", rows[0])
        r2 = dict(r, trim={"t": [1.0]}, left_out={"t": [2.0]})
        row2 = [ln for ln in tu.fit_csv_comments(r2, {"filter": "CV"}) if ln.startswith("# Rows:")][0]
        self.assertIn("flag 'trimmed'", row2)
        self.assertIn("flag 'trimmed outlier'", row2)
        # Fable S5: an opened report's fit CSV is saved alone: no light-curve CSV named
        row3 = [ln for ln in tu.fit_csv_comments(r, {"filter": "CV", "from_report": True}) if ln.startswith("# Rows:")][0]
        self.assertNotIn("_lightcurve.csv", row3)

    def test_strip_old_robustness_text(self):
        """Fable S3: a second press drops the first one's line, inconclusive form included."""
        for old in ("Robustness: depth ± 0.1 %", "Robustness (inconclusive, no transit measured): depth ± 0.1 %"):
            text = "✔ Done: Tc 1.0   " + old
            self.assertEqual(tu.re.split(r"\s*Robustness(?: \(inconclusive[^)]*\))?:", text)[0].rstrip(),
                             "✔ Done: Tc 1.0")


# ---- #123 ---------------------------------------------------------------------------------------------------------
class RobustnessInconclusive(unittest.TestCase):
    def test_no_transit_never_reads_as_a_pass_or_warns(self):
        t, f, e, am = _night(depth=0.0)
        rng = np.random.default_rng(2)
        # a comp that drifts: on a measured transit this would warn
        cm = np.column_stack([np.full(t.size, 10.0), np.full(t.size, 10.0),
                              10.0 - 0.02 * np.clip((t - 2461000.68) / 0.03, 0, 1) + rng.normal(0, 1e-4, t.size)])
        summary = {"depth": (0.001, 0.0002), "tc": (2461000.70, 0.0012)}
        rob = tc.robustness_check(t, f, e, am, PLANET, summary, (True, False, False), comp_mags=cm,
                                  comp_names=["A", "B", "C"], transit_measured=False)
        self.assertTrue(rob["inconclusive"])
        self.assertFalse([x for lv, x in rob["flags"] if lv == "warn"])
        self.assertIn("Inconclusive: no transit was measured", rob["note"])
        self.assertIn("Inconclusive", tc.robustness_text(rob, ascii_only=True))
        self.assertTrue(all(ord(c) < 128 for c in tc.robustness_text(rob, ascii_only=True)))
        # the same data with the transit measured: the old behaviour (a warning)
        rob2 = tc.robustness_check(t, f, e, am, PLANET, summary, (True, False, False), comp_mags=cm,
                                   comp_names=["A", "B", "C"])
        self.assertFalse(rob2["inconclusive"])
        self.assertNotIn("Inconclusive", rob2["note"])
        self.assertTrue([x for lv, x in rob2["flags"] if lv == "warn"])


# ---- #124 ---------------------------------------------------------------------------------------------------------
class PtcAgreement(unittest.TestCase):
    BASE = {"ok": True, "k": 33.6, "k_lo": 31.0, "k_hi": 36.5, "n_pairs": 20, "floor_var": 4.0,
            "floor_source": "darks", "ptc": {"ok": True, "g": 47.3, "g_err": 5.9, "range": 2.1}}

    def test_joanna_wasp35_disagrees(self):
        self.assertTrue(sg.ptc_disagrees(self.BASE))
        w = sg.ptc_words(self.BASE)
        self.assertIn("do not agree", w)
        self.assertIn("frame-pair value (33.6)", w)
        self.assertIn("safe side", w)   # the pairs' gain is the lower one: error bars on the large side

    def test_agreeing_or_ptc_floor_says_nothing(self):
        ok = dict(self.BASE, ptc={"ok": True, "g": 35.0, "g_err": 3.0, "range": 2.1})
        self.assertFalse(sg.ptc_disagrees(ok))
        self.assertNotIn("do not agree", sg.ptc_words(ok))
        self.assertFalse(sg.ptc_disagrees(dict(self.BASE, floor_source="ptc")))
        self.assertFalse(sg.ptc_disagrees(dict(self.BASE, ptc={"ok": False})))

    def test_higher_pair_gain_says_small(self):
        hi = dict(self.BASE, k=60.0, k_lo=58.0, k_hi=62.0)
        self.assertIn("a little small", sg.ptc_agreement_words(hi))


class RememberKeyTelescope(unittest.TestCase):
    MOBS = {"INSTRUME": "Main", "XBINNING": 2, "OBSERVAT": "Whipple Observatory"}

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = mock.patch.dict(os.environ, {"SHOBS_DATA_HOME": self.tmp})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_mobs_telescopes_are_not_pooled(self):
        cec, don = dict(self.MOBS, TELESCOP="Cecilia "), dict(self.MOBS, TELESCOP="Donald")
        self.assertNotEqual(sg.remember_key(cec), sg.remember_key(don))
        self.assertEqual(sg.remember_key(cec), sg.remember_key(dict(self.MOBS, TELESCOP="CECILIA")))   # Fable N8
        self.assertTrue(sg.remember(cec, 40.0, "2026-11-01", 20))
        self.assertIsNone(sg.recall(don))
        self.assertAlmostEqual(sg.recall(cec)["e_per_adu"], 40.0)

    def test_no_telescope_keeps_the_camera_id(self):
        head = {"INSTRUME": "ZWO ASI2600MM Pro", "GAIN": 100, "OFFSET": 50, "XBINNING": 1}
        self.assertEqual(sg.remember_key(head), "zwo-asi2600mm-pro__g100__o50__bin1")
        self.assertEqual(sg.remember_key({"TELESCOP": "Cecilia"}), "")   # no camera named: nothing kept

    def test_remembered_note_says_order_matters(self):
        head = {"INSTRUME": "Main", "TELESCOP": "Cecilia", "XBINNING": 1}
        setup = core.photon_noise_setup(head, 1, "MONO", "mono", None, True, False, 0.2, 500.0,
                                        remembered={"e_per_adu": 40.0, "nights": 3, "last": "2026-11-20"})
        self.assertEqual(setup.get("sky_method"), "remembered")
        self.assertIn("nights reduced before this one", setup["note"])


# ---- #125 ---------------------------------------------------------------------------------------------------------
class BinnedRmsWords(unittest.TestCase):
    def test_count_and_words(self):
        t = 2461000.6 + np.arange(12) * (6.0 / 1440)   # stacked pairs, 6 min apart, a short run
        n = tc.binned_rms_count(t, 10.0)
        self.assertLess(n, tc.BINNED_RMS_FEW)
        r = {"rms_bin10": 0.0092, "rms_bin10_n": n}
        w = tc.rms_bin10_words(r, 18.0)
        self.assertIn("0.920% per 10-min bin", w)
        self.assertIn(f"from only {n} bins", w)
        self.assertIn("plot bins 18 min", w)
        self.assertNotIn("plot bins", tc.rms_bin10_words(r, 10.0))
        self.assertEqual(tc.rms_bin10_words({}), "")

    def test_dense_night_no_few_bins_note(self):
        t = 2461000.6 + np.arange(200) * (1.0 / 1440)
        r = {"rms_bin10": 0.002, "rms_bin10_n": tc.binned_rms_count(t, 10.0)}
        self.assertNotIn("from only", tc.rms_bin10_words(r))

    def test_quality_line(self):
        r = {"rms": 0.0306, "rms_bin10": 0.0092, "rms_bin10_n": 5, "n_points": 25, "beta": 1.1, "rchi2": 1.0}
        q = tu.quality_text(r, 18.0)
        self.assertIn("per 10-min bin (AIJ convention; from only 5 bins; plot bins 18 min)", q)


if __name__ == "__main__":
    unittest.main()
