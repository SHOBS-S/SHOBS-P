"""2.4.0 (#146, Joanna Puszkarska's Qatar-2 b test package, 15 Dec 2026): the target's sky ring cut by the frame edge
was measured silently (#119's edge rule covered comps and the check only). Now each frame where the target's ring runs
past the edge (the same rule, sky_ring_past_edge) carries the flag 'ringcut' and the share of the ring on the frame
(Obs.ring_on): left out like other flagged frames, named in the run's log, the fit's notes and the report NOTES, put back
by Refit with flagged frames (with a caution), tried both ways by the robustness check, and warned of at pick time over
the night's drift."""
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402
import matplotlib  # noqa: E402

matplotlib.use("Agg")

import photometry_core as core  # noqa: E402
import stack_core  # noqa: E402
import transit_core as tc  # noqa: E402
import transit_ui as tu  # noqa: E402
from clearv_app import App  # noqa: E402

HDR = {"EXPTIME": 60.0, "DATE-OBS": "2026-11-13T23:42:41"}


def _frame(tx, ty=100.0, shape=(200, 300)):
    img = np.full(shape, 100.0)
    yy, xx = np.mgrid[0:shape[0], 0:shape[1]]
    for (x, y, a) in ((tx, ty, 5000.0), (150.0, 100.0, 5000.0), (220.0, 60.0, 5000.0)):
        img += a * np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2 * 1.5 ** 2))
    return img


def _reduce(tx):
    target = core.Star("T", tx, 100.0)
    comps = [core.Star("A", 150.0, 100.0, 11.0), core.Star("B", 220.0, 60.0, 11.0)]
    return core.reduce_frame(_frame(tx), dict(HDR), target, comps, None, 4.0, 8.0, 18.0)


class RingShare(unittest.TestCase):
    def test_whole_half_and_none(self):
        shape = (200, 300)
        self.assertEqual(core.sky_ring_on_frame(shape, 150.0, 100.0, 8.0, 18.0), 1.0)
        half = core.sky_ring_on_frame(shape, 0.0, 100.0, 8.0, 18.0)   # centered on the first column
        self.assertTrue(0.45 < half < 0.6, half)
        self.assertEqual(core.sky_ring_on_frame(shape, -40.0, 100.0, 8.0, 18.0), 0.0)
        self.assertTrue(np.isnan(core.sky_ring_on_frame(shape, float("nan"), 100.0, 8.0, 18.0)))

    def test_agrees_with_the_one_edge_rule(self):
        shape = (200, 300)
        for x in (17.0, 18.0, 25.0, 281.0, 282.0):
            past = core.sky_ring_past_edge(shape, x, 100.0, 18.0)
            self.assertEqual(past, core.sky_ring_on_frame(shape, x, 100.0, 8.0, 18.0) < 1.0, x)


class FlagInReduceFrame(unittest.TestCase):
    def test_target_well_inside_is_not_flagged(self):
        o = _reduce(60.0)
        self.assertNotIn(core.RING_CUT_FLAG, o.flag.split())
        self.assertEqual(o.ring_on, 1.0)

    def test_target_ring_past_the_edge_is_flagged_and_measured(self):
        o = _reduce(12.0)   # aperture (4 px) on the frame, ring (18 px) past the edge
        self.assertIn(core.RING_CUT_FLAG, o.flag.split())
        self.assertTrue(0.5 < o.ring_on < 1.0, o.ring_on)
        self.assertTrue(np.isfinite(o.mag))   # still measured: the flag leaves it out, the value is kept

    def test_saved_with_the_series(self):
        o = _reduce(12.0)
        d = core.obs_to_dict(o)
        self.assertAlmostEqual(d["ring_on"], round(o.ring_on, 4))
        back = core.obs_from_dict(d)
        self.assertAlmostEqual(back.ring_on, o.ring_on, places=4)
        self.assertIn(core.RING_CUT_FLAG, back.flag.split())
        old = dict(d)
        old.pop("ring_on")
        self.assertTrue(np.isnan(core.obs_from_dict(old).ring_on))   # measured before 2.4.0: not recorded

    def test_cloud_flags_keep_it(self):
        pts = []
        for k in range(30):
            o = core.Obs(jd=2461000.6 + k * 0.001, mag=11.0, merr=0.003, cmag=-5.0, kmag=None, airmass=1.2,
                         path=f"f{k}.fit", exptime=60.0, flux_var=1.0, flux_comp=1.0, night="n1")
            o.flag = core.RING_CUT_FLAG if k > 25 else ""
            pts.append(o)
        core.apply_cloud_flags(pts, 0.2)
        core.apply_trim_flags(pts, {})
        self.assertEqual(sum(core.RING_CUT_FLAG in o.flag.split() for o in pts), 4)

    def test_kept_out_of_stacks(self):
        self.assertIn(core.RING_CUT_FLAG, stack_core.LEAVE_OUT)


