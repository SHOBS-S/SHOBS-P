"""2.4.0 close-out (7 Dec 2026): the last two known nits before the release.
#120 beta nit (John 4 Dec): after Use suggested comps the pick buttons (Target / Comps / Check) move on with the
page's steps, as the solve moves Target to Comps; never when the user picked a step on this image.
30 Nov nit (#79 family): Build masters and calibrate is grayed, with its reason on hover, while the Lights box is
empty (it popped "No light frames found" after the press)."""
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import clearv_app  # noqa: E402
from clearv_app import App  # noqa: E402

try:
    import tkinter as _tk
    _r = _tk.Tk()
    _r.destroy()
    HAVE_TK = True
except Exception:
    HAVE_TK = False


@unittest.skipUnless(HAVE_TK, "needs Tk")
class TestCloseNits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        clearv_app.LOG_FILE = os.path.join(tempfile.gettempdir(), "shobs_p_test_240_close.log")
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
        a = self.app
        a.mode_key = "transits"
        a._pick_user_chosen = False
        a.pick_mode.set("comp")
        a.target_xy = (100.0, 100.0)
        for r in clearv_app.COMP_ROLES:
            setattr(a, f"{r}_xy", None)
        a.check_xy = None

    # ---- #120 ----
    def test_moves_to_check_after_suggested_comps(self):
        a = self.app
        a.comp_xy = (200.0, 200.0)
        self.assertTrue(a._advance_pick_after_suggested())
        self.assertEqual(a.pick_mode.get(), "check")

    def test_moves_to_check_when_check_also_filled(self):
        a = self.app
        a.comp_xy = (200.0, 200.0)
        a.check_xy = (300.0, 300.0)
        a._advance_pick_after_suggested()
        self.assertEqual(a.pick_mode.get(), "check")

    def test_next_empty_step(self):
        a = self.app
        a.pick_mode.set("target")
        self.assertTrue(a._advance_pick_after_suggested())   # no comp marked: Comps is the next step
        self.assertEqual(a.pick_mode.get(), "comp")
        a.target_xy = None
        a.pick_mode.set("check")
        a._advance_pick_after_suggested()
        self.assertEqual(a.pick_mode.get(), "target")

    def test_users_choice_respected(self):
        a = self.app
        a.comp_xy = (200.0, 200.0)
        a._pick_user_chosen = True
        self.assertFalse(a._advance_pick_after_suggested())
        self.assertEqual(a.pick_mode.get(), "comp")

    def test_watch_and_discovery_left_alone(self):
        a = self.app
        a.comp_xy = (200.0, 200.0)
        a.pick_mode.set("watch")
        self.assertFalse(a._advance_pick_after_suggested())
        self.assertEqual(a.pick_mode.get(), "watch")
        a.mode_key = "discovery"
        a.pick_mode.set("comp")
        self.assertFalse(a._advance_pick_after_suggested())

    def test_use_suggested_comps_calls_it(self):
        src = open(os.path.join(HERE, "clearv_app.py"), encoding="utf-8").read()
        body = src[src.index("    def use_suggested_comps(self):"):src.index("    def _slot_key(self, role: str):")]
        self.assertIn("self._advance_pick_after_suggested()", body)

    # ---- 30 Nov nit ----
    def test_calibrate_grayed_without_lights(self):
        a = self.app
        a.light_dir.set("")
        self.assertEqual(a._calibrate_why(), a.CALIBRATE_NEEDS_LIGHTS)
        a.gates.refresh()
        a.update_idletasks()
        self.assertTrue(a.calibrate_button.instate(["disabled"]))
        self.assertEqual(a.gates.reason(a.calibrate_button), a.CALIBRATE_NEEDS_LIGHTS)
        with tempfile.TemporaryDirectory() as d:
            a.light_dir.set(d)
            self.assertEqual(a._calibrate_why(), "")
            a.gates.refresh()
            a.update_idletasks()
            self.assertFalse(a.calibrate_button.instate(["disabled"]))
            a.light_dir.set("")


if __name__ == "__main__":
    unittest.main()


