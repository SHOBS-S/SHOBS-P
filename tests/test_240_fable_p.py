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


def _tan_field(dec0, n=400, w=1600, h=1100, scale=1.06, angle=23.0, seed=4):
    """Stars put on a frame by an exact tangent-plane projection (rotated, scale arcsec/px), the field centred on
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
        img += 30000.0 * np.exp(-((xx - 89) ** 2 + (yy - 80) ** 2) / (2 * 1.5 ** 2))   # neighbour 9 px away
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
        import multinight as mn
        self.assertGreaterEqual(mn.MCMC_STEPS_PER_PARAM * 29, 4000)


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
