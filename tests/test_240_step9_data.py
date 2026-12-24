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
    def test_same_file_as_the_kit(self):
        # kit sync (2.4.0): the hash pin and the SHOBS-DATA sibling compare are retired; shared_check (the manifest's
        # hashes from shobs-build-kit) checks the exact bytes and never skips. The version stays pinned.
        import shared_check
        self.assertEqual(link.SHOBS_DATA_LINK_VERSION, "1.2.1")
        self.assertFalse([x for x in shared_check.check(HERE) if "shobs_data_link.py" in x])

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
        self.assertIn("quality check (", text)
        self.assertIn("): marginal. Cloud 19:23–19:48.", text)
        for icon in ("⚠", "✖", "✔"):
            self.assertNotIn(icon, text)                           # a plain note (John 3 Dec)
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

    def _reload(self, lights):
        """Save the series meta and load it back, as Load series does (same Lights folder in the box)."""
        meta = json.loads(json.dumps(self.app._meta()))
        self.app.rejected = set()
        self.app._dq_aside = set()
        self.app.light_dir.set(lights)
        self.app._apply_meta_values(meta)
        self.app._update_data_quality()
        return meta

    def test_put_back_survives_a_series_reload(self):
        """M6 review S3: the frames the button left out come back as its own after Load series."""
        lights, paths = _night(self.tmp.name)
        self._show(lights)
        self.app._data_quality_pressed()
        meta = self._reload(lights)
        self.assertEqual(meta["data_quality_aside"], sorted(os.path.basename(p) for p in paths[2:5]))
        self.assertEqual(self.app.data_quality_button.cget("text"), "Put the 3 cloud-hit frames back")
        self.app._data_quality_pressed()
        self.assertEqual(self.app.rejected, set())

    def test_reload_never_returns_a_later_hand_reject(self):
        """Check 2 S-A scenario 1: Put back, then reject one by hand, save, load: Put back must not return it."""
        lights, paths = _night(self.tmp.name)
        self._show(lights)
        self.app._data_quality_pressed()                             # leave out 3
        self.app._dq_run = self.app._dq_record()                     # a run starts
        self.app._update_data_quality()
        self.app._data_quality_pressed()                             # put them back
        self.app.rejected.add(paths[3])                              # reject one by hand in Blink
        self.app._rejected_changed(paths[3], by_hand=True)
        self._reload(lights)
        self.assertEqual(self.app.rejected, {paths[3]})
        self.assertEqual(self.app.data_quality_button.cget("text"), "Leave out the 2 cloud-hit frames")

    def test_left_out_after_the_run_still_put_back_after_reload(self):
        """Check 2 S-A scenario 2: run first, then Leave out, save, load: Put back is offered."""
        lights, paths = _night(self.tmp.name)
        self._show(lights)
        self.app._dq_run = self.app._dq_record()
        self.app._data_quality_pressed()
        self._reload(lights)
        self.assertEqual(self.app.data_quality_button.cget("text"), "Put the 3 cloud-hit frames back")

    def test_a_run_here_keeps_its_record_over_a_loaded_series(self):
        """Check 2 S-C, as _apply_meta_values alone: a run's record wins while _dq_run_here is set. (Combined 9b+data
        review S1 r2: Load series now clears it first, see test_load_series_reads_its_own_record.)"""
        lights, paths = _night(self.tmp.name)
        self._show(lights)
        self.app._dq_run = None
        self.app._dq_run_here = False
        meta = self.app._meta()
        meta["data_quality"] = {"file": "old.json", "verdict": "ok"}
        self.app._dq_run = {"file": "tonight.json", "verdict": "marginal"}
        self.app._dq_run_here = True
        self.app._apply_meta_values(meta)
        self.assertEqual(self.app._dq_run["file"], "tonight.json")
        self.app._dq_run_here = False
        self.app._apply_meta_values(meta)
        self.assertEqual(self.app._dq_run["file"], "old.json")

    def test_close_series_drops_the_runs_record(self):
        """Combined 9b+data review S1: run on star A, Close series, Load series B: B reads its own record (A's never
        leaks into B's next save)."""
        self.app._dq_run = {"file": "starA.json", "verdict": "marginal"}
        self.app._dq_run_here = True
        with mock.patch("clearv_app.messagebox.askyesnocancel", return_value=False), \
                mock.patch("clearv_app.messagebox.askyesno", return_value=False):
            self.app._clear_series_state()          # what Close series does
        self.assertIsNone(self.app._dq_run)
        self.assertFalse(self.app._dq_run_here)
        meta = self.app._meta()
        meta["data_quality"] = {"file": "starB.json", "verdict": "ok"}
        self.app._apply_meta_values(meta)
        self.assertEqual(self.app._dq_run["file"], "starB.json")
        # Load series straight after a run sets the run aside too (reset_release=False is the load path)
        self.app._dq_run = {"file": "starA.json", "verdict": "marginal"}
        self.app._dq_run_here = True
        self.app._clear_series_state(reset_release=False)
        self.app._apply_meta_values(meta)
        self.assertEqual(self.app._dq_run["file"], "starB.json")
        # a new series started from tonight's run keeps tonight's record
        self.app._dq_run = {"file": "tonight.json", "verdict": "ok"}
        self.app._dq_run_here = True
        self.app._clear_series_state(keep_night="JD2461375")
        self.assertEqual(self.app._dq_run["file"], "tonight.json")
        self.app._dq_run, self.app._dq_run_here = None, False

    def test_button_acts_only_on_what_it_said(self):
        """Check 2 S-B: SHOBS-DATA re-checked the night (8 cloud-hit now); the button still said 3: no action."""
        lights, paths = _night(self.tmp.name)
        self._show(lights)
        self.assertEqual(self.app.data_quality_button.cget("text"), "Leave out the 3 cloud-hit frames")
        _night(self.tmp.name, cloud=(1, 2, 3, 4, 5, 6, 7, 8))
        self.app._data_quality_pressed()
        self.assertEqual(self.app.rejected, set())
        self.assertEqual(self.app.data_quality_button.cget("text"), "Leave out the 8 cloud-hit frames")

    def test_verdict_not_said_twice(self):
        lights, paths = _night(self.tmp.name, cloud=(), verdict="ok")
        res = os.path.join(os.path.dirname(lights), "night_quality.json")
        got = json.load(open(res, encoding="utf-8"))
        got["summary"] = "Clear all run. Worth reducing."
        json.dump(got, open(res, "w", encoding="utf-8"))
        self._show(lights)
        self.assertIn(": worth reducing. Clear all run.", self.app.data_quality_note.get())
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
        self.assertIn("not used (none of these frames is one it looked at)", self.app.data_quality_note.get())
        self.assertFalse(self.app.data_quality_button.winfo_manager())

    def test_put_back_never_undoes_a_blink_reject(self):
        lights, paths = _night(self.tmp.name)
        self._show(lights)
        self.app.rejected.add(paths[2])                             # rejected by hand in Blink first
        self.app._rejected_changed(paths[2], by_hand=True)
        self.app._update_data_quality()
        self.assertEqual(self.app.data_quality_button.cget("text"), "Leave out the 2 cloud-hit frames")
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
        self.assertIn(": worth reducing.", self.app.data_quality_note.get())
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
            self.assertEqual(seen.get("initialdir"), os.path.dirname(other))   # 24 Dec: above the box's own folder
        finally:
            os.remove(os.path.join(self.home.name, "data_settings.json"))
            link.forget_library()
        seen.clear()
        self.app.light_dir.set("")
        with mock.patch.object(clearv_app.filedialog, "askdirectory", lambda **k: seen.update(k) or ""):
            self.app._browse(self.app.light_dir, "Lights")
        self.assertNotIn("initialdir", seen)                       # no SHOBS-DATA: the picker's own default

    def _opens_at(self, box, key, picker="askdirectory", call="_browse"):
        seen = {}
        with mock.patch.object(clearv_app.filedialog, picker, lambda **k: seen.update(k) or ""):
            getattr(self.app, call)(box, key)
        return seen.get("initialdir")

    def test_an_empty_box_opens_in_the_night_already_chosen(self):
        """John, 22 Dec 2026: after picking the flats, Browse for Lights opened at the top of the library."""
        app, lib = self.app, os.path.join(self.tmp.name, "W")
        nights = [os.path.join(lib, "Variables", "S033", "MC", d) for d in ("10Nov26", "12Nov26")]
        for nt in nights:
            for d in ("Lights", "Flats", "Dark flats", os.path.join("Flats", clearv_app.core.MASTER_DIR)):
                os.makedirs(os.path.join(nt, d))
        darks = os.path.join(lib, "Darks", "60 Sec")
        os.makedirs(darks)
        with open(os.path.join(self.home.name, "data_settings.json"), "w", encoding="utf-8") as fh:
            json.dump({"library": lib}, fh)
        link.forget_library()
        boxes = (app.light_dir, app.flat_dir, app.darkflat_dir, app.dark_dir, app.bias_dir)
        before = [b.get() for b in boxes]
        try:
            for b in boxes:
                b.set("")
            top = os.path.normpath(lib)
            app.dark_dir.set(darks)
            self.assertEqual(self._opens_at(app.light_dir, "Lights"), top)        # the darks are no night's folder
            app.flat_dir.set(os.path.join(nights[0], "Flats"))
            self.assertEqual(self._opens_at(app.light_dir, "Lights"), nights[0])
            self.assertEqual(self._opens_at(app.darkflat_dir, "Dark flats"), nights[0])
            self.assertEqual(self._opens_at(app.darkflat_dir, "Dark flats", "askopenfilename", "_browse_master"),
                             nights[0])
            self.assertEqual(self._opens_at(app.bias_dir, "Bias"), top)           # Bias and Dark: as before
            app.light_dir.set(os.path.join(nights[1], "Lights"))
            self.assertEqual(self._opens_at(app.light_dir, "Lights"), nights[1])   # a filled box: above it (24 Dec)
            app.flat_dir.set("  ")
            self.assertEqual(self._opens_at(app.flat_dir, "Flat"), nights[1])     # the lights' night
            app.light_dir.set("")
            master = os.path.join(nights[0], "Flats", clearv_app.core.MASTER_DIR, "master_flat.fits")
            with open(master, "wb") as fh:
                fh.write(b"x")
            app.flat_dir.set(master)
            self.assertEqual(self._opens_at(app.light_dir, "Lights"), nights[0])  # a master: the night of its flats
            app.flat_dir.set(os.path.join(lib, "gone", "Flats"))
            self.assertEqual(self._opens_at(app.light_dir, "Lights"), top)        # a folder that is gone: the library
        finally:
            for b, v in zip(boxes, before):
                b.set(v)
            os.remove(os.path.join(self.home.name, "data_settings.json"))
            link.forget_library()

    def test_night_folder_of(self):
        f = clearv_app.night_folder_of
        nt = os.path.join(self.tmp.name, "S033", "10Nov26")
        flats = os.path.join(nt, "Flats")
        os.makedirs(flats)
        self.assertEqual(f(flats), nt)
        self.assertEqual(f(flats + os.sep), nt)
        self.assertEqual(f(" " + flats.replace(os.sep, "/") + " "), nt)
        self.assertEqual(f(nt), nt)                                # frames loose in the night folder
        for none in ("", "  ", None, os.path.join(nt, "gone"), os.path.abspath(os.sep), "a\0b"):
            self.assertEqual(f(none), "", none)
        with mock.patch.object(clearv_app.os.path, "isdir", lambda p: True):
            self.assertEqual(f(os.path.join(os.path.abspath(os.sep), "Masters")), "")   # only the root above it

    def test_the_night_followed_first(self):
        app, dirs = self.app, {}
        boxes = {"Lights": app.light_dir, "Flat": app.flat_dir, "Dark flats": app.darkflat_dir}
        before = {k: b.get() for k, b in boxes.items()}
        for i, k in enumerate(boxes):
            dirs[k] = os.path.join(self.tmp.name, f"{i + 1}Nov26", k)
            os.makedirs(dirs[k])
        try:
            for key, first in (("Lights", "Flat"), ("Flat", "Lights"), ("Dark flats", "Flat")):
                for k, b in boxes.items():
                    b.set("" if k == key else dirs[k])
                self.assertEqual(self._opens_at(boxes[key], key), os.path.dirname(dirs[first]))
        finally:
            for k, b in boxes.items():
                b.set(before[k])

    def test_the_night_already_chosen_without_shobs_data(self):
        flats = os.path.join(self.tmp.name, "10Nov26", "Flats")
        os.makedirs(flats)
        before = self.app.flat_dir.get()
        try:
            self.app.flat_dir.set(flats)
            self.assertEqual(self._opens_at(self.app.light_dir, "Lights"), os.path.dirname(flats))
        finally:
            self.app.flat_dir.set(before)


if __name__ == "__main__":
    unittest.main()