def _obs(k, flag, ring=float("nan")):
    o = core.Obs(jd=2461000.6 + k * 0.001, mag=11.0, merr=0.003, cmag=-5.0, kmag=None, airmass=1.2,
                 path=f"/data/n/f{k:03d}.fits", exptime=60.0, flux_var=1.0, flux_comp=1.0, night="n")
    o.flag, o.ring_on = flag, ring
    return o


class TransitPage(unittest.TestCase):
    def test_label_and_info(self):
        cloud = [_obs(1, "cloud")]
        cut = [_obs(3, core.RING_CUT_FLAG, 0.7), _obs(2, core.RING_CUT_FLAG, 0.9)]
        self.assertEqual(tu.flagged_label(cloud), "cloud")
        self.assertEqual(tu.flagged_label(cut), "sky ring cut")
        self.assertEqual(tu.flagged_label(cloud + cut), "cloud or sky ring cut")
        self.assertEqual(tu.flagged_label([_obs(1, core.SMEAR_FLAG)] + cut), "cloud or smeared or sky ring cut")
        info = tu.ring_cut_info(cloud + cut)
        self.assertEqual(info["n"], 2)
        self.assertEqual(len(info["frames"]), 2)
        self.assertAlmostEqual(info["min_on"], 0.7)
        self.assertIsNone(tu.ring_cut_info(cloud))
        self.assertEqual(tc.RING_CUT_WORDS, core.RING_CUT_LABEL)

    def test_put_back_set_takes_ring_cut_frames(self):
        pts = [_obs(1, "cloud"), _obs(2, core.RING_CUT_FLAG), _obs(3, "sat"), _obs(4, "cloud " + core.RING_CUT_FLAG),
               _obs(5, ""), _obs(6, core.RING_CUT_FLAG + " sat")]
        got = tu.putback_frames(pts, "n", {id(pts[4])})
        self.assertEqual([o.jd for o in got], [pts[0].jd, pts[1].jd, pts[3].jd])

    def test_notes_when_left_out_and_when_put_back(self):
        rc = {"n": 7, "frames": [str(k) for k in range(31, 38)], "text": core.frame_ranges_text(range(31, 38)),
              "min_on": 0.62}
        flags = tc.flagged_frame_flags({"excluded": {"t": np.zeros(7), "label": "sky ring cut", "ring_cut": rc}})
        notes = [x for lv, x in flags if "sky ring" in x]
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0], "7 frames left out of the fit: the target's sky ring (out to the sky-out radius) "
                                   "runs past the frame edge there (frames 31–37; as little as 62 % of the ring on "
                                   "the frame), so its sky would be measured on part of the ring. Refit with flagged "
                                   "frames puts them back (error bars doubled).")
        rep = tc.ring_cut_note(rc, ascii_only=True, report=True)   # Fable R1 m6: no page buttons in a report
        self.assertEqual(rep, "7 frames left out of the fit: the target's sky ring ran past the frame edge (frames "
                              "31-37; as little as 62 % of the ring on the frame).")
        back = tc.flagged_frame_flags({"with_flagged": {"n": 7, "label": "sky ring cut", "factor": 2.0},
                                       "excluded": None})
        self.assertTrue([x for lv, x in back if lv == "warn" and "sky ring cut by the frame edge" in x])
        cloud = tc.flagged_frame_flags({"with_flagged": {"n": 3, "label": "cloud", "factor": 2.0}})
        self.assertFalse([x for lv, x in cloud if "sky ring" in x])

    def test_a_real_fit_carries_the_note(self):
        rng = np.random.default_rng(4)
        t = 2461000.62 + np.arange(200) * 0.0008
        f = tc.occultation(tc.separation(t, 2461000.70, 2.0, 8.0, 0.3), 0.1, 0.45, 0.25) + rng.normal(0, 0.002, 200)
        planet = tc.complete_planet({"period": 2.0, "t0": 2461000.70, "k": 0.1, "a_rs": 8.0, "b": 0.3,
                                     "teff": 5600})
        rc = {"n": 2, "frames": ["1", "2"], "text": "1–2", "min_on": 0.7}
        r = tc.fit_transit(t, f, np.full(200, 0.002), 1.2 + 40 * (t - t.mean()) ** 2, planet, mcmc_steps=150,
                           excluded={"t": np.array([2461000.9]), "jd": np.array([2461000.9]), "label": "sky ring cut",
                                     "ring_cut": rc})
        self.assertTrue([x for lv, x in r["flags"] if x.startswith("2 frames left out of the fit: the target's sky")])

    def test_share_words(self):
        self.assertEqual(tc.ring_share_words(0.62), "; as little as 62 % of the ring on the frame")
        self.assertEqual(tc.ring_share_words(1.0), "; under 1 % of the ring off the frame")   # a ring that grazes
        self.assertEqual(tc.ring_share_words(float("nan")), "")

    def test_fitted_as_they_are_is_said(self):
        # Fable R1 m2: Leave flagged points out unticked: the frames are IN the fit, with a caution
        cut = [_obs(3, core.RING_CUT_FLAG, 0.7), _obs(4, core.RING_CUT_FLAG, 0.8)]
        meta = {"ring_cut_in_fit": {"obs": cut, "t": np.array([2461000.7, 2461000.8])}}
        result = {"t": np.array([2461000.6, 2461000.7]), "flags": []}   # the second one was trimmed
        tu.mark_ring_cut_in_fit(result, meta)
        self.assertEqual(result["ring_cut_in_fit"]["n"], 1)
        self.assertTrue(result["flags"][0][1].startswith("1 frame in this fit has the target's sky ring cut"))
        result = {"t": np.array([2461000.6]), "flags": []}
        tu.mark_ring_cut_in_fit(result, meta)
        self.assertNotIn("ring_cut_in_fit", result)
        self.assertEqual(result["flags"], [])

    def test_trim_keeps_the_words_true(self):
        # Fable R1 M2: a trim that takes ring-cut frames out of the put-back set updates its words
        cut = [_obs(k, core.RING_CUT_FLAG, 0.7) for k in range(3)]
        cloud = [_obs(9, "cloud")]
        fl_obs = np.array(cut + cloud, dtype=object)
        tfl = np.array([2461000.80, 2461000.81, 2461000.82, 2461000.95])
        ex = {"flagged": {"t": tfl, "flux": np.ones(4), "err": np.ones(4), "airmass": np.ones(4),
                          "after_flip": np.zeros(4, bool), "jd": tfl, "obs": fl_obs,
                          "label": tu.flagged_label(fl_obs), "ring_cut": tu.ring_cut_info(fl_obs)}}
        t = 2461000.6 + np.arange(100) * 0.003
        page = types.SimpleNamespace(_trims=[(2461000.79, 2461000.83)], _data_extra=ex)
        page._trim_mask = lambda tt, trims=None: tu.TransitPage._trim_mask(page, tt, trims)
        page._trim_info = lambda *a, **k: tu.TransitPage._trim_info(page, *a, **k)
        page._time_map = None
        page._bjd_offset = lambda first, ascii_only=False: ""
        page._bjd_to_clock = lambda *a, **k: "21:00"
        *_rest, info = tu.TransitPage._apply_trim(page, t, np.ones(100), np.ones(100), np.ones(100))
        # Fable R2 N4 / R3 N3: the trim note and the fit CSV's trimmed rows use the trimmed frames' own label
        self.assertIn("(3 frames flagged sky ring cut there are left out too)", info["text"])
        self.assertEqual(info["flagged_cut"]["label"], "sky ring cut")
        left = ex["flagged"]
        self.assertEqual(len(left["t"]), 1)
        self.assertEqual(left["label"], "cloud")
        self.assertIsNone(left["ring_cut"])

    def test_no_usable_points_names_the_flag(self):
        # Fable R1 M4: a night where most frames are ring-cut says why, and the ways out
        pts = [_obs(k, core.RING_CUT_FLAG if k > 5 else "", 0.7) for k in range(30)]
        app = types.SimpleNamespace(observations=pts, _usable=lambda: [o for o in pts if not o.flag])
        page = types.SimpleNamespace(app=app, report=None, night=_Var("n"))
        with self.assertRaises(ValueError) as cm:
            tu.TransitPage._data(page)
        self.assertIn("24 frames are flagged 'sky ring cut'", str(cm.exception))
        self.assertIn("smaller sky-out radius", str(cm.exception))

    def test_robustness_tries_them_both_ways(self):
        # the flagged frames ("flagged" = the put-back-able frames, whatever their label) are put back in one refit
        rng = np.random.default_rng(4)
        t = 2461000.62 + np.arange(200) * 0.0008
        f = tc.occultation(tc.separation(t, 2461000.70, 2.0, 8.0, 0.3), 0.1, 0.45, 0.25) + rng.normal(0, 0.002, 200)
        planet = tc.complete_planet({"period": 2.0, "t0": 2461000.70, "k": 0.1, "a_rs": 8.0, "b": 0.3,
                                     "teff": 5600})
        keep = np.arange(200) < 190
        fl = {"t": t[~keep], "flux": f[~keep] - 0.05, "err": np.full(10, 0.002), "airmass": np.full(10, 1.2)}
        rob = tc.robustness_check(t[keep], f[keep], np.full(190, 0.002), np.full(190, 1.2), planet,
                                  {"depth": (0.01, 0.0005), "tc": (2461000.70, 0.0005)}, (False, False, False),
                                  flagged=fl, allow_airmass=False)
        self.assertTrue([r for r in rob["rows"] if r["label"] == "the 10 flagged frames put back"])


