"""2.4.0, John 26 Dec 2026: what the first nights of the new camera's series showed (HD 219134 and S033, 21-22 and
25-26 Dec): a turned camera called "both pier sides"; "Reliable 1.27221 d" on two nights of a 0.10297 d star; the verdict
row off the page's edge; the fold's title and the verdict in two minds; "press Refit" after Refit; a minimum "found away
from the time the elements predict" with an O-C of -0.6 min."""
import math
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import clearv_app as ca  # noqa: E402
import photometry_core as core  # noqa: E402

P = 0.1029705


def s033_nights(seed=3):
    """Two nights 4 d apart as John's: 4.6 h and 2.3 h, 10-minute bins, 17 mmag semi-amplitude, 2 mmag scatter."""
    rng = np.random.default_rng(seed)
    t = np.concatenate([np.arange(0, 4.6 * 6) / 144.0, 4.05 + np.arange(0, 2.35 * 6) / 144.0]) + 2461396.55
    m = 13.46 - 0.017 * np.cos(2 * np.pi * (t - 2461400.6688) / P) + rng.normal(0, 0.002, t.size)
    return t, m


class PeriodVerdict(unittest.TestCase):
    def test_johns_two_nights(self):
        """The real search on two such nights: whatever long period wins, it is not Reliable."""
        t, m = s033_nights()
        found = []
        for hi in (0.2, 20.0):
            r = core.lomb_scargle(t, m, 0.02, hi)
            p = r["period_days"]
            why = [ca.phase_gap_check(t / p), ca.period_ties_check(r, t)]
            alias = ca.cycle_alias_check(t, p)
            found.append((p, why, alias))
            self.assertTrue(any(why) or alias, (p, why, alias))
        self.assertLess(abs(found[0][0] - P), 0.01)

    def test_a_long_period_from_an_offset_between_the_nights(self):
        """What John's nights did: with an offset between them a long period wins, with FAPs that pass."""
        caught = 0
        for seed in range(8):
            t, m = s033_nights(seed)
            m = m + np.where(t > t[0] + 2, -0.03, 0.0)
            r = core.lomb_scargle(t, m, 0.02, 20.0)
            p = r["period_days"]
            if p > 0.2:
                caught += 1
                self.assertTrue(ca.phase_gap_check(t / p) or ca.period_ties_check(r, t), (seed, p))
        self.assertGreater(caught, 3)

    def test_a_rival_too_long_to_test_is_none(self):
        f = np.linspace(0.05, 50, 60001)
        w = 0.97 * np.exp(-0.5 * ((f - 1 / 3.79) / 0.02) ** 2) + 0.95 * np.exp(-0.5 * ((f - 1 / 7.38) / 0.01) ** 2)
        per = {"freqs": f, "power_spectrum": w, "period_days": 3.79, "power": 0.97}
        self.assertEqual(ca.period_ties_check(per, [0.0, 1.0, 2.0, 9.0, 10.0]), "")
        self.assertTrue(ca.period_ties_check(per, [0.0, 1.0, 2.0, 19.0, 20.0]))

    def test_the_cycle_must_have_been_seen(self):
        self.assertEqual(ca.phase_gap_check(np.linspace(0, 0.95, 20)), "")
        self.assertIn("cover only 24 %", ca.phase_gap_check([0.80, 0.9, 0.97, 0.02, 0.04]))
        self.assertEqual(ca.phase_gap_check([0.8, 0.0, 0.1, 0.35]), "", "a gap of 0.45 is not half")
        self.assertEqual(ca.phase_gap_check([]), "")

    def test_ties_only_on_a_few_stretches_and_only_other_periods(self):
        f = np.linspace(0.05, 50, 60001)
        def peak(f0, a, w=0.05):
            return a * np.exp(-0.5 * ((f - f0) / w) ** 2)
        per = {"freqs": f, "power_spectrum": peak(1 / 1.27221, 0.54) + peak(1 / 0.10265, 0.53),
               "period_days": 1.27221, "power": 0.54}
        two = [0.0, 0.1, 4.0, 4.1]
        got = ca.period_ties_check(per, two)
        self.assertTrue(got.startswith("0.102"), got)
        self.assertIn("(power 0.53 against 0.54)", got)
        self.assertEqual(ca.period_ties_check(per, [0.0, 1.0, 2.0, 3.0]), "", "nights in a row are one stretch")
        self.assertEqual(ca.period_ties_check(per, [0, 5, 10, 15, 20]), "", "five stretches")
        near = dict(per, power_spectrum=peak(1 / 0.1027, 0.54) + peak(1 / 0.1052, 0.53), period_days=0.1027)
        self.assertEqual(ca.period_ties_check(near, two), "", "within 10 %: the open cycle count says that")
        weak = dict(per, power_spectrum=peak(1 / 1.27221, 0.54) + peak(1 / 0.10265, 0.45))
        self.assertEqual(ca.period_ties_check(weak, two), "")

    def test_verdict_takes_them(self):
        base = {"fap": 1.5e-4, "night_fap": 1e-6}
        self.assertEqual(ca.period_verdict(1.27, base)[0], "reliable")
        for k in ("phase_gap", "ties"):
            state, why = ca.period_verdict(1.27, dict(base, **{k: "because"}))
            self.assertEqual((state, why), ("doubtful", ["because"]))

    def test_row_wraps(self):
        row = "Period  ⚠ Doubtful: 0.10265 d — " + "a reason of some length; " * 12
        lines = ca.wrap_period_row(row)
        self.assertGreater(len(lines), 1)
        self.assertTrue(all(len(x) <= ca.PERIOD_WRAP for x in lines))
        self.assertTrue(all(x.startswith("        ") for x in lines[1:]))
        self.assertEqual(" ".join(" ".join(lines).split()), " ".join(row.split()))
        self.assertEqual(ca.wrap_period_row("Period  Reliable"), ["Period  Reliable"])


