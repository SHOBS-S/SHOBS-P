"""2.4.0, 29 Dec 2026 (John, reducing the TOI-3711 control run):

1. "Bessell V" (two l's, the correct spelling, and the name of his filter in NINA) is a V filter, not Clear;
2. the check star's σ is one number: the Series box and the check plot use the night table's robust scatter;
3. a Findings entry about a marked star ("1 other star inside the aperture") goes when the slot's star changes."""
import os
import re
import sys
import time
import types
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
os.environ["SHOBS_P_NO_UPDATE_CHECK"] = "1"

import clearv_app  # noqa: E402
import photometry_core as core  # noqa: E402
import test_240_n as N  # noqa: E402

App = clearv_app.App


class TestBessellSpelling(unittest.TestCase):
    def band(self, name):
        return core.filter_from_header({"FILTER": name})

    def test_both_spellings_every_band_and_order(self):
        for band in "VBR":
            for name in ("Bessell {}", "Bessel {}", "{} Bessell", "bessell-{}", "BESSELL_{}", "Bessell{}",
                         "{} (Bessell)", "Bessell {} Filter", "Johnson-Cousins {}", "Johnson/Cousins {}",
                         "Cousins {}", "{} (Johnson/Cousins)", "Kron-Cousins {}"):
                self.assertEqual(self.band(name.format(band)), (band, band), name.format(band))

    def test_brackets_and_rc(self):
        for name, want in (("(V)", ("V", "V")), ("[R]", ("TR", "R")), ("(L)", ("CV", "V")), ("R (C)", ("R", "R")),
                           ("Johnson (V)", ("V", "V")), ("Bessell Rc", ("R", "R")), ("Rc (Bessell)", ("R", "R"))):
            self.assertEqual(self.band(name), want, name)

    def test_the_others_read_as_before(self):
        for name, want in (("V", ("V", "V")), ("Johnson V", ("V", "V")), ("Clear", ("CV", "V")), ("L", ("CV", "V")),
                           ("R", ("TR", "R")), ("G", ("TG", "V")), ("Sloan g'", ("SG", "SG")), ("r (sdss)", ("SR", "SR")),
                           ("Cousins R", ("R", "R")), ("Johnson R", None), ("Johnson Johnson R", None), ("Bessell I", None), ("Bessell U", None), ("Bessell", None),
                           ("Neutral Density", None), ("Ha", None)):
            self.assertEqual(self.band(name), want, name)


class TestOneCheckSigma(unittest.TestCase):
    def test_same_number_as_the_night_table(self):
        rng = np.random.default_rng(29)
        v = 12.0 + rng.normal(0.0, 0.0030, 111)
        v[[5, 40, 77]] += (0.015, -0.016, 0.017)      # a few stragglers: the plain deviation reads 0.004, not 0.003
        self.assertEqual((f"{np.std(v):.3f}", f"{core.robust_sigma(v):.3f}"), ("0.004", "0.003"))
        self.assertEqual(App._sigma_text(v, "   σ "), "   σ 0.003")

    def test_too_few_points_say_nothing(self):
        self.assertEqual(App._sigma_text([12.0, 12.1, 12.2, 12.3], "  σ = "), "")
        self.assertEqual(App._sigma_text([], "  σ = "), "")