class TestSameObservationTwice(unittest.TestCase):
    """Multi-night pass (7 Dec 2026): an EXOTIC report and a SHOBS-P report of one MOBS night (same OBSCODE, filter,
    exposure and binning, other comps) were both fitted as 'another observer or filter', counting one transit twice
    in the timing. The second is now left out by default (Leave out / put back includes it)."""

    def _night(self, src, seed, obscode="PJOO", filt="CV", exptime=60.0, binning="2x2", npts=120, step=1):
        import multinight as mn
        from tests.test_2220_multinight import synth_night
        t, f, e, am = synth_night(5, seed, npts=npts)
        t, f, e, am = t[::step], f[::step], e[::step], am[::step]
        return mn._finish_night({"kind": "report", "path": "/x/" + src, "source": src, "planet": "TOI-2046 b",
                                 "host": "TOI-2046", "filter": filt, "obsdate": "", "software": "", "t": t,
                                 "flux": f, "err": e, "err_raw": None, "airmass": am, "t_flip": None,
                                 "single_tc": None, "time_note": "", "report_planet": {}, "notes": [],
                                 "obscode": obscode, "exptime": exptime, "binning": binning})

    def test_second_reduction_left_out(self):
        import multinight as mn
        a = self._night("EXOTIC.txt", 1)
        b = self._night("SHOBS-P.txt", 2, npts=90)   # other points: same_data cannot see it
        self.assertFalse(mn.same_data(a, b))
        self.assertTrue(mn.same_observation(a, b))
        mn.check_nights([a, b], "TOI-2046 b")
        self.assertTrue(a["use"])
        self.assertFalse(b["use"])
        self.assertIn("the same observation as EXOTIC.txt (observer PJOO, CV, 60 s), reduced again", b["status"][1])
        self.assertIn("Leave out / put back includes it", b["status"][1])

    def test_put_back_by_hand(self):
        import multinight as mn
        a, b = self._night("EXOTIC.txt", 1), self._night("SHOBS-P.txt", 2, npts=90)
        b["twin_on"] = True
        mn.check_nights([a, b], "TOI-2046 b")
        self.assertTrue(b["use"])
        self.assertIn("put back by you: this transit counts twice", b["status"][1])

    def test_other_observer_or_filter_still_fitted(self):
        import multinight as mn
        a = self._night("A.txt", 1)
        b = self._night("B.txt", 2, obscode="JABA")
        mn.check_nights([a, b], "TOI-2046 b")
        self.assertTrue(b["use"])
        self.assertIn("(another observer)", b["status"][1])
        c = self._night("C.txt", 3, filt="TG")
        mn.check_nights([a, c], "TOI-2046 b", per_filter=True)
        self.assertTrue(c["use"])
        self.assertIn("(another filter)", c["status"][1])
        d = self._night("D.txt", 4, exptime=120.0)   # same code and filter, other exposure: another telescope
        self.assertFalse(mn.same_observation(a, d))
        e = self._night("E.txt", 5, obscode="")     # no observer code (a fit CSV): never called a twin
        self.assertFalse(mn.same_observation(a, e))
        mn.check_nights([a, e], "TOI-2046 b")
        self.assertIn("(other data)", e["status"][1])

    @unittest.skipUnless(HAVE_TK, "needs Tk")
    def test_window_toggle_puts_it_back_and_out_again(self):
        import tkinter as tk
        import multinight as mn
        from tests.test_2220_multinight import _FakeApp
        root = tk.Tk()
        try:
            app = _FakeApp(root)
            w = mn.MultiNightWindow(app, None)
            w.planet = {"name": "TOI-2046 b"}
            w.nights = [self._night("EXOTIC.txt", 1), self._night("SHOBS-P.txt", 2, npts=90)]
            w.refresh_nights()
            twin = w.nights[1]
            self.assertFalse(twin["use"])
            iid = next(i for i, n in w._iids.items() if n is twin)
            w.tree.selection_set(iid)
            w.toggle_selected()
            self.assertTrue(twin["use"])
            iid = next(i for i, n in w._iids.items() if n is twin)
            w.tree.selection_set(iid)
            w.toggle_selected()
            self.assertFalse(twin["use"])
            self.assertFalse(twin.get("user_off"))
        finally:
            root.destroy()
