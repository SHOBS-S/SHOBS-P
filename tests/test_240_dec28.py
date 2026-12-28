"""2.4.0, 28 Dec 2026 (John, the LCO sq33 night of HD 219134):

1. a defocused field locks: the solve uses one position per star (core.detect_defocused), not the knots of each donut's
   ring, and places the stars closer to their light;
2. a night added to a loaded series of a far telescope keeps that telescope's name and aperture (it was stored with
   the user's own: _header_setup compared the frames' site with the series' site in the boxes)."""
import math
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import lco_sample as lco  # noqa: E402
import photometry_core as core  # noqa: E402

try:
    import tkinter
    tkinter.Tk().destroy()
    HAVE_TK = True
except Exception:
    HAVE_TK = False

RA0, DEC0, SCALE = 348.349395, 57.17056, 0.74
SHAPE = (1500, 2000)


def field(n=70, ring=9.0, seed=5):
    """(image, stars, true x, true y): n donut stars (a ring with bright knots, as LCO's) at a known placement,
    rotated 180 degrees and mirrored as LCO's frames are, with catalog positions."""
    rng = np.random.default_rng(seed)
    h, w = SHAPE
    xs, ys = [], []
    while len(xs) < n:
        x, y = rng.uniform(50, w - 50), rng.uniform(50, h - 50)
        if all(math.hypot(x - a, y - b) > 90 for a, b in zip(xs, ys)):
            xs.append(x)
            ys.append(y)
    xs[0], ys[0] = 1003.0, 741.0
    mags = np.sort(rng.uniform(6.0, 11.0, n))
    img = rng.normal(0.0, 4.0, SHAPE).astype(np.float32)
    for x, y, m in zip(xs, ys, mags):
        half = 30
        x0, y0 = int(x), int(y)
        yy, xx = np.mgrid[max(y0 - half, 0):min(y0 + half, h), max(x0 - half, 0):min(x0 + half, w)]
        r = np.hypot(xx - x, yy - y)
        th = np.arctan2(yy - y, xx - x)
        knots = 1.0 + 0.45 * np.cos(3 * th + rng.uniform(0, 6.28)) + 0.25 * np.cos(2 * th + rng.uniform(0, 6.28))
        flux = 9000.0 * 10 ** (-0.4 * (m - 6.0))
        img[yy, xx] += (flux * np.clip(knots, 0.1, None) * np.exp(-0.5 * ((r - ring) / 2.2) ** 2)).astype(np.float32)
    # placement: north down, east left, about the first star
    xi = -(np.array(xs) - xs[0]) * SCALE
    eta = (np.array(ys) - ys[0]) * SCALE
    ra, dec = core.std_to_sky(xi, eta, RA0, DEC0)
    stars = [{"ra": float(a), "dec": float(d), "mag": float(m), "bright": float(m), "mags": {"V": float(m)},
              "name": f"S{i}", "catalog": "Tycho-2"} for i, (a, d, m) in enumerate(zip(ra, dec, mags))]
    return img, stars, np.array(xs), np.array(ys)


