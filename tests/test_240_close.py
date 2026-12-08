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

import numpy as np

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
        with tempfile.NamedTemporaryFile(suffix=".fits") as f:   # review nit 8: a single file in the box
            a.light_dir.set(f.name)
            self.assertEqual(a._calibrate_why(), a.CALIBRATE_LIGHTS_IS_FILE)
            a.light_dir.set("")



REPORT_HEAD = """#TYPE=EXOPLANET
#OBSCODE={obscode}
#SECONDARY_OBSCODES=
#SOFTWARE=SHOBS-P 2.4.0
#DELIM=,
#DATE_TYPE=BJD_TDB
#OBSDATE=01-JAN-2027
#OBSTYPE=CCD
#STAR_NAME=TOI-2046
#EXOPLANET_NAME=TOI-2046 b
#BINNING=2x2
#EXPOSURE_TIME=60.0
#OBSLAT=31.6800
#OBSLON=-110.8800
#OBSELEV=1268
#NOTES=test
#DETREND_PARAMETERS=AIRMASS
#MEASUREMENT_TYPE=Rnflux
#FILTER={filt}
#PRIORS=Period=1.4971842 +/- 0.000001,Rp/R*=0.12,a/R*=5.0 +/- 0.1,b=0.3 +/- 0.1,ecc=0,u1=0.4 +/- 0.1,u2=0.25 +/- 0.1
#DATE,DIFF,ERR,DETREND_1
"""


