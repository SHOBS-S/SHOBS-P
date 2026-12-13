"""2.4.0 pre-release fixes (13 Dec 2026): #139 (a frame's FWHM and elongation measured to the star, not inside the
aperture), #140 (the light-curve CSV names the comp columns and the comps that made each point), #138 and the
listed nits."""
import csv
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

import photometry_core as core  # noqa: E402


def _field(n=120, sky=500.0, noise=8.0, seed=3, stars=None, elong=1.0):
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:n, 0:n]
    img = np.full((n, n), sky) + rng.normal(0, noise, (n, n))
    for (x, y, amp, sig) in stars or []:
        img += amp * np.exp(-((xx - x) ** 2 / (2 * (sig * elong) ** 2) + (yy - y) ** 2 / (2 * sig ** 2)))
    return img


# ---- #139 ---------------------------------------------------------------------------------------------------------
class ShapeFreeOfTheAperture(unittest.TestCase):
    def test_fwhm_same_at_every_radius(self):
        for sig in (0.8, 1.3, 2.5):
            img = _field(stars=[(60, 60, 4000, sig)])
            got = [core.shape_metrics(img, 60, 60, r, 500.0)[0] for r in (2.5, 3.5, 5.0, 8.0, 13.0)]
            self.assertLess(max(got) - min(got), 1e-9)
            self.assertAlmostEqual(got[0], 2.3548 * sig, delta=0.1 * 2.3548 * sig)

    def test_elongation_same_at_every_radius_and_seen(self):
        img = _field(stars=[(60, 60, 4000, 1.4)], elong=1.5)
        got = [core.shape_metrics(img, 60, 60, r, 500.0)[1] for r in (2.5, 5.0, 8.0)]
        self.assertLess(max(got) - min(got), 1e-9)
        self.assertGreater(got[0], 1.35)

    def test_faint_star_does_not_run_away(self):
        img = _field(stars=[(60, 60, 200, 1.3)])
        f, e, _p = core.shape_metrics(img, 60, 60, 5.0, 500.0)
        self.assertAlmostEqual(f, 3.06, delta=0.6)
        self.assertLess(e, 1.3)

    def test_donut_gets_its_size(self):
        n = 120
        yy, xx = np.mgrid[0:n, 0:n]
        r = np.hypot(xx - 60, yy - 60)
        img = 500 + 2000 * np.exp(-(r - 9) ** 2 / (2 * 1.5 ** 2)) + np.random.default_rng(2).normal(0, 8, (n, n))
        f, _e, _p = core.shape_metrics(img, 60, 60, 6.0, 500.0)
        self.assertGreater(f, 14.0)   # a ring of radius 9 px, not the Gaussian fit's floor
        self.assertEqual(f, core.shape_metrics(img, 60, 60, 16.0, 500.0)[0])

    def test_peak_still_inside_the_aperture(self):
        img = _field(stars=[(60, 60, 4000, 1.3), (66, 60, 30000, 1.3)])
        self.assertLess(core.shape_metrics(img, 60, 60, 3.0, 500.0)[2], 10000)
        self.assertGreater(core.shape_metrics(img, 60, 60, 8.0, 500.0)[2], 20000)


# ---- #140 ---------------------------------------------------------------------------------------------------------
def _obs(k, night="JD2461000", names=("A", "B", "C", "D"), use=("A", "B", "D")):
    o = core.Obs(jd=2461000.6 + k * 0.001, mag=11.0, merr=0.004, cmag=-4.9, kmag=-5.7, airmass=1.3,
                 path=f"/data/{night}/f{k:03d}.fits", exptime=60.0, flux_var=1.0, flux_comp=1.0, night=night,
                 filt="CV")
    o.comp_names, o.comps_in_use = list(names), list(use)
    o.pos = {"t": [10, 10], "c": [[20 + j, 20] for j in range(len(names))], "k": [30, 30]}
    return o


class CsvNamesTheComps(unittest.TestCase):
    def _write(self, obs, layout=None):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x_lightcurve.csv")
            with mock.patch.object(core, "frame_labels", lambda paths: {}), \
                    mock.patch.object(core, "frame_label", lambda path, labels: ""):
                core.write_curve_csv(p, obs, comp_names=layout)
            with open(p, encoding="utf-8") as fh:
                lines = fh.read().splitlines()
        return [ln for ln in lines if ln.startswith("#")], list(csv.DictReader([ln for ln in lines
                                                                                 if not ln.startswith("#")]))

    def test_four_comps_one_left_out(self):
        comments, rows = self._write([_obs(k) for k in range(3)])
        self.assertIn("# comp columns (comp1_x, comp1_y, ...): comp1 = A, comp2 = B, comp3 = C, comp4 = D.", comments)
        self.assertEqual({r["comps_in_use"] for r in rows}, {"A + B + D"})
        self.assertEqual(list(rows[0].keys())[-1], "comps_in_use")
        self.assertIn("comp4_x", rows[0])   # the older columns are all still there

    def test_older_points_take_the_series_layout_and_say_not_recorded(self):
        old = _obs(0, night="JD2460990")
        old.comp_names, old.comps_in_use = [], []
        comments, rows = self._write([old, _obs(1)], layout=["A", "B", "C", "D"])
        self.assertTrue(any(c.startswith("# comp columns (comp1_x") for c in comments))
        self.assertEqual([r["comps_in_use"] for r in rows], ["", "A + B + D"])

    def test_nights_with_other_orders_each_named(self):
        a = _obs(0, night="JD2460990", names=("B", "A"), use=("B", "A"))
        comments, _rows = self._write([a, _obs(1)])
        self.assertTrue(any("night JD2460990: comp1 = B, comp2 = A." in c for c in comments))
        self.assertTrue(any("night JD2461000: comp1 = A" in c for c in comments))

    def test_saved_and_read_back(self):
        o = _obs(0)
        back = core.obs_from_dict(core.obs_to_dict(o))
        self.assertEqual((back.comp_names, back.comps_in_use), (["A", "B", "C", "D"], ["A", "B", "D"]))
        o2 = core.obs_from_dict({k: v for k, v in core.obs_to_dict(o).items() if k not in ("comp_names", "comps_in_use")})
        self.assertEqual((o2.comp_names, o2.comps_in_use), ([], []))

    def test_comps_in_use_follows_the_choice(self):
        pts = []
        for k in range(8):
            o = _obs(k)
            o.target_inst = -5.0
            o.comp_insts = [-6.0, -6.1, -6.2, -6.3]
            o.comp_vars = [1e-6] * 4
            pts.append(o)
        cat = {"A": 10.0, "B": 10.1, "C": 10.2, "D": 10.3}
        core.recompute_with_comps(pts, ["A", "C"], ["A", "B", "C", "D"], cat)
        self.assertEqual({tuple(o.comps_in_use) for o in pts}, {("A", "C")})

    def test_remap_to_series_layout_renames_the_columns(self):
        pts = [_obs(0, names=("B", "A"), use=("B", "A"))]
        pts[0].comp_insts = [-6.1, -6.0]
        core.remap_night_comps(pts, ["B", "A"], ["A", "B", "C"])
        self.assertEqual(pts[0].comp_names, ["A", "B", "C"])
        self.assertEqual(pts[0].pos["c"][:2], [[21, 20], [20, 20]])


if __name__ == "__main__":
    unittest.main()