class _Var:
    def __init__(self, v):
        self.v = v

    def get(self):
        return self.v


def _pick_app(drift_regs=None, mode="transits"):
    """A stand-in for App with what _edge_note needs for the target."""
    app = types.SimpleNamespace(preview=np.zeros((200, 650)), sky_out=_Var("10"), radius=_Var("4"), mode_key=mode)
    app._num = lambda var, default=None: float(var.get())
    app._series_drift = lambda start=False: ({"regs": drift_regs, "how": "series"} if drift_regs else None)
    app._target_edge_note = lambda xy, dist, so: App._target_edge_note(app, xy, dist, so)
    app._edge_px = App._edge_px
    return app


def _move_x(by):
    """core.move_points stand-in: each 'registration' is a shift in x."""
    return lambda pts, reg, shape: np.asarray(pts, dtype=float) + np.array([by(reg), 0.0])


class PickTimeWarning(unittest.TestCase):
    def test_this_frame(self):
        app = _pick_app()
        self.assertEqual(App._edge_note(app, "target", (300.0, 100.0)), "")
        note = App._edge_note(app, "target", (643.0, 100.0))
        self.assertTrue(note.startswith("⚠ only 6 px from the frame edge"), note)
        self.assertIn("flagged 'sky ring cut'", note)
        self.assertIn("Refit with flagged frames", note)
        # Fable R1 N6: one decimal where whole px would read as enough
        note = App._edge_note(app, "target", (639.4, 100.0))
        self.assertTrue(note.startswith("⚠ only 9.6 px from the frame edge"), note)
        # Fable R1 m5: aperture off the frame: skipped, not flagged
        note = App._edge_note(app, "target", (646.0, 100.0))
        self.assertIn("is not on the frame, so this frame and any like it are skipped", note)
        self.assertNotIn("flagged", note)

    def test_variables_mode_names_its_own_way_back(self):
        note = App._edge_note(_pick_app(mode="variables"), "target", (643.0, 100.0))
        self.assertIn("Unticking Leave flagged points out on the Output page", note)
        self.assertNotIn("Refit", note)

    def test_over_the_night(self):
        # Joanna's night: the target drifts from x 612 to 646 on a 650 px wide frame (sky ring out to 10 px)
        regs = [(f"{k}", k) for k in range(1, 38)]
        app = _pick_app(drift_regs=regs)
        with mock.patch.object(core, "move_points", _move_x(lambda k: 34.0 * (k - 1) / 36.0)):
            note = App._edge_note(app, "target", (612.0, 100.0))
        self.assertTrue(note.startswith("⚠ the field drifts toward the frame edge on other frames"), note)
        self.assertIn("flagged 'sky ring cut' and left out", note)
        self.assertIn("it is off the frame edge on frames", note)
        self.assertIn("Refit with flagged frames", note)
        self.assertNotIn("pick a star further in", note)

    def test_this_frame_cut_others_off(self):
        # Fable R3 m1: this frame's own state is its own clause
        regs = [(f"{k}", k) for k in range(1, 3)]
        app = _pick_app(drift_regs=regs)
        with mock.patch.object(core, "move_points", _move_x(lambda k: 4.0 + k)):
            note = App._edge_note(app, "target", (641.0, 100.0))
        self.assertIn("it is off the frame edge on frames 1, 2, so it is not measured there; on this frame its sky "
                      "ring runs past the edge too.", note)
        self.assertIn("Refit with flagged frames", note)

    def test_this_frame_is_the_worst(self):
        # Fable R1 M1: the frame on the page is the one at the edge; the night's other frames are clear
        regs = [(f"{k}", k) for k in range(1, 6)]
        app = _pick_app(drift_regs=regs)
        with mock.patch.object(core, "move_points", _move_x(lambda k: -3.0 * k - 12.0)):
            note = App._edge_note(app, "target", (642.0, 100.0))
        self.assertTrue(note.startswith("⚠ only 7 px from the frame edge"), note)
        self.assertNotIn("frames 1", note)
        with mock.patch.object(core, "move_points", _move_x(lambda k: -3.0 * k - 12.0)):
            note = App._edge_note(app, "target", (300.0, 100.0))
        self.assertEqual(note, "")