class TestDonutDetections(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.img, cls.stars, cls.x, cls.y = field()
        cls.defocus = core.field_defocus(cls.img)

    def nearest(self, src):
        return np.array([np.hypot(self.x - a, self.y - b).min() for a, b in src])

    def test_one_position_per_star_on_its_light(self):
        self.assertTrue(self.defocus["donut"], self.defocus)
        plain = core.detect_sources(self.img)
        whole = core.detect_defocused(self.img, self.defocus["radius"])
        bright = range(25)
        def count(src):
            return [sum(math.hypot(self.x[i] - a, self.y[i] - b) < 20 for a, b in src) for i in bright]
        self.assertGreater(np.mean(count(plain)), 1.5, "the plain detections split the rings")
        self.assertEqual(count(whole), [1] * 25)
        self.assertGreater(np.median(self.nearest(plain)), 5.0)
        self.assertLess(np.median(self.nearest(whole[:25])), 2.5)

    def test_places_the_stars_better(self):
        off = {}
        for name, src in (("plain", core.detect_sources(self.img)),
                          ("whole", core.detect_defocused(self.img, self.defocus["radius"]))):
            sol = core.match_chart(src, self.stars[:60], (self.x[0], self.y[0]), RA0, DEC0, SCALE, tolerance_px=4.3)
            placed = core.place_stars(self.stars, sol, (self.x[0], self.y[0]), RA0, DEC0, SCALE)
            off[name] = sol["hits"], float(np.median([math.hypot(p[0] - a, p[1] - b)
                                                      for p, a, b in zip(placed, self.x, self.y)]))
        self.assertGreater(off["whole"][0], off["plain"][0])
        self.assertLess(off["whole"][1], 2.0, off)

    def test_no_radius_no_stars(self):
        for r in (float("nan"), None, 0.0, "x"):
            self.assertEqual(core.detect_defocused(self.img, r), [])
        self.assertEqual(core.detect_defocused(np.full((50, 50), np.nan), 9.0), [])
        noise = np.random.default_rng(2).normal(0.0, 4.0, SHAPE).astype(np.float32)
        self.assertLess(len(core.detect_defocused(noise, 9.0)), 3, "noise does not fill the list")
        bad = self.img.copy()
        bad[100:140, 200:260] = np.nan
        self.assertGreater(len(core.detect_defocused(bad, 9.0)), 30)


@unittest.skipUnless(HAVE_TK, "needs a display")
class TestInTheWindow(unittest.TestCase):
    HOME = {"site_lat": "35.3030", "site_lon": "-81.9407", "site_elevation": "330", "site_tz": "America/New_York"}
    LCO = {"SITEID": "tfn", "TELESCOP": "0m4-19", "INSTRUME": "sq32", "LATITUDE": 28.3003, "LONGITUD": -16.5117,
           "HEIGHT": 2390.0}

    @classmethod
    def setUpClass(cls):
        import clearv_app as ca
        ca.LOG_FILE = os.path.join(tempfile.gettempdir(), "shobs_p_test_240_dec28.log")
        cls.ca = ca
        with mock.patch.object(ca.App, "_save_settings", lambda *a, **k: None):
            cls.app = ca.App()
        cls.app.withdraw()
        cls.app._save_settings = lambda *a, **k: None
        cls.patches = [mock.patch.object(ca.messagebox, n, return_value=True)
                       for n in ("showwarning", "showinfo", "showerror", "askyesno")]
        for p in cls.patches:
            p.start()
        cls.app.update()

    @classmethod
    def tearDownClass(cls):
        for p in cls.patches:
            p.stop()
        cls.app.destroy()

    def setUp(self):
        app = self.app
        app._own_setup = app._frames_setup = app._typed_borrow = app._site_before_series = None
        app._optics_before_series = None
        app._site_moved_on = False
        app._header_held = {}
        app.settings.pop("frames_setups", None)
        app._loading_meta = True
        app.settings.update(self.HOME, focal_mm=2900.0, pixel_um=3.76)
        for box, v in ((app.lat, self.HOME["site_lat"]), (app.lon, self.HOME["site_lon"]),
                       (app.elevation, self.HOME["site_elevation"]), (app.site_tz, self.HOME["site_tz"]),
                       (app.focal_mm, 2900.0), (app.pixel_um, 3.76), (app.aperture_mm, "356"),
                       (app.telescope_name, "iOptron 14 RC"), (app.observer, "JABA")):
            box.set(v)
        app._loading_meta = False
        app._confirm_setup_now()

    # ---- 1. the solve ----------------------------------------------------------------------------------------------
    def solve(self, img, stars, marker=None):
        app, ca = self.app, self.ca
        app._loading_meta = True
        app.ra_hours.set(f"{RA0 / 15.0:.6f}")
        app.dec_deg.set(f"{DEC0:.5f}")
        app.focal_mm.set(1048.0)
        app.pixel_um.set(3.76)
        app._loading_meta = False
        app.pattern.set(core.MONO)
        app.busy = False
        app.preview, app.preview_path = img, "light.fits"
        app.preview_header = {"EXPTIME": 2.2, "DATE-OBS": "2026-12-27T19:45:00"}
        app.preview_is_debayered = True
        app._preview_token = getattr(app, "_preview_token", 0) + 1
        app.target_xy = marker
        done = []
        with mock.patch.object(core, "fetch_field_catalogs", lambda *a, **k: ({"Tycho-2": list(stars)}, {})), \
                mock.patch.object(core, "merge_catalogs", lambda found, band: [dict(s) for s in stars]), \
                mock.patch.object(core, "field_variables", lambda *a, **k: ([], {"VSX", "SIMBAD"})), \
                mock.patch.object(app, "_label_done", lambda *a, **k: (app._end_job(), done.append(a))):
            app.label_aavso(auto=True)
            end = time.time() + 90
            while not done and time.time() < end:
                app.update()
                time.sleep(0.02)
        self.assertTrue(done, "the solve ended")
        _cat, _chart, _stars, _match, solved, placed, _band, error = done[0][:8]
        self.assertIsNone(error)
        return solved, placed

    def test_a_donut_field_locks_without_a_marker(self):
        img, stars, x, y = field()
        solved, placed = self.solve(img, stars)
        self.assertIsNotNone(solved, "locked")
        self.assertGreaterEqual(solved["hits"], 20)
        off = [math.hypot(p[0] - a, p[1] - b) for p, a, b in zip(placed, x, y)]
        self.assertLess(np.median(off), 2.5)

    def test_the_plain_detections_are_the_fallback(self):
        img, stars, _x, _y = field()
        with mock.patch.object(core, "detect_defocused", return_value=[(5.0 * k, 7.0 * k) for k in range(1, 30)]):
            solved, _placed = self.solve(img, stars, marker=(1003.0, 741.0))
        self.assertIsNotNone(solved)
        self.assertGreaterEqual(solved["hits"], 6)

    def test_no_lock_is_reported_from_the_plain_detections(self):
        img, stars, _x, _y = field()
        wrong = field(seed=77)[1]
        said = []
        with mock.patch.object(self.app, "_job_words", lambda t, *a, **k: said.append(t)):
            solved, placed = self.solve(img, wrong, marker=(1003.0, 741.0))
        self.assertLess(solved["hits"] if solved else 0, 6)
        self.assertEqual(self.app._chart_diag["sources"], len(core.detect_sources(img)))
        self.assertEqual(len([t for t in said if "no lock at the target marker" in t]), 1, said)
        self.assertEqual(len([t for t in said if "star patterns" in t]), 1, said)

    def test_an_error_in_the_smoothed_detection_is_not_the_solves(self):
        img, stars, _x, _y = field()
        with mock.patch.object(core, "detect_defocused", side_effect=MemoryError), \
                mock.patch.object(self.ca.traceback, "print_exc"):
            solved, _placed = self.solve(img, stars, marker=(1003.0, 741.0))
        self.assertGreaterEqual(solved["hits"], 6)

    def test_a_sharp_field_is_solved_as_before(self):
        img, stars, _x, _y = field(ring=0.0)
        self.assertFalse(core.field_defocus(img)["donut"])
        with mock.patch.object(core, "detect_defocused") as whole:
            solved, _placed = self.solve(img, stars, marker=(1003.0, 741.0))
        whole.assert_not_called()
        self.assertGreaterEqual(solved["hits"], 20)

    # ---- 2. the telescope of a night added to a loaded series ------------------------------------------------------
    def load_series_site(self, lat="28.3003", lon="-16.5117", elevation="2390", focal=1048.0):
        """What Load series leaves in the boxes."""
        app = self.app
        before = {"lat": app.lat.get(), "lon": app.lon.get(), "elevation": app.elevation.get(), "observer": "JABA"}
        app._loading_meta = True
        app.lat.set(lat), app.lon.set(lon), app.elevation.set(elevation), app.focal_mm.set(focal)
        app.site_tz.set("Atlantic/Canary")
        app.observer.set("XYZ")
        app._loading_meta = False
        app._optics_before_series = {"focal_mm": 2900.0, "pixel_um": 3.76, "site_tz": "America/New_York"}
        app._site_before_series = (before, {"lat": lat, "lon": lon, "elevation": elevation, "observer": "XYZ"})

    def test_far_frames_under_their_own_series(self):
        app = self.app
        self.load_series_site()
        app.light_dir.set("lco")
        with tempfile.TemporaryDirectory() as tmp:
            app._header_setup(core.read_header(lco.write(os.path.join(tmp, "a.fits.fz"), **self.LCO)))
        self.assertEqual(app.telescope_name.get(), "")
        self.assertAlmostEqual(float(app.aperture_mm.get()), 350.0)
        self.assertEqual(app._frames_setup["kind"], "frames")
        self.assertEqual((app._own_setup["lat"], app._own_setup["focal_mm"], app._own_setup["telescope_name"],
                          app._own_setup["aperture_mm"], app._own_setup["site_tz"]),
                         (self.HOME["site_lat"], 2900.0, "iOptron 14 RC", "356", "America/New_York"))
        app._site_back_after_series()                   # Close series: the frames keep their site
        self.assertEqual((app.lat.get(), app.observer.get()), ("28.3003", "JABA"))
        app._restore_own_setup()
        self.assertEqual((app.lat.get(), app.elevation.get(), app.telescope_name.get()),
                         (self.HOME["site_lat"], "330", "iOptron 14 RC"))
        self.assertAlmostEqual(float(app.focal_mm.get()), 2900.0)

    def scan(self, folder, **kw):
        self.app.light_dir.set(folder)
        with tempfile.TemporaryDirectory() as tmp:
            self.app._header_setup(core.read_header(lco.write(os.path.join(tmp, "a.fits.fz"), **kw)))

    TEXAS = {"SITEID": "elp", "TELESCOP": "0m4-14", "INSTRUME": "sq31", "LATITUDE": 30.68, "LONGITUD": -104.015,
             "HEIGHT": 2030.0}

    def test_closing_a_series_leaves_the_frames_site(self):
        """Texas lights, then a Tenerife series, then Tenerife lights: Close series put Texas in the boxes, and the next
        scan kept it for the Tenerife telescope."""
        app = self.app
        self.scan("texas", **self.TEXAS)
        self.assertEqual(app.lat.get(), "30.6800")
        self.load_series_site()
        app._frames_setup = {"kind": "series", "folder": "texas"}
        self.scan("tenerife", **self.LCO)
        app._site_back_after_series()                                  # Close series
        self.assertEqual((app.lat.get(), app.lon.get(), app.elevation.get()), ("28.3003", "-16.5117", "2390"))
        self.scan("texas", **self.TEXAS)
        self.assertEqual(app.lat.get(), "30.6800")
        self.scan("tenerife", **self.LCO)
        self.assertEqual((app.lat.get(), app.lon.get()), ("28.3003", "-16.5117"))
        self.assertFalse([x for x in app.settings.get("frames_setups") or [] if "lat" in (x.get("values") or {})])

    def test_a_wrong_site_kept_for_an_lco_telescope_is_not_used(self):
        """The record an earlier 2.4.0 build left in the settings heals by itself."""
        app = self.app
        self.scan("tenerife", **self.LCO)
        st = app._frames_setup
        self.scan("texas", **self.TEXAS)
        app._store_frames_record(st["scope"], st["site"], "frames",
                                 {"lat": "30.6800", "lon": "-104.0150", "elevation": "2042",
                                  "site_tz": "America/Chicago"})
        self.scan("tenerife", **self.LCO)
        self.assertEqual((app.lat.get(), app.lon.get(), app.elevation.get()), ("28.3003", "-16.5117", "2390"))
        self.assertNotIn("Chicago", app.site_tz.get())
        app._remember_frames_setup()                                   # a photometry run files it again, clean
        rec = app._frames_record(app._frames_setup["scope"], app._frames_setup["site"])
        self.assertNotIn("lat", rec["values"])

    def test_your_own_frames_under_a_far_series(self):
        app = self.app
        self.load_series_site()
        app.light_dir.set("mine")
        app._header_setup({"EXPTIME": 60, "SITELAT": 35.303, "SITELONG": -81.9407, "SITEELEV": 330})
        self.assertEqual((app.lat.get(), app.telescope_name.get(), app.aperture_mm.get()),
                         (self.HOME["site_lat"], "iOptron 14 RC", "356"))
        self.assertAlmostEqual(float(app.focal_mm.get()), 2900.0)
        self.assertIsNone(app._own_setup)

    def test_closing_your_own_sites_older_series_puts_your_elevation_back(self):
        app = self.app
        self.load_series_site(lat="35.3000", lon="-81.9400", elevation="280", focal=2900.0)
        app.light_dir.set("mine")
        app._header_setup({"EXPTIME": 60, "SITELAT": 35.303, "SITELONG": -81.9407})
        app._site_back_after_series()
        self.assertEqual((app.lat.get(), app.elevation.get()), ("35.3030", "330"))

    def test_far_frames_after_your_own_sites_older_series(self):
        app = self.app
        self.load_series_site(lat="35.3000", lon="-81.9400", elevation="280", focal=2900.0)
        self.scan("tenerife", **self.LCO)
        app._restore_own_setup()
        self.assertEqual((app.lat.get(), app.elevation.get()), ("35.3030", "330"))

    def test_a_header_without_optics_keeps_the_series_ones(self):
        app = self.app
        with mock.patch.object(app, "_zone_from_site", return_value=False):
            self.load_series_site()
            app.light_dir.set("remote")
            app._header_setup({"EXPTIME": 60, "SITELAT": 28.3003, "SITELONG": -16.5117, "TELESCOP": "Remote 1 m"})
        self.assertAlmostEqual(float(app.focal_mm.get()), 1048.0)
        self.assertEqual((app.elevation.get(), app.site_tz.get()), ("2390", "Atlantic/Canary"))
        self.assertEqual(app._own_setup["focal_mm"], 2900.0)
        # another far telescope than the series': nothing of the series is used for it
        self.setUp()
        with mock.patch.object(app, "_zone_from_site", return_value=False):
            self.load_series_site()
            app.light_dir.set("other")
            app._header_setup({"EXPTIME": 60, "SITELAT": 31.68, "SITELONG": -110.88, "TELESCOP": "Other"})
        self.assertAlmostEqual(float(app.focal_mm.get()), 2900.0)
        self.assertEqual(app.elevation.get(), "")

    def test_closing_a_far_series_puts_your_optics_and_zone_back(self):
        app = self.app
        self.load_series_site()
        app._site_back_after_series()
        self.assertEqual((app.lat.get(), app.elevation.get(), app.site_tz.get()),
                         (self.HOME["site_lat"], "330", "America/New_York"))
        self.assertAlmostEqual(float(app.focal_mm.get()), 2900.0)

    def real_load(self, lat, lon, elevation, zone, focal):
        """A real series file through the real Load."""
        app = self.app
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "s.cvseries")
            obs = [core.Obs(jd=2461402.32 + k * 0.001, mag=5.63, merr=0.001, cmag=-13.4, kmag=-11.3, airmass=1.2,
                            path=f"a{k}.fits", exptime=2.2, flux_var=1.0, flux_comp=1.0, night="JD2461402")
                   for k in range(5)]
            core.save_series(path, {"observer": "XYZ", "star_id": "HD 219134", "lat": lat, "lon": lon,
                                    "elevation": elevation, "site_tz": zone, "focal_mm": focal, "pixel_um": 3.76,
                                    "mode": "variables", "app_version": "2.4.0"}, obs)
            app._load_series_file(path, lambda *a, **k: None)
            app.update()

    def test_optics_not_saved_come_back_after_a_real_load(self):
        app = self.app
        app._loading_meta = True
        app.settings.pop("focal_mm"), app.settings.pop("pixel_um")
        app.focal_mm.set(2800.0), app.pixel_um.set(4.5)
        app._loading_meta = False
        self.real_load("28.3003", "-16.5117", "2390", "Atlantic/Canary", 1048.0)
        self.assertEqual(app.lat.get(), "28.3003")
        self.assertAlmostEqual(float(app.focal_mm.get()), 1048.0)
        app._site_back_after_series()
        self.assertEqual(app.lat.get(), self.HOME["site_lat"])
        self.assertEqual((float(app.focal_mm.get()), float(app.pixel_um.get())), (2800.0, 4.5))

    def test_a_second_far_series_gives_its_own_lights_what_their_header_lacks(self):
        app = self.app
        with mock.patch.object(app, "_zone_from_site", return_value=False):
            self.scan("tenerife", **self.LCO)
            self.real_load("48.1000", "11.6000", "520", "Europe/Berlin", 2000.0)
            app.light_dir.set("munich")
            app._header_setup({"EXPTIME": 60, "SITELAT": 48.1, "SITELONG": 11.6, "TELESCOP": "Munich"})
        self.assertAlmostEqual(float(app.focal_mm.get()), 2000.0)
        self.assertEqual((app.lat.get(), app.elevation.get()), ("48.1000", "520"))
        app._restore_own_setup()
        self.assertEqual((app.lat.get(), float(app.focal_mm.get())), (self.HOME["site_lat"], 2900.0))

    def test_a_second_series_after_your_own_lights(self):
        app = self.app
        mine = {"EXPTIME": 60, "SITELAT": 35.303, "SITELONG": -81.9407, "SITEELEV": 330}
        home = ("35.3030", "-81.9407", "330", "JABA", 2900.0, "America/New_York")

        def boxes():
            return (app.lat.get(), app.lon.get(), app.elevation.get(), app.observer.get(),
                    float(app.focal_mm.get()), app.site_tz.get())
        self.real_load("28.3003", "-16.5117", "2390", "Atlantic/Canary", 1048.0)
        app.light_dir.set("mine")
        app._header_setup(dict(mine))
        self.real_load("48.1000", "11.6000", "520", "Europe/Berlin", 2000.0)
        self.assertEqual(app.lat.get(), "48.1000")
        app._site_back_after_series()                     # closed with nothing scanned
        self.assertEqual(boxes(), home)
        self.setUp()
        self.real_load("28.3003", "-16.5117", "2390", "Atlantic/Canary", 1048.0)
        app.light_dir.set("mine")
        app._header_setup(dict(mine))
        self.real_load("48.1000", "11.6000", "520", "Europe/Berlin", 2000.0)
        app.light_dir.set("munich")
        app._header_setup({"EXPTIME": 60, "SITELAT": 48.1, "SITELONG": 11.6, "TELESCOP": "Munich"})
        self.assertEqual((app._own_setup["lat"], app._own_setup["elevation"]), ("35.3030", "330"))
        app._site_back_after_series()
        app.light_dir.set("mine")
        app._header_setup(dict(mine))
        self.assertEqual(boxes(), home)
        self.assertEqual(app.telescope_name.get(), "iOptron 14 RC")
        self.assertIsNone(app._own_setup)

    def test_lights_without_a_site_between_two_loads(self):
        """Tenerife lights, their series, lights whose header names no site (yours come back), the series again."""
        app = self.app
        self.scan("tenerife", **self.LCO)
        self.real_load("28.3003", "-16.5117", "2390", "Atlantic/Canary", 1048.0)
        app.light_dir.set("nosite")
        app._header_setup({"EXPTIME": 60})
        self.assertEqual(app.lat.get(), "35.3030")
        self.real_load("28.3003", "-16.5117", "2390", "Atlantic/Canary", 1048.0)
        self.scan("tenerife2", **self.LCO)
        self.assertEqual((app._own_setup["lat"], app.telescope_name.get()), ("35.3030", ""))
        app.light_dir.set("mine")
        app._header_setup({"EXPTIME": 60, "SITELAT": 35.303, "SITELONG": -81.9407, "SITEELEV": 330})
        self.assertEqual((app.lat.get(), app.elevation.get(), app.telescope_name.get()),
                         ("35.3030", "330", "iOptron 14 RC"))

    def test_microobservatory_frames_under_their_series(self):
        app = self.app
        pattern, sat = app.pattern.get(), app.sat_limit.get()
        self.load_series_site(lat="31.6800", lon="-110.8800", elevation="2340", focal=560.0)
        app.light_dir.set("mobs")
        header = {"EXPTIME": 60, "IM_SCALE": 5.0, "XBINNING": 2}
        app._setup_microobservatory(header, 10)
        self.assertEqual((app._own_setup["lat"], app._own_setup["focal_mm"]), (self.HOME["site_lat"], 2900.0))
        app._site_back_after_series()
        self.assertEqual((app.lat.get(), app.lon.get()), ("31.6800", "-110.8800"))
        app._setup_microobservatory(header, 10)
        self.assertEqual(app.lat.get(), "31.6800")
        app.lon.set("-111.5000")                          # typed over: a second Scan folders keeps it
        app._setup_microobservatory(header, 10)
        self.assertEqual(app.lon.get(), "-111.5000")
        app._restore_own_setup()
        self.assertEqual((app.lat.get(), app.telescope_name.get()), (self.HOME["site_lat"], "iOptron 14 RC"))
        app.pattern.set(pattern)
        app.sat_limit.set(sat)

    def test_a_series_of_your_own_site_changes_nothing(self):
        app = self.app
        self.load_series_site(lat="35.3000", lon="-81.9400", elevation="280", focal=2900.0)
        self.assertIsNone(app._own_under_series())
        app.lat.set("10.0")                              # typed over
        self.load_series_site()
        app.lat.set("12.5")
        self.assertIsNone(app._own_under_series())


if __name__ == "__main__":
    unittest.main()
