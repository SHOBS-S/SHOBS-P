"""2.4.0 Fable package review fixes (6 Dec 2026): SHOBS-P findings. One test class per finding id."""
import math
import os
import sys
import tempfile
import unittest
from unittest import mock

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
            self.assertIn("color sensor", why)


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



def _tan_field(dec0, n=400, w=1600, h=1100, scale=1.06, angle=23.0, seed=4):
    """Stars put on a frame by an exact tangent-plane projection (rotated, scale arcsec/px), the field centered on
    (ra0, dec0). Returns catalog stars and their true pixel positions."""
    rng = np.random.default_rng(seed)
    ra0 = 330.0
    x = rng.uniform(5, w - 5, n)
    y = rng.uniform(5, h - 5, n)
    cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
    th = np.radians(angle)
    dx, dy = x - cx, y - cy
    # pixel -> (east, north) arcsec, inverse of place_stars' x = tx - e ct - n st, y = ty + e st - n ct
    e = (-dx * np.cos(th) + dy * np.sin(th)) * scale
    nn = (-dx * np.sin(th) - dy * np.cos(th)) * scale
    ra, dec = core.std_to_sky(e, nn, ra0, dec0)
    mags = rng.uniform(8, 15, n)
    stars = [{"ra": float(r), "dec": float(d), "mag": float(m), "bright": float(m)} for r, d, m in zip(ra, dec, mags)]
    order = np.argsort(mags)
    return ra0, stars, x, y, order


class P1c_1_TangentPlane(unittest.TestCase):
    def test_std_coords_round_trip(self):
        for dec0 in (-80.0, -30.0, 0.0, 57.0, 85.0):
            xi = np.array([-3600.0, 0.0, 1234.5, 7000.0])
            eta = np.array([2000.0, -4000.0, 0.0, 5555.0])
            ra, dec = core.std_to_sky(xi, eta, 359.5, dec0)
            x2, e2 = core.std_coords(ra, dec, 359.5, dec0)
            self.assertLess(np.max(np.abs(x2 - xi)), 1e-6)
            self.assertLess(np.max(np.abs(e2 - eta)), 1e-6)

    def test_solve_and_place_high_dec(self):
        for dec0 in (57.0, 75.0, 85.0):
            ra0, stars, x, y, order = _tan_field(dec0)
            sources = [(float(x[i]), float(y[i])) for i in order]
            sol = core.solve_field(sources, stars, ra0, dec0, 1.06, tolerance_px=3.0)
            self.assertIsNotNone(sol, dec0)
            self.assertGreaterEqual(sol["hits"], 40, dec0)
            placed = core.place_stars(stars, sol, sol["target_xy"], ra0, dec0, 1.06)
            err = np.array([np.hypot(px - x[i], py - y[i]) for i, (px, py, _s) in enumerate(placed)])
            self.assertLess(err.max(), 0.5, f"Dec {dec0}: max {err.max():.2f} px")
            solution = {"angle": sol["angle"], "mirrored": sol["mirrored"], "scale_factor": sol["scale_factor"],
                        "target_xy": sol["target_xy"], "scale": 1.06, "ra_deg": ra0, "dec_deg": dec0}
            for i in (0, 50, 399):
                r, d = core.pixel_to_sky(x[i], y[i], solution)
                self.assertLess(core.sky_separation_arcsec(r, d, stars[i]["ra"], stars[i]["dec"]), 0.5)

    def test_header_wcs_route(self):
        dec0 = 70.0
        ra0, stars, x, y, order = _tan_field(dec0, scale=2.5, w=2000, h=1300)
        th = np.radians(23.0)
        s = 2.5 / 3600.0
        # The image's mapping as a FITS TAN solution (pixel y down = +v); CD from place_stars' convention.
        cd = np.array([[-np.cos(th) * s, np.sin(th) * s], [-np.sin(th) * s, -np.cos(th) * s]])
        wcs = {"crpix": [(2000 - 1) / 2.0 + 3.0, (1300 - 1) / 2.0 - 2.0], "crval": [ra0, dec0], "cd": cd,
               "cd_inv": np.linalg.inv(cd), "a": {}, "b": {}, "ap": {}, "bp": {}}
        # Frame shifted 3, -2 px from the header (the median shift absorbs it).
        sources = [(float(x[i]) + 3.0, float(y[i]) - 2.0) for i in order]
        sol = core.wcs_solve(wcs, 1.0, sources, stars, ra0 + 0.01, dec0 - 0.01, 2.5, (1300, 2000))
        self.assertIsNotNone(sol)
        self.assertIn("wcs", sol)
        placed = core.place_stars(stars, sol, sol["target_xy"], ra0 + 0.01, dec0 - 0.01, 2.5)
        err = np.array([np.hypot(px - (x[i] + 3.0), py - (y[i] - 2.0)) for i, (px, py, _s) in enumerate(placed)])
        self.assertLess(err.max(), 0.2)
        solution = {"angle": sol["angle"], "mirrored": sol["mirrored"], "scale_factor": sol["scale_factor"],
                    "target_xy": sol["target_xy"], "scale": 2.5, "ra_deg": ra0 + 0.01, "dec_deg": dec0 - 0.01,
                    **{k: sol[k] for k in ("wcs", "wcs_factor", "wcs_shift", "wcs_ref")}}
        r, d = core.pixel_to_sky(x[7] + 3.0, y[7] - 2.0, solution)
        self.assertLess(core.sky_separation_arcsec(r, d, stars[7]["ra"], stars[7]["dec"]), 0.3)
        px, py = core.sky_to_pixel(stars[7]["ra"], stars[7]["dec"], solution)
        self.assertLess(np.hypot(px - x[7] - 3.0, py - y[7] + 2.0), 0.2)


class P1c_2_LatticeSky(unittest.TestCase):
    def test_whole_numbers_follow_the_true_level(self):
        rng = np.random.default_rng(3)
        errs = []
        for _ in range(300):
            lvl = 100 + rng.uniform(0, 1)
            img = np.round(lvl + rng.normal(0, 1.0, (40, 40)))
            errs.append(core.measure_aperture(img, 20, 20, 4, 10, 16)["sky"] - lvl)
        self.assertLess(np.sqrt(np.mean(np.square(errs))), 0.09)   # was ~0.29 with the plain median
        self.assertLess(abs(np.mean(errs)), 0.02)
        net, sky = core.measure_many(img, np.array([[20.0, 20.0]]), 4, 10, 16)
        self.assertAlmostEqual(float(sky[0]), core.measure_aperture(img, 20, 20, 4, 10, 16)["sky"], places=9)

    def test_continuous_frames_unchanged(self):
        from astropy.stats import SigmaClip
        from photutils.aperture import ApertureStats, CircularAnnulus
        rng = np.random.default_rng(5)
        img = 100.3 + rng.normal(0, 2.0, (40, 40))
        self.assertFalse(core._on_lattice(img))
        st = ApertureStats(img, CircularAnnulus((20, 20), 10, 16), sigma_clip=SigmaClip(sigma=3.0, maxiters=10))
        self.assertEqual(core.measure_aperture(img, 20, 20, 4, 10, 16)["sky"], float(st.median))

    def test_grouped_median(self):
        self.assertEqual(core.grouped_median([1.0, 2.0, 3.0]), 2.0)
        self.assertAlmostEqual(core.grouped_median([1, 1, 2, 2, 2, 3]), 2.0 - 0.5 + (3 - 2) / 3)
        self.assertAlmostEqual(core.grouped_median([0, 16, 16, 32]), 16.0)


