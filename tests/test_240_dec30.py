"""2.4.0, John's list of 30 Dec 2026, from his TOI-3711.01 night: a grazing fit shows its dip as observed; T0 and
period typed over the lookup's are his, not ExoFOP's, and a T0 without an error shows none; the NEB window's Verdict
column is never cut off."""
import math
import os
import sys
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
os.environ["SHOBS_P_NO_UPDATE_CHECK"] = "1"

import test_240_dec23_app as D  # noqa: E402
import transit_core as tc  # noqa: E402
import transit_ui as tu  # noqa: E402

LOOKUP = dict(name="TOI-3711.01", host="TIC 355008856", period=3.0108217, period_err=0.0008003, t0=2458836.56062,
              t0_err=0.0034103, k=0.09402, depth=0.0088397604, t14=0.0717916666666667, teff=5983,
              source="ExoFOP TOI", reference="ExoFOP-TESS TOI catalog", looked_up="29 Dec 2026 15:50 UTC")
OWN = dict(LOOKUP, period=3.010635, t0=2461395.60037, period_err=None, t0_err=None, typed_over=["period", "t0"],
           eph_typed=["T0", "period"])
_FITS = {}


def fitted(b=1.1, k=0.3, a_rs=5.4, planet=OWN):
    """A made-up night of 240 one-minute points around 29 Dec's predicted transit."""
    key = (b, k, a_rs, repr(sorted(planet.items(), key=str)))
    if key not in _FITS:
        rng = np.random.default_rng(5)
        t = 2461404.5504 + np.arange(240) * 62.0 / 86400
        u1, u2 = tc.limb_darkening_guess(5983, None)
        f = tc.occultation(tc.separation(t, 2461404.6340, 3.010635, a_rs, b), k, u1, u2)
        f = f + rng.normal(0, 0.0045, len(t))
        _FITS[key] = tc.fit_transit(t, f, np.full(len(t), 0.0045), 1.3 - 0.2 * np.linspace(0, 1, len(t)),
                                    tc.complete_planet(dict(planet)), detrend_airmass=False, mcmc_steps=600)
    return dict(_FITS[key])


