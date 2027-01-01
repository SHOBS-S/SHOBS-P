"""2.4.0, John's nits of 31 Dec 2026 (TOI-2364 b and LCO Texas sq41): the Transit fit page's result line wraps in the
page's width; the robustness window's last line says no number its cautions give already; a comp that is a close double
keeps its own name and magnitude in the series' star record (TYC 4006-454-1, V 7.11, and -2, V 9.12)."""
import os
import sys
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
os.environ["SHOBS_P_NO_UPDATE_CHECK"] = "1"

import clearv_app as ca  # noqa: E402
import star_record as sr  # noqa: E402
import test_240_dec31 as D  # noqa: E402
import transit_core as tc  # noqa: E402
import transit_ui as tu  # noqa: E402

RA, DEC = 347.53960786, 57.44820566


def tyc(name, v, dra=0.0, ddec=0.0, cat="Tycho-2", **kw):
    """A chart star as merge_catalogs makes it (offsets in arcsec)."""
    ra, dec = RA + dra / 3600 / 0.538, DEC + ddec / 3600
    return dict({"auid": name, "aka": [], "label": f"{v:.1f}", "ra": ra, "dec": dec, "mag": v, "mags": {"V": v},
                 "band": "V", "sources": {cat: {"auid": name}}, "cat_mags": {cat: {"V": v}}, "seq": None}, **kw)


class Double(unittest.TestCase):
    """The two halves are under 1 arcsec apart; the record's position lies nearer the companion."""

    def setUp(self):
        self.a = tyc("TYC 4006-454-1", 7.10865, 0.5)
        self.b = tyc("TYC 4006-454-2", 9.11998, 0.1)
        self.app = types.SimpleNamespace(chart_placed=[(1, 1, self.b), (2, 2, self.a)])
        for n in ("_chart_star_for_record", "_chart_stars_within", "_record_drop_companion", "_record_learn"):
            setattr(self.app, n, types.MethodType(getattr(ca.App, n), self.app))

    def rec(self, key="TYC 4006-454-1", names=(), v=None, used=7.109):
        return sr.new_record(key, RA, DEC, "comp", names, v, used, "Tycho-2" if used else "")

    def test_its_own_star_by_name(self):
        for order in (1, -1):
            self.app.chart_placed = self.app.chart_placed[::order]
            self.assertIs(self.app._chart_star_for_record(self.rec()), self.a)
            self.assertIs(self.app._chart_star_for_record(self.rec("TYC 4006-454-2", used=9.12)), self.b)

    def test_by_magnitude_without_its_name(self):
        self.assertIs(self.app._chart_star_for_record(self.rec("23:10:09.5 +57:26:53")), self.a)

    def test_nearest_when_nothing_else_tells(self):
        self.assertIs(self.app._chart_star_for_record(self.rec("my star", used=None)), self.b)

    def test_a_record_with_the_companion_in_it_is_put_right(self):   # as HD_219134_dawn.cvseries had it
        rec = self.rec(names=["TYC 4006-454-2", "my comp"], v={"Tycho-2": 9.11998})
        star = self.app._chart_star_for_record(rec)
        self.app._record_drop_companion(rec, star, ["TYC 4006-454-1"])
        self.app._record_learn(rec, star)
        self.assertEqual(rec["names"], ["TYC 4006-454-1", "my comp"])
        self.assertEqual(rec["v"], {"Tycho-2": 7.10865})
        self.assertEqual(rec["v_used"], 7.109)

    def test_a_name_the_series_uses_stays(self):
        rec = self.rec(names=["TYC 4006-454-2"])
        self.app._record_drop_companion(rec, self.a, ["TYC 4006-454-1", "TYC 4006-454-2"])
        self.assertIn("TYC 4006-454-2", rec["names"])

    def test_another_catalogs_name_there_stays(self):   # it may be the same star, unmerged
        g = tyc("Gaia DR3 123", 9.5, 0.2, cat="Gaia DR3")
        self.app.chart_placed = [(1, 1, self.a), (1, 1, g)]
        rec = self.rec(names=["Gaia DR3 123"])
        self.app._record_drop_companion(rec, self.a, [])
        self.assertIn("Gaia DR3 123", rec["names"])


class MagnitudeLabels(unittest.TestCase):
    def test_what_is_one(self):
        for n in ("7.1", "12.4"):
            self.assertTrue(sr.is_mag_label(n))
        for n in ("71", "127", "TYC 4006-454-1", "000-BJR-417", "", None, "7.10"):
            self.assertFalse(sr.is_mag_label(n))

    def test_never_learned_as_a_name(self):
        rec = sr.new_record("TYC 1-2-1", RA, DEC)
        ca.App._record_learn(types.SimpleNamespace(), rec, tyc("TYC 1-2-1", 7.1))
        self.assertEqual(rec["names"], ["TYC 1-2-1"])
        # an AAVSO label still is
        ca.App._record_learn(types.SimpleNamespace(), rec, tyc("TYC 1-2-1", 7.1, label="71",
                                                               seq={"label": "71", "auid": "000-AAA-111"}))
        self.assertIn("71", rec["names"])

    def test_left_out_of_a_saved_series(self):
        rec = sr.new_record("TYC 4006-454-1", RA, DEC, "comp", ["7.1", "Gaia DR3 5"], v_used=7.109)
        got = sr.from_meta({"stars": sr.to_meta([rec])})[0][0]
        self.assertEqual(got["names"], ["TYC 4006-454-1", "Gaia DR3 5"])