class TestFindingFollowsItsStar(N.PlaceBase):
    # a comp with a star 6 px away, and a clean one
    CROWDED, CLEAN = (300.0, 340.0), (420.0, 340.0)

    def app_ready(self):
        app, _f = self._setup(extra=[(*self.CROWDED, 10.0), (308.0, 340.0, 11.0), (*self.CLEAN, 10.0)], chart_extra=[
            (*self.CROWDED, {"auid": "TYC 1-1-1", "label": "10.0", "mag": 10.0, "mags": {"V": 10.0}}),
            (308.0, 340.0, {"auid": "TYC 1-2-1", "label": "11.0", "mag": 11.0, "mags": {"V": 11.0}}),
            (*self.CLEAN, {"auid": "TYC 1-3-1", "label": "10.0", "mag": 10.0, "mags": {"V": 10.0}})])
        app.radius.set(10); app.sky_in.set(14); app.sky_out.set(20)
        app.findings.clear()
        app._pick_finding_for = {}
        self.addCleanup(app.findings.clear)
        self.addCleanup(app.radius.set, 5)
        return app

    def listed(self):
        return [f.text for f in self.app.findings.items if "inside the aperture" in f.text]

    def mark(self, role, xy, name=""):
        setattr(self.app, f"{role}_xy", xy)
        if role != "target":
            getattr(self.app, f"{role}_name").set(name)
        self.app._neighbor_at_pick(role)

    def test_marked_again_on_a_clean_star(self):
        """John's case: Check on a star with a neighbor, then on one without."""
        app = self.app_ready()
        self.mark("check", self.CROWDED, "TYC 1-1-1")
        self.assertEqual(len(self.listed()), 1)
        self.assertTrue(self.listed()[0].startswith("⚠ Check: 1 other star inside the aperture"), self.listed())
        self.mark("check", self.CLEAN, "TYC 1-3-1")
        self.assertEqual(self.listed(), [])

    def test_marked_again_on_the_same_star_is_one_entry(self):
        self.app_ready()
        self.mark("check", self.CROWDED, "TYC 1-1-1")
        self.mark("check", self.CROWDED, "TYC 1-1-1")
        self.assertEqual(len(self.listed()), 1)

    def test_other_slots_keep_theirs(self):
        self.app_ready()
        self.mark("comp", self.CROWDED, "TYC 1-1-1")
        self.mark("check", self.CLEAN, "TYC 1-3-1")
        self.assertEqual(len(self.listed()), 1)

    def test_cleared(self):
        app = self.app_ready()
        for role in ("check", "comp", "target"):
            self.mark(role, self.CROWDED, "TYC 1-1-1")
            self.assertEqual(len(self.listed()), 1, role)
            app.clear_mark(role)
            self.assertEqual(self.listed(), [], role)

    def test_a_slot_filled_by_other_means(self):
        """a loaded series, Suggest… or the solve sets the slot without a click"""
        app = self.app_ready()
        self.mark("check", self.CROWDED, "TYC 1-1-1")
        app.check_xy = self.CLEAN
        app.check_name.set("TYC 1-3-1")
        app._pick_findings_follow()
        self.assertEqual(self.listed(), [])

    def test_the_same_star_keeps_it(self):
        app = self.app_ready()
        self.mark("check", self.CROWDED, "TYC 1-1-1")
        app.check_xy = (304.0, 340.0)                       # centered again
        app._pick_findings_follow()
        self.assertEqual(len(self.listed()), 1)
        app.check_name.set("HD 1")                          # renamed where it stands
        app._pick_findings_follow()
        self.assertEqual(len(self.listed()), 1)
        app.check_name.set("TYC 1-1-1")
        app._preview_token += 1                             # another frame of the night
        app.check_xy = (330.0, 300.0)
        app._pick_findings_follow()
        self.assertEqual(len(self.listed()), 1)

    def test_a_smaller_aperture(self):
        app = self.app_ready()
        for role in ("check", "target"):
            app.radius.set(10)
            self.mark(role, self.CROWDED, "TYC 1-1-1")
            self.assertIn("r = 10 px", self.listed()[0])
            app.radius.set(9)
            app._aperture_notes()
            self.assertEqual(len(self.listed()), 1, role)
            self.assertIn("r = 9 px", self.listed()[0])
            app.radius.set(4)
            app._aperture_notes()
            self.assertEqual(self.listed(), [], role)
            app.clear_mark(role)

    def test_done_stays_done(self):
        app = self.app_ready()
        self.mark("check", self.CROWDED, "TYC 1-1-1")
        app.findings.clear()
        app.radius.set(9)
        app._aperture_notes()
        self.assertEqual(self.listed(), [])

    # ---- the steps that empty and fill slots (Fable review, 29 Dec)
    def test_a_real_click(self):
        app = self.app_ready()
        app.pick_mode.set("check")
        for xy, n in ((self.CROWDED, 1), (self.CLEAN, 0)):
            ev = types.SimpleNamespace(xdata=xy[0], ydata=xy[1], button=1, inaxes=app.photo_ax if hasattr(app, "photo_ax")
                                       else None, dblclick=False, key=None, x=0, y=0, guiEvent=None)
            with mock.patch.object(app, "_toolbar_busy", return_value=False, create=True):
                app.on_image_click(ev)
            self.assertIsNotNone(app.check_xy, xy)
            self.assertLess(abs(app.check_xy[0] - xy[0]), 1.5)
            self.assertEqual(len(self.listed()), n, xy)

    def test_its_own_name_typed_again(self):
        app = self.app_ready()
        self.mark("check", self.CROWDED, "TYC 1-1-1")
        app._slot_lookup("check")
        self.assertLess(abs(app.check_xy[0] - self.CROWDED[0]), 1.5)
        self.assertEqual(len(self.listed()), 1)

    def test_another_star_typed_over_it(self):
        app = self.app_ready()
        self.mark("check", self.CROWDED, "TYC 1-1-1")
        app.check_name.set("TYC 1-3-1")
        app._slot_lookup("check")
        self.assertLess(abs(app.check_xy[0] - self.CLEAN[0]), 1.5)
        self.assertEqual(self.listed(), [])

    def test_the_marker_goes_back(self):
        """the typed star is Comp 1 already: Check stays on the crowded star"""
        app = self.app_ready()
        self.mark("comp", self.CLEAN, "TYC 1-3-1")
        self.mark("check", self.CROWDED, "TYC 1-1-1")
        app.check_name.set("TYC 1-3-1")
        app._slot_lookup("check")
        self.assertEqual(app.check_xy, self.CROWDED)
        self.assertEqual(len(self.listed()), 1)

    def test_done_stays_done_when_placed_again(self):
        app = self.app_ready()
        self.mark("check", self.CROWDED, "TYC 1-1-1")
        app.findings.clear()
        app._slot_lookup("check")
        self.assertEqual(self.listed(), [])

    def test_an_empty_aperture_box(self):
        """the box emptied while editing, then Enter in the Check box: the same star keeps its entry"""
        app = self.app_ready()
        self.mark("check", self.CROWDED, "TYC 1-1-1")
        box = app.radius
        with mock.patch.object(app, "radius", types.SimpleNamespace(get=mock.Mock(side_effect=ValueError("empty")))):
            app._slot_lookup("check")
            self.assertEqual(len(self.listed()), 1)
            app._neighbor_at_pick("check")
            self.assertEqual(len(self.listed()), 1)
        box.set(4)
        app._aperture_notes()
        self.assertEqual(self.listed(), [])

    def test_comps_change_places(self):
        app = self.app_ready()
        self.mark("comp", self.CROWDED, "TYC 1-1-1")
        self.mark("comp2", self.CLEAN, "TYC 1-3-1")
        app.comps_used = ["TYC 1-1-1", "TYC 1-3-1"]
        app.active_comps = ["TYC 1-3-1", "TYC 1-1-1"]
        self.addCleanup(setattr, app, "comps_used", [])
        self.addCleanup(setattr, app, "active_comps", [])
        self.assertTrue(app._comps_follow_in_use())
        self.assertEqual(app.comp2_name.get(), "TYC 1-1-1")
        self.assertEqual(len(self.listed()), 1)
        self.assertTrue(self.listed()[0].startswith("⚠ Comp 2: 1 other star"), self.listed())

    def test_another_line_in_the_slot(self):
        """the slot's line says something else by now; the entry still follows the aperture"""
        app = self.app_ready()
        self.mark("check", self.CROWDED, "TYC 1-1-1")
        app._slot_say("check", "XYZ not found")
        app.radius.set(9)
        app._aperture_notes()
        self.assertIn("r = 9 px", self.listed()[0])
        self.assertIn("XYZ not found", app._slot_notes["check"][1])
        app.radius.set(4)
        app._aperture_notes()
        self.assertEqual(self.listed(), [])

    def test_new_lights(self):
        app = self.app_ready()
        for role in ("target", "check"):
            self.mark(role, self.CROWDED if role == "check" else (308.0, 340.0), "TYC 1-1-1")
        self.assertEqual(len(self.listed()), 2)
        app._clear_marks()
        self.assertEqual(self.listed(), [])

    def test_renamed_on_another_frame(self):
        app = self.app_ready()
        self.mark("check", self.CROWDED, "TYC 1-1-1")
        app._preview_token += 1
        app._pick_findings_follow()
        app.check_name.set("HD 1")
        app._pick_findings_follow()
        self.assertEqual(len(self.listed()), 1)
        app.check_xy = self.CLEAN
        app.check_name.set("TYC 1-3-1")
        app._pick_findings_follow()
        self.assertEqual(self.listed(), [])