class P1c_3_HotPixelPeak(unittest.TestCase):
    def _frame(self, hot_at=None, star_peak=21000.0, fwhm=5.0):
        yy, xx = np.mgrid[0:80, 0:80]
        sig = fwhm / 2.3548
        img = 500.0 + star_peak * np.exp(-((xx - 40) ** 2 + (yy - 40) ** 2) / (2 * sig ** 2))
        img = np.round(img + np.random.default_rng(2).normal(0, 5, img.shape))
        if hot_at is not None:
            img[hot_at[1], hot_at[0]] = 65535.0
        return img

    def test_hot_pixel_beside_star_not_the_peak(self):
        st = core.Star("T", 40.0, 40.0)
        for hot in ((45, 43), (48, 48)):   # 5.8 and 11.3 px away
            img = self._frame(hot)
            pk = core.raw_peak_near(img, st, 8, 1)
            self.assertLess(pk, 30000, hot)
            self.assertLess(core.raw_peaks_many(img, [[40.0, 40.0]], 8, 1)[0], 30000)
            blocks = core.raw_block_max(img)
            self.assertLess(core.raw_peak_from_blocks(blocks, st, 8, 1), 30000)

    def test_clipped_star_keeps_its_peak(self):
        img = np.minimum(self._frame(None, star_peak=200000.0), 65535.0)
        self.assertEqual(core.raw_peak_near(img, core.Star("T", 40.0, 40.0), 8, 1), 65535.0)

    def test_star_peak_kept_on_a_bayer_like_sampling(self):
        img = self._frame(None, star_peak=40000.0, fwhm=2.6)
        pk = core.raw_peak_near(img, core.Star("T", 19.75, 19.75), 4, 2)
        self.assertGreater(pk, 0.95 * np.max(img))


class P1c_4_DeadPixelInAperture(unittest.TestCase):
    def _star(self, cx=30.0, w=60):
        yy, xx = np.mgrid[0:60, 0:w]
        sig = 3.5 / 2.3548
        return 100.0 + 50000.0 / (2 * np.pi * sig ** 2) * np.exp(-((xx - cx) ** 2 + (yy - 30) ** 2) / (2 * sig ** 2))

    def test_filled_and_counted(self):
        img = self._star()
        ref = core.measure_aperture(img, 30, 30, 6, 10, 16)["flux"]
        for dx in (4, 2):
            bad = img.copy()
            bad[30, 30 + dx] = np.nan
            m = core.measure_aperture(bad, 30, 30, 6, 10, 16)
            self.assertEqual(m["dead_filled"], 1)
            self.assertLess(abs(-2.5 * np.log10(m["flux"] / ref)), 0.006, dx)   # was +13 / +43 mmag
            self.assertTrue(np.isnan(bad[30, 30 + dx]))   # the caller's image is not changed
            net, _sky = core.measure_many(bad, np.array([[30.0, 30.0]]), 6, 10, 16)
            self.assertAlmostEqual(float(net[0]), m["flux"], places=6)

    def test_reduce_frame_records_it(self):
        img = self._star(30.0, 110) + self._star(70.0, 110) - 100.0
        img[30, 32] = np.nan
        hdr = {"EXPTIME": 10.0, "DATE-OBS": "2026-12-01T03:00:00"}
        obs = core.reduce_frame(img, hdr, core.Star("T", 30.0, 30.0), [core.Star("C", 70.0, 30.0, 10.0)], None,
                                6, 10, 16)
        self.assertEqual(obs.dead_px.get("t"), 1)
        self.assertNotIn("c", obs.dead_px)


class P1c_5_SpareJumpLimit(unittest.TestCase):
    def test_spare_stays_put_like_a_comp(self):
        rng = np.random.default_rng(9)
        yy, xx = np.mgrid[0:160, 0:160]
        img = 100.0 + rng.normal(0, 5, (160, 160))
        img += 30000.0 * np.exp(-((xx - 89) ** 2 + (yy - 80) ** 2) / (2 * 1.5 ** 2))   # neighbor 9 px away
        star = core.Star("S", 80.0, 80.0)
        aligned = core.channel_inst_mags(img, [star], 8, 12, 18, 10.0)
        free = core.channel_inst_mags(img, [star], 8, 12, 18, 10.0, aligned=False)
        here = core.inst_mag(core.measure_aperture(img, 80.0, 80.0, 8, 12, 18)["flux"], 10.0)
        self.assertAlmostEqual(float(aligned[0]), float(here), places=6)
        self.assertLess(float(free[0]), float(aligned[0]) - 0.3)   # unaligned frames still follow the centring


class P1c_6_LookupSentence(unittest.TestCase):
    def _run(self, simbad_exc, vsx_exc):
        from unittest import mock

        def raise_(e):
            def f(_name):
                raise e
            return f
        with mock.patch.object(core, "_lookup_simbad", raise_(simbad_exc)), \
                mock.patch.object(core, "_lookup_vsx", raise_(vsx_exc)), \
                mock.patch.object(core, "planet_name_fallbacks", lambda n: []):
            with self.assertRaises(core.TargetLookupFailed) as cm:
                core.lookup_target("XY Zzz")
        return cm.exception

    def test_unknown_and_silent(self):
        e = self._run(ValueError("SIMBAD has no object called XY Zzz"), ConnectionError("VSX did not answer (timed out)"))
        self.assertEqual(str(e), "SIMBAD does not know XY Zzz; VSX did not answer: check the spelling, or type RA/Dec "
                                 "(or Look up again).")
        self.assertFalse(e.no_answer)
        self.assertEqual(e.said, "SIMBAD does not know XY Zzz; VSX did not answer")
        self.assertNotIn("\n", str(e))

    def test_both_unknown(self):
        e = self._run(ValueError("SIMBAD has no object called XY Zzz"), ValueError("VSX has no object called XY Zzz"))
        self.assertEqual(str(e), "SIMBAD and VSX do not know XY Zzz: check the spelling, or type RA/Dec.")

    def test_both_silent(self):
        e = self._run(ConnectionError("SIMBAD did not answer.\nhttps://simbad... : timed out"),
                      ConnectionError("VSX did not answer (timed out)"))
        self.assertTrue(e.no_answer)
        self.assertEqual(str(e), "SIMBAD and VSX did not answer: type RA/Dec, or Look up again.")
        self.assertNotIn("http", str(e))


class P1c_7_MagnitudeBox(unittest.TestCase):
    def test_mag_float(self):
        import clearv_app as ca
        self.assertEqual(ca.mag_float("12,35"), 12.35)
        self.assertEqual(ca.mag_float(" 9.8 "), 9.8)
        for bad in ("12.3x", "1,2,3", "nan", ""):
            with self.assertRaises(ValueError):
                ca.mag_float(bad)

    def test_star_names_the_box(self):
        import clearv_app as ca
        fake = type("F", (), {})()
        st = ca.App._star(fake, "TYC 1", (10.0, 10.0), "12,35", True, "Comp 3 magnitude")
        self.assertEqual(st.catalog_mag, 12.35)
        with self.assertRaises(ValueError) as cm:
            ca.App._star(fake, "TYC 1", (10.0, 10.0), "12.3x", True, "Comp 3 magnitude")
        self.assertIn("Comp 3 magnitude", str(cm.exception))
        self.assertNotIn("RA and Dec", str(cm.exception))


class P1c_PassingItems(unittest.TestCase):
    def test_ra_hours_told_apart_by_objctra(self):
        self.assertAlmostEqual(core.header_pointing({"RA": 23.2302, "DEC": 57.17, "OBJCTRA": "23 13 48.7"})[0],
                               348.453, places=2)
        self.assertAlmostEqual(core.header_pointing({"RA": 20.0, "DEC": 10.0, "OBJCTRA": "01 20 00"})[0], 20.0)
        self.assertAlmostEqual(core.header_pointing({"RA": 20.0, "DEC": 10.0})[0], 20.0)

    def test_series_reads_null_as_nan(self):
        raw = {"jd": 2461000.5, "mag": None, "merr": None, "cmag": None, "fwhm": None, "sky": None, "peak": None}
        o = core.obs_from_dict(raw)
        self.assertTrue(np.isnan(o.mag) and np.isnan(o.merr) and np.isnan(o.fwhm))

    def test_lookup_position_is_current_epoch_during_a_solve(self):
        from astropy.time import Time
        old = core.PM_EPOCH_YEAR
        try:
            core.PM_EPOCH_YEAR = 2015.0
            ra, dec = core._apply_pm(10.0, 10.0, 1000.0, 1000.0, Time.now().decimalyear)
            ra2, dec2 = core._apply_pm(10.0, 10.0, 1000.0, 1000.0)
            self.assertGreater(dec - dec2, 1000.0 * 10 / 3.6e6)
        finally:
            core.PM_EPOCH_YEAR = old


