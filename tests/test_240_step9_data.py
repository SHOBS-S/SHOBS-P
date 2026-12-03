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


# The link file's bytes (M6 review S11): a copy edited here without SHOBS-DATA fails this; a new master from SHOBS-DATA
# means a new hash here (and in SHOBS-FLUX's test).
LINK_SHA256 = "54e2bfac86a6ec737ce2aaa244470e4f12bf5b66b175a317e0825f48f598ea8b"


class TestLinkCopy(unittest.TestCase):
    def test_same_file_as_shobs_data(self):
        import hashlib
        self.assertEqual(link.SHOBS_DATA_LINK_VERSION, "1.0.0")   # raise with a new copy from SHOBS-DATA
        here = open(os.path.join(HERE, "shobs_data_link.py"), "rb").read()
        self.assertEqual(hashlib.sha256(here).hexdigest(), LINK_SHA256)
        master = os.path.join(os.path.dirname(HERE), "shobs-data", "shobs_data_link.py")
        if os.path.exists(master):                                   # a SHOBS-DATA checkout beside this one
            self.assertEqual(here, open(master, "rb").read())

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
        link.forget_library()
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
        self.app._dq_aside = set()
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
        rec = self.app._dq_record()                                  # what a run starting now records
        self.assertEqual(rec["left_out"], 3)
        self.assertEqual(rec["verdict"], "marginal")
        self.assertEqual(rec["checked_utc"], "2026-12-03T21:20:00Z")
        self.assertEqual(rec["left_out_files"], sorted(os.path.basename(p) for p in paths[2:5]))
        with mock.patch.object(self.app, "log", lambda t, **k: logged.append(t)):
            self.app._data_quality_pressed()
        self.assertEqual(self.app.rejected, set())
        self.assertTrue(any("Put back the 3 frames" in t for t in logged), logged)
        self.assertEqual(self.app.data_quality_button.cget("text"), "Leave out the 3 cloud-hit frames")

    def test_one_kept_in_blink_still_offers_put_back(self):
        lights, paths = _night(self.tmp.name)
        self._show(lights)
        self.app._data_quality_pressed()
        self.app.rejected.discard(paths[3])                         # Blink brought one back (by hand)
        self.app._rejected_changed(paths[3], by_hand=True)
        self.app._update_data_quality()
        self.assertEqual(self.app.data_quality_button.cget("text"), "Put the 2 cloud-hit frames back")   # N2
        self.app._data_quality_pressed()
        self.assertEqual(self.app.rejected, set())
        self.assertEqual(self.app.data_quality_button.cget("text"), "Leave out the 3 cloud-hit frames")

    def test_new_reduction_refreshes_and_a_stale_button_does_nothing(self):
        """M6 review M1: New reduction empties the rejected frames; the button must not then leave them out."""
        lights, paths = _night(self.tmp.name)
        self._show(lights)
        self.app.blink_paths = []
        self.app._data_quality_pressed()
        self.app.rejected = set()                                     # as _clear_per_star_state(all_rejected=True)
        # the button still shows "Put the 3 … back" until the refresh runs: a press now changes nothing
        self.assertEqual(self.app.data_quality_button.cget("text"), "Put the 3 cloud-hit frames back")
        self.app._data_quality_pressed()
        self.assertEqual(self.app.rejected, set())
        self.assertEqual(self.app.data_quality_button.cget("text"), "Leave out the 3 cloud-hit frames")

    def test_clear_per_star_state_schedules_a_refresh(self):
        lights, paths = _night(self.tmp.name)
        self._show(lights)
        self.app._data_quality_pressed()
        with mock.patch.object(self.app, "_data_quality_soon") as soon:
            self.app._clear_per_star_state(all_rejected=True)
        self.assertTrue(soon.called)
        self.assertIsNone(self.app._dq_run)

    def test_keep_then_reject_in_blink_is_the_users(self):
        """M6 review S2: Keep and Reject by hand in Blink, quickly: Put back must not un-reject it."""
        lights, paths = _night(self.tmp.name)
        self._show(lights)
        self.app._data_quality_pressed()
        self.app.blink_paths = list(paths)
        self.app.blink_index = 3
        with mock.patch.object(self.app, "show_blink", lambda *a, **k: None):
            self.app.keep_frame()
            self.app.reject_frame()
        self.app._update_data_quality()
        self.app._data_quality_pressed()                             # Put the 2 back
        self.assertEqual(self.app.rejected, {paths[3]})
        self.app.blink_paths = []

    def test_put_back_survives_a_series_reload(self):
        """M6 review S3: the frames the button left out come back as its own after Load series."""
        lights, paths = _night(self.tmp.name)
        self._show(lights)
        self.app._data_quality_pressed()
        rec = self.app._dq_record()
        meta = {"rejected": sorted(os.path.basename(p) for p in self.app.rejected), "data_quality": rec}
        self.app.rejected = set()
        self.app._dq_aside = set()
        names = set(meta["rejected"])
        restored = [p for p in paths if os.path.basename(p) in names]
        self.app.rejected.update(restored)
        dq = meta["data_quality"]
        self.app._dq_ours().update(p for p in restored if os.path.basename(p) in set(dq["left_out_files"]))
        self.app._update_data_quality()
        self.assertEqual(self.app.data_quality_button.cget("text"), "Put the 3 cloud-hit frames back")

    def test_series_load_code_restores_the_aside_frames(self):
        src = open(os.path.join(HERE, "clearv_app.py"), encoding="utf-8").read()
        self.assertIn('left = set(dq.get("left_out_files") or [])', src)
        self.assertIn('meta["data_quality"] = dict(self._dq_run)', src)

    def test_verdict_not_said_twice(self):
        lights, paths = _night(self.tmp.name, cloud=(), verdict="ok")
        res = os.path.join(os.path.dirname(lights), "night_quality.json")
        got = json.load(open(res, encoding="utf-8"))
        got["summary"] = "Clear all run. Worth reducing."
        json.dump(got, open(res, "w", encoding="utf-8"))
        self._show(lights)
        self.assertIn("✔ Worth reducing. Clear all run.", self.app.data_quality_note.get())
        self.assertNotIn("Clear all run. Worth reducing.", self.app.data_quality_note.get())

    def test_holder_takes_no_room_once_hidden(self):
        lights, paths = _night(self.tmp.name)
        self._show(lights)
        self.app.light_dir.set("")
        self.app._update_data_quality()
        self.app.update_idletasks()
        self.assertLessEqual(self.app._dq_holder.winfo_reqheight(), 2)

    def test_a_folder_used_again_shows_not_used(self):
        lights, paths = _night(self.tmp.name)
        res = os.path.join(os.path.dirname(lights), "night_quality.json")
        got = json.load(open(res, encoding="utf-8"))
        for f in got["frames"]:
            f["file"] = "Old_" + f["file"]
        json.dump(got, open(res, "w", encoding="utf-8"))
        self._show(lights)
        self.assertIn("not used (it was made for other frames than these)", self.app.data_quality_note.get())
        self.assertFalse(self.app.data_quality_button.winfo_manager())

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
        link.forget_library()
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
            link.forget_library()
        seen.clear()
        self.app.light_dir.set("")
        with mock.patch.object(clearv_app.filedialog, "askdirectory", lambda **k: seen.update(k) or ""):
            self.app._browse(self.app.light_dir, "Lights")
        self.assertNotIn("initialdir", seen)                       # no SHOBS-DATA: the picker's own default


if __name__ == "__main__":
    unittest.main()
