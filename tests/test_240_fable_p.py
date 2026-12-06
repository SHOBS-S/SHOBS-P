"""2.4.0 Fable package review fixes (6 Dec 2026): SHOBS-P findings. One test class per finding id."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np                # noqa: E402
import photometry_core as core    # noqa: E402


def _fits(path, data, extra=None):
    from astropy.io import fits
    hdu = fits.PrimaryHDU(np.asarray(data, dtype=np.float32))
    hdu.header["IMAGETYP"] = "DARK"
    hdu.header["DATE-OBS"] = "2026-12-01T03:00:00"
    hdu.header["EXPTIME"] = 10.0
    for k, v in (extra or {}).items():
        hdu.header[k] = v
    hdu.writeto(path, overwrite=True)


class P1_1_EqualBatches(unittest.TestCase):
    def _stack(self, n, hit_index):
        rng = np.random.default_rng(1)
        with tempfile.TemporaryDirectory() as d:
            paths = []
            for i in range(n):
                img = 1000 + rng.normal(0, 10, (8, 8))
                if i == hit_index:
                    img[3, 3] += 5000
                p = os.path.join(d, f"f{i:02d}.fits")
                _fits(p, img)
                paths.append(p)
            return core.median_stack(paths)

    def test_hit_in_last_frame_rejected(self):
        for n in (9, 10, 11, 12, 15, 17, 23):
            out = self._stack(n, n - 1)
            self.assertLess(abs(out[3, 3] - 1000), 60, f"{n} frames: {out[3, 3]}")

    def test_old_batch_master_rebuilt_once(self):
        self.assertTrue(core._old_batches({"NFRAMES": 9}))
        self.assertTrue(core._old_batches({"NFRAMES": 15}))
        self.assertFalse(core._old_batches({"NFRAMES": 16}))
        self.assertFalse(core._old_batches({"NFRAMES": 8}))
        self.assertFalse(core._old_batches({"NFRAMES": 9, "SHSTACK": 2}))


class P1_2_SensorStamp(unittest.TestCase):
    def tearDown(self):
        core._SENSOR["mono"] = False

    def test_master_refused_after_sensor_change_at_bin2(self):
        with tempfile.TemporaryDirectory() as d:
            paths = []
            for i in range(3):
                p = os.path.join(d, f"d{i}.fits")
                _fits(p, np.full((16, 16), 100.0 + i))
                paths.append(p)
            core._SENSOR["mono"] = False
            data = core.median_stack(paths, binning=2)
            path = core.master_path(paths, "dark", 2, 10.0)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            core.write_master(path, data, core._master_cards("dark", 2, paths, [core.read_header(p) for p in paths],
                                                              "test", {}))
            found, _ = core.find_saved_master(paths, "dark", 2, {}, 10.0)
            self.assertEqual(found, path)
            core._SENSOR["mono"] = True
            found, why = core.find_saved_master(paths, "dark", 2, {}, 10.0)
            self.assertIsNone(found)
            self.assertIn("colour sensor", why)


class P1_3_NightKey(unittest.TestCase):
    def test_same_key_as_before_for_evening_starts(self):
        # 20:00 local at -82, -120, -111, 0, +150, +175: old key floor(jd) is kept
        for lon in (-82, -120, -111, 0, 150, 175, -155):
            for evening_local_h in (18.5, 20.0, 22.5):
                jd = 2461000.5 + (evening_local_h - lon / 15.0) / 24.0   # UT of that local time on one date
                ref = 2461000.5 + (18.0 - lon / 15.0) / 24.0
                if np.floor(ref) == np.floor(jd):   # no 12:00 UT between 18:00 local and the start
                    self.assertEqual(core.night_key_jd(jd, lon), int(np.floor(jd)), (lon, evening_local_h))

    def test_california_morning_and_next_evening_differ(self):
        lon = -120.0
        morning = 2461000.0 + 0.5 / 24   # 12:30 UT = 04:30 PST
        evening = 2461000.0 + 15.0 / 24  # 03:00 UT next day = 19:00 PST
        self.assertNotEqual(core.night_key_jd(morning, lon), core.night_key_jd(evening, lon))

    def test_australia_two_nights_differ_one_night_one_key(self):
        lon = 150.0
        n1 = 2461000.0 + (22.5 - 10) / 24 - 0.5     # 22:30 local
        n2 = n1 + 1 - 1.0 / 24                      # 21:30 local next night
        self.assertNotEqual(core.night_key_jd(n1, lon), core.night_key_jd(n2, lon))
        self.assertEqual(core.night_key_jd(n1, lon), core.night_key_jd(n1 + 7.0 / 24, lon))   # 05:30 next morning


class P1_3_OnskyNight(unittest.TestCase):
    def test_night_of_follows_site(self):
        import onsky_log
        jd = 2461000.5 + (21.0 - 10) / 24   # 21:00 local at +150
        late = jd + 6.0 / 24                # 03:00 local, same night
        self.assertEqual(onsky_log.night_of(jd, 150), onsky_log.night_of(late, 150))
        self.assertEqual(onsky_log.night_of(jd), onsky_log.night_of(jd, 0))


class P1_4_SignedKey(unittest.TestCase):
    def test_signs_kept(self):
        import lookup_cache as lc
        self.assertNotEqual(lc.norm_key("BD+30 2611"), lc.norm_key("BD-30 2611"))
        self.assertNotEqual(lc.norm_key("APASS J024812.2+505255"), lc.norm_key("APASS J024812.2-505255"))
        self.assertEqual(lc.norm_key("TrES-3 b"), lc.norm_key("tres 3b"))
        self.assertEqual(lc.norm_key("WASP-43 b"), "wasp43b")


class P1_12_FrameTimes(unittest.TestCase):
    def test_mjd_obs_only(self):
        jd = core.mid_jd({"MJD-OBS": 61000.25, "EXPTIME": 60.0})
        self.assertAlmostEqual(jd, 2461000.75 + 30 / 86400.0, places=8)

    def test_old_style_date(self):
        jd = core.mid_jd({"DATE-OBS": "05/11/96", "TIME-OBS": "03:00:00", "EXPTIME": 0.0})
        self.assertAlmostEqual(jd, core.mid_jd({"DATE-OBS": "1996-11-05T03:00:00", "EXPTIME": 0.0}), places=8)

    def test_plain_error(self):
        with self.assertRaises(ValueError) as cm:
            core.mid_jd({"DATE-OBS": "yesterdayT10"})
        self.assertIn("is not a date and time SHOBS-P can read", str(cm.exception))

    def test_has_exptime(self):
        self.assertTrue(core.has_exptime({"EXPTIME": 30}))
        self.assertFalse(core.has_exptime({}))


class P1_13_Chapter23Rows(unittest.TestCase):
    def test_new_rows_match(self):
        import findings
        hints = findings.load_hints()
        for text in ("⚠ 12 frames skipped (unreadable files: frames 3–14).",
                     "⚠ Settings file not written: [Errno 13] Permission denied",
                     "✖ Target: the search on the next frames stopped (no stars); click the target by hand.",
                     "⚠ light_001.fits has no exposure time (EXPTIME): it is taken as 1 s, so the frame's mid-time "
                     "is its start + 0.5 s and the magnitudes are per second of that."):
            self.assertTrue(findings.match_hint(text, hints), text)


class P1b_1_MeasuredGainFollowsFlat(unittest.TestCase):
    def test_map_from_flat(self):
        flat = np.ones((40, 40), dtype=np.float32)
        flat[:, :10] = 0.8   # a darker edge
        k = core.measured_electrons(2.0, 1, core.MONO, "", flat)
        self.assertEqual(np.shape(k), (40, 40))
        self.assertAlmostEqual(float(np.median(k[15:25, 15:25])), 2.0, places=3)
        self.assertAlmostEqual(float(k[20, 2]), 1.6, places=3)   # fewer electrons per unit where the flat was weak
        self.assertEqual(core.measured_electrons(2.0, 1, core.MONO, "", None), 2.0)


class P1b_3_MixedDarks(unittest.TestCase):
    def test_lights_exposure_group(self):
        with tempfile.TemporaryDirectory() as d:
            paths = []
            for i, e in enumerate([60, 60, 60, 120, 120, 120, 120]):
                p = os.path.join(d, f"d{i}.fits")
                _fits(p, np.zeros((4, 4)), {"EXPTIME": float(e)})
                core.forget_header(p)
                paths.append(p)
            got, note = core.darks_at_exposure(paths, 60.0)
            self.assertEqual(len(got), 3)
            self.assertIn("the 3 at 60 s (the lights' exposure)", note)
            got, note = core.darks_at_exposure(paths, None)
            self.assertEqual(len(got), 4)
            got, note = core.darks_at_exposure(paths[:3], 60.0)
            self.assertEqual((len(got), note), (3, ""))


if __name__ == "__main__":
    unittest.main()