_SHOBS_REPORT = """#TYPE=EXOPLANET
#OBSCODE=JABA
#SOFTWARE=SHOBS-P 2.4.0
#DELIM=,
#DATE_TYPE=BJD_TDB
#OBSDATE=19-10-2026
#STAR_NAME=HAT-P-32
#EXOPLANET_NAME=HAT-P-32 b
#NOTES=SHOBS-P: ERR is each point's measured error x 1.734, scaled to the scatter and the red noise (raw reduced chi-square 2.10, red-noise beta 1.20)
#DETREND_PARAMETERS=
#MEASUREMENT_TYPE=Rnflux
#FILTER=CV
#PRIORS=Period=2.150008000 +/- 0.000001000,Rp/R*=0.1508,a/R*=6.050 +/- 0.180,b=0.140 +/- 0.050,ecc=0,u1=0.420 +/- 0.100,u2=0.230 +/- 0.100
#RESULTS=Tc=2461333.61000 +/- 0.00030,Rp/R*=0.1500 +/- 0.0020
#DATE,DIFF,ERR
2461333.50000,1.00000,0.003468
2461333.51000,0.99900,0.003468
2461333.52000,1.00100,0.003468
"""


class P2_1_2_ReportAndCsvErrors(unittest.TestCase):
    def test_report_priors_and_scale(self):
        import transit_core as tc
        rep = tc.parse_exoplanet_report(_SHOBS_REPORT)
        self.assertAlmostEqual(tc.report_error_scale(rep["header"]), 1.734)
        pl = tc.planet_from_report(rep)
        sp = pl["saved_priors"]
        self.assertEqual(sp["priors"], {"a_rs": (6.05, 0.18), "b": (0.14, 0.05)})
        self.assertEqual(sp["ld"], (0.42, 0.23, 0.1))
        self.assertAlmostEqual(pl["b"], 0.14)
        self.assertEqual(tc.prepare_priors(pl), {"a_rs": (6.05, 0.18), "b": (0.14, 0.05)})
        other = tc.parse_exoplanet_report(_SHOBS_REPORT.replace("#SOFTWARE=SHOBS-P 2.4.0", "#SOFTWARE=EXOTIC 4.3"))
        self.assertIsNone(tc.report_error_scale(other["header"]))
        self.assertNotIn("saved_priors", tc.planet_from_report(other))

    def test_multinight_report_err_raw(self):
        import multinight as mn
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "r.txt")
            with open(p, "w") as fh:
                fh.write(_SHOBS_REPORT)
            n = mn.load_report(p)
        self.assertTrue(np.allclose(n["err_raw"] * 1.734, n["err"]))
        self.assertIs(mn.choice_err(n), n["err_raw"])

    def test_fit_csv_raw_column(self):
        import multinight as mn
        rows = ["BJD_TDB,rel_flux,rel_flux_err,model,residual,flag,airmass,segment,rel_flux_err_raw"]
        for i in range(30):
            rows.append(f"{2461333.5 + i * 0.005:.6f},1.0,0.004,1.0,0.0,,1.2,,0.002")
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "HAT-P-32b_CV_19OCT2026_transit_fit.csv")
            with open(p, "w") as fh:
                fh.write("\n".join(rows) + "\n")
            n = mn.load_fit_csv(p)
        self.assertTrue(np.allclose(n["err"] / n["err_raw"], 2.0))

    def test_current_and_series_nights(self):
        import multinight as mn
        night = {"t": np.arange(5.0), "flux": np.ones(5), "err": np.full(5, 0.01)}
        self.assertIs(mn.choice_err(night), night["err"])


class P2_4_HelperSiteZone(unittest.TestCase):
    def test_helper_uses_the_window_zone(self):
        import fit_process
        import site_time
        import transit_core as tc
        if not sys.platform.startswith("linux"):
            self.skipTest("helper test on Linux")
        old_enabled, old_zone = fit_process.ENABLED, site_time._NAME
        try:
            fit_process.ENABLED = True
            fit_process._closed = False   # P4 session: an App test earlier in this process shut the helpers down
            fit_process.warm_up()
            site_time.set_zone("Asia/Tokyo")
            exc = {"t": np.array([0.01, 0.02]), "jd": np.array([2461333.20, 2461333.21]), "label": "cloud"}
            here = tc.excluded_baseline_text(exc, 0.1, 0.2, True, False, 0, 30)
            there = fit_process.call(tc.excluded_baseline_text, exc, 0.1, 0.2, True, False, 0, 30)
            self.assertIn("UTC+9", here)
            self.assertTrue(fit_process._all, "the call ran in a helper process")
            self.assertEqual(there, here)
        finally:
            site_time.set_zone(old_zone)
            fit_process.ENABLED = old_enabled
            try:
                fit_process.shutdown()
            except Exception:
                pass
            fit_process._closed = False


class P2_5_McmcLength(unittest.TestCase):
    def test_autocorr_time_of_ar1(self):
        import transit_core as tc
        rng = np.random.default_rng(1)
        n, w, phi = 6000, 16, 0.9
        x = np.zeros((n, w, 1))
        for i in range(1, n):
            x[i] = phi * x[i - 1] + rng.normal(size=(w, 1))
        tau = tc.autocorr_time(x)
        self.assertAlmostEqual(tau, (1 + phi) / (1 - phi), delta=3.0)   # 19 for phi 0.9

    def test_steps_scale_with_parameters(self):
        # independent review R2-10/R2-2: through joint_fit itself (the chain runner patched to record its length)
        import multinight as mn
        import transit_core as tc
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import test_2220_multinight as t20
        nights = []
        for i, nn in enumerate(range(100, 100 + 18)):
            t, f, e, am = t20.synth_night(nn, 10 + i, npts=80)
            nights.append(mn._finish_night({"kind": "csv", "source": f"n{i}", "planet": "TOI-2046 b", "filter": "CV",
                                            "obsdate": f"{i + 1:02d}-OCT-2026", "t": t, "flux": f, "err": e,
                                            "airmass": am, "t_flip": None, "single_tc": None, "notes": []}))
        mn.check_nights(nights, "TOI-2046 b")
        seen = {}
        real = tc.run_mcmc

        def short(prob, x, n_walkers=20, n_burn=500, n_steps=1500, **kw):
            seen["steps"] = n_steps
            seen["nfree"] = len(prob.free)
            return real(prob, x, n_walkers=n_walkers, n_burn=20, n_steps=40, **kw)
        with mock.patch.object(tc, "run_mcmc", short):
            fit = mn.joint_fit(nights, dict(t20.PLANET, ld_band="CV"), mcmc_steps=1500)
        want = min(mn.MCMC_STEPS_PER_PARAM * seen["nfree"], mn.MCMC_MAX_STEPS)
        self.assertGreater(seen["nfree"], 54)   # 18 nights: the floor would pass Thorough
        self.assertEqual(seen["steps"], want)
        self.assertEqual(want, mn.MCMC_MAX_STEPS)
        self.assertTrue(fit["mcmc"]["longest"])
        eph = {"t0": t20.PLANET["t0"], "t0_err": t20.PLANET["t0_err"], "period": t20.PLANET["period"],
               "period_err": t20.PLANET["period_err"], "source": "test"}
        a = mn.timing_analysis(fit["nights"], eph, None, fit["period"])
        fit["mcmc"].update(short=True, tau=1000.0)   # a 40-step chain cannot say; force the short case
        notes = " ".join(t_ for _k, t_ in mn.summary_lines(fit, a))
        self.assertIn("already the longest chain", notes)
        self.assertNotIn("Choose Thorough", notes)

    def test_short_note_words(self):
        import multinight as mn
        self.assertIn("Thorough", list(mn.MN_MCMC_CHOICES)[-1])