class TestSameObservationTwice(unittest.TestCase):
    """Multi-night pass (7 Dec 2026): an EXOTIC report and a SHOBS-P report of one MOBS night (other comps, so not the
    same data) were both fitted, counting one transit twice in the timing. Fable close-out review M1: known by the
    frame times (any kind of night), not the observer code; M2: no stale put-back state."""

    def _night(self, src, seed, filt="CV", keep_every=None, shift_s=0.0, kind="report", obscode="PJOO", n_tr=5):
        import multinight as mn
        from tests.test_2220_multinight import synth_night
        t, f, e, am = synth_night(n_tr, seed, npts=120)
        if keep_every:
            k = np.arange(len(t)) % keep_every != 0
            t, f, e, am = t[k], f[k], e[k], am[k]
        t = t + shift_s / 86400.0
        return mn._finish_night({"kind": kind, "path": "/x/" + src if kind != "current" else "", "source": src,
                                 "planet": "TOI-2046 b", "host": "TOI-2046", "filter": filt, "obsdate": "",
                                 "software": "", "t": t, "flux": f, "err": e, "err_raw": None, "airmass": am,
                                 "t_flip": None, "single_tc": None, "time_note": "", "report_planet": {},
                                 "notes": [], "obscode": obscode if kind == "report" else "", "exptime": 60.0})

    def test_second_reduction_left_out(self):
        import multinight as mn
        a = self._night("EXOTIC.txt", 1)
        b = self._night("SHOBS-P.txt", 2, keep_every=7)   # other fluxes, a few frames dropped: not the same data
        self.assertFalse(mn.same_data(a, b))
        self.assertTrue(mn.same_observation(a, b))
        mn.check_nights([a, b], "TOI-2046 b")
        self.assertTrue(a["use"])
        self.assertFalse(b["use"])
        self.assertIn("the same observation as EXOTIC.txt (the same frame times, observer PJOO, CV, 60 s), reduced "
                      "again", b["status"][1])
        self.assertIn("Leave out / put back includes it", b["status"][1])

    def test_either_order_keeps_the_first(self):
        import multinight as mn
        a, b = self._night("A.txt", 1), self._night("B.txt", 2, keep_every=7)
        mn.check_nights([b, a], "TOI-2046 b")
        self.assertTrue(b["use"])
        self.assertFalse(a["use"])

    def test_three_reductions_count_once(self):
        import multinight as mn
        n = [self._night("A.txt", 1), self._night("B.txt", 2, keep_every=7), self._night("C.txt", 3, keep_every=5)]
        mn.check_nights(n, "TOI-2046 b")
        self.assertEqual([x["use"] for x in n], [True, False, False])

    def test_any_kind_of_night(self):
        """M1: the Transit fit page's night and a fit CSV carry no observer code: the frame times still tell."""
        import multinight as mn
        cur = self._night("Transit fit page", 1, kind="current")
        rep = self._night("EXOTIC.txt", 2, keep_every=7)
        csv_ = self._night("fit.csv", 3, kind="csv", keep_every=5)
        mn.check_nights([cur, rep, csv_], "TOI-2046 b")
        self.assertEqual([x["use"] for x in (cur, rep, csv_)], [True, False, False])
        self.assertIn("(the same frame times, observer PJOO, CV, 60 s)", rep["status"][1])
        self.assertIn("(the same frame times, CV, 60 s)", csv_["status"][1])

    def test_start_vs_mid_exposure_stamps(self):
        import multinight as mn
        a, b = self._night("A.txt", 1), self._night("B.txt", 2, shift_s=30.0)   # one file stamps the start
        self.assertTrue(mn.same_observation(a, b))                           # 60 s exposures: half is 30 s
        a["exptime"] = b["exptime"] = None
        self.assertFalse(mn.same_observation(a, b), "no exposure known: no offset allowed")

    def _regular(self, n, cad_s, start_s=0.0, exptime=None, obscode="", filt="CV"):
        import multinight as mn
        t0 = 2460000.5
        t = t0 + (start_s + cad_s * np.arange(n)) / 86400.0
        return mn._finish_night({"kind": "report", "path": "", "source": f"cad{cad_s}", "planet": "TOI-2046 b",
                                 "host": "", "filter": filt, "obsdate": "", "software": "", "t": t,
                                 "flux": np.ones(n), "err": np.full(n, 0.002), "err_raw": None, "airmass": None,
                                 "t_flip": None, "single_tc": None, "time_note": "", "report_planet": {},
                                 "notes": [], "obscode": obscode, "exptime": exptime})

    def test_fast_cadence_is_not_a_twin(self):
        """Verify V1: two telescopes at 4 s and 4.28 s (3 s exposures) were called the same frames."""
        import multinight as mn
        for c1, c2 in ((4.0, 4.28), (6.0, 6.42), (7.0, 7.49)):
            for ex in (None, 3.0):
                a, b = self._regular(600, c1, exptime=ex), self._regular(600, c2, start_s=1.3, exptime=ex)
                self.assertFalse(mn.same_observation(a, b), (c1, c2, ex))
        # the same fast frames reduced twice are still caught
        a, b = self._regular(600, 4.0, exptime=3.0), self._regular(600, 4.0, start_s=0.1, exptime=3.0)
        self.assertTrue(mn.same_observation(a, b))

    def test_two_observer_codes_need_agreeing_stamps(self):
        """Verify V2: another observer's like setup (60 s, 62 s cadence, 20 s later) is not a twin; shared frames are."""
        import multinight as mn
        a = self._regular(200, 62.0, exptime=60.0, obscode="JABA")
        b = self._regular(200, 62.0, start_s=20.0, exptime=60.0, obscode="PJOO")
        self.assertFalse(mn.same_observation(a, b))
        c = self._regular(200, 62.0, start_s=0.5, exptime=60.0, obscode="PJOO")   # the same MOBS frames
        self.assertTrue(mn.same_observation(a, c))

    def test_other_exposure_is_other_frames(self):
        import multinight as mn
        a, b = self._regular(100, 62.0, exptime=60.0), self._regular(100, 62.0, exptime=30.0)
        self.assertFalse(mn.same_observation(a, b))

    def test_other_data_still_fitted(self):
        import multinight as mn
        a = self._night("A.txt", 1)
        cad = float(np.median(np.diff(a["t"]))) * 86400.0
        b = self._night("B.txt", 2, shift_s=0.37 * cad, obscode="JABA")   # another telescope's own clock
        self.assertFalse(mn.same_observation(a, b))
        mn.check_nights([a, b], "TOI-2046 b")
        self.assertTrue(b["use"])
        self.assertIn("(another observer)", b["status"][1])
        c = self._night("C.txt", 3, filt="TG")                            # another channel of the same frames
        self.assertFalse(mn.same_observation(a, c))
        mn.check_nights([a, c], "TOI-2046 b", per_filter=True)
        self.assertTrue(c["use"])
        self.assertIn("(another filter)", c["status"][1])
        d = self._night("D.txt", 4, shift_s=0.37 * cad, obscode="")
        mn.check_nights([a, d], "TOI-2046 b")
        self.assertIn("(other data)", d["status"][1])

    def test_put_back_and_stale_flags(self):
        import multinight as mn
        a, b = self._night("A.txt", 1), self._night("B.txt", 2, keep_every=7)
        b["twin_on"] = True
        mn.check_nights([a, b], "TOI-2046 b")
        self.assertTrue(b["use"])
        self.assertIn("put back by you: this transit counts twice", b["status"][1])
        mn.check_nights([b], "TOI-2046 b")       # A removed: no longer a twin, so no stale put-back is kept
        self.assertFalse(b["twin_on"])
        self.assertEqual(b["twin_of"], "")
        self.assertIn("that transit counts twice", mn.twice_words(["01-JAN-2027"]))

    def test_load_report_reads_who_and_how(self):
        import multinight as mn
        from tests.test_2220_multinight import synth_night
        t, f, e, am = synth_night(5, 1, npts=60)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "AAVSO_TOI-2046b_01-JAN-2027_SHOBS-P.txt")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(REPORT_HEAD.format(obscode="pjoo", filt="CV"))
                for k in range(len(t)):
                    fh.write(f"{t[k]:.8f},{f[k]:.7f},{e[k]:.7f},{am[k]:.7f}\n")
            n = mn.load_night(p)
        self.assertEqual((n["obscode"], n["exptime"], n["binning"]), ("PJOO", 60.0, "2x2"))

    def test_night_from_result_carries_the_observer(self):
        import multinight as mn
        r = {"t": [1.0, 2.0], "flux": [1.0, 1.0], "err": [0.1, 0.1], "summary": {}, "planet": {"name": "X b"}}
        n = mn.night_from_result(r, {"obscode": "jaba", "exposure": "180.0", "binning": "1X1", "filter": "TG"})
        self.assertEqual((n["obscode"], n["exptime"], n["binning"]), ("JABA", 180.0, "1x1"))


