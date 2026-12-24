"""2.4.0 independent code review of the Fable-findings build, R1 (core photometry and catalogs): one class per
finding fixed. Each test fails on build-240-fable @ 4a50e60."""
import os
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import photometry_core as core  # noqa: E402
import lookup_cache  # noqa: E402

try:
    from astropy.io import fits
except Exception:   # pragma: no cover
    fits = None


def _write(folder, name, img, header):
    os.makedirs(folder, exist_ok=True)
    p = os.path.join(folder, name)
    fits.PrimaryHDU(np.asarray(img, np.float32), fits.Header(header)).writeto(p)
    return p


@unittest.skipIf(fits is None, "astropy")
class R1_1_DependentMasterRebuilt(unittest.TestCase):
    """A dark saved on a bias that is rebuilt once (old batches) is rebuilt with it."""

    def _strip(self, root, keys=("SHSTACK",)):
        for dirpath, _d, files in os.walk(root):
            for f in files:
                if f.startswith("SHOBS-P_master"):
                    p = os.path.join(dirpath, f)
                    with fits.open(p, mode="update") as h:
                        for k in keys:
                            if k in h[0].header:
                                del h[0].header[k]
                    core.forget_header(p)

    def test_bias_then_dark_chain(self):
        rng = np.random.default_rng(1)
        with tempfile.TemporaryDirectory() as d:
            bias = [_write(os.path.join(d, "bias"), f"b{i}.fits", 500 + rng.normal(0, 5, (16, 16)), {"EXPTIME": 0.0})
                    for i in range(9)]
            dark = [_write(os.path.join(d, "dark"), f"d{i}.fits", 520 + rng.normal(0, 5, (16, 16)), {"EXPTIME": 60.0})
                    for i in range(8)]
            core.prepare_masters(bias, dark, [], 1, log=lambda *_: None, version="t")
            self._strip(d)   # both masters now look like an older SHOBS-P's
            logs = []
            core.prepare_masters(bias, dark, [], 1, log=logs.append, version="t")
            text = "\n".join(logs)
            self.assertIn("The saved master bias is not used: built with the older batch median", text)
            self.assertIn("The saved master dark is not used: built on the bias master that was just rebuilt", text)
            self.assertIn("Median-combining 8 dark frames", text)
            # and the next run reuses both
            logs.clear()
            core.prepare_masters(bias, dark, [], 1, log=logs.append, version="t")
            self.assertNotIn("Median-combining", "\n".join(logs))

    def test_method_reasons(self):
        self.assertTrue(core._method_changed("built with the older batch median (rebuilt once)"))
        self.assertTrue(core._method_changed("made before the sensor type was stamped (rebuilt once)"))
        self.assertFalse(core._method_changed("the raw frames changed"))
        self.assertFalse(core._method_changed("none saved yet"))
        self.assertIsNone(core._rebuild_reason_line("bias", "none saved yet"))


class R1_2_MergedPairKeepsUnreliable(unittest.TestCase):
    def _st(self, sid, ra, g, unreliable=False):
        st = {"auid": f"Gaia DR4 {sid}", "catalog": "Gaia DR4", "ra": ra, "dec": 20.0, "bright": g, "mag": g,
              "mags": {"V": g}, "band": "V",
              "gaia_var": {"flag": "NON_VARIABLE", "release": "DR4", "details": True}}
        if unreliable:
            st["gaia_unreliable_g"] = True
        return st

    def test_fainter_unreliable_member(self):
        a = self._st(1, 100.0, 11.0)
        b = self._st(2, 100.0 + 1.2 / 3600.0, 12.0, unreliable=True)
        self.assertEqual(core.gaia_gate(b)[0], "out")
        merged = core.merge_close_gaia_pairs([a, b])
        self.assertEqual(len(merged), 1)
        self.assertEqual(core.gaia_gate(merged[0])[0], "out")


class R1_4_StarPeakAtCenterKept(unittest.TestCase):
    @staticmethod
    def _integ(n, x0, y0, fwhm, peak):
        from scipy.special import erf
        s = fwhm / 2.3548

        def e(a, c):
            return (erf((a + 0.5 - c) / (s * 2 ** .5)) - erf((a - 0.5 - c) / (s * 2 ** .5))) / 2
        x = np.arange(n)
        g = np.outer(e(x, y0), e(x, x0))
        return 500 + peak * g / g.max()

    def test_undersampled_mono_star(self):
        img = self._integ(40, 20, 20, 0.8, 60000)
        st = core.Star("T", 20.0, 20.0)
        self.assertGreater(core.raw_peak_near(img, st, 4, 1), 60000)
        self.assertGreater(core.raw_peaks_many(img, [[20.0, 20.0]], 4, 1)[0], 60000)
        self.assertGreater(core.raw_peak_from_blocks(core.raw_block_max(img), st, 4, 1), 60000)

    def test_red_star_on_a_color_camera(self):
        img = self._integ(40, 20, 20, 2.0, 60000)
        m = np.full(img.shape, 0.03)
        m[::2, ::2] = 1.0   # red pixels; the others get 3 % (a red filter)
        img = 500 + (img - 500) * m
        st = core.Star("T", 9.75, 9.75)   # final-image position at total_bin 2
        self.assertGreater(core.raw_peak_near(img, st, 3, 2), 60000)
        self.assertGreater(core.raw_peak_from_blocks(core.raw_block_max(img), st, 3, 2), 60000)

    def test_hot_pixel_beside_still_lowered(self):
        img = self._integ(80, 40, 40, 5.0, 21000)
        img[43, 45] = 65535.0
        self.assertLess(core.raw_peak_near(img, core.Star("T", 40.0, 40.0), 8, 1), 30000)


