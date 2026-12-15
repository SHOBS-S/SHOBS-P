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
        src = open(tu.__file__, encoding="utf-8").read()
        i = src.index("clouded = [o for o in app.observations")
        self.assertIn("core.RING_CUT_FLAG", src[i:i + 400])

    def test_notes_when_left_out_and_when_put_back(self):
        rc = {"n": 7, "frames": [f"#{k}" for k in range(31, 38)], "min_on": 0.62}
        flags = tc.flagged_frame_flags({"excluded": {"t": np.zeros(7), "label": "sky ring cut", "ring_cut": rc}})
        notes = [x for lv, x in flags if "sky ring" in x]
        self.assertEqual(len(notes), 1)
        self.assertIn("7 frames left out of the fit", notes[0])
        self.assertIn("#31, #32", notes[0])
        self.assertIn("62 % of the ring", notes[0])
        self.assertIn("Refit with flagged frames", notes[0])
        self.assertTrue(all(ord(c) < 128 for c in tc.ring_cut_note(rc, ascii_only=True)))
        back = tc.flagged_frame_flags({"with_flagged": {"n": 7, "label": "sky ring cut", "factor": 2.0},
                                 "excluded": None})
        self.assertTrue([x for lv, x in back if lv == "warn" and "sky ring cut by the frame edge" in x])
        cloud = tc.flagged_frame_flags({"with_flagged": {"n": 3, "label": "cloud", "factor": 2.0}})
        self.assertFalse([x for lv, x in cloud if "sky ring" in x])
        src = open(tc.__file__, encoding="utf-8").read()
        i = src.index("def transit_flags(")
        self.assertIn("return flags + flagged_frame_flags(r)", src[i:src.index("def flagged_frame_flags(")])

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


def _pick_app(drift_regs=None):
    """A stand-in for App with what _edge_note needs for the target."""
    app = types.SimpleNamespace(preview=np.zeros((200, 650)), sky_out=_Var("10"), radius=_Var("4"))
    app._num = lambda var, default=None: float(var.get())
    app._series_drift = lambda start=False: ({"regs": drift_regs, "how": "series"} if drift_regs else None)
    app._target_edge_note = lambda xy, dist, so: App._target_edge_note(app, xy, dist, so)
    app._drift_clearance = lambda xy, drift=None: App._drift_clearance(app, xy, drift)
    return app


class PickTimeWarning(unittest.TestCase):
    def test_this_frame(self):
        app = _pick_app()
        self.assertEqual(App._edge_note(app, "target", (300.0, 100.0)), "")
        note = App._edge_note(app, "target", (645.0, 100.0))
        self.assertTrue(note.startswith("⚠ only 4 px from the frame edge"), note)
        self.assertIn("flagged 'sky ring cut'", note)

    def test_over_the_night(self):
        # Joanna's night: the target drifts from x 612 to 646 on a 650 px wide frame (sky ring out to 10 px)
        regs = [(f"#{k}", k) for k in range(1, 38)]
        app = _pick_app(drift_regs=regs)

        def clearance(pts, shape, regs_):
            x = np.array([612.0 + (34.0 * (r - 1) / 36.0) for r in regs_])
            d = (shape[1] - 1) - x
            k = int(np.argmin(d))
            return np.array([float(d[k])]), np.array([k])
        orig = core.edge_clearance
        core.edge_clearance = clearance
        try:
            note = App._edge_note(app, "target", (612.0, 100.0))
        finally:
            core.edge_clearance = orig
        self.assertTrue(note.startswith("⚠ the field drifts toward the frame edge later in the night"), note)
        self.assertIn("flagged 'sky ring cut' and left out", note)
        self.assertIn("Refit with flagged frames", note)
        self.assertNotIn("pick a star further in", note)


class RunLog(unittest.TestCase):
    def test_named_after_the_run(self):
        src = open(sys.modules["clearv_app"].__file__, encoding="utf-8").read()
        i = src.index("    def _run_star_notes(")
        body = src[i:i + 4000]
        self.assertIn("core.RING_CUT_FLAG", body)
        self.assertIn("sky ring runs past the frame edge in", body)


if __name__ == "__main__":
    unittest.main()