class TestGrazingDip(unittest.TestCase):
    def test_dip_is_what_the_curve_shows(self):
        r = fitted()
        self.assertEqual(tc.grazing_word(r), "grazing")
        dip, err = tc.grazing_dip(r)
        self.assertLess(abs(dip - (1 - np.min(r["model"] / r["baseline"]))), 0.001)
        self.assertLess(err, 0.002)
        self.assertTrue(tc.area_poor(r))   # while (Rp/R*)² is anyone's guess
        self.assertGreater(r["summary"]["depth"][1], 5 * err)

    def test_an_ordinary_transit_is_shown_as_before(self):
        r = fitted(b=0.2, k=0.12, a_rs=8.0, planet=dict(OWN, k=0.12, depth=0.0144, b=0.2, a_rs=8.0, a_rs_err=0.2,
                                                        b_err=0.05))
        self.assertEqual(tc.grazing_word(r), "")
        self.assertIsNone(tc.grazing_dip(r))
        self.assertFalse(tc.area_poor(r))
        self.assertEqual(tu.dip_words(r), "")
        s = r["summary"]
        self.assertEqual(tu.fit_legend(r), f"SHOBS-P: Rp/R* {s['k'][0]:.3f} ± {s['k'][1]:.3f}, "
                                           f"depth {s['depth'][0] * 100:.2f}%")
        text = tc.fit_text(r, {})
        self.assertNotIn("Dip as observed", text)
        self.assertNotIn("poorly constrained", text)
        self.assertNotIn("grazing", text)

    def test_a_grazing_planet_whose_size_is_well_known_is_not_called_poor(self):
        r = {"best": {"b": 0.87, "k": 0.17}, "summary": {"depth": (0.0289, 0.0012), "dip": (0.024, 0.001)}}
        self.assertTrue(tc.grazing_dip(r))
        self.assertFalse(tc.area_poor(r))
        r["summary"]["depth"] = (0.0289, 0.0080)
        self.assertTrue(tc.area_poor(r))

    def test_a_median_just_short_of_grazing_shows_the_dip_too(self):
        # the same night's noise can put the median b on either side of 1 − Rp/R*; "2.0 ± 14 %" says no more there
        s = {"b": (0.80, 0.20), "depth": (0.0196, 0.14), "dip": (0.014, 0.001)}
        r = {"best": {"b": 0.80, "k": 0.14}, "summary": s}
        self.assertEqual(tc.grazing_word(r), "near-grazing")
        self.assertEqual(tc.grazing_dip(r), (0.014, 0.001))
        s["depth"] = (0.0196, 0.001)     # the size is known: an ordinary depth
        self.assertIsNone(tc.grazing_dip(r))
        s.update(b=(0.3, 0.2), depth=(0.0196, 0.01))   # a noisy central transit: its depth is its dip, both poor
        r["best"]["b"] = 0.3
        self.assertIsNone(tc.grazing_dip(r))

    def test_a_flat_night_shows_no_dip(self):
        # Fable: b is anyone's guess there, so it always reaches the grazing limit: "0.56 ± 17.46 % (near-grazing)"
        r = fitted(k=0.0, planet=LOOKUP)
        self.assertEqual(r["verdict"]["state"], "none")
        self.assertIsNone(tc.grazing_dip(r))
        self.assertFalse(tc.area_poor(r))
        self.assertTrue(tu.fit_legend(r).startswith("SHOBS-P: Rp/R* "))
        self.assertNotRegex(tc.fit_text(r, {}) + tc.exofop_notes(r, {}), "(?i)dip as observed|poorly")

    def test_a_dip_that_is_not_measured_is_not_shown(self):
        r = {"best": {"b": 1.0, "k": 0.2}, "summary": {"b": (1.0, 0.3), "depth": (0.04, 0.09), "dip": (0.005, 0.004)}}
        self.assertIsNone(tc.grazing_dip(r))
        r["summary"]["dip"] = (0.014, 0.001)
        self.assertEqual(tc.grazing_dip(r), (0.014, 0.001))
        r["verdict"] = {"state": "none"}
        self.assertIsNone(tc.grazing_dip(r))

    def test_legend_fit_file_and_exofop_block(self):
        r = fitted()
        d = f"{tc.grazing_dip(r)[0] * 100:.2f}"
        self.assertIn(f"SHOBS-P: dip as observed {d} ±", tu.fit_legend(r))
        self.assertIn("poorly constrained", tu.fit_legend(r))
        text = tc.fit_text(r, {})
        self.assertIn("Dip as observed", text)
        self.assertLess(text.index("Dip as observed"), text.index("  Depth "))
        self.assertRegex(text, r"  Depth .*poorly constrained")
        self.assertRegex(tc.exofop_notes(r, {}), r"ppm \(\(Rp/R\*\)\^2, poorly constrained\); grazing, dip as observed "
                                                 r"\d+ ± \d+ ppm\n")

    def test_prayer_bead_error_follows_the_larger_rule_and_is_not_listed(self):
        s = {"tc": (1.0, 0.1), "depth": (0.04, 0.08), "dip": (0.014, 0.001)}
        self.assertEqual(tc.apply_prayer_bead(s, {"err": {"tc": 0.05}, "depth_err": 0.01, "dip_err": 0.002}), [])
        self.assertEqual(s["dip"], (0.014, 0.002))