class RemeasureTarget(unittest.TestCase):
    """Fable R1 M3: the robustness check's aperture / sky-ring variants leave out a frame where THEIR ring cuts the
    target's (the night's own ring on the frame)."""

    def test_wider_ring_leaves_the_frame_out(self):
        import stack_ui
        img = _frame(60.0, shape=(200, 300))   # the target's two spots, comp A at 150, B at 220
        yy, xx = np.mgrid[0:200, 0:300]
        img = img + 5000.0 * np.exp(-((xx - 11.0) ** 2 + (yy - 100.0) ** 2) / (2 * 1.5 ** 2))
        obs = []
        for k, x in enumerate((60.0, 11.0)):   # frame 2: its ring at 8.5-11.5 px is cut, at 7-10 px it is not
            o = _obs(k, "")
            o.pos = {"t": [x, 100.0], "c": [[150.0, 100.0], [220.0, 60.0]]}
            obs.append(o)
        plan = {"obs": obs, "cols": [(0, "A"), (1, "B")], "r": 4.0, "si": 7.0, "so": 10.0, "binning": 1,
                "masters": None, "pattern": core.MONO, "debayer": "", "why": "",
                "variants": [("sky", "sky ring 8.5–11.5 px", 4.0, 8.5, 11.5)]}
        app = types.SimpleNamespace(call_ui=lambda *a, **k: None)
        page = types.SimpleNamespace(app=app, _robust_progress=None)
        with mock.patch.object(stack_ui, "load_frame", lambda path, b, m: (img, {}, img)), \
                mock.patch.object(core, "debayer", lambda cal, p, d: cal), \
                mock.patch.object(tu, "_app_module", lambda a: types.SimpleNamespace(log_to_file=lambda m: None)):
            out, why = tu.TransitPage._robust_remeasure(page, plan, 1, types.SimpleNamespace(is_set=lambda: False))
        self.assertEqual(len(out), 1)
        fac = out[0][2]
        self.assertTrue(np.isfinite(fac[0]))
        self.assertTrue(np.isnan(fac[1]))
        self.assertIn("the target's sky ring runs past the frame edge", why)
        self.assertIn("sky ring 8.5–11.5 px: 1 frame", why)


