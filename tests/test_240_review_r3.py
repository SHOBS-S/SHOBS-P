"""2.4.0 independent code review of the Fable-findings build, R3 (Discovery, outside data, shared files, install):
one class per finding fixed (R3-2, R3-5 and R3-10 are in test_240_fable_g.py beside G-5)."""
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import photometry_core as core  # noqa: E402


class R3_1_RunTestFrameEvents(unittest.TestCase):
    def _field(self, excursion: bool, seed: int):
        rng = np.random.default_rng(seed)
        n_f, n_s = 100, 300
        mags = rng.uniform(10, 14, n_s)
        inst = mags[None, :] + rng.normal(0, 0.003, (n_f, n_s))
        if excursion:   # 4 frames on other pixels: each star its own flat-field offset
            inst[40:44, :] += rng.normal(0, 0.02, n_s)[None, :]
        return inst

    def test_white_noise_no_runs(self):
        st = core.field_variability(self._field(False, 1))
        self.assertEqual(int(np.sum(st["run"] >= core.RUN_MIN_POINTS)), 0)

    def test_pointing_excursion_no_false_runs(self):
        for seed in range(3):
            st = core.field_variability(self._field(True, seed))
            self.assertEqual(int(np.sum(st["run"] >= core.RUN_MIN_POINTS)), 0, seed)
            self.assertEqual(st["run_frames_out"], [40, 41, 42, 43])

    def test_a_real_dip_is_still_found(self):
        inst = self._field(True, 5)
        inst[80:86, 7] += 0.05   # one star's eclipse on ordinary frames
        st = core.field_variability(inst)
        self.assertGreaterEqual(int(st["run"][7]), 5)


class R3_4_SharedFilesLineEndings(unittest.TestCase):
    def test_crlf_copy_still_matches(self):
        import shared_check
        with tempfile.TemporaryDirectory() as d:
            import json
            with open(os.path.join(ROOT, "shared_manifest.json"), encoding="utf-8") as fh:
                rows = [r["file"] for r in json.load(fh)["files"]]   # kit sync: every carried file
            for name in ["shared_manifest.json"] + rows:
                with open(os.path.join(ROOT, name), "rb") as fh:
                    data = fh.read()
                if name != "shared_manifest.json":
                    data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
                with open(os.path.join(d, name), "wb") as fh:
                    fh.write(data)
            self.assertEqual(shared_check.check(d), [])

    def test_gitattributes_keep_lf(self):
        with open(os.path.join(ROOT, ".gitattributes"), encoding="utf-8") as fh:
            text = fh.read()
        for name in ("shobs_update.py", "shobs_profile.py", "shobs_data_link.py"):
            self.assertIn(f"{name} text eol=lf", text)


class R3_6_NightOfWraps(unittest.TestCase):
    def test_278_east_is_82_west(self):
        import onsky_log as ol
        jd = 2461381.5 + 1 / 24
        self.assertEqual(ol.night_of(jd, 278.0), ol.night_of(jd, -82.0))


class R3_19_SeriesVersion(unittest.TestCase):
    def test_not_an_int(self):
        for v in ("2", 2.0, True, 0):
            self.assertTrue(core.series_format_problem({"format": core.SERIES_FORMAT, "version": v}), v)
        self.assertEqual(core.series_format_problem({"format": core.SERIES_FORMAT, "version": 1}), "")
        self.assertEqual(core.series_format_problem({"points": []}), "")   # an older file with no keys


class R3_12_TrendCheckCanBeSaved(unittest.TestCase):
    def test_save_block(self):
        import neighbors_ui as nu
        win = nu.NeighborsWindow.__new__(nu.NeighborsWindow)
        win.app = type("A", (), {"last_scan": None})()
        win.scan = {"candidates": [3]}
        win.scan_index = 3
        win.result = {"period": 0.17, "drift": True}
        self.assertEqual(win._save_block(), "")
        win.result = {"period": None}
        self.assertIn("no period or trend", win._save_block())


class R3_15_SelftestLeavesNothing(unittest.TestCase):
    def test_scratch_removed_at_exit(self):
        with open(os.path.join(ROOT, "selftest.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('shutil.rmtree(SCRATCH["dir"], ignore_errors=True)', src)


class R3_17_ReleaseVersion(unittest.TestCase):
    def test_readme_and_citation_say_the_app_version(self):
        import re
        with open(os.path.join(ROOT, "clearv_app.py"), encoding="utf-8") as fh:
            ver = re.search(r'^APP_VERSION = "([^"]+)"', fh.read(), re.M).group(1)
        with open(os.path.join(ROOT, "README.txt"), encoding="utf-8") as fh:
            self.assertIn(ver, fh.readline())
        with open(os.path.join(ROOT, "CITATION.cff"), encoding="utf-8") as fh:
            self.assertIn(f'version: "{ver}"', fh.read())


if __name__ == "__main__":
    unittest.main()
