"""2.4.0 (card 1 rerun, 29 Nov): Calibrate on lights not scanned yet froze the window 6.6 s (Scan folders read every
light's header on the window's thread, from W:). The frames' headers (lights, flats, dark flats, first bias/dark) are
now read on a worker first, into core's header cache, with the busy bar; the checks then find them there."""
import os
import queue
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np                # noqa: E402
import photometry_core as core    # noqa: E402
import clearv_app                 # noqa: E402

App = clearv_app.App
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _write(path, kind="LIGHT", extra=None, age_s=60.0, comments=0):
    from astropy.io import fits
    hdu = fits.PrimaryHDU(np.full((4, 4), 1.0, dtype=np.float32))
    hdu.header["IMAGETYP"] = kind
    for k, v in (extra or {}).items():
        hdu.header[k] = v
    for i in range(comments):
        hdu.header["COMMENT"] = f"comment line {i}"
    hdu.writeto(path, overwrite=True)
    if age_s:
        t = time.time() - age_s
        os.utime(path, (t, t))      # an older file: kept by the cache (a just-written one is not)


def _clear():
    with core._HEADER_CACHE_LOCK:
        core._header_cache().clear()
        core._header_cache_need = 0   # check 3 N2: no room left over from another test's prefetch


class TestHeaderCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        _clear()

    def test_second_read_comes_from_the_cache_as_a_copy(self):
        path = os.path.join(self.tmp, "Light_0001.fit")
        _write(path, extra={"OBJECT": "HAT-P-32"})
        real = core._read_header_file
        with mock.patch.object(core, "_read_header_file", side_effect=real) as rd:
            a = core.read_header(path)
            b = core.read_header(path)
        self.assertEqual(rd.call_count, 1)
        a["OBJECT"] = "changed"                       # callers get copies: the cache never changes under them
        self.assertEqual(b["OBJECT"], "HAT-P-32")
        self.assertEqual(core.read_header(path)["OBJECT"], "HAT-P-32")

    def test_a_changed_file_is_read_again(self):
        path = os.path.join(self.tmp, "Light_0001.fit")
        _write(path, extra={"OBJECT": "first"}, age_s=120)
        self.assertEqual(core.read_header(path)["OBJECT"], "first")
        _write(path, extra={"OBJECT": "secnd"}, age_s=60)   # same size, another modified time
        self.assertEqual(core.read_header(path)["OBJECT"], "secnd")
        self.assertEqual(len(core._header_cache()), 1)       # one entry per path

    def test_a_just_written_file_is_not_kept(self):
        path = os.path.join(self.tmp, "Light_0001.fit")
        _write(path, age_s=0)
        real = core._read_header_file
        with mock.patch.object(core, "_read_header_file", side_effect=real) as rd:
            core.read_header(path)
            core.read_header(path)
        self.assertEqual(rd.call_count, 2)            # a same-size rewrite inside a coarse clock tick stays safe

    def test_shobs_p_writes_forget_their_header(self):
        path = os.path.join(self.tmp, "SHOBS-P_master_bias.fits")
        core.write_master(path, np.zeros((4, 4)), {"SHOBSP": ("old", "")})
        t = time.time() - 60
        os.utime(path, (t, t))
        self.assertEqual(core.read_header(path)["SHOBSP"], "old")
        core.write_master(path, np.zeros((4, 4)), {"SHOBSP": ("new", "")})
        os.utime(path, (t, t))                        # even with the very same size and modified time
        self.assertEqual(core.read_header(path)["SHOBSP"], "new")

    def test_comments_kept_as_text_and_oldest_go_first(self):
        paths = []
        for i in range(5):
            p = os.path.join(self.tmp, f"Light_{i:04d}.fit")
            _write(p, comments=3)
            paths.append(p)
        h = core.read_header(paths[0])
        self.assertIsInstance(h["COMMENT"], str)
        self.assertIn("comment line 2", h["COMMENT"])
        cached = core._header_cache()[core._header_path_key(paths[0])][1]
        self.assertTrue(all(type(v).__name__ != "_HeaderCommentaryCards" for v in cached.values()))
        with mock.patch.object(core, "HEADER_CACHE_MAX", 3):
            for p in paths:
                core.read_header(p)
            keys = list(core._header_cache())
        self.assertEqual(keys, [core._header_path_key(p) for p in paths[2:]])

    def test_prefetch_counts_and_passes_over_a_bad_file(self):
        paths = []
        for i in range(5):
            p = os.path.join(self.tmp, f"Light_{i:04d}.fit")
            _write(p)
            paths.append(p)
        bad = os.path.join(self.tmp, "Light_0255.fit")
        with open(bad, "wb") as fh:
            fh.write(b"cut short")
        seen = []
        n = core.prefetch_headers(paths + [bad], progress=lambda d, t: seen.append((d, t)))
        self.assertEqual(n, 5)
        self.assertEqual(seen[-1], (6, 6))
        self.assertTrue(core.headers_cached(paths))
        self.assertFalse(core.headers_cached(paths + [bad]))
        with self.assertRaises(Exception):
            core.read_header(bad)                     # the check that reads it later still says so

    def test_prefetch_stops_on_cancel(self):
        p = os.path.join(self.tmp, "Light_0001.fit")
        _write(p)
        stop = threading.Event()
        stop.set()
        self.assertEqual(core.prefetch_headers([p], cancel=stop), 0)


