"""2.4.0, John's list of 24 Dec 2026, from the first six LCO runs of HD 219134."""
import json
import math
import os
import sys
import tempfile
import types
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

    def test_a_spot_beside_the_star_is_put_on_it_or_refused(self):
        """(9) LCO sq41, TYC 3993-517-1: the catalog position 0.9 of the aperture radius off the star"""
        app, _f = self._setup(extra=[(300.0, 340.0, 11.0)],
                              chart_extra=[(309.0, 340.0, self.star("TYC 1-1-1", 11.0))])
        app.radius.set(10); app.sky_in.set(14); app.sky_out.set(20)
        noise = {"x": 310.0, "y": 341.0, "shift": 1.4, "found": True, "peak_sigma": 1.6}
        real = core.recenter_info

        def bump(img, x, y, r, *a, **k):
            return dict(noise) if not a and not k else real(img, x, y, r, *a, **k)
        with mock.patch.object(core, "recenter_info", bump), \
                mock.patch.object(core, "recenter", lambda *a, **k: (310.0, 341.0, 1.4)):
            x, y, ok = app._measured_spot(309.0, 340.0, 10.0, 3.0, self._rd(309.0, 340.0), 11.0, "TYC 1-1-1")
            self.assertTrue(ok)
            self.assertLess(math.hypot(x - 300.0, y - 340.0), 0.5)
            # a star of another brightness there: not this one, so not measured as it
            self.assertEqual(app._measured_spot(309.0, 340.0, 10.0, 3.0, self._rd(309.0, 340.0), 13.5, "TYC 1-1-1"),
                             (309.0, 340.0, False))

    def test_a_well_placed_star_as_before(self):
        app, field = self._setup()
        for x, y, v in field[:8]:
            sx, sy, ok = app._measured_spot(x + 0.6, y - 0.4, 5.0, 3.0, self._rd(x, y), v)
            self.assertTrue(ok)
            want = core.recenter(app.preview, x + 0.6, y - 0.4, 5.0)
            self.assertEqual((sx, sy), want[:2])

    def test_series_load_waits_for_the_photometry_page(self):
        """(7) no solve of the old image from Input or Output; opening Photometry solves it"""
        app, _f = self._setup()
        calls = []
        for step, solves in ((self.ca.STEP_INPUT, False), (self.ca.STEP_OUTPUT, False), (self.ca.STEP_PHOTO, True)):
            self._setup()
            calls.clear()
            with mock.patch.object(app, "current_step", step), \
                    mock.patch.object(app, "after", lambda ms, fn=None, *a: calls.append(fn)):
                app._resolve_for_loaded_series()
            self.assertEqual(app._auto_solve in calls, solves, step)
            self.assertEqual(app.chart_placed, [])        # so show_step solves it when the page is opened
            self.assertIsNone(app._auto_solved_for)
            self.assertFalse(app.busy)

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
