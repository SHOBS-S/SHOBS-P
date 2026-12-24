"""2.4.0, John's list of 24 Dec 2026, from the first six LCO runs of HD 219134."""
import json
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
os.environ["SHOBS_P_NO_UPDATE_CHECK"] = "1"

import clearv_app  # noqa: E402
import lco_header  # noqa: E402
import lco_sample  # noqa: E402
import photometry_core as core  # noqa: E402
import test_240_n as N  # noqa: E402

App = clearv_app.App


class TestLcoMount(unittest.TestCase):
    """(1) the mount of an LCO telescope is known, whatever the Mount box was left at"""

    def mount(self, **kw):
        h = lco_header.translate(lco_sample.header(**kw))
        return core.detect_mount([h, dict(h)])

    def test_equatorial_and_alt_az(self):
        for tel, scope, want in (("0m4a", "0m4-15", core.MOUNT_GEM), ("1m0a", "1m0-08", core.MOUNT_GEM),
                                 ("2m0a", "2m0-01", core.MOUNT_ALTAZ)):
            d = self.mount(TELID=tel, TELESCOP=scope)
            self.assertEqual((d["mount"], d["sure"]), (want, True), scope)
        self.assertEqual(self.mount(TELID="", TELESCOP="0m4-15")["mount"], core.MOUNT_GEM)

    def test_wins_over_the_box_without_asking_to_change_it(self):
        used, note = core.resolve_mount(self.mount(), core.MOUNT_ALTAZ)
        self.assertEqual(used, core.MOUNT_GEM)
        self.assertIn("kept for other lights", note)
        self.assertNotIn("your own telescope", note)
        self.assertIn("Mount: equatorial from the headers", note)

    def test_other_lights_as_before(self):
        self.assertIsNone(core.detect_mount([{"TELESCOP": "EQ8-R"}])["mount"])
        own = {"mount": core.MOUNT_ALTAZ, "sure": True, "why": "x"}
        self.assertIn("your own telescope", core.resolve_mount(own, core.MOUNT_GEM)[1])