class CameraAngles(unittest.TestCase):
    def test_groups(self):
        self.assertEqual(core.camera_angles(["91°", "91° flipped", "44°"]), {"91°": "91°", "91° flipped": "91°", "44°": "44°"})
        self.assertEqual(core.camera_angles(["30°", "210°"]), {"30°": "30°", "210°": "30°"})
        self.assertEqual(core.camera_angles(["358°", "2°"]), {"358°": "2°", "2°": "2°"})
        self.assertEqual(core.camera_angles(["East", "West"]), {"East": "", "West": ""})
        self.assertEqual(core.camera_angles(["210°"]), {"210°": "210°"})

    def cautions(self, sides, by_night, ticked=False, varies=""):
        counts = {s: 200 - 10 * k for k, s in enumerate(sides)}
        nights = {s: sum(s in (i.get("before"), i.get("after")) for i in by_night.values()) for s in sides}
        offs = {"ref": sides[0], "offsets": {s: -0.01 * k for k, s in enumerate(sides)}, "how": {s: "how" for s in sides},
                "counts": counts, "nights": nights}
        me = SimpleNamespace(pier_segments=SimpleNamespace(get=lambda: ticked), norm_segments=SimpleNamespace(get=lambda: False),
                             _varies_within_night=lambda _o: varies)
        plain = []
        return ca.App._pier_cautions(me, offs, by_night, list(by_night), plain), plain

    def test_hd219134(self):
        out, plain = self.cautions(["91°", "44°"], {"n1": {"source": "ROTATOR", "before": "91°"},
                                                    "n2": {"source": "ROTATOR", "before": "44°"}})
        self.assertEqual(out, [])
        self.assertEqual(plain, ["The camera was turned between nights (91° on 1 night, 44° on 1 night): each angle needs "
                                 "its own flats."])

    def test_s033(self):
        out, plain = self.cautions(["91° flipped", "91°", "44°"],
                                   {"n1": {"source": "ROTATOR", "before": "91°", "after": "91° flipped"},
                                    "n2": {"source": "ROTATOR", "before": "44°"}})
        self.assertEqual(out, [], "one night on both sides is that night's own flip step")
        self.assertEqual(len(plain), 1)

    def test_real_pier_sides_keep_their_caution(self):
        n = {f"n{i}": {"source": "ROTATOR", "before": "30°" if i % 2 else "210°"} for i in range(4)}
        out, plain = self.cautions(["30°", "210°"], n)
        self.assertEqual(plain, [])
        self.assertTrue(out[0].startswith("Nights on both pier sides (30°: 2 night(s), 210°: 2 night(s)): 210° reads -0.010"), out)
        # and beside a turned camera, about its own angle only, against its own reference
        n["x"] = {"source": "ROTATOR", "before": "80°"}
        n["u"] = {"source": ""}
        out, plain = self.cautions(["80°", "30°", "210°"], n)
        self.assertEqual(len(plain), 1)
        self.assertNotIn("80°", out[0])
        self.assertIn("210° reads -0.010 against 30°", out[0])
        self.assertNotIn("Tick", out[0], "the box would level the turned camera's nights too")
        self.assertTrue(any("Pier side unknown on 1 night(s)" in x for x in out), out)

    def test_an_unknown_angle_or_one_nights_flip_is_no_turned_camera(self):
        r = "ROTATOR"
        for sides, nights in ((["91°", "East"], {"a": {"source": r, "before": "91°"}, "b": {"source": "PIERSIDE", "before": "East"}}),
                              (["30°", "222°"], {"a": {"source": r, "before": "30°", "after": "222°"}}),
                              (["30°", "222°"], {k: {"source": r, "before": "30°", "after": "222°"} for k in "ab"})):
            out, plain = self.cautions(sides, nights)
            self.assertFalse(any("turned" in x for x in out + plain), (sides, out, plain))

    def test_ticked_box_says_what_it_does_to_a_turned_camera(self):
        out, plain = self.cautions(["91°", "44°"], {"n1": {"source": "ROTATOR", "before": "91°"},
                                                    "n2": {"source": "ROTATOR", "before": "44°"}}, ticked=True)
        self.assertEqual(plain, [])
        self.assertIn("takes out a real change between them", out[0])


