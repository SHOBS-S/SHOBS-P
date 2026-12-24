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

SHA = "8dd6d1845f248d78ca520a747e7320b983a18f3fb4de0f563296169f466ddefc"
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

    def test_overscan_is_left_out(self):
        p = lco.write(self.path("elp0m400-sq41-20261220-0112-e00.fits.fz"))
        d, h = core.read_fits(p)
        self.assertEqual(d.shape, (112, 190))
        self.assertGreater(float(d.min()), 400.0)
        self.assertEqual((h["NAXIS1"], h["NAXIS2"]), (190, 112))
        self.assertEqual((core.read_header(p)["NAXIS1"], core.read_header(p)["NAXIS2"]), (190, 112))
        self.assertTrue(lco_header.strip_words(dict(h, TRIMSEC="[25:200,1:112]")))
        self.assertFalse(lco_header.strip_words(h))

    def test_pointing_is_not_a_plate_solution(self):
        raw = core.read_header(lco.write(self.path("a-e00.fits.fz")))
        self.assertIsNone(core.header_wcs(raw))
        self.assertAlmostEqual(core.header_plate_scale(raw), 0.74)
        solved = core.read_header(lco.write(self.path("b-e91.fits.fz"), WCSERR=0, RLEVEL=91))
        self.assertIsNotNone(core.header_wcs(solved))

    def test_filters(self):
        for name, want in (("B", ("B", "B")), ("R", ("R", "R")), ("V", ("V", "V")), ("gp", ("SG", "SG")), ("w", None)):
            self.assertEqual(core.filter_from_header(lco_header.translate(lco.header(FILTER=name))), want, name)

    def test_frame_numbers(self):
        self.assertEqual(core.frame_number("elp0m400-sq41-20261220-0112-e00.fits.fz"), 112)
        self.assertEqual(core.frame_number("Light_HD_0222.fit"), 222)

    def test_lco_masters_are_refused(self):
        p = lco.write(self.path("elp0m415-sq41-20261220-bias-bin1x1.fits.fz"), OBSTYPE="BIAS", RLEVEL=91, ISMASTER=True)
        mask = lco.write(self.path("elp0m415-sq41-20260505-bpm-full_frame.fits.fz"), OBSTYPE="BPM")
        for q in (p, mask):
            with self.assertRaisesRegex(ValueError, "master file made by LCO"):
                core.prepare_masters([q], [], [], save=False)
            self.assertTrue(core.is_calibration_frame(q))

    def test_reduced_frame(self):
        p = lco.write(self.path("elp0m400-sq41-20261220-0112-e91.fits.fz"), RLEVEL=91, GAIN=1.0, SATURATE=46800.0)
        d, h = core.read_fits(p)
        self.assertEqual((d.shape, h["CALSTAT"]), ((112, 190), "BDF"))
        got = core.photon_noise_setup(h, 1, core.MONO, "luminance", precalibrated=True)
        self.assertEqual((got["source"], got["e_per_adu"]), ("EGAIN", 1.0))

    def test_saturation_follows_the_header(self):
        import types as t
        box, pat = {"v": 60000.0}, {"v": "RGGB"}
        a = t.SimpleNamespace(sat_source=t.SimpleNamespace(get=lambda: ""), sat_limit=None, said=[],
                              light_dir=t.SimpleNamespace(get=lambda: "x"), _own_setup=None,
                              pattern=t.SimpleNamespace(get=lambda: pat["v"], set=lambda v: pat.update(v=v)),
                              _read_mono_filter=lambda h: None, _box_number=lambda _b: box["v"],
                              _set_sat_box=lambda v: box.update(v=v))
        a.log = lambda s, **k: a.said.append(s)
        ca.App._lco_frames(a, lco_header.translate(lco.header(RLEVEL=91, SATURATE=46800.0)))
        self.assertEqual((box["v"], len(a.said), pat["v"]), (46800, 2, core.MONO))   # LCO's cameras are monochrome
        self.assertEqual(a._pattern_before_mobs["pattern"], "RGGB")                  # and yours comes back
        a._sat_typed_for = "x"                                       # a typed value stays
        ca.App._lco_frames(a, lco_header.translate(lco.header()))
        self.assertEqual(box["v"], 46800)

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