class R1_5_FollowUps(unittest.TestCase):
    def test_extra_ids_capped_rescuable_first(self):
        d = core.GaiaVarDetails()
        for k in range(core.GAIA_EXTRA_MAX_IDS + 50):
            d[str(k)] = ("", 0.2)
        d["rescue"] = ("", 0.05)
        ids = core.gaia_var_extra_ids(d)
        self.assertEqual(len(ids), core.GAIA_EXTRA_MAX_IDS)
        self.assertEqual(ids[0], "rescue")

    def test_transit_table_does_not_hold_the_details(self):
        def table(fetch=True, timeout=15.0):
            if fetch:
                time.sleep(3)   # a slow table fetch
            return None
        body = b"source_id,phot_variable_best_class,iqr_mag_g_fov\n1,,0.2\n"
        with mock.patch.object(core, "_http_get", return_value=body), \
                mock.patch.object(core, "_ask_gaia_var_extra", lambda det, ids, t, url=None: None), \
                mock.patch.object(core, "gaia_transit_table", table):
            t0 = time.monotonic()
            job = core._start_gaia_var_details(10.0, 20.0, 0.3, 14.0, 20.0)
            det, _why = job.result(20.0)
            self.assertLess(time.monotonic() - t0, 2.5)
            self.assertIsNotNone(det)

    def test_failed_table_fetch_not_retried_at_once(self):
        saved = dict(core._GAIA_TRANSITS)
        core._GAIA_TRANSITS.clear()
        try:
            with mock.patch.object(core, "GAIA_TRANSITS_FILE", "/nonexistent/x.json"), \
                    mock.patch.object(core, "_http_post", side_effect=OSError("down")) as post:
                self.assertIsNone(core.gaia_transit_table(fetch=True))
                self.assertIsNone(core.gaia_transit_table(fetch=True))
                self.assertEqual(post.call_count, 1)
        finally:
            core._GAIA_TRANSITS.clear()
            core._GAIA_TRANSITS.update(saved)

    def test_expired_table_kept_until_a_new_one(self):
        saved = dict(core._GAIA_TRANSITS)
        core._GAIA_TRANSITS.clear()
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.json")
            import json
            with open(p, "w") as fh:
                json.dump({"created": 0, "rows": {"42": [3.1, 12.0]}}, fh)
            try:
                with mock.patch.object(core, "GAIA_TRANSITS_FILE", p), \
                        mock.patch.object(core, "_http_post", side_effect=OSError("down")):
                    self.assertEqual(core.gaia_transit_table(fetch=True), {"42": (3.1, 12.0)})
            finally:
                core._GAIA_TRANSITS.clear()
                core._GAIA_TRANSITS.update(saved)

    def test_slow_archive_leaves_no_time_for_the_mirror(self):
        def slow_main(*a, **k):
            raise TimeoutError("no answer")
        with mock.patch.object(core, "_gaia_esa_main", slow_main), \
                mock.patch.object(core, "GAIA_ESA_BUDGET_S", 0.0), \
                mock.patch.object(core, "gaia_dr4_mirror") as mirror:
            with self.assertRaises(TimeoutError):
                core._gaia_esa(10.0, 20.0, 0.3, "V", 14.0, 100, 25.0, "DR4")
            mirror.assert_not_called()


@unittest.skipIf(fits is None, "astropy")
class R1_7_ZeroSecondDark(unittest.TestCase):
    def test_no_division_by_zero(self):
        with tempfile.TemporaryDirectory() as d:
            paths = [_write(d, f"d{i}.fits", np.zeros((4, 4)), {"EXPTIME": e}) for i, e in enumerate((0, 60, 60, 60))]
            got, note = core.darks_at_exposure(paths, 60.0)
            self.assertEqual(len(got), 3)
            self.assertIn("the 3 at 60 s", note)


class R1_8_ZoneSigns(unittest.TestCase):
    def test_keys(self):
        k = lookup_cache.norm_key
        self.assertNotEqual(k("BD-30 2611"), k("BD 30 2611"))
        self.assertEqual(k("BD 30 2611"), k("BD+30 2611"))
        self.assertNotEqual(k("CD-30 1234"), k("CD 30 1234"))
        self.assertEqual(k("TrES-3 b"), k("tres 3b"))


