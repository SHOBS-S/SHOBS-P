"""2.4.0: Las Cumbres Observatory headers (#158) and two telescopes on one evening (#159)."""
import hashlib
import os
import sys
import tempfile
import types
import unittest
import unittest.mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import clearv_app as ca  # noqa: E402
import lco_header  # noqa: E402
import lco_sample as lco  # noqa: E402
import onsky_log  # noqa: E402
import photometry_core as core  # noqa: E402

SHA = "2d63b93d705ac468349a87be1dddaabe79622aed8aa46894d0ac07b547aa9a72"
ELP = "LCO ELP 0m4-15 / sq41 ELP 0m4-15"
TFN = "LCO TFN 0m4-19 / sq32 TFN 0m4-19"


class TestLcoFrames(unittest.TestCase):
    """#158: LCO's own header names, in the keywords SHOBS-P reads."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def path(self, name):
        return os.path.join(self.tmp.name, name)

    def test_the_shared_copy(self):
        with open(lco_header.__file__, "rb") as fh:
            text = fh.read().replace(b"\r\n", b"\n")
        self.assertEqual(hashlib.sha256(text).hexdigest(), SHA,
                         "lco_header.py changed: change SHOBS-FLUX's copy and both tests' hash with it")

    def test_site_optics_gain_and_filter(self):
        h = core.read_header(lco.write(self.path("elp0m400-sq41-20261220-0112-e00.fits.fz")))
        self.assertEqual(core.header_site(h), (30.679967, -104.015036, 2042.08))
        opt = core.header_optics(h)
        self.assertEqual((opt["pixel_um"], opt["aperture_mm"]), (3.76, 350.0))
        self.assertAlmostEqual(opt["focal_mm"], 1048, delta=1)
        self.assertEqual(core.header_e_per_adu(h), 0.78)
        self.assertEqual(core.header_filter_value(h), "V")

    def test_frame_types(self):
        for obstype, cal in (("EXPOSE", False), ("BIAS", True), ("DARK", True), ("SKYFLAT", True)):
            p = lco.write(self.path(f"elp0m400-sq41-20261220-{obstype}.fits.fz").replace("BIAS", "b1").replace(
                "DARK", "d1").replace("SKYFLAT", "f1"), OBSTYPE=obstype)
            self.assertEqual(bool(core.is_calibration_frame(p)), cal, obstype)

    def test_most_of_the_folder_is_calibration(self):
        light = lco.write(self.path("elp0m400-sq41-20261220-0112-e00.fits.fz"))
        cal = [lco.write(self.path(f"elp0m400-sq41-20261220-{i:04d}-b00.fits.fz"), OBSTYPE="BIAS") for i in range(3)]
        keep, skipped, note = core.split_lights([light] + cal)
        self.assertEqual((keep, len(skipped), note), ([light], 3, ""))

    def test_overscan_is_no_sky(self):
        d, h = core.read_fits(lco.write(self.path("a-e00.fits.fz")))
        self.assertEqual(d.shape, (120, 200))                        # positions and masters as LCO wrote them
        cal = core.calibrate_frame(d, h, core.Masters())
        self.assertTrue(np.isfinite(cal[:112, :190]).all())
        self.assertTrue(np.isnan(cal[112:]).all() and np.isnan(cal[:, 190:]).all())
        half = core.calibrate_frame(core.bin_image(d, 2), h, core.Masters())
        self.assertTrue(np.isfinite(half[:56, :95]).all() and np.isnan(half[56:]).all())
        window = core.calibrate_frame(d[20:60, 20:60], h, core.Masters())   # a window of the frame is left alone
        self.assertTrue(np.isfinite(window).all())

    def test_an_ordinary_frame_is_unchanged(self):
        d = np.full((40, 60), 500.0, np.float32)
        out = core.calibrate_frame(d, {"TRIMSEC": "[1:50,1:30]", "NAXIS1": 60, "NAXIS2": 40}, core.Masters())
        self.assertTrue(np.isfinite(out).all())

    def test_amplifier_pieces(self):
        with self.assertRaisesRegex(ValueError, "4 pieces.*e91"):
            core.read_fits(lco.write(self.path("elp1m008-fa16-e00.fits.fz"), pieces=4))

    def test_onsky_log_reads_a_compressed_frame(self):
        p = lco.write(self.path("a-e00.fits.fz"))
        doc = onsky_log.fill_headers({"frames": [{"_path": p}]})
        self.assertEqual(doc["frames"][0]["ccd_temp_c"], 5.0)


def obs(night, jd):
    return types.SimpleNamespace(night=night, jd=jd)


class TestTwoTelescopesOneEvening(unittest.TestCase):
    """#159: the key is the evening, so a second telescope replaced the first."""

    def app(self, stored, mine, points):
        a = types.SimpleNamespace(observations=points, night_bin={n: {"instrument": i} for n, i in stored.items()},
                                  said=[])
        a.log = lambda t, *_a, **_k: a.said.append(t)
        a._lights_instrument = lambda: mine
        a._site_lon_deg = lambda: -104.0
        for name in ("night_key", "_night_key_for", "_stored_instrument", "_night_scope_word", "night_label"):
            setattr(a, name, types.MethodType(getattr(ca.App, name), a))
        a.lon = types.SimpleNamespace(get=lambda: "-104.0")
        return a

    def test_beside_not_instead(self):
        first = [obs("JD2461395", 2461395.31)]
        tonight = [obs("", 2461395.56)]
        a = self.app({"JD2461395": TFN}, ELP, first)
        self.assertEqual(a._night_key_for(tonight), "JD2461395b")
        self.assertIn("beside JD2461395", a.said[0])
        # both in the series: each run again finds its own
        both = first + [obs("JD2461395b", 2461395.56)]
        stored = {"JD2461395": TFN, "JD2461395b": ELP}
        self.assertEqual(self.app(stored, ELP, both)._night_key_for(tonight), "JD2461395b")
        self.assertEqual(self.app(stored, TFN.lower(), both)._night_key_for(tonight), "JD2461395")
        self.assertEqual(self.app(stored, "14in / mono", both)._night_key_for(tonight), "JD2461395c")

    def test_same_telescope_and_older_series_as_before(self):
        first = [obs("JD2461395", 2461395.31)]
        for stored, mine in ((ELP, ELP), ("", ELP), (ELP, "")):
            a = self.app({"JD2461395": stored}, mine, first)
            self.assertEqual(a._night_key_for([obs("", 2461395.56)]), "JD2461395")
            self.assertEqual(a.said, [])

    def test_labels_name_the_telescope(self):
        a = self.app({"JD2461395": TFN, "JD2461395b": ELP, "JD2461396": ELP}, ELP, [])
        self.assertIn("ELP", a.night_label("JD2461395b", short=True, jd=2461395.56))
        self.assertIn("TFN", a.night_label("JD2461395", short=True, jd=2461395.31))
        self.assertNotIn("(", a.night_label("JD2461396", short=True, jd=2461396.56))

    def test_adding_a_series_file(self):
        o = [obs("JD2461395", 2461395.56), obs("JD2461396", 2461396.56)]
        meta = {"night_binning": {"JD2461395": {"instrument": ELP}, "JD2461396": {"instrument": ELP}},
                "night_notes": {"JD2461395": "windy"}, "legacy_mixed_nights": ["JD2461395"]}
        got = core.separate_telescope_nights(o, meta, {"JD2461395": {"instrument": TFN},
                                                       "JD2461396": {"instrument": ELP}}, {"JD2461395", "JD2461396"})
        self.assertEqual(got, {"JD2461395": "JD2461395b"})
        self.assertEqual([x.night for x in o], ["JD2461395b", "JD2461396"])
        self.assertEqual(meta["night_notes"], {"JD2461395b": "windy"})
        self.assertEqual(meta["night_binning"]["JD2461395b"]["instrument"], ELP)
        self.assertEqual(meta["legacy_mixed_nights"], ["JD2461395b"])


if __name__ == "__main__":
    unittest.main()
