"""2.4.0 step 9b nits (John, 4 Dec 2026, re-run of the GSC 03308-00462 30 Nov night):

1. the night table's Flip/re-center step column fits its text ('re-center -0.001 (check, within its noise)' was cut
   off at 130 px);
2. 'One night: the night-to-night spread needs more nights.' is a plain note, not a ⚠ (every one-night run says it);
3. no 'Nights on both pier sides' caution for a single night (one night with a flip was counted as two nights).
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

try:
    import tkinter
    tkinter.Tk().destroy()
    HAVE_TK = True
except Exception:
    HAVE_TK = False


def _obs(k, night="JD2461375", mag=12.14):
    import photometry_core as core
    return core.Obs(jd=float(night[2:]) + 0.6 + k * 0.002, mag=mag, merr=0.003, cmag=11.2, kmag=12.26, airmass=1.1,
                    path=f"Light_{night}_{k:04d}.fit", exptime=180.0, flux_var=1.0, flux_comp=1.0, night=night)


def _src():
    with open(os.path.join(os.path.dirname(HERE), "clearv_app.py"), encoding="utf-8") as f:
        return f.read()


class TestSource(unittest.TestCase):
    def test_one_night_line_is_not_a_caution(self):
        s = _src()
        self.assertNotIn('cautions.append("One night: the night-to-night spread needs more nights.")', s)
        self.assertIn('plain_notes = ["One night: the night-to-night spread needs more nights."] if len(nights) == 1',
                      s)

    def test_flip_column_is_fitted(self):
        self.assertIn('self._fit_night_column("flip", [str(r.get("flip", "")) for r in rows])', _src())


@unittest.skipUnless(HAVE_TK, "needs a display")
class TestWithApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import clearv_app as ca
        ca.LOG_FILE = os.path.join(tempfile.gettempdir(), "shobs_p_test_240_9b_nits.log")
        cls.ca = ca
        cls.app = ca.App()
        cls.app.update()
        cls.patches = [mock.patch.object(ca.messagebox, n, return_value=True)
                       for n in ("showwarning", "showinfo", "showerror", "askyesno")]
        for p in cls.patches:
            p.start()

    @classmethod
    def tearDownClass(cls):
        for p in cls.patches:
            p.stop()
        cls.app.destroy()

    def _row(self, night, flip=""):
        r = {c: "—" for c, _l, _w in self.app.SUMMARY_COLUMNS}
        r.update(night=night, value=12.143, err=0.003, flip=flip)
        return r

    def test_plain_note_and_flip_width(self):
        app = self.app
        long = "re-center -0.001 (check, within its noise)"
        try:
            app._fill_summary(["s"], ["—"], ["c"], [self._row("JD2461375", long)], [],
                              ["One night: the night-to-night spread needs more nights."])
            app.update()
            self.assertEqual(app.caution_text.get(), "")
            self.assertEqual(app.caution_label.winfo_manager(), "")
            self.assertIn("One night", app.note_text.get())
            self.assertNotIn("⚠", app.note_text.get())
            self.assertEqual(app.note_label.winfo_manager(), "pack")
            self.assertIn("One night: the night-to-night spread needs more nights.",
                          app._summary_snapshot["notes"])
            from tkinter import font as tkfont
            import photometry_core as core
            need = tkfont.Font(app.night_table, font=(core.UI_FONT, 10)).measure(long)
            self.assertGreaterEqual(int(app.night_table.column("flip", "width")), need)
        finally:
            app._fill_summary(["—"], ["—"], ["—"], [], [])
        self.assertEqual(app.note_text.get(), "")

    def test_no_pier_caution_for_one_night(self):
        app = self.app
        side_offs = {"ref": "31°", "offsets": {"31°": 0.0, "210°": -0.01}, "how": {"31°": "", "210°": "same night"},
                     "counts": {"31°": 72, "210°": 1}, "nights": {"31°": 1, "210°": 1}}
        pier = {"JD2461375": {"source": "rotator", "before": "210°", "after": "31°"}}
        old = (app.pier_segments.get(), app.norm_segments.get())
        try:
            app.pier_segments.set(False)
            app.norm_segments.set(False)
            out = app._pier_cautions(side_offs, pier, ["JD2461375"])
            self.assertFalse([c for c in out if c.startswith("Nights on both pier sides")], out)
            # two nights on different sides still get it
            side_offs2 = dict(side_offs, nights={"31°": 1, "210°": 1}, counts={"31°": 70, "210°": 60})
            pier2 = {"JD1": {"source": "rotator", "before": "210°"}, "JD2": {"source": "rotator", "before": "31°"}}
            out2 = app._pier_cautions(side_offs2, pier2, ["JD1", "JD2"])
            self.assertTrue([c for c in out2 if c.startswith("Nights on both pier sides")], out2)
        finally:
            app.pier_segments.set(old[0])
            app.norm_segments.set(old[1])

    def _draw_real(self, nights):
        app = self.app
        app.mode_key = "variables"
        rng = np.random.default_rng(9)
        app.observations = [_obs(k, night=n, mag=12.14 + rng.normal(0, 0.003)) for n in nights for k in range(40)]
        for var in (app.norm_segments, app.pier_segments, app.align_flip):
            var.set(False)
        app.draw_output()
        app.update()

    def test_draw_output_one_night_is_a_plain_note(self):
        app = self.app
        old = app.observations
        try:
            self._draw_real(["JD2461375"])
            self.assertIn("One night: the night-to-night spread needs more nights.", app.note_text.get())
            self.assertNotIn("One night", app.caution_text.get())
            self.assertIn("One night: the night-to-night spread needs more nights.", app._summary_snapshot["notes"])
            self.assertFalse(any("One night" in c for c in app._summary_snapshot["cautions"]))
            # order under the table: note above caution when both show
            app.caution_text.set("a caution")
            app.update()
            slaves = app.note_label.master.pack_slaves()
            self.assertLess(slaves.index(app.note_label), slaves.index(app.caution_label))
            app.caution_text.set("")
            # Save plot PNG: the note drawn as a note (gray), not among the red cautions
            out = os.path.join(tempfile.gettempdir(), "shobs_9b_nits.png")
            app._save_png_with_header(out)
            self.assertTrue(any("One night" in ln for ln in app._png_note_lines))
            self.assertFalse(any("One night" in ln for ln in app._png_caution_lines))
            self._draw_real(["JD2461374", "JD2461375"])
            self.assertNotIn("One night", app.note_text.get() + app.caution_text.get())
            os.remove(out)
        finally:
            app.observations = old
            app._fill_summary(["—"], ["—"], ["—"], [], [])

    def test_sideways_bar_only_when_columns_overflow(self):
        app = self.app
        bar = app.night_xscroll
        geo = app.geometry()
        long = "flip +0.012 (check, within its noise) · re-center -0.001 (check, within its noise) · re-center +0.003"
        try:
            app._fill_summary(["—"], ["—"], ["—"], [], [])
            app.update()
            self.assertEqual(bar.winfo_manager(), "")          # empty table: no bar, whatever the width
            app.geometry("1100x760")
            app.spread_text.set("Spread of nightly means 0.0100 mag")
            app._fill_summary(["s"], ["—"], ["c"], [self._row("JD2461375", long), self._row("JD2461376")], [])
            app.update()
            app._night_xscroll_set(*app.night_table.xview())   # the real table, wired through its xview
            self.assertEqual(bar.winfo_manager(), "pack")
            slaves = bar.master.pack_slaves()
            self.assertLess(slaves.index(bar), slaves.index(app.spread_label))
            app.night_table.xview_moveto(0.5)
            app._fill_summary(["s"], ["—"], ["c"], [self._row("JD2461377", long)], [])   # another set of nights
            app.update()
            self.assertEqual(float(app.night_table.xview()[0]), 0.0)
            app._fill_summary(["—"], ["—"], ["—"], [], [])
            app.update()
            self.assertEqual(bar.winfo_manager(), "")
        finally:
            app.geometry(geo)
            app.spread_text.set("")
            app._fill_summary(["—"], ["—"], ["—"], [], [])

    def test_a_solve_for_a_dropped_image_is_not_used(self):
        """9b+data re-check (John 4 Dec): Close series re-solved the old image for the other Gaia release, the 30 Nov
        lights were opened meanwhile, and the late result crashed on self.preview None."""
        app = self.app
        old = (app.preview, getattr(app, "_preview_token", 0), list(getattr(app, "chart_placed", []) or []))
        logged = []
        try:
            app.preview = None
            with mock.patch.object(app, "log", side_effect=lambda m, *a, **k: logged.append(m)):
                app._label_done("Gaia DR4", "", [], [], {"hits": 9, "placed": []}, [], "V", None, None,
                                getattr(app, "_preview_token", 0))
            self.assertTrue(any("finished after the image changed" in m for m in logged), logged)
            app.preview = np.zeros((20, 30))
            app._preview_token = getattr(app, "_preview_token", 0) + 1   # another image since the solve started
            logged.clear()
            with mock.patch.object(app, "log", side_effect=lambda m, *a, **k: logged.append(m)):
                app._label_done("Gaia DR4", "", [], [], {"hits": 9, "placed": []}, [], "V", None, None,
                                app._preview_token - 1)
            self.assertTrue(any("finished after the image changed" in m for m in logged), logged)
            self.assertEqual(old[2], list(getattr(app, "chart_placed", []) or []))   # nothing placed from it
        finally:
            app.preview, app._preview_token = old[0], old[1]

    def test_folder_boxes_greyed_while_a_job_runs(self):
        """Review S3: the Frames rows (box, Browse, Master file…, ✕) are grayed while a job holds the run lock, and
        dropping the image bumps the image token."""
        app = self.app
        entries = list(app._folder_entries)
        self.assertEqual(len(entries), 5)   # Bias, Dark, Dark flats, Flat, Lights (Output stays live, N3)
        self.assertTrue(all(app.gates.is_gated(e) for e in entries))
        old = app.busy
        try:
            app.busy = True
            app.gates.refresh()
            self.assertTrue(all(e.instate(["disabled"]) for e in entries))
            app.busy = False
            app.gates.refresh()
            self.assertFalse(any(e.instate(["disabled"]) for e in entries))
        finally:
            app.busy = old
            app.gates.refresh()
        before = getattr(app, "_preview_token", 0)
        app._folders_changed()
        self.assertEqual(getattr(app, "_preview_token", 0), before + 1)

    def test_no_auto_save_into_an_older_series(self):
        """John 4 Dec ('no auto save yet'): the 2.4.0 build auto-saved his 2.3.6 GSC record series after a re-run."""
        app = self.app
        d = tempfile.mkdtemp()
        path = os.path.join(d, "old.cvseries")
        with open(path, "w", encoding="utf-8") as f:
            f.write("ORIGINAL")
        old = (app.series_path, getattr(app, "_series_made_by", ""), getattr(app, "_explicit_save", False))
        old_obs = app.observations
        try:
            app.series_path, app._series_made_by, app._explicit_save = path, "2.3.6", False
            self.assertIsNone(app._write_series(path, ask=False))
            self.assertEqual(app._last_write_older, "2.3.6")
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), "ORIGINAL")
            self.assertIn("2.3.6", app._save_series_words(ask=False))
            app.observations = old_obs or [object()]
            self.assertTrue(app.series_unsaved())          # review M2: a refused write makes the series unsaved
            app.observations = old_obs
            app._series_made_by = "2.5.0"                  # a newer version's series is not written either
            self.assertIsNone(app._write_series(path, ask=False))
            app._series_made_by = self.ca.APP_VERSION          # a series this version wrote: no guard
            meta = {"app_version": "2.3.6"}
            app._apply_meta_values(dict(app._meta(), **meta))
            self.assertEqual(app._series_made_by, "2.3.6")
            app._clear_series_state()
            self.assertEqual(app._series_made_by, "")
        finally:
            app.series_path, app._series_made_by, app._explicit_save = old
            app.observations = old_obs
            app._older_pending = False

    def test_pier_note_plain_when_the_star_varies(self):
        app = self.app
        side_offs = {"ref": "31°", "offsets": {"31°": 0.0, "210°": -0.01}, "how": {"31°": "", "210°": "x"},
                     "counts": {"31°": 300, "210°": 250}, "nights": {"31°": 3, "210°": 3}}
        pier = {f"JD{i}": {"source": "rotator", "before": "31°" if i % 2 else "210°"} for i in range(6)}
        old = (app.pier_segments.get(), app.norm_segments.get())
        try:
            app.pier_segments.set(False)
            app.norm_segments.set(False)
            plain = []
            with mock.patch.object(app, "_varies_within_night", return_value="period 0.1491 d against 4.7 h nights"):
                out = app._pier_cautions(side_offs, pier, list(pier), plain)
            self.assertFalse([c for c in out if "both pier sides" in c], out)
            self.assertTrue([c for c in plain if "both pier sides" in c], plain)
            with mock.patch.object(app, "_varies_within_night", return_value=""):
                out = app._pier_cautions(side_offs, pier, list(pier), [])
            self.assertTrue([c for c in out if "both pier sides" in c], out)   # a real offset keeps its ⚠
        finally:
            app.pier_segments.set(old[0])
            app.norm_segments.set(old[1])


if __name__ == "__main__":
    unittest.main()