class TestWithTheRealWindow(unittest.TestCase):
    """Calibrate pressed on the sample night: from the press to the end of run_calibration, no header is read from
    disk on the window's thread (the worker read them all)."""

    def test_calibrate_reads_no_header_on_the_window_thread(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))   # check 3 N3
        _clear()
        dirs = core.write_demo_set(os.path.join(tmp, "night"), n_lights=20)
        for root, _d, files in os.walk(tmp):
            for f in files:
                if f.lower().endswith((".fits", ".fit")):
                    t = time.time() - 600
                    os.utime(os.path.join(root, f), (t, t))
        _clear()
        boxes = [(mock.patch.object(clearv_app.messagebox, n, mock.Mock(return_value=False)))
                 for n in ("askyesno", "showerror", "showinfo", "showwarning", "askokcancel", "askyesnocancel")]
        for b in boxes:
            b.start()
        self.addCleanup(lambda: [b.stop() for b in boxes])
        base_threads = threading.active_count()
        app = App()
        app.withdraw()
        try:
            app.light_dir.set(dirs["lights"])
            app.flat_dir.set(dirs["flat"])
            app.bias_dir.set(dirs["bias"])
            app.dark_dir.set(dirs["dark"])
            # the boxes' typed-path timers (~400 ms; they read the first bias/dark/flat for the plan line) run first:
            # they belong to setting the boxes, not to the press; under a loaded suite one fired during the press
            t0 = time.time()
            quiet_since = None
            while time.time() - t0 < 20:
                app.update()
                time.sleep(0.02)
                idle = not getattr(app, "_folder_jobs", None) and not app.busy
                quiet_since = (quiet_since or time.time()) if idle else None
                if quiet_since and time.time() - quiet_since > 0.6 and time.time() - t0 > 0.6:
                    break   # check 4 N2: the timers AND the box checks they start (worker + after jobs) are done
            self.assertFalse(getattr(app, "_folder_jobs", None))
            self.assertFalse(app.busy)
            _clear()                                  # the press must read everything itself, on its worker
            main = threading.get_ident()
            reads = []
            phase = {"now": "before"}
            real = core._read_header_file

            def counted(path):
                if threading.get_ident() == main and phase["now"] == "counting":
                    import traceback
                    where = " < ".join(f.name for f in reversed(traceback.extract_stack()[-14:-1]))
                    reads.append(f"{os.path.basename(path)} ({where})")
                return real(path)

            real_rc = app.run_calibration

            def rc():
                try:
                    return real_rc()
                finally:
                    phase["now"] = "done"

            app.run_calibration = rc
            with mock.patch.object(core, "_read_header_file", side_effect=counted):
                phase["now"] = "counting"
                app._calibrate_pressed()
                t0 = time.time()
                while phase["now"] != "done" and time.time() - t0 < 60:
                    app.update()
                    time.sleep(0.01)
                self.assertEqual(phase["now"], "done")
                self.assertEqual(reads, [])
                t0 = time.time()
                while app.busy and time.time() - t0 < 120:
                    app.update()
                    time.sleep(0.01)
            # check 3 N3: let the follow-on work (the solve on its worker) finish before the window goes
            t0 = time.time()
            while threading.active_count() > base_threads and time.time() - t0 < 60:
                app.update()
                time.sleep(0.02)
            for _ in range(20):
                app.update()
                time.sleep(0.01)
        finally:
            app.destroy()


