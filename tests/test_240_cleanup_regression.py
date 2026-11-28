"""2.4.0 cleanup regression fixes (28 Nov): card 1, the fit helper never started on Windows (its reader thread's
pending read on the stdin pipe deadlocked numpy's DLL load), and John's nits N1-N5."""
import os
import struct
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fit_process                # noqa: E402
import clearv_app                 # noqa: E402

App = clearv_app.App
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(name="clearv_app.py"):
    with open(os.path.join(HERE, name), encoding="utf-8") as fh:
        return fh.read()


class _Var:
    def __init__(self, v=""):
        self.v = v

    def get(self):
        return self.v

    def set(self, v):
        self.v = v


# ---- card 1: the helper starts, and nothing but our own copies touches the job pipes --------------------------

class TestHelperStarts(unittest.TestCase):
    def test_hello_comes_and_stdin_is_off_the_pipe(self):
        h = fit_process._Helper()          # raises if no hello within START_TIMEOUT_S
        try:
            self.assertTrue(h.alive())
            if sys.platform.startswith("linux"):
                h.send(("job", "os", "readlink", ("/proc/self/fd/0",), {}, [], False))
                kind, result = h.inbox.get(timeout=30)[:2]
                self.assertEqual(kind, "done")
                self.assertEqual(result, os.devnull)     # fd 0 is NUL, not the job pipe
        finally:
            fit_process._end(h)

    def test_imports_come_before_the_reader_thread(self):
        src = _src("fit_process.py")
        body = src[src.index("def _child_main"):]
        self.assertLess(body.index("import transit_core"), body.index("threading.Thread(target=read"))
        self.assertLess(body.index("_windows_std_handles_off_the_pipes()"), body.index("import numpy"))

    def test_the_windows_standard_handles_move(self):
        src = _src("fit_process.py")
        fn = src[src.index("def _windows_std_handles_off_the_pipes"):src.index("def _child_main")]
        self.assertIn("(0xFFFFFFF6, 0, \"input\"), (0xFFFFFFF5, 1, \"output\")", fn)   # (see the mocked test too)
        self.assertIn("os.dup2(nul, 0)", fn)


class TestWindowsHandleSwap(unittest.TestCase):
    def test_call_order_and_arguments(self):
        from unittest import mock
        calls = []
        k32 = types.SimpleNamespace(SetStdHandle=mock.Mock(side_effect=lambda w, h: calls.append((w, h)) or 1))
        fake_ctypes = types.SimpleNamespace(WinDLL=lambda *a, **k: k32, c_uint32=int, c_void_p=int, c_int=int,
                                            get_last_error=lambda: 0)
        fake_msvcrt = types.SimpleNamespace(get_osfhandle=lambda fd: 1000 + fd)
        with mock.patch.dict(sys.modules, {"ctypes": fake_ctypes, "msvcrt": fake_msvcrt}), \
                mock.patch.object(fit_process.os, "open", return_value=99) as op, \
                mock.patch.object(fit_process.os, "dup2") as d2, mock.patch.object(fit_process.os, "close") as cl:
            fit_process._windows_std_handles_off_the_pipes()
        op.assert_called_once_with(os.devnull, os.O_RDONLY)
        d2.assert_called_once_with(99, 0)
        cl.assert_called_once_with(99)
        self.assertEqual(calls, [(0xFFFFFFF6, 1000), (0xFFFFFFF5, 1001)])