class CompsKeepThem(unittest.TestCase):
    """Fable R1 m8: the flag is about the target's sky; the comps were measured fine."""

    def test_comp_health_keeps_ring_cut_frames(self):
        pts = [_obs(1, ""), _obs(2, core.RING_CUT_FLAG), _obs(3, "cloud"), _obs(4, core.TRANSIT_FLAG)]
        seen = {}

        def health(points, *a, **k):
            seen["jd"] = [o.jd for o in points]
            raise RuntimeError("stop")
        app = types.SimpleNamespace(observations=pts, comps_used=["A"], check_used=None, _star_aliases=lambda: {},
                                    _spares_in_series=lambda: [], _pier_night_sign=lambda: None,
                                    _linear_limit=lambda: None, _num=lambda v, d=None: d, sat_limit=None)
        with mock.patch.object(core, "comp_health", health):
            with self.assertRaises(RuntimeError):
                App.show_comp_health(app)
        self.assertEqual(seen["jd"], [pts[0].jd, pts[1].jd, pts[3].jd])

    def test_steadiest_spare_keeps_them(self):
        pts = []
        for k in range(12):
            o = _obs(k, core.RING_CUT_FLAG if k % 2 else "")
            o.cmag, o.spare_insts = -5.0, {"S": -4.0 + (0.001 if k % 3 else 0.0)}
            pts.append(o)
        app = types.SimpleNamespace(spare_marks=[(10.0, 20.0, "S")], observations=pts, _latest_night=lambda: "n")
        got = App._steadiest_spare(app)
        self.assertEqual(got[0], "S")
        pts2 = pts[1::2]   # only ring-cut frames: still 6 frames to judge on
        app.observations = pts2
        self.assertEqual(App._steadiest_spare(app)[0], "S")