class TestBoxChecksOnAWorker(unittest.TestCase):
    """Calfix check 4 (S1): choosing a Lights folder with a Star ID filled read up to 41 light headers (all of them
    for a folder pointing at two fields) on the window's thread, and a Flat folder up to 20; now on a worker first."""

    def test_choosing_the_lights_reads_no_header_on_the_window_thread(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        dirs = core.write_demo_set(os.path.join(tmp, "night"), n_lights=20)
        for root, _d, files in os.walk(tmp):
            for f in files:
                t = time.time() - 600
                os.utime(os.path.join(root, f), (t, t))
        boxes = [(mock.patch.object(clearv_app.messagebox, n, mock.Mock(return_value=False)))
                 for n in ("askyesno", "showerror", "showinfo", "showwarning", "askokcancel", "askyesnocancel")]
        for b in boxes:
            b.start()
        self.addCleanup(lambda: [b.stop() for b in boxes])
        base_threads = threading.active_count()
        app = App()
        app.withdraw()
        try:
            app.update()
            app._loading_meta = True                  # set the boxes without their typed-path timers
            app.star_id.set("HAT-P-32")
            app.flat_dir.set(dirs["flat"])
            app.bias_dir.set(dirs["bias"])
            app.dark_dir.set(dirs["dark"])
            app.light_dir.set(dirs["lights"])
            app._loading_meta = False
            for _ in range(30):
                app.update()
                time.sleep(0.01)
            _clear()
            main = threading.get_ident()
            reads, picked = [], []
            real = core._read_header_file
            real_pick = app._frames_folder_picked

            def counted(path):
                if threading.get_ident() == main:
                    reads.append(os.path.basename(path))
                return real(path)

            def pick(key):
                try:
                    return real_pick(key)
                finally:
                    picked.append(key)

            app._frames_folder_picked = pick
            with mock.patch.object(core, "_read_header_file", side_effect=counted):
                app._folder_chosen(app.light_dir, "Lights")
                t0 = time.time()
                while not picked and time.time() - t0 < 30:
                    app.update()
                    time.sleep(0.01)
            self.assertEqual(picked, ["Lights"])
            self.assertEqual(reads, [])
            t0 = time.time()
            while threading.active_count() > base_threads and time.time() - t0 < 60:
                app.update()
                time.sleep(0.02)
        finally:
            app.destroy()

    def _pick_app(self, busy=False):
        q = queue.Queue()
        calls = []
        a = types.SimpleNamespace(busy=busy, light_dir=_Var(""), flat_dir=_Var(""), darkflat_dir=_Var(""),
                                  bias_dir=_Var(""), dark_dir=_Var(""), PICK_BOX=App.PICK_BOX,
                                  busy_begin=lambda w: calls.append(("begin", w)) or 9,
                                  busy_words=lambda tok, w: calls.append(("words", w)),
                                  busy_end=lambda tok: calls.append(("end", tok)),
                                  _series_lock=lambda on: calls.append(("lock", on)),
                                  call_ui=lambda f, *args: q.put((f, args)),
                                  after_idle=lambda f: q.put((f, ())),
                                  after=lambda ms, f: q.put((f, ())))
        a._header_folders = lambda: App._header_folders(a)
        a._box_header_list = App._box_header_list
        return a, q, calls

    def _run(self, q, until, limit=10):
        t0 = time.time()
        while not until() and time.time() - t0 < limit:
            try:
                f, args = q.get(timeout=0.1)
            except queue.Empty:
                continue
            f(*args)

    def test_a_pick_takes_no_lock_and_a_newer_pick_replaces_it(self):
        d1, d2 = self._dir(), self._dir()
        for d in (d1, d2):
            for i in range(3):
                _write(os.path.join(d, f"Light_{i:04d}.fit"))
        a, q, calls = self._pick_app()
        a.light_dir.set(d1)
        ran = []
        App._after_frame_headers(a, lambda: ran.append("first"), "Lights")
        a.light_dir.set(d2)
        App._after_frame_headers(a, lambda: ran.append("second"), "Lights")
        self._run(q, lambda: ran and sum(1 for c in calls if c[0] == "end") == 2)
        self.assertEqual(ran, ["second"])             # the first pick's checks are dropped
        self.assertNotIn(("lock", True), calls)       # no button greys under a click
        self.assertTrue(core.headers_cached(core.list_fits(d2)))

    def test_a_pick_waits_for_a_running_step(self):
        d = self._dir()
        _write(os.path.join(d, "Flat_0001.fit"), kind="FLAT")
        a, q, calls = self._pick_app(busy=True)
        a.flat_dir.set(d)
        ran = []
        App._after_frame_headers(a, lambda: ran.append(1), "Flat")
        self._run(q, lambda: ("end", 9) in calls)
        for _ in range(3):                            # still busy: the checks wait (re-armed)
            self._run(q, lambda: False, limit=0.15)
        self.assertEqual(ran, [])
        a.busy = False
        self._run(q, lambda: ran)
        self.assertEqual(ran, [1])

    def test_box_header_list(self):
        lights, flats, bias = self._dir(), self._dir(), self._dir()
        for i in range(4):
            _write(os.path.join(lights, f"Light_{i:04d}.fit"))
            _write(os.path.join(flats, f"Flat_{i:04d}.fit"), kind="FLAT")
            _write(os.path.join(bias, f"Bias_{i:04d}.fit"), kind="BIAS")
        folders = (lights, flats, "", bias, "")
        on_lights = App._box_header_list(folders, 0)
        on_bias = App._box_header_list(folders, 3)
        self.assertEqual(len(on_lights), 4 + 4 + 1)  # every light, every flat, the first bias
        self.assertEqual(len(on_bias), 1 + 4 + 1)    # the first light, every flat, the first bias

    def test_scan_folders_pressed_during_a_pick_drops_the_picks_checks(self):
        """check 6 (M1): Browse Lights, then Scan folders while the pick still reads: the pick's field checks never
        run (Scan folders makes them itself), so its questions can never open inside Scan folders' own."""
        tmp = self._dir()
        dirs = core.write_demo_set(os.path.join(tmp, "night"), n_lights=20)
        for root, _d, files in os.walk(tmp):
            for f in files:
                t = time.time() - 600
                os.utime(os.path.join(root, f), (t, t))
        boxes = [(mock.patch.object(clearv_app.messagebox, n, mock.Mock(return_value=False)))
                 for n in ("askyesno", "showerror", "showinfo", "showwarning", "askokcancel", "askyesnocancel")]
        for b in boxes:
            b.start()
        self.addCleanup(lambda: [b.stop() for b in boxes])
        base_threads = threading.active_count()
        app = App()
        app.withdraw()
        try:
            app.update()
            app._loading_meta = True
            app.star_id.set("HAT-P-32")
            for var, key in ((app.flat_dir, "flat"), (app.bias_dir, "bias"), (app.dark_dir, "dark"),
                             (app.light_dir, "lights")):
                var.set(dirs[key])
            app._loading_meta = False
            for _ in range(30):
                app.update()
                time.sleep(0.01)
            _clear()
            picked, scanned = [], []
            real_pick, real_scan = app._frames_folder_picked, app.scan_folders
            app._frames_folder_picked = lambda key: (picked.append(key), real_pick(key))
            app.scan_folders = lambda: (scanned.append(1), real_scan())
            real = core._read_header_file

            def slow(path):
                time.sleep(0.03)
                return real(path)

            with mock.patch.object(core, "_read_header_file", side_effect=slow):
                app._folder_chosen(app.light_dir, "Lights")
                t0 = time.time()
                while time.time() - t0 < 0.2:          # the pick's read has started
                    app.update()
                    time.sleep(0.01)
                app._scan_folders_pressed()
                t0 = time.time()
                while (not scanned or app.busy) and time.time() - t0 < 30:
                    app.update()
                    time.sleep(0.01)
                t0 = time.time()
                while time.time() - t0 < 3:            # long enough for the pick's read and its 400 ms re-arms
                    app.update()
                    time.sleep(0.01)
            self.assertEqual(scanned, [1])
            self.assertEqual(picked, [])
            t0 = time.time()
            while threading.active_count() > base_threads and time.time() - t0 < 60:
                app.update()
                time.sleep(0.02)
        finally:
            app.destroy()

    def test_a_picks_checks_wait_while_a_steps_own_checks_run(self):
        d = self._dir()
        _write(os.path.join(d, "Flat_0001.fit"), kind="FLAT")
        a, q, calls = self._pick_app()
        a._step_checks = True
        a.flat_dir.set(d)
        ran = []
        App._after_frame_headers(a, lambda: ran.append(1), "Flat")
        self._run(q, lambda: ("end", 9) in calls)
        for _ in range(3):
            self._run(q, lambda: False, limit=0.15)
        self.assertEqual(ran, [])
        a._step_checks = False
        self._run(q, lambda: ran)
        self.assertEqual(ran, [1])

    def test_a_typed_path_waits_while_a_step_runs(self):
        a = types.SimpleNamespace(_folder_jobs={}, _loading_meta=False, busy=True, _folder_counted={},
                                  _folder_job_cancel=lambda key: None)
        timers = []
        a.after = lambda ms, f: timers.append((ms, f)) or len(timers)
        chosen = []
        a._folder_chosen = lambda var, key: chosen.append(key)
        var = _Var(self._dir())
        App._folder_typed(a, var, "Lights", now=True)
        self.assertEqual(chosen, [])                  # re-armed, not run, while busy
        self.assertEqual(timers[-1][0], 400)
        a.busy = False
        timers[-1][1]()
        self.assertEqual(chosen, ["Lights"])

    def _dir(self):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        return d


class _Var:
    def __init__(self, v=""):
        self.v = v

    def get(self):
        return self.v

    def set(self, v):
        self.v = v


class TestReadHeadersFirst(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        _clear()
        self.lights_dir = os.path.join(self.tmp, "Lights")
        self.flat_dir = os.path.join(self.tmp, "Flats")
        self.bias_dir = os.path.join(self.tmp, "Bias")
        for d in (self.lights_dir, self.flat_dir, self.bias_dir):
            os.makedirs(d)
        for i in range(12):
            _write(os.path.join(self.lights_dir, f"Light_{i:04d}.fit"))
        for i in range(4):
            _write(os.path.join(self.flat_dir, f"Flat_{i:04d}.fit"), kind="FLAT")
        _write(os.path.join(self.flat_dir, "DarkFlat_0001.fit"), kind="DARKFLAT")
        for i in range(3):
            _write(os.path.join(self.bias_dir, f"Bias_{i:04d}.fit"), kind="BIAS")

    def _app(self, busy=False):
        q = queue.Queue()
        calls = []
        a = types.SimpleNamespace(
            busy=busy, light_dir=_Var(self.lights_dir), flat_dir=_Var(self.flat_dir), darkflat_dir=_Var(""),
            bias_dir=_Var(self.bias_dir), dark_dir=_Var(""), status=_Var(), _cancel=None, transit_page=None,
            _run_after_survey=False,
            busy_begin=lambda words: calls.append(("begin", words)) or 7,
            busy_words=lambda tok, words: calls.append(("words", words)),
            busy_end=lambda tok: calls.append(("end", tok)),
            _series_lock=lambda on: calls.append(("lock", on)),
            _flush_pending_lookup=lambda: calls.append(("flush",)),
            call_ui=lambda f, *args: q.put((f, args)),
            after_idle=lambda f: q.put((f, ())),
            rejected=set(),
            log=lambda text, keep_status=False: calls.append(("log", text)))
        a._header_folders = lambda: App._header_folders(a)
        a._header_work_list = App._header_work_list
        a._warm_list = App._warm_list
        a._read_headers_round = lambda cont, what: App._read_headers_round(a, cont, what)
        self.calls = calls
        return a, q, calls

    def _drain(self, q, until):
        t0 = time.time()
        while not until() and time.time() - t0 < 20:
            try:
                f, args = q.get(timeout=0.2)
            except queue.Empty:
                continue
            f(*args)
            getattr(self, "calls", []).append(("tick",))   # one callback of the window's event loop ended

    def test_frames_read_on_a_worker_then_no_header_reads_on_the_window_thread(self):
        a, q, calls = self._app()
        ran = []
        main = threading.get_ident()
        App._read_light_headers_then(a, lambda: ran.append(threading.get_ident()), "Calibrate")
        self.assertEqual(ran, [])                     # nothing on the window's thread yet: the worker reads first
        self.assertEqual(calls[0], ("flush",))
        self.assertIn(("lock", True), calls)
        self._drain(q, lambda: ran)
        self.assertEqual(ran, [main])                 # the step itself runs on the window's thread
        i = calls.index(("lock", False))
        self.assertEqual(calls[i + 1], ("end", 7))
        self.assertTrue(any(c[0] == "words" and "20 of 20" in c[1] for c in calls), calls)   # 12 lights + 4 flats + 1 dark flat + 3 bias (24 Dec: all of them)
        # what Scan folders / Calibrate then do on the window's thread reads no header from disk
        with mock.patch.object(core, "_read_header_file", side_effect=AssertionError("read on the window thread")):
            lights, skipped, _ = core.split_lights(core.list_fits(self.lights_dir))
            flats, dflats = core.split_dark_flats(core.calibration_source(self.flat_dir)[0])
            core.read_header(core.list_fits(self.bias_dir)[0])
        self.assertEqual((len(lights), len(flats), len(dflats)), (12, 4, 1))

    def test_already_read_goes_straight_on(self):
        a, q, calls = self._app()
        core.prefetch_headers(App._header_work_list(App._header_folders(a)))
        ran = []
        with mock.patch.object(core, "prefetch_headers") as pre:
            App._read_light_headers_then(a, lambda: ran.append(1), "Scan folders")
            self._drain(q, lambda: ran)
        pre.assert_not_called()
        self.assertEqual(ran, [1])

    def test_a_listing_error_still_runs_the_step(self):
        a, q, calls = self._app()
        ran = []
        a._header_work_list = mock.Mock(side_effect=OSError("network name no longer available"))
        with mock.patch.object(clearv_app, "log_to_file") as ltf:
            App._read_light_headers_then(a, lambda: ran.append(1), "Calibrate")
            self._drain(q, lambda: ran)
        self.assertEqual(ran, [1])                    # the checks read them as they go and say what is wrong
        self.assertIn("network name", ltf.call_args[0][0])
        self.assertIn(("lock", False), calls)

    def test_the_lock_is_off_before_the_step_even_when_it_fails(self):
        a, q, calls = self._app()

        def step():
            calls.append(("step",))
            raise RuntimeError("boom")

        App._read_light_headers_then(a, step, "Calibrate")
        with self.assertRaises(RuntimeError):
            self._drain(q, lambda: ("step",) in calls)
        self.assertLess(calls.index(("lock", False)), calls.index(("step",)))
        self.assertLess(calls.index(("end", 7)), calls.index(("step",)))

    def test_cancel_through_the_cancel_button_calls_the_step_off(self):
        a, q, calls = self._app()
        ran = []
        with mock.patch.object(core, "prefetch_headers",
                               side_effect=lambda paths, progress=None, cancel=None: cancel.wait(5) and 0):
            App._read_light_headers_then(a, lambda: ran.append(1), "Calibrate")
            a.busy = True                             # _series_lock(True) sets it in the app
            App.cancel_job(a)                         # the real Cancel button's handler
            self._drain(q, lambda: ("lock", False) in calls)
        self.assertEqual(ran, [])
        self.assertEqual(a.status.get(), "Calibrate called off.")
        self.assertIn(("log", "Cancel requested; stopping the header reading…"), calls)
        self.assertTrue(any(c[0] == "log" and "called off while the frames' headers" in c[1] for c in calls))

    def test_cancel_stops_the_reading_with_the_real_prefetch(self):
        a, q, calls = self._app()
        real = core._read_header_file
        reads = []
        started = threading.Event()

        def slow(path):
            reads.append(path)
            started.set()
            time.sleep(0.05)
            return real(path)

        ran = []
        with mock.patch.object(core, "_read_header_file", side_effect=slow):
            App._read_light_headers_then(a, lambda: ran.append(1), "Calibrate")
            started.wait(5)
            a.busy = True
            App.cancel_job(a)
            n_at_cancel = len(reads)
            t0 = time.time()
            self._drain(q, lambda: ("lock", False) in calls)
            took = time.time() - t0
        self.assertEqual(ran, [])
        self.assertLessEqual(len(reads), n_at_cancel + 1)   # at most the one header being read when Cancel came
        self.assertLess(took, 1.0)

    def test_a_folder_changed_meanwhile_is_read_too(self):
        a, q, calls = self._app()
        other = os.path.join(self.tmp, "Lights2")
        os.makedirs(other)
        for i in range(3):
            _write(os.path.join(other, f"Light_{i:04d}.fit"))
        ran = []
        gate = threading.Event()
        real = core.prefetch_headers

        def slow(paths, progress=None, cancel=None):
            gate.wait(5)
            return real(paths, progress, cancel)

        with mock.patch.object(core, "prefetch_headers", side_effect=slow):
            App._read_light_headers_then(a, lambda: ran.append(1), "Scan folders")
            a.light_dir.set(other)                    # the Lights box changed while the worker read
            gate.set()
            self._drain(q, lambda: ran)
        self.assertEqual(ran, [1])
        self.assertTrue(core.headers_cached(core.list_fits(other)))
        self.assertEqual(sum(1 for c in calls if c == ("lock", True)), 2)

    def test_busy_or_no_folders(self):
        a, q, calls = self._app(busy=True)
        ran = []
        App._read_light_headers_then(a, lambda: ran.append(1), "Scan folders")
        self.assertEqual(ran, [])
        self.assertIn("Another step", a.status.get())
        a, q, calls = self._app()
        for v in (a.light_dir, a.flat_dir, a.bias_dir):
            v.set("")
        App._read_light_headers_then(a, lambda: ran.append(1), "Scan folders")
        self.assertEqual(ran, [1])                    # nothing to read: straight on

    def test_bytes_warmed_first_light_and_flats_without_a_bayer_keyword(self):
        a, q, calls = self._app()
        folders = App._header_folders(a)
        lights = core.list_fits(self.lights_dir)
        warm = App._warm_list(folders, rejected={lights[0]})
        self.assertEqual(warm[:2], lights[:2])        # the folder's first light (Scan folders) and the first kept one
        self.assertEqual(len(warm), 2 + 5 + 2)        # no BAYERPAT: five flats (flats first) and two more lights
        self.assertEqual(os.path.basename(warm[6]), "DarkFlat_0001.fit")
        _write(os.path.join(self.lights_dir, "Light_0000.fit"), extra={"BAYERPAT": "RGGB"})
        self.assertEqual(App._warm_list(folders), [lights[0]])

    def test_the_steps_checks_flag_is_on_only_while_it_runs(self):
        a, q, calls = self._app()
        seen = []
        App._read_light_headers_then(a, lambda: seen.append(getattr(a, "_step_checks", None)), "Scan folders")
        self._drain(q, lambda: seen)
        self.assertEqual(seen, [True])
        self.assertFalse(a._step_checks)

    def test_release_and_step_in_one_callback(self):
        a, q, calls = self._app()
        ran = []
        App._read_light_headers_then(a, lambda: (calls.append(("step",)), ran.append(1)), "Calibrate")
        self._drain(q, lambda: ran)
        i = calls.index(("lock", False))
        self.assertEqual(calls[i:i + 3], [("lock", False), ("end", 7), ("step",)])   # no click can get in between

    def test_a_long_night_does_not_thrash_the_cache(self):
        paths = core.list_fits(self.lights_dir)
        with mock.patch.object(core, "HEADER_CACHE_MAX", 3):
            core.prefetch_headers(paths)
            self.assertTrue(core.headers_cached(paths))

    def test_two_threads_read_at_once(self):
        paths = core.list_fits(self.lights_dir)
        errors = []

        def reader():
            try:
                for _ in range(20):
                    for p in paths:
                        self.assertEqual(core.read_header(p)["IMAGETYP"], "LIGHT")
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=reader) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        self.assertEqual(errors, [])
        self.assertTrue(core.headers_cached(paths))

    def test_buttons_go_through_it(self):
        with open(os.path.join(HERE, "clearv_app.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('text="Scan folders", command=self._scan_folders_pressed', src)
        self.assertIn("command=self._calibrate_pressed", src)


if __name__ == "__main__":
    unittest.main()