class P2_6_EphemerisTimeSystem(unittest.TestCase):
    def test_kinds(self):
        import transit_core as tc
        for ref, kind in (("BJD-TDB", "tdb"), ("BJD/TDB", "tdb"), ("BJD-TBD", "tdb"), ("BJD-TT", "tdb"),
                          ("HJD-TDB", "tdb"), ("BJD", "unstated"), ("", "unstated"), (None, "unstated"),
                          ("BJD-UTC", "utc"), ("UTC-BJD", "utc"), ("HJD-UTC", "utc"), ("HJD", "utc"),
                          ("BJD-TCB", "other")):
            self.assertEqual(tc.time_system_kind(ref)[0], kind, ref)

    def test_utc_row_moved_and_said(self):
        from unittest import mock
        import transit_core as tc
        rows = [{"pl_orbper": "3.0", "pl_orbpererr1": "1e-6", "pl_orbpererr2": "-1e-6", "pl_tranmid": "2455000.5",
                 "pl_tranmiderr1": "1e-4", "pl_tranmiderr2": "-1e-4", "pl_refname": "Old 2010", "pl_tsystemref": "HJD-UTC"},
                {"pl_orbper": "3.0", "pl_orbpererr1": "1e-5", "pl_orbpererr2": "-1e-5", "pl_tranmid": "2455003.5",
                 "pl_tranmiderr1": "1e-3", "pl_tranmiderr2": "-1e-3", "pl_refname": "Other", "pl_tsystemref": "BJD-TCB"}]
        with mock.patch.object(tc, "_nea_query", lambda *a, **k: rows):
            best = tc.most_precise_ephemeris("X b", 2461000.0)
        self.assertAlmostEqual((best["t0"] - 2455000.5) * 86400, 69.184, places=2)
        self.assertEqual(best["time_system"], "utc")
        self.assertEqual(best["n"], 1)   # the TCB one is not used
        self.assertIn("69.2 s added", tc.time_system_words("utc"))


class P2_7_SeriesNightCuts(unittest.TestCase):
    def test_cuts_applied_and_said(self):
        import multinight as mn
        t = 2461333.5 + np.arange(50) * 0.002
        n = mn._finish_night({"t": t, "flux": np.ones(50), "err": np.full(50, 0.002), "airmass": None,
                              "notes": [], "series_night": "JD2461333"})
        out = mn.apply_page_cuts(n, [(t[40], np.inf)], [t[5]], "x.csv")
        self.assertEqual(len(out["t"]), 50 - 10 - 1)
        self.assertEqual(out["page_cut"], 11)
        self.assertIn("11 points left out as on the Transit fit page", out["notes"][-1][1])
        self.assertEqual(out["series_night"], "JD2461333")

    def test_fit_csv_cut_times(self):
        import multinight as mn
        rows = ["BJD_TDB,rel_flux,rel_flux_err,model,residual,flag",
                "2461333.500000,1.0,0.002,1.0,0.0,",
                "2461333.502000,1.0,,,,trimmed",
                "2461333.504000,1.0,,,,trimmed outlier"]
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.csv")
            with open(p, "w") as fh:
                fh.write("\n".join(rows) + "\n")
            self.assertEqual(list(np.round(mn.fit_csv_cut_times(p), 6)), [2461333.502, 2461333.504])


class P2_8_ExoClockFlip(unittest.TestCase):
    def test_header_and_info_say_the_step(self):
        import clearv_app as ca
        line = "Meridian flip at BJD_TDB 2461333.60000; the fitted step -14.4 ppt was taken out of the 40 points after it"
        txt = ca.exoclock_upload_text([2461333.5, 2461333.6], [1.0, 0.99], [0.002, 0.002], "HAT-P-32 b",
                                      {"flip_line": line})
        self.assertIn("# " + line, txt)
        self.assertIn("the meridian-flip step taken out", txt)
        info = ca.exoclock_info_text("HAT-P-32 b", {"flip_line": line}, "x.txt")
        self.assertIn(line, info)
        plain = ca.exoclock_upload_text([2461333.5], [1.0], [0.002], "HAT-P-32 b", {})
        self.assertNotIn("flip", plain)


class P2_9_SameTransitTwoObservers(unittest.TestCase):
    def test_other_data_kept_same_data_left_out(self):
        import multinight as mn
        rng = np.random.default_rng(4)
        t1 = 2461333.5 + np.arange(120) * (60 / 86400)
        t2 = 2461333.5 + 0.0003 + np.arange(80) * (90 / 86400)
        mk = lambda t, src: {"t": t, "flux": np.ones(len(t)), "err": np.full(len(t), 0.002), "source": src,
                             "planet": "X b", "notes": [], "airmass": None}
        a, b = mk(t1, "mine.csv"), mk(t2, "theirs.txt")
        c = mk(t1[10:], "mine report")   # the same frames, a few trimmed
        nights = [a, b, c]
        mn.check_nights(nights, "X b")
        self.assertTrue(a["use"] and b["use"])
        self.assertFalse(c["use"])
        self.assertIn("same night as mine.csv", c["status"][1])
        self.assertIn("each with its own Tc", b["status"][1])
        _ = rng


# ---- P3 (Variables mode) ------------------------------------------------------------------------------------------

def _p3_obs(jd, mag, night, kmag=-8.2, check_std=11.234, merr=0.01, cmag=-9.1):
    return core.Obs(jd=float(jd), mag=float(mag), merr=merr, cmag=cmag, kmag=kmag, airmass=1.1, path="f.fit",
                    exptime=30.0, flux_var=1.0, flux_comp=1.0, night=night, filt="CV", check_std=check_std)


class P3_1_BinnedExportOwnLightTime(unittest.TestCase):
    def test_each_bin_has_its_own_bjd(self):
        ra, dec, lat, lon = 55.9, 63.4, 35.3, -81.9
        obs, vals = [], []
        for night, start in (("A", 2461000.6), ("B", 2461240.6)):
            for k in range(20):
                obs.append(_p3_obs(start + k * 0.002, 12.0, night))
                vals.append(12.0)
        jd = np.array([o.jd for o in obs])
        times = core.convert_times(jd, "BJD_TDB", ra, dec, lat, lon)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.csv")
            core.write_export(path, obs, vals, {"time": "BJD_TDB", "binning": "night", "columns": []}, {}, times, {})
            rows = [ln.split(",") for ln in open(path) if ln[0].isdigit()]
        bins = core.bin_points(obs, vals, None)
        for b, row in zip(bins, rows):
            want = float(core.convert_times(np.array([b["jd"]]), "BJD_TDB", ra, dec, lat, lon)[0])
            self.assertLess(abs(float(row[0]) - want) * 86400.0, 1.0)   # under a second (was 3.7 min off)


class P3_2_NoBetaOnPrayerBead(unittest.TestCase):
    def test_whole_night_pool_is_not_multiplied(self):
        rng = np.random.default_rng(3)
        t = np.linspace(0, 0.25, 600)
        m = 0.3 * (t - 0.125) ** 2 / 0.01
        noise = np.convolve(rng.normal(0, 0.01, 2000), np.ones(20) / 4, mode="same")
        r = core.poly_extremum(t, m + noise[:600], 0.125, 0.04, "min", n_boot=100, noise=noise)
        self.assertEqual(r["beta"], 1.0)
        r2 = core.poly_extremum(t, m + noise[:600], 0.125, 0.04, "min", n_boot=100)
        self.assertGreaterEqual(r2["beta"], 1.0)   # the window's own residuals: beta as before


class P3_4_5_6_14_AavsoReport(unittest.TestCase):
    def _report(self, obs, comps=("AUID1", "AUID2"), check="Gaia DR3 929011703982360448", night_comps=None):
        return core.aavso_report(obs, "JABA", "SZ Lyn", [core.Star(c, 0, 0) for c in comps],
                                 core.Star(check, 0, 0), "X123", night_comps=night_comps)

    @staticmethod
    def _rows(text):
        return [ln.split(",") for ln in text.splitlines() if not ln.startswith("#")]

    def test_ensemble_kmag_is_calculated(self):
        rows = self._rows(self._report([_p3_obs(2461000.6, 11.0, "A")]))
        self.assertEqual(rows[0][7], "ENSEMBLE")
        self.assertEqual(rows[0][10], "11.234")

    def test_single_comp_kmag_is_instrumental(self):
        rows = self._rows(self._report([_p3_obs(2461000.6, 11.0, "A")], comps=("AUID1",)))
        self.assertEqual(rows[0][10], "-8.200")
        self.assertEqual(rows[0][8], "-9.100")

    def test_names_cut_to_20_identifiably(self):
        self.assertEqual(core.aavso_star_field("Gaia DR3 929011703982360448"), "G929011703982360448")
        self.assertEqual(core.aavso_star_field("APASS J024816.7+504250"), "J024816.7+504250")
        self.assertEqual(core.aavso_star_field("2MASS J02481220+5052548"), "2M J02481220+5052548")
        self.assertEqual(core.aavso_star_field("000-BCD-123"), "000-BCD-123")
        rows = self._rows(self._report([_p3_obs(2461000.6, 11.0, "A")], comps=("APASS J024816.7+504250",)))
        self.assertEqual(rows[0][7], "J024816.7+504250")
        self.assertLessEqual(len(rows[0][9]), 20)
        self.assertIn("check Gaia DR3 929011703982360448", rows[0][14])
        self.assertIn("comp APASS J024816.7+504250", rows[0][14])

    def test_per_night_comps(self):
        obs = [_p3_obs(2461000.6, 11.0, "A"), _p3_obs(2461001.6, 11.0, "B"), _p3_obs(2461002.6, 11.0, "C")]
        rows = self._rows(self._report(obs, comps=("C1", "C2", "C3"), check="K",
                                       night_comps={"B": ["C1", "C2"], "C": ["C1"]}))
        self.assertIn("ens C1 C2 C3", rows[0][14])
        self.assertIn("ens C1 C2", rows[1][14])
        self.assertNotIn("C3", rows[1][14])
        self.assertEqual((rows[2][7], rows[2][8], rows[2][10]), ("C1", "-9.100", "-8.200"))   # a one-comp night

    def test_merr_na(self):
        o = _p3_obs(2461000.6, 11.0, "A", merr=float("nan"))
        rows = self._rows(core.aavso_report([o], "JABA", "SZ Lyn", core.Star("C1", 0, 0), None, "X"))
        self.assertEqual(rows[0][3], "na")