class RunLog(unittest.TestCase):
    """The run's Log line, each wording (the mode's way back, all night or a drift, one frame, the share)."""

    def _lines(self, flags, mode="transits", shares=None):
        pts = []
        for k, fl in enumerate(flags):
            o = _obs(k + 1, fl, (shares or {}).get(k, 0.62) if fl else 1.0)
            o.path = f"/nowhere/f{k + 1:03d}.fits"
            pts.append(o)
        app = types.SimpleNamespace(mode_key=mode, _frame_ranges=App._frame_ranges)
        target = types.SimpleNamespace(name="Qatar-2")
        lines = App._run_star_notes(app, pts, target, [], None, [], [p.path for p in pts], 4.0, False)
        return [x for x in lines if "sky ring runs past" in x]

    def test_drift_in_transits_mode(self):
        cut = core.RING_CUT_FLAG
        line = self._lines([""] * 30 + [cut] * 7)[0]
        self.assertTrue(line.startswith("⚠ Qatar-2's sky ring runs past the frame edge in 7 of 37 frames (frames "
                                        "31–37; as little as 62 % of the ring on the frame): those frames are flagged "
                                        "'sky ring cut'"), line)
        self.assertIn("(the Transit fit page's Refit with flagged frames puts them back)", line)
        self.assertTrue(line.endswith("The field drifts toward the edge: center the target better on the next night."))

    def test_one_frame_all_night_and_variables(self):
        line = self._lines([core.RING_CUT_FLAG], mode="variables", shares={0: 0.998})[0]
        self.assertIn("in 1 of 1 frames (frame 1; under 1 % of the ring off the frame): that frame is flagged", line)
        self.assertIn("unticking Leave flagged points out on the Output page puts it back", line)
        self.assertIn("The target sits too near the edge all night", line)

    def test_none(self):
        self.assertEqual(self._lines([""] * 5), [])