@unittest.skipUnless(HAVE_TK, "needs Tk")
class TestSameObservationWindow(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from tests.test_2220_multinight import _FakeApp
        self.root = tk.Tk()
        self.app = _FakeApp(self.root)
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        try:
            self.root.destroy()
        except Exception:
            pass
        shutil.rmtree(self.dir, ignore_errors=True)

    def pump(self, until, timeout=300):
        import time
        end = time.time() + timeout
        while time.time() < end:
            self.app.drain()
            self.root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def _twin_row(self, w, twin):
        return next(i for i, n in w._iids.items() if n is twin)

    def test_one_press_each_way_and_after_a_remove(self):
        import multinight as mn
        w = mn.MultiNightWindow(self.app, None)
        w.planet = {"name": "TOI-2046 b"}
        mk = TestSameObservationTwice._night
        a, b = mk(self, "EXOTIC.txt", 1), mk(self, "SHOBS-P.txt", 2, keep_every=7)
        w.nights = [a, b]
        w.refresh_nights()
        self.assertFalse(b["use"])
        w.tree.selection_set(self._twin_row(w, b))
        w.toggle_selected()                       # one press puts it back
        self.assertTrue(b["use"])
        w.tree.selection_set(self._twin_row(w, a))
        w.remove_selected()                       # M2: remove the first, then one press leaves B out
        self.assertTrue(b["use"])
        w.tree.selection_set(self._twin_row(w, b))
        w.toggle_selected()
        self.assertFalse(b["use"])
        self.assertIn("left out by you", b["status"][1])

    def test_no_transit_measured_twin_needs_one_press(self):
        import multinight as mn
        w = mn.MultiNightWindow(self.app, None)
        w.planet = {"name": "TOI-2046 b"}
        mk = TestSameObservationTwice._night
        a, b = mk(self, "A.txt", 1), mk(self, "B.txt", 2, keep_every=7)
        b.update(user_off=True, off_reason="its single-night fit found no transit")
        w.nights = [a, b]
        w.refresh_nights()
        self.assertFalse(b["use"])
        w.tree.selection_set(self._twin_row(w, b))
        w.toggle_selected()
        self.assertTrue(b["use"])

    def test_fitted_twin_is_said_in_the_reading_and_csv(self):
        import multinight as mn
        import transit_ui as tui
        from tests.test_2220_multinight import PLANET, single_fit
        paths = []
        for i, nn in enumerate((100, 102)):
            p = os.path.join(self.dir, f"TOI-2046b_CV_0{i + 1}-OCT-2026_SHOBS-P_transit_fit.csv")
            tui.write_fit_csv(p, single_fit(nn, i + 1), False, {"filter": "CV"})
            paths.append(p)
        # a second reduction of the first night: the same frame times, other fluxes
        r2 = dict(single_fit(100, 9))
        p2 = os.path.join(self.dir, "TOI-2046b_CV_01-OCT-2026_other_transit_fit.csv")
        tui.write_fit_csv(p2, r2, False, {"filter": "CV"})
        page = type("P", (), {"current_planet": lambda s: dict(PLANET), "result": None,
                              "detrend_airmass": type("V", (), {"get": lambda s: True})(),
                              "detrend_time": type("V", (), {"get": lambda s: False})()})()
        w = mn.MultiNightWindow(self.app, page)
        w.add_files(paths + [p2])
        self.root.update()
        twin = w.nights[2]
        self.assertFalse(twin["use"], twin["status"])
        self.assertTrue(twin["twin_of"])
        w.tree.selection_set(self._twin_row(w, twin))
        w.toggle_selected()
        self.assertTrue(twin["use"])
        w.mcmc.set("Quick (1,500 steps)")
        w.run_fit()
        self.assertTrue(self.pump(lambda: not w._running))
        self.assertIsNotNone(w.fit, w.prog_text.get())
        self.assertEqual(len(w.fit["counted_twice"]), 1)
        self.assertIn("counts twice", w.reading.get("1.0", "end"))
        out = os.path.join(self.dir, "t.csv")
        mn.write_timing_csv(out, w.fit, w.analysis, {})
        with open(out, encoding="utf-8") as fh:
            self.assertIn("counts twice in the timing", fh.read())
        # leaving it out again marks the fit out of date (#127)
        w.tree.selection_set(self._twin_row(w, twin))
        w.toggle_selected()
        self.root.update()
        self.assertTrue(w._stale)
        self.assertIn("reduced again: left out so the transit counts once", twin["status"][1],
                      "verify V4: back to its default status, not 'left out by you'")
        self.assertFalse(twin.get("user_off"))


if __name__ == "__main__":
    unittest.main()
