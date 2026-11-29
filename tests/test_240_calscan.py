"""2.4.0 (card 1 rerun, 29 Nov): Calibrate on lights not scanned yet froze the window 6.6 s (Scan folders read every
light's header on the window's thread, from W:). The headers are now read on a worker first, into core's header
cache, with the busy bar; the checks then find them there."""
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


def _write_light(path, value=1.0, extra=None):
    from astropy.io import fits
    hdu = fits.PrimaryHDU(np.full((4, 4), value, dtype=np.float32))
    hdu.header["IMAGETYP"] = "LIGHT"
    for k, v in (extra or {}).items():
        hdu.header[k] = v
    hdu.writeto(path, overwrite=True)


class TestHeaderCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        core._HEADER_CACHE.clear()

    def test_second_read_comes_from_the_cache(self):
        path = os.path.join(self.tmp, "Light_0001.fit")
        _write_light(path, extra={"OBJECT": "HAT-P-32"})
        real = core._read_header_file
        with mock.patch.object(core, "_read_header_file", side_effect=real) as rd:
            a = core.read_header(path)
            b = core.read_header(path)
        self.assertEqual(rd.call_count, 1)
        self.assertEqual(a["OBJECT"], "HAT-P-32")
        a["OBJECT"] = "changed"                       # callers get copies: the cache never changes under them
        self.assertEqual(b["OBJECT"], "HAT-P-32")
        self.assertEqual(core.read_header(path)["OBJECT"], "HAT-P-32")

    def test_a_changed_file_is_read_again(self):
        path = os.path.join(self.tmp, "Light_0001.fit")
        _write_light(path, extra={"OBJECT": "first"})
        self.assertEqual(core.read_header(path)["OBJECT"], "first")
        _write_light(path, extra={"OBJECT": "second", "EXTRA1": 1, "EXTRA2": 2})
        st = os.stat(path)
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
        self.assertEqual(core.read_header(path)["OBJECT"], "second")

    def test_prefetch_counts_and_passes_over_a_bad_file(self):
        paths = []
        for i in range(5):
            p = os.path.join(self.tmp, f"Light_{i:04d}.fit")
            _write_light(p)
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
        paths = []
        for i in range(4):
            p = os.path.join(self.tmp, f"Light_{i:04d}.fit")
            _write_light(p)
            paths.append(p)
        stop = threading.Event()
        stop.set()
        self.assertEqual(core.prefetch_headers(paths, cancel=stop), 0)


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
        core._HEADER_CACHE.clear()
        for i in range(12):
            _write_light(os.path.join(self.tmp, f"Light_{i:04d}.fit"))

    def _app(self, busy=False):
        q = queue.Queue()
        calls = []
        a = types.SimpleNamespace(
            busy=busy, HEADERS_SYNC=False, light_dir=_Var(self.tmp), status=_Var(), _cancel=None,
            busy_begin=lambda words: calls.append(("begin", words)) or 7,
            busy_words=lambda tok, words: calls.append(("words", words)),
            busy_end=lambda tok: calls.append(("end", tok)),
            _series_lock=lambda on: calls.append(("lock", on)),
            call_ui=lambda f, *args: q.put((f, args)),
            log=lambda text, keep_status=False: calls.append(("log", text)))
        return a, q, calls

    def _drain(self, q, until):
        t0 = time.time()
        while not until() and time.time() - t0 < 20:
            try:
                f, args = q.get(timeout=0.2)
            except queue.Empty:
                continue
            f(*args)

    def test_headers_read_on_a_worker_then_the_step_runs(self):
        a, q, calls = self._app()
        ran = []
        main = threading.get_ident()
        App._read_light_headers_then(a, lambda: ran.append(threading.get_ident()), "Calibrate")
        self.assertEqual(ran, [])                     # nothing on the window's thread yet: the worker reads first
        self.assertIn(("lock", True), calls)
        self._drain(q, lambda: ran)
        self.assertEqual(ran, [main])                 # the step itself runs on the window's thread
        self.assertTrue(core.headers_cached(core.list_fits(self.tmp)))
        self.assertIn(("lock", False), calls)
        self.assertIn(("end", 7), calls)
        self.assertTrue(any(c[0] == "words" and "12 of 12" in c[1] for c in calls))
        self.assertTrue(calls.index(("lock", False)) < len(calls))

    def test_cancel_calls_the_step_off(self):
        a, q, calls = self._app()
        ran = []
        with mock.patch.object(core, "prefetch_headers",
                               side_effect=lambda paths, progress=None, cancel=None: cancel.wait(5) and 0):
            App._read_light_headers_then(a, lambda: ran.append(1), "Calibrate")
            a._cancel.set()                           # the Cancel button (cancel_job) sets the job's event
            self._drain(q, lambda: ("lock", False) in calls)
        self.assertEqual(ran, [])
        self.assertEqual(a.status.get(), "Calibrate called off.")

    def test_busy_or_no_folder(self):
        a, q, calls = self._app(busy=True)
        ran = []
        App._read_light_headers_then(a, lambda: ran.append(1), "Scan folders")
        self.assertEqual(ran, [])
        self.assertIn("Another step", a.status.get())
        a, q, calls = self._app()
        a.light_dir.set("")
        App._read_light_headers_then(a, lambda: ran.append(1), "Scan folders")
        self.assertEqual(ran, [1])                    # nothing to read: straight on

    def test_buttons_go_through_it(self):
        with open(os.path.join(HERE, "clearv_app.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('text="Scan folders", command=self._scan_folders_pressed', src)
        self.assertIn("command=self._calibrate_pressed", src)


if __name__ == "__main__":
    unittest.main()