class TestWarmUpWait(unittest.TestCase):
    def setUp(self):
        self.was = (fit_process.ENABLED, fit_process._broken_why, fit_process._closed)
        fit_process.ENABLED, fit_process._closed = True, False

    def tearDown(self):
        fit_process.ENABLED, fit_process._broken_why, fit_process._closed = self.was
        fit_process._warm_done.set()

    def test_a_fit_during_warm_up_waits_and_then_says_it_runs_here(self):
        import threading
        import transit_core as tc
        from unittest import mock
        fit_process._warm_done.clear()
        fit_process._broken_why = ""

        def finish():
            fit_process._broken_why = "RuntimeError: no hello"
            fit_process._warm_done.set()
        threading.Timer(0.3, finish).start()
        notes = []
        with mock.patch.object(fit_process, "_take", side_effect=AssertionError("no second helper")):
            out = fit_process.call(tc.total_duration, 2.15, 6.0, 0.1, 0.15, fallback_note=notes.append)
        self.assertAlmostEqual(out, tc.total_duration(2.15, 6.0, 0.1, 0.15))
        self.assertEqual(notes, [fit_process.IN_WINDOW_NOTE])

    def test_every_fit_call_site_passes_a_note(self):
        self.assertEqual(_src("transit_ui.py").count("fallback_note=lambda w:"), 3)
        self.assertEqual(_src("multinight.py").count("fallback_note=lambda w:"), 2)


class TestInWindowNote(unittest.TestCase):
    def setUp(self):
        self.was = (fit_process.ENABLED, fit_process._broken_why, fit_process._closed)

    def tearDown(self):
        fit_process.ENABLED, fit_process._broken_why, fit_process._closed = self.was

    def test_said_only_when_the_helper_is_not_in_use(self):
        fit_process.ENABLED, fit_process._closed = True, False
        fit_process._broken_why = ""
        self.assertEqual(fit_process.in_window_note(), "")
        fit_process._broken_why = "RuntimeError: x"
        self.assertIn("window's own process", fit_process.in_window_note())
        fit_process.ENABLED = False
        self.assertEqual(fit_process.in_window_note(), "")

    def test_the_transit_page_shows_it_while_fitting(self):
        ui = _src("transit_ui.py")
        i = ui.index("_slow = fit_process.in_window_note()")
        self.assertIn('[("info", FIT_RUNNING)] + ([("info", _slow)] if _slow else [])', ui[i:i + 300])


# ---- N1: a comp the edge rule leaves out is not logged with a ✓ -----------------------------------------------

DRIFT_NOTE = ("⚠ drifts to the frame edge later in the night: its sky ring (out to 43 px) runs past the edge on frames "
              "2, 38, so it would be left out of the whole night — pick a star further in")
EDGE_NOTE = ("⚠ only 12 px from the frame edge: its sky ring (out to 43 px) runs past the edge, so it would be left "
             "out of the whole night — pick a star further in")


class TestN1LeftOutComp(unittest.TestCase):
    def _app(self, note):
        said, finds = [], []
        a = types.SimpleNamespace(_edge_note=lambda role, xy: note, status=_Var(), _slot_notes={},
                                  comp4_name=_Var("Gaia DR3 353351430505421312"),
                                  log=lambda t, **k: said.append((t, k)),
                                  _place_finding=lambda role, t: finds.append((role, t)),
                                  update_star_panel=lambda: None)
        a._comp_edge_unused_words = lambda role, xy: App._comp_edge_unused_words(a, role, xy)
        return a, said, finds

    def test_words(self):
        a, _, _ = self._app(DRIFT_NOTE)
        self.assertEqual(App._comp_edge_unused_words(a, "comp4", (42, 696)),
                         "it drifts to the frame edge later in the night, and its sky ring (out to 43 px) runs past "
                         "the edge on frames 2, 38 — pick a star further in")
        a, _, _ = self._app(EDGE_NOTE)
        self.assertTrue(App._comp_edge_unused_words(a, "comp4", (12, 500)).startswith("it is only 12 px"))

    def test_a_plain_edge_note_or_the_check_says_nothing(self):
        a, _, _ = self._app("120 px from the frame edge on this frame")
        self.assertEqual(App._comp_edge_unused_words(a, "comp2", (120, 500)), "")
        a, _, _ = self._app(DRIFT_NOTE)
        self.assertEqual(App._comp_edge_unused_words(a, "check", (42, 696)), "")

    def _line(self, note, base):
        a, said, finds = self._app(note)
        App._say_edge_unused(a, "comp4", (42, 696), base, base)
        return a, said, finds

    def test_the_line_finding_and_slot_note(self):
        for base in ("Gaia DR3 353351430505421312  V = 12.659 (APASS DR9)",                         # click path
                     "Gaia DR3 353351430505421312  V = 12.659 (APASS DR9)  Marker at (42, 696).",   # typed path
                     "Comp 4: Gaia DR3 353351430505421312  V = 12.659 (APASS DR9)"):
            a, said, finds = self._line(DRIFT_NOTE, base)
            line = said[0][0]
            self.assertTrue(line.startswith("⚠ Comp 4: Gaia DR3"), line)
            self.assertNotIn("Comp 4: Comp 4", line)
            self.assertNotIn("✓", line)
            self.assertIn("(APASS DR9). ", line)   # (review M2: the period; re-review nit 3: before "Marker at" too)
            self.assertNotIn("  Marker", line)
            self.assertEqual(line.count("left out of the whole night"), 1)
            self.assertTrue(line.endswith("— pick a star further in."), line)
            self.assertEqual(said[0][1].get("finding"), False)          # review S8: the slot's own finding
            self.assertEqual(finds, [("comp4", line)])
            self.assertEqual(a._slot_notes["comp4"][1], base)          # review M3: no second edge line in the panel
            self.assertNotIn("✓", a._slot_notes["comp4"][1])

    def test_the_manual_hint_matches_both_variants(self):
        import findings
        hints = findings.load_hints(os.path.join(HERE, "message_help.json"))
        for note in (DRIFT_NOTE, EDGE_NOTE):
            _, said, _ = self._line(note, "Gaia DR3 353351430505421312  V = 12.659 (APASS DR9)")
            self.assertIn("right-click the comp to clear it", findings.match_hint(said[0][0], hints), said[0][0])