class TestTypedEphemeris(unittest.TestCase):
    def test_source_words(self):
        self.assertEqual(tc.ephemeris_source(LOOKUP), "ExoFOP TOI (ExoFOP-TESS TOI catalog)")
        self.assertEqual(tc.ephemeris_source(OWN), "the Input page (T0 and period typed)")
        self.assertEqual(tc.ephemeris_source(dict(LOOKUP, eph_typed=["T0"])),
                         "the Input page (T0 typed), with the period from ExoFOP TOI (ExoFOP-TESS TOI catalog)")
        self.assertEqual(tc.ephemeris_source(dict(LOOKUP, eph_typed=["period"], t0=None)),
                         "the Input page (period typed)")
        self.assertEqual(tc.ephemeris_source(dict(OWN, eph_source="a saved fit's inputs")), "a saved fit's inputs")

    def test_no_zero_error_anywhere(self):
        r = fitted()
        o = tc.oc_summary(r)
        self.assertFalse(tc.pred_err_shown(o))
        said = "\n".join([tc.oc_text(o), tc.oc_text(o, ascii_only=True), tc.fit_text(r, {}),
                          tc.aavso_exoplanet_report(r, {}).split("#DATE,")[0], "\n".join(tc.fit_inputs_lines(r)),
                          "\n".join(tu.fit_csv_comments(r, {}))] + [t for _l, t in r["flags"]])
        for bad in ("0.000000 BJD", "(±0.00 s)", "(+/-0.00 s)", "0.0e+00", "+/- 0.000000000", "ephemeris σ", "ephemeris sigma",
                    "ephemeris from ExoFOP", "from ExoFOP TOI (ExoFOP-TESS TOI catalog)\nShape"):
            self.assertNotIn(bad, said)
        self.assertIn("fit σ only", said)
        self.assertIn("ephemeris from the Input page (T0 and period typed); T0 and period with no stated uncertainty",
                      said)
        self.assertIn("#PRIORS=Period=3.010635000,Rp/R*", said)

    def test_a_published_ephemeris_reads_as_before(self):
        o = {"oc_min": 5.38, "sigma_min": 11.15, "nsigma": 0.48, "pred": 2461328.62578, "pred_err": 0.007706,
             "pred_err_min": 11.1, "epoch": 2362, "source": "X", "err_known": True, "fit_err_min": 1.0}
        self.assertEqual(tc.oc_text(o), "O − C +5.38 ± 11.15 min (+0.48σ; fit and ephemeris σ in quadrature) vs "
                                        "predicted Tc 2461328.625780 ± 0.007706 BJD_TDB (±11.10 min) at epoch 2362; "
                                        "ephemeris from X")

    def test_t0_unknown_but_the_periods_part_is_there(self):
        o = {"oc_min": 1.0, "sigma_min": 2.0, "nsigma": 0.5, "pred": 2461328.6, "pred_err": 0.001, "pred_err_min": 1.44,
             "epoch": 9, "source": "X", "err_known": False, "fit_err_min": 1.0}
        self.assertIn("fit σ and the period's in quadrature", tc.oc_text(o))
        self.assertNotIn("± 0.001", tc.oc_text(o))
        self.assertTrue(tc.oc_text(o).endswith("; T0 with no stated uncertainty"))

    def test_only_the_period_typed(self):
        r = dict(fitted(), tc_pred_err=0.0034, eph_err_known=True, planet=dict(OWN, t0_err=0.0034))
        t = tc.oc_text(tc.oc_summary(r))
        self.assertIn("± 0.003400 BJD_TDB", t)
        self.assertTrue(t.endswith("; period with no stated uncertainty"))
        r["epoch"] = 0   # T0's own night: the period does not matter
        self.assertNotIn("no stated", tc.oc_text(tc.oc_summary(r)))

    def test_an_older_report_with_a_zero_error_has_none(self):
        text = tc.aavso_exoplanet_report(fitted(), {}).replace("Period=3.010635000,", "Period=3.010635000 +/- 0.000000000,")
        self.assertIsNone(tc.planet_from_report(tc.parse_exoplanet_report(text))["period_err"])

    def test_lookup_line_names_typed_values(self):
        r = fitted()
        self.assertIn("Fit input lookup: 29 Dec 2026 15:50 UTC (live); typed over on the Input page after it: period, T0",
                      tc.fit_inputs_lines(r))
        r["planet"] = {k: v for k, v in r["planet"].items() if k != "looked_up"}
        self.assertIn("Fit input lookup: not recorded; typed over on the Input page: period, T0", tc.fit_inputs_lines(r))

    def test_findings_know_every_form_of_the_line(self):
        import findings
        base = dict(tc.oc_summary(fitted()))
        for kw in ({}, {"pred_err": 0.001, "pred_err_min": 1.44, "period_err_known": True},
                   {"err_known": True, "pred_err": 0.003, "pred_err_min": 4.3}):
            text = tc.oc_text(dict(base, **kw)) + "."
            self.assertIn("own error", findings.match_hint(text, findings.load_hints()), text)

    def test_report_priors_keep_a_real_error_and_read_back_without_one(self):
        r = fitted()
        rep = tc.parse_exoplanet_report(tc.aavso_exoplanet_report(r, {}))
        self.assertEqual(rep["priors"]["Period"], (3.010635, None))
        r["planet"] = dict(r["planet"], period_err=0.0008003)
        self.assertIn("Period=3.010635000 +/- 0.000800300,", tc.aavso_exoplanet_report(r, {}))