@unittest.skipUnless(N.HAVE_TK, "needs a display")
class TestOneSigmaOnThePage(unittest.TestCase):
    """the Series box, the check plot's title (whole series and one night) and the night table, as drawn"""
    @classmethod
    def setUpClass(cls):
        cls.ca, cls.app = N._app()
        cls.app.set_mode("variables")
        cls.app.update()

    @classmethod
    def tearDownClass(cls):
        cls.app.destroy()

    def draw(self, catalog=True):
        rng = np.random.default_rng(29)
        k = rng.normal(0.0, 0.0030, 111)
        k[[5, 40, 77]] += (0.015, -0.016, 0.017)
        t = rng.normal(0.0, 0.0060, 111)
        app = self.app
        app.observations = [core.Obs(jd=2461403.53 + 0.0007 * i, mag=13.98 + t[i], merr=0.005, cmag=-10.7,
                                     kmag=-10.6 + k[i], airmass=1.2, path=f"f{i}.fits", exptime=60.0, flux_var=5e5,
                                     flux_comp=5e6, night="JD2461403", filt="CV",
                                     check_std=13.16 + k[i] if catalog else None) for i in range(111)]
        app.check_used, app.highlight_night = "K1", None
        app.draw_output()
        self.addCleanup(setattr, app, "observations", [])
        return app

    def sigmas(self, app):
        box = next(ln for ln in app._summary_snapshot["series"] if ln.startswith("Check"))
        return (re.search(r"σ (\d\.\d+)", box).group(1), re.search(r"σ (?:= )?(\d\.\d+)", app.out_ax3.get_title()).group(1),
                app._summary_snapshot["rows"][0]["csig"])

    def test_all_three_agree(self):
        for catalog in (True, False):
            app = self.draw(catalog)
            self.assertEqual(self.sigmas(app), ("0.003",) * 3)

    def test_one_night_of_two(self):
        app = self.draw()
        rng = np.random.default_rng(30)
        app.observations += [core.Obs(jd=2461404.53 + 0.0007 * i, mag=13.98, merr=0.005, cmag=-10.7, kmag=-10.6,
                                      airmass=1.2, path=f"g{i}.fits", exptime=60.0, flux_var=5e5, flux_comp=5e6,
                                      night="JD2461404", filt="CV", check_std=13.16 + v)
                             for i, v in enumerate(rng.normal(0.0, 0.02, 60))]
        self.addCleanup(setattr, app, "highlight_night", None)
        for row, night in enumerate(("JD2461403", "JD2461404")):
            app.highlight_night = night
            app.draw_output()
            title = re.search(r"σ (\d\.\d+)", app.out_ax3.get_title()).group(1)
            self.assertEqual(title, app._summary_snapshot["rows"][row]["csig"], night)

    def test_target_scatter_words(self):
        app = self.draw()
        app.refit_period()
        for _i in range(200):
            app.update()
            if app.period:
                break
            time.sleep(0.05)
        app.draw_output()
        words = re.search(r"scatter (\d\.\d+) mag per point", " ".join(app._summary_snapshot["period"]))
        if words:      # said only while no period is found
            self.assertEqual(words.group(1), app._summary_snapshot["rows"][0]["tsig"])
        else:
            self.fail(app._summary_snapshot["period"])


if __name__ == "__main__":
    unittest.main()