class P3_10_PeriodRefinedWithError(unittest.TestCase):
    def test_refined_peak_and_error(self):
        rng = np.random.default_rng(2)
        p_true = 0.0391
        t = np.concatenate([2461000.6 + n * 3.1 + np.arange(0, 0.2, 0.001) for n in range(10)])
        y = 0.2 * np.sin(2 * np.pi * t / p_true) + rng.normal(0, 0.01, t.size)
        r = core.lomb_scargle(t, y, 0.02, 0.1)
        self.assertTrue(math.isfinite(r["period_err_days"]))
        self.assertLess(abs(r["period_days"] - p_true), 5 * r["period_err_days"] + 1e-7)


class P3_13_HalfCycles(unittest.TestCase):
    def test_rule(self):
        self.assertTrue(core.extremum_half_cycles("min", "EA"))
        self.assertTrue(core.extremum_half_cycles("min", ""))       # type not known: may be eclipsing
        self.assertFalse(core.extremum_half_cycles("min", "DSCT"))
        self.assertFalse(core.extremum_half_cycles("max", "EA"))
        self.assertTrue(core.extremum_half_cycles(" Min ", None))

    def test_type_normalised_on_read(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.csv")
            with open(path, "w") as fh:
                fh.write("star,type,hjd\nX, Min ,2461000.5\n")
            self.assertEqual(core.read_extremum_csv(path)[0]["type"], "min")

    def test_pulsator_minimum_whole_cycles(self):
        row = {"type": "min", "hjd": 2461000.0 + 10.5 * 0.15}
        self.assertAlmostEqual(core.extremum_row_oc(row, 0.15, 2461000.0, var_type="EA"), 0.0, places=6)
        self.assertAlmostEqual(core.extremum_row_oc(row, 0.15, 2461000.0, var_type="RRAB"), 0.075 * 1440, 3)

    def test_pulsator_minimum_does_not_flip(self):
        # independent review R2-1: phase 0.49 and 0.51 give nearby O-C, not +P/2 and -P/2
        a = core.extremum_row_oc({"type": "min", "hjd": 2461000.0 + 40.49 * 0.15}, 0.15, 2461000.0, var_type="DSCT")
        b = core.extremum_row_oc({"type": "min", "hjd": 2461000.0 + 40.51 * 0.15}, 0.15, 2461000.0, var_type="DSCT")
        self.assertAlmostEqual(b - a, 0.02 * 0.15 * 1440, 3)
        self.assertGreater(a, 0)


class P3_15_SiteHeight(unittest.TestCase):
    def test_height_is_a_parameter(self):
        jd = np.array([2461000.5])
        a = core.convert_times(jd, "BJD_TDB", 10.0, 20.0, 35.0, -80.0, height_m=0.0)[0]
        b = core.convert_times(jd, "BJD_TDB", 10.0, 20.0, 35.0, -80.0, height_m=3000.0)[0]
        self.assertLess(abs(a - b) * 86400, 1e-3)
        self.assertEqual(core.convert_times(jd, "BJD_TDB", 10.0, 20.0, 35.0, -80.0)[0],
                         core.convert_times(jd, "BJD_TDB", 10.0, 20.0, 35.0, -80.0,
                                            height_m=core.DEFAULT_SITE_HEIGHT_M)[0])


try:
    import tkinter as _tk
    _r = _tk.Tk()
    _r.destroy()
    _HAVE_TK = True
except Exception:
    _HAVE_TK = False


@unittest.skipUnless(_HAVE_TK, "needs a display")
class P3_GuiTimeOfMax(unittest.TestCase):
    """P3-3 (Save writes what was measured), P3-7 (timed values said), P3-8 (Remove night), P3-11 (decimal comma)."""
    @classmethod
    def setUpClass(cls):
        from unittest import mock
        import clearv_app as ca
        ca.ExtremumWindow.SYNC = True
        cls.ca, cls.mock = ca, mock
        cls.tmp = tempfile.TemporaryDirectory()
        cls.p = mock.patch.object(ca, "SETTINGS_FILE", os.path.join(cls.tmp.name, "s.json"))
        cls.p.start()
        ca.LOG_FILE = os.path.join(cls.tmp.name, "p3.log")
        cls.app = ca.App()
        cls.app.withdraw()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.app.destroy()
        except Exception:
            pass
        cls.p.stop()
        cls.tmp.cleanup()

    def _open(self, d, nights=1, start=2461358.60, span=0.25):
        app = self.app
        obs = []
        rng = np.random.default_rng(4)
        for n in range(nights):
            t = start + n + np.arange(0, span, 60 / 86400.0)
            m = 12 - 0.2 * np.cos(2 * np.pi * (t - 2461358.70) / 0.149) + rng.normal(0, 0.005, t.size)
            obs += [core.Obs(jd=float(a), mag=float(b), merr=0.01, cmag=9.0, kmag=10.5, airmass=1.1,
                             path=f"n{n}f{k:04d}.fit", exptime=30.0, flux_var=1.0, flux_comp=1.0,
                             night=f"N{n + 1}", filt="CV") for k, (a, b) in enumerate(zip(t, m))]
        app.observations = obs
        app.mode_key = "variables"
        app.star_id.set("P3 Test")
        app.series_path = ""
        app.catalog_period, app.catalog_epoch, app.catalog_var_type = None, None, "DSCT"
        app.period = None
        path = os.path.join(d, core.extremum_csv_name("P3 Test"))
        app.extremum_csv, app.extremum_csv_star = path, "P3 Test"
        return self.ca.ExtremumWindow(app), path

    def _close(self, w):
        w.win.destroy()
        self.app.observations = []
        self.app.extremum_csv = ""
        self.app.star_id.set("")

    def _measure(self, w):
        with self.mock.patch.object(self.ca.messagebox, "showinfo"), \
                self.mock.patch.object(self.ca.messagebox, "showerror"):
            w.measure()

    def test_comma_period(self):
        with tempfile.TemporaryDirectory() as d:
            w, _ = self._open(d)
            try:
                w.period.set("0,14906")
                self.assertAlmostEqual(w._typed_period(), 0.14906)
            finally:
                self._close(w)

    def test_save_keeps_measured_type_and_matching_oc(self):
        with tempfile.TemporaryDirectory() as d:
            w, path = self._open(d)
            try:
                w.kind.set("maximum")
                w.period.set("0.149")
                w.epoch.set("2461358.70")
                self._measure(w)
                self.assertTrue(w.results)
                self.assertIn("timed on: check-star corrected", w.result_text.get())
                w._kind_quiet = True
                w.kind.set("minimum")            # switched after Measure
                w.period.set("0.160")            # and other elements typed
                w.epoch.set("2461300.00")
                w.save()
                row = core.read_extremum_csv(path)[0]
                self.assertEqual(row["type"], "max")
                t = row["hjd"] if math.isfinite(row["hjd"]) else row["jd_utc"]
                want = core.o_minus_c(t, 0.160, 2461300.0)["oc_min"]
                self.assertAlmostEqual(row["o_c_min"], want, delta=0.01)   # the CSV keeps 2 decimals
                self.assertAlmostEqual(row["period_d"], 0.160)
                self.assertIn("timed on:", row["note"])
            finally:
                self._close(w)

    def test_empty_boxes_then_typed_elements_get_oc(self):
        with tempfile.TemporaryDirectory() as d:
            w, path = self._open(d, start=2461358.64, span=0.12)   # one maximum, mid-night
            try:
                w.period.set("")
                w.epoch.set("")
                self._measure(w)
                self.assertTrue(w.results, w.result_text.get())
                w.period.set("0.149")
                w.epoch.set("2461358.70")
                w.save()
                row = core.read_extremum_csv(path)[0]
                self.assertTrue(math.isfinite(row["o_c_min"]))
                self.assertTrue(math.isfinite(row["cycle"]))
            finally:
                self._close(w)

    def test_remove_night_greyed_on_one_night_and_note_goes(self):
        app = self.app
        with tempfile.TemporaryDirectory() as d:
            w, _ = self._open(d, nights=1)
            w.win.destroy()
            app.highlight_night = "N1"
            with self.mock.patch.object(app, "_picked_night", return_value="N1"):
                self.assertIn("only night", app._remove_night_why())
            _w2, _ = self._open(d, nights=2)
            _w2.win.destroy()
            app.night_notes = {"N1": "thin cloud", "N2": "ok"}
            with self.mock.patch.object(app, "_picked_night", return_value="N1"), \
                    self.mock.patch.object(self.ca, "ask_no", return_value=True):
                self.assertEqual(app._remove_night_why(), "")
                app.remove_night()
            self.assertNotIn("N1", app.night_notes)
            self.assertEqual({o.night for o in app.observations}, {"N2"})
            app.observations, app.night_notes = [], {}


@unittest.skipUnless(_HAVE_TK, "needs a display")
class P3_9_StatusLineHolds(unittest.TestCase):
    def test_offer_upload_keeps_scope(self):
        import clearv_app as ca
        src = open(ca.__file__, encoding="utf-8").read()
        self.assertIn('holds=f"the {self._scope_words(scope)}")', src)
        self.assertIn('(f" (it holds {holds})" if holds else "")', src)


# ---- P4: Discovery mode / Field scan ------------------------------------------------------------------------------
def _p4_field(seed=3, n_fr=100, n_st=300):
    rng = np.random.default_rng(seed)
    mag = np.linspace(10, 15, n_st)
    noise = 0.003 * 10 ** (0.2 * (mag - 10))
    inst = mag[None, :] + rng.normal(0, 1, (n_fr, n_st)) * noise[None, :]
    return inst, np.broadcast_to(noise, (n_fr, n_st)).copy()


class P4_1_RunTest(unittest.TestCase):
    def test_short_eclipse_at_the_end_is_a_suspect(self):
        inst, merr = _p4_field()
        inst[-5:, 60] += 0.4                      # an ingress caught on the last 5 frames
        st = core.field_variability(inst, merr=merr)
        self.assertLess(st["excess"][60], 3.0)    # the scatter test cannot see it
        self.assertLess(st["excess_chi2"][60], 2.5)   # nor the own-errors test (capped points)
        self.assertEqual(int(st["run"][60]), 5)
        self.assertGreater(st["run_depth"][60], 0.3)
        self.assertEqual(core.suspect_reason(st["excess"][60], st["excess_chi2"][60], run=st["run"][60]), "run")

    def test_test_off_still_flags_eclipse(self):
        inst, _ = _p4_field()
        inst[40:52, 50] += 0.3
        st = core.field_variability(inst)          # no error model: the run test still runs on the scatter
        self.assertEqual(int(st["run"][50]), 12)
        self.assertEqual(core.suspect_reason(st["excess"][50], float("nan"), chi2_limit=0, run=st["run"][50]), "run")

    def test_noise_and_single_spikes_never_trip(self):
        for seed in range(5):
            inst, merr = _p4_field(seed=seed)
            inst[30, 10] += 1.0                    # a cosmic ray: one point
            st = core.field_variability(inst, merr=merr)
            self.assertEqual(int((st["run"] >= core.RUN_MIN_POINTS).sum()), 0, seed)

    def test_flare_is_brighter_and_quiet_star_kept_by_run_only(self):
        inst, merr = _p4_field()
        inst[20:24, 5] -= 0.05
        st = core.field_variability(inst, merr=merr)
        self.assertGreaterEqual(int(st["run"][5]), 3)
        self.assertLess(st["run_depth"][5], 0)
        r = {"suspect_by": {5: "run"}, "run": {5: (int(st["run"][5]), float(st["run_depth"][5]))}}
        self.assertTrue(core.suspect_by_text(r, 5).startswith("run (brighter,"))
        # P4-13 (a): under 0.005 mag of scatter only the run test can list a star
        self.assertEqual(core.suspect_reason(10.0, 10.0, run=0, scatter_ok=False), "")
        self.assertEqual(core.suspect_reason(10.0, 10.0, run=3, scatter_ok=False), "run")

    def test_score_of_a_run_only_star(self):
        self.assertEqual(core.suspect_score_run(0.4, 3), 1.0)
        self.assertEqual(core.suspect_score_run(0.4, 2), 0.4)

    def test_app_wiring(self):
        src = open(os.path.join(os.path.dirname(core.__file__), "clearv_app.py"), encoding="utf-8").read()
        self.assertIn("run=int(runs[i]), scatter_ok=i not in quiet", src)
        self.assertIn("by a run of points only", src)
        self.assertIn("for i in list(cand) + [k for k in watched if k not in cand]:", src)   # P4-13 (b)


class P4_2_3_15_16_OutsideData(unittest.TestCase):
    def setUp(self):
        import outside_data as od
        self.od = od

    def test_clip_keeps_eclipses(self):
        rng = np.random.default_rng(0)
        t = np.sort(rng.uniform(0, 300, 600))
        P = 1.37
        ph = (t / P) % 1.0
        m = 14 + rng.normal(0, 0.02, t.size) + np.where(np.abs(ph - 0.5) < 0.05, 0.55, 0.0)
        m[:3] -= 1.0                              # three bright outliers
        tt, mm, _, note = self.od._clip(t, m, np.full(t.size, 0.02))
        self.assertEqual(note, "")
        self.assertEqual(int(np.sum(mm > 14.3)), int(np.sum(m > 14.3)))   # every eclipse point kept
        self.assertEqual(int(np.sum(mm < 13.5)), 0)                         # bright outliers gone
        self.assertEqual(self.od.relation(P / 2, P), "harmonic")

    def test_summary_heads(self):
        od = self.od
        res = {"period": 1.0, "surveys": {"ZTF": {"status": "ok", "period": 0.5, "fap": 1e-9, "relation": "harmonic"}},
               "agree": [], "alias": [], "harmonic": ["ZTF"]}
        s = od.summary(res)
        self.assertTrue(s.startswith("Outside data supports the period"))
        self.assertIn("half our period", s)
        down = {"period": 1.0, "surveys": {k: {"status": "down"} for k in od.SURVEYS}, "agree": []}
        self.assertTrue(od.summary(down).startswith("No outside survey could be asked"))
        nop = {"period": None, "surveys": {"ZTF": {"status": "ok", "period": 0.3, "fap": 1e-9, "relation": None}},
               "agree": []}
        s = od.summary(nop)
        self.assertTrue(s.startswith("No period of ours to compare"))
        self.assertIn("ZTF finds 0.3 d", s)
        al = {"period": 0.5, "surveys": {"TESS": {"status": "ok", "fap": 1e-9, "relation": "alias",
                                                  "period": 1.0 / (2.0 + 2.0)}}, "agree": []}
        self.assertIn("+2 c/d alias", od.summary(al))

    def test_check_progress_and_none_period(self):
        od = self.od
        said = []

        def get(url, timeout=0, data=None):
            raise od.ServiceDown("offline")
        res = od.check(10.0, 20.0, None, get=get, surveys=("ZTF", "TESS"), progress=said.append)
        self.assertEqual(len(said), 2)
        self.assertIn("asking ZTF (1 of 2)", said[0])
        self.assertTrue(res["summary"].startswith("No outside survey could be asked"))

    def test_tess_cadence_too_slow_is_plain(self):
        od = self.od
        import io
        from astropy.io import fits

        def qlp(cad_min):
            t = np.arange(0, 20, cad_min / 1440.0)
            cols = [fits.Column(name="TIME", format="D", array=t),
                    fits.Column(name="SAP_FLUX", format="D", array=1000 + np.random.default_rng(1).normal(0, 1, t.size)),
                    fits.Column(name="QUALITY", format="J", array=np.zeros(t.size, int))]
            b = io.BytesIO()
            fits.HDUList([fits.PrimaryHDU(), fits.BinTableHDU.from_columns(cols)]).writeto(b)
            return b.getvalue()
        import json

        def get(url, timeout=0, data=None):
            if data is not None:
                return json.dumps({"data": [{"ID": 1, "ra": 10.0, "dec": 20.0, "Tmag": 10.0}]}).encode()
            if "sector" in url and "tesscut" in url:
                return json.dumps({"results": [{"sector": 5}]}).encode()
            return qlp(30.0)
        r = od.tess(10.0, 20.0, 0.03, 0.02, 0.04, get=get)
        self.assertEqual(r["status"], "none")
        self.assertIn("too slow", r["detail"])

    def test_atlas_changed_table_is_an_error(self):
        od = self.od
        with self.assertRaises(od.BadAnswer):
            od.atlas(1.0, 2.0, 0.5, query=lambda *a: [{"RAJ2000": 1}])
        r = od.atlas(1.0, 2.0, 0.5, query=lambda *a: (_ for _ in ()).throw(ValueError("VizieR request failed.\nA\nB")))
        self.assertEqual(r["status"], "down")
        self.assertNotIn("\n", r["detail"])
        dub = od.atlas(1.0, 2.0, 0.5, query=lambda *a: [{"ATOID": "J1", "Class": "dubious", "fp-period": "0.5"}])
        self.assertNotIn("John", dub["note"])


class P4_3_DriftIsNoPeriod(unittest.TestCase):
    def test_linear_drift(self):
        import neighbors as nb
        jd = np.linspace(0, 0.30, 120)
        c = nb.make_curve("S1", jd, 12 + 0.2 * jd + np.random.default_rng(0).normal(0, 0.002, jd.size),
                          ["scan"] * jd.size, role="target")
        res = nb.neighbor_check(c, [], min_period=0.02, max_period=0.3, min_points=8)
        self.assertTrue(res["drift"])
        self.assertIn("night's trend", res["bottom"])
        jd2 = np.linspace(0, 0.30, 120)
        c2 = nb.make_curve("S2", jd2, 12 + 0.05 * np.sin(2 * np.pi * jd2 / 0.05), ["scan"] * jd2.size, role="target")
        self.assertFalse(nb.neighbor_check(c2, [], min_period=0.02, max_period=0.3, min_points=8)["drift"])

    def test_scan_star_period_drift(self):
        try:
            import neighbors_ui as nu
        except Exception:
            self.skipTest("needs tkinter")
        jd = np.linspace(2461358.5, 2461358.8, 100)
        lc = np.column_stack([12 + 0.3 * (jd - jd[0]), 12 + 0.05 * np.sin(2 * np.pi * (jd - jd[0]) / 0.05)])
        scan = {"jd": jd, "light_curves": lc, "labels": ["A", "B"], "periods": {}}
        self.assertEqual(nu.scan_star_period(scan, 0), (None, "drift"))
        P, src = nu.scan_star_period(scan, 1)
        self.assertEqual(src, "search")
        self.assertAlmostEqual(P, 0.05, places=3)


class P4_5_RetiredVsxCaution(unittest.TestCase):
    def test_gone(self):
        r = {"vsx": [{"period": 0.9, "name": "V1", "type": "EW"}], "period_range": (0.02, 0.5)}
        self.assertEqual(core.scan_cautions(r, 0), [])


class P4_6_8_11_12_Wording(unittest.TestCase):
    def test_texts(self):
        root = os.path.dirname(core.__file__)
        src = open(os.path.join(root, "clearv_app.py"), encoding="utf-8").read()
        self.assertNotIn("before reporting a candidate", src)
        self.assertNotIn('hint="blank = all"', src)
        self.assertIn('hint="blank = automatic"', src)
        self.assertNotIn("Saturated and edge stars are measured but never listed", src)
        self.assertNotIn("class ScanWindow", src)                     # P4-7
        self.assertNotIn("def _apply_range_fix", src)                 # P4-8 (c)
        self.assertFalse(os.path.exists(os.path.join(root, "docs", "manual", "21-follow-a-candidate.md")))
        self.assertTrue(os.path.exists(os.path.join(root, "docs", "manual", "21-check-a-suspect.md")))
        readme = open(os.path.join(root, "README.md"), encoding="utf-8").read()
        self.assertNotIn("flagged as candidates", readme)
        man = open(os.path.join(root, "docs", "manual", "23-messages-explained.md"), encoding="utf-8").read()
        self.assertNotIn("**Show on image**", man)
        nui = open(os.path.join(root, "neighbors_ui.py"), encoding="utf-8").read()
        self.assertNotIn('"comps": "Comps and check"', nui)          # P4-7
        self.assertIn("No measured star inside the aperture plus sky ring", nui)   # P4-4

    def test_credits_name_the_surveys(self):   # P4-17
        text = str(core.CREDITS)
        for name in ("ZTF", "TESS Quick-Look Pipeline", "ATLAS variable stars", "Heinze"):
            self.assertIn(name, text)


@unittest.skipUnless(_HAVE_TK, "needs a display")
class P4_9_18_19_InTheApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import clearv_app as ca
        ca.LOG_FILE = os.path.join(tempfile.gettempdir(), "shobs_p_fable_p4.log")
        cls.ca = ca
        cls.app = ca.App()
        cls.app.set_mode("discovery")
        cls.app.update()

    @classmethod
    def tearDownClass(cls):
        cls.app.destroy()

    def _result(self, n=5):
        rng = np.random.default_rng(1)
        return {"labels": [f"S{i}" for i in range(n)], "xy": [(50.0 + 40 * i, 60.0) for i in range(n)],
                "jd": np.linspace(2461358.5, 2461358.8, 40), "light_curves": rng.normal(12, 0.01, (40, n)),
                "mag": np.linspace(11, 13, n), "scatter": np.full(n, 0.01), "expected": np.full(n, 0.01),
                "excess": np.array([4.0, 3.5, 1.0, 1.0, 1.0]), "usable": np.ones(n, bool), "n_good": np.full(n, 40),
                "excess_chi2": np.full(n, 1.0), "candidates": [0, 1], "suspect_by": {0: "scatter", 1: "scatter"},
                "frames": 40, "calibrated": False, "period_range": (0.02, 2.0), "saturated": [], "near": [],
                "watched": [], "near_sat": [], "names": [""] * n, "vsx": None, "radec": None,
                "aperture": (6.0, 10.0, 15.0), "periods": {}}

    def test_buttons_are_gated_with_reasons(self):
        import tkinter as tk
        r = self._result()
        top = tk.Toplevel(self.app)
        try:
            view = self.ca.ScanView(top, self.app, r, on_close=top.destroy)
            view.selected, view.picked = None, []   # the page selects the first row by itself
            view.tree.selection_set(())
            g = self.app.gates
            g.refresh()
            self.assertIn("Select a star first", g.reason(view.neighbors_button))
            self.assertIn("no sky positions", g.reason(view.outside_button))
            self.assertIn("not a suspect yet", g.reason(view.add_suspect_button))
            self.assertIn("added by hand", g.reason(view.remove_suspect_button))
            self.assertIn("Pick stars", g.reason(view.mark_picked_button))
            self.assertIn("No VSX/SIMBAD", g.reason(view.hide_box))
            view.selected, view.picked = 2, []
            g.refresh()
            self.assertEqual(g.reason(view.neighbors_button), "")
            self.assertEqual(g.reason(view.add_suspect_button), "")
            view.selected = 0
            g.refresh()
            self.assertIn("not a suspect yet", g.reason(view.add_suspect_button))
            before = self.app.status.get()
            view.add_suspect()                    # a backstop only: nothing changes, no status message
            self.assertEqual(self.app.status.get(), before)
        finally:
            top.destroy()

    def test_neighbors_window_save_gate_and_sky_ring(self):
        import tkinter as tk
        import neighbors_ui as nu
        r = self._result()
        self.app.sky_out.set("")                  # P4-18 (b): the live box is not read
        self.app.last_scan = r
        w = nu.NeighborsWindow(self.app, name="S2", scan=r, scan_index=2)
        try:
            self.assertIsNotNone(w.result)
            self.assertIn("Only a suspect", w._save_block())
            self.assertIn("No measured star", w.note.get())
            r["blended"] = [2]
            w.recompute()
            self.assertIn("blended neighbor", w.note.get())
            self.app.last_scan = dict(r)          # a newer scan
            self.assertIn("newer field scan", w._save_block())
        finally:
            w.close()
            self.app.sky_out.set("15")
            self.app.last_scan = None

    def test_known_list_filled_by_late_field_check(self):
        r = self._result()
        r.update({"known": None, "vsx": None, "ref_path": "x.fits",
                  "known_why": ([], (400, 400), 18.0, False, 800)})
        v = {"name": "V1 Cas", "type": "EW", "source": "VSX", "ra": 1.0, "dec": 2.0}
        app = self.app
        old = (app.last_scan, app.variable_marks, app.preview_path)
        try:
            app.last_scan, app.preview_path = r, "x.fits"
            app.variable_marks = [(50.0, 60.0, v), (300.0, 300.0, dict(v, name="V2 Cas"))]
            app._scan_known_refresh()
            self.assertEqual([k["name"] for k in r["known"]], ["V1 Cas", "V2 Cas"])
            self.assertEqual(r["vsx"][0]["name"], v["name"])   # 2.4.0 #147: a copy, matched by name
            self.assertIn("not measured", r["known"][1]["why_not"])
        finally:
            app.last_scan, app.variable_marks, app.preview_path = old


class P4_SeenInPassing(unittest.TestCase):
    def test_ztf_oids_put_on_one_zero_point(self):
        import outside_data as od
        rows = ["hjd,mag,magerr,catflags,filtercode,oid"]
        for k in range(50):
            rows.append(f"{2459000 + k},15.00,0.01,0,zg,111")
        for k in range(20):
            rows.append(f"{2459100 + k},15.08,0.01,0,zg,222")
        t, m, _e = od.parse_ztf_csv("\n".join(rows))["zg"]
        self.assertEqual(t.size, 70)
        self.assertAlmostEqual(float(np.ptp(m)), 0.0, places=6)
        self.assertTrue(np.all(np.diff(t) > 0))

    def test_tic_match_across_ra_zero(self):
        import json
        import outside_data as od

        def get(url, timeout=0, data=None):
            return json.dumps({"data": [{"ID": 7, "ra": 359.9995, "dec": 10.0, "Tmag": 9.0}]}).encode()
        hit = od.tic_at(0.0005, 10.0, get=get)
        self.assertEqual(hit[0], 7)
        self.assertLess(hit[2], 5.0)

    def test_export_names(self):
        src = open(os.path.join(os.path.dirname(core.__file__), "clearv_app.py"), encoding="utf-8").read()
        self.assertNotIn('"field_scan_suspects.csv"', src)
        self.assertIn('self._scan_stem() + "_lightcurves.csv"', src)


# ---- S: warnings as symptoms (SHOBS-P parts) ---------------------------------------------------------------------
class S_Source(unittest.TestCase):
    def setUp(self):
        root = os.path.dirname(core.__file__)
        self.src = open(os.path.join(root, "clearv_app.py"), encoding="utf-8").read()
        self.tui = open(os.path.join(root, "transit_ui.py"), encoding="utf-8").read()
        self.mn = open(os.path.join(root, "multinight.py"), encoding="utf-8").read()

    def test_s2_boxes_gone(self):
        for gone in ('"Calibrate first (Calibrate page); star sizes',
                     'messagebox.showinfo(APP_TITLE, "There are no skipped frames',
                     'messagebox.showinfo(APP_TITLE, "No watch stars yet',
                     'messagebox.showinfo(APP_TITLE, "The health check needs at least two stars',
                     'messagebox.showinfo(APP_TITLE, "SHOBS-P is working on something else',
                     'messagebox.showinfo(APP_TITLE, "That night has too few usable points',
                     'messagebox.showinfo(APP_TITLE, "The field image is drawn'):
            self.assertNotIn(gone, self.src, gone)
        self.assertNotIn('messagebox.showinfo("SHOBS-P", "Enter the planet', self.tui)
        self.assertNotIn('messagebox.showinfo("SHOBS-P", "Solve the image first', self.tui)
        self.assertNotIn('messagebox.showinfo("SHOBS-P", "A joint fit needs', self.mn)
        self.assertIn("tui._gate(app, self.fit_button, self._fit_why)", self.mn)

    def test_s4_promoted_and_s5(self):
        self.assertIn("⚠ the cloud / transmission-loss check failed", self.src)
        self.assertIn("⚠ Variable-star check: not made", self.src)
        self.assertIn("Calibration not started: pick the camera's Bayer", self.src)   # review R4-8: plain
        self.assertNotIn("(see the log for why)", self.src)

    def test_s8_questions(self):
        self.assertNotIn("Skip bias, dark, and flat for this run? (Recommended)", self.src)
        self.assertIn('if "Careful" not in warning and not already:', self.src)

    def test_s13_flag_plain(self):
        import multinight as mn
        self.assertFalse(mn.BOUND_FLAG.startswith("⚠"))


@unittest.skipUnless(_HAVE_TK, "needs a display")
class S_InTheApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import clearv_app as ca
        ca.LOG_FILE = os.path.join(tempfile.gettempdir(), "shobs_p_fable_s.log")
        cls.ca = ca
        cls.app = ca.App()
        cls.app.set_mode("variables")
        cls.app.update()

    @classmethod
    def tearDownClass(cls):
        cls.app.destroy()

    def test_run_why_names_the_stars(self):
        app = self.app
        app.lat.set("35.37")
        app.lon.set("-81.96")
        with mock.patch.object(app, "_masters_why", return_value=""), \
                mock.patch.object(app, "_aperture_problems", return_value=("", [])), \
                mock.patch.object(app, "_comp_roles_marked", return_value=[]):
            self.assertIn("Mark at least one comparison star", app._run_why())
        with mock.patch.object(app, "_masters_why", return_value=""), \
                mock.patch.object(app, "_aperture_problems", return_value=("", [])), \
                mock.patch.object(app, "_comp_roles_marked", return_value=["comp", "comp2"]):
            app.comp_mag.set("10.1")
            app.comp2_mag.set("")
            self.assertIn("needs a catalog magnitude", app._run_why())
            app.comp2_mag.set("10.4")
            app.comp_name.set("A")
            app.comp2_name.set("A")
            self.assertIn("Two comps have the same name (A)", app._run_why())
            app.comp2_name.set("B")
            app.target_xy, app.comp_xy, app.comp2_xy, app.check_xy = (10.0, 10.0), (60.0, 60.0), (90.0, 30.0), None
            self.assertEqual(app._run_why(), "")
            app.lat.set("")
            self.assertEqual(app._run_why(), app.SITE_NEEDED)

    def test_default_output_folder(self):
        app = self.app
        with tempfile.TemporaryDirectory() as d:
            lights = os.path.join(d, "13Nov26", "Lights")
            os.makedirs(lights)
            app.output_dir.set("")
            app.light_dir.set(lights)
            self.assertEqual(app.output_folder(), os.path.join(d, "13Nov26", "Output"))
            self.assertIn("beside their night's Lights (13Nov26", app._counts["Output"].get())
            app.output_dir.set(d)
            self.assertEqual(app.output_folder(), d)
            app.output_dir.set("")
            app.light_dir.set("")

    def test_watch_and_health_gates(self):
        app = self.app
        app.watch_list = []
        self.assertIn("No watch stars yet", app._watch_why())
        app.observations = []
        self.assertTrue(app._comp_health_why())

    def test_comp_safe_band_mask(self):
        app = self.app
        app.preview = np.zeros((200, 300), dtype=np.float32)
        app.sky_out.set("15")
        with mock.patch.object(app, "_series_drift", return_value={"regs": []}):
            mask, known, step = app._comp_safe_mask(app.preview.shape)
        self.assertFalse(known)
        self.assertTrue(mask[0, 0])                                   # the corner: inside the band
        self.assertFalse(mask[mask.shape[0] // 2, mask.shape[1] // 2])   # the middle: a comp is safe there
        app.preview = None


if __name__ == "__main__":
    unittest.main()