@unittest.skipUnless(D.HAVE_TK, "needs a display")
class TestInputPage(D.Case):
    def fields(self, info=LOOKUP, **typed):
        app = self.app
        app.planet_info = dict(info)
        app._planet_to_fields(info)
        for k, v in typed.items():
            getattr(app, k).set(v)
        return app.planet_from_fields()

    def test_typed_over_or_not(self):
        p = self.fields()
        self.assertNotIn("eph_typed", p)
        self.assertEqual(p["t0_err"], 0.0034103)
        self.assertTrue(tu.planet_summary(p).endswith("(ExoFOP TOI)"))
        p = self.fields(pl_t0="2461395.60037", pl_period="3.010635")
        self.assertEqual(p["eph_typed"], ["T0", "period"])
        self.assertEqual(tc.ephemeris_source(p), "the Input page (T0 and period typed)")
        self.assertTrue(tu.planet_summary(p).endswith("(ExoFOP TOI; typed on the Input page: period, T0)"))
        p = self.fields(pl_t0="2461395.60037")
        self.assertEqual((p["eph_typed"], p["period_err"]), (["T0"], 0.0008003))

    def test_a_changed_t0_is_a_change(self):
        tp = self.app.transit_page
        obs = [mock.Mock(night="n", mag=1.0, jd=float(i)) for i in range(30)]
        with mock.patch.object(self.app, "_usable", return_value=obs), mock.patch.object(tp.night, "get", return_value="n"):
            self.fields(pl_t0="2461395.60037")
            a = tp._signature()
            self.assertEqual(a, tp._signature())
            self.app.pl_t0.set("2461395.60137")
            self.assertNotEqual(a, tp._signature())

    def test_a_series_without_the_lookups_time(self):
        p = self.fields({k: v for k, v in LOOKUP.items() if k != "looked_up"}, pl_t0="2461395.60037")
        self.assertEqual(p["eph_typed"], ["T0"])

    def test_a_planet_typed_by_hand(self):
        p = self.fields({}, pl_t0="2461395.60037", pl_period="3.010635")
        self.assertNotIn("eph_typed", p)
        self.assertEqual(tc.ephemeris_source(p), "Input page")