class TestOddSizes(unittest.TestCase):
    """(5) calibration frames of another size are left out and named"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def frame(self, name, shape):
        from astropy.io import fits
        p = os.path.join(self.tmp.name, name)
        fits.PrimaryHDU(np.zeros(shape, np.uint16)).writeto(p)
        return p

    def test_left_out_and_named_in_one_line(self):
        light = self.frame("light.fits", (40, 60))
        full = [self.frame(f"b{i}.fits", (40, 60)) for i in range(3)]
        small = [self.frame(f"s{i}.fits", (20, 20)) for i in range(6)]
        keep, odd = core.same_size_frames({"bias": full[:2] + small + full[2:], "flat": full, "dark": []}, light)
        self.assertEqual(keep, {"bias": full, "flat": full, "dark": []})
        self.assertEqual(core.odd_size_text(odd),
                         "Calibration frames of another size than the lights (60x40 px) are left out: 6 bias frames "
                         "(20x20 px: s0.fits, s1.fits, s2.fits, s3.fits and 2 more).")

    def test_a_whole_set_of_another_size_is_left_to_the_usual_message(self):
        light = self.frame("light.fits", (40, 60))
        small = [self.frame(f"s{i}.fits", (20, 20)) for i in range(2)]
        self.assertEqual(core.same_size_frames({"bias": small}, light), ({"bias": small}, {}))

    def test_lco_overscan_does_not_count(self):
        raw = lco_sample.write(os.path.join(self.tmp.name, "a.fits.fz"))
        self.assertEqual(core.frame_size(raw)[::-1], core.read_fits(raw)[0].shape)

    def test_unreadable_stays(self):
        light = self.frame("light.fits", (40, 60))
        bad = os.path.join(self.tmp.name, "bad.fits")
        with open(bad, "wb") as fh:
            fh.write(b"nope")
        self.assertEqual(core.same_size_frames({"bias": [bad, light]}, light)[0]["bias"], [bad, light])


class TestBrowseFolders(unittest.TestCase):
    """(6) the folder rules without a window"""

    def test_one_level_above_never_the_drive(self):
        with tempfile.TemporaryDirectory() as tmp:
            bias = os.path.join(tmp, "10Nov26", "Bias")
            masters = os.path.join(bias, core.MASTER_DIR)
            os.makedirs(masters)
            mf = os.path.join(masters, "m.fits")
            open(mf, "w").close()
            up = clearv_app.folder_above
            self.assertEqual(up(bias), os.path.dirname(bias))
            self.assertEqual(up(mf), os.path.dirname(bias))
            self.assertEqual(up(os.path.join(tmp, "gone")), "")
            self.assertEqual(up(""), "")
            with mock.patch.object(clearv_app.os.path, "isdir", lambda p: True):
                top = os.path.join(os.path.abspath(os.sep), "Masters")
                self.assertEqual(up(top), top)


class TestLargerAperture(unittest.TestCase):
    """(4) Suggest... is not named when the aperture is already its own"""
    DONUT = {"donut": True, "radius": 9.36, "r95": 14.2}

    def test_words(self):
        sug = core.donut_apertures(self.DONUT)["radius"]
        words = App._larger_aperture_words
        self.assertIn("Try a larger aperture (Suggest…)", words(sug - 2, self.DONUT))
        self.assertIn("already as large as Suggest…", words(sug, self.DONUT))
        self.assertIn("already as large as Suggest…", words(30, self.DONUT))
        self.assertIn("Try a larger aperture (Suggest…)", words(8, None))


@unittest.skipUnless(N.HAVE_TK, "needs a display")
class TestOnTheImage(N.PlaceBase):
    def star(self, name, mag, **kw):
        return dict({"auid": name, "label": f"{mag:.1f}", "mag": mag, "mags": {"V": mag}}, **kw)

    def test_known_magnitude_picks_the_star(self):
        """(8) a V 12 catalog star in reach does not keep a V 10 comp off its star; a V 10.3 one still does"""
        for rival, centered in ((12.0, True), (10.3, False)):
            app, _f = self._setup(extra=[(300.0, 340.0, 10.0)],
                                  chart_extra=[(309.0, 340.0, self.star("TYC 1-1-1", 10.0)),
                                               (303.0, 333.0, self.star("TYC 1-2-1", rival))])
            app.radius.set(12); app.sky_in.set(16); app.sky_out.set(22)
            c = app._center_placed((309.0, 340.0), rd=self._rd(309.0, 340.0), mag="10.0", name="TYC 1-1-1")
            self.assertEqual(c["centered"], centered, c)
            if centered:
                self.assertLess(math.hypot(c["xy"][0] - 300.0, c["xy"][1] - 340.0), 0.5)
            else:
                self.assertEqual(c["why"], "several")

    def test_without_a_magnitude_as_before(self):
        app, _f = self._setup(extra=[(300.0, 340.0, 10.0)],
                              chart_extra=[(309.0, 340.0, self.star("TYC 1-1-1", 10.0)),
                                           (303.0, 333.0, self.star("TYC 1-2-1", 12.0))])
        app.radius.set(12); app.sky_in.set(16); app.sky_out.set(22)
        self.assertEqual(app._center_placed((309.0, 340.0), rd=self._rd(309.0, 340.0))["why"], "several")

    def test_color_warning_when_the_catalog_place_is_far_off(self):
        """(2) the comp's own color, not the catalog star within 8 px"""
        app, _f = self._setup(extra=[(300.0, 340.0, 11.0)], chart_extra=[
            (311.0, 340.0, self.star("TYC 1-1-1", 11.0, catalog="Tycho-2", mags={"V": 11.0, "B": 11.02}))])
        app._target_bv = 1.01
        app.comp_xy = (300.0, 340.0)
        app.comp_name.set("TYC 1-1-1")
        self.assertIsNone(app._chart_star_at(app.comp_xy))
        self.assertIn("⚠ B−V 0.02 against the target's 1.01", app._comp_brightness_note("comp", app.comp_xy))

    def test_neighbor_note_says_how_bright(self):
        app, _f = self._setup(extra=[(300.0, 340.0, 10.0), (311.0, 340.0, 12.0)], chart_extra=[
            (296.0, 340.0, self.star("TYC 1-1-1", 10.0)), (307.0, 340.0, self.star("TYC 1-2-1", 12.0))])
        app.radius.set(14); app.sky_in.set(18); app.sky_out.set(24)
        app.comp_name.set("TYC 1-1-1")
        app.comp_xy = (300.0, 340.0)
        _o, lines = self._logged(lambda: app._neighbor_at_pick("comp"))
        self.assertTrue(lines and "V 12.00, 2.0 mag fainter, adds 16 %" in lines[0], lines)

    def _corner(self, watch_mag=None):
        """(9) as LCO sq41, TYC 3993-517-1: the catalog position most of the aperture radius off the star, and a noise
        bump (5 sigma) beside it. A real one in the image, so every centering sees it."""
        app, _f = self._setup(extra=[(300.0, 340.0, 11.0)],
                              chart_extra=[(309.0, 340.0, self.star("TYC 1-1-1", watch_mag or 11.0))])
        app.preview[339:342, 309:312] += 25.0
        app.radius.set(10); app.sky_in.set(14); app.sky_out.set(20)
        return app

    def on_star(self, xy):
        self.assertLess(math.hypot(xy[0] - 300.0, xy[1] - 340.0), 0.6, xy)

    def test_a_spot_on_noise_beside_the_star(self):
        app = self._corner()
        old = core.recenter(app.preview, 309.0, 340.0, 10.0)
        self.assertGreater(math.hypot(old[0] - 300.0, old[1] - 340.0), 5.0, "the bump must win the plain centering")
        rd = self._rd(309.0, 340.0)
        x, y, ok = app._measured_spot(309.0, 340.0, 10.0, 3.0, rd, 11.0, "TYC 1-1-1")
        self.assertTrue(ok)
        self.on_star((x, y))
        self.assertEqual(app._measured_spot(309.0, 340.0, 10.0, 3.0, rd, 13.5, "TYC 1-1-1"), (309.0, 340.0, False))

    def test_a_variable_watch_star_and_one_marked_by_hand(self):
        self._setup()
        rd = self._rd(309.0, 340.0)
        app = self._corner(watch_mag=10.0)            # 1 mag fainter tonight than the catalog says
        with mock.patch.object(app, "watch_list", [{"name": "W", "ra": rd[0], "dec": rd[1], "mag": 10.0}]):
            self.on_star(app._watch_spot(309.0, 340.0, 10.0, "W"))
        app, _f = self._setup(extra=[(300.0, 340.0, 11.0)])
        app.radius.set(10); app.sky_in.set(14); app.sky_out.set(20)
        app.chart_placed, app.chart_solution = [], None        # no plate solution: the 2.2.8 centering, as before
        with mock.patch.object(app, "watch_list", [{"name": "W"}]):
            self.assertEqual(app._watch_spot(309.0, 340.0, 10.0, "W"), core.recenter(app.preview, 309.0, 340.0, 10.0)[:2])
            self.on_star(app._watch_spot(309.0, 340.0, 10.0, "W"))

    def test_a_faint_star_beside_a_brighter_one_keeps_its_place(self):
        """The mirror case (Fable round 2): the faint light under the marker IS the star; the clear one is a neighbor"""
        self._setup()
        rd = self._rd(300.0, 340.0)
        for near_v in (13.0, 15.0, 16.4):
            for d in (9.0, 10.5):
                for charted in (False, True):
                    nb = [(300.0 + d, 340.0, self.star("NB", near_v))] if charted else []
                    app, _f = self._setup(extra=[(300.0, 340.0, 17.0), (300.0 + d, 340.0, near_v)],
                                          chart_extra=[(300.0, 340.0, self.star("S", 17.0))] + nb)
                    app.radius.set(8); app.sky_in.set(12); app.sky_out.set(18)
                    old = core.recenter(app.preview, 300.2, 340.1, 8.0)[:2]
                    if math.hypot(old[0] - 300.0, old[1] - 340.0) > 1.5:
                        continue                                 # no light of its own to find here
                    words = (near_v, d, charted)
                    self.assertEqual(app._measured_spot(300.2, 340.1, 8.0, 3.8, rd, 17.0, "S"), (*old, True), words)
                    for cat in (None, 16.0):                     # a watch star: not in the catalogs, or varying
                        app.chart_placed = [p for p in app.chart_placed if p[2]["auid"] != "S"] + (
                            [(300.0, 340.0, self.star("S", cat, ra=rd[0], dec=rd[1]))] if cat else [])
                        with mock.patch.object(app, "watch_list", [{"name": "W", "ra": rd[0], "dec": rd[1]}]):
                            self.assertEqual(app._watch_spot(300.2, 340.1, 8.0, "W"), old, words)

    def test_series_placement_never_hops_without_its_magnitude(self):
        app, _f = self._setup(extra=[(300.0, 340.0, 10.5)])
        app.radius.set(8); app.sky_in.set(12); app.sky_out.set(18)
        x, y = app._project_to_frame(*self._rd(309.5, 340.0))
        want = core.recenter(app.preview, 309.5, 340.0, 8.0)
        self.assertAlmostEqual(x, want[0] if want[2] <= 8 else 309.5, places=6)

    def test_a_well_placed_star_as_before(self):
        app, field = self._setup()
        for x, y, v in field[:8]:
            sx, sy, ok = app._measured_spot(x + 0.6, y - 0.4, 5.0, 3.0, self._rd(x, y), v)
            self.assertTrue(ok)
            want = core.recenter(app.preview, x + 0.6, y - 0.4, 5.0)
            self.assertEqual((sx, sy), want[:2])

    def test_series_load_waits_for_the_photometry_page(self):
        """(7) from Input or Output the last image is left alone; opening Photometry solves it again"""
        app, ca = self.app, self.ca
        for step in (ca.STEP_INPUT, ca.STEP_OUTPUT):
            self._setup()
            app.show_step(step)
            app.series_path = "/tmp/x.cvseries"
            placed, calls = list(app.chart_placed), []
            with mock.patch.object(app, "_auto_solve", lambda: calls.append(1)):
                app._resolve_for_loaded_series()
                self.assertEqual(app.chart_placed, placed)
                app.show_step(ca.STEP_BLINK)
                self.assertEqual(app.chart_placed, placed)
                app.show_step(ca.STEP_PHOTO)
                self.assertEqual(app.chart_placed, [])
                t0 = time.time()
                while not calls and time.time() - t0 < 5:
                    app.update()
                self.assertTrue(calls)
        # a job is running when the page opens: solved when it ends
        self._setup()
        app.show_step(ca.STEP_INPUT)
        app.series_path = "/tmp/x.cvseries"
        app._resolve_for_loaded_series()
        later = []
        with mock.patch.object(app, "busy", True), mock.patch.object(app, "after", lambda ms, fn=None, *a: later.append(fn)):
            app.show_step(ca.STEP_PHOTO)
            app._series_due_check()
        self.assertTrue(app._series_due())
        self.assertEqual(later.count(app._series_due_again), 1)
        with mock.patch.object(app, "_auto_solve", lambda: None):
            app._series_due_again()
        self.assertEqual(app.chart_placed, [])
        self.assertFalse(app._series_due_timer)
        # new frames calibrated meanwhile: the note is about an image that is gone
        self._setup()
        app.show_step(ca.STEP_INPUT)
        app.series_path = "/tmp/x.cvseries"
        app._resolve_for_loaded_series()
        app._preview_token += 1
        app._auto_solved_for = app._preview_token
        placed = list(app.chart_placed)
        app.show_step(ca.STEP_PHOTO)
        self.assertEqual(app.chart_placed, placed)
        app.series_path = ""

    def test_browse_rule(self):
        """(6) on the real window: every frame box, and the last folder kept in the settings"""
        app = self.app
        with tempfile.TemporaryDirectory() as tmp:
            made = {}
            for k in ("Bias", "Dark", "Flat", "Lights", "Dark flats"):
                made[k] = os.path.join(tmp, k + "Set", k)
                os.makedirs(made[k])
            boxes = {"Bias": app.bias_dir, "Dark": app.dark_dir, "Flat": app.flat_dir, "Lights": app.light_dir,
                     "Dark flats": app.darkflat_dir}
            for b in boxes.values():
                b.set("")
            app.settings.pop("last_frames_folder", None)
            try:
                with mock.patch.object(clearv_app.filedialog, "askdirectory", lambda **k: made["Bias"]):
                    app._browse(app.bias_dir, "Bias")
                self.assertEqual(app.settings["last_frames_folder"], made["Bias"])
                with open(clearv_app.SETTINGS_FILE, encoding="utf-8") as fh:
                    self.assertEqual(json.load(fh)["last_frames_folder"], made["Bias"])
                for k, b in boxes.items():                     # filled: above its own; empty: above the last
                    self.assertEqual(app._browse_start(b, k), os.path.dirname(made["Bias"]), k)
                self.assertEqual(app._browse_start(app.bias_dir, "Bias", master=True), made["Bias"])
                app.flat_dir.set(made["Flat"])                 # the night already chosen comes first
                self.assertEqual(app._browse_start(app.light_dir, "Lights"), os.path.dirname(made["Flat"]))
                self.assertEqual(app._browse_start(app.dark_dir, "Dark"), os.path.dirname(made["Bias"]))
                # canceled: nothing remembered
                with mock.patch.object(clearv_app.filedialog, "askdirectory", lambda **k: ""):
                    app._browse(app.dark_dir, "Dark")
                self.assertEqual(app.settings["last_frames_folder"], made["Bias"])
            finally:
                for b in boxes.values():
                    b.set("")
                app.settings.pop("last_frames_folder", None)


if __name__ == "__main__":
    unittest.main()