class HelpRows(unittest.TestCase):
    """Fable R2 M1/m1: every message #145 and #146 print gets its own chapter 23 row's 'what to do'."""

    def test_each_message_finds_its_row(self):
        import findings
        hints = findings.load_hints()
        cases = [   # (message, words from its own row's todo)
            ("⚠ Qatar-2's sky ring runs past the frame edge in 1 of 37 frames (frame 31; under 1 % of the ring off "
             "the frame): that frame is flagged 'sky ring cut' and left out like other flagged frames (x). The field "
             "drifts toward the edge: center the target better on the next night.", "frames are flagged (night table"),
            ("⚠ Qatar-2's sky ring runs past the frame edge in 7 of 37 frames (frames 31–37; as little as 62 % of the "
             "ring on the frame): those frames are flagged 'sky ring cut' and left out like other flagged frames (x). "
             "x.", "frames are flagged (night table"),
            ("1 frame in this fit has the target's sky ring cut by the frame edge (frame 3): its sky there is "
             "measured on part of the ring and can be wrong (it is in because Leave flagged points out is "
             "unticked). Compare with a fit without it.", "Tick **Leave flagged points out**"),
            ("7 frames in this fit have the target's sky ring cut by the frame edge (frames 1–7; as little as 62 % "
             "of the ring on the frame): its sky there is measured on part of the ring and can be wrong (they are in "
             "because Leave flagged points out is unticked). Compare with a fit without them.",
             "Tick **Leave flagged points out**"),
            ("1 frame left out of the fit: the target's sky ring (out to the sky-out radius) runs past the frame edge "
             "there (frame 31; under 1 % of the ring off the frame), so its sky would be measured on part of the "
             "ring. Refit with flagged frames puts it back (error bars doubled).", "compare with **Refit"),
            ("n: 19 usable points: 1 frame is flagged 'sky ring cut' (the target's sky ring runs past the frame edge "
             "there). Use a smaller sky-out radius on the Photometry page and run photometry again, or untick Leave "
             "flagged points out on the Output page to fit them as they are.", "Do one of the two"),
            ("⚠ the field drifts toward the frame edge on other frames of the night: it is off the frame edge on "
             "frame 1, so it is not measured there. On the next night, center the target better.",
             "center the target better"),
            ("⚠ near the frame edge on this frame and others: its sky ring (out to 10 px) runs past the frame edge on "
             "frame 4, so that frame is flagged 'sky ring cut' and left out like other flagged frames (this frame "
             "too).", "center the target better"),
            ("⚠ only 9.6 px from the frame edge: the target's sky ring (out to 10 px) runs past the edge, so this "
             "frame and any like it are flagged 'sky ring cut' and left out like other flagged frames. x.",
             "center the target better"),
            ("⚠ only 2 px from the frame edge: the target's aperture is not on the frame, so this frame and any like "
             "it are skipped.", "center the target better"),
            ("Robustness check done: 1 refit ran to a fit limit (see the notes).", "Find out why"),
            ("Robustness: 1 of 5 refits runs to a limit of the least-squares fit (Rp/R* at its upper limit 0.59). "
             "Those choices gave the limit, not a measurement, so the spread leaves them out; find out why they do "
             "before reporting (A left out).", "Find out why"),
            ("Robustness check done: inconclusive, the fit runs to a limit (see the notes).", "Treat the depth"),
            ("This fit includes 7 frames flagged sky ring cut, error bars ×2.", "Compare the two"),
            ("This fit includes 1 frame flagged cloud or sky ring cut, error bars ×2.", "Compare the two"),
        ]
        for msg, want in cases:
            got = findings.match_hint(msg, hints)
            self.assertIn(want.replace("**", ""), got, msg)

    def test_no_short_unanchored_pattern(self):
        # Fable R2 M1: a short pattern that may sit anywhere in a message gives unrelated lines its advice
        import findings
        mine = ("sky ring", "fit limit", "limit of the least-squares", "flagged …", "Photometry done")
        for row in findings.load_hints():
            for pat in row["patterns"]:
                if pat.lstrip().startswith("…") and any(w in " ".join(row["patterns"]) for w in mine):
                    fixed = len(findings._EXAMPLE.sub("…", pat).replace("…", "").strip())
                    self.assertGreaterEqual(fixed, 20, pat)


if __name__ == "__main__":
    unittest.main()