@unittest.skipUnless(D.HAVE_TK, "needs a display")
class TestTable(D.Case):
    def table(self, r):
        tp = self.app.transit_page
        tp.report, tp.result = None, r
        with mock.patch.object(tp, "current_planet", return_value=r["planet"]), \
                mock.patch.object(tp, "fit_is_stale", return_value=False):
            tp._fill_table()
        self.addCleanup(setattr, tp, "result", None)
        return tp, [[str(v) for v in tp.table.item(i, "values")] for i in tp.table.get_children()]

    def test_grazing(self):
        r = fitted()
        tp, rows = self.table(r)
        names = [x[0] for x in rows]
        self.assertEqual(names[:5], ["Tc (BJD_TDB)", "O − C (min)", tu.DIP_ROW, "Rp/R*", tu.AREA_ROW])
        self.assertNotIn(tu.DEPTH_ROW, names)
        by = {x[0]: x for x in rows}
        self.assertTrue(by[tu.AREA_ROW][1].endswith(", poorly constrained"))
        self.assertTrue(by["Tc (BJD_TDB)"][3].endswith(" (± not given)"))
        self.assertEqual(by["O − C (min)"][3], "0 (ephemeris ± not given)")
        self.assertNotIn("0.0e+00", str(rows))
        r["comp_err"] = {"depth": 0.0006, "tc": 0.001}   # the comp check lands after the table is filled
        tp._show_comp_error_row()
        cell = [tp.table.item(i, "values")[1] for i in tp.table.get_children()
                if tp.table.item(i, "values")[0] == tu.AREA_ROW][0]
        self.assertRegex(cell, r"\(stat\) ± 0\.06 \(comps\), poorly constrained$")

    def test_a_free_fit_without_limb_darkening_does_not_stop_the_table(self):
        r = fitted()
        ff = dict(r["free_fit"], unconstrained="", p={k: v for k, v in r["free_fit"]["p"].items() if k not in ("q1", "q2")})
        _tp, rows = self.table(dict(r, free_fit=ff))
        self.assertEqual([x for x in rows if x[0] == tu.DIP_ROW][0][2], "")

    def test_saved_picture_columns_never_overlap(self):
        tp, rows = self.table(dict(fitted(), comp_err={"depth": 0.0006, "tc": 0.001}))
        rows = [["Parameter", "SHOBS-P (MCMC)", "Free shape", "Published / prior"]] + [x[:4] for x in rows]
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure
        fig = Figure(dpi=130)
        FigureCanvasAgg(fig)
        for width in (600, 1040, 1350, 2000):
            room = (width - 52) / width
            xs, size = tu.png_columns(rows, room, width)
            xs = xs + [0.02 + room]
            self.assertTrue(size == 8 or width <= 1040)
            self.assertTrue(size >= 6 or width == 600)
            for r_ in rows:
                for k, cell in enumerate(r_):
                    if cell:   # as _write_png draws it
                        w = fig.text(0, 0, cell, fontsize=size, family="monospace" if k else None).get_window_extent().width
                        self.assertLess(xs[k] * width + w, xs[k + 1] * width, (width, cell))

    def test_the_aavso_notes_give_the_dip(self):
        r = fitted()
        tp, _rows = self.table(r)
        tp.meta_for_files = {"notes": "Mono", "filter": "CV"}
        for package in (False, True):
            notes = tp._file_meta(package)["notes"]
            d = tc.grazing_dip(r)
            want = (f"SHOBS-P: grazing fit; dip as observed {d[0] * 100:.2f} +/- {d[1] * 100:.2f} % (the Depth result is "
                    "(Rp/R*)^2, poorly constrained)")
            self.assertEqual(notes.count(want), 1)
            self.assertLess(notes.index(want), notes.index("SHOBS-P O - C"))
            self.assertTrue(want.isascii())
        text = tc.aavso_exoplanet_report(r, dict(tp._file_meta(), notes=notes))
        back = tc.parse_exoplanet_report(text)
        self.assertIn(want, back["header"]["NOTES"])
        self.assertIn("Depth", back["results"])
        ordinary = dict(r, best=dict(r["best"], b=0.2, k=0.1))
        tp.result = ordinary
        self.assertNotIn("dip as observed", tp._file_meta()["notes"])
        self.assertEqual(tc.grazing_note(None), "")

    def test_a_refitted_report_gives_one_fit(self):
        r = fitted()
        tp, _rows = self.table(r)
        flip = "SHOBS-P: meridian flip at BJD_TDB 2461404.60000; baseline step -1.45+/-0.05% (kept, dBIC 629)"
        data = "Mono | SHOBS-P processing bin 1 (mono) | my own words, grazing fit; or not | SHOBS-P: trimmed 3 frames"
        tp.meta_for_files = {"notes": data + " | " + flip, "filter": "CV"}
        first = tp._file_meta()["notes"]
        self.assertEqual(first.count("dip as observed"), 1)
        tp.report = {"header": {"NOTES": first, "SOFTWARE": "SHOBS-P 2.4.0"}, "planet": {}, "results": {}}
        self.addCleanup(setattr, tp, "report", None)
        tp.meta_for_files = {"notes": first, "filter": "CV", "from_report": True}
        tp.result = dict(r, summary=dict(r["summary"], dip=(0.0150, 0.0011)))
        again = tp._file_meta()["notes"]
        self.assertIn("dip as observed 1.50 +/- 0.11 %", again)
        for words in ("dip as observed", "SHOBS-P O - C", "ERR is each point's measured error"):
            self.assertEqual(again.count(words), 1, words)
        # the data's notes, and the time (only) of a flip this fit does not restate
        self.assertTrue(again.startswith(data + " | SHOBS-P: meridian flip at BJD_TDB 2461404.60000 | "), again)
        self.assertNotIn("baseline step", again)
        tp.result = dict(tp.result, verdict=dict(r["verdict"], state="none", detected=False))
        flat = tp._file_meta()["notes"]
        self.assertNotIn("dip as observed", flat)
        self.assertNotIn("SHOBS-P O - C", flat)
        self.assertEqual(flat.count("SHOBS-P verdict NO TRANSIT MEASURED"), 1)
        tp.meta_for_files = {"notes": flat, "filter": "CV"}
        self.assertEqual(tp._file_meta()["notes"].count("SHOBS-P verdict"), 1)
        new = ["SHOBS-P: meridian flip at BJD_TDB 2461404.6; x"]
        self.assertEqual(tu.notes_without_old_fit("a | " + flip, new), "a")
        self.assertEqual(tu.notes_without_old_fit(
            "SHOBS-P: b is limited by its prior range: its MCMC samples pile up against 1.1, so the error bar is not a "
            "measurement. | SHOBS-P settings: r 26.9 px (bin 1); detrend airmass; Gain 0.243 e-/ADU (header EGAIN) | "
            "shobs-p verdict on my scope: good", []),
            "SHOBS-P settings: r 26.9 px (bin 1); Gain 0.243 e-/ADU (header EGAIN) | shobs-p verdict on my scope: good")

        self.assertEqual(tu.notes_without_old_fit("SHOBS-P settings: detrend none; Gain 1", []), "SHOBS-P settings: Gain 1")

    def test_note_forms(self):
        r = {"best": {"b": 0.87, "k": 0.17}, "summary": {"depth": (0.0289, 0.0012), "dip": (0.024, 0.001)}}
        self.assertEqual(tc.grazing_note(r), "SHOBS-P: grazing fit; dip as observed 2.40 +/- 0.10 % (the Depth result is "
                                             "(Rp/R*)^2)")
        r = {"best": {"b": 0.80, "k": 0.14}, "summary": {"b": (0.8, 0.2), "depth": (0.0196, 0.14), "dip": (0.014, 0.001)}}
        self.assertIn("near-grazing fit; dip as observed 1.40", tc.grazing_note(r))
        r["verdict"] = {"state": "none"}
        self.assertEqual(tc.grazing_note(r), "")

    def test_ordinary(self):
        r = fitted()
        r.update(best=dict(r["best"], b=0.2, k=0.1), tc_pred_err=0.0077, eph_err_known=True)
        _tp, rows = self.table(r)
        by = {x[0]: x for x in rows}
        self.assertIn(tu.DEPTH_ROW, by)
        self.assertNotIn(tu.DIP_ROW, by)
        self.assertNotIn("poorly", by[tu.DEPTH_ROW][1])
        self.assertTrue(by["Tc (BJD_TDB)"][3].endswith(" ± 0.00770"))
        self.assertEqual(by["O − C (min)"][3], "0 ± 11.09 (ephemeris)")