class R1_9_ChosenMasterSensor(unittest.TestCase):
    def test_other_sensor_refused_at_bin2(self):
        saved = dict(core._SENSOR)
        try:
            core._SENSOR["mono"] = True
            errs, _w = core.master_mismatches({"SHBIN": 2, "SHSENSOR": "CFA"}, "flat", {}, (10, 10), (10, 10), 2)
            self.assertTrue(any("binned for a color sensor" in e for e in errs), errs)
            errs, _w = core.master_mismatches({"SHBIN": 1, "SHSENSOR": "CFA"}, "flat", {}, (10, 10), (10, 10), 1)
            self.assertEqual(errs, [])
        finally:
            core._SENSOR.clear()
            core._SENSOR.update(saved)


class R1_11_FrameTime(unittest.TestCase):
    def test_date_obs_still_wins_over_mjd_mid(self):
        h = {"DATE-OBS": "2026-11-05T03:00:00", "MJD-MID": 61000.0, "EXPTIME": 0.0}
        self.assertAlmostEqual(core.mid_jd(h), 2461349.625, places=5)

    def test_date_only_falls_through_to_mjd_obs(self):
        h = {"DATE-OBS": "2026-11-05", "MJD-OBS": 61349.125, "EXPTIME": 0.0}
        self.assertAlmostEqual(core.mid_jd(h), 61349.125 + 2400000.5, places=6)

    def test_mjd_mid_alone(self):
        self.assertAlmostEqual(core.mid_jd({"MJD-MID": 61349.0}), 2461349.5, places=6)


class R1_12_NightKeyNoCascade(unittest.TestCase):
    def test_next_evening_keeps_its_own_key(self):
        import clearv_app as ca
        app = types.SimpleNamespace(observations=[], log=lambda *a, **k: None,
                                    night_label=lambda n, **k: n,
                                    _lights_instrument=lambda: "", _stored_instrument=lambda n: "")   # #159
        app.night_key = lambda jd: f"JD{core.night_key_jd(jd, 150.0)}"   # eastern Australia, UT+10
        Obs = types.SimpleNamespace
        N = 2461000
        # an older SHOBS-P split night D: its evening half (20:00 local = 10:00 UT) under JD N and its morning half
        # (04:00 local = 18:00 UT) under JD N+1 (the JD day); both are night N now
        ev_d, morn_d = N + 0.9167, N + 1.25
        app.observations = [Obs(night=f"JD{N}", jd=ev_d), Obs(night=f"JD{N + 1}", jd=morn_d)]
        self.assertEqual(app.night_key(ev_d), app.night_key(morn_d))
        ev1 = ev_d + 1.0                  # the next evening: its own key JD N+1 is held by the old morning half
        k1 = ca.App._night_key_for(app, [Obs(jd=ev1)])
        self.assertEqual(k1, f"JD{N + 1}b")
        app.observations.append(Obs(night=k1, jd=ev1))
        for d in (1, 2, 3):   # every later evening keeps its own key: no cascade
            k = ca.App._night_key_for(app, [Obs(jd=ev1 + d)])
            self.assertEqual(k, app.night_key(ev1 + d))
            app.observations.append(Obs(night=k, jd=ev1 + d))
        # a second session of the displaced evening joins it
        self.assertEqual(ca.App._night_key_for(app, [Obs(jd=ev1 + 0.1)]), k1)

    def test_sky_gain_night_uses_the_site(self):
        import clearv_app as ca
        jd = 2461000.0 + 14 / 24   # 02:00 UT = evening in eastern Australia (+150°)
        self.assertEqual(ca._sky_gain_night(jd, 150.0), ca._sky_gain_night(jd + 0.4, 150.0))


class R1_14_FluxBenchGain(unittest.TestCase):
    def test_profile_lookup_and_channel(self):
        import clearv_app as ca
        rec = {"value": 0.8, "unit": "e/ADU", "sigma": None, "source": "measured", "n": None, "date": None,
               "conditions": None, "run": None}
        prof = {"values": {"gain_e_per_adu": rec}, "per_channel": {"G": {"gain_e_per_adu": dict(rec, value=0.75)}}}
        h = {"INSTRUME": "ZWO ASI2600MC Duo", "GAIN": 100, "OFFSET": 50, "XBINNING": 1}
        with mock.patch.object(ca, "flux_camera_profile", return_value=(prof, "")):
            self.assertEqual(ca.flux_bench_gain(h, "RGGB", "green")["e_per_adu"], 0.75)
            self.assertEqual(ca.flux_bench_gain(h, "MONO", "")["e_per_adu"], 0.8)
        for why in ("none", "newer", "damaged"):
            with mock.patch.object(ca, "flux_camera_profile", return_value=(None, why)):
                self.assertIsNone(ca.flux_bench_gain(h, "RGGB", "green"))
        bad = {"values": {"gain_e_per_adu": dict(rec, value=float("nan"))}}
        with mock.patch.object(ca, "flux_camera_profile", return_value=(bad, "")):
            self.assertIsNone(ca.flux_bench_gain(h, "MONO", ""))


if __name__ == "__main__":
    unittest.main()