def flags_of(depth=(0.00058, 0.0005), tcs=(0.00137, 0.0012), **kw):
    """A robustness result with the cautions transit_core writes for these spreads and formal errors (days)."""
    rob = {"spread": {"depth": depth[0], "tc": tcs[0]}, "formal": {"depth": depth[1], "tc": tcs[1]}, "flags": []}
    for key, what in (("depth", "depth"), ("tc", "Tc")):
        sp, fe = rob["spread"][key], rob["formal"][key]
        if sp > fe:
            rob["flags"].append(("warn", f"Robustness: the {what} moves more across reasonable reduction choices than "
                                         f"its formal error ({tc.robust_pm(key, sp)} against {tc.robust_pm(key, fe)})."))
    return dict(rob, **kw)


class LastLine(unittest.TestCase):
    def test_both_cautions_say_it_all(self):
        text = tu.RobustnessWindow.verdict_text(flags_of())
        self.assertEqual(text.count("\n"), 1)
        self.assertNotIn("across the choices", text)

    def test_one_caution_leaves_the_other_number(self):
        last = tu.RobustnessWindow.verdict_text(flags_of(tcs=(0.0005, 0.0012))).split("\n")[-1]
        self.assertTrue(last.startswith("Tc ± "), last)
        self.assertNotIn("epth", last)
        last = tu.RobustnessWindow.verdict_text(flags_of(depth=(0.0001, 0.0005))).split("\n")[-1]
        self.assertTrue(last.startswith("Depth ± "), last)
        self.assertNotIn("Tc", last)

    def test_another_caution_keeps_both(self):
        rob = flags_of((0.0001, 0.0005), (0.0005, 0.0012))
        rob["flags"] = [("warn", "Robustness: 2 of 12 refits run to a limit of the least-squares fit (b).")]
        last = tu.RobustnessWindow.verdict_text(rob).split("\n")[-1]
        self.assertIn("Depth", last)
        self.assertIn("; Tc", last)

    def test_no_caution_as_before(self):
        text = tu.RobustnessWindow.verdict_text(flags_of((0.0001, 0.0005), (0.0005, 0.0012)))
        self.assertTrue(text.startswith("Within the formal errors"))
        self.assertIn("; Tc", text)

    def test_the_real_cautions_words(self):   # the words looked for are the ones transit_core writes
        t, f, e, am, _a = D.night(noise=0.0015)
        rob = tc.robustness_check(t, f, e, am, D.PLANET, {"depth": (0.01, 0.00001), "tc": (2461000.70, 0.000001)},
                                  (False, False, False),
                                  measured=[("aperture", "aperture r 17.6 px", D._tilted(t, 0.03))])
        self.assertEqual(sum(lv == "warn" for lv, _t in rob["flags"]), 2)
        self.assertNotIn("across the choices", tu.RobustnessWindow.verdict_text(rob))


LONG = ("✔ Done: Tc 2461405.74916 ± 0.00116, depth 0.83 ± 0.05 %, Rp/R* 0.0911 ± 0.0026, rms 5.63 ppt, no detrend   "
        "Comps checked: depth ± 0.05 % (stat) ± 0.03 % (comps), Tc ± 1.67 min (stat) ± 1.97 min (comps) (reference: the "
        "night as fitted) (stand out: comp choice, Gaia DR4 3022547264211072384, Gaia DR4 3022646632574687872)   "
        "Robustness: depth ± 0.058 % (formal ± 0.047 %), Tc ± 1.97 min (formal ± 1.67 min)")


@unittest.skipUnless(D.HAVE_TK, "needs a display")
class ResultLine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ca.App()
        cls.app.mode.set("transits") if hasattr(cls.app, "mode") and hasattr(cls.app.mode, "set") else None
        cls.app.update()

    @classmethod
    def tearDownClass(cls):
        cls.app.destroy()

    def test_wraps_to_the_card(self):
        tp = self.app.transit_page
        for width in (900, 1500, 2400):
            tp._wrap_result_line(width)
            tp.prog_text.set(LONG)
            self.assertLessEqual(tp.prog_label.winfo_reqwidth(), width - 20)
        tp._wrap_result_line(900)
        tall = tp.prog_label.winfo_reqheight()
        tp.prog_text.set("✔ Done.")
        self.assertLess(tp.prog_label.winfo_reqheight(), tall)

    def test_room_for_the_series_hint(self):
        tp = self.app.transit_page
        tp.prog_text.set(LONG)
        tp._wrap_result_line(1500)
        tp.series_hint.set("Two nights are in this series: Multi-night… fits them together.")
        self.app.update_idletasks()
        both = tp.prog_label.winfo_reqwidth() + tp.series_hint_label.winfo_reqwidth()
        self.assertLessEqual(both, 1500 - 20)
        tp.series_hint.set("")
        self.app.update_idletasks()
        self.assertEqual(int(str(tp.prog_label.cget("wraplength"))), 1460)
        tp.prog_text.set("")


if __name__ == "__main__":
    unittest.main()