@unittest.skipUnless(D.HAVE_TK, "needs a display")
class TestNeb(D.Case):
    def open(self, planet=LOOKUP, r=None):
        app = self.app
        d = 1 / 3600.0

        def star(label, dy, mag, x):
            return (x, 100.0, {"label": label, "ra": 77.0, "dec": 66.5 + dy * d, "mag": mag})
        app.chart_placed = [star("Gaia DR4 482699421508994560", 0, 12.3, 50.0),
                            star("Gaia DR4 482699765106360064", 60, 15.0, 100.0),
                            star("Gaia DR4 482671590122064000", 63, 15.3, 108.0)]
        app.watch_list = [{"name": "Gaia DR4 482699765106360064", "ra": 77.0, "dec": 66.5 + 60 * d}]
        self.addCleanup(setattr, app, "watch_list", [])
        self.addCleanup(setattr, app, "chart_placed", [])
        app.radius.set(8.5)
        page = mock.Mock(report=None, result=r or fitted())
        page.current_planet.return_value = planet
        with mock.patch.object(app, "target_radec_deg", return_value=(77.0, 66.5)), \
                mock.patch.object(app, "_arcsec_per_px", return_value=0.66), \
                mock.patch.object(tu.NebWindow, "_measure", return_value=(0.008, 0.005)):
            w = tu.NebWindow(app, page)
        self.addCleanup(w.win.destroy)
        for _ in range(5):
            w.win.update()
        return w

    def test_verdicts_fit_their_column_and_scroll_when_narrow(self):
        from tkinter import font as tkfont, ttk
        w = self.open()
        body = tkfont.Font(w.tree, font=ttk.Style(w.tree).lookup("Treeview", "font") or "TkDefaultFont")
        longest = max(body.measure(r[6]) for r in w.rows)
        self.assertIn("its light is in", " ".join(r[6] for r in w.rows))
        self.assertGreaterEqual(int(w.tree.column("verdict", "width")), longest)
        w.win.geometry("900x500")
        for _ in range(5):
            w.win.update()
        self.assertTrue(w.xscroll.winfo_ismapped())
        self.assertGreaterEqual(int(w.tree.column("verdict", "width")), longest)
        w.tree.xview_moveto(1.0)
        w.win.update()
        self.assertAlmostEqual(w.tree.xview()[1], 1.0)
        w.win.geometry("2400x500")
        for _ in range(5):
            w.win.update()
        self.assertFalse(w.xscroll.winfo_ismapped())

    def test_the_target_line_gives_the_dip(self):
        r = fitted()
        dip, err = tc.grazing_dip(r)
        text = self.open(r=r).summary.get()
        self.assertIn(f"the target itself shows a {dip * 100:.2f} ± {err * 100:.2f}% dip ({dip / err:.0f}σ)", text)
        self.assertIn("poorly constrained", text)
        self.assertGreater(dip / err, 5)

    def test_signal_to_explain(self):
        self.assertAlmostEqual(self.open().depth, 0.09402 ** 2)   # the published one, when there is one
        r = fitted()
        self.assertAlmostEqual(self.open(planet={"name": "x", "period": 3.0}, r=r).depth, tc.grazing_dip(r)[0])


if __name__ == "__main__":
    unittest.main()
