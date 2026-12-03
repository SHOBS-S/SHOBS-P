"""2.4.0 step 9 (SHOBS-DATA M6, John 3 Dec 2026): SHOBS-P reads SHOBS-DATA (a convenience only).

- folder and file pickers open at the folder in the box, else SHOBS-DATA's library;
- on the Input page, SHOBS-DATA's quality check of the lights: its verdict, and an offer to leave out the frames it
  marks cloud-hit (default keep; never silent; they become rejected frames Blink can bring back; Put them back undoes);
- with no SHOBS-DATA (no settings, no results file) nothing shows and nothing changes (the stand-alone rule)."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import clearv_app                 # noqa: E402
import shobs_data_link as link    # noqa: E402

App = clearv_app.App
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _night(root, n=10, cloud=(3, 4, 5), checked=None, verdict="marginal"):
    night = os.path.join(root, "Variables", "S033", "2Dec26")
    lights = os.path.join(night, "Lights")
    os.makedirs(lights, exist_ok=True)
    names = [f"Light_S033_{i:04d}.fit" for i in range(1, n + 1)]
    for nm in names:
        with open(os.path.join(lights, nm), "wb") as fh:
            fh.write(b"SIMPLE  =                    T" + b" " * 50)
    names_checked = names if checked is None else names[:checked]
    res = {"format": "shobs-data-quality", "format_version": 1, "written_by": "SHOBS-DATA 0.5.0",
           "checked": "2026-12-03T21:20:00Z", "verdict": verdict, "summary": "Cloud 19:23–19:48.",
           "frames": [{"file": nm, "cloud": i + 1 in cloud} for i, nm in enumerate(names_checked)],
           "checks": [], "notes": []}
    with open(os.path.join(night, "night_quality.json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh)
    return lights, [os.path.join(lights, nm) for nm in names]


class TestLinkCopy(unittest.TestCase):
    def test_same_file_as_shobs_data(self):
        self.assertEqual(link.SHOBS_DATA_LINK_VERSION, "1.0.0")   # raise with a new copy from SHOBS-DATA

    def test_no_shobs_data_no_library(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"SHOBS_DATA_HOME": d}):
            self.assertEqual(link.library(), "")
            self.assertEqual(link.start_folder(""), "")
            self.assertIsNone(link.find_quality(d))


class TestInputPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        clearv_app.LOG_FILE = os.path.join(tempfile.gettempdir(), "shobs_p_test_240_step9_data.log")
        cls.home = tempfile.TemporaryDirectory()
        cls.env = mock.patch.dict(os.environ, {"SHOBS_DATA_HOME": cls.home.name})
        cls.env.start()
        with mock.patch.object(App, "_save_settings", lambda *a, **k: None):
            cls.app = App()
        cls.app.withdraw()
        cls.app._save_settings = lambda *a, **k: None

    @classmethod
    def tearDownClass(cls):
        try:
            cls.app.destroy()
        except Exception:
            pass
        cls.env.stop()
        cls.home.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app.rejected = set()
        self.app._dq_left_out = set()
        self.app.light_dir.set("")
        self.app._update_data_quality()

    def tearDown(self):
        self.app.light_dir.set("")
        self.tmp.cleanup()

    def _show(self, lights):
        self.app.light_dir.set(lights)
        self.app._update_data_quality()
        self.app.update_idletasks()

    def test_nothing_without_a_check(self):
        lights = os.path.join(self.tmp.name, "Lights")
        os.makedirs(lights)
        self._show(lights)
        self.assertEqual(self.app.data_quality_note.get(), "")
        self.assertFalse(self.app.data_quality_label.winfo_manager())
        self.assertFalse(self.app.data_quality_button.winfo_manager())
        self.assertEqual(self.app.rejected, set())

    def test_verdict_shown_and_frames_kept_by_default(self):
        lights, paths = _night(self.tmp.name)
        self._show(lights)
        text = self.app.data_quality_note.get()
        self.assertIn("SHOBS-DATA quality check", text)
        self.assertIn("⚠ Marginal", text)
        self.assertIn("Cloud 19:23–19:48.", text)
        self.assertEqual(self.app.rejected, set())                 # nothing left out until asked
        self.assertEqual(self.app.data_quality_button.cget("text"), "Leave out the 3 cloud-hit frames")
        self.assertTrue(self.app.data_quality_button.winfo_manager())

    def test_leave_out_then_put_back(self):
        lights, paths = _night(self.tmp.name)
        self._show(lights)
        logged = []
        with mock.patch.object(self.app, "log", lambda t, **k: logged.append(t)):
            self.app._data_quality_pressed()
        self.assertEqual(self.app.rejected, set(paths[2:5]))
        self.assertTrue(any("Left out 3 frames" in t for t in logged), logged)
        self.assertIn("3 cloud-hit frames left out", self.app.data_quality_note.get())
        self.assertEqual(self.app.data_quality_button.cget("text"), "Put the 3 cloud-hit frames back")
        meta = self.app._meta()
        self.assertEqual(meta["data_quality"]["left_out"], 3)
        self.assertEqual(meta["data_quality"]["verdict"], "marginal")
        with mock.patch.object(self.app, "log", lambda t, **k: logged.append(t)):
            self.app._data_quality_pressed()
        self.assertEqual(self.app.rejected, set())
        self.assertTrue(any("Put back the 3 frames" in t for t in logged), logged)
        self.assertEqual(self.app.data_quality_button.cget("text"), "Leave out the 3 cloud-hit frames")

    def test_one_kept_in_blink_means_leave_out_the_rest(self):
        lights, paths = _night(self.tmp.name)
        self._show(lights)
        self.app._data_quality_pressed()
        self.app.rejected.discard(paths[3])                         # Blink brought one back
        self.app._update_data_quality()
        self.assertEqual(self.app.data_quality_button.cget("text"), "Leave out the 1 cloud-hit frame")
        self.app._data_quality_pressed()
        self.assertEqual(self.app.rejected, set(paths[2:5]))

    def test_put_back_never_undoes_a_blink_reject(self):
        lights, paths = _night(self.tmp.name)
        self._show(lights)
        self.app.rejected.add(paths[2])                             # rejected by hand in Blink first
        self.app._data_quality_pressed()                            # leaves out the other two
        self.assertEqual(self.app.rejected, set(paths[2:5]))
        self.assertEqual(self.app.data_quality_button.cget("text"), "Put the 2 cloud-hit frames back")
        self.app._data_quality_pressed()
        self.assertEqual(self.app.rejected, {paths[2]})             # the hand reject stays

    def test_all_rejected_by_hand_has_no_put_back(self):
        lights, paths = _night(self.tmp.name)
        self._show(lights)
        self.app.rejected.update(paths[2:5])
        self.app._update_data_quality()
        self.assertFalse(self.app.data_quality_button.winfo_manager())
        self.app._data_quality_pressed()
        self.assertEqual(self.app.rejected, set(paths[2:5]))

    def test_frames_added_after_the_check(self):
        lights, paths = _night(self.tmp.name, checked=8)
        self._show(lights)
        self.assertIn("2 frames came after the check and are not judged", self.app.data_quality_note.get())

    def test_clear_night_has_no_button(self):
        lights, paths = _night(self.tmp.name, cloud=(), verdict="ok")
        self._show(lights)
        self.assertIn("✔ Worth reducing", self.app.data_quality_note.get())
        self.assertFalse(self.app.data_quality_button.winfo_manager())

    def test_bad_file_is_named_and_never_acted_on(self):
        lights, paths = _night(self.tmp.name)
        with open(os.path.join(os.path.dirname(lights), "night_quality.json"), "w", encoding="utf-8") as fh:
            fh.write("{broken")
        self._show(lights)
        self.assertIn("not used (its results file can't be read)", self.app.data_quality_note.get())
        self.assertFalse(self.app.data_quality_button.winfo_manager())
        self.app._data_quality_pressed()
        self.assertEqual(self.app.rejected, set())

    def test_greyed_while_busy(self):
        lights, paths = _night(self.tmp.name)
        self._show(lights)
        busy = self.app.busy
        try:
            self.app.busy = True
            self.app._data_quality_pressed()
            self.assertEqual(self.app.rejected, set())
        finally:
            self.app.busy = busy

    def test_pickers_open_in_the_library(self):
        lib = os.path.join(self.tmp.name, "W")
        os.makedirs(lib)
        with open(os.path.join(self.home.name, "data_settings.json"), "w", encoding="utf-8") as fh:
            json.dump({"library": lib}, fh)
        try:
            seen = {}
            with mock.patch.object(clearv_app.filedialog, "askdirectory", lambda **k: seen.update(k) or ""):
                self.app._browse(self.app.light_dir, "Lights")
            self.assertEqual(seen.get("initialdir"), os.path.normpath(lib))
            other = os.path.join(self.tmp.name, "other")
            os.makedirs(other)
            self.app.light_dir.set(other)
            seen.clear()
            with mock.patch.object(clearv_app.filedialog, "askdirectory", lambda **k: seen.update(k) or ""):
                self.app._browse(self.app.light_dir, "Lights")
            self.assertEqual(seen.get("initialdir"), other)       # the box's own folder first
        finally:
            os.remove(os.path.join(self.home.name, "data_settings.json"))
        seen.clear()
        self.app.light_dir.set("")
        with mock.patch.object(clearv_app.filedialog, "askdirectory", lambda **k: seen.update(k) or ""):
            self.app._browse(self.app.light_dir, "Lights")
        self.assertNotIn("initialdir", seen)                       # no SHOBS-DATA: the picker's own default


if __name__ == "__main__":
    unittest.main()
