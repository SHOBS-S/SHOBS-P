"""2.4.0 Fable review D items (SHOBS-P parts): D5 format keys, D10 busy bars, D12 FLUX bench gain."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import photometry_core as core  # noqa: E402


class TestD5SeriesFormat(unittest.TestCase):
    def test_saved_series_names_its_format(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.cvseries")
            core.save_series(p, {"star_id": "X"}, [])
            doc = json.load(open(p, encoding="utf-8"))
            self.assertEqual(doc["format"], "shobs-p-series")
            self.assertEqual(doc["version"], 1)
            meta, obs = core.load_series(p)
            self.assertEqual(meta["star_id"], "X")

    def test_old_file_without_format_reads(self):
        self.assertEqual(core.series_format_problem({"version": 1, "meta": {}, "observations": []}), "")
        self.assertEqual(core.series_format_problem({"meta": {}}), "")

    def test_newer_file_is_left_alone_with_a_sentence(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.cvseries")
            json.dump({"format": "shobs-p-series", "version": 2, "meta": {}, "observations": []}, open(p, "w"))
            before = open(p, "rb").read()
            with self.assertRaises(ValueError) as cm:
                core.load_series(p)
            self.assertIn("newer SHOBS-P", str(cm.exception))
            self.assertEqual(open(p, "rb").read(), before)

    def test_other_format_refused(self):
        self.assertIn("not a SHOBS-P series", core.series_format_problem({"format": "shobs-sched-schedule"}))
        self.assertIn("not a SHOBS-P series", core.series_format_problem([1, 2]))


class TestD5SettingsFormat(unittest.TestCase):
    def test_settings_file_names_its_format_and_load_strips_it(self):
        import clearv_app as ca
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "settings.json")
            old = ca.SETTINGS_FILE
            ca.SETTINGS_FILE = path
            try:
                fake = type("F", (), {})()
                fake.settings = {"site_lat": 35.3, "format": "junk"}
                ca.App._save_settings(fake)
                doc = json.load(open(path, encoding="utf-8"))
                self.assertEqual(doc["format"], "shobs-p-settings")
                self.assertEqual(doc["format_version"], 1)
                self.assertEqual(doc["site_lat"], 35.3)
                self.assertEqual(list(doc)[:2], ["format", "format_version"])
                got = ca.App._load_settings(fake)
                self.assertNotIn("format", got)
                self.assertNotIn("format_version", got)
                self.assertEqual(got["site_lat"], 35.3)
            finally:
                ca.SETTINGS_FILE = old



class TestD10BusyBars(unittest.TestCase):
    def test_spacer_lets_the_words_come_back(self):
        import tkinter as tk
        from tkinter import ttk
        import busy_bar
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("no display")
        try:
            row = ttk.Frame(root)
            row.pack(fill="x")
            bar = busy_bar.BusyBar(row, label_style="TLabel", frame_style="TFrame")
            bar.pack(side="left")
            words = ttk.Label(row, text="Ready")
            words.pack(side="left")
            tok = bar.begin("Working…")
            bar.show_now()
            root.update()
            self.assertGreater(words.winfo_x(), 20)
            bar.end(tok)
            root.update()
            self.assertLessEqual(words.winfo_x(), 2)
        finally:
            root.destroy()

    def test_dialog_bar_style_is_house_green(self):
        import clearv_app as ca
        src = open(os.path.join(HERE, "clearv_app.py"), encoding="utf-8").read()
        i = src.index('style.configure("Card.Horizontal.TProgressbar", background=BUSY_GREEN')
        self.assertGreater(i, 0)
        self.assertTrue(ca.BUSY_GREEN)


class TestD12FluxBenchGain(unittest.TestCase):
    FX = {"e_per_adu": 0.5, "camera_id": "zwo-x__g100__o50__bin1", "source": "measured"}

    def setup_(self, **kw):
        args = dict(header={}, binning=1, pattern=core.MONO, mode="", flat=None, bias_removed=True,
                    precalibrated=False)
        args.update(kw)
        return core.photon_noise_setup(**args)

    def test_used_when_no_egain_and_no_measurement(self):
        st = self.setup_(flux_gain=self.FX, remembered={"e_per_adu": 2.0, "nights": 3, "last": "1Dec26"},
                         sky_k=1.2)
        self.assertEqual(st["source"], "FLUX")
        self.assertAlmostEqual(st["e_per_adu"], 0.5)
        self.assertAlmostEqual(st["k_median"], 0.5)
        self.assertIn("SHOBS-FLUX camera profile", st["note"])
        self.assertEqual(st["flux_profile"], self.FX["camera_id"])

    def test_egain_wins(self):
        st = self.setup_(header={"EGAIN": 0.25}, flux_gain=self.FX)
        self.assertEqual(st["source"], "EGAIN")

    def test_tonights_sky_wins(self):
        meas = {"ok": True, "k": 3.0, "k_lo": 2.9, "k_hi": 3.1, "n_pairs": 20}
        st = self.setup_(flux_gain=self.FX, sky_meas=meas)
        self.assertEqual(st["source"], "sky")
        self.assertEqual(st["sky_method"], "measured")

    def test_not_for_precalibrated(self):
        st = self.setup_(flux_gain=self.FX, precalibrated=True)
        self.assertNotEqual(st["source"], "FLUX")

    def test_without_profile_remembered_still_used(self):
        st = self.setup_(remembered={"e_per_adu": 2.0, "nights": 3, "last": "1Dec26"})
        self.assertEqual(st.get("sky_method"), "remembered")

    def test_words(self):
        import sky_gain
        import transit_ui
        self.assertIn("SHOBS-FLUX", core._setup_text("photon_noise", {"source": "FLUX", "e_per_adu": 0.5}))
        self.assertIn("SHOBS-FLUX", transit_ui.gain_note({"source": "FLUX", "e_per_adu": 0.5, "k": 0.5}))
        words = sky_gain.flux_words("cam", None, {"source": "FLUX", "e_per_adu": 0.5}, 0.5, "measured", None, "", 1.0)
        self.assertIn("used for the error bars", words)


class TestX10FluxProfileWhy(unittest.TestCase):
    def test_newer_and_damaged_are_named(self):
        import clearv_app as ca
        import shobs_profile as sp
        with tempfile.TemporaryDirectory() as d:
            old = os.environ.get("SHOBS_DATA_HOME")
            os.environ["SHOBS_DATA_HOME"] = d
            try:
                cid = "zwo-x__g100__o50__bin1"
                self.assertEqual(ca.flux_camera_profile(cid), (None, "none"))
                path = sp.profile_path("cameras", cid, make=True)
                json.dump({"format": sp.CAMERA_FORMAT, "format_version": 99}, open(path, "w"))
                self.assertEqual(ca.flux_camera_profile(cid), (None, "newer"))
                open(path, "w").write("{half")
                self.assertEqual(ca.flux_camera_profile(cid), (None, "damaged"))
                self.assertIn("newer SHOBS-FLUX", ca.FLUX_PROFILE_WHY["newer"])
            finally:
                if old is None:
                    os.environ.pop("SHOBS_DATA_HOME", None)
                else:
                    os.environ["SHOBS_DATA_HOME"] = old


class TestX6CheckPython(unittest.TestCase):
    def test_font_cache_and_tk_backend_step(self):
        src = open(os.path.join(HERE, "shobs_check_python.py"), encoding="utf-8").read()
        self.assertIn("matplotlib.backends.backend_tkagg", src)
        self.assertIn("matplotlib.font_manager", src)


class TestX17ActionGreen(unittest.TestCase):
    def test_accent_is_house_green(self):
        import clearv_app as ca
        self.assertEqual(ca.ACTION_GREEN, "#2e7d32")
        src = open(os.path.join(HERE, "clearv_app.py"), encoding="utf-8").read()
        self.assertNotIn('style.configure("Accent.TButton", padding=(12, 6), background="#c47a2c"', src)


if __name__ == "__main__":
    unittest.main()