# ---- N2: the short-move line once per run ---------------------------------------------------------------------

class TestN2ShortMoveOnce(unittest.TestCase):
    def test_logged_by_run_note_only(self):
        src = _src()
        i = src.index("line = core.short_move_text(short, frame_no=lambda k: labels.get(k, k + 1))")
        part = src[i:i + 300]
        self.assertIn("self._run_note(line)", part)
        self.assertNotIn("self.log(line)", part)


# ---- N3: a Watch star refused before any ✓ --------------------------------------------------------------------

class TestN3WatchBeforeTick(unittest.TestCase):
    def test_click_path(self):
        src = _src()
        i = src.index("# 2.4.0 cleanup regression (N3): a Watch star is refused before anything says ✓ about it")
        j = src.index("# 2.4.0 cleanup (F4 card 5, D): a comp or check clicked is logged too")
        self.assertLess(i, j)

    def test_typed_path(self):
        src = _src()
        i = src.index("elif self._say_watch_clash(role):   # 2.4.0 step 4 (S033)")
        j = src.index('self._slot_say(role, ("" if bad else "✓ ") + msg)   # 2.2.14 (item 14)')
        self.assertLess(i, j)


# ---- N4: Close series takes the series' names out of unmarked slots -------------------------------------------

class TestN4CloseSeriesSlots(unittest.TestCase):
    def _app(self, preview=object(), foreign="HD 219134"):
        cleared, said = [], []
        a = types.SimpleNamespace(
            _series_slot_names={"comp": clearv_app.name_key("TYC 4006-1008-1"),
                                "check": clearv_app.name_key("TYC 4006-832-1"),
                                "comp2": clearv_app.name_key("TYC 4006-1-1")},
            comp_xy=None, comp_name=_Var("TYC 4006-1008-1"),
            check_xy=None, check_name=_Var("TYC 4006-832-1"),
            comp2_xy=(500.0, 400.0), comp2_name=_Var("TYC 4006-1-1"),       # marked on this image: stays
            _slot_notes={"comp": ("x", "y", False)}, preview=preview, _preview_foreign=foreign,
            _series_off_this_image=lambda: False,
            clear_mark=lambda role, redraw=True: cleared.append(role),
            _update_pick_label=lambda: None, refresh_preview=lambda: None, update_star_panel=lambda: None,
            log=said.append)
        a._series_slots_off = lambda: App._series_slots_off(a)
        return a, cleared, said

    def test_judged_before_the_series_state_is_cleared(self):
        # re-review: _series_off_this_image needs the series' comp positions, which _clear_series_state drops, so
        # Close series and the mode switch decide first and pass the answer in
        a, cleared, _ = self._app(foreign="")
        a._series_off_this_image = lambda: True        # the series is still open: another field
        off = App._series_slots_off(a)
        a._series_off_this_image = lambda: False       # after its state was cleared nothing can be told
        App._clear_series_slots(a, off)
        self.assertEqual(sorted(cleared), ["check", "comp"])
        src = _src()
        for anchor in ("    def close_series(self, asked: bool = False):",
                       'if not self._offer_series_save("switch modes"):'):
            i = src.index(anchor)
            part = src[i:i + 2500]
            self.assertLess(part.index("slots_off = self._series_slots_off()"), part.index("self._clear_series_state()"))
            self.assertIn("self._clear_series_slots(slots_off)", part)

    def test_unmarked_series_names_go_on_another_fields_image(self):
        a, cleared, said = self._app()
        App._clear_series_slots(a)
        self.assertEqual(sorted(cleared), ["check", "comp"])
        self.assertEqual(a._series_slot_names, {})
        self.assertIn("Comp 1", said[0])
        self.assertIn("another field", said[0])

    def test_no_image(self):
        a, cleared, said = self._app(preview=None, foreign="")
        App._clear_series_slots(a)
        self.assertEqual(sorted(cleared), ["check", "comp"])
        self.assertIn("no image is open", said[0])

    def test_the_series_own_field_keeps_them(self):
        a, cleared, said = self._app(foreign="")   # review S9: placed after the solve, may be used tonight
        App._clear_series_slots(a)
        self.assertEqual(cleared, [])
        self.assertEqual(said, [])

    def test_a_name_typed_since_stays(self):
        a, cleared, _ = self._app()
        a.check_name.set("TYC 1-2-3")
        App._clear_series_slots(a)
        self.assertEqual(cleared, ["comp"])

    def test_close_series_and_the_mode_switch_call_it_after_the_closed_line(self):
        src = _src()
        i = src.index("    def close_series(self, asked: bool = False):")
        part = src[i:i + 2500]
        self.assertLess(part.index('"Series closed."'), part.index("self._clear_series_slots(slots_off)"))
        i = src.index('self._site_back_after_series()   # 2.4.0 fit-in F4: as Close series does')
        self.assertIn("self._clear_series_slots(slots_off)", src[i:i + 200])   # review M4

    def test_a_load_over_a_load_keeps_the_names(self):
        src = _src()   # review M5
        self.assertIn("self._series_slot_names = series_slot_names_after_load(", src)   # (behaviour: TestReReviewFixes)


