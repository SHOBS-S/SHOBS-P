"""2.4.0 (#145, Joanna Puszkarska's Qatar-2 b test package, 15 Dec 2026): the robustness check's least-squares refits
that run to a limit of the fit (Rp/R* 0.59 on a partial night) no longer read as perfectly robust ("depth
34.81-34.81 %, +/- 0.000 %"). Each refit records the limits it ran to; those fits stay out of the depth range, the
spread and "moves it most", and are named; the night as fitted on a limit, or most refits on one, makes the check
inconclusive (as #123) with a caution, under any verdict."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

import transit_core as tc  # noqa: E402

PLANET = tc.complete_planet({"period": 2.0, "t0": 2461000.70, "k": 0.1, "a_rs": 8.0, "b": 0.3, "teff": 5600})


def _partial(drop, seed=3, n=150):
    """A partial night: flat, then an ingress-like fall of `drop` that never comes back (no egress)."""
    rng = np.random.default_rng(seed)
    t = 2461000.62 + np.arange(n) * 0.0006
    f = 1 - drop * np.clip((t - 2461000.66) / 0.04, 0, 1) + rng.normal(0, 0.003, n)
    return t, f, np.full(n, 0.003), 1.2 + 40 * (t - t.mean()) ** 2


def _comps(n, m=3):
    return np.column_stack([np.full(n, 10.0) + np.random.default_rng(j).normal(0, 1e-3, n) for j in range(m)])


def _check(drop, **kw):
    t, f, e, am = _partial(drop)
    r = tc.lsq_fit(t, f, e, am, PLANET)
    summary = {"depth": (r["depth"][0], 0.01), "tc": (r["p"]["tc"], 0.001)}
    return r, tc.robustness_check(t, f, e, am, PLANET, summary, (True, False, False), comp_mags=_comps(t.size),
                                  comp_names=["A", "B", "C"], **kw)


class _Prob:
    def __init__(self, free):
        self.free = list(free)
        self.t = np.array([0.0, 0.1])

    bounds = tc.TransitProblem.bounds


class BoundHits(unittest.TestCase):
    def test_each_limit(self):
        prob = _Prob(("tc", "k", "a_rs", "b"))
        hits = tc.lsq_bound_hits(prob, {"tc": 0.05, "k": 0.59, "a_rs": 8.0, "b": 0.3})
        self.assertEqual([(h["name"], h["side"], h["limits"]) for h in hits], [("k", "hi", True)])
        self.assertEqual(tc.lsq_bound_hits(prob, {"tc": 0.05, "k": 0.1, "a_rs": 8.0, "b": 0.3}), [])
        # a/R* at either end, Tc at either end of its window
        hits = tc.lsq_bound_hits(prob, {"tc": 0.3, "k": 0.1, "a_rs": 1.3, "b": 0.3})
        self.assertEqual({(h["name"], h["side"]) for h in hits}, {("tc", "hi"), ("a_rs", "lo")})
        # just inside the tolerance is not a limit
        self.assertEqual(tc.lsq_bound_hits(prob, {"tc": 0.05, "k": 0.57, "a_rs": 8.0, "b": 0.3}), [])

    def test_b_zero_is_not_a_limit_but_grazing_is(self):
        prob = _Prob(("k", "b"))
        self.assertEqual(tc.lsq_bound_hits(prob, {"k": 0.1, "b": 0.0}), [])
        hits = tc.lsq_bound_hits(prob, {"k": 0.1, "b": 1.0999})
        self.assertEqual([(h["name"], h["side"]) for h in hits], [("b", "hi")])

    def test_no_transit_left_is_named_not_limiting(self):
        hits = tc.lsq_bound_hits(_Prob(("k",)), {"k": 0.006})
        self.assertEqual([(h["name"], h["side"], h["limits"]) for h in hits], [("k", "lo", False)])
        self.assertIn("no transit left", tc.bound_words(hits))

    def test_fixed_params_are_not_checked(self):
        self.assertEqual(tc.lsq_bound_hits(_Prob(("tc", "k")), {"tc": 0.05, "k": 0.1, "b": 1.5, "a_rs": 1.3}), [])

    def test_lsq_fit_records_them(self):
        r = tc.lsq_fit(*_partial(0.5), PLANET)
        self.assertAlmostEqual(r["p"]["k"], 0.59, places=3)
        self.assertEqual([(h["name"], h["side"]) for h in r["at_bound"]], [("k", "hi")])


class PeggedNight(unittest.TestCase):
    """The Qatar-2 b case: the whole check sits on Rp/R* 0.59."""

    @classmethod
    def setUpClass(cls):
        cls.r, cls.rob = _check(0.5)

    def test_inconclusive_with_a_caution(self):
        rob = self.rob
        self.assertTrue(rob["ref"]["pegged"])
        self.assertTrue(rob["bound_limited"])
        self.assertTrue(rob["inconclusive"])
        self.assertFalse(rob["no_transit"])
        warns = [x for lv, x in rob["flags"] if lv == "warn"]
        self.assertEqual(len(warns), 1)
        self.assertIn("Robustness: inconclusive", warns[0])
        self.assertIn("Rp/R* at its upper limit 0.59", warns[0])

    def test_never_a_zero_spread(self):
        rob = self.rob
        self.assertFalse(np.isfinite(rob["spread"]["depth"]))
        self.assertFalse(np.isfinite(rob["spread"]["tc"]))
        self.assertIsNone(rob["most"]["depth"])
        for ascii_only in (False, True):
            txt = tc.robustness_text(rob, ascii_only=ascii_only)
            self.assertNotIn("34.81-34.81", txt)
            self.assertNotIn("0.000 %", txt)
            self.assertIn("Inconclusive: the night as fitted runs to a limit", txt)
            self.assertIn("spread not given", txt)
            self.assertIn("On a fit limit", txt)
            self.assertNotIn("Moves the depth most", txt)
        self.assertTrue(all(ord(c) < 128 for c in tc.robustness_text(rob, ascii_only=True)))

    def test_same_limit_named_once(self):
        txt = tc.robustness_text(self.rob)
        n = len(self.rob["rows"])
        self.assertIn(f"Rp/R* at its upper limit 0.59: the night as fitted and all {n} refits", txt)
        self.assertEqual(txt.count("upper limit 0.59"), 2)   # once in the lead, once in the list

    def test_detected_verdict_too(self):
        # the check does not depend on the verdict: transit_measured (any verdict but "none") still gets it
        self.assertTrue(self.rob["bound_limited"])

    def test_no_transit_lead_wins(self):
        _r, rob = _check(0.5, transit_measured=False)
        self.assertTrue(rob["inconclusive"] and rob["no_transit"] and rob["bound_limited"])
        self.assertIn("Inconclusive: no transit was measured", rob["note"])
        self.assertFalse([x for lv, x in rob["flags"] if lv == "warn"])


class InsideTheLimits(unittest.TestCase):
    def test_a_measured_partial_night_is_unchanged(self):
        r, rob = _check(0.36)
        self.assertLess(r["p"]["k"], 0.585)
        self.assertEqual(r["at_bound"], [])
        self.assertFalse(rob["bound_limited"])
        self.assertFalse(rob["inconclusive"])
        self.assertTrue(np.isfinite(rob["spread"]["depth"]) and rob["spread"]["depth"] > 0)
        self.assertNotIn("On a fit limit", rob["note"])
        self.assertIn("Moves the depth most", rob["note"])


class SomeRefitsOnALimit(unittest.TestCase):
    """A minority of refits on a limit: left out of the range/spread/most and named, the check still counts."""

    def _fake(self, pegged_labels):
        calls = {"i": 0}
        order = ["ref", "first 10 %", "last 10 %", "A", "B", "C"]

        def fake(tt, ff, ee, aa, planet, **kw):
            i = calls["i"]
            calls["i"] += 1
            who = order[i]
            on = who in pegged_labels
            depth = 0.3481 if on else 0.020 + 0.0005 * i
            return {"depth": (depth, 0.001), "p": {"tc": 2461000.70 + 0.0002 * i}, "rms": 0.002, "t": tt,
                    "t_flip": None,
                    "at_bound": [{"name": "k", "side": "hi", "edge": 0.59, "limits": True}] if on else []}
        return fake

    def _run(self, pegged_labels):
        t, f, e, am = _partial(0.02)
        rows = [{"key": k, "dbic": 0.0 if k == "airmass" else 100.0} for k, _l, _f in tc.DETREND_CHOICES]
        with mock.patch.object(tc, "lsq_fit", side_effect=self._fake(pegged_labels)):
            return tc.robustness_check(t, f, e, am, PLANET, {"depth": (0.02, 0.01), "tc": (2461000.70, 0.01)},
                                       (True, False, False), detrend_rows=rows, comp_mags=_comps(t.size),
                                       comp_names=["A", "B", "C"])

    def test_minority_left_out_and_named(self):
        rob = self._run({"A", "B"})
        self.assertEqual(len(rob["rows"]), 5)
        self.assertFalse(rob["bound_limited"])
        self.assertFalse(rob["inconclusive"])
        dep_free = [0.020, 0.0205, 0.021, 0.0225]   # ref, trims, C
        self.assertAlmostEqual(rob["spread"]["depth"], 0.5 * (max(dep_free) - min(dep_free)))
        self.assertNotIn(rob["most"]["depth"]["label"], ("A left out", "B left out"))
        self.assertNotIn(rob["most"]["tc"]["label"], ("A left out", "B left out"))
        txt = tc.robustness_text(rob)
        self.assertNotIn("34.81", txt)
        self.assertIn("On a fit limit (left out of the range and spread): Rp/R* at its upper limit 0.59: "
                      "A left out, B left out", txt)

    def test_majority_is_inconclusive(self):
        rob = self._run({"first 10 %", "A", "B"})
        self.assertTrue(rob["bound_limited"] and rob["inconclusive"])
        self.assertIn("3 of 5 refits run to a limit", rob["note"])
        self.assertTrue([x for lv, x in rob["flags"] if lv == "warn" and "inconclusive" in x])

    def test_reference_alone_on_a_limit_is_inconclusive(self):
        rob = self._run({"ref"})
        self.assertTrue(rob["bound_limited"])
        self.assertIsNone(rob["most"]["depth"])
        self.assertIn("the night as fitted runs to a limit", rob["note"])


class OlderResults(unittest.TestCase):
    def test_a_result_without_the_new_keys_reads_as_before(self):
        rob = {"rows": [{"group": "trim", "label": "first 10 % of the points trimmed", "depth": 0.02, "tc": 1.0,
                         "rms": 0.002, "n": 90}],
               "ref": {"group": "ref", "label": "as fitted", "depth": 0.021, "tc": 1.0, "rms": 0.002, "n": 100},
               "spread": {"depth": 0.0005, "tc": 0.0, "rms_lo": 0.002, "rms_hi": 0.002},
               "formal": {"depth": 0.001, "tc": 0.001}, "most": {}, "groups": ["trim"], "inconclusive": True}
        txt = tc.robustness_text(rob)
        self.assertIn("Inconclusive: no transit was measured", txt)
        self.assertIn("depth 2.00-2.10 %", txt)
        self.assertNotIn("On a fit limit", txt)


if __name__ == "__main__":
    unittest.main()