class TestScanFolders(unittest.TestCase):
    """The Input page's Scan folders on LCO lights, in the real window."""

    def test_monochrome_without_a_question(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with unittest.mock.patch.dict(os.environ, {"SHOBS_P_NO_UPDATE_CHECK": "1"}):
            app = ca.App()
        self.addCleanup(app.destroy)
        app.pattern.set("GRBG")
        for i in range(2):
            lco.write(os.path.join(tmp.name, f"elp0m400-sq41-20261220-{i:04d}-e00.fits.fz"))
        back = []
        app.light_dir.set(tmp.name)
        header = core.read_header(core.list_fits(tmp.name)[0])
        app._header_setup(header)
        app._lco_frames(header)
        self.assertEqual((app.pattern.get(), app._box_number(app.sat_limit)), (core.MONO, 60000))
        self.assertAlmostEqual(app._box_number(app.elevation), 2042, delta=1)
        app._pattern_before_mobs = {"folder": tmp.name, "pattern": "GRBG"}
        app.log = lambda t, *a, **k: back.append(t)
        app._header_setup(header)                                   # scanned again: yours stays set aside
        self.assertEqual(app.pattern.get(), core.MONO)
        app._pattern_back_after_mobs("other", {"BAYERPAT": "RGGB"})
        self.assertFalse(any("pattern back" in t for t in back), back)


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
        # a night stored under LCO's bare names is that telescope's; two sites never are one
        self.assertTrue(core.same_instrument("0m4-15 / sq41", ELP))
        self.assertFalse(core.same_instrument(ELP, ELP.replace("ELP", "TFN")))
        self.assertEqual(self.app({"JD2461395": "0m4-15 / sq41"}, ELP, first)._night_key_for(tonight), "JD2461395")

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
                                                       "JD2461396": {"instrument": ELP}},
                                             {"JD2461395": 2461395.31, "JD2461396": 2461396.56})
        self.assertEqual(got, {"JD2461395": "JD2461395b"})
        self.assertEqual([x.night for x in o], ["JD2461395b", "JD2461396"])
        self.assertEqual(meta["night_notes"], {"JD2461395b": "windy"})
        self.assertEqual(meta["night_binning"]["JD2461395b"]["instrument"], ELP)
        self.assertEqual(meta["legacy_mixed_nights"], ["JD2461395b"])

    def test_adding_a_file_that_letters_them_the_other_way(self):
        o = [obs("JD2461395", 2461395.31), obs("JD2461395b", 2461395.56)]
        meta = {"night_binning": {"JD2461395": {"instrument": TFN}, "JD2461395b": {"instrument": ELP}}}
        got = core.separate_telescope_nights(o, meta, {"JD2461395": {"instrument": ELP}}, {"JD2461395": 2461395.55})
        self.assertEqual([x.night for x in o], ["JD2461395c", "JD2461395"], got)

    def test_two_evenings_of_one_telescope_stay_two(self):
        o = [obs("JD2461001", 2461001.0), obs("JD2461001b", 2461001.92)]     # an older series' morning session, then 2.4.0
        meta = {"night_binning": {n: {"instrument": "a / b"} for n in ("JD2461001", "JD2461001b")}}
        got = core.separate_telescope_nights(o, meta, {"JD2461001": {"instrument": "a / b"}}, {"JD2461001": 2461001.0})
        self.assertEqual(got, {})

    def test_free_key_never_runs_out(self):
        taken = {"JD2461395"} | {f"JD2461395{c}" for c in "bcdefghijklmnopqrstuvwxyz"}
        self.assertEqual(core.free_night_key("JD2461395", taken), "JD2461395bb")


if __name__ == "__main__":
    unittest.main()