# ---- N5: no aperture verdict from another field's image -------------------------------------------------------

class TestN5ForeignImageAperture(unittest.TestCase):
    def test_no_aperture_line_on_another_fields_image(self):
        said = []
        a = types.SimpleNamespace(preview=object(), preview_is_debayered=True, _preview_foreign="HD 219134",
                                  _preview_token=0, log=said.append,
                                  radius=types.SimpleNamespace(get=lambda: (_ for _ in ()).throw(AssertionError)))
        App._aperture_caution(a)
        self.assertEqual(said, [])


class TestReReviewFixes(unittest.TestCase):
    """Second Fable review (28 Nov): S1 and nits 1-5; third check's nits (an already-dotted base)."""

    def test_marker_at_after_a_period_or_not(self):
        said = []
        a = types.SimpleNamespace(_edge_note=lambda role, xy: DRIFT_NOTE, status=types.SimpleNamespace(set=lambda t: 0),
                                  log=lambda t, **k: said.append(t), _place_finding=lambda r, t: 0, _slot_notes={},
                                  comp4_name=_Var("X"), update_star_panel=lambda: 0)
        a._comp_edge_unused_words = lambda role, xy: App._comp_edge_unused_words(a, role, xy)
        for base in ("X placed on X; type its magnitude.  Marker at (1, 2).", "X  V = 12.6 (APASS DR9)  Marker at (1, 2)."):
            said.clear()
            App._say_edge_unused(a, "comp4", (1, 2), base, base)
            self.assertIn(". Marker at (1, 2).", said[0])
            self.assertNotIn("..", said[0])
            self.assertNotIn("  Marker", said[0])

    def test_m5_load_over_load_behaviour(self):
        f = clearv_app.series_slot_names_after_load
        k = clearv_app.name_key
        first = f({}, {"comp": "TYC 1-1-1", "check": "TYC 2-2-2", "comp2": ""}, {"comp": "", "check": "", "comp2": ""},
                  {})
        self.assertEqual(first, {"comp": k("TYC 1-1-1"), "check": k("TYC 2-2-2")})
        # the same file again: no name changed, the earlier load's names still count
        again = f(first, {"comp": "TYC 1-1-1", "check": "TYC 2-2-2"}, {"comp": k("TYC 1-1-1"), "check": k("TYC 2-2-2")},
                  {})
        self.assertEqual(again, first)
        # B over A: the comp is B's now, the check (shared) stays counted, a kept slot never counts
        b = f(first, {"comp": "TYC 9-9-9", "check": "TYC 2-2-2"}, {"comp": k("TYC 1-1-1"), "check": k("TYC 2-2-2")},
              {"check": ("TYC 2-2-2", "")})
        self.assertEqual(b, {"comp": k("TYC 9-9-9")})
        # a name typed over since the first load is not the series'
        typed = f(first, {"comp": "mine", "check": "TYC 2-2-2"}, {"comp": k("mine"), "check": k("TYC 2-2-2")}, {})
        self.assertEqual(typed, {"check": k("TYC 2-2-2")})

    def test_s1_the_in_window_line_goes_when_the_check_ends(self):
        import tkinter
        import transit_ui
        try:
            root = tkinter.Tk()
        except tkinter.TclError:
            self.skipTest("no display")
        try:
            notes = tkinter.Text(root)
            notes.insert("end", "• a caution\n\n", "info")
            shown = []
            page = types.SimpleNamespace(notes=notes, _show_notes=shown.append)
            transit_ui.TransitPage._say_in_window(page, fit_process.IN_WINDOW_NOTE)
            self.assertIn("window's own process", notes.get("1.0", "end"))
            transit_ui.TransitPage._drop_in_window(page)
            self.assertNotIn("window's own process", notes.get("1.0", "end"))
            self.assertIn("a caution", notes.get("1.0", "end"))
        finally:
            root.destroy()

    def test_s1_both_done_handlers_drop_it(self):
        ui = _src("transit_ui.py")
        for fn in ("def _comp_check_done", "def _robust_done"):
            i = ui.index(fn)
            self.assertIn("self._drop_in_window()", ui[i:i + 250])

    def test_nits_1_2_cancel_and_close_heard_during_the_warm_up_wait(self):
        import threading
        import time
        was = (fit_process.ENABLED, fit_process._closed, fit_process._broken_why)
        fit_process.ENABLED, fit_process._closed, fit_process._broken_why = True, False, ""
        fit_process._warm_done.clear()
        try:
            ev = threading.Event()
            threading.Timer(0.3, ev.set).start()
            t0 = time.monotonic()
            with self.assertRaises(RuntimeError):
                fit_process.call(clearv_app.tcore.total_duration, 2.15, 6.0, 0.1, 0.15, cancel=ev)
            self.assertLess(time.monotonic() - t0, 3.0)
            fit_process._closed = True
            t0 = time.monotonic()
            out = fit_process.call(clearv_app.tcore.total_duration, 2.15, 6.0, 0.1, 0.15)
            self.assertAlmostEqual(out, clearv_app.tcore.total_duration(2.15, 6.0, 0.1, 0.15))
            self.assertLess(time.monotonic() - t0, 3.0)
            self.assertFalse(fit_process._all)   # no helper started after the window closed
        finally:
            fit_process._warm_done.set()
            fit_process.ENABLED, fit_process._closed, fit_process._broken_why = was


if __name__ == "__main__":
    unittest.main()