class MinimumHalfACycleLater(unittest.TestCase):
    def job(self, kind="min", var_type="", epoch=2461400.6688, period=P):
        rng = np.random.default_rng(1)
        t = 2461400.590 + np.arange(139) * 61.5 / 86400
        m = 13.46 - 0.017 * np.cos(2 * np.pi * (t - 2461400.6688) / P) + rng.normal(0, 0.003, t.size)
        guesses = core.predicted_extrema(float(t.min()), float(t.max()), period, epoch, margin=0.1 * period) or [None]
        return dict(kind=kind, period=period, epoch=epoch, hw=25 * MIN, t=t, vals=m, guesses=guesses,
                    noise=(P, "typed", "", None), source_words="typed", coords=(None, None, None, None), use_bjd=False,
                    var_type=var_type, values_words="")

    def test_johns_minimum(self):
        results, problems = ca_window()._measure_work(self.job())
        self.assertEqual(len(results), 1, problems)
        r = results[0]
        self.assertLess(abs(r["oc"]["oc_min"]), 6)
        self.assertFalse([w for w in r.get("warnings", []) if "found away" in w], r.get("warnings"))

    def test_elements_that_are_off_still_say_so(self):
        """The case the note was made for (2.3.5): a maximum, with elements a third of a cycle off."""
        for var_type in ("", "DSCT"):
            job = self.job(kind="max", epoch=2461400.6688 + 0.33 * P, var_type=var_type)
            results, _p = ca_window()._measure_work(job)
            self.assertTrue(any("found away" in w for r in results for w in r.get("warnings", [])), _p)

    def test_a_pulsators_minimum_has_no_predicted_time(self):
        results, _p = ca_window()._measure_work(self.job(var_type="DSCT"))
        self.assertEqual(len(results), 1, _p)
        self.assertGreater(results[0]["oc"]["oc_d"], 0.3 * P, "its O-C is the phase after the maximum")
        self.assertFalse(results[0].get("warnings"), results[0].get("warnings"))


MIN = 1 / 1440


class RefitStatus(unittest.TestCase):
    def after(self, status, error=""):
        got = [status]
        app = SimpleNamespace(observations=[SimpleNamespace(jd=1.0)], _refresh_period=lambda: None, draw_output=lambda: None,
                              _period_error=error, status=SimpleNamespace(get=lambda: got[0], set=lambda s: got.__setitem__(0, s)))
        ca.App.refit_period(app)
        return got[0]

    def test_words(self):
        self.assertEqual(self.after("Period search 0.02–0.2 d: press Refit (settings changed) to search it."), "Period search done.")
        self.assertEqual(self.after("Period search: the min period must be above 0", "the min period must be above 0"),
                         "Period search: the min period must be above 0")
        self.assertEqual(self.after("Saved."), "Saved.")


class PeriodForTheError(unittest.TestCase):
    """A period the verdict doubts must not go before VSX's in the time of maximum (1.27 d: an error of hours)."""
    def test_doubt(self):
        def ask(**checks):
            app = SimpleNamespace(period={"period_days": 1.27221, "fap": 1e-6}, _usable=lambda: [], _period_checks=checks)
            return ca.ExtremumWindow._series_period(SimpleNamespace(app=app, PERIOD_IN_DOUBT=ca.ExtremumWindow.PERIOD_IN_DOUBT))
        self.assertEqual(ask(), (1.27221, ""))
        self.assertEqual(ask(cycle_alias="open")[0], 1.27221)
        for key, words in ca.ExtremumWindow.PERIOD_IN_DOUBT:
            p, why = ask(**{key: "x"})
            self.assertIsNone(p)
            self.assertIn(words, why)


    def test_a_doubtful_period_goes_after_a_known_one(self):
        def ask(state, vsx=None, typed=None, series=0.10039):
            app = SimpleNamespace(catalog_period=vsx, _period_verdict=(state, []))
            w = SimpleNamespace(app=app, _series_period=lambda: (series, ""), _csv_rows=lambda: [], _typed_period=lambda: typed)
            return ca.ExtremumWindow._noise_period(w)[:2], w._noise_half
        self.assertEqual(ask("reliable", 0.10297), ((0.10039, "series"), None))
        self.assertEqual(ask("doubtful", 0.10297), ((0.10297, "VSX"), None))
        self.assertEqual(ask("doubtful"), ((0.10039, "series"), None))
        self.assertEqual(ask("doubtful", typed=0.2999), ((0.10039, "series"), None), "a typed one stays last")
        self.assertEqual(ask("doubtful", 0.20078), ((0.20078, "VSX"), 0.10039), "twice the series period is still said")


def ca_window():
    return next(c for c in vars(ca).values() if isinstance(c, type) and "_measure_work" in vars(c))


if __name__ == "__main__":
    unittest.main()
