"""Transits mode (2.1): the Transit fit page, the nearby-eclipsing-binary check, and the
ExoFOP package. Built by the App in clearv_app.py; everything here reaches the App through `app`."""
from __future__ import annotations

import shobs_data_link as data_link   # 2.4.0 step 9 (SHOBS-DATA M6)
import csv
import hashlib
import io
import math
import os
import re
import shutil
import sys
import threading
import time
import traceback
from tkinter import BOTH, END, LEFT, RIGHT, W, X, BooleanVar, DoubleVar, StringVar, Text, Toplevel, \
    filedialog, messagebox, ttk

import numpy as np

import photometry_core as core
import fit_process  # 2.4.0 cleanup (#118)
import transit_core as tc
import transit_posterior as tpost   # 2.2.19 (#31)
import site_time   # 2.2.21 (#22): local times in the site's time zone
import page_scroll   # 2.4.0 fit-in F1c (#109)
import gate   # 2.4.0 fit-in F2 (#79 item 6)
from group_rows import LABEL_WIDTH, GroupRows   # 2.4.0 (#98): the Output pages' function groups
from transit_outlier_ui import OutlierMixin   # 2.4.0 fit-in F3 (#117): single-point outliers

try:
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
    from matplotlib.figure import Figure
except ImportError:
    FigureCanvasTkAgg = None
    Figure = None

MCMC_CHOICES = {"Quick (1,500 steps)": 1500, "Standard (3,000 steps)": 3000, "Thorough (8,000 steps)": 8000}
GREEN = "#0b6e4f"
# 2.3.5 (m791): a chosen comp missing in at least this share of the night's frames is named before the fit.
PART_TIME_MIN_SHARE = 0.05
PINK = "#c2185b"



def _app_module(app):
    """2.4.0 (#35): the window's own module (clearv_app, or __main__ when SHOBS-P was started as a script), for its
    shared helpers, without importing a second copy of it."""
    return sys.modules[type(app).__module__]

def fit_to_content(win, min_w: int = 480, min_h: int = 320) -> None:
    """2.2.2: open a pop-up at the size its contents ask for, no bigger than 90% of the screen (as in clearv_app)."""
    try:
        win.update_idletasks()
        sw, sh = int(win.winfo_screenwidth()), int(win.winfo_screenheight())
        w = min(max(int(win.winfo_reqwidth()), min_w), int(0.9 * sw))
        h = min(max(int(win.winfo_reqheight()), min_h), int(0.9 * sh))
        win.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 3)}")
        win.minsize(min(w, 420), min(h, 280))
    except Exception:
        pass


def col_width(widget, label: str, width: int) -> int:
    try:
        from tkinter import font as tkfont
        heading = tkfont.Font(widget, font=(core.UI_FONT, 10, "bold"))
        scale = max(float(widget.tk.call("tk", "scaling")) / 1.3333, 1.0)
        return int(max(width * scale, heading.measure(label) + 30))
    except Exception:
        return width


def _col(tree, col, label, width, stretch=False):
    tree.heading(col, text=label, anchor=W)
    cw = col_width(tree, label, width)
    tree.column(col, width=cw, minwidth=cw, anchor=W, stretch=stretch)


def planet_summary(p: dict | None) -> str:
    if not p or not p.get("period"):
        return "No planet yet: enter one on the Input page (Planet, Lookup) or open an exoplanet report."
    parts = [p.get("name") or "planet", f"P {p['period']:.6f} d"]
    if p.get("t14"):
        parts.append(f"T14 {p['t14'] * 24:.2f} h")
    depth, _label = tc.published_depth(p)     # 2.2.13: (Rp/R*)² when Rp/R* is known
    if depth:
        parts.append(f"depth {depth * 100:.2f}%")
    if p.get("k"):
        parts.append(f"Rp/R* {p['k']:.4f}")
    if p.get("a_rs"):
        parts.append(f"a/R* {p['a_rs']:.2f}")
    if p.get("b") is not None:
        parts.append(f"b {p['b']:.2f}")
    if p.get("source"):
        # 2.4.0 (John 30 Dec): values typed over the lookup's are named, so the catalog is not credited with them
        typed = tc.typed_words(p)
        parts.append(f"({p['source']}" + (f"; typed on the Input page: {typed}" if typed else "") + ")")
    return "   ".join(parts)



# 2.4.0 (John 30 Dec, TOI-3711.01): the table's depth rows. In a grazing fit the dip as observed leads and the depth row
# is named for what it is.
DEPTH_ROW, AREA_ROW, DIP_ROW = "Depth (%)", "(Rp/R*)² (%)", "Dip as observed (%)"


def dip_words(r) -> str:
    """'dip as observed 1.40 ± 0.08%, ' for a grazing fit's one-line results, else ''."""
    d = tc.grazing_dip(r)
    return f"dip as observed {d[0] * 100:.2f} ± {d[1] * 100:.2f}%, " if d else ""


def fit_legend(r) -> str:
    """The fit's line in the plot's legend: its size and depth; a grazing fit's dip as observed first."""
    s = r["summary"]
    size = f"Rp/R* {s['k'][0]:.3f} ± {s['k'][1]:.3f}"
    d = tc.grazing_dip(r)
    if not d:
        return f"SHOBS-P: {size}, depth {s['depth'][0] * 100:.2f}%"
    return (f"SHOBS-P: dip as observed {d[0] * 100:.2f} ± {d[1] * 100:.2f}% ({tc.grazing_word(r)})\n"
            f"{size}, (Rp/R*)² {s['depth'][0] * 100:.2f}%" + (", poorly constrained" if tc.area_poor(r) else ""))


def quality_text(r, plot_bin_min=None) -> str:
    """2.2.14 (GitHub #5): "Fit rms 0.48% per point · 0.21% per 10-min bin · 68 points · β 1.12 · χ²ν 1.05".
    2.4.0 (#125): the 10-min figure says what it rests on and the plot's own bin width (tc.rms_bin10_words)."""
    if not r or r.get("rms") is None:
        return ""
    parts = [f"Fit rms {r['rms'] * 100:.3f}% per point"]
    if r.get("rms_bin10") is not None:
        parts.append(tc.rms_bin10_words(r, plot_bin_min))
    if r.get("n_points") is not None:
        parts.append(f"{r['n_points']} points")
    if r.get("beta") is not None:
        parts.append(f"red-noise β {r['beta']:.2f}")
    if r.get("rchi2") is not None:
        parts.append(f"χ²ν {r['rchi2']:.2f} (raw errors)")
    return " · ".join(parts)


def flagged_label(frames) -> str:
    """2.2.13 / Fable P240-14 / 2.4.0 (#146): the words for the night's put-back-able flagged frames: 'cloud',
    'cloud or smeared', 'sky ring cut', 'cloud or sky ring cut', …"""
    words = set()
    for o in frames:
        words |= set(str(getattr(o, "flag", "") or "").split())
    parts = []
    if words & {"cloud", "cloudedge", core.HAZE_FLAG, core.SMEAR_FLAG}:
        parts.append("cloud or smeared" if core.SMEAR_FLAG in words else "cloud")
    if core.RING_CUT_FLAG in words:
        parts.append(core.RING_CUT_LABEL)
    return " or ".join(parts) or "flagged"


PUTBACK_FLAGS = frozenset({"cloud", "cloudedge", core.HAZE_FLAG, core.SMEAR_FLAG, core.RING_CUT_FLAG})


def putback_frames(observations, night: str, used: set) -> list:
    """The night's frames the fit leaves out that Refit with flagged frames can put back: flagged only cloud, cloud
    edge, haze, smeared (2.2.14 items 10, 18) or, 2.4.0 (#146), sky ring cut. used: id()s of the frames in the fit."""
    return [o for o in observations if o.night == night and id(o) not in used and math.isfinite(o.mag)
            and o.flag and set(o.flag.split()) <= PUTBACK_FLAGS]


def mark_ring_cut_in_fit(result: dict, meta: dict) -> None:
    """2.4.0 (#146, Fable R1 m2): frames flagged 'sky ring cut' that are IN the fit as they are (Leave flagged points
    out unticked): result["ring_cut_in_fit"] (ring_cut_info of those the fit kept, matched by time) and a caution."""
    rin = (meta or {}).get("ring_cut_in_fit")
    if not rin:
        return
    tt = np.asarray(result.get("t", []), dtype=float)
    keep = [o for o, t0 in zip(rin["obs"], rin["t"]) if tt.size and float(np.min(np.abs(tt - t0))) < 1e-7]
    info = ring_cut_info(keep)
    if info:
        result["ring_cut_in_fit"] = info
        result.setdefault("flags", []).append(("warn", tc.ring_cut_in_fit_note(info)))


def ring_cut_info(frames) -> dict | None:
    """2.4.0 (#146): the frames flagged because the target's sky ring runs past the frame edge: {"n", "frames": [frame
    labels in time order], "min_on": the smallest share of the ring on a frame (NaN if not recorded)}, or None."""
    cut = sorted((o for o in frames if core.RING_CUT_FLAG in str(getattr(o, "flag", "") or "").split()),
                 key=lambda o: o.jd)
    if not cut:
        return None
    shares = [float(getattr(o, "ring_on", float("nan"))) for o in cut]
    shares = [v for v in shares if math.isfinite(v)]
    paths = [str(getattr(o, "path", "") or "") for o in cut]
    try:   # Fable R1 m7, N13: the labels and ranges the run's Log uses
        labels = core.frame_labels_for(paths) if all(paths) else [f"JD {o.jd:.5f}" for o in cut]
    except Exception:
        labels = [os.path.basename(p_) for p_ in paths]
    return {"n": len(cut), "frames": labels, "text": core.frame_ranges_text(labels),
            "min_on": min(shares) if shares else float("nan")}


def detrend_step_words(done, total, label=None, sub=None) -> str:
    """2.4.0 fit-in F2 (banked nit 9): Auto's step in words: "reference fit (before 1 of 6)", "trying airmass + time
    slope (3 of 6)", "trying airmass (3 of 6, with the flip step)"; "2 of 6" when the step has no name."""
    done, total = int(done), int(total)
    if label == "reference fit" or (label is None and done == 0):
        return f"reference fit (before 1 of {total})"
    if not label:
        return f"{done} of {total}"
    if label == "none":
        label = "no detrend"
    return f"trying {label} ({done} of {total}" + (f", {sub}" if sub else "") + ")"


def fit_progress_words(phase, done, total, label=None, sub=None) -> str:
    """2.2.20 (item 3): the transit fit's busy-bar words: "Fitting the transit: MCMC burn-in… 600 of 1,000", then
    "Fitting the transit: MCMC step… 1,200 of 3,000" (the second count matches the MCMC menu, 2.2.12).
    2.4.0 (#103): first, with Auto, "Fitting the transit: choosing the detrend… 2 of 6". 2.4.0 fit-in F2 (banked
    nit 9): with the choice named, and the flip night's second fit: "…choosing the detrend… trying airmass (3 of 6,
    with the flip step)"."""
    if phase == "detrend":
        return f"Fitting the transit: choosing the detrend… {detrend_step_words(done, total, label, sub)}"
    if phase == "prayer":   # 2.4.0 (#62)
        return "Fitting the transit: prayer-bead check of the errors…"
    return f"Fitting the transit: MCMC {'burn-in' if phase == 'burn-in' else 'step'}… {int(done):,} of {int(total):,}"

# 2.4.0 (#98): the Fit button's words; the second while a Points or Corrections setting differs from the shown fit's.
FIT_TEXT = "Fit transit"
REFIT_TEXT = "Refit (settings changed)"
STALE_GRAY = "#9aa7b0"
# 2.4.0 (#96): why Detrend airmass is greyed out.
NO_AIRMASS_SITE = "no airmass: site not set"
NO_AIRMASS_DATA = "no airmass in these data"
# review: the site is set now but the night's points carry no airmass: the photometry ran before the site was typed
NO_AIRMASS_RERUN = "no airmass in these data (run photometry again with the site set)"
# 2.4.0 fit-in F2 (#79 item 6): why a Transit fit page button is greyed (its hover tooltip)
FIT_FIRST = "Fit a transit first (Fit transit, above the plot)."
COMP_CHECK_RUNNING = "The comps are being checked (a few seconds)."
CSV_NEEDS = "Run photometry or open an exoplanet report, and fit a transit first."
CORNER_NEEDS = "Fit a transit first: the corner plot shows that fit's MCMC samples."
TRIM_TYPE_FIRST = ("Type a From and/or To time (the site's local time, HHMM or HH:MM, or BJD_TDB), or drag across "
                   "the plot.")
FIT_RUNNING = "Fitting the transit… the busy bar at the lower left names each step."
EPH_WAIT = "Fit transit: waiting for the ephemeris…"
# 2.4.0 fit-in F2 review (S2, S3): a queued Fit transit (m787) belongs to the report and planet it was pressed for
FIT_CALLED_OFF = "Fit transit called off (it was waiting for the ephemeris)."


# 2.4.0 fit-in F4 (m811): a JD_UTC report whose star could not be placed (the lookup from its planet found nothing)
JD_UTC_WHAT_TO_DO = ("Enter the star on the Input page (Look up, or type RA/Dec) and open the report again to have "
                     "them converted.")
JD_UTC_LOOKING = ("The report's times are JD_UTC: SHOBS-P is looking up its star's position to convert them to "
                  "BJD_TDB…")
JD_UTC_NOT_CONVERTED = ("⚠ The report's times are JD_UTC, not BJD_TDB, and the star's position is not known: Tc is in "
                        "JD_UTC, up to about 9½ min from BJD_TDB, with no usable O − C. " + JD_UTC_WHAT_TO_DO)


# 2.4.0 fit-in F4 (m812): a report in a time system SHOBS-P does not convert (it converts HJD_UTC and JD_UTC)
TIMES_NOT_CONVERTED = ("⚠ The report's times are {dt}, which SHOBS-P does not convert (it converts HJD_UTC and JD_UTC "
                       "to BJD_TDB): Tc is given in {dt}, as the report has it, and no O − C is stated. Save the "
                       "report again with BJD_TDB times in the program that wrote it.")


# 2.4.0 fit-in F4 (sheet sweep): a save that failed says the way out, in the words of the app's other saves
SAVE_ELSEWHERE = "Save to another folder, or close the program that has the file open."

# 2.4.0 fit-in F4 (#93)
SAVED_PRIORS_BUTTON = "Fit with saved priors…"
SAVED_PRIORS_OFF_BUTTON = "Fit with the current priors"
SAVED_PRIORS_TIP = ("Fits again with the exact priors of an earlier fit, read from its settings file "
                    "(…_settings.txt), fit CSV or fit file: period, T0, a/R*, b, limb darkening. While they are in "
                    "use the button reads “Fit with the current priors”.")
SAVED_PRIORS_NONE = ("{name} holds no fit inputs.\n\nChoose the …_settings.txt that SHOBS-P 2.4.0 or later saved "
                     "beside a report (it has lines that start with “Fit input”), or that fit's …_transit_fit.csv.")
SAVED_PRIORS_OTHER = ("The priors in {name} are for a planet with period {theirs:.6f} d; the planet here has "
                      "{mine:.6f} d.\n\nUse them anyway?")
SAVED_PRIORS_NOTE = ("This fit used the priors saved in {name} (period, T0, a/R*, b, limb darkening), not today's "
                     "looked-up values. “Fit with the current priors” fits with today's.")


def core_ask_no(parent, text: str) -> bool:
    """A Yes/No question whose default is No."""
    return bool(messagebox.askyesno("SHOBS-P", text, parent=parent, default="no"))


UNTICK_BUTTON = "Open Use comps, untick {name}"   # 2.4.0 fit-in F4 (m754)
UNTICK_TIP = ("Opens Use comps… with this comp unticked: leaving it out moves the depth or Tc by more than the "
              "statistical error. Nothing changes until you press Apply there.")


def _gate(app, widget, why=None, tip=None, busy=True):
    """2.4.0 fit-in F2 (#79 item 6): App.gate (gray until it can work, the reason on hover); a stand-in app without
    gates (tests) leaves the widget as it is."""
    g = getattr(app, "gate", None)
    if callable(g) and getattr(app, "gates", None) is not None:
        try:
            return g(widget, why, tip=tip, busy=busy)
        except Exception:
            pass
    return widget


def _refresh_gates(app):
    gates = getattr(app, "gates", None)
    if gates is not None:
        try:
            gates.refresh()
        except Exception:
            pass


class TransitPage(OutlierMixin):   # 2.4.0 fit-in F3 (#117): OutlierMixin = transit_outlier_ui.py
    """Output page in Transits mode."""

    def __init__(self, app, parent):
        self.app = app
        self.result = None
        self.report = None          # a loaded AAVSO exoplanet report (EXOTIC), when that is the source
        self.source_night = None
        self.meta_for_files = {}
        # 2.4.0 fit-in F1c (#109): the page scrolls when the window is shorter than it needs (a large Text size)
        self.frame = page_scroll.PageScroll(parent)
        card = ttk.Frame(self.frame.body, style="Card.TFrame", padding=12)
        card.pack(fill=BOTH, expand=True)
        ttk.Label(card, text="Output – Transit fit", font=(core.UI_FONT, 16, "bold"), style="Card.TLabel").pack(anchor=W)
        self.planet_text = StringVar(value=planet_summary(None))
        planet_label = ttk.Label(card, textvariable=self.planet_text, style="Hint.TLabel", wraplength=700, justify=LEFT)
        planet_label.pack(anchor=W, fill=X, pady=(2, 3))   # step 1 review: tighter, for the plot's height
        # Wrap to the window, never wider: a long fixed wrap made the page wider than some screens (2.2).
        card.bind("<Configure>", lambda e: planet_label.configure(wraplength=max(e.width - 40, 300)), add="+")
        self._fit_signature = None        # the data the shown fit was made from
        self._auto_tried = None           # the data an automatic fit was last started for

        # 2.4.0 (#98): the controls in function groups, one labelled row per group, the same groups in the same order
        # as on the Variables Output page (group_rows): Data, Points, Corrections, Fit, Comps, Analysis, View. Only
        # Fit transit is green up here; the save buttons stay under the plot.
        groups = GroupRows(card, "transits", tooltip=getattr(app, "_add_tooltip", None))
        groups.frame.pack(fill=X, pady=(0, 2))
        self.groups = groups

        # ---- 1. Data: the night, or an opened report
        g = groups.parent("data")
        night_box = ttk.Frame(g, style="Card.TFrame")
        ttk.Label(night_box, text="Night", style="Card.TLabel").pack(side=LEFT)
        self.night = StringVar()
        # 2.2.7: the box shows "K2-113 b · night of 5–6 Oct 2026"; self.night keeps the JD key behind it.
        self.night_label = StringVar()
        self._night_keys = {}
        self.night_box = ttk.Combobox(night_box, textvariable=self.night_label, width=36, state="readonly")
        self.night_box.pack(side=LEFT, padx=(4, 0))
        self.night_box.bind("<<ComboboxSelected>>", lambda _e: self._night_picked())
        groups.add("data", night_box)
        self.close_report_button = groups.add("data", ttk.Button(g, text="Close report", command=self.close_report),
                                              shown=False)
        self.open_report_button = groups.add("data", ttk.Button(g, text="Open AAVSO exoplanet report (EXOTIC)…",
                                                                command=self.open_report), pad=8)
        # 2.4.0 fit-in F2 (#79 item 6): a new source is not loaded under a running fit or check
        for button in (self.close_report_button, self.open_report_button):
            _gate(app, button, self._job_why, busy=False)
        self.source_text = StringVar(value="")
        groups.add("data", ttk.Label(g, textvariable=self.source_text, style="Hint.TLabel", justify=LEFT), wrap=True)

        # ---- 2. Points: which frames go into the fit
        # 2.2.17 (item 5): leave out a stretch of time and refit (no new reduction, same comps).
        g = groups.parent("points")
        trim_box = ttk.Frame(g, style="Card.TFrame")
        ttk.Label(trim_box, text="Trim", style="Card.TLabel").pack(side=LEFT)
        ttk.Label(trim_box, text="from", style="Card.TLabel").pack(side=LEFT, padx=(6, 2))
        self.trim_from = StringVar(value="")
        from_box = ttk.Entry(trim_box, textvariable=self.trim_from, width=13)
        from_box.pack(side=LEFT)
        ttk.Label(trim_box, text="to", style="Card.TLabel").pack(side=LEFT, padx=(6, 2))
        self.trim_to = StringVar(value="")
        to_box = ttk.Entry(trim_box, textvariable=self.trim_to, width=13)
        to_box.pack(side=LEFT)
        for box in (from_box, to_box):
            try:
                box.bind("<Return>", lambda _e: self.trim_and_refit())
            except Exception:
                pass
        groups.add("points", trim_box, pad=8)
        # 2.4.0 fit-in F2 (#79 item 6): Trim and refit greys, with the reason, while the typed / dragged span cannot
        # be trimmed (nothing typed, a box not understood, no points in it, fewer than 20 left), as Trim does on the
        # Variables Output page; both greyed during a fit or check.
        self.trim_refit_button = groups.add("points", ttk.Button(g, text="Trim and refit",
                                                                 command=self.trim_and_refit))
        self.clear_trim_button = groups.add("points", ttk.Button(g, text="Clear trim", command=self.clear_trim))
        self._trim_cache = None   # (key, t, time map) of the data the Trim reason was worked out on
        for var in (self.trim_from, self.trim_to):
            var.trace_add("write", lambda *_a: self._trim_typed())
        _gate(app, self.trim_refit_button, self._trim_why, busy=False)
        _gate(app, self.clear_trim_button, self._job_why, busy=False)
        # 2.2.13: put the night's cloud-flagged frames back (error bars doubled); shown only when there are some.
        # 2.4.0 (#98): with the other points-in/out controls (it was on the Fit row).
        self.refit_flagged_button = groups.add("points", ttk.Button(
            g, text=f"Refit with flagged frames (errors ×{tc.FLAGGED_ERR_FACTOR:g})",
            command=lambda: self.fit(with_flagged=True)), shown=False)
        _gate(app, self.refit_flagged_button, self._job_why, busy=False)   # 2.4.0 fit-in F2
        # 2.4.0 (#63): frames past the airmass limit, offered for trimming after a fit (shown only then)
        self.trim_airmass_button = groups.add("points", ttk.Button(
            g, text="Trim high airmass", command=self.trim_high_airmass), shown=False)
        _gate(app, self.trim_airmass_button, self._job_why, busy=False)   # 2.4.0 fit-in F2
        self._airmass_offer = None
        self._build_outlier_buttons(g, groups)   # 2.4.0 fit-in F3 (#117): Leave it out and refit / Put it back
        self.trim_text = StringVar(value="")
        groups.add("points", ttk.Label(g, textvariable=self.trim_text, style="Hint.TLabel", justify=LEFT), wrap=True)
        self._trims = []          # [(BJD_TDB from, to)]; ±inf for an open end
        self._drag = None         # the span last dragged across the plot (exact BJD behind the boxes' clock text)
        self._time_map = None     # (BJD_TDB sorted, BJD − JD UTC there, exact?) of the source shown
        self._span = None
        self._update_trim_text()

        # ---- 3. Corrections: trends taken out by the fit
        g = groups.parent("corrections")
        # 2.4.0 (#103): one drop-down, Auto (BIC) by default: every choice is fitted and the lowest BIC wins (the
        # flip step tested inside each). detrend_airmass / detrend_time follow it (read-only mirrors, for the
        # Multi-night window's starting ticks): Auto counts as airmass on, time slope off.
        self.detrend = StringVar(value=tc.DETREND_AUTO_LABEL)
        self.detrend_airmass = BooleanVar(value=True)
        self.detrend_time = BooleanVar(value=False)
        det_box = ttk.Frame(g, style="Card.TFrame")
        ttk.Label(det_box, text="Detrend", style="Card.TLabel").pack(side=LEFT)
        self.detrend_box = ttk.Combobox(det_box, textvariable=self.detrend, values=self._detrend_values(True),
                                        width=22, state="readonly")
        self.detrend_box.pack(side=LEFT, padx=(4, 0))
        self.detrend_box.bind("<<ComboboxSelected>>", lambda _e: self._detrend_clicked())
        groups.add("corrections", det_box, pad=8)
        # 2.4.0 (#96): without airmass the airmass choices leave the list (a chosen one becomes the same without
        # airmass), with the reason beside it; the user's own choice comes back with airmass.
        self._detrend_wanted = tc.DETREND_AUTO_LABEL
        self._airmass_wanted = True       # the user's own choice, put back when the data have airmass again
        self._airmass_off_why = ""
        self.airmass_hint = StringVar(value="")
        self.airmass_hint_label = groups.add("corrections", ttk.Label(g, textvariable=self.airmass_hint,
                                                                      style="Hint.TLabel"), pad=8, shown=False)
        try:
            app._add_tooltip(self.detrend_box, lambda: self._airmass_off_why)
        except Exception:
            pass
        # 2.2.13: a report carries no flip segment: the user can say its largest gap is the meridian flip.
        self.flip_at_gap = BooleanVar(value=False)
        self.flip_at_gap_check = groups.add("corrections", ttk.Checkbutton(
            g, text="meridian flip at the largest gap", variable=self.flip_at_gap), shown=False)
        self._data_extra = {}

        # ---- 4. Fit: the one green button above the plot
        g = groups.parent("fit")
        mcmc_box = ttk.Frame(g, style="Card.TFrame")
        ttk.Label(mcmc_box, text="MCMC", style="Card.TLabel").pack(side=LEFT, padx=(0, 4))
        self.mcmc = StringVar(value="Standard (3,000 steps)")
        ttk.Combobox(mcmc_box, textvariable=self.mcmc, values=list(MCMC_CHOICES), width=22,
                     state="readonly").pack(side=LEFT)
        groups.add("fit", mcmc_box, pad=10)
        self.fit_button = groups.add("fit", ttk.Button(g, text=FIT_TEXT, style="Accent.TButton", command=self.fit),
                                     pad=10)
        # 2.4.0 fit-in F2 (#79 item 6): greyed while a job runs. Not while a report's ephemeris is looked up: a press
        # then waits for it (m787).
        # Fable review S-2: also greyed with no planet (no "Enter the planet first" box after the press)
        _gate(app, self.fit_button, lambda: self._job_why() or ("" if self.current_planet() else NO_PLANET_WHY)
              or self._site_fit_why(), busy=False)
        groups.add("fit", ttk.Button(g, text="Cancel", command=app.cancel_job))
        # 2.4.0 fit-in F4 (#93): fit again with the priors stored in a fit's settings file. While they are in use
        # the button reads "Fit with the current priors" and takes them off again.
        self._saved_priors = None         # {"saved", "file", "key"} while fits of this source use saved priors
        self.saved_priors_button = groups.add("fit", ttk.Button(g, text=SAVED_PRIORS_BUTTON,
                                                                command=self.fit_with_saved_priors), pad=8)
        _gate(app, self.saved_priors_button, self._saved_priors_why, tip=SAVED_PRIORS_TIP, busy=False)
        # 2.4.0 (#98): a Points or Corrections setting changed since the shown fit: the button says so and the fit's
        # numbers go grey until it is pressed. The fit itself still always waits for the button (2.3.2 item 2).
        self._fit_settings = None         # (detrend airmass, time slope, flip at the gap) of the shown fit
        self._stale_shown = False
        for var in (self.detrend, self.flip_at_gap):
            try:
                var.trace_add("write", lambda *_a: self._settings_changed())
            except Exception:
                pass

        # ---- 5. Comps
        # 2.2.17 (item 4): Variable View's comp windows here too; a Use comps change refits the transit.
        g = groups.parent("comps")
        self.comp_health_button = groups.add("comps", ttk.Button(g, text="Comp health…",
                                                                 command=self.open_comp_health))
        self.use_comps_button = groups.add("comps", ttk.Button(g, text="Use comps…", command=self.open_use_comps),
                                           pad=8)
        # 2.4.0 fit-in F2: one mechanism for their state (it was set by hand in _update_comp_buttons)
        for button in (self.comp_health_button, self.use_comps_button):
            _gate(app, button, lambda: self._job_why() or self._comp_windows_ok(), busy=False)
        # 2.4.0 fit-in F4 (m754): shown only when the comp check names ONE comp that drives the spread
        self._comp_driver = ""
        self.untick_button = groups.add("comps", ttk.Button(g, text=UNTICK_BUTTON.format(name="…"),
                                                            command=self.open_use_comps_untick), shown=False)
        _gate(app, self.untick_button, lambda: self._job_why() or self._comp_windows_ok(), tip=UNTICK_TIP,
              busy=False)
        self.comp_hint = StringVar(value="")
        self.comp_hint_label = groups.add("comps", ttk.Label(g, textvariable=self.comp_hint, style="Hint.TLabel",
                                                             justify=LEFT), wrap=True)
        try:
            self.comp_hint.trace_add("write", lambda *_a: self.groups.boxes["comps"].flow())
            self.source_text.trace_add("write", lambda *_a: self.groups.boxes["data"].flow())
            self.trim_text.trace_add("write", lambda *_a: self.groups.boxes["points"].flow())
        except Exception:
            pass

        # ---- 6. More analysis
        g = groups.parent("analysis")
        # 2.3.0 (#52): Tonight's transits and the Transit planner are gone; the NEB check leads the row.
        neb = groups.add("analysis", ttk.Button(g, text="Nearby-binary (NEB) check…",
                                                command=lambda: NebWindow(app, self)))
        # Fable review S-2: greyed until the image is solved (the check lists the labeled stars near the target)
        _gate(app, neb, lambda: self._job_why() or ("" if app.chart_placed else NEB_NEEDS_SOLVE), busy=False)
        # 2.2.19 (#18): several nights of the planet fitted together; timing per epoch and an updated ephemeris.
        self.multinight_button = groups.add("analysis", ttk.Button(g, text="Multi-night…",
                                                                   command=self.open_multinight))
        _gate(app, self.multinight_button, self._job_why, busy=False)   # 2.4.0 fit-in F2
        # 2.2.21 (#44): the open Transits series' nights in the Multi-night window (enabled with 2 or more nights).
        # 2.4.0 (#98): beside Multi-night… (it was in the Results row).
        self.multinight_series_button = groups.add("analysis", ttk.Button(
            g, text="Fit the series' nights…", command=self.open_multinight_series))
        self._series_nights_n = 0
        _gate(app, self.multinight_series_button, lambda: self._job_why() or (
            "" if self._series_nights_n >= 2 else "Needs a Transits series with at least two nights (Multi-night… "
            "beside it takes reports and fit CSVs instead)."), busy=False)
        # 2.4.0 step 6b (#35): optional: how far the result moves over reasonable reduction choices
        self.robust_button = groups.add("analysis", ttk.Button(g, text="Robustness check",
                                                               command=self.robustness_check))
        _gate(app, self.robust_button, self._robust_why, busy=False)   # 2.4.0 fit-in F2 (was set by hand)
        # 2.4.0 (#171, John 31 Dec): the check's results window opens by itself when it is done; this brings it back
        self.robust_table_button = groups.add("analysis", ttk.Button(g, text="Robustness results…",
                                                                     command=self.open_robustness_results))
        _gate(app, self.robust_table_button, self._robust_table_why, busy=False)

        # ---- 7. View only
        g = groups.parent("view")
        # 2.2.19 (#31): credible bands on the plot (on by default). 2.3.0 (John): the corner plot button is now
        # "Save corner plot…" in the Results row, before Save field image….
        self.show_bands = BooleanVar(value=True)
        groups.add("view", ttk.Checkbutton(g, text="credible bands", variable=self.show_bands,
                                           command=lambda: self.draw() if self.result else None), pad=12)
        # 2.3.2 (item 6): the plot's bin width (display only: the fit, beta and the 10-min rms use every frame).
        bins_box = ttk.Frame(g, style="Card.TFrame")
        ttk.Label(bins_box, text="Plot bins", style="Card.TLabel").pack(side=LEFT)
        self.plot_bins = StringVar(value=PLOT_BIN_CHOICES[0])
        bins_combo = ttk.Combobox(bins_box, textvariable=self.plot_bins, values=list(PLOT_BIN_CHOICES), width=7,
                                  state="readonly")
        bins_combo.pack(side=LEFT, padx=(4, 0))
        try:
            bins_combo.bind("<<ComboboxSelected>>", lambda _e: self._plot_bins_changed())
        except Exception:
            pass
        groups.add("view", bins_box)
        self._last_preview = None
        # 2.2.19 (#18 review): the rows wrap like text when the page is narrow (125 % on a 1366-px screen); since
        # 2.4.0 each group row does (group_rows.FlowBox). _row4 is kept as the name of the old tools row's frame.
        self._row4 = groups.parent("comps")
        self._refit_pending = False

        prog = ttk.Frame(card, style="Card.TFrame")
        prog.pack(fill=X, side="bottom", pady=(4, 0))
        self.prog_row = prog
        # 2.2.9: the save buttons sit below the plot in a "Results" row, as on the Variables Output page (John).
        results = ttk.Frame(card, style="Card.TFrame")
        results.pack(fill=X, side="bottom", pady=(3, 0))
        self.results_row = results
        ttk.Label(results, text="Results", style="Hint.TLabel", width=LABEL_WIDTH).pack(side=LEFT, anchor="n")
        # Bottom right, the same place as "Transit View" on the Variables page (2.2.1).
        ttk.Button(results, text="Variable View  ▶", style="Accent.TButton", command=app.show_variables_view).pack(
            side=RIGHT, anchor="n")
        # 2.2.19 (r2: S2): the save buttons wrap like text when the page is narrow (125 % on a 1366-px screen), as
        # the tools row does (_flow_row4).
        rbox = ttk.Frame(results, style="Card.TFrame")
        rbox.pack(side=LEFT, fill=X, expand=True)
        self._results_box, self._results_key, self._results_pads = rbox, None, []

        def _rbutton(text, command, pad=6, **kw):
            b = ttk.Button(rbox, text=text, command=command, **kw)
            b.pack(side=LEFT, padx=(0, pad))
            self._results_pads.append(pad)
            return b

        # 2.4.0 fit-in F2 (#79 item 6: m827 m838 m845 m045 m844): the saves are greyed until there is a fit to save
        # (and, for the four whose files carry the comp-choice result, while the comp check runs); hovering says why.
        self.save_aavso_button = _rbutton(text="Save AAVSO exoplanet report…", command=self.save_aavso,
                                          style="Accent.TButton")
        # 2.2.15 (items 8, 9): the upload pages, beside the saves they are for.
        _gate(app, _rbutton(text="Open AAVSO Exoplanet Database…", command=self.open_aavso_exoplanet),
              lambda: getattr(app, "beta_why", ""), busy=False)   # beta review S1
        self.save_package_button = _rbutton(text="Save ExoFOP package…", command=self.save_package)
        _rbutton(text="Open ExoFOP…", command=self.open_exofop)
        # 2.2.20 (#47): ExoClock's upload file (+ its _info.txt) and its upload page (App.save_exoclock).
        self.save_exoclock_button = _rbutton(text="Save for ExoClock…", command=app.save_exoclock)
        _gate(app, _rbutton(text="Go to ExoClock…", command=app.open_exoclock),
              lambda: getattr(app, "beta_why", ""), busy=False)   # beta review S1
        # 2.2.18 (item 18): with a fit shown, the fit CSV (time, flux, error, model, residual) is saved with it.
        self.save_csv_button = _rbutton(text="Save light-curve CSV…", command=self.save_csv)
        # 2.2.7: the plot as shown, with the verdict and results above it; works for report fits too.
        self.save_png_button = _rbutton(text="Save plot PNG…", command=self.save_png)
        # 2.3.0 (John): the corner plot window (it has its own Save PNG…), moved here from the tools row and named
        # like the other Save… buttons.
        self.corner_button = _rbutton(text="Save corner plot…", command=self.open_corner)
        for button in (self.save_aavso_button, self.save_package_button, self.save_exoclock_button):
            _gate(app, button, self._submit_why, busy=False)   # 2.4.0 beta: never in a beta
        _gate(app, self.save_png_button, self._save_why, busy=False)
        _gate(app, self.save_csv_button, self._save_csv_why, busy=False)
        _gate(app, self.corner_button, self._corner_why, busy=False)
        # 2.2.19 (#28): the frame with the target and comps marked, beside the AAVSO chart (after Save plot PNG…).
        # 2.4.0 (#101): once the night's report has saved it, the button reads "Field image saved ✓" (greyed), or
        # "Fetch AAVSO chart" when only the chart is missing (App.field_image_action).
        self.field_button = _rbutton(text="Save field image…", command=app.field_image_action)
        try:
            app.register_field_button(self.field_button, "Save field image…")
        except Exception:
            pass
        try:
            rbox.bind("<Configure>", lambda e: self._flow_results(e.width), add="+")
        except Exception:
            pass
        # 2.2.21 (#32, item 14): the planet's TESS TOI status (a link to its ExoFOP-TESS page) and ExoClock priority
        # (a link to its ExoClock page), under the Results row; the App looks them up with the planet.
        # 2.4.0 step 1 (John, 16 Nov): the two lines take room only while they say something (an empty line each
        # cost the plot 17 px on a small screen); they follow their text by themselves (_show_target_lines).
        tstat = ttk.Frame(card, style="Card.TFrame")
        self.tstat_row = tstat
        self.toi_line = StringVar(value="")
        self.exoclock_line = StringVar(value="")
        self._tstat_labels = {}
        for which, var in (("toi", self.toi_line), ("exoclock", self.exoclock_line)):
            lab = ttk.Label(tstat, textvariable=var, style="Hint.TLabel", justify=LEFT)
            lab.bind("<Button-1>", lambda _e, w=which: app._open_target_status_link(w)
                     if self._target_status_shown().get(w, {}).get("url") else None)
            self._tstat_labels[which] = lab
        for var in (self.toi_line, self.exoclock_line):
            var.trace_add("write", lambda *_a: self._show_target_lines())
        self._show_target_lines()
        # 2.2.20 (item 3, house rule): no bar on this page; the fit's and the comp check's steps and counts are the
        # words of the main window's busy bar (status strip, lower left). This row keeps the result line only.
        self.prog_text = StringVar(value="")
        self.prog_label = ttk.Label(prog, textvariable=self.prog_text, style="Hint.TLabel", wraplength=1100,
                                    justify=LEFT)
        self.prog_label.pack(side=LEFT, padx=8)
        # 2.2.21 (#44): after a report or fit CSV is saved in a series of 2 or more nights, where the joint fit is
        self.series_hint = StringVar(value="")
        self.series_hint_label = ttk.Label(prog, textvariable=self.series_hint, style="Hint.TLabel")
        self.series_hint_label.pack(side=LEFT, padx=8)
        # 2.4.0 (John, 31 Dec): the result line wraps in the page's width (with the comps or the robustness check
        # added it ran off the right edge), beside the series hint when that says something
        card.bind("<Configure>", lambda e: self._wrap_result_line(e.width), add="+")
        self.series_hint.trace_add("write", lambda *_a: card.after_idle(self._wrap_result_line))
        self._fitting = False
        self._show_progress()

        # 2.2.7: which data the page is fitting, in plain words (a loaded report, or a night of photometry).
        self.banner = StringVar(value="")
        # 2.2.11: the banner and the verdict sit in one frame and take room only when they say something (an empty
        # label still kept a line each above the plot).
        self.heads = ttk.Frame(card, style="Card.TFrame")
        self.heads.pack(fill=X)
        self.banner_label = ttk.Label(self.heads, textvariable=self.banner, style="Card.TLabel", wraplength=1100,
                                      justify=LEFT, foreground="#8a4b00", font=(core.UI_FONT, 10, "bold"))
        card.bind("<Configure>", lambda e: self.banner_label.configure(wraplength=max(e.width - 40, 300)), add="+")
        # 2.2.10 (John): the plot is the page. The verdict sits above it, full width; the parameter table and the
        # notes run in a strip under it (as on the Field scan page), instead of a right-hand pane.
        self.verdict = StringVar(value="")
        self.verdict_label = ttk.Label(self.heads, textvariable=self.verdict, style="Card.TLabel", wraplength=1100,
                                       justify=LEFT, font=(core.UI_FONT, 11, "bold"))
        # 2.2.14 (GitHub #5): the fit's noise in one line under the verdict (it was only at the bottom of the table).
        self.quality = StringVar(value="")
        self.quality_label = ttk.Label(self.heads, textvariable=self.quality, style="Card.TLabel", justify=LEFT,
                                       wraplength=1100, foreground="#33424d", font=(core.UI_FONT, 10))
        card.bind("<Configure>", lambda e: self.quality_label.configure(wraplength=max(e.width - 40, 300)), add="+")
        for var in (self.banner, self.verdict, self.quality):
            var.trace_add("write", lambda *_a: self._show_heads())
        self._show_heads()
        card.bind("<Configure>", lambda e: self.verdict_label.configure(wraplength=max(e.width - 40, 300)), add="+")
        body = ttk.Frame(card, style="Card.TFrame")
        body.pack(fill=BOTH, expand=True, pady=(2, 0))
        self.body = body
        strip = ttk.Frame(body, style="Card.TFrame")
        strip.pack(fill=X, side="bottom", pady=(3, 0))
        self.strip = strip
        # 2.2.11 (John): the table fills the strip; cautions, when there are any, take a third on the right.
        tablebox = ttk.Frame(strip, style="Card.TFrame")
        tablebox.grid(row=0, column=0, sticky="nsew")
        strip.rowconfigure(0, weight=1)
        cols = ("param", "shobs", "free", "pub", "exotic")
        # Eight rows show at once (the scroll bar reaches the rest), so the strip leaves the height to the plot.
        self.table = ttk.Treeview(tablebox, columns=cols, show="headings", height=8)
        for col, label, width in (("param", "Parameter", 150), ("shobs", "SHOBS-P (MCMC)", 170),
                                  ("free", "Free shape", 90), ("pub", "Published / prior", 130),
                                  ("exotic", "EXOTIC report", 150)):
            _col(self.table, col, label, width, stretch=False)
        self.table.tag_configure("warn", foreground="#b35c00")
        self.table.tag_configure("gray", foreground="#9aa7b0")
        self.table.tag_configure("graywarn", foreground="#d9b38c")
        self.table.tag_configure("stale", foreground=STALE_GRAY)
        yscroll = ttk.Scrollbar(tablebox, orient="vertical", command=self.table.yview)
        # A sideways scroll bar only when the window is too narrow for the columns.
        self.table_xscroll = ttk.Scrollbar(tablebox, orient="horizontal", command=self.table.xview)
        self.table.configure(yscrollcommand=yscroll.set, xscrollcommand=self._table_xview)
        self.table.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        self.table_xscroll.grid(row=1, column=0, sticky="ew")
        self.table_xscroll.grid_remove()
        tablebox.rowconfigure(0, weight=1)
        tablebox.columnconfigure(0, weight=1)
        self._set_columns()
        self.notes = Text(strip, height=8, width=20, wrap="word", font=(core.UI_FONT, 9), relief="flat", bg="#ffffff")
        # On a short window the table gives up rows (down to 3) before the plot gives up height.
        self._strip_body = body
        body.bind("<Configure>", self._fit_strip, add="+")
        self.frame.add_refit_hook(self._fit_strip)   # 2.4.0 F1c (review M2): also when the window's height changes
        self.notes.tag_configure("warn", foreground="#b35c00")
        self.notes.tag_configure("info", foreground="#33424d")
        # 2.2.17 (item 4): the comp-choice caution's link to Comp health.
        try:
            self.notes.tag_configure("link", foreground="#1565c0", underline=True)
            self.notes.tag_bind("link", "<Button-1>", lambda _e: self.open_comp_health())
            self.notes.tag_bind("link", "<Enter>", lambda _e: self.notes.configure(cursor="hand2"))
            self.notes.tag_bind("link", "<Leave>", lambda _e: self.notes.configure(cursor=""))
        except Exception:
            pass
        self.notes.grid(row=0, column=1, sticky="nsew", padx=(10, 0))
        self._notes_shown = True
        self.fig = None
        if Figure is not None:
            self.fig = Figure(figsize=(8, 5.4), dpi=100, facecolor="#ffffff")
            gs = self.fig.add_gridspec(2, 1, height_ratios=(3, 1), hspace=0.06)
            self.ax = self.fig.add_subplot(gs[0])
            self.ax_r = self.fig.add_subplot(gs[1], sharex=self.ax)
            self.canvas = FigureCanvasTkAgg(self.fig, master=body)
            # Ask for a small size and let the page stretch it: the figure's own 8-inch width (more on a scaled
            # display) pushed the page past the screen edge (2.2).
            _mod = _app_module(app)
            page_scroll.min_plot_height(self.canvas.get_tk_widget(), _mod.PLOT_MIN_PX["transit"],
                                        _mod.content_scale(app), width_px=420)
            self.canvas.get_tk_widget().pack(fill=BOTH, expand=True)
            # 2.2.10: margins in points, so a big plot does not float in wide fractional margins.
            try:
                self.canvas.mpl_connect("resize_event", lambda _e: self._set_margins())
            except Exception:
                pass
            self.draw(placeholder="No transit fit yet: pick a night or open an exoplanet report, then Fit transit.")
        # 2.2.11: no hint here (the plot's placeholder says what to do); the notes column shows only real notes.
        self._notes_text([])
        self._update_comp_buttons()

    def _plot_bins_changed(self):
        """2.3.2 (item 6): a new Plot bins choice redraws the plot (fit or preview); nothing is refitted."""
        if self.result:
            self.draw()
        elif self._last_preview is not None:
            self.draw(preview=self._last_preview)

    def _plot_bin_width(self, cadence_h: float) -> float:
        """2.3.2 (item 6): the plot's bin width in hours from the Plot bins box."""
        return plot_bin_width_h(getattr(self, "plot_bins", None).get() if getattr(self, "plot_bins", None) else
                                PLOT_BIN_CHOICES[0], cadence_h)

    def _bins_that_work(self, x, width_h: float, cadence_h: float, y=None) -> tuple[float, str]:
        """step 6c (item f): plot_bins_that_work for the Plot bins box's choice; the note goes in the Log once per
        choice and night too."""
        choice = self.plot_bins.get() if getattr(self, "plot_bins", None) else PLOT_BIN_CHOICES[0]
        try:
            use, note = plot_bins_that_work(x, width_h, choice, cadence_h, y)
        except Exception:
            return width_h, ""
        if note:
            key = (choice, note)   # Fable N3: once per choice and night (not per plot: the preview has other frames)
            if getattr(self, "_bin_note_said", None) != key:
                self._bin_note_said = key
                try:
                    self.app.log("Transit plot: " + note + ".")
                except Exception:
                    pass
        return use, note

    def _flow_row4(self, width: int):
        """Lay the rows out again in as many lines as the width needs. 2.4.0 (#98): every group row wraps by itself
        (group_rows.FlowBox); this keeps the old name and lays them all out."""
        for box in self.groups.boxes.values():
            box.flow(width if width and width > 1 else None)

    def _flow_results(self, width: int):
        """2.2.19 (r2: S2): lay the Results row's save buttons out in as many lines as its width needs."""
        try:
            from clearv_app import flow_rows
            kids = list(self._results_box.winfo_children())
            pads = list(self._results_pads) + [6] * (len(kids) - len(self._results_pads))
            widths = [int(w.winfo_reqwidth()) + p for w, p in zip(kids, pads)]
            rows = flow_rows(widths, max(int(width), 1) if width and width > 1 else None)
            key = tuple(tuple(r) for r in rows)
            if key == self._results_key:
                return
            self._results_key = key
            for w in kids:
                w.pack_forget()
                w.grid_forget()
            for r, row in enumerate(rows):
                for c, i in enumerate(row):
                    kids[i].grid(row=r, column=c, sticky=W, padx=(0, pads[i]), pady=(0, 2))
        except Exception:
            pass

    def open_multinight(self):
        """2.2.19 (#18): the multi-night transit window (one at a time; a second click brings it forward)."""
        win = getattr(self, "_multinight", None)
        if win is not None:
            try:
                win.win.deiconify()
                win.win.lift()
                return win
            except Exception:
                self._multinight = None
        import multinight
        self._multinight = multinight.MultiNightWindow(self.app, self)
        return self._multinight

    def open_multinight_series(self):
        """2.2.21 (#44): Fit the series' nights…: the Multi-night window with every night of the open Transits series."""
        import multinight
        if len(multinight.series_transit_nights(self.app)) < 2:
            # Fable review S-2: the button is greyed with this reason; a backstop only
            self.app.status.set("Fit the series' nights… needs a Transits series with at least two nights. "
                                "Multi-night… (beside it) takes reports and fit CSVs instead.")
            return None
        win = self.open_multinight()
        win.load_series_nights()
        return win

    def update_series_button(self) -> int:
        """2.2.21 (#44): Fit the series' nights… enabled when the open Transits series has 2 or more nights."""
        import multinight
        n = len(multinight.series_transit_nights(self.app))
        self._series_nights_n = n
        _refresh_gates(self.app)   # 2.4.0 fit-in F2: the button's gate reads the count
        if n < 2 and getattr(self, "series_hint", None) is not None:
            self.series_hint.set("")
        win = getattr(self, "_multinight", None)
        if win is not None:
            try:
                win._series_state()
            except Exception:
                pass
        return n

    def _series_hint_after_save(self):
        """2.2.21 (#44): after a save, a short line pointing at Fit the series' nights… when the series has 2+ nights."""
        n = self.update_series_button()
        if n >= 2 and self.report is None:
            text = f"This series has {n} transit nights; Fit the series' nights… (Analysis row) fits them together."
            self.series_hint.set(text)
            self.app.log(text, keep_status=True)   # 2.2.21 review: keep the save line and upload offer

    # ---- source --------------------------------------------------------------------------
    def refresh(self, shown: bool = False):
        """List the nights and show the planet. shown=True when the page has just been opened: then a fit made
        from data that have since changed is cleared. 2.3.2 (item 2): fresh data wait for the Fit transit button
        (2.2 to 2.3.1 fitted them straight away, before a detrend could be set)."""
        nights = sorted({o.night for o in self.app.observations if o.night})
        labels = [self.app.night_label(n) for n in nights]
        self._night_keys = {(lab if labels.count(lab) == 1 else f"{lab} ({n})"): n for lab, n in zip(labels, nights)}
        self._key_labels = {n: lab for lab, n in self._night_keys.items()}
        self.night_box.configure(values=list(self._night_keys))
        if self.night.get() in nights:
            self.night_label.set(self._key_labels.get(self.night.get(), self.night.get()))
        # 2.4.0 fit-in F4 (nit, 5 Nov): a night added to the series since the last look (a new run, or a night put
        # back) becomes the page's night: it is the one the user has just made. Not while a report is shown or a fit
        # or comp check runs (they belong to the night on the page).
        seen = getattr(self, "_nights_seen", None)
        added = [n for n in nights if n not in seen] if seen else []
        self._nights_seen = set(nights)
        if nights and (self.night.get() not in nights) and self.report is None:
            self.night.set(nights[-1])
            self.night_label.set(self._key_labels.get(nights[-1], nights[-1]))
            self._use_night(auto=False)
        elif (added and self.report is None and self.night.get() != added[-1]
              and not getattr(self, "_fitting", False) and not getattr(self, "_checking", False)):
            self.night.set(added[-1])
            self.night_label.set(self._key_labels.get(added[-1], added[-1]))
            self.app.log(f"Transit fit: the Night box now shows {self._key_labels.get(added[-1], added[-1])}, the "
                         "night just added.")
            self._use_night(auto=False)
        self.planet_text.set(planet_summary(self.current_planet()))
        if self.report is not None:
            self._show_source()   # 2.4.0 (#105): the banner's "Your … photometry is kept" follows the series now
        self.show_target_status()   # 2.2.21 (#32, item 14)
        if self.report is None:
            self._trim_source_check()   # review: before the stale check, so the signature has no stale trim
        self._check_stale(auto=shown)
        self._count_text()
        self._update_comp_buttons()
        self._update_airmass_box()   # 2.4.0 (#96)
        self.update_series_button()   # 2.2.21 (#44)
        try:
            self.app.update_field_buttons()   # 2.4.0 (#101)
        except Exception:
            pass

    def _target_status_shown(self) -> dict:
        """2.2.21 (#32, item 14): the App's TOI/ExoClock answer when it is for the planet this page fits, else {}."""
        st = getattr(self.app, "target_status", None) or {}
        p = self.current_planet() or {}
        return st if st and _norm(st.get("planet")) == _norm(p.get("name")) else {}

    def show_target_status(self):
        st = self._target_status_shown()
        for which, var in (("toi", getattr(self, "toi_line", None)), ("exoclock", getattr(self, "exoclock_line", None))):
            if var is None:
                continue
            part = st.get(which) or {}
            var.set(part.get("text", ""))
            try:
                self._tstat_labels[which].configure(foreground="#1a5fb4" if part.get("url") else "#5d6d76",
                                                    cursor="hand2" if part.get("url") else "")
            except Exception:
                pass

    def _night_picked(self):
        key = self._night_keys.get(self.night_label.get())
        if key:
            self.night.set(key)
        self._use_night()

    def close_report(self, quiet: bool = False):
        """2.2.7: back to the photometry (newest night), dropping a loaded EXOTIC report."""
        if self.report is None:
            return
        dropped = self.drop_queued_fit("")   # review S3: a fit waiting for this report's ephemeris goes with it
        self._clear_progress()
        self.report = None
        self.night.set("")
        self.result = None
        self._fit_signature = None
        self._reset_trim()      # 2.2.17 (item 5): a trim belongs to its source
        self._reset_left_out("the report was closed")   # 2.4.0 fit-in F3 (#117)
        self._show_source()
        self._fill_table()
        self.draw()
        self.refresh(shown=not quiet)
        if dropped:
            self.app.status.set("Fit transit called off: the report was closed.")
        if not self.app.observations:
            self.source_text.set("")
            self._notes_text([("info", "Report closed. Run photometry in Transits mode, or open another report.")])

    def _show_source(self):
        """2.2.7: say what the page is fitting, here and on the Input page."""
        app = self.app
        if self.report is not None:
            r = self.report
            name = (r.get("planet") or {}).get("name") or "the planet"
            kept = ""
            if app.observations:
                target = app.planet_name.get().strip() or app.star_id.get().strip()
                # 2.2.17 review nit: no "Your your photometry" when the Input page names no target
                kept = (f" Your {target + ' ' if target else ''}photometry is kept; choose its night above (or Close "
                        "report) to go back.")
            # 2.2.17 (item 7): the program that wrote the report (#SOFTWARE), not always "EXOTIC".
            self.banner.set(f"Fitting {report_kind(r.get('header'))}: {name}, {self._report_date()}, {len(r['t'])} "
                            f"points from {os.path.basename(r.get('path', ''))}." + kept
                            + (" " + r["time_note"] if r.get("time_note") else ""))   # 2.2.17 review
            self.groups.show("data", self.close_report_button, True)
            self._show_flip_check(True)
            app.set_report_note(f"The Transit fit page is showing {report_kind(r.get('header'))} for {name}, not the "
                                "photometry set up here.")
        else:
            self.banner.set("")
            self.groups.show("data", self.close_report_button, False)
            self._show_flip_check(False)
            app.set_report_note("")
        # 2.4.0 (#105, related): the TOI / ExoClock lines follow the source shown (hidden for a report of another
        # planet; they showed the photometry night's TOI-2046 b beside a TrES-3 b report).
        self.show_target_status()
        self._update_comp_buttons()
        self._update_airmass_box()   # 2.4.0 (#96)

    # ---- 2.4.0 (#96): Detrend airmass follows whether the data have airmass ----------------
    def _airmass_missing(self) -> str:
        """'' when the shown source has airmass (or there is nothing to judge yet), else why not. The fit drops the
        airmass term exactly when no point has a finite airmass (transit_core), so that is the test here."""
        try:
            if self.report is not None:
                am = self.report.get("airmass")
                if am is None or not np.isfinite(np.asarray(am, dtype=float)).any():
                    return NO_AIRMASS_DATA
                return ""
            night = self.night.get()
            obs = [o for o in self.app.observations if o.night == night] if night else []
            if not obs:
                return ""
            if any(o.airmass is not None and math.isfinite(float(o.airmass)) for o in obs):
                return ""
            return NO_AIRMASS_RERUN if self._site_set() else NO_AIRMASS_SITE
        except Exception:
            return ""

    def _site_set(self) -> bool:
        try:
            float(self.app.lat.get())
            float(self.app.lon.get())
            return True
        except Exception:
            return False

    # ---- 2.4.0 (#103): the Detrend drop-down ----------------------------------------------------
    @staticmethod
    def _detrend_values(airmass: bool) -> list:
        return [tc.DETREND_AUTO_LABEL] + [lab for _k, lab, f in tc.DETREND_CHOICES if airmass or not f[0]]

    def detrend_key(self) -> str:
        """'auto' or a DETREND_CHOICES key, from the drop-down's words."""
        text = self.detrend.get()
        if text == tc.DETREND_AUTO_LABEL:
            return tc.DETREND_AUTO
        for key, lab, _f in tc.DETREND_CHOICES:
            if lab == text:
                return key
        return tc.DETREND_OLD_LABELS.get(text, tc.DETREND_AUTO)

    def set_detrend(self, key: str):
        """Set the drop-down by key ('auto', 'airmass', 'airmass+slope', ...), as the user would; the airmass rule
        (#96) still applies."""
        self.detrend.set(tc.detrend_label(key))
        self._detrend_clicked()

    def _sync_detrend_mirrors(self):
        key = self.detrend_key()
        # Auto: airmass on when the data have it (Auto leaves the airmass choices out otherwise), time slope off
        da, dt, _dq = (not self._airmass_off_why, False, False) if key == tc.DETREND_AUTO else tc.detrend_flags(key)
        if self.detrend_airmass.get() != da:
            self.detrend_airmass.set(da)
        if self.detrend_time.get() != dt:
            self.detrend_time.set(dt)

    def _detrend_clicked(self):
        """The user's own choice, kept so it comes back when a source without airmass is left. Fable S6: a choice
        made while airmass is missing is kept too, with airmass added back when the earlier choice had it."""
        key = self.detrend_key()
        if not self._airmass_off_why:
            self._detrend_wanted = self.detrend.get()
            self._airmass_wanted = key == tc.DETREND_AUTO or tc.detrend_flags(key)[0]
        else:
            if (key != tc.DETREND_AUTO and self._airmass_wanted
                    and self._detrend_wanted != tc.DETREND_AUTO_LABEL):   # re-review nit: Auto adds nothing back
                _da, dt, dq = tc.detrend_flags(key)
                key = tc.detrend_key((True, dt, dq))
            self._detrend_wanted = tc.detrend_label(key)
        self._sync_detrend_mirrors()

    def _airmass_clicked(self):   # kept for older callers: the drop-down's own handler
        self._detrend_clicked()

    def _update_airmass_box(self):
        """Take the airmass choices out of the list when the data have none (the fit would run without airmass while
        the box said airmass); a chosen airmass choice becomes the same without airmass. With airmass again, the full
        list is back and so is the user's earlier choice."""
        try:
            why = self._airmass_missing()
            if why:
                if not self._airmass_off_why:
                    self._detrend_wanted = self.detrend.get()
                    key = self.detrend_key()
                    self._airmass_wanted = key == tc.DETREND_AUTO or tc.detrend_flags(key)[0]
                self._airmass_off_why = why
                self.detrend_box.configure(values=self._detrend_values(False))
                key = self.detrend_key()
                if key != tc.DETREND_AUTO and tc.detrend_flags(key)[0]:
                    _da, dt, dq = tc.detrend_flags(key)
                    self.detrend.set(tc.detrend_label(tc.detrend_key((False, dt, dq))))
                self.airmass_hint.set(why)
                self.groups.show("corrections", self.airmass_hint_label, True)
            elif self._airmass_off_why:
                self._airmass_off_why = ""
                self.detrend_box.configure(values=self._detrend_values(True))
                self.detrend.set(self._detrend_wanted)
                self.airmass_hint.set("")
                self.groups.show("corrections", self.airmass_hint_label, False)
            self._sync_detrend_mirrors()
        except Exception:
            pass

    # ---- 2.4.0 (#98): the "refit needed" cue ------------------------------------------------
    def _settings_key(self) -> tuple:
        """The Points and Corrections settings a fit reads when it starts (a trim starts its own refit)."""
        return (self.detrend_key(), bool(self.flip_at_gap.get()))

    def fit_is_stale(self) -> bool:
        """A fit is shown and a Points or Corrections setting now differs from the one it was made with."""
        return (self.result is not None and self._fit_settings is not None
                and self._settings_key() != self._fit_settings)

    def _settings_changed(self):
        if self.fit_is_stale() != self._stale_shown:
            self._fill_table()
            if self.fit_is_stale():
                try:
                    self.app.status.set("Settings changed since this fit: press Refit (settings changed) to fit "
                                        "with them. The numbers shown are the earlier fit's.")
                except Exception:
                    pass

    def _show_stale(self):
        """The Fit button's words and the gray of the shown fit's result lines (the table rows are tagged in
        _fill_table). Never starts a fit."""
        stale = self.fit_is_stale()
        self._stale_shown = stale
        try:
            self.fit_button.configure(text=REFIT_TEXT if stale else FIT_TEXT)
            self.groups.boxes["fit"]._key = None
            self.groups.boxes["fit"].flow()
        except Exception:
            pass
        try:
            if stale:
                for lab in (self.verdict_label, self.quality_label, self.prog_label):
                    lab.configure(foreground=STALE_GRAY)
            else:
                self.quality_label.configure(foreground="#33424d")
                self.prog_label.configure(foreground="")
        except Exception:
            pass

    def _show_flip_check(self, report_loaded: bool):
        """2.2.13: the "meridian flip at the largest gap" box, only for a loaded report (photometry has its flip
        segment) and only while the flip step is enabled."""
        try:
            if report_loaded and tc.FLIP_STEP_ENABLED:
                self.groups.show("corrections", self.flip_at_gap_check, True)
            else:
                self.flip_at_gap.set(False)
                self.groups.show("corrections", self.flip_at_gap_check, False)
        except Exception:
            pass

    def _show_refit_flagged(self):
        """2.2.13: the refit button only when the night has flagged frames the fit left out (never for a report)."""
        try:
            fl = (self._data_extra or {}).get("flagged") if self.report is None else None
            self.groups.show("points", self.refit_flagged_button,
                             bool(fl is not None and len(fl["t"]) and self.result is not None))
        except Exception:
            pass

    def _report_date(self) -> str:
        """The report's OBSDATE, or (2.2.7) the UTC date of its first point when the header has none."""
        r = self.report or {}
        date = str((r.get("header") or {}).get("OBSDATE", "")).strip()
        if date:
            return date
        try:
            return core.jd_to_datetime_utc(float(np.min(r["t"]))).strftime("%d-%b-%Y").upper()
        except Exception:
            return ""

    def _use_night(self, auto: bool = True):
        self._clear_progress()
        if self.report is not None or self.night.get() != self.source_night:
            self._reset_trim()      # 2.2.17 (item 5): a trim belongs to its source
            self._reset_left_out("another night was chosen")   # 2.4.0 fit-in F3 (#117)
        self.report = None
        self._show_source()
        self.result = None
        self._fit_signature = None
        self._update_trim_text()   # 2.4.0 fit-in F4 (nit): not the last night's "Trimmed: …"
        sp = getattr(self, "_saved_priors", None)
        if sp and sp.get("key") != self._saved_key():   # 2.4.0 fit-in F4 (#93): saved priors belong to their source
            self._drop_saved_priors("another night was chosen")
        self._fill_table()
        self.draw()
        self.source_night = self.night.get()
        self._update_airmass_box()   # 2.4.0 (#96): the night is known now
        self._count_text()
        self.planet_text.set(planet_summary(self.current_planet()))
        if auto:
            self._check_stale(auto=True)

    def _count_text(self):
        """2.2.14 (GitHub #7): the night's usable points counted now (the label was counted once, when the night first
        appeared, sometimes while photometry was still running), plus the points the shown fit used."""
        if self.report is not None:
            return
        night = self.night.get()
        if not night:
            self.source_text.set("")
            return
        n = sum(1 for o in self.app._usable() if o.night == night)
        text = f"{n} usable points on {night}"
        r = self.result
        if r and r.get("n_points") is not None:
            m = int(r["n_points"])
            text += f"; {m} in this fit" + (f" ({m - n} flagged put back)" if m > n else "")
            if r.get("trim"):
                text += f", {r['trim']['n']} trimmed"     # 2.2.17 (item 5)
            if r.get("left_out"):
                text += f", {r['left_out']['n']} left out as an outlier"   # 2.4.0 fit-in F3 (#117)
        self.source_text.set(text)

    def _signature(self, cheap: bool = False):
        """What a fit depends on: the night's usable points (after comps, flags, and cloud cuts) and the planet.
        cheap=True (the Trim gate, review S1): the point part is kept until the series changes (gate.series_memo);
        a fit's own staleness check always works it out afresh."""
        if self.report is not None:
            return ("report", id(self.report), tuple(self._trims))   # 2.2.17 (item 5): the trim too
        night = self.night.get()

        def points():
            obs = [o for o in self.app._usable() if o.night == night]
            if not obs:
                return None
            mags = [o.mag for o in obs if math.isfinite(o.mag)]
            return len(obs), round(float(sum(mags)), 6), round(float(sum(o.jd for o in obs)), 6)
        if cheap and hasattr(self.app, "__dict__"):
            part = gate.series_memo(self.app, ("transit_sig", night), points,
                                    vals=(repr(getattr(getattr(self.app, "skip_flagged", None), "get", lambda: None)()),))
        else:
            part = points()
        if part is None:
            return None
        return (night,) + part + (
                tuple(self.app.active_comps or self.app.comps_used), planet_summary(self.current_planet()),
                # 2.4.0 (30 Dec, Fable): T0 and the whole period too: a changed T0 left the old O − C on the page
                tuple((self.current_planet() or {}).get(k) for k in ("t0", "period")),
                str(self.app._scint_setup() if hasattr(self.app, "_scint_setup") else None),
                tuple(self._trims))   # 2.2.17 (item 5)

    def _check_stale(self, auto: bool = False):
        """Clear a fit whose photometry, comps, or planet have changed since; fit fresh data when asked."""
        if self.report is not None:
            return
        sig = self._signature()
        cleared = False
        if self.result is not None and sig != self._fit_signature:
            cleared = True
            self.result = None
            self._fit_signature = None
            self._fill_table()
            self.draw()
            self._loo_shown = False   # 2.2.16 (round-2 review): a comp check still running belongs to that fit
            self.prog_text.set("")
            self._show_progress()
            self._notes_text([("warn", "The photometry, the comps, or the planet changed since the last fit, so that "
                                       "fit was cleared. Fit transit to fit the data as they are now.")])
        if not auto or self.result is not None or sig is None or sig == self._auto_tried or self.app.busy:
            return
        planet = self.current_planet()
        n = sig[1]
        if not planet:
            self._notes_text([("info", "Photometry is ready. Enter the planet on the Input page (name, then Lookup), "
                                       "come back, set the detrend and press Fit transit.")])
            return
        if n < 20:
            return
        self._auto_tried = sig
        # 2.3.2 (item 2): never fitted without the button
        self._await_fit("The photometry, the comps, or the planet changed since the last fit, so that fit was "
                        "cleared." if cleared else f"{n} usable points.")

    FIRST_FIT_POLLS = 600   # half seconds: a job still running after the run (the comp check, a lookup) ends first

    def first_fit(self, night: str, polls: int = 0):
        """2.4.0 (John, 22 Dec 2026; changes his 5 Nov rule of 2.3.2): the FIRST fit after a photometry run starts by
        itself, with Detrend back on Auto (BIC); every fit after it waits for the button. In 2.3.1 the automatic fit
        started before a detrend could be set; Auto now tries every choice, so there is nothing to set first. Only for
        the run's own night, on this page, with a planet: anything else leaves the page waiting, as it says. A press of
        Fit transit, a changed setting or another night meanwhile calls it off."""
        app = self.app
        if polls == 0:
            self._first_fit_for = night
            if self.detrend_key() != tc.DETREND_AUTO:
                self.set_detrend(tc.DETREND_AUTO)
                app.log("Transit fit: Detrend is back on Auto (BIC) for the new photometry.", keep_status=True)
            self._first_fit_settings = self._settings_key()
        if (getattr(self, "_first_fit_for", None) != night or self.report is not None or self.result is not None
                or getattr(self, "_fitting", False) or self.night.get() != night
                or self._settings_key() != self._first_fit_settings
                or not getattr(app, "transit_page_on_screen", lambda: True)()):
            self._first_fit_for = None
            return
        if app.busy or getattr(self, "_checking", False) or getattr(app, "_modal_open", lambda: False)():
            if polls < self.FIRST_FIT_POLLS:
                app.after(500, lambda: self.first_fit(night, polls + 1))
            return
        self._first_fit_for = None
        sig = self._signature()
        if self._site_fit_why() or not self.current_planet() or sig is None or sig[1] < 20:
            return   # the page already says what is missing
        self._first_fit_running = True
        self.fit(auto=True)
        if not getattr(self, "_fitting", False):
            self._first_fit_running = False

    def _await_fit(self, lead: str = ""):
        """2.3.2 (item 2, John): the transit fit waits for the Fit transit button: after Use comps…, after another
        night is picked, after a report is opened. The page says so instead. 2.4.0: only the first fit after a
        photometry run starts by itself (first_fit)."""
        text = (lead.strip() + " " if lead.strip() else "") + "Set the detrend and press Fit transit."
        # 2.3.5 (m791): a chosen comp missing in part of the night is said here, before the fit, where it can still be
        # acted on (Use comps…), not only as "(missing in N frames)" at the end of the settings line.
        part_time = self._part_time_comp_text()
        self._notes_text([("info", text)] + ([("warn", part_time)] if part_time else []))
        if self.result is None:
            self.draw(placeholder=text)
        try:
            self.app.status.set(text)
        except Exception:
            pass

    def _site_fit_why(self) -> str:
        """Independent review R4-5: a fit of the photometry needs the site for its BJD times (Site unknown measures the
        night; the fit waits for the site). A report brings its own times."""
        if self.report is not None:
            return ""
        try:
            if self.app.lat.get().strip() and self.app.lon.get().strip():
                return ""
        except Exception:
            return ""
        return ("Fill in the Site box on the Input page: the transit fit needs your latitude and longitude for its "
                "BJD times.")

    def current_planet(self) -> dict | None:
        """The planet this page fits: an open report's (unless the Input page holds the same planet with a period),
        else the Input page's. Only for this page's own fit and lines; a photometry run's checks and everything
        downstream of a run use input_planet() (2.4.0, #105)."""
        if self.report is not None:
            p = self.app.planet_from_fields()
            rp = self.report.get("planet")
            if not p or not p.get("period") or _norm(p.get("name")) != _norm(rp.get("name")):
                return rp
        return self.input_planet()

    def input_planet(self) -> dict | None:
        """2.4.0 (#105): the planet on the Input page, never an open report's (the pre-run transit check used the
        report's K2-113 b for an HD 189733 b night)."""
        p = self.app.planet_from_fields()
        if p and p.get("period") and not p.get("depth_note"):
            # 2.2.13: the lookup's note on a listed depth that disagrees with Rp/R* (the Input page keeps only k² as
            # the depth), while the page still shows that planet's Rp/R*.
            info = getattr(self.app, "planet_info", None) or {}
            if (info.get("depth_note") and _norm(info.get("name")) == _norm(p.get("name")) and p.get("k")
                    and info.get("k") and abs(info["k"] - p["k"]) <= 1e-4 * max(info["k"], 1e-3)):
                p["depth_note"] = info["depth_note"]
        return p if p and p.get("period") else None

    def _report_start_dir(self):
        """Where the AAVSO report picker opens: the Output folder if it still exists, else SHOBS-DATA's library,
        else the picker's own default (combined 9b+data review N4: a stale Output path no longer skips the library)."""
        out = self.app.output_folder()   # Fable review S-9
        return out if out and os.path.isdir(out) else (data_link.library() or None)

    def open_report(self):
        path = filedialog.askopenfilename(parent=self.app, title="AAVSO exoplanet report",
                                          initialdir=self._report_start_dir(),
                                          filetypes=[("Text", "*.txt"), ("All files", "*.*")])
        if not path:
            return
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                rep = tc.parse_exoplanet_report(fh.read())
            rep["planet"] = tc.planet_from_report(rep)
            rep["path"] = path
        except Exception as exc:
            messagebox.showerror("SHOBS-P", f"Could not read {os.path.basename(path)}:\n{exc}")
            return
        self._report_time_system(rep)   # 2.2.17 review: #DATE_TYPE other than BJD_TDB
        # review S3: a fit queued for the report shown before is not for this one
        self.drop_queued_fit("Fit transit called off: another report was opened.")
        self._clear_progress()
        self.report = rep
        self._reset_trim()      # 2.2.17 (item 5)
        self._reset_left_out("a report was opened")   # 2.4.0 fit-in F3 (#117)
        self.night.set("")
        self.night_label.set("")
        h = rep["header"]
        self.source_text.set(f"{os.path.basename(path)}: {len(rep['t'])} points, {h.get('SOFTWARE', '')}, "
                             f"{self._report_date()}")
        self.planet_text.set(planet_summary(self.current_planet()))
        self.result = None
        self._fit_signature = None
        self._drop_saved_priors("another report was opened")   # 2.4.0 fit-in F4 (#93)
        # 2.4.0 fit-in F4 (nit, 8 Nov): the Trim line said the photometry night's "Trimmed: …" while the report was
        # shown (_reset_trim above ran while that night's fit was still the page's result)
        self._update_trim_text()
        self._show_source()
        self._fill_table()
        # 2.2.7: the old plot goes at once. 2.3.2 (item 2): the report waits for Fit transit, as photometry does.
        name = (rep.get("planet") or {}).get("name") or "the planet"
        # 2.2.12: a report without an ephemeris (no QC-XC line) gets one from the NASA Exoplanet Archive, else from
        # EXOTIC's inits file beside the report, before the fit; never from the lowest point.
        need_eph = not (rep.get("planet") or {}).get("t0") and self.current_planet() is rep.get("planet")
        need_pos = bool(rep.get("radec_pending"))   # 2.4.0 fit-in F4 (m811): JD_UTC times, star position not known
        what = ("looking up the star's position…" if need_pos else "looking up the ephemeris…" if need_eph else
                "set the detrend and press Fit transit" if not self.app.busy
                else "press Fit transit when the current job ends")
        writer = report_software(h) or "the report"
        self.draw(placeholder=f"{name}, {self._report_date()}, {len(rep['t'])} points from {writer}: {what}")
        extra = ""
        own = (rep.get("planet") or {}).get("saved_priors") and self.current_planet() is rep.get("planet")
        if tc.report_error_scale(h) or own:
            # 2.4.0 (Fable P2-2): say how a SHOBS-P report is refitted; independent review R2-7: whose priors
            if own:
                extra = (" A SHOBS-P report is refitted with its own priors (b, a/R*, limb darkening) and its "
                         "measured errors (ERR ÷ the S in its NOTES), so the refit can reproduce the reported numbers.")
            else:
                extra = (" A SHOBS-P report is refitted with its measured errors (ERR ÷ the S in its NOTES); the "
                         "priors are the Input page's for this planet (the report's own are used when the Input "
                         "page holds another planet or none).")
        self._notes_text([("info", "Report loaded. Set the detrend and press Fit transit: SHOBS-P refits its light "
                                   f"curve and lists the report's own results ({writer}) beside SHOBS-P's." + extra)])
        if need_pos:
            rep["time_note"] = JD_UTC_LOOKING
            self._show_source()
        if need_eph or need_pos:
            self._eph_pending = rep
            self._find_ephemeris(rep, want_eph=need_eph, want_pos=need_pos)

    def _find_ephemeris(self, rep, want_eph: bool = True, want_pos: bool = False):
        """2.2.12: NASA Exoplanet Archive (most precise ephemeris) first, then an EXOTIC inits file beside the
        report. Runs in the background; then the page asks for Fit transit (2.3.2, item 2: never fitted by itself)."""
        planet = rep["planet"]
        app = self.app
        # 2.2.20 (item 3): the wait on the main window's busy bar
        who = planet.get('name') or planet.get('host') or 'the planet'
        tok = app.busy_begin((f"Looking up the position of {who}'s star" if want_pos and not want_eph else
                              f"Looking up the ephemeris of {who}" + (" and its star's position" if want_pos else ""))
                             + " at the NASA Exoplanet Archive…")

        def work():
            found, why, radec = None, "", None
            try:
                got = tc.lookup_planet(planet.get("name") or planet.get("host") or "")
                if want_eph and got.get("t0") and got.get("period"):
                    found = {k: got.get(k) for k in ("t0", "t0_err", "period", "period_err")}
                    found["eph_source"] = tc.ephemeris_source(got)
                if want_pos and got.get("ra") is not None and got.get("dec") is not None:
                    # 2.4.0 fit-in F4 (m811): the host's position, to put a JD_UTC report on BJD_TDB
                    radec = (float(got["ra"]), float(got["dec"]), str(got.get("source") or "the lookup"))
            except Exception as exc:
                why = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
            if found is None and want_eph:
                try:
                    found = tc.ephemeris_from_inits(os.path.dirname(rep.get("path", "")), planet.get("name", ""),
                                                    planet.get("host", ""))
                except Exception:
                    found = None
            app.call_ui(app.busy_end, tok)
            if want_pos:
                app.call_ui(self._ephemeris_found, rep, found, why, radec, want_eph)
            else:
                app.call_ui(self._ephemeris_found, rep, found, why)

        threading.Thread(target=work, daemon=True).start()

    def drop_queued_fit(self, words: str = FIT_CALLED_OFF) -> bool:
        """2.4.0 fit-in F2 review (S3): call off a Fit transit waiting for the ephemeris (Cancel, Close report,
        another report, New reduction, the window closing). The status line says so; True when one was waiting."""
        queued, self._fit_queued = getattr(self, "_fit_queued", None), None
        if not queued:
            return False
        try:
            if words:
                self.app.status.set(words)
            if self.report is not None and queued.get("report") is self.report:
                self.draw(placeholder="Fit transit called off; press it again when you are ready.")
        except Exception:
            pass
        return True

    def _ephemeris_found(self, rep, found, why, radec=None, want_eph: bool = True):
        if getattr(self, "_eph_pending", None) is rep:
            self._eph_pending = None
        pos_asked = bool(rep.get("radec_pending"))
        # 2.4.0 fit-in F2 (m787); review S2: a lookup for another report leaves a fit queued for this one alone
        queued = getattr(self, "_fit_queued", None)
        if queued and queued.get("report") is rep:
            self._fit_queued = None
        else:
            queued = None
        if self.report is not rep:
            return
        planet = rep["planet"]
        if pos_asked:
            # 2.4.0 fit-in F4 (m811): before the ephemeris goes in (the report's own Tc and T0 move with its points;
            # a looked-up ephemeris is BJD_TDB already)
            if radec is not None:
                self._report_jd_to_bjd(rep, radec[:2], radec[2] if len(radec) > 2 else "the lookup")
                self.app.log(f"Transit fit: {rep['time_note']}")
                self._show_source()
            else:
                rep["radec_pending"] = False
                rep["time_note"] = JD_UTC_NOT_CONVERTED
                self._show_source()
                self.app.log("Transit fit: the report's times are JD_UTC and its star's position could not be looked "
                             "up" + (f" ({why})" if why else "") + "; they stay JD_UTC. " + JD_UTC_WHAT_TO_DO)
        if found:
            # The period too: the ephemeris's t0 and period belong together.
            planet.update({k: v for k, v in found.items() if v is not None})
            planet.setdefault("eph_source", found.get("eph_source", ""))
            self.app.log(f"Transit fit: the report has no ephemeris; using {found.get('eph_source')}.")
        elif want_eph:
            self.app.log("Transit fit: the report has no ephemeris and none was found"
                         + (f" ({why})" if why else "") + "; no O − C will be given.")
        self.planet_text.set(planet_summary(self.current_planet()))
        self._fill_table()
        if queued and _norm((self.current_planet() or {}).get("name")) != _norm(queued.get("planet")):
            # review S3: the planet changed while the fit waited: it was for the other planet
            self.app.status.set("Fit transit called off: the planet changed while it waited for the ephemeris. "
                                "Press Fit transit again for this planet.")
            queued = None
        if queued:
            # 2.4.0 fit-in F2 (m787): Fit transit was pressed during the lookup: it runs now (with no ephemeris
            # found it fits as it would have without one: no O − C)
            if not self.app.busy:
                self.fit(with_flagged=bool(queued.get("with_flagged")))
                return
            self.app.status.set("The ephemeris is in; press Fit transit when the current job ends.")
        if not self.app.busy:
            name = planet.get("name") or "the planet"
            self.draw(placeholder=f"{name}, {self._report_date()}, {len(rep['t'])} points from "
                                  f"{report_software(rep.get('header')) or 'the report'}: set the detrend and press "
                                  "Fit transit.")   # 2.3.2 (item 2)
            lead = ("Ephemeris in." if want_eph and found else "No ephemeris found." if want_eph else "")
            if pos_asked:
                lead = (rep["time_note"] if radec is not None else JD_UTC_NOT_CONVERTED.lstrip("⚠ ")) + \
                    (" " + lead if lead else "")
            self._notes_text([("warn" if pos_asked and radec is None else "info",
                               (lead or "Ephemeris in.") + " Set the detrend and press Fit transit.")])
        else:
            self.draw(placeholder="Press Fit transit when the current job ends.")

    def _data(self):
        """(t BJD_TDB, flux, err, airmass, meta for files) from the chosen source."""
        app = self.app
        if self.report is not None:
            r = self.report
            am = r["airmass"] if r["airmass"] is not None else np.full(len(r["t"]), np.nan)
            h = r["header"]
            meta = {"obscode": h.get("OBSCODE", ""), "obsdate": self._report_date(), "lat": h.get("OBSLAT", ""),
                    "lon": h.get("OBSLON", ""), "elev": h.get("OBSELEV", ""), "exposure": h.get("EXPOSURE_TIME", ""),
                    "binning": h.get("BINNING", ""), "filter": h.get("FILTER", "CV"), "notes": h.get("NOTES", ""),
                    "source": os.path.basename(r.get("path", "")),
                    "from_report": True}   # 2.4.0 (#122, Fable S5): its fit CSV is saved alone
            t = np.asarray(r["t"])
            # 2.2.13: a report has no flip segment. Use the flip SHOBS-P wrote into its NOTES, else, when the user ticks
            # "meridian flip at the largest gap", the middle of the largest gap (never guessed on its own).
            self._data_extra = {"after_flip": None, "flip_source": "", "flagged": None}
            t_flip = tc.report_flip_time(h)
            source = "from the report's notes"
            if t_flip is None and self.flip_at_gap.get():
                t_flip = tc.flip_from_gap(t)
                source = "the report's largest gap, marked as the flip by the user"
            if t_flip is not None:
                self._data_extra.update(after_flip=t >= t_flip, flip_source=source)
            err = np.asarray(r["err"], dtype=float)
            S = tc.report_error_scale(h)
            if S:
                # 2.4.0 (Fable P2-2): a SHOBS-P report's ERR is the measured error x S (its NOTES); the refit starts
                # from the measured errors, so S and beta are not applied twice
                err = err / S
            return t, np.asarray(r["flux"]), err, am, meta
        night = self.night.get()
        obs = [o for o in app._usable() if o.night == night]
        if len(obs) < 20:
            # 2.4.0 (#146, Fable R1 M4): when flagged frames are why, say so and name the way out
            cut = sum(1 for o in app.observations if o.night == night and math.isfinite(o.mag)
                      and core.RING_CUT_FLAG in str(o.flag or "").split() and o not in obs)
            if night and cut:
                raise ValueError(
                    f"{night}: {len(obs)} usable points: {cut} frame{'s are' if cut != 1 else ' is'} flagged "
                    f"'{core.RING_CUT_LABEL}' (the target's sky ring runs past the frame edge there). Use a smaller "
                    "sky-out radius on the Photometry page and run photometry again, or untick Leave flagged points "
                    "out on the Output page to fit them as they are.")
            raise ValueError(f"{night or 'No night'}: {len(obs)} usable points. Run photometry in Transits mode "
                             "first (or open an exoplanet report).")
        ra, dec = app.target_radec_deg()
        if not (app.lat.get().strip() and app.lon.get().strip()):
            raise ValueError("Enter your site's latitude and longitude on the Input page first (they are needed "
                             "for BJD times).")
        lat, lon = float(app.lat.get()), float(app.lon.get())
        jd = np.array([o.jd for o in obs])
        t = core.convert_times(jd, "BJD_TDB", ra, dec, lat, lon)
        mag = np.array([o.mag for o in obs])
        scint = app._scint_setup() if hasattr(app, "_scint_setup") else None
        merr = np.array([core.point_err(o, scint) for o in obs])
        ref = np.median(mag)
        flux = 10 ** (-0.4 * (mag - ref))
        err = np.abs(flux * merr * 0.4 * math.log(10))
        am = np.array([o.airmass if o.airmass is not None else np.nan for o in obs], dtype=float)
        exps = [o.exptime for o in obs if o.exptime]
        from datetime import datetime, timezone
        utc = datetime.fromtimestamp((float(jd.min()) - 2440587.5) * 86400.0, tz=timezone.utc)
        meta = {"obscode": app.observer.get().strip(), "obsdate": utc.strftime("%d-%b-%Y").upper(),
                "lat": f"{lat:.4f}", "lon": f"{lon:.4f}", "elev": app.elevation.get().strip(),
                "exposure": f"{np.median(exps):.1f}" if exps else "", "binning": "1x1",   # 2.2.19 (#27): _binning_meta
                "filter": obs[0].filt or "CV", "notes": app.notes.get().strip(),
                "aperture": f"r {app.radius.get():g} px, sky {app.sky_in.get():g}-{app.sky_out.get():g} px",
                "comps": ", ".join(app.active_comps or app.comps_used), "source": f"night {night}",
                "scint": app._scint_note() if hasattr(app, "_scint_note") else ""}
        # 2.2.15 (item 11): the ExoFOP notes' telescope/camera, pixel scale and aperture for this night.
        try:
            eq = app.exofop_equipment(night)
        except Exception:
            eq = {}
        if eq:
            meta.update(telescope=eq.get("telescope", ""), scale_arcsec=eq.get("scale"), radius_px=eq.get("radius_px"),
                        bin=eq.get("binning"), camera_bin=eq.get("camera_bin", 1), superpixel=eq.get("superpixel", 1),
                        sky=eq.get("sky", ""))
        # 2.2.19 (#27): #BINNING is how the camera binned the frames; SHOBS-P's own Binning goes into the notes.
        self._binning_meta(meta, obs, eq)
        try:
            self._repro_meta(meta, obs, night, t)   # 2.2.19 (#39, #40): gain and the run's settings
        except Exception as exc:
            meta.pop("repro", None)
            app.log(f"Settings record skipped: {exc}")
        try:
            meta["comp_noise"] = core.comp_noise_warning(obs)  # 2.2.8
        except Exception:
            meta["comp_noise"] = None
        # 2.2.13: the flip segment (frames after a meridian flip or rotator move, as on the Variables side), and the
        # night's cloud-flagged frames that the fit leaves out: the cautions say when they emptied a baseline, and
        # "Refit with flagged frames" can put them back. Only cloud: saturated, drifted or comp-less frames are not
        # measurements to put back. Nothing here needs the images, a plate solution or header pointing.
        after = np.array([o.segment == "flip" for o in obs], dtype=bool)
        extra = {"after_flip": after if (after.any() and (~after).any()) else None,
                 "flip_source": "the frames' flip segment", "flagged": None,
                 "jd": jd,   # 2.2.17 (item 5): JD UTC beside BJD_TDB, for the trim's local clock times
                 "obs": np.array(obs, dtype=object)}   # 2.4.0 (#35): the frames, for the robustness re-measure
        used = {id(o) for o in obs}
        clouded = putback_frames(app.observations, night, used)
        if clouded:
            cjd = np.array([o.jd for o in clouded])
            cmag = np.array([o.mag for o in clouded])
            cflux = 10 ** (-0.4 * (cmag - ref))          # the same reference as the clear frames
            cerr = np.abs(cflux * np.array([core.point_err(o, scint) for o in clouded]) * 0.4 * math.log(10))
            cam = np.array([o.airmass if o.airmass is not None else np.nan for o in clouded], dtype=float)
            extra["flagged"] = {"t": core.convert_times(cjd, "BJD_TDB", ra, dec, lat, lon), "jd": cjd, "flux": cflux,
                                "err": cerr, "airmass": cam, "after_flip": np.array([o.segment == "flip" for o in clouded],
                                                                                    dtype=bool),
                                "label": flagged_label(clouded),   # Fable P240-14; 2.4.0 (#146)
                                "obs": np.array(clouded, dtype=object),   # 2.4.0 (#35)
                                "ring_cut": ring_cut_info(clouded)}   # 2.4.0 (#146)
        # 2.2.16 (item 6): each comp's instrumental magnitude in every frame, for the leave-one-comp-out check
        # (comps only: nothing here needs a plate solution, header pointing or a color camera).
        try:
            sel = list(app.active_comps or app.comps_used)
            # 2.3.5 (review S5), 2.4.0 fit-in F4 (#79 item 4): a comp the photometry left out of the whole night (not in
            # every frame, or over the linear limit) is no part of the fit's ensemble.
            try:
                out_night = set((app._night_info(night) or {}).get("night_out") or [])
            except Exception:
                out_night = set()
            sel = [n for n in sel if n not in out_night]
            if len(sel) >= 2:
                try:
                    aliases = app._star_aliases()
                except Exception:
                    aliases = None

                def insts(points):
                    return np.array([[core.star_inst(o, n, app.comps_used, aliases) for n in sel] for o in points],
                                    dtype=float).reshape(len(points), len(sel))
                extra["comp_mags"], extra["comp_names"] = insts(obs), sel
                if extra.get("flagged") is not None:
                    extra["flagged"]["comp_mags"] = insts(clouded)
        except Exception:
            extra.pop("comp_mags", None)
        # 2.4.0 (#146, Fable R1 m2): with Leave flagged points out unticked, sky-ring-cut frames are IN the fit: named
        in_fit = [k for k, o in enumerate(obs) if core.RING_CUT_FLAG in str(o.flag or "").split()]
        meta.pop("ring_cut_in_fit", None)
        if in_fit:
            meta["ring_cut_in_fit"] = {"obs": [obs[k] for k in in_fit], "t": np.asarray(t, dtype=float)[in_fit]}
        self._data_extra = extra
        return t, flux, err, am, meta

    def _binning_meta(self, meta: dict, obs, eq: dict) -> None:
        """2.2.19 (#27): meta["binning"] = the camera's binning (core.camera_binning: XBINNING/YBINNING, MicroObservatory
        2x2, else 1x1) from the night's own frames (the Input page's lights when those cannot be read);
        meta["camera_binning"] for the ExoFOP notes; SHOBS-P's processing bin appended to meta["notes"]."""
        app = self.app
        paths = [o.path for o in obs[:3] if getattr(o, "path", "")]
        found = None
        for path in paths:
            try:
                head = core.read_header(path)
            except Exception:
                head = None
            if head:
                found = core.camera_binning(path, head)
                break
        if found is None:
            # Review: the Input page's lights only when they are this night's camera (the night's stored instrument
            # name, as exofop_equipment checks); a loaded series' night may come from other equipment.
            night = obs[0].night if obs else ""
            stored = str((app._night_info(night) if night else {}).get("instrument") or "").strip()
            try:
                lights = list(app._lights()[:1])
            except Exception:
                lights = []
            for path in lights:
                try:
                    head = core.read_header(path) or {}
                except Exception:
                    continue
                live = " / ".join(p for p in (str(head.get(k) or "").strip() for k in ("TELESCOP", "INSTRUME")) if p)
                if stored and live == stored:
                    found = core.camera_binning(path, head)
        if found is None:
            found = core.camera_binning(paths[0] if paths else "", {})   # a MOBS_ file name still counts
        xb, yb, how = found
        meta["binning"] = f"{xb}x{yb}"
        meta["camera_binning"] = f"{xb}x{yb}" + (" (assumed: no binning keyword in the headers)" if how == "assumed"
                                                 else " (MicroObservatory)" if how == "MicroObservatory" else "")
        try:
            pbin = int((eq or {}).get("binning") or app.binning.get() or 1)
        except Exception:
            pbin = 1
        try:
            superpixel = int((eq or {}).get("superpixel") or (1 if app.pattern.get() == core.MONO else 2))
        except Exception:
            superpixel = 1
        if superpixel == 2:
            note = (f"SHOBS-P processing bin {pbin} (OSC superpixel base: {2 * pbin}x{2 * pbin} camera pixels per "
                    "measured pixel)")
        else:
            note = f"SHOBS-P processing bin {pbin} (mono: {pbin}x{pbin} camera pixels per measured pixel)"
        meta["processing_bin"] = note
        meta["notes"] = (meta.get("notes", "") + " | " if meta.get("notes") else "") + note

    def _repro_meta(self, meta: dict, obs, night: str, t) -> None:
        """2.2.19 (#39, #40): what a problem night needs to be reproduced, from the night's stored setup (what the
        photometry was measured with, not what the boxes say now): meta["gain"] (gain and its source),
        meta["repro"] = {name: text} (aperture, bins, comps, check, frames left out, calibration, gain), and
        meta["frame_t"] = (BJD_TDB of the fitted frames, their frame numbers) for trimmed frames."""
        app = self.app
        setup = app._night_info(night) if night else {}
        pn = setup.get("photon_noise") or getattr(app, "_noise_model", None) or {}
        meta["gain"] = gain_note(pn)
        rep = {}
        radius, s_in, s_out = setup.get("radius"), setup.get("sky_in"), setup.get("sky_out")
        pbin = setup.get("binning") or app.binning.get()
        if radius:
            ap = f"r {radius:g} px, sky {s_in:g}-{s_out:g} px" if s_in and s_out else f"r {radius:g} px"
            rep["aperture"] = ap + f" (at processing bin {pbin})"
            meta["aperture"] = ap      # what was measured (the boxes may have changed since; #41)
        rep["bin"] = (f"camera {meta.get('binning', '?')}; " + str(meta.get("processing_bin") or f"processing bin {pbin}"))
        comps = list(app.active_comps or setup.get("comps") or app.comps_used)
        rep["comps"] = ", ".join(comps) if comps else "none recorded"
        # 2.3.0 (item 10): 'measured:' is what this night really measured (not the series' comp list, which can name
        # comps of other nights), with comps measured as spares and comps missing from some frames (#50).
        try:
            measured = app.measured_comps_text(night)
        except Exception:
            measured = ", ".join(setup.get("comps") or app.comps_used)
        if app.active_comps:
            rep["comps"] += f" (Use comps choice; measured: {measured})"
        elif measured and measured != rep["comps"]:
            rep["comps"] += f" (measured: {measured})"
        # 2.3.0 (#50): frames the photometry run skipped, and why (before only in the log)
        skips = setup.get("skipped") or []
        if skips:
            by_why = {}
            for s in skips:
                by_why.setdefault(core.skip_reason_word(s.get("why", "")), []).append(s.get("frame", ""))

            def labs_text(labs):
                try:
                    return frame_ranges([int(str(x).lstrip("#")) for x in labs])
                except ValueError:
                    return ", ".join(str(x) for x in labs)
            rep["skipped"] = "; ".join(f"{why}: {labs_text(labs)}" for why, labs in by_why.items())
        flips = setup.get("flip_like") or []
        if flips:
            rep["flip_like"] = "; ".join(f"field turned {fl['turn']:.0f} deg between frames {fl['before']} and "
                                         f"{fl['after']} on an alt-az night (a meridian flip? check Mount)"
                                         for fl in flips)
        check = setup.get("check") if "check" in setup else app.check_used
        rep["check"] = check or "none"
        if setup.get("aperture_mm"):   # 2.3.1 (nit): recorded in the night's setup from 2.3.1 on
            try:
                rep["aperture_mm"] = f"{float(setup['aperture_mm']):g} mm"
            except (TypeError, ValueError):
                pass
        # Frame numbers: the number at the end of each light's file name (as Blink shows it), else the frame's place
        # in the night's measured frames.
        night_obs = sorted([o for o in app.observations if o.night == night], key=lambda o: o.jd)
        nums = dict(zip((id(o) for o in night_obs), frame_numbers([getattr(o, "path", "") for o in night_obs])))
        used = {id(o) for o in obs}
        out_by = {}
        for o in night_obs:
            if id(o) not in used:
                why = (o.flag or "no magnitude").split()[0] if (o.flag or not math.isfinite(o.mag)) else "left out"
                out_by.setdefault(why, []).append(nums[id(o)])
        rep["left_out"] = "; ".join(f"{why} {frame_ranges(v)}" for why, v in sorted(out_by.items())) or "none"
        meta["frame_t"] = (np.asarray(t, dtype=float), np.array([nums[id(o)] for o in obs]))
        masters = setup.get("masters") or []
        cal = "; ".join(str(m) for m in masters) if masters else "none recorded"
        dexp = getattr(getattr(app, "masters", None), "dark_exptime", None)
        if dexp and any("dark" in str(m) for m in masters):
            cal += f"; dark EXPTIME {dexp:g} s"
        rep["calibration"] = cal
        rep["gaia"] = setup.get("gaia_release") or "DR3 (measured before 2.4.0)"   # 2.4.0 step 9b (#69)
        try:
            g_words = app.series_gaia_words()   # 2.4.0 Fable G-4
        except Exception:
            g_words = []
        if g_words:
            rep["gaia_comps"] = "; ".join(g_words)
        rep["gain"] = meta["gain"]
        if sky_check_line(pn):
            rep["gain_check"] = sky_check_line(pn)   # 2.4.0 (#104)
        if pn.get("flux_check"):
            rep["flux_check"] = str(pn["flux_check"])   # 2.4.0 (#104)
        stack = setup.get("stack") if isinstance(setup.get("stack"), dict) else None
        if stack and int(stack.get("n") or 1) > 1:   # 2.3.0 (#54): the points are stacks of N frames
            import stack_core
            rep["stack"] = stack_core.stack_words(stack)
            meta["stack"] = dict(stack)
        meta["repro"] = rep

    def settings_lines(self, meta: dict | None = None, result: dict | None = None) -> list:
        """2.2.19 (#40): the full settings block (log and <report stem>_settings.txt): one 'Name: value' per line."""
        meta = meta if meta is not None else (self.meta_for_files or {})
        r = result if result is not None else (self.result or {})
        rep = dict(meta.get("repro") or {})
        if not rep:
            return []
        lines = [f"Source: {meta.get('source', '')}", f"Aperture: {rep.get('aperture', 'not recorded')}",
                 f"Binning: {rep.get('bin', '')}", f"Comps: {rep.get('comps', '')}", f"Check: {rep.get('check', '')}",
                 f"Frames skipped at photometry (reason: frame numbers): {rep.get('skipped', 'none')}",   # 2.3.0 (#50)
                 f"Frames left out (flag: frame numbers): {rep.get('left_out', 'none')}",
                 f"Frames trimmed: {self._trimmed_frames(meta, r) or 'none'}",
                 self.left_out_settings_line(meta, r),   # 2.4.0 fit-in F3 (#117)
                 "Detrend: " + tc.detrend_text(r.get("detrend"))
                 + (" (Auto, the lowest BIC)" if r.get("detrend_choice") else ""),
                 f"Calibration: {rep.get('calibration', '')}", rep.get("gain") or "Gain: not recorded"]
        if rep.get("gaia"):
            lines.append(f"Gaia release: {rep['gaia']}")   # 2.4.0 step 9b (#69)
        if rep.get("gaia_comps"):
            lines.append(f"Gaia DR4 on the comps when chosen: {rep['gaia_comps']}")   # 2.4.0 Fable G-4
        if rep.get("gain_check"):
            lines.append(rep["gain_check"])   # 2.4.0 (#104): EGAIN nights, the sky's own measurement
        if rep.get("flux_check"):
            lines.append(rep["flux_check"])   # 2.4.0 (#104): against the SHOBS-FLUX camera profile
        if meta.get("scint"):
            lines.append(f"Scintillation (this fit's error bars): {meta['scint']}")   # 2.3.1 (nit)
        if rep.get("aperture_mm"):
            lines.append(f"Telescope aperture box when the night was measured: {rep['aperture_mm']}")   # 2.3.1
        if rep.get("flip_like"):
            lines.append(f"Field turn: {rep['flip_like']}")   # 2.3.6: no "Warning:" level word   # 2.3.0 (item 10)
        if rep.get("stack"):   # 2.3.0 (#54)
            lines.append(f"Stacking: {rep['stack']} (sigma-clipped mean, whole-pixel shifts, never across a flip)")
        wf = r.get("with_flagged")
        if wf:
            lines.append(f"Flagged frames put back: {wf['n']} {wf['label']} (error bars x{wf['factor']:g})")
        if tc.comp_error_line(r):   # 2.4.0 fit-in F4 (#35): the statistical and the comps error terms
            lines.append("Result with both error terms: " + tc.comp_error_line(r, ascii_only=True))
        if r.get("robust"):   # 2.4.0 step 6b (#35)
            lines.append(tc.robustness_text(r["robust"], ascii_only=True).replace("Robustness check (",
                                                                                  "Robustness check: (", 1))
            for row in r["robust"]["rows"]:
                lines.append(f"  {row['label']}: depth {row['depth'] * 100:.3f} %, Tc {row['tc']:.6f}, "
                             f"rms {row['rms'] * 1000:.2f} ppt, {row['n']} points"
                             + (f", detrend {row['detrend']}" if row.get("detrend") else "")   # 2.4.0 (#170)
                             + (", flip step kept" if row.get("step") else "")
                             + (f" (ON A FIT LIMIT: {tc.bound_words(row['bound'], ascii_only=True)})"
                                if row.get("bound") else ""))   # 2.4.0 (#145)
        return lines

    @staticmethod
    def _trimmed_frames(meta: dict, r: dict) -> str:
        trim = (r or {}).get("trim") or meta.get("trim")
        ft = meta.get("frame_t")
        if not trim or ft is None or not len(trim.get("t", [])):
            return ""
        tt, nums = ft
        cut = np.asarray(trim["t"], dtype=float)
        hit = [int(n) for tv, n in zip(tt, nums) if np.any(np.abs(cut - tv) < 1e-7)]
        return frame_ranges(hit) if hit else f"{len(cut)} frames"

    def _findings_apply(self) -> bool:
        """2.3.6 (review S3): the last run's findings belong to this fit only when it is of that run's night."""
        if self.report is not None:
            return False
        try:
            return bool(self.night.get()) and self.night.get() == getattr(self.app, "run_findings_night", None)
        except Exception:
            return False

    def settings_note(self, meta: dict, r: dict) -> str:
        """2.2.19 (#40): the compact one-line form for a report's #NOTES (ASCII)."""
        rep = meta.get("repro") or {}
        if not rep:
            return ""
        # 2.2.19 (r2: S6): only aperture/sky (bin), frames left out, detrend and gain; comps, check and calibration
        # are in <report stem>_settings.txt and the log (the NOTES line had grown to ~1.4 kB).
        parts = [rep.get("aperture", "").replace(" (at processing bin", " (bin")]
        if rep.get("left_out") and rep["left_out"] != "none":
            parts.append("left out " + rep["left_out"])
        tr = self._trimmed_frames(meta, r)
        if tr:
            parts.append("trimmed " + tr)
        parts.append("detrend " + tc.detrend_text(r.get("detrend")) + (" (auto, BIC)" if r.get("detrend_choice") else ""))
        if rep.get("stack"):   # 2.3.0 (#54): "points are stacks of N frames (effective exposure X s)"
            import stack_core
            parts.append(stack_core.report_note(meta.get("stack")))
        gain = str(rep.get("gain", "") or "")
        if "(header EGAIN)" not in gain:
            gain = gain.split(" (")[0]
        parts.append(gain)
        if self._findings_apply():   # 2.3.6 (#79 item 2)
            parts.append(self.app.run_findings_note())
        return "SHOBS-P settings: " + "; ".join(p for p in parts if p)

    # ---- fit -------------------------------------------------------------------------------
    def _part_time_comp_text(self) -> str:
        """2.3.5 (m791): one ⚠ line naming each chosen comp the run left out of some (not all) of this night's frames
        ("" when none, or for a loaded report). The check star is not a comp and is not named here."""
        if self.report is not None:
            return ""
        app = self.app
        try:
            night = self.night.get()
            info = app._night_info(night) or {}
        except Exception:
            return ""
        chosen = set(app.active_comps or app.comps_used or [])
        whole = set(info.get("night_out") or [])
        # A comp lost in a frame or two (a cosmic ray, a brief edge clip) moves nothing: no caution for it (house
        # rule: ⚠ only for what needs action). PART_TIME_MIN_SHARE of the night's frames, and at least 3.
        n_night = sum(1 for o in app.observations if o.night == night)
        least = max(3, int(math.ceil(PART_TIME_MIN_SHARE * n_night)))
        parts = []
        for name, rec in (info.get("comp_drops") or {}).items():
            if name == "check" or name not in chosen or name in whole:
                continue
            frames = rec.get("frames") or []
            if len(frames) < least:
                continue
            what = ", ".join(rec.get("reasons") or {}) or "off the frame edge"
            try:
                span = app._frame_ranges(frames)
            except Exception:
                span = f"{len(frames)}"
            parts.append(f"{name} is missing in {len(frames)} frame{'s' if len(frames) != 1 else ''} ({what}; "
                         f"frames {span})")
        if not parts:
            return ""
        return ("; ".join(parts) + ". The comp ensemble changes partway through the night, which can move the "
                "depth and Tc. Leave that comp out with Use comps… if the fit looks off.")

    def fit(self, auto: bool = False, with_flagged: bool = False):
        if getattr(self, "_checking", False):
            # 2.2.16 (item 6, review): the comp check runs right after "Done"; a status line, not a modal box, and
            # before any question (round 2).
            if not auto:
                self.app.status.set("Still checking the comps (a few seconds); Fit transit again when it is done, "
                                    "or Cancel the check.")
            return
        # 2.2.12: a report's ephemeris is still being looked up. 2.4.0 fit-in F2 (m787, John 24 Nov): a press now is
        # kept and the fit starts when the ephemeris lands (_ephemeris_found); it honours the press, so the fit
        # still never starts without the button (2.3.2 item 2).
        if self.report is not None and getattr(self, "_eph_pending", None) is self.report:
            if not auto:
                self._fit_queued = {"report": self.report, "with_flagged": with_flagged,
                                    "planet": (self.current_planet() or {}).get("name")}
                self.app.status.set(EPH_WAIT)
                self.draw(placeholder=EPH_WAIT)
            return
        self._fit_queued = None
        if self.report is None:
            self._trim_source_check()   # review: a series change drops the trim
        self._update_airmass_box()   # 2.4.0 (#96): the box never says airmass when the data have none
        planet = self._with_saved_priors(self.current_planet())   # 2.4.0 fit-in F4 (#93)
        if not planet:
            if not auto:   # Fable review S-2: Fit is greyed with this reason; a backstop only
                self.app.status.set(NO_PLANET_WHY)
            return
        try:
            self._data_extra = {}
            t, flux, err, am, meta = self._data()
            self._pending_status_src = self._frame_status_source(t)   # 2.4.0 (#122): the light-curve CSV's in_fit
            # 2.2.17 (item 5): trimmed spans are left out of everything below (kept in memory; Clear trim).
            self._time_map = self._time_map_for(t)
            t, flux, err, am, trim = self._apply_trim(t, flux, err, am)
            if trim:
                meta["trim"] = trim
            # 2.4.0 fit-in F3 (#117): points the user left out as single-point outliers stay out, like the trim
            t, flux, err, am = self._apply_left_out(t, flux, err, am, meta)
        except Exception as exc:
            if auto:
                self._notes_text([("info", str(exc))])
            else:
                messagebox.showerror("SHOBS-P", str(exc))
            return
        planet = dict(planet, ld_band=meta.get("filter"))   # 2.2.17 (item 1): Sloan limb darkening for SG/SR/SI/SZ
        # 2.2.9: no predicted transit during these data -> say so instead of fitting (Tessa's 10-minute run was
        # fitted 27 h from any transit). "Fit anyway" stays possible.
        tf = np.asarray(t, dtype=float)
        tf = tf[np.isfinite(tf)]
        chk = tc.transit_window_check(float(tf.min()), float(tf.max()), planet) if tf.size else None
        if chk is not None and not chk["overlap"]:
            when = (f"{abs(chk['hours']):.1f} h {'after' if chk['hours'] > 0 else 'before'} the "
                    f"{'last' if chk['hours'] > 0 else 'first'} point (Tc {chk['tc']:.4f} BJD_TDB)")
            text = (f"No transit of {planet.get('name') or 'this planet'} is predicted during these data. "
                    f"The nearest predicted transit is {when}. A transit fit cannot measure anything here; if this "
                    "was a variability run, use Variables mode.")
            arrow = (f"Nearest predicted transit: {abs(chk['hours']):.1f} h after the last point →"
                     if chk["hours"] > 0 else
                     f"← Nearest predicted transit: {abs(chk['hours']):.1f} h before the first point")
            preview = (t, flux, arrow)
            if auto:
                self.result = None
                self._fill_table()
                self.draw(preview=preview)
                self._notes_text([("warn", text), ("info", "Fit transit fits it anyway.")])
                self.app.log("Transit fit: " + text)
                return
            if not messagebox.askyesno("SHOBS-P", text + "\n\nFit anyway?", default=messagebox.NO):   # 2.3.5 (m790)
                self.result = None
                self._fill_table()
                self.draw(preview=preview)
                self._notes_text([("warn", text)])
                return
        # 2.3.5 (m791): a chosen comp missing in part of the night goes into this fit's notes (and so its reports).
        self._part_time_note = self._part_time_comp_text()
        if auto:
            if self.app.busy:
                return
            self.app.log("Transit fit: starting by itself on the " + ("loaded report" if self.report is not None
                                                                        else "new photometry") + " (Cancel stops it).")
        if not self.app._start_job("Fitting the transit…"):
            return
        try:   # 2.2.20 (review): an error before the worker starts must not leave the run lock or the bar stuck
            self._pending_signature = self._signature()
            self._pending_settings = self._settings_key()   # 2.4.0 (#98)
            steps = MCMC_CHOICES.get(self.mcmc.get(), 3000)
            # 2.4.0 (#103): Auto, or the choice picked (airmass, time slope, time curve)
            dkey = self.detrend_key()
            auto = dkey == tc.DETREND_AUTO
            da, dt, dq = (True, False, False) if auto else tc.detrend_flags(dkey)
            # 2.2.13: the flip segment, and the flagged frames (left out and listed, or put back with doubled errors).
            extra = dict(self._data_extra or {})
            after = extra.get("after_flip")
            fl = extra.get("flagged")
            flagged_mask, excluded, label = None, None, "flagged"
            if fl is not None and len(fl["t"]):
                label = fl.get("label") or "flagged"
                if with_flagged:
                    n0 = len(t)
                    t = np.concatenate([np.asarray(t, dtype=float), fl["t"]])
                    flux = np.concatenate([np.asarray(flux, dtype=float), fl["flux"]])
                    err = np.concatenate([np.asarray(err, dtype=float), fl["err"]])
                    am = np.concatenate([np.asarray(am, dtype=float), fl["airmass"]])
                    if after is not None or fl["after_flip"].any():
                        base_after = after if after is not None else np.zeros(n0, dtype=bool)
                        after = np.concatenate([base_after, fl["after_flip"]])
                    flagged_mask = np.r_[np.zeros(n0, dtype=bool), np.ones(len(fl["t"]), dtype=bool)]
                else:
                    excluded = {"t": fl["t"], "jd": fl["jd"], "label": label,
                                "ring_cut": fl.get("ring_cut")}   # 2.4.0 (#146): named in the notes
            if after is not None and not (np.any(after) and not np.all(after)):
                after = None
            # 2.2.16 (item 6): the same data and settings for the leave-one-comp-out check after the fit (photometry
            # with 2+ comps only; a report has no per-comp data).
            self._loo_pending = None
            cmags = extra.get("comp_mags")
            if self.report is None and cmags is not None and np.ndim(cmags) == 2 and np.shape(cmags)[1] >= 2:
                if flagged_mask is not None:
                    fc = (fl or {}).get("comp_mags")
                    cmags = np.vstack([cmags, fc]) if fc is not None and np.shape(fc)[1:] == np.shape(cmags)[1:] else None
                if cmags is not None and len(cmags) == len(t):
                    self._loo_pending = {"t": t, "flux": flux, "err": err, "am": am, "after": after,
                                         "flagged_mask": flagged_mask, "comp_mags": cmags,
                                         "names": list(extra.get("comp_names") or []), "planet": planet,
                                         "da": da, "dt": dt, "dq": dq}
            # 2.4.0 (#35): the same data and settings, kept for the Robustness check button after the fit
            obs_fit = extra.get("obs")
            if obs_fit is not None and flagged_mask is not None:
                fo = (fl or {}).get("obs")
                obs_fit = (np.r_[np.asarray(obs_fit, dtype=object), np.asarray(fo, dtype=object)]
                           if fo is not None else None)
            cm_all = extra.get("comp_mags")
            if cm_all is not None and flagged_mask is not None:
                fc = (fl or {}).get("comp_mags")
                cm_all = (np.vstack([cm_all, fc]) if fc is not None and np.ndim(cm_all) == 2
                          and np.shape(fc)[1:] == np.shape(cm_all)[1:] else None)
            self._robust_pending = {
                "t": t, "flux": flux, "err": err, "am": am, "after": after, "flagged_mask": flagged_mask,
                "flagged": None if (with_flagged or fl is None or not len(fl.get("t", []))) else
                {k_: fl.get(k_) for k_ in ("t", "flux", "err", "airmass", "after_flip")},
                "comp_mags": cm_all if (self.report is None and cm_all is not None and np.ndim(cm_all) == 2
                                        and len(cm_all) == len(t)) else None,
                "names": list(extra.get("comp_names") or []), "planet": planet,
                "obs": obs_fit if (self.report is None and obs_fit is not None and len(obs_fit) == len(t)) else None,
                "night": self.night.get() if self.report is None else ""}
            flip_source = extra.get("flip_source", "")
            # 2.2.20 (#45): the flip time (halfway across the flip gap) for the fit CSV's segment column and header
            meta.pop("t_flip", None)
            if after is not None:
                try:
                    ta, af = np.asarray(t, dtype=float), np.asarray(after, dtype=bool)
                    meta["t_flip"] = 0.5 * (float(np.nanmax(ta[~af])) + float(np.nanmin(ta[af])))
                except Exception:
                    pass
            cancel = self.app._cancel
            self.prog_text.set("")   # 2.2.20 (item 3): the steps are the busy bar's words
            self.app._job_words("Fitting the transit: least-squares fit…")
            self._fitting = True
            self._show_progress()
            # 2.4.0 cleanup (B, F4 card 1): while the fit runs the page no longer says "press Fit transit"
            # 2.4.0 cleanup regression (card 1): a fit that runs in the window's process says so on the page
            _slow = fit_process.in_window_note()
            self._notes_text([("info", FIT_RUNNING)] + ([("info", _slow)] if _slow else []))
            if self.result is None:
                self.draw(placeholder=FIT_RUNNING)
            app = self.app

            def progress(phase, done, total, label=None, sub=None):
                app.call_ui(self._progress, phase, done, total, label, sub)

            src_planet = (self.report or {}).get("planet") if self.report is not None else None
            # Fable S4: a lookup that got no answer this session is not tried again for 10 minutes
            failed_at = self.__dict__.setdefault("_rp_lookup_failed", {})
            pname = str((planet or {}).get("name") or "")
            want_rp = (planet is not None and "k_published" not in planet and pname
                       and time.monotonic() - failed_at.get(pname, -1e9) > 600)

            good = self.__dict__.setdefault("_rp_lookup_good", {})
            if want_rp and pname in good:   # re-review nit: a hand-typed planet's answer, kept for this session
                planet["k_published"], planet["depths_listed"] = good[pname]
                want_rp = False

            def keep_rp(ks, ds, ok):
                if not ok:
                    failed_at[pname] = time.monotonic()
                    app.log(f"Published sizes for {pname} not available (the NASA Exoplanet Archive did not answer, "
                            "and none are cached): the size check uses the planet's one Rp/R* for now.",
                            keep_status=True)
                    return
                good[pname] = (ks, ds)
                for target in (src_planet, getattr(app, "planet_info", None)):
                    if (isinstance(target, dict) and target is not planet and _norm(target.get("name")) == _norm(pname)
                            and "k_published" not in target):
                        target["k_published"], target["depths_listed"] = ks, ds

            def work():
                try:
                    if want_rp:
                        # 2.4.0 (#70): a report's planet (or one typed by hand) has no published list yet: fetch
                        # every published Rp/R* once (cached), so the size check has its range
                        app.call_ui(app._job_words, "Fitting the transit: looking up the published sizes…")
                        ks, ds, ok = tc.published_rp_cached(pname, timeout=10, with_status=True)
                        planet["k_published"], planet["depths_listed"] = ks, ds
                        app.call_ui(keep_rp, ks, ds, ok)   # Fable N9: the page's dicts change on the Tk thread
                    # 2.4.0 cleanup (#118): in the helper process, so the window keeps its speed
                    result = fit_process.call(tc.fit_transit, t, flux, err, am, planet,
                                              fallback_note=lambda w: app.call_ui(self._say_in_window, w),
                                              detrend_airmass=da, detrend_time=dt,
                                            detrend_curve=dq, detrend_auto=auto,
                                            mcmc_steps=steps, progress=progress, cancel=cancel,
                                            log=lambda m: app.call_ui(app.log, m), after_flip=after,
                                            flip_source=flip_source, flagged_mask=flagged_mask, flagged_label=label,
                                            excluded=excluded)
                    app.call_ui(self._fit_done, result, meta, None)
                except Exception as exc:
                    app.call_ui(self._fit_done, None, meta, (str(exc), traceback.format_exc()))

            threading.Thread(target=work, daemon=True).start()
        except Exception:
            self._fitting = False
            self.app._end_job()
            raise

    def _progress(self, phase, done, total, label=None, sub=None):
        """2.2.12: the burn-in and the steps are counted separately ("MCMC burn-in 600 of 1,000", then
        "MCMC step 1,200 of 3,000"), so the second count matches the MCMC menu. 2.2.20 (item 3): in the busy bar's
        words ("Fitting the transit: MCMC step… 1,200 of 3,000"), never a filling bar."""
        if self._fitting:
            self.app._job_words(fit_progress_words(phase, done, total, label, sub))

    def _clear_progress(self):
        """A new source: the last fit's message no longer applies (unless a fit is still running). 2.2.16 (item 6,
        review): a comp check still running belongs to the old fit: its progress and result lines stay off the page
        from now on (_loo_shown)."""
        if not self._fitting:
            self._loo_shown = False
            self.prog_text.set("")
            self._show_progress()
        self._update_robust_button()   # 2.4.0 (#35)

    def _show_target_lines(self):
        """The TESS TOI line and the ExoClock line under the Results row: shown while they have text, hidden (no
        empty line, and no empty row) while they have none. The TOI line stays above the ExoClock line."""
        try:
            toi, exo = self._tstat_labels["toi"], self._tstat_labels["exoclock"]
            if self.exoclock_line.get().strip():
                if not exo.winfo_manager():
                    exo.pack(anchor=W)
            elif exo.winfo_manager():
                exo.pack_forget()
            if self.toi_line.get().strip():
                if not toi.winfo_manager():
                    if exo.winfo_manager():
                        toi.pack(anchor=W, before=exo)
                    else:
                        toi.pack(anchor=W)
            elif toi.winfo_manager():
                toi.pack_forget()
            row = self.tstat_row
            if toi.winfo_manager() or exo.winfo_manager():
                if not row.winfo_manager():
                    row.pack(fill=X, side="bottom", before=self.results_row)
            elif row.winfo_manager():
                row.pack_forget()
        except Exception:
            pass

    def _show_progress(self):
        """2.2.10 (John): the row only while it has something to say. 2.2.20 (item 3): no bar here (the main
        window's busy bar shows a running fit or comp check); the row shows the result line."""
        try:
            self.prog_label.pack_forget()
            if self.prog_text.get():
                self.prog_label.pack(side=LEFT)
                self.prog_row.pack(fill=X, side="bottom", pady=(4, 0), before=self.results_row)
            else:
                self.prog_row.pack_forget()
        except Exception:
            pass

    def _wrap_result_line(self, width=None):
        """2.4.0 (John, 31 Dec): the result line's wrap width: the card's, less the series hint beside it."""
        try:
            if width is not None:
                self._card_width = int(width)
            room = getattr(self, "_card_width", 0)
            if room <= 1:
                return   # not laid out yet
            hint = self.series_hint_label.winfo_reqwidth() + 16 if self.series_hint.get() else 0
            self.prog_label.configure(wraplength=max(room - 40 - hint, 300))
        except Exception:
            pass

    def _fit_done(self, result, meta, error):
        self._fitting = False
        self.app._end_job()
        try:
            self._finish_fit(result, meta, error)
        finally:
            self._show_progress()
        # 2.4.0 (#35): the data this result was fitted on, for the Robustness check button
        pend, self._robust_pending = getattr(self, "_robust_pending", None), None
        self._robust_src = (result, pend) if (error is None and result is not None and result is self.result
                                              and pend) else None
        self._update_robust_button()
        # 2.2.16 (item 6): then the leave-one-comp-out check; it can never undo or fail the fit just shown.
        try:
            if error is None and result is not None and result is self.result:
                self._start_comp_check()
            else:
                self._loo_pending = None
        except Exception:
            self._loo_pending = None
        self._run_pending_refit()   # 2.2.17 (item 4): comps changed while this fit ran

    # ---- 2.2.16 (item 6): leave-one-comp-out check -----------------------------------------
    def _start_comp_check(self):
        """Refit once per comp with that comp left out (least squares, same priors and settings), in the
        background as the fit runs; the result adds cautions and the comp-choice spread to the notes and files."""
        job, self._loo_pending = getattr(self, "_loo_pending", None), None
        r = self.result
        if not job or r is None or self.report is not None or _state(r.get("verdict")) == "none":
            return
        if self.app.busy or not self.app._start_job("Checking the comps…"):
            return
        token = object()
        self._loo_token = token
        self._checking = True
        self._loo_shown = True
        self._loo_done_text = self.prog_text.get()
        m = int(np.shape(job["comp_mags"])[1])
        self.app._job_words(f"Checking the comps… 1 of {m}")   # 2.2.20 (item 3): the busy bar's words
        self._show_progress()
        app = self.app
        cancel = app._cancel
        summary = dict(r["summary"])
        fl_ = tuple(r.get("detrend_flags") or (job["da"], job["dt"], job.get("dq", False)))
        if ((r.get("detrend_choice") or {}).get("dropped_no_airmass") and job.get("am") is not None
                and not fl_[0]):
            # re-review R1: the main fit left out the frames without airmass; so do the comp check's refits
            keep = np.isfinite(np.asarray(job["am"], dtype=float))
            job = dict(job)
            for k_ in ("t", "flux", "err", "am", "after", "flagged_mask", "comp_mags"):
                if job.get(k_) is not None and len(job[k_]) == len(keep):
                    job[k_] = np.asarray(job[k_])[keep]

        def work():
            try:
                loo = fit_process.call(tc.leave_one_comp_out, job["t"], job["flux"], job["err"], job["am"], job["comp_mags"],
                                            job["names"], job["planet"], summary,
                                            # 2.4.0 (#103): the main fit's detrend, for the reference (and, picked by
                                            # hand, for every refit); with Auto a refit may choose its own (31 Dec)
                                            detrend_auto=bool(r.get("detrend_choice")),
                                            detrend_airmass=fl_[0], detrend_time=fl_[1], detrend_curve=fl_[2],
                                            after_flip=job["after"],
                                            # 2.3.0 (#8): the main fit's flip-step decision, for every refit
                                            flip_step=bool(r.get("flip")) if r.get("flip_test") or r.get("flip")
                                            else None,
                                            # 6c-2: a gated main step means every refit gates its own step
                                            flip_gated=bool(r.get("flip_test")) or not r.get("flip"),
                                            flagged_mask=job["flagged_mask"],
                                            progress=lambda j, n: app.call_ui(self._comp_progress, token, j, n),
                                            cancel=cancel, log=lambda msg: app.call_ui(app.log, msg),
                                            # cleanup review S7: a check run in the window says so
                                            fallback_note=lambda w: app.call_ui(self._say_in_window, w))
                app.call_ui(self._comp_check_done, token, r, loo, None)
            except Exception as exc:
                app.call_ui(self._comp_check_done, token, r, None, str(exc))

        threading.Thread(target=work, daemon=True).start()

    def _comp_progress(self, token, done, total):
        if token is getattr(self, "_loo_token", None) and getattr(self, "_checking", False):
            self.app._job_words(f"Checking the comps… {done} of {total}")   # 2.2.20 (item 3)

    def _comp_check_done(self, token, r, loo, error):
        if token is not getattr(self, "_loo_token", None):
            return
        self._drop_in_window()   # cleanup re-review S1
        self._checking = False
        self.app._end_job()
        done_text = getattr(self, "_loo_done_text", "")
        try:
            if (r is not self.result or self._signature() != self._fit_signature
                    or not getattr(self, "_loo_shown", True)):
                return   # the page shows another fit (or other data) now: its own text stays
            self.prog_text.set(done_text)
            if error is not None:
                if error == "Canceled":
                    self.app._discard_job_findings()   # 2.4.0 (#102, review S2)
                self.app.log(("Comp check canceled." if error == "Canceled" else f"Comp check skipped: {error}"))
                return
            if not loo:
                return
            r["comp_loo"] = loo
            # 2.4.0 fit-in F4 (#35, m755): the comp spread as a second error term on the result
            r["comp_err"] = loo.get("comp_err") or tc.comp_error(loo)
            r["flags"] = list(r.get("flags") or []) + list(loo["flags"])
            self._notes_text(tc.cautions(r["flags"], r.get("verdict")))
            self.app.log("Transit fit: " + loo["note"])
            two = tc.comp_error_line(r)
            if two:
                self.app.log("Transit fit: " + two)
            for level, text in loo["flags"]:
                if level == "warn":
                    self.app.log("Transit fit: " + text)
            flagged = [f["name"] for f in loo["fits"] if f.get("flagged")]
            if loo.get("unnamed"):
                flagged.append("comp choice")
            # m755, m793: the two error terms and the reference beside them (it was "depth spread …, Tc spread …")
            ref = tc.comp_reference_text(loo)
            self.prog_text.set(done_text + ("   " if done_text else "") + "Comps checked: "
                               + (tc.two_term_text(r) or f"depth spread {loo['depth_spread'] * 100:.2f} %, Tc spread "
                                                        f"{loo['tc_spread_s']:.0f} s")
                               + (f" ({ref})" if ref else "")
                               + (f" (stand out: {', '.join(flagged)})" if flagged else ""))
            self._show_comp_error_row()
            self._show_comp_driver()
        except Exception as exc:
            self.app.log(f"Comp check not shown: {exc}")
        finally:
            self._show_progress()
            try:
                # 2.2.16 (round-2 review): app.log sets the status line; end on a short summary instead.
                if error == "Canceled":
                    self.app.status.set("✔ Transit fit done; comp check canceled.")
                elif loo and r is self.result:
                    warned = any(lvl == "warn" for lvl, _x in loo["flags"])
                    self.app.status.set("✔ Transit fit done; comps checked"
                                        + (" — see the caution in the notes." if warned else "."))
                elif self.app.status.get() in ("Checking the comps…", ""):
                    self.app.status.set("✔ Transit fit done.")
            except Exception:
                pass
            self._run_pending_refit()   # 2.2.17 (item 4): comps changed while the check ran

    # ---- 2.4.0 step 6b (#35): the robustness check --------------------------------------------
    def _robust_why(self) -> str:
        """2.4.0 fit-in F2: Robustness check refits the fit on the page (one gate; it was set by hand here)."""
        job = self._job_why()
        if job:
            return job
        src = getattr(self, "_robust_src", None)
        if not (bool(src) and src[0] is self.result and self.result is not None):
            return "Fit the transit first: the robustness check refits the fit on the page."
        return ""

    def _robust_table_why(self) -> str:
        """2.4.0 (#171): Robustness results… shows the last check of the fit on the page."""
        return "" if (self.result or {}).get("robust") else "Press Robustness check first: this shows its results."

    def open_robustness_results(self):
        """2.4.0 (#171): the window with every refit of the check (one at a time: a new one replaces the old)."""
        r = self.result
        if not (r or {}).get("robust"):
            self.app.status.set(self._robust_table_why())   # the button is greyed with this reason; a backstop only
            return None
        old = getattr(self, "robust_window", None)
        if old is not None:
            try:
                old.win.destroy()
            except Exception:
                pass
        self.robust_window = RobustnessWindow(self.app, self, r)
        return self.robust_window

    def _job_why(self) -> str:
        """2.4.0 fit-in F2 (#79 item 6): why a Transit fit page job button is grayed now ('' = free): the comp check,
        or another job holding the run lock."""
        if getattr(self, "_checking", False):
            return COMP_CHECK_RUNNING
        if getattr(self, "_fitting", False) or getattr(self.app, "busy", False):
            return gate.BUSY_REASON
        return ""

    def _close_stale_robust(self):
        """2.4.0 (#171, Fable): the results window belongs to one fit; it goes when that fit leaves the page."""
        w = getattr(self, "robust_window", None)
        if w is not None and w.result is not self.result:
            self.robust_window = None
            try:
                w.win.destroy()
            except Exception:
                pass

    def _update_robust_button(self):
        self._close_stale_robust()
        _refresh_gates(self.app)
        if getattr(self.app, "gates", None) is None or not self.app.gates.is_gated(self.robust_button):
            try:
                self.robust_button.state(["disabled"] if self._robust_why() else ["!disabled"])
            except Exception:
                pass

    def robustness_check(self):
        """Refit the shown fit over reasonable reduction choices (least squares, in the background, the busy bar
        counting): every other reasonable detrend choice, the first and the last 10 % trimmed, the flagged frames
        the other way, each comp left out, and (photometry of this session's night) the target and the comps in use
        re-measured on every frame with the aperture ±20 % and with the sky ring moved out. Adds a plain note, or a
        ⚠ when the depth or Tc moves more than its formal error, to the notes, the Log, the report NOTES and the
        settings file."""
        app = self.app
        r = self.result
        src = getattr(self, "_robust_src", None)
        if r is None or not src or src[0] is not r:
            app.status.set("Fit the transit first: the robustness check refits the fit on the page.")
            return
        if self._signature() != self._fit_signature:
            app.status.set("The data changed since this fit: press Fit transit first, then Robustness check.")
            return
        if app.busy:
            app.status.set("Another step is still running. Wait for it to finish, then press Robustness check.")
            return
        if not app._start_job("Robustness check…"):
            return
        try:   # Fable S7 (the fit's own rule): nothing between here and the thread may leave the run lock taken
            self._robust_start(r, src)
        except Exception as exc:
            self._robust_token = None
            app._end_job()
            app.log(f"Robustness check not made: {type(exc).__name__}: {exc}")

    def _robust_start(self, r, src):
        app = self.app
        job = dict(src[1])
        fl_ = tuple(r.get("detrend_flags") or (True, False, False))
        am0 = np.asarray(job["am"], dtype=float) if job.get("am") is not None else None
        if am0 is not None and (fl_[0] or (r.get("detrend_choice") or {}).get("dropped_no_airmass")):
            # Fable S2: the main fit left out the frames without airmass (it used airmass, or Auto dropped them to try
            # the airmass choices): every refit, with or without airmass, on those same frames
            keep = np.isfinite(am0)
            if not keep.all():
                for k_ in ("t", "flux", "err", "am", "after", "flagged_mask", "comp_mags", "obs"):
                    if job.get(k_) is not None and len(job[k_]) == len(keep):
                        job[k_] = np.asarray(job[k_])[keep]
        token = object()
        self._robust_token = token
        # Fable N9: a second press does not repeat the first one's "Robustness: …" on the result line
        # 2.4.0 (#123, Fable S3): the inconclusive form of the line too
        self._robust_done_text = re.split(r"\s*Robustness(?: \(inconclusive[^)]*\))?:", self.prog_text.get())[0].rstrip()
        summary = dict(r["summary"])
        choice = r.get("detrend_choice") or {}
        rows = choice.get("rows") or []
        allow_am = bool(np.isfinite(np.asarray(job["am"], dtype=float)).all()) if job.get("am") is not None else False
        flip_step = bool(r.get("flip")) if r.get("flip_test") or r.get("flip") else None
        plan = self._robust_measure_plan(job)
        cancel = app._cancel
        app._job_words("Robustness check: refitting…")

        def work():
            try:
                measured, why_not = [], (plan or {}).get("why", "")
                if plan and not why_not:
                    measured, why_not = self._robust_remeasure(plan, token, cancel)
                rob = fit_process.call(   # 2.4.0 cleanup (#118)
                    tc.robustness_check,
                    job["t"], job["flux"], job["err"], job["am"], job["planet"], summary, fl_,
                    after_flip=job["after"], flip_step=flip_step, flagged_mask=job["flagged_mask"],
                    # 6c-2: a gated main step means every refit gates its own step
                    flip_gated=bool(r.get("flip_test")) or flip_step is None,
                    allow_airmass=allow_am, detrend_rows=rows, flagged=job.get("flagged"),
                    comp_mags=job.get("comp_mags"), comp_names=job.get("names"), measured=measured, cancel=cancel,
                    progress=lambda j, n: app.call_ui(self._robust_progress, token, f"refit {j} of {n}"),
                    # 2.4.0 fit-in F2 (banked nit 9): a detrend picked by hand: Auto's hidden pass is counted too
                    detrend_progress=lambda j, n, label=None, sub=None: app.call_ui(
                        self._robust_progress, token, "choosing the detrend… " + detrend_step_words(j, n, label, sub)),
                    log=lambda msg: app.call_ui(app.log, msg, True),
                    # 2.4.0 (#123, Fable S4): only NO TRANSIT MEASURED; an inconclusive fit has normal errors
                    transit_measured=_state(r.get("verdict")) != "none",
                    detrend_auto=bool(choice),   # 2.4.0 (#170): Auto's fit: each refit picks its own detrend
                    fallback_note=lambda w: app.call_ui(self._say_in_window, w))   # (cleanup review S7)
                if rob is not None and why_not:
                    rob["measure_note"] = why_not
                    rob["note"] = tc.robustness_text(rob)
                    rob["flags"] = [f for f in rob["flags"] if f[0] != "info"] + [("info", rob["note"])]
                app.call_ui(self._robust_done, token, r, rob, None)
            except Exception as exc:
                app.call_ui(self._robust_done, token, r, None, str(exc))

        threading.Thread(target=work, daemon=True).start()

    def _robust_measure_plan(self, job) -> dict | None:
        """What the aperture and sky-ring variations need, gathered on the window's thread: the night's frames,
        aperture, binning, masters and comps in use. {"why": ...} when they cannot be re-measured (a loaded report,
        no calibration in this session, a night measured with another binning); None for a report."""
        app = self.app
        if self.report is not None or job.get("obs") is None:
            return {"why": "a loaded report has no frames to re-measure"} if self.report is not None else None
        night = job.get("night") or ""
        info = app._night_info(night) or {}
        r_, si, so = info.get("radius"), info.get("sky_in"), info.get("sky_out")
        variants = tc.aperture_variants(r_, si, so)
        if not variants:
            return {"why": "the night's aperture is not recorded"}
        precal = bool(getattr(app, "precalibrated", False))
        if app.masters is None and not precal:
            return {"why": "the night's frames are not calibrated in this session (Calibrate first)"}
        binning = int(info.get("binning") or 1)
        try:
            if int(app.binning.get() or 1) != binning and not getattr(app, "precalibrated", False):
                return {"why": f"the night was measured at Bin {binning} and the Binning box now says another"}
        except Exception:
            pass
        # Fable M1: a night's pos["c"] is in the SERIES' comp layout (app.comps_used; remap_night_comps puts a night
        # measured with other comps into it), and a comp in use that is a spare there has its spot in pos["s"], as
        # core.star_inst reads its magnitude. So each comp in use is looked up by name in that layout, per frame.
        name_key = _app_module(app).name_key
        layout = [name_key(n) for n in list(app.comps_used or [])]
        names = list(job.get("names") or list(app.active_comps or app.comps_used))
        if not names:
            return {"why": "no comps in use"}
        cols = [(layout.index(name_key(n_)) if name_key(n_) in layout else None, n_) for n_ in names]
        return {"obs": list(job["obs"]), "r": float(r_), "si": float(si), "so": float(so), "variants": variants,
                "cols": cols, "binning": binning, "masters": app.masters if app.masters is not None else core.Masters(),
                "pattern": info.get("pattern") or app.pattern.get(),
                "debayer": info.get("debayer") or app.debayer_mode.get(), "why": ""}

    def _robust_remeasure(self, plan, token, cancel) -> tuple:
        """(worker thread) The target and the comps in use measured on every frame of the fit at the night's own
        aperture and at each variation, at the positions the run measured them (each frame's own centers). Each
        variation's curve is turned into a per-point flux ratio against the night's own aperture measured the same
        way, so it carries only what the change of aperture or sky ring does. ([(group, label, factor)], why)."""
        app = self.app
        from stack_ui import load_frame as stack_load_frame   # (no import cycle: stack_ui needs no window module)
        log_to_file = _app_module(app).log_to_file
        obs, cols = plan["obs"], plan["cols"]
        n, m = len(obs), len(cols)
        sets = [("base", "as measured", plan["r"], plan["si"], plan["so"])] + list(plan["variants"])
        tm = np.full((len(sets), n), np.nan)
        cm = np.full((len(sets), n, m), np.nan)
        failed = 0
        ring_cut = [0] * len(sets)   # 2.4.0 (#146, Fable R1 M3): frames each variant's own ring cuts for the target
        for i, o in enumerate(obs):
            if cancel.is_set():
                raise RuntimeError("Canceled")
            if i % 5 == 0:
                app.call_ui(self._robust_progress, token, f"re-measuring frame {i + 1} of {n}")
            pos = getattr(o, "pos", None) or {}
            try:
                tp = pos.get("t")
                cpos, spos = list(pos.get("c") or []), dict(pos.get("s") or {})
                cp = [(cpos[c] if c is not None and c < len(cpos) else None) or spos.get(nm) for c, nm in cols]
                if tp is None:
                    raise ValueError("no target position")
                xy = np.array([tp] + [c if c is not None else (np.nan, np.nan) for c in cp], dtype=float)
                _raw, _hdr, cal = stack_load_frame(o.path, plan["binning"], plan["masters"])
                img = core.debayer(cal, plan["pattern"], plan["debayer"])
                del cal
                ok = np.all(np.isfinite(xy), axis=1)
                for k, (_g, _l, r_, si, so) in enumerate(sets):
                    flux, _sky = core.measure_many(img, np.where(ok[:, None], xy, 0.0), r_, si, so)
                    # Fable N11: a star whose aperture or sky ring runs off the frame is a partial sum: not measured
                    # 2.4.0 cleanup (review S7, #119): the comps (not the target, j = 0) follow the one edge rule at
                    # each variant's own sky ring; set_ensemble then leaves such a comp out of the whole variant
                    edge = np.array([bool(ok[j]) and not core.aperture_clip_reason(img.shape, xy[j, 0], xy[j, 1],
                                                                                   r_, si, so)
                                     and not (j > 0 and core.sky_ring_past_edge(img.shape, xy[j, 0], xy[j, 1], so))
                                     for j in range(len(xy))])
                    # 2.4.0 (#146, Fable R1 M3): the target too, when THIS variant's ring is what reaches the edge
                    # (a frame already flagged at the night's ring is the flagged-frames refit's business): left
                    # out of that refit, and counted for the note
                    if k > 0 and edge[0] and core.sky_ring_past_edge(img.shape, xy[0, 0], xy[0, 1], so) and \
                            not core.sky_ring_past_edge(img.shape, xy[0, 0], xy[0, 1], sets[0][4]):
                        edge[0] = False
                        ring_cut[k] += 1
                    flux = np.where(edge & (np.asarray(flux) > 0), flux, np.nan)
                    with np.errstate(divide="ignore", invalid="ignore"):
                        mags = -2.5 * np.log10(flux)
                    tm[k, i], cm[k, i, :] = mags[0], mags[1:]
            except RuntimeError:
                raise
            except Exception as exc:
                failed += 1
                log_to_file(f"Robustness check: {os.path.basename(getattr(o, 'path', '') or '?')} not re-measured "
                            f"({type(exc).__name__}: {exc}).")
        if failed > 0.5 * n:
            return [], f"{failed} of {n} frames could not be read again"
        base = tm[0] - tc.set_ensemble(cm[0])
        out = []
        for k, (g, label, *_rest) in enumerate(sets[1:], start=1):
            d = (tm[k] - tc.set_ensemble(cm[k])) - base
            out.append((g, label, 10 ** (-0.4 * d)))
        why = f"{failed} frame{'s' if failed != 1 else ''} could not be read again (left out of those refits)" \
            if failed else ""
        cut_words = [f"{sets[k][1]}: {c} frame{'s' if c != 1 else ''}" for k, c in enumerate(ring_cut) if c]
        if cut_words:   # 2.4.0 (#146, Fable R1 M3)
            why = ((why + "; ") if why else "") + ("the target's sky ring runs past the frame edge, so those frames "
                                                   "are left out of that refit (" + "; ".join(cut_words) + ")")
        # re-review 4: a comp in use found in no frame's positions is not quietly dropped from the ensemble
        lost = [nm for j, (_c, nm) in enumerate(cols) if not np.isfinite(cm[0, :, j]).any()]
        if lost:
            return [], f"{', '.join(lost)} could not be measured again (no position for it in the night's frames)"
        return out, why

    def _robust_progress(self, token, words):
        if token is getattr(self, "_robust_token", None):
            self.app._job_words(f"Robustness check: {words}")

    def _robust_done(self, token, r, rob, error):
        if token is not getattr(self, "_robust_token", None):
            return
        self._drop_in_window()   # cleanup re-review S1
        self._robust_token = None
        app = self.app
        app._end_job()
        try:
            if error is not None:
                if error == "Canceled":
                    app._discard_job_findings()
                    app.status.set("Robustness check canceled.")
                else:
                    app.log(f"Robustness check not made: {error}")
                return
            if not rob:
                app.log("Robustness check: no refit could be made.")
                return
            if r is not self.result or self._signature() != self._fit_signature:
                app.log("Robustness check finished for an earlier fit; not shown (press it again).",
                        keep_status=True)
                return
            old = r.get("robust")
            if old:   # a second press replaces the first one's lines
                r["flags"] = [f for f in (r.get("flags") or []) if f not in old.get("flags", [])]
            r["robust"] = rob
            r["flags"] = list(r.get("flags") or []) + list(rob["flags"])
            self._notes_text(tc.cautions(r["flags"], r.get("verdict")))
            for level, text in rob["flags"]:
                app.log(("Transit fit: " + text) if level == "info" else "⚠ " + text)
            # 2.4.0 (#171): every refit, one Log line each
            rows_ = tc.robustness_rows(rob)
            flip_ = tc.robustness_has_flip(rob, r)
            app.log("Robustness check, every refit (against the night as fitted):\n"
                    + "\n".join(tc.robustness_row_text(row, flip_) for row in rows_), keep_status=True)
            sp, fe = rob["spread"], rob["formal"]
            done = getattr(self, "_robust_done_text", "")
            self.prog_text.set(done + ("   " if done else "")
                               + (("Robustness (inconclusive, fit on a limit): " if rob.get("bound_limited")
                                   and not rob.get("no_transit") else
                                   "Robustness (inconclusive, no transit measured): ") if rob.get("inconclusive")
                                  else "Robustness: ")   # 2.4.0 (#123, #145)
                               + f"depth {tc.robust_pm('depth', sp['depth'])} (formal "
                               + f"{tc.robust_pm('depth', fe['depth'])}), Tc {tc.robust_pm('tc', sp['tc'])} (formal "
                               + f"{tc.robust_pm('tc', fe['tc'])})")
            warned = any(lv == "warn" for lv, _x in rob["flags"])
            if rob.get("inconclusive") and rob.get("bound_limited") and not rob.get("no_transit"):   # 2.4.0 (#145)
                app.status.set("Robustness check done: inconclusive, the fit runs to a limit (see the notes).")
            elif rob.get("pegged_some") and not rob.get("inconclusive"):   # 2.4.0 (#145, Fable R1 S1)
                n_p = sum(1 for r_ in rob["rows"] if r_.get("pegged"))
                app.status.set(f"Robustness check done: {n_p} refit{'s' if n_p != 1 else ''} ran to a fit limit "
                               "(see the notes).")
            elif rob.get("inconclusive"):   # 2.4.0 (#123): never reads as a pass without a measured transit
                app.status.set("Robustness check done: inconclusive, no transit was measured (see the notes).")
            else:
                app.status.set("Robustness check done" + (": the result moves more than its formal error, see the "
                                                          "notes." if warned else ": within the formal errors."))
            _refresh_gates(app)
            try:   # 2.4.0 (#171): the results in their own window, as the NEB check's
                self.open_robustness_results()
            except Exception as exc:
                app.log(f"The robustness results window could not be opened: {exc}", keep_status=True)
        except Exception as exc:
            app.log(f"Robustness check not shown: {exc}")
        finally:
            self._show_progress()

    def _notes_after_no_fit(self, text: str, warn: bool = False):
        """2.4.0 cleanup (review S2): a fit that ended without a result (Cancel, an error, comps changed) does not leave
        the notes at "Fitting the transit…": the page's earlier fit keeps its cautions under the line, else the line
        alone."""
        r = getattr(self, "result", None)
        level = "warn" if warn else "info"
        try:
            earlier = tc.cautions(r["flags"], r.get("verdict")) if r and r.get("flags") is not None else []
        except Exception:
            earlier = []
        self._notes_text([(level, text)] + list(earlier))

    def _finish_fit(self, result, meta, error):
        first, self._first_fit_running = getattr(self, "_first_fit_running", False), False   # 2.4.0 (22 Dec)
        if error is not None:
            if error[0] == "Canceled":
                self.app._discard_job_findings()   # 2.4.0 (#102, review S2)
            self.prog_text.set("Canceled." if error[0] == "Canceled" else "✖ Fit failed.")
            self._show_progress()     # before any dialog, so the bar is not left showing behind it
            self.draw(placeholder="Not fitted yet: press Fit transit." if error[0] == "Canceled" else "Fit failed.")
            self._notes_after_no_fit("Canceled: not fitted yet. Press Fit transit." if error[0] == "Canceled"
                                     else f"The fit failed: {error[0]}", warn=error[0] != "Canceled")   # review S2
            if error[0] != "Canceled":
                self.app.log(error[1])
                # 2.4.0 fit-in F4 (sheet sweep): the box says what to do, not only what failed
                todo = tc.fit_failed_help(error[0])
                messagebox.showerror("SHOBS-P", f"Transit fit failed: {error[0]}" + (f"\n\n{todo}" if todo else ""))
            return
        if self._signature() != getattr(self, "_pending_signature", None):
            if self._refit_pending:
                # 2.2.17 review: comps changed while this fit ran; its result is not shown. 2.3.2 (item 2): the page
                # then asks for Fit transit (_run_pending_refit), it never refits by itself.
                self.prog_text.set("Comps changed during the fit: that fit is not used.")
                self.draw(placeholder="Comps changed: set the detrend and press Fit transit.")
                self._notes_after_no_fit("Comps changed during the fit: that fit is not used. Set the detrend and "
                                         "press Fit transit.")   # review S2
                return
            # 2.2.7: the data changed while this fit ran (a report opened or closed, another night picked): the
            # result belongs to other data, so it is not shown.
            self.prog_text.set("Fit finished for data no longer shown; not used.")
            self._notes_text([("info", "That fit was for data no longer on this page. Fit transit fits what is shown "
                                       "now.")])
            self.draw(placeholder="Not fitted yet: press Fit transit.")
            return
        if meta.get("comp_noise"):
            # 2.4.0 fit-in F3 (m802): a plain note on a detected transit, ⚠ only when the verdict is anything else;
            # one wording (core.comp_noise_warning), in the Log once without taking the status line.
            flags = result.setdefault("flags", [])
            detected = (result.get("verdict") or {}).get("state") == "detected"
            flags.insert(1 if flags else 0, ("info" if detected else "warn", meta["comp_noise"]))   # after the verdict
            self.app.log(meta["comp_noise"], keep_status=True)
        without = without_flagged_words(getattr(self, "result", None), result)
        if without:
            # 2.4.0 fit-in F3 (m779): the fit without the flagged frames is still at hand: no refit to compare
            result["flags"] = [(lvl, text + " " + without if text.startswith("This fit includes ") else text)
                               for lvl, text in result.get("flags") or []]
        sv = (result.get("planet") or {}).get("saved_priors")
        if sv:   # 2.4.0 fit-in F4 (#93)
            result["saved_priors"] = dict(sv)
            result.setdefault("flags", []).append(("info", SAVED_PRIORS_NOTE.format(name=sv.get("file") or "a file")))
        if self.report is not None and self.report.get("time_note"):
            # 2.2.17 review: the report's time system, converted or not, in the notes and fit file.
            tn = self.report["time_note"]
            result.setdefault("flags", []).append(("warn" if tn.startswith("⚠") else "info", tn.lstrip("⚠ ")))
        if self.report is None:
            # 2.2.19 (#41): what this night was measured with, and a caution when the Photometry boxes now differ.
            try:
                ap_text, changed = self.app.aperture_state_text(self.night.get())
            except Exception:
                ap_text, changed = "", False
            if ap_text:
                result.setdefault("flags", []).append(("warn" if changed else "info", ap_text.lstrip("⚠ ").rstrip(".") + "."))
        if meta.get("gain"):
            # 2.2.19 (#39): the gain and its source in the notes (page, PNG, fit text); a caution when assumed.
            result.setdefault("flags", []).append(("warn" if "assumed" in meta["gain"] else "info", meta["gain"] + "."))
        if meta.get("trim"):
            # 2.2.17 (item 5): the trimmed span in the notes (page, PNG, fit file) and on the plot.
            result["trim"] = meta["trim"]
            result.setdefault("flags", []).append(("info", meta["trim"]["text"]))
            self.app.log("Transit fit: " + meta["trim"]["text"])
        if self.report is None:
            mark_ring_cut_in_fit(result, meta)   # 2.4.0 (#146, Fable R1 m2)
        self._outliers_after_fit(result, meta)   # 2.4.0 fit-in F3 (#117): a plain note and the offer, nothing dropped
        lines = self.settings_lines(meta, result)
        if lines:   # 2.2.19 (#40): the run's settings, in full, in the log (one line per fit)
            text = "Transit fit settings: " + " | ".join(lines)
            # 2.2.19 (r2: nit): a refit with the same settings (e.g. an automatic one) does not repeat the line
            if text != getattr(self, "_settings_logged", None):
                self._settings_logged = text
                self.app.log(text, keep_status=True)   # 2.2.21 review: keep the save line and upload offer
        result["_serial"] = next(_FIT_SERIAL)   # 2.2.17 review: names this fit for the numbered save set
        self.result = result
        # 2.4.0 step 9d (Fable): an open Multi-night window that uses this page's night re-reads it (its fit goes out
        # of date when the night changed)
        mw = getattr(self, "_multinight", None)
        if mw is not None:
            try:
                def _refresh(w=mw):
                    try:
                        if not getattr(w, "_closed", False) and w.win.winfo_exists():
                            w.refresh_nights()
                    except Exception:
                        pass
                self.app.after_idle(_refresh)
            except Exception:
                pass
        self._fit_signature = getattr(self, "_pending_signature", None)
        self._status_src = getattr(self, "_pending_status_src", None)   # 2.4.0 (#122): the frames this fit took
        self._fit_settings = getattr(self, "_pending_settings", None)   # 2.4.0 (#98)
        self.meta_for_files = meta
        s = result["summary"]
        self.prog_text.set(f"✔ Done: Tc {s['tc'][0]:.5f} ± {s['tc'][1]:.5f}, " + dip_words(result) + f"Rp/R* {s['k'][0]:.4f} ± {s['k'][1]:.4f}, "
                           f"MCMC acceptance {result['chain']['acceptance']:.2f}")
        self.app.log(f"Transit fit: Tc {s['tc'][0]:.6f} ± {s['tc'][1]:.6f} BJD_TDB, Rp/R* {s['k'][0]:.4f} ± "
                     f"{s['k'][1]:.4f}, " + dip_words(result) + f"depth {s['depth'][0] * 100:.2f}%, b {s['b'][0]:.2f}, beta {result['beta']:.2f}")
        fline = tc.flip_step_line(result)   # 2.3.0 (#8): the flip step's BIC verdict, on the result line too
        if fline:
            self.prog_text.set(self.prog_text.get() + "; " + fline)
            self.app.log("Transit fit: " + fline)
        self.app.status.set("✔ Transit fit done.")
        self._fill_table()
        self._count_text()
        note = getattr(self, "_part_time_note", "")
        if note and not any(text == note for _lvl, text in result["flags"]):
            # 2.3.5 (m791): fitted with a part-time comp: said in the notes, so in the saved report too.
            result["flags"] = [("warn", note)] + list(result["flags"])
        if first:
            # said on the page only (not in the saved report): the fit nobody pressed a button for, and what to do next
            chose = tc.detrend_text(result.get("detrend")) or "none"
            self._notes_text([("info", f"First fit, started by itself: Detrend Auto chose {chose}. To try another, "
                                       "change Detrend and press Refit.")]
                             + list(tc.cautions(result["flags"], result.get("verdict"))))
        else:
            self._notes_text(tc.cautions(result["flags"], result.get("verdict")))
        self.draw()
        self._show_refit_flagged()
        self._update_trim_text()
        self._offer_airmass_trim(result)   # 2.4.0 (#63)

    # ---- 2.4.0 (#63): offer to trim frames past the airmass limit ----------------------------------
    def airmass_limit(self) -> float:
        try:
            v = float(self.app.settings.get("transit_trim_airmass", tc.TRIM_AIRMASS_DEFAULT))
            return v if math.isfinite(v) and v > 1.0 else tc.TRIM_AIRMASS_DEFAULT
        except Exception:
            return tc.TRIM_AIRMASS_DEFAULT

    def _offer_airmass_trim(self, result):
        """After a fit: the fitted points past the limit get a note and the Trim high airmass button."""
        offer = None
        try:
            s = result.get("summary") or {}
            if result.get("airmass") is not None and "tc" in s and "t14" in s:
                offer = tc.high_airmass_spans(result["t"], result["airmass"], self.airmass_limit(), s["tc"][0],
                                              s["t14"][0])
        except Exception:
            offer = None
        if offer is not None and offer["kept"] < 20:
            offer = None   # trimming them would leave too few points to fit
        self._airmass_offer = offer
        try:
            self.trim_airmass_button.configure(text=f"Trim airmass > {self.airmass_limit():g}")
            self.groups.show("points", self.trim_airmass_button, offer is not None)
        except Exception:
            pass
        if offer is not None:
            self.app.status.set(f"Some fitted frames are past airmass {offer['limit']:g}: Trim airmass > "
                                f"{offer['limit']:g} takes them out and refits.")
        if offer is not None:
            text = tc.high_airmass_text(offer)
            flags = result.setdefault("flags", [])
            if not any(t_ == text for _l, t_ in flags):
                flags.append(("info", text))   # Fable N3: the button's instruction stays on the page (below)
                self._notes_text(tc.cautions(flags, result.get("verdict")))
            self.app.log("Transit fit: " + text)

    def trim_high_airmass(self):
        offer = self._airmass_offer
        if not offer:
            return
        if self._fitting or getattr(self, "_checking", False) or self.app.busy:
            self.app.status.set("Wait for the current fit or check to end, then Trim airmass.")
            return
        if self.report is None:
            self._trim_source_check()
        self._trim_gen = getattr(self.app, "_series_gen", 0)
        self._trims = self._trims + [tuple(sp) for sp in offer["spans"]]
        self._airmass_offer = None
        self.groups.show("points", self.trim_airmass_button, False)
        self.app.log(f"Transit fit: trimming {offer['n']} points past airmass {offer['limit']:g} "
                     f"({offer['where']}) and refitting.")
        self._update_trim_text()
        self.fit()

    # ---- display ---------------------------------------------------------------------------
    def _set_columns(self):
        """The EXOTIC column only when a report is loaded."""
        cols = ["param", "shobs", "free", "pub"] + (["exotic"] if self.report is not None else [])
        self._display_cols = cols
        self.table.configure(displaycolumns=cols)
        try:
            self.table.heading("exotic", text=self._report_column(), anchor=W)   # 2.2.17 (item 7)
        except Exception:
            pass

    def _table_xview(self, first, last):
        try:
            self.table_xscroll.set(first, last)
            if float(first) > 0.0 or float(last) < 1.0:
                self.table_xscroll.grid()
            else:
                self.table_xscroll.grid_remove()
        except Exception:
            pass

    def _fit_strip(self, event=None):
        """Rows in the table: 8, fewer (down to 3) when the page is short, so the plot keeps its minimum height.
        2.4.0 fit-in F1c (#109, review M2): the room is what the window gives the plot and table, not the height the
        scrolling page lends them (that only ever grew, so the table kept 8 rows and the page scrolled for it)."""
        try:
            body = self._strip_body
            try:
                rowh = int(ttk.Style(self.table).lookup("Treeview", "rowheight") or 28)
            except Exception:
                rowh = 28
            scale = max(float(self.table.tk.call("tk", "scaling")) / 1.3333, 1.0)
            rowh = max(rowh, int(20 * scale))
            height = int(body.winfo_height()) - int(self.frame.overflow())
            # Re-review S1: the part that does not change with the row count (the plot at its minimum, the table's
            # header, padding, a sideways scroll bar) is measured, not assumed to be one row, so the page drops a
            # row instead of scrolling for a few pixels.
            cur = int(self.table.cget("height") or 0)
            fixed = int(body.winfo_reqheight()) - cur * rowh
            rows = max(3, min(8, int((height - fixed) // rowh)))
            if int(self.table.cget("height") or 0) != rows:
                self.table.configure(height=rows)
                self.notes.configure(height=rows)   # 2.2.11: the notes ask no more height than the table
        except Exception:
            pass

    def _fit_columns(self, rows=None):
        """2.2.10: each column as wide as its heading or its widest value, no more, so no column hogs the strip
        and no horizontal scroll bar is needed."""
        labels = {"param": "Parameter", "shobs": "SHOBS-P (MCMC)", "free": "Free shape", "pub": "Published / prior",
                  "exotic": self._report_column()}   # 2.2.17 (item 7)
        try:
            from tkinter import font as tkfont
            head = tkfont.Font(self.table, font=(core.UI_FONT, 10, "bold"))
            # The font the rows are drawn in (the app styles Treeview as Segoe UI 10).
            body = None
            try:
                spec = ttk.Style(self.table).lookup("Treeview", "font")
                if isinstance(spec, (str, tuple)) and spec:
                    body = tkfont.Font(self.table, font=spec)
            except Exception:
                body = None
            if body is None:
                try:
                    body = tkfont.nametofont("TkDefaultFont")
                except Exception:
                    body = tkfont.Font(self.table, font=(core.UI_FONT, 10))
            all_cols = ["param", "shobs", "free", "pub", "exotic"]
            if rows is None:
                rows = []
                for iid in self.table.get_children():
                    try:
                        rows.append([str(v) for v in (self.table.item(iid).get("values") or [])])
                    except Exception:
                        pass
            rows = [[str(v) for v in row] for row in rows]
            for k, col in enumerate(all_cols):
                widest = head.measure(labels[col]) + 24
                for row in rows:
                    if k < len(row):
                        widest = max(widest, body.measure(row[k]) + 24)
                # 2.2.11: content width is the minimum; the columns share any spare width of the strip.
                self.table.column(col, width=int(widest), minwidth=int(widest), stretch=True)
        except Exception:
            pass

    def _save_fig(self, target, stamp: bool = False, **kw):
        """2.2.10: save the plot at a fixed 8 × 5.4 in, whatever its size on screen (the full-width plot would make
        a thin strip of a PNG), then put the screen size back."""
        old = self.fig.get_size_inches().copy()
        mark = None
        try:
            self.fig.set_size_inches(8, 5.4, forward=False)
            self._set_margins()
            if stamp:
                # 2.2.12: the ExoFOP package's plot carries its DTG too.
                mark = self.fig.text(0.99, 0.005, f"Created {core.dtg()} · SHOBS-P "
                                                  f"{getattr(self.app, 'app_version', '')}", fontsize=6,
                                     color="#7a8a94", ha="right", va="bottom")
            self.fig.savefig(target, **kw)
        finally:
            if mark is not None:
                mark.remove()
            self.fig.set_size_inches(old, forward=False)
            self._set_margins()
            try:
                self.canvas.draw_idle()
            except Exception:
                pass

    def _set_margins(self):
        """Plot margins in points (labels, ticks, title), whatever the size of the plot."""
        if self.fig is None:
            return
        try:
            w, h = self.fig.get_size_inches() * 72.0
            if w < 100 or h < 100:
                return
            # 2.2.11: room for a title only when the plot has one.
            top = 24 if getattr(self, "_has_title", False) else 8
            left, right = min(64 / w, 0.3), 1 - min(10 / w, 0.1)
            bottom = min(38 / h, 0.3)
            leg_pt = self._place_fig_legend(w)   # 2.2.19 review: the legend's own room under the residual panel
            if leg_pt:
                bottom = min((42 + leg_pt) / h, 0.42)
            self.fig.subplots_adjust(left=left, right=right, top=1 - min(top / h, 0.2), bottom=bottom)
            if getattr(self, "_single_panel", False):
                # The light curve alone (no residuals): the flux panel takes the whole plot.
                self.ax.set_position([left, bottom, right - left, (1 - min(top / h, 0.2)) - bottom])
        except Exception:
            pass

    def _place_fig_legend(self, width_pt: float) -> float:
        """2.2.19 (nit, review): the fit plot's legend as a figure legend below the residual panel, in as many columns
        as the figure's width holds (measured from the labels' lengths), so it never covers data and never squeezes
        the light curve's y range. Returns its height in points (0 without one); the bottom margin makes that room."""
        items = getattr(self, "_legend_items", None)
        old = getattr(self, "_fig_legend", None)
        if old is not None:
            try:
                old.remove()
            except Exception:
                pass
            self._fig_legend = None
        if not items:
            return 0.0
        handles, labels = items
        size = 8 if width_pt >= 420 else 7

        def col_w(text):
            return len(text) * size * 0.5 + 28

        n = len(labels)
        ncol = 1
        for k in range(n, 0, -1):
            rows = -(-n // k)
            cols = [labels[c * rows:(c + 1) * rows] for c in range(k)]
            if sum(max((col_w(t) for t in c), default=0) for c in cols if c) <= width_pt - 20:
                ncol = k
                break
        # The estimate starts the search; the legend's measured size decides (fewer columns until it fits).
        try:
            renderer = self.fig.canvas.get_renderer()
        except Exception:
            renderer = None
        for k in range(ncol, 0, -1):
            leg = self.fig.legend(handles, labels, loc="lower center", bbox_to_anchor=(0.5, 0.0), ncol=k,
                                  fontsize=size, frameon=False, borderaxespad=0.3, handlelength=1.6,
                                  columnspacing=1.2, labelspacing=0.3)
            self._fig_legend = leg
            if renderer is None:
                return -(-n // k) * size * 1.32 + 6
            try:
                box = leg.get_window_extent(renderer)
            except Exception:
                return -(-n // k) * size * 1.32 + 6
            if box.width <= width_pt / 72.0 * self.fig.dpi - 8 or k == 1:
                return box.height / self.fig.dpi * 72.0 + 6
            leg.remove()
            self._fig_legend = None
        return 0.0

    def _draw_preview(self, t, flux, note):
        """2.2.11 (John): no transit predicted during these data, so nothing is fitted; show the night's light curve
        (relative flux against hours from the first point) and where the nearest transit is."""
        ax, axr = self.ax, self.ax_r
        t = np.asarray(t, dtype=float)
        f = np.asarray(flux, dtype=float)
        ok = np.isfinite(t) & np.isfinite(f)
        t, f = t[ok], f[ok]
        self._single_panel = True
        axr.set_visible(False)
        ax.tick_params(axis="x", labelbottom=True)
        med = float(np.nanmedian(f)) if t.size else float("nan")
        if t.size and np.isfinite(med) and med != 0:
            f = f / med
            x = (t - t.min()) * 24
            ax.plot(x, f, ".", color="#9aa7b0", ms=4, label="each frame")
            cadence = float(np.median(np.diff(np.sort(t)))) * 24 if t.size > 1 else 0.0
            width = self._plot_bin_width(cadence)   # 2.3.2 (item 6)
            width, bin_note = self._bins_that_work(x, width, cadence, f)   # step 6c (item f)
            bins = _bin(x, f, width)
            if bins:
                lab = plot_bin_label(width) + (f"\n({bin_note})" if bin_note else "")
                ax.errorbar([b[0] for b in bins], [b[1] for b in bins], [b[2] for b in bins], fmt="o", color="k",
                            ms=4, capsize=2, label=lab)
            lo, hi = np.percentile(f, 1), np.percentile(f, 99)
            pad = max((hi - lo) * 0.15, 0.002)
            ax.set_ylim(lo - pad, hi + pad)
            ax.legend(fontsize=8, loc="lower left", frameon=False)
            try:
                start = tc.jd_to_local(float(t.min())).strftime("%H:%M")
                # 2.2.21 (#22): the site's local time, with its UTC offset that night
                ax.set_xlabel(f"Hours from the first point ({start} {site_time.tag(float(t.min()))})")
            except Exception:
                ax.set_xlabel("Hours from the first point")
        else:
            ax.set_xlabel("Hours from the first point")
        ax.set_ylabel("Relative flux")
        ax.grid(alpha=0.3)
        ax.text(0.99, 0.97, note, transform=ax.transAxes, ha="right", va="top", fontsize=10, color="#b35c00")
        self._set_margins()
        self.canvas.draw_idle()

    def _plot_bin_min_for(self, r):
        """2.4.0 (#125): the bin width (minutes) the plot drew for this fit, or None."""
        pb = getattr(self, "_plot_bin", None)
        return pb[1] if pb and r is not None and pb[0] is r else None

    def _note_plot_bins(self, r, minutes: float):
        """2.4.0 (#125): the plot drew bins this wide for fit r: the quality line names them."""
        old = self._plot_bin_min_for(r)
        self._plot_bin = (r, float(minutes))
        if r is not None and r is self.result and (r.get("verdict") is not None) and \
                (old is None or int(round(old)) != int(round(minutes))):
            try:
                self.quality.set(quality_text(r, minutes))
            except Exception:
                pass

    def _show_verdict(self):
        v = (self.result or {}).get("verdict")
        self.quality.set(quality_text(self.result, self._plot_bin_min_for(self.result)) if v else "")
        if not v:
            self.verdict.set("")
            return
        state = _state(v)
        # 2.2.13: a fit with flagged frames put back says so first.
        pre = ("[" + v["includes_flagged"] + "] ") if v.get("includes_flagged") else ""
        if state == "detected" and v.get("depth_unreliable"):
            # 2.2.7: a real dip with good timing, but a depth the night cannot be trusted for.
            self.verdict.set("✓ " + pre + v["reason"] + " Timing usable; depth unreliable: " + v["depth_unreliable"] + ".")
            self.verdict_label.configure(foreground="#c26a00")
        elif state == "detected" and v.get("size_caution"):
            # 2.4.0 (#70): detected and timed, but the size is far outside every published value
            self.verdict.set("✓ " + pre + v["reason"] + " ⚠ Size: " + v["size_caution"] + ".")
            self.verdict_label.configure(foreground="#c26a00")
        elif state == "detected":
            self.verdict.set("✓ " + pre + v["reason"] + (" " + v["size_note"] if v.get("size_note") else ""))
            self.verdict_label.configure(foreground="#2e7d32")
        elif state == "inconclusive":
            tail = (" Neither Tc nor the depth is measured."
                    if v.get("flip_inconclusive") or v.get("tc_unmeasured") else
                    " Tc may be usable; the depth is not.")
            self.verdict.set("⚠ " + pre + v["reason"] + tail)
            self.verdict_label.configure(foreground="#c26a00")
        else:
            self.verdict.set("✗ " + pre + "No transit measured. " + v["reason"] + " The numbers below are for reference "
                             "only.")
            self.verdict_label.configure(foreground="#b00020")

    def _confirm_export(self) -> bool:
        v = (self.result or {}).get("verdict")
        state = _state(v) if v else "detected"
        if state == "none":
            return messagebox.askyesno(
                "SHOBS-P", "This fit did not measure a transit:\n\n" + v["reason"] + "\n\nA report from it would "
                "carry numbers that mean nothing. Save it anyway (for your records, not for submission)?",
                default=messagebox.NO)   # 2.3.5 (m809)
        if state == "inconclusive":
            caveat = ("Neither Tc nor the depth is measured (the flip step trades off against both)."
                      if v.get("flip_inconclusive") else "Neither Tc nor the depth is measured." if v.get("tc_unmeasured") else "Tc may be worth reporting with that caveat; the depth is not.")
            return messagebox.askyesno(
                "SHOBS-P", "This fit is inconclusive:\n\n" + v["reason"] + "\n\nThe report will say so in its notes. "
                + caveat + " Save it?")
        return True

    @staticmethod
    def _depth_cell(r, plain: str) -> str:
        """2.4.0 fit-in F4 (m755): '1.84 ± 0.05 (stat) ± 0.04 (comps)' once the comp check has run; else the plain
        '1.84 ± 0.05'."""
        ce = (r or {}).get("comp_err")
        poor = ", poorly constrained" if plain and tc.area_poor(r) else ""   # 2.4.0 (30 Dec): a grazing fit
        if not plain or not ce or not math.isfinite(ce.get("depth", float("nan"))):
            return plain + poor
        return f"{plain} (stat) ± {ce['depth'] * 100:.2f} (comps){poor}"

    def _show_comp_error_row(self) -> None:
        """The Depth row after the comp check (the table is filled when the fit lands, before the check)."""
        try:
            r = self.result or {}
            s = r.get("summary") or {}
            if "depth" not in s:
                return
            plain = f"{s['depth'][0] * 100:.2f} ± {s['depth'][1] * 100:.2f}"
            for iid in self.table.get_children():
                vals = list(self.table.item(iid, "values"))
                if vals and vals[0] in (DEPTH_ROW, AREA_ROW):
                    vals[1] = self._depth_cell(r, plain)
                    self.table.item(iid, values=vals)
                    break
        except Exception:
            pass

    def _fill_table(self):
        self._show_comp_driver()       # 2.4.0 fit-in F4 (m754): the untick offer belongs to the fit on the page
        self._update_robust_button()   # 2.4.0 (Fable N13): grayed whenever the page has no fit
        self._show_outlier_buttons()   # 2.4.0 fit-in F3 (#117): the offer belongs to the fit on the page
        if self.result is None and getattr(self, "_airmass_offer", None) is not None:
            # Fable N2: the high-airmass offer belongs to the fit it was made for
            self._airmass_offer = None
            try:
                self.groups.show("points", self.trim_airmass_button, False)
            except Exception:
                pass
        self._set_columns()
        self._show_verdict()
        self._show_stale()   # 2.4.0 (#98): after the verdict (it sets its own colour)
        self.table.delete(*self.table.get_children())
        r = self.result
        p = self.current_planet() or {}
        ex = (self.report or {}).get("results") or {}
        s = (r or {}).get("summary") or {}
        ff = ((r or {}).get("free_fit") or {}).get("p") or {}
        # 2.2.19 (nit): a free shape that ran away shows "not constrained", not its numbers.
        free_off = bool(((r or {}).get("free_fit") or {}).get("unconstrained"))
        if free_off:
            ff = {}
        # 2.3.2 (item 7): a/R*, b or T14 that ran away on their own (the depth may still be fine) say so too.
        runaway = {} if free_off or not r else self._free_runaway(r, p, s)
        NC = "not constrained"

        def val(name, fmt, scale=1.0):
            if name not in s:
                return ""
            return f"{fmt.format(s[name][0] * scale)} ± {fmt.format(s[name][1] * scale)}"

        def exo(key, fmt, scale=1.0):
            v = ex.get(key)
            if not v or v[0] is None:
                return ""
            return fmt.format(v[0] * scale) + (f" ± {fmt.format(v[1] * scale)}" if v[1] else "")

        def num(v, fmt, scale=1.0):
            return fmt.format(v * scale) if isinstance(v, (int, float)) and math.isfinite(v) else ""

        o = tc.oc_summary(r) if r else None
        dip = tc.grazing_dip(r)   # 2.4.0 (John 30 Dec): a grazing fit's dip as observed comes before its size
        depth_row = AREA_ROW if dip else DEPTH_ROW
        rows = [
            ("Tc (BJD_TDB)", val("tc", "{:.5f}"), num(ff.get("tc"), "{:.5f}"),
             num((r or {}).get("tc_pred"), "{:.5f}")
             # 2.2.19 (#29): the predicted Tc with its propagated ephemeris uncertainty; 2.4.0 (30 Dec): none given
             # says so (it read "± 0.0e+00")
             + ("" if not o else " (± not given)" if not tc.pred_err_shown(o) else
                f" ± {o['pred_err']:.5f}" if o["pred_err"] >= 5e-5 else f" ± {o['pred_err']:.1e}"),
             exo("Tc", "{:.5f}")),
            ("Rp/R*", val("k", "{:.4f}"), NC if free_off else num(ff.get("k"), "{:.4f}"),
             num(p.get("k"), "{:.4f}"), exo("Rp/R*", "{:.4f}")),
            # 2.2.13: the published depth is (Rp/R*)² when Rp/R* is known, the same value the checks compare with.
            (depth_row, self._depth_cell(r, val("depth", "{:.2f}", 100)),
             NC if free_off else num(ff.get("k", float("nan")) ** 2, "{:.2f}", 100),
             # 2.4.0 (#70): every published (Rp/R*)² (the range the size check uses)
             (tc.range_text(tc.published_range(p)).replace(" %", "") or num(tc.published_depth(p)[0], "{:.2f}", 100)),
             exo("Radius-ratio area depth (Rp/R*)^2", "{:.2f}")),
            ("a/R*", val("a_rs", "{:.2f}"), NC if "a_rs" in runaway else num(ff.get("a_rs"), "{:.2f}"),
             num(p.get("a_rs"), "{:.2f}"), exo("a/R*", "{:.2f}")),
            ("Impact parameter b", val("b", "{:.3f}"), NC if "b" in runaway else num(ff.get("b"), "{:.3f}"),
             num(p.get("b"), "{:.3f}"), exo("Impact Parameter (b)", "{:.3f}")),
            ("Inclination (°)", val("inc", "{:.2f}"), "", num(p.get("inc"), "{:.2f}"), exo("inc", "{:.2f}")),
            ("Duration T14 (h)", val("t14", "{:.3f}", 24),
             NC if "t14" in runaway else
             num((r or {}).get("free_fit", {}).get("t14") if r and r.get("free_fit") and not free_off else None,
                 "{:.3f}", 24),
             num(p.get("t14"), "{:.3f}", 24), exo("Duration", "{:.3f}", 24)),
            ("Limb darkening u1", val("u1", "{:.2f}"), "", num((r or {}).get("ld_prior", [None])[0] if r else None, "{:.2f}"), ""),
            ("Limb darkening u2", val("u2", "{:.2f}"), "", num((r or {}).get("ld_prior", [None, None])[1] if r else None, "{:.2f}"), ""),
            ("Airmass slope", val("c_am", "{:.4f}"), "", "", ""),
        ]
        # 2.4.0 (#103): the time terms when the fit had them
        if "c_t" in s:
            rows.append(("Time slope (/day)", val("c_t", "{:.4f}"), "", "", ""))
        if "c_t2" in s:
            rows.append(("Time curve (/day²)", val("c_t2", "{:.4f}"), "", "", ""))
        if dip:
            rows.insert(1, (DIP_ROW, f"{dip[0] * 100:.2f} ± {dip[1] * 100:.2f}",
                            NC if free_off else num(tc.dip_of(ff), "{:.2f}", 100) if "q1" in ff and "q2" in ff
                            else "", "", ""))
        if tc.listed_depths(p):
            # 2.4.0 (#70): the Archive's listed depths (not (Rp/R*)²); step 9a: used to judge only when they and
            # (Rp/R*)² disagree (size_check); the same values the verdict uses (Fable nit)
            dl = tc.listed_depths(p)
            rows.insert(next(i for i, r_ in enumerate(rows) if r_[0] == depth_row) + 1,
                        ("Listed depths (%)", "", "", (f"{dl[0] * 100:.2f}" if len(dl) == 1 else
                                                       f"{dl[0] * 100:.2f}–{dl[-1] * 100:.2f} ({len(dl)})"), ""))
        if r:
            # 2.2.19 (#29): O − C in minutes and in sigma (fit and ephemeris sigma in quadrature).
            rows.insert(1, ("O − C (min)", (f"{o['oc_min']:+.2f} ± {o['sigma_min']:.2f} ({o['nsigma']:+.1f}σ)"
                                            if math.isfinite(o["nsigma"]) else f"{o['oc_min']:+.2f}") if o else "", "",
                            "0" if not o else f"0 ± {o['pred_err_min']:.2f} (ephemeris)" if tc.pred_err_shown(o) else
                            "0 (ephemeris ± not given)", ""))
            flip = r.get("flip")
            ft = r.get("flip_test")
            if ft and not flip:
                # 2.3.0 (#8): the step was tested and left out (ΔBIC below the bar): one line says so.
                rows.append(("Flip step", f"not needed (ΔBIC {ft['dbic']:.0f}; test step {ft['step'][0] * 1000:+.1f} "
                                          f"± {ft['step'][1] * 1000:.1f} ppt)", "", "", ""))
            if flip:
                # 2.2.13: the flip step, the depth without it, and how much the two trade off.
                ns = flip.get("nostep") or {}
                c = flip.get("corr")
                # 2.3.0 (#8): in ppt (mmag-sized steps), with the BIC test that kept it
                step_txt = (f"{s['step'][0] * 1000:+.1f} ± {s['step'][1] * 1000:.1f}" if "step" in s else "")
                if ft:
                    step_txt += f" (ΔBIC {ft['dbic']:.0f}, kept)"
                rows += [("Flip step (ppt)", step_txt, num(ff.get("step"), "{:+.1f}", 1000), "", ""),
                         ("Depth without step (%)", (f"{ns['depth'] * 100:.2f} ± {ns['depth_err'] * 100:.2f} (LSQ)"
                                                     if ns else ""), "", "", ""),
                         ("Step–depth correlation", f"{c:+.2f}" if c is not None and math.isfinite(c) else "", "", "",
                          "")]
            rows += [("rms per point (%)", f"{r['rms'] * 100:.3f}", "", "", ""),
                     ("rms per 10-min bin (%)", num(r.get("rms_bin10"), "{:.3f}", 100), "", "", ""),
                     ("Red-noise beta", f"{r['beta']:.2f}", "", "", ""),
                     ("Reduced χ² (raw errors)", f"{r['rchi2']:.2f}", "", "", ""),
                     ("Points", str(r["n_points"]), "", "", str(len(self.report["t"])) if self.report else "")]
        warn_names = set()
        if r and r.get("flip") and not r["flip"].get("depth_ok", True):
            warn_names.update({depth_row, "Rp/R*", "Flip step (ppt)", "Step–depth correlation"})
        for _lvl, text in (r or {}).get("flags", []):
            for key, label in (("a/R* =", "a/R*"), ("b =", "Impact parameter b"), ("Grazing", "Rp/R*"),
                               ("shape left free", "Rp/R*")):
                if key in text:
                    warn_names.add(label)
        if tc.area_poor(r):
            warn_names.add(depth_row)
        undetected = bool(r) and _state(r.get("verdict")) == "none"
        stale = self.fit_is_stale()
        for row in rows:
            if stale:
                tags = ("stale",)   # 2.4.0 (#98): the earlier fit's numbers, grey until Refit is pressed
            elif undetected:
                tags = ("graywarn",) if row[0] in warn_names else ("gray",)
            else:
                tags = ("warn",) if row[0] in warn_names else ()
            self.table.insert("", END, values=row, tags=tags)
        self._fit_columns(rows)
        self._show_refit_flagged()
        self._count_text()   # 2.2.14 (GitHub #7): the label follows every change of the shown fit

    @staticmethod
    def _free_runaway(r: dict, planet: dict, summary: dict) -> dict:
        """2.3.2 (item 7): which free-shape values (a/R*, b, T14) ran away: against the published values, else the
        MCMC's (transit_posterior.free_shape_runaway)."""
        try:
            import transit_posterior as tpost
            ref = {}
            for name in ("a_rs", "b", "t14"):
                v = planet.get(name)
                if not (isinstance(v, (int, float)) and math.isfinite(v)):
                    v = (summary.get(name) or [None])[0]
                ref[name] = v
            return tpost.free_shape_runaway(r.get("free_fit") or {}, ref)
        except Exception:
            return {}

    def _notes_text(self, flags):
        self.notes.configure(state="normal")
        self.notes.delete("1.0", END)
        for level, text in flags:
            if self._comp_link_wanted(text):
                # 2.2.17 (item 4): a comp-choice caution links straight to Comp health (F3: a plain one too).
                self.notes.insert(END, ("⚠ " if level == "warn" else "• ") + text + " ", level)
                self.notes.insert(END, COMP_LINK, (level, "link"))
                self.notes.insert(END, "\n\n", level)
                continue
            self.notes.insert(END, ("⚠ " if level == "warn" else "• ") + text + "\n\n", level)
        self.notes.configure(state="disabled")
        self._show_notes(bool(flags))

    def _say_in_window(self, text: str):
        """2.4.0 cleanup regression (card 1, review S6/S7): a fit, comp check or robustness check that runs in the
        window's process (the fit helper is not running) says so in the notes, once, as a plain line."""
        try:
            if text in self.notes.get("1.0", END):
                return
            self.notes.configure(state="normal")
            self.notes.insert(END, "• " + text + "\n\n", ("info", "in_window"))
            self.notes.configure(state="disabled")
            self._show_notes(True)
        except Exception:
            pass

    def _drop_in_window(self):
        """Re-review S1: the "runs in the window's own process" line belongs to the check that was running; it goes
        when that check ends, however it ends (a canceled or failed check leaves the fit's notes as they were)."""
        try:
            ranges = self.notes.tag_ranges("in_window")
            if not ranges:
                return
            self.notes.configure(state="normal")
            for i in range(len(ranges) - 2, -1, -2):
                self.notes.delete(ranges[i], ranges[i + 1])
            self.notes.configure(state="disabled")
            self._show_notes(bool(self.notes.get("1.0", END).strip()))
        except Exception:
            pass

    def _show_notes(self, show: bool):
        """2.2.11: with notes, table two thirds and notes one third; without, the table takes the whole strip."""
        try:
            if show:
                self.notes.grid()
                self.strip.columnconfigure(0, weight=2, uniform="strip")
                self.strip.columnconfigure(1, weight=1, uniform="strip")
            else:
                self.notes.grid_remove()
                self.strip.columnconfigure(0, weight=1, uniform="")
                self.strip.columnconfigure(1, weight=0, uniform="")
            self._notes_shown = show
        except Exception:
            pass

    def _show_heads(self):
        """The banner and the verdict take a line only when they say something."""
        try:
            self.banner_label.pack_forget()
            self.verdict_label.pack_forget()
            self.quality_label.pack_forget()
            if not (self.banner.get() or self.verdict.get() or self.quality.get()):
                # An emptied frame keeps its old height in Tk, so the frame itself goes too.
                self.heads.pack_forget()
                return
            if getattr(self, "body", None) is not None:
                self.heads.pack(fill=X, before=self.body)
            if self.banner.get():
                self.banner_label.pack(anchor=W, fill=X, pady=(4, 0))
            if self.verdict.get():
                self.verdict_label.pack(anchor=W, fill=X, pady=(4, 0))
            if self.quality.get():
                self.quality_label.pack(anchor=W, fill=X, pady=(2, 0))
        except Exception:
            pass

    def draw(self, placeholder: str = "", preview=None):
        """The fit; or, with no fit, a labeled empty frame with the placeholder; or (2.2.11) preview=(t, flux,
        note): the night's light curve alone, when no transit is predicted during it."""
        if self.fig is None:
            return
        r = self.result
        self._close_stale_robust()   # 2.4.0 (#171)
        if r is None:
            self._plot_bin = None   # 2.4.0 (#125, Fable N7): nothing held for a cleared fit
        ax, axr = self.ax, self.ax_r
        ax.clear()
        axr.clear()
        self._make_span_selector(None)   # 2.2.17 (item 5): a drag means something only on a fitted plot
        self._has_title = bool(r)
        self._single_panel = False
        self._legend_items = None   # 2.2.19 (nit): the fit plot's figure legend (_place_fig_legend)
        axr.set_visible(True)
        ax.tick_params(axis="x", labelbottom=False)
        if not r and preview is not None:
            self._last_preview = preview   # 2.3.2 (item 6): Plot bins redraws it
            self._draw_preview(*preview)
            return
        self._last_preview = None
        if not r:
            # 2.2.9 (John): an empty frame labeled like the fitted plot, no overlapping default ticks.
            ax.set_ylabel("Relative flux")
            axr.set_ylabel("Resid. %")
            axr.set_xlabel("Hours from fitted mid-transit")
            for a_ in (ax, axr):
                a_.set_xticks([])
                a_.set_yticks([])
                a_.grid(False)
            ax.text(0.5, 0.5, placeholder or "No transit fit yet", transform=ax.transAxes, ha="center", va="center",
                    fontsize=12, color="#5d6d76", wrap=True)
            self._set_margins()
            self.canvas.draw_idle()
            return
        best = r["best"]
        t = r["t"]
        x = (t - best["tc"]) * 24
        y = r["detrended"]
        fmask = np.asarray(r.get("flagged")) if r.get("flagged") is not None else np.zeros(len(t), dtype=bool)
        if fmask.shape != x.shape:
            fmask = np.zeros(len(t), dtype=bool)
        ax.plot(x[~fmask], y[~fmask], ".", color="#9aa7b0", ms=4, label=frame_points_label(r))
        if fmask.any():
            # 2.2.13: flagged frames put back in the fit, drawn apart.
            wf = r.get("with_flagged") or {}
            ax.plot(x[fmask], y[fmask], "o", ms=4, mfc="none", mec="#d08a2e", mew=0.8,
                    label=f"flagged {wf.get('label', '')} (errors ×{wf.get('factor', 2):g})".replace("  ", " "))
        width = self._plot_bin_width(r["cadence_days"] * 24)   # 2.3.2 (item 6): Plot bins box; legend names it
        yb = self._outlier_bin_values(r, y)   # 2.4.0 fit-in F3 (#117): a named single-point outlier is in no bin
        width, bin_note = self._bins_that_work(x, width, r["cadence_days"] * 24, yb)   # step 6c (item f)
        bins = _bin(x, yb, width)
        if bins:
            self._note_plot_bins(r, width * 60.0)   # 2.4.0 (#125)
        if bins:
            ax.errorbar([b[0] for b in bins], [b[1] for b in bins], [b[2] for b in bins], fmt="o", color="k", ms=4,
                        capsize=2, label=plot_bin_label(width) + (f"\n({bin_note})" if bin_note else ""))
        bands = r.get("bands") if self.show_bands.get() else None
        if bands:
            # 2.2.19 (#31): 68 % and 95 % envelopes of transit × baseline over posterior draws (the baseline's spread
            # out of transit), and the baseline/detrend line's own spread in the residual panel.
            try:
                xb = (np.asarray(bands["t"]) - best["tc"]) * 24
                ax.fill_between(xb, *bands["m95"], color=GREEN, alpha=0.12, lw=0, zorder=1)
                ax.fill_between(xb, *bands["m68"], color=GREEN, alpha=0.28, lw=0, zorder=1,
                                label="68/95 % credible bands")
                axr.fill_between(xb, *(np.asarray(bands["b95"]) * 100), color=GREEN, alpha=0.12, lw=0, zorder=1)
                axr.fill_between(xb, *(np.asarray(bands["b68"]) * 100), color=GREEN, alpha=0.28, lw=0, zorder=1)
            except Exception:
                pass
        tt = np.linspace(t.min(), t.max(), 1200)
        u1, u2 = tc.kipping_to_u(best["q1"], best["q2"])
        model = tc.occultation(tc.separation(tt, best["tc"], r["period"], best["a_rs"], best["b"]), best["k"], u1, u2)
        s = r["summary"]
        ax.plot((tt - best["tc"]) * 24, model, color=GREEN, lw=2,
                label=fit_legend(r))
        p = r["planet"]
        if p.get("k") and p.get("a_rs") and p.get("b") is not None:
            pub = tc.occultation(tc.separation(tt, best["tc"], r["period"], p["a_rs"], min(p["b"], p["a_rs"] * 0.99)),
                                 p["k"], u1, u2)
            ax.plot((tt - best["tc"]) * 24, pub, ":", color="#1f77b4", lw=1.3,
                    label=f"published shape: Rp/R* {p['k']:.3f}, b {p['b']:.2f}")
        ex = (self.report or {}).get("results") or {}
        if ex.get("Rp/R*") and ex.get("Tc") and ex["Rp/R*"][0]:
            a_ex = (ex.get("a/R*") or (best["a_rs"], 0))[0] or best["a_rs"]
            inc = (ex.get("inc") or (None, 0))[0]
            b_ex = a_ex * math.cos(math.radians(inc)) if inc else best["b"]
            exm = tc.occultation(tc.separation(tt, ex["Tc"][0], r["period"], a_ex, min(b_ex, a_ex * 0.99)),
                                 ex["Rp/R*"][0], u1, u2)
            ax.plot((tt - best["tc"]) * 24, exm, "--", color=PINK, lw=1.3,
                    label=f"{report_software((self.report or {}).get('header')) or 'Report'}: "
                          f"Rp/R* {ex['Rp/R*'][0]:.3f}, b {b_ex:.2f}")   # 2.2.17 (item 7)
        if r.get("tc_pred") is not None and r.get("tc_pred_err") is not None:
            xp = (r["tc_pred"] - best["tc"]) * 24
            ax.axvline(xp, color="#888", ls="--", lw=0.8)
            ax.axvspan(xp - r["tc_pred_err"] * 24, xp + r["tc_pred_err"] * 24, color="#888", alpha=0.15)
        t14 = s["t14"][0] * 24
        for edge in (-t14 / 2, t14 / 2):
            ax.axvline(edge, color=GREEN, lw=0.6, alpha=0.6)
        flip = r.get("flip")
        if flip:
            # 2.2.13: where the flip step starts (the detrended points have it divided out).
            xf = (flip["t_flip"] - best["tc"]) * 24
            for a_ in (ax, axr):
                a_.axvline(xf, color="#7b1fa2", ls="-.", lw=1.0)
            ax.text(xf, 0.99, f" flip: step {flip['step'][0] * 1000:+.1f} ± {flip['step'][1] * 1000:.1f} ppt",
                    transform=ax.get_xaxis_transform(), ha="left", va="top", fontsize=8, color="#7b1fa2")
        elif r.get("flip_test"):
            # 2.3.0 (#8): the flip time, and that the BIC test left the step out
            xf = (r["flip_test"]["t_flip"] - best["tc"]) * 24
            for a_ in (ax, axr):
                a_.axvline(xf, color="#7b1fa2", ls=":", lw=0.9)
            ax.text(xf, 0.99, " flip: no step needed", transform=ax.get_xaxis_transform(), ha="left", va="top",
                    fontsize=8, color="#7b1fa2")
        trim_x = self._draw_trim(r, best, x)   # 2.2.17 (item 5)
        ax.set_ylabel("Relative flux")
        ax.grid(alpha=0.3)
        # 2.2.19 (nit): the legend sat on the pre-ingress points (lower left); it is now a figure legend under the
        # residual panel (_place_fig_legend, laid out by _set_margins), on screen and in the PNG.
        self._legend_items = ax.get_legend_handles_labels()
        name = p.get("name") or "Transit"
        state = _state(r.get("verdict"))
        title = {"detected": f"{name}   Tc {s['tc'][0]:.5f} ± {s['tc'][1]:.5f} BJD_TDB",
                 "inconclusive": f"{name}   INCONCLUSIVE   Tc {s['tc'][0]:.5f} ± {s['tc'][1]:.5f}",
                 "none": f"{name}   NO TRANSIT MEASURED (model shown for reference)"}[state]
        if r.get("with_flagged"):
            title += f"   incl. {r['with_flagged']['n']} flagged"
        ax.set_title(title + f"   ({self.meta_for_files.get('source', '')})", fontsize=10,
                     color={"detected": "black", "inconclusive": "#c26a00", "none": "#b00020"}[state])
        lo = min(np.percentile(y, 1), model.min()) - 0.004
        hi = max(np.percentile(y, 99), 1.0) + 0.004
        ax.set_ylim(lo, hi)
        axr.plot(x, r["residuals"] / r["baseline"] * 100, ".", color="#9aa7b0", ms=3)
        rb = _bin(x, self._outlier_bin_values(r, r["residuals"] / r["baseline"] * 100), width)   # 2.3.2 (item 6): the same bins as above
        if rb:
            axr.plot([b[0] for b in rb], [b[1] for b in rb], "o", color="k", ms=3)
        axr.axhline(0, color="k", lw=0.8)
        axr.set_ylabel("Resid. %")
        axr.set_xlabel("Hours from fitted mid-transit")
        axr.grid(alpha=0.3)
        # 2.2.9: the x range is the data plus the fitted transit, never stretched to a predicted Tc far away.
        xd_lo, xd_hi = float(np.nanmin(x)), float(np.nanmax(x))
        if trim_x:
            # 2.2.17 (item 5): the grayed trimmed spans stay in view.
            xd_lo, xd_hi = min(xd_lo, trim_x[0]), max(xd_hi, trim_x[1])
        if t14 / 2 >= xd_lo and -t14 / 2 <= xd_hi:
            x_lo, x_hi = min(xd_lo, -t14 / 2) - 0.25, max(xd_hi, t14 / 2) + 0.25
        else:
            # "Fit anyway" pulled to a Tc away from the data: show the data, not the empty hours between.
            x_lo, x_hi = xd_lo - 0.25, xd_hi + 0.25
        ax.set_xlim(x_lo, x_hi)
        self._draw_outliers(r, best, x, y, lo, hi)   # 2.4.0 fit-in F3 (#117): ringed; left-out points as crosses
        for label in ax.get_xticklabels():
            label.set_visible(False)
        self._make_span_selector(best["tc"])   # 2.2.17 (item 5): drag across the plot to fill the trim boxes
        self._set_margins()
        self.canvas.draw_idle()

    def _report_time_system(self, rep):
        """2.2.17 review: the fit, Tc and the trim's clock times assume BJD_TDB. A report in HJD_UTC is moved to BJD_TDB
        (TDB − UTC; the helio/bary difference is a few seconds); one in JD_UTC is converted when the star's position
        is known, else it stays as it is and the banner and notes say its times are JD_UTC. rep["time_note"] says
        what was done; rep["date_type"] is what the times now are."""
        dt = str((rep.get("header") or {}).get("DATE_TYPE", "")).strip().upper().replace(" ", "_")
        rep["date_type"], rep["time_note"] = "BJD_TDB", ""
        if not dt or dt.startswith("BJD"):
            return
        t = np.asarray(rep["t"], dtype=float)
        if dt.startswith("HJD"):
            rep["t"] = t + 69.184 / 86400.0   # TT − UTC since 2017 (1–5 s less before; Fable P2-12)
            _shift_report_times(rep, t)   # round 2: the report's own Tc and ephemeris move with the points
            rep["time_note"] = ("The report's times are HJD_UTC; SHOBS-P moved them to BJD_TDB (+69.184 s; good to a "
                                "few seconds).")
            return
        if dt.startswith("JD"):
            radec = self._report_radec(rep)
            if radec is not None:
                self._report_jd_to_bjd(rep, radec)
            else:
                # 2.4.0 fit-in F4 (m811): the star's position is looked up from the report's planet (open_report
                # starts it; _ephemeris_found converts the times when it lands). Until then, and when the lookup
                # finds nothing, the times stay JD_UTC and the note says so.
                rep["date_type"] = "JD_UTC"
                rep["radec_pending"] = True
                rep["time_note"] = JD_UTC_NOT_CONVERTED   # open_report says "looking up…" while its lookup runs
            return
        # 2.4.0 fit-in F4 (m812): Tc is labeled with the report's own time system and no O − C is stated (it was
        # fitted "as BJD_TDB" and an O − C still went into the files); the note says which systems are converted.
        rep["date_type"] = dt
        rep["time_note"] = TIMES_NOT_CONVERTED.format(dt=dt)

    @staticmethod
    def _report_jd_to_bjd(rep, radec, looked_up: str = "") -> None:
        """A JD_UTC report's times to BJD_TDB at the star's position (degrees); the report's own Tc and ephemeris move
        with the points. looked_up (2.4.0 fit-in F4, m811): where the position came from, when SHOBS-P looked it up
        from the report's planet."""
        t = np.asarray(rep["t"], dtype=float)
        h = rep.get("header") or {}
        lat, lon = _float_or_none(h.get("OBSLAT")), _float_or_none(h.get("OBSLON"))
        converted = None
        if lat is not None and lon is not None:     # round 2 nit: the site only when the header gives it
            try:
                converted = core.convert_times(t, "BJD_TDB", radec[0], radec[1], lat, lon)
            except Exception:
                converted = None
        if converted is None:
            converted = t + np.asarray(tc.bjd_minus_jd_days(t, radec[0], radec[1]), dtype=float)
        rep["t"] = np.asarray(converted, dtype=float)
        _shift_report_times(rep, t)   # round 2: the report's own Tc and ephemeris too
        rep["date_type"] = "BJD_TDB"
        rep["radec_pending"] = False
        rep["time_note"] = ("The report's times are JD_UTC; SHOBS-P converted them to BJD_TDB"
                            + (f" at the position of its star, looked up from the planet ({looked_up})." if looked_up
                               else "."))

    # ---- 2.2.17 (item 4): Comp health and Use comps from the Transit fit page ---------------
    def _comp_windows_ok(self) -> str:
        """'' when Comp health / Use comps can open here, else why not (a report shown, or no photometry)."""
        if self.report is not None and self.app.observations:
            return ("Comp health and Use comps are for this session's photometry: choose its night above (or Close "
                    "report).")
        if self.report is not None or not self.app.observations:
            return "Comp health needs this session's photometry."
        return ""

    def _update_comp_buttons(self):
        why = self._comp_windows_ok()
        # 2.4.0 fit-in F2: the buttons' state is their gate's (_comp_windows_ok and the run lock)
        _refresh_gates(self.app)
        self.comp_hint.set(why)

    def open_comp_health(self):
        why = self._comp_windows_ok()
        if why:
            self.app.status.set(why)
            return
        self.app.show_comp_health()

    # ---- 2.4.0 fit-in F4 (#93): Fit with saved priors -----------------------------------------------------
    def _saved_key(self):
        """What saved priors belong to: this report, or this night, and the planet's name."""
        src = ("report", id(self.report)) if self.report is not None else ("night", self.night.get())
        return src + (_norm((self.current_planet() or {}).get("name")),)

    def _saved_priors_why(self) -> str:
        if self._job_why():
            return self._job_why()
        if self.report is None and not self.night.get():
            return "Choose a night or open a report first."
        if not self.current_planet():
            return "Enter the planet on the Input page first, or open a report."
        return ""

    def _with_saved_priors(self, planet):
        """The planet for a fit: with the saved priors while they are in use for this source, else as it is. Saved
        priors that belong to another night, report or planet are dropped, with a Log line."""
        sp = getattr(self, "_saved_priors", None)
        if not sp or not planet:
            return planet
        if sp.get("key") != self._saved_key():
            self._drop_saved_priors("the night, the report or the planet changed")
            return planet
        return tc.apply_saved_inputs(planet, sp["saved"], sp.get("file", ""))

    def _drop_saved_priors(self, why: str = "") -> None:
        if getattr(self, "_saved_priors", None):
            self.app.log(f"Transit fit: saved priors ({self._saved_priors.get('file')}) no longer in use"
                         + (f": {why}." if why else "."))
        self._saved_priors = None
        try:
            self.saved_priors_button.configure(text=SAVED_PRIORS_BUTTON)
        except Exception:
            pass

    def _settings_beside_report(self) -> str:
        """<report stem>_settings.txt beside the opened report, when it is there ('' otherwise)."""
        path = (self.report or {}).get("path") or ""
        if not path:
            return ""
        cand = os.path.splitext(path)[0] + "_settings.txt"
        return cand if os.path.isfile(cand) else ""

    def fit_with_saved_priors(self, path: str | None = None):
        """Fit transit with the exact inputs (period, T0, a/R*, b, Rp/R*, T14, Teff, the shape and limb-darkening
        priors) stored in a fit's settings file, fit CSV or fit file. Pressed again while they are in use, it fits
        with the current priors instead."""
        why = self._saved_priors_why()
        if why:
            self.app.status.set(why)
            return
        if getattr(self, "_saved_priors", None) and path is None:
            self._drop_saved_priors("Fit with the current priors was pressed")
            self.fit()
            return
        if path is None:
            beside = self._settings_beside_report()
            start = os.path.dirname(beside) if beside else (os.path.dirname((self.report or {}).get("path") or "")
                                                            or self.app.output_folder() or None)
            path = filedialog.askopenfilename(
                parent=self.app, title="Settings file of the fit whose priors to use", initialdir=start,
                initialfile=os.path.basename(beside) if beside else None,
                filetypes=[("Settings file, fit CSV or fit file", "*_settings.txt *_transit_fit.csv *_fit.txt"),
                           ("All files", "*.*")])
            if not path:
                return
        try:
            with open(path, encoding="utf-8-sig", errors="replace") as fh:
                saved = tc.parse_fit_inputs(fh.read())
        except OSError as exc:
            messagebox.showerror("SHOBS-P", f"Could not read {os.path.basename(path)}:\n{exc}", parent=self.app)
            return
        name = os.path.basename(path)
        if not saved:
            messagebox.showinfo("SHOBS-P", SAVED_PRIORS_NONE.format(name=name), parent=self.app)
            return
        mine = (self.current_planet() or {}).get("period")
        theirs = saved["planet"]["period"]
        if mine and abs(theirs - mine) > 0.01 * mine:
            # another planet's file, most likely: ask before using it (default No)
            if not core_ask_no(self.app, SAVED_PRIORS_OTHER.format(name=name, theirs=theirs, mine=mine)):
                return
        self._saved_priors = {"saved": saved, "file": name, "key": self._saved_key()}
        try:
            self.saved_priors_button.configure(text=SAVED_PRIORS_OFF_BUTTON)
        except Exception:
            pass
        self.app.log(f"Transit fit: fitting with the priors saved in {name} ({saved['n']} fit-input lines read)"
                     + ("" if saved.get("priors") is not None else
                        "; that file has no 'shape priors used' line, so the priors are worked out from its values")
                     + ". Fit with the current priors goes back.")
        self.fit()

    def open_use_comps(self):
        why = self._comp_windows_ok()
        if why:
            self.app.status.set(why)
            return
        self.app.choose_comps()

    def open_use_comps_untick(self):
        """2.4.0 fit-in F4 (m754): Use comps… with the comp that drives the spread already unticked. Nothing changes
        until the user presses Apply there (the transit is then fitted again, as after any Use comps change)."""
        why = self._job_why() or self._comp_windows_ok()
        name = getattr(self, "_comp_driver", "")
        if why or not name:
            self.app.status.set(why or "No single comp drives the spread of this fit.")
            return
        self.app.log(f"Transit fit: Use comps opened with {name} unticked (leaving it out moves the fit most); "
                     "nothing changes until Apply.")
        self.app.choose_comps(untick=[name])

    def _show_comp_driver(self) -> None:
        """The untick button follows the fit on the page: there only while its comp check names one comp."""
        ce = (self.result or {}).get("comp_err") or {}
        name = ce.get("driver") or ""
        if self.report is not None:
            name = ""
        self._comp_driver = name
        try:
            self.untick_button.configure(text=UNTICK_BUTTON.format(name=name or "…"))
            self.groups.show("comps", self.untick_button, bool(name))
        except Exception:
            pass

    def _comp_link_wanted(self, text: str) -> bool:
        """A comp-choice caution (the comp-noise warning, the leave-one-comp-out cautions) gets a Comp health link
        when Comp health can open (this session's photometry is shown)."""
        return str(text).startswith(COMP_CAUTION_PREFIXES) and not self._comp_windows_ok()

    def comps_changed(self):
        """Called by the App after Use comps applied a new comp set in Transits mode: the shown fit is stale and is
        cleared (a fit or comp check running now is not shown: _finish_fit and _comp_check_done see the changed
        signature). 2.3.2 (item 2): the page then waits for Fit transit, so a detrend can be set first."""
        if self.report is not None:
            return       # the page shows a report; the photometry's fit is redone when its night is chosen again
        self._auto_tried = None      # the same comps as an earlier automatic fit still refit
        comps = ", ".join(self.app.active_comps or self.app.comps_used)
        if self._fitting or getattr(self, "_checking", False):
            self._refit_pending = True
            self._check_stale(auto=False)
            what = "fit" if self._fitting else "comp check"
            self._notes_text([("info", f"Comps changed (now {comps}): the running {what} is not used. When it ends, "
                                       "set the detrend and press Fit transit.")])
            self.app.log(f"Transit fit: comps changed; the running {what} is not used. Press Fit transit when it ends.")
            self.app.status.set(f"Comps in use: {comps}. Press Fit transit when the running {what} ends.")
            return
        on_screen = getattr(self.app, "transit_page_on_screen", lambda: True)()
        self._check_stale(auto=on_screen)
        if on_screen and self.result is None:
            self._await_fit(f"Comps in use: {comps}.")

    def _run_pending_refit(self):
        if not self._refit_pending or self._fitting or getattr(self, "_checking", False):
            return      # our own fit or check calls this again when it ends
        if self.report is not None or not getattr(self.app, "transit_page_on_screen", lambda: True)():
            self._refit_pending = False   # review: refitted when the page is next shown (refresh), never unannounced
            return
        if self.app.busy:
            # Review: another job holds the app; look again shortly instead of leaving the flag set for ever.
            self.app.after(1000, self._run_pending_refit)
            return
        self._refit_pending = False
        if self.report is None and getattr(self.app, "transit_page_on_screen", lambda: True)():
            self._auto_tried = None
            self._check_stale(auto=True)

    # ---- 2.2.17 (item 5): trim -------------------------------------------------------------
    def _report_same_star(self, report=None) -> bool:
        """Fable nit (#105): the report's planet or host has the Input page's (or the planet lookup's) name."""
        rp = ((report if report is not None else self.report) or {}).get("planet") or {}
        names = {_norm(rp.get("name")), _norm(rp.get("host"))} - {""}
        app = self.app
        info = getattr(app, "planet_info", None) or {}
        mine = {_norm(app.planet_name.get()), _norm(app.star_id.get()), _norm(info.get("name")),
                _norm(info.get("host"))} - {""}
        return bool(names & mine)

    def _report_radec(self, report=None):
        """The report's target RA/Dec (degrees) when the Input page or the planet lookup is for the same star."""
        rp = ((report if report is not None else self.report) or {}).get("planet") or {}
        names = {_norm(rp.get("name")), _norm(rp.get("host"))} - {""}
        app = self.app
        mine = {_norm(app.planet_name.get()), _norm(app.star_id.get())} - {""}
        if names & mine:
            try:
                return app.target_radec_deg()
            except Exception:
                pass
        info = getattr(app, "planet_info", None) or {}
        if names & ({_norm(info.get("name")), _norm(info.get("host"))} - {""}) and info.get("ra") is not None \
                and info.get("dec") is not None:
            return float(info["ra"]), float(info["dec"])
        return None

    def _time_map_for(self, t):
        """(BJD_TDB sorted, BJD_TDB − JD_UTC there, exact) for the clock times of the trim. Photometry: from each
        frame's JD and BJD. A report has BJD only: BJD − JD from the target's position when known (a few seconds),
        else TDB − UTC alone (local times then good to about ±9½ minutes: BJD_TDB − JD_UTC runs from about −7 to
        +9½ min)."""
        t = np.asarray(t, dtype=float)
        ok = np.isfinite(t)
        jd = (self._data_extra or {}).get("jd") if self.report is None else None
        if jd is not None and len(jd) == len(t):
            off = t - np.asarray(jd, dtype=float)
            exact = True
        elif (self.report or {}).get("date_type") == "JD_UTC":
            off = np.zeros(t.shape)      # 2.2.17 review: the times are JD_UTC already
            exact = True
        else:
            radec = self._report_radec()
            if radec is not None:
                off = np.asarray(tc.bjd_minus_jd_days(t - 69.184 / 86400.0, radec[0], radec[1]), dtype=float)
                exact = True
            else:
                off = np.full(t.shape, 69.184 / 86400.0)
                exact = False
        ok &= np.isfinite(off)
        order = np.argsort(t[ok])
        return t[ok][order], off[ok][order], exact

    def _bjd_to_clock(self, bjd: float, tmap=None) -> str:
        tmap = tmap or self._time_map
        off = float(np.interp(bjd, tmap[0], tmap[1])) if tmap is not None and len(tmap[0]) else 69.184 / 86400.0
        return tc.jd_to_local(bjd - off + 30.0 / 86400.0).strftime("%H:%M")   # nearest minute (review)

    def _bjd_offset(self, bjd: float, ascii_only: bool = False) -> str:
        """2.2.21 (#22): the site's UTC offset at that time ('UTC−7'), '' when it cannot be told."""
        tmap = self._time_map
        off = float(np.interp(bjd, tmap[0], tmap[1])) if tmap is not None and len(tmap[0]) else 69.184 / 86400.0
        try:
            return site_time.offset_at(bjd - off, ascii_only)
        except (OverflowError, ValueError, OSError, TypeError):
            return ""

    def _clock_to_bjd(self, text: str, tmap) -> float | None:
        """A trim box: local clock time (as parse_clock reads it) or a BJD_TDB number -> BJD_TDB; None when empty.
        A clock time is taken on the date that puts it nearest the middle of the data, so 00:42 on a night that
        started at 20:41 is the next morning's 00:42."""
        import datetime as _dt
        raw = (text or "").strip()
        if not raw:
            return None
        if re.fullmatch(r"24\d{5}(\.\d*)?", raw):
            return float(raw)
        if re.fullmatch(r"[4-9]\d{4}\.\d*", raw):
            return float(raw) + 2400000.0     # review: a reduced JD (61329.699)
        h, m = parse_clock(raw)
        if tmap is None or not len(tmap[0]):
            raise ValueError("no data to trim")
        ts, off = tmap[0], tmap[1]
        jd_mid = float(np.median(ts) - np.median(off))
        mid = tc.jd_to_local(jd_mid)
        best = None
        for d in (-1, 0, 1):
            # 2.2.21 (#22): a typed time is the site's clock time (its zone, that night's daylight saving)
            jd = site_time.local_to_jd(mid.date() + _dt.timedelta(days=d), h, m)
            if best is None or abs(jd - jd_mid) < abs(best - jd_mid):
                best = jd
        return best + float(np.interp(best, ts - off, off))

    def _trim_mask(self, t, trims=None):
        """True for the points kept (outside every trimmed span)."""
        t = np.asarray(t, dtype=float)
        keep = np.ones(t.shape, dtype=bool)
        for lo, hi in (self._trims if trims is None else trims):
            keep &= ~((t >= lo) & (t <= hi))
        return keep

    def _apply_trim(self, t, flux, err, am):
        """Leave the trimmed points out of the arrays (and the flip flags, comp matrix and flagged frames that go with
        them). Returns (t, flux, err, am, trim info or None)."""
        if not self._trims:
            return t, flux, err, am, None
        t = np.asarray(t, dtype=float)
        keep = self._trim_mask(t)
        if keep.all():
            return t, flux, err, am, None
        if int(keep.sum()) < 20:
            raise ValueError(f"The trim leaves {int(keep.sum())} points; a transit fit needs at least 20. Clear trim "
                             "and trim less.")
        flux, err, am = np.asarray(flux, dtype=float), np.asarray(err, dtype=float), np.asarray(am, dtype=float)
        ex = self._data_extra if self._data_extra is not None else {}
        n = len(t)
        for key in ("after_flip", "comp_mags", "jd", "obs"):
            v = ex.get(key)
            if v is not None and len(v) == n:
                ex[key] = np.asarray(v)[keep]
        af = ex.get("after_flip")
        if af is not None and not (np.any(af) and not np.all(af)):
            ex["after_flip"] = None
        fl = ex.get("flagged")
        n_flagged = 0
        flagged_cut = None
        if fl is not None and len(fl.get("t", [])):
            fk = self._trim_mask(fl["t"])
            n_flagged = int((~fk).sum())
            if not fk.all():
                # 2.2.18 (item 18, review): flagged frames in a trimmed span, for the fit CSV's trimmed rows
                flagged_cut = {k: np.asarray(fl[k], dtype=float)[~fk] for k in ("t", "flux", "err")
                               if fl.get(k) is not None and len(fl[k]) == len(fk)}
                ex["flagged"] = ({k: (np.asarray(v)[fk] if isinstance(v, np.ndarray) and len(v) == len(fk) else v)
                                  for k, v in fl.items()} if fk.any() else None)
                left = ex["flagged"]
                if left is not None and left.get("obs") is not None and len(left["obs"]) == int(fk.sum()):
                    # 2.4.0 (#146, Fable R1 M2): the words follow the frames still there to put back
                    left["label"] = flagged_label(left["obs"])
                    left["ring_cut"] = ring_cut_info(left["obs"])
        cut_label = (fl or {}).get("label") or "flagged"
        if fl is not None and n_flagged and fl.get("obs") is not None and len(fl["obs"]) == len(fl.get("t", [])):
            cut_label = flagged_label(np.asarray(fl["obs"], dtype=object)[~fk])   # Fable R2 N4: those in the span
        info = self._trim_info(t, flux, ~keep, n_flagged, cut_label, err)
        if flagged_cut and len(flagged_cut.get("t", [])) and len(flagged_cut.get("flux", [])):
            info["flagged_cut"] = dict(flagged_cut, label=cut_label)
        return t[keep], flux[keep], err[keep], am[keep], info

    def _trim_info(self, t, flux, cut, n_flagged=0, flag_label="flagged", err=None):
        spans = []
        for lo, hi in self._trims:
            m = cut & (t >= lo) & (t <= hi)
            if m.any():
                first, last = float(t[m].min()), float(t[m].max())
                spans.append({"first": first, "last": last, "n": int(m.sum()),
                              "clock": f"{self._bjd_to_clock(first)}–{self._bjd_to_clock(last)}",
                              # 2.2.21 (#22): the site's UTC offset that night ("UTC−7"; ASCII for the report note)
                              "utc": self._bjd_offset(first), "utc_ascii": self._bjd_offset(first, True)})
        spans.sort(key=lambda s_: s_["first"])
        exact = bool(self._time_map[2]) if self._time_map else False
        where = "; ".join(f"{s_['clock']} local time{' (' + s_['utc'] + ')' if s_['utc'] else ''} (BJD_TDB {s_['first']:.5f}–{s_['last']:.5f}, {s_['n']} point"
                          f"{'s' if s_['n'] != 1 else ''})" for s_ in spans)
        n = int(cut.sum())
        approx = "" if exact else " Local times are approximate (up to about 9½ min: the report's star position is not known)."
        fl_text = (f" ({n_flagged} frame{'s' if n_flagged != 1 else ''} flagged {flag_label} there "
                   f"{'are' if n_flagged != 1 else 'is'} left out too)" if n_flagged else "")   # Fable R2 N4
        text = (f"Trimmed: {where}{fl_text}. These {n} points are left out of the fit, the verdict, the rms, the comp "
                f"check and the saved files; Clear trim puts them back.{approx}")
        note = ("SHOBS-P: trimmed (left out of the fit) " + "; ".join(
            f"BJD_TDB {s_['first']:.5f}-{s_['last']:.5f} ({s_['clock'].replace('–', '-')} local time"
            f"{' (' + s_['utc_ascii'] + ')' if s_['utc_ascii'] else ''}, "
            f"{s_['n']} points)"
            for s_ in spans))
        return {"spans": spans, "n": n, "n_flagged": n_flagged, "text": text, "report_note": note, "exact": exact,
                "t": t[cut], "flux": np.asarray(flux, dtype=float)[cut],
                "err": (np.asarray(err, dtype=float)[cut] if err is not None else None)}   # 2.2.18 (item 18)

    def _trim_source_check(self):
        """Review: a trim belongs to its data; a loaded, closed or new series (same night key or not) drops it."""
        gen = getattr(self.app, "_series_gen", 0)
        if self._trims and getattr(self, "_trim_gen", gen) != gen:
            self._reset_trim()
            self.app.log("Transit fit: the series changed, so the trim was cleared.")
        self._trim_gen = gen

    def _reset_trim(self):
        self._trims = []
        self._drag = None
        self._airmass_offer = None   # 2.4.0 (#63): an offer belongs to the fit it was made for
        try:
            self.groups.show("points", self.trim_airmass_button, False)
        except Exception:
            pass
        try:
            self.trim_from.set("")
            self.trim_to.set("")
        except Exception:
            pass
        self._update_trim_text()

    def _update_trim_text(self):
        trim = (self.result or {}).get("trim")
        if trim:
            # Review: short (no wrap needed at high DPI); the notes name every span.
            sp = trim["spans"]
            self.trim_text.set(f"Trimmed: {sp[0]['clock']} ({(sp[0].get('utc') + ', ') if sp[0].get('utc') else ''}{sp[0]['n']} pts)" if len(sp) == 1 else
                               f"Trimmed: {len(sp)} spans, {trim['n']} pts (see the notes)")
        elif self._trims:
            self.trim_text.set(f"{len(self._trims)} trimmed span{'s' if len(self._trims) != 1 else ''} set; "
                               "Fit transit applies it.")
        else:
            self.trim_text.set("site's local time (HHMM or HH:MM) or BJD_TDB; or drag across the plot")   # 2.2.21 (#22)

    def _trim_typed(self):
        """2.4.0 fit-in F2: as From / To are typed (or dragged), the hint says why the span cannot be trimmed (a
        box not understood, no points, too few left); otherwise it shows what is trimmed, as before."""
        try:
            if not hasattr(self, "_trims"):
                return
            why = "" if not (self.trim_from.get().strip() or self.trim_to.get().strip()) else self._trim_why()
            if why and why not in (gate.BUSY_REASON, COMP_CHECK_RUNNING):
                self.trim_text.set(why)
            else:
                self._update_trim_text()
            _refresh_gates(self.app)
        except Exception:
            pass

    def _trim_times(self):
        """(t BJD_TDB, time map) of the source the trim applies to, for the live Trim reason: worked out again only
        when the data change (_signature), and never touching what a fit reads (_data_extra is put back)."""
        # 2.4.0 fit-in F2 review (S1): the key's point part is kept until the series changes (gate.series_memo), so
        # the gate timer does not walk the series four times a second; a failure is kept too (no night, say).
        key = (self._signature(cheap=True), self.app.lat.get(), self.app.lon.get(), bool(self.flip_at_gap.get()))
        cache = getattr(self, "_trim_cache", None)
        if cache is not None and cache[0] == key:
            if isinstance(cache[1], tuple):   # re-review R2-S1: a fresh exception each time (a kept one grows
                cls, args = cache[1]           # its traceback on every re-raise, ~28 MB/hour on the gate timer)
                try:
                    raise cls(*args)
                except TypeError:
                    raise ValueError(*args) from None
            return cache[1], cache[2]
        keep = self._data_extra
        try:
            self._data_extra = {}
            t = np.asarray(self._data()[0], dtype=float)
            tmap = self._time_map_for(t)
        except Exception as exc:
            self._trim_cache = (key, (type(exc), exc.args), None)
            raise
        finally:
            self._data_extra = keep
        self._trim_cache = (key, t, tmap)
        return t, tmap

    def _trim_plan(self, t=None, tmap=None):
        """2.4.0 fit-in F2 (#79 item 6): the From–To span as Trim and refit would take it: (reason, plan). reason is
        '' when it can be trimmed, else the plain words why not (the button's grayed tooltip; the same rules as
        before, when they were boxes). plan = {lo, hi, swapped, inside, trims, kept} when it can."""
        a, b = self.trim_from.get().strip(), self.trim_to.get().strip()
        if not a and not b:
            return TRIM_TYPE_FIRST, None
        try:
            if t is None:
                t, tmap = self._trim_times()
            drag = getattr(self, "_drag", None) or {}
            lo = drag["lo"] if drag and a and a == drag.get("from") else self._clock_to_bjd(a, tmap)
            hi = drag["hi"] if drag and b and b == drag.get("to") else self._clock_to_bjd(b, tmap)
        except ValueError as exc:
            return f"Trim: {exc}", None
        lo = -math.inf if lo is None else lo
        hi = math.inf if hi is None else hi
        # 2.4.0 fit-in F2 (m819): From after To is the same span the other way round; taken as it is meant
        swapped = lo > hi
        if swapped:
            lo, hi = hi, lo
        trims = self._trims + [(lo, hi)]
        inside = ~self._trim_mask(t, [(lo, hi)])
        if not inside.any():
            return "No points fall between From and To: nothing to trim.", None
        kept = int(self._trim_mask(t, trims).sum())
        if kept < 20:
            return f"That trim would leave {kept} points; a transit fit needs at least 20.", None
        return "", {"lo": lo, "hi": hi, "swapped": swapped, "inside": inside, "trims": trims, "kept": kept}

    def _trim_why(self) -> str:
        """Trim and refit's gate: a job running, else the span's own reason (_trim_plan)."""
        job = self._job_why()
        if job:
            return job
        if not hasattr(self, "_trims"):
            return TRIM_TYPE_FIRST
        try:
            return self._trim_plan()[0]
        except Exception as exc:   # e.g. no night: the data's own words
            return str(exc).splitlines()[0] if str(exc) else FIT_FIRST

    def trim_and_refit(self):
        """Add the From–To span (an empty From = from the start, an empty To = to the end) to the trimmed spans and
        refit the same data (no new reduction; the same comps). 2.4.0 fit-in F2: the button is grayed with the
        reason while the span cannot be trimmed, so the refusals below are a status line (Enter in a box)."""
        if self._fitting or getattr(self, "_checking", False) or self.app.busy:
            self.app.status.set("Wait for the current fit or check to end, then Trim and refit.")
            return
        a, b = self.trim_from.get().strip(), self.trim_to.get().strip()
        if not a and not b:
            self.app.status.set(TRIM_TYPE_FIRST)
            return
        if self.report is None:
            self._trim_source_check()
        self._trim_gen = getattr(self.app, "_series_gen", 0)
        try:
            self._data_extra = {}
            t = np.asarray(self._data()[0], dtype=float)
            tmap = self._time_map_for(t)
            self._time_map = tmap
        except ValueError as exc:
            self.app.status.set(f"Trim: {exc}")
            return
        why, plan = self._trim_plan(t, tmap)
        if why:
            self.app.status.set(why)
            return
        if plan["swapped"]:
            # m819: the boxes show the span used (From before To)
            a, b = b, a
            self._drag = None
            self.trim_from.set(a)
            self.trim_to.set(b)
        self._trims = plan["trims"]
        self._drag = None
        self.app.log(f"Transit fit: trimming {int(plan['inside'].sum())} points ({a or 'start'} to {b or 'end'}) "
                     "and refitting.")
        self._update_trim_text()
        self.fit()

    def clear_trim(self):
        if not self._trims:
            self.trim_from.set("")
            self.trim_to.set("")
            self._drag = None
            self.app.status.set("Nothing is trimmed.")
            return
        if self._fitting or getattr(self, "_checking", False) or self.app.busy:
            self.app.status.set("Wait for the current fit or check to end, then Clear trim.")
            return
        self._reset_trim()
        self.app.log("Transit fit: trim cleared; refitting all points.")
        self.fit()

    def _span_dragged(self, lo: float, hi: float):
        """A drag across the fitted plot: its ends (BJD_TDB) into the From and To boxes, as local clock times; the
        exact times are used unless a box is edited."""
        a, b = self._bjd_to_clock(lo), self._bjd_to_clock(hi)
        self._drag = {"from": a, "to": b, "lo": lo, "hi": hi}
        self.trim_from.set(a)
        self.trim_to.set(b)
        r = self.result or {}
        t = np.asarray(r.get("t", []), dtype=float)
        n = int(((t >= lo) & (t <= hi)).sum()) if t.size else 0
        self.app.status.set(f"Trim span {a}–{b} ({n} point{'s' if n != 1 else ''}) marked: Trim and refit leaves it out.")

    def _make_span_selector(self, tc0):
        """A matplotlib SpanSelector on the fitted plot (hours from the fitted Tc), or none when tc0 is None."""
        old, self._span = self._span, None
        if old is not None:
            try:
                old.disconnect_events()
            except Exception:
                pass
        if tc0 is None or self.fig is None:
            return
        try:
            from matplotlib.widgets import SpanSelector
        except Exception:
            return

        def onselect(x0, x1):
            if not (math.isfinite(x0) and math.isfinite(x1)) or abs(x1 - x0) < 1e-6:
                return
            self._span_dragged(tc0 + min(x0, x1) / 24.0, tc0 + max(x0, x1) / 24.0)
        style = dict(facecolor="#9aa7b0", alpha=0.3)
        try:
            self._span = SpanSelector(self.ax, onselect, "horizontal", useblit=False, props=style, minspan=0.5 / 60)
        except TypeError:
            try:
                self._span = SpanSelector(self.ax, onselect, "horizontal", useblit=False, rectprops=style,
                                          minspan=0.5 / 60)
            except Exception:
                self._span = None
        except Exception:
            self._span = None

    def _draw_trim(self, r, best, x):
        """Gray the trimmed spans (both panels) and show their points faintly; returns the x range they need."""
        trim = r.get("trim")
        if not trim or not trim.get("spans"):
            return None
        ax, axr = self.ax, self.ax_r
        pad = max(float(r.get("cadence_days") or 0) * 24 / 2, 0.5 / 60)
        lo, hi = math.inf, -math.inf
        for k, sp in enumerate(trim["spans"]):
            x0, x1 = (sp["first"] - best["tc"]) * 24 - pad, (sp["last"] - best["tc"]) * 24 + pad
            for a_ in (ax, axr):
                a_.axvspan(x0, x1, color="#c8d0d6", alpha=0.45, lw=0, zorder=0,
                           label="trimmed (not fitted)" if (a_ is ax and k == 0) else None)
            ax.text((x0 + x1) / 2, 0.99, f"trimmed\n{sp['clock']}", transform=ax.get_xaxis_transform(), ha="center",
                    va="top", fontsize=7, color="#5d6d76")
            lo, hi = min(lo, x0), max(hi, x1)
        try:
            # The trimmed points themselves, faint: their raw flux over the fit's baseline at the nearest time.
            tt = np.asarray(trim["t"], dtype=float)
            ft = np.asarray(trim["flux"], dtype=float) / float(r.get("flux_median") or 1.0)
            order = np.argsort(r["t"])
            base = np.interp(tt, np.asarray(r["t"])[order], np.asarray(r["baseline"])[order])
            ax.plot((tt - best["tc"]) * 24, ft / base, "x", color="#b0bac1", ms=3, mew=0.6, zorder=1)
        except Exception:
            pass
        return lo, hi

    # ---- 2.2.17 (items 7, 9): names ---------------------------------------------------------
    def _report_column(self) -> str:
        """The table column of the opened report: "SHOBS-P 2.2.16 report", "EXOTIC 4.3.2 report", else "Report"."""
        sw = report_software((self.report or {}).get("header"))
        return f"{sw} report" if sw else "Report"

    def _own_time_system(self) -> str:
        """2.4.0 fit-in F4 (m812): the time system of an opened report whose times were NOT put on BJD_TDB ('JD_UTC'
        with no star position, or a system SHOBS-P does not convert, by its own name); '' for BJD_TDB times."""
        dt = str((self.report or {}).get("date_type") or "BJD_TDB")
        return "" if dt == "BJD_TDB" else core.ascii_safe(dt)

    def family_names(self) -> list:
        """The transit report and plot PNG names: AAVSO_<planet>_<date>_SHOBS-P.txt, <planet>_<filter>_<date>
        _SHOBS-P_transit.png. 2.2.17 (item 9): saved as one numbered set with the light-curve CSV (App._family_path)."""
        r = self.result or {}
        meta = self.meta_for_files or {}
        name = _file_planet(((r.get("planet") or {}).get("name")) or (self.current_planet() or {}).get("name"))
        filt = str(meta.get("filter") or "CV").strip() or "CV"
        date = str(meta.get("obsdate") or "").strip()
        png = f"{name}_{filt}_{date}_SHOBS-P_transit.png" if date else f"{name}_{filt}_SHOBS-P_transit.png"
        names = [f"AAVSO_{name}_{date}_SHOBS-P.txt", png, png[:-len(".png")] + "_fit.csv"]   # 2.2.18 (item 18)
        return ["".join(ch if ch not in '<>:"/\\|?*' else "_" for ch in n) for n in names]

    # ---- files -----------------------------------------------------------------------------
    def _file_meta(self, package: bool = False) -> dict:
        meta = dict(self.meta_for_files)
        meta["version"] = getattr(self.app, "app_version", "")
        meta["plot_bin_min"] = self._plot_bin_min_for(self.result)   # 2.4.0 (#125)
        st = self._target_status_shown()   # 2.2.21 (#32, item 14): for the fit summary (tc.fit_text)
        toi = st.get("toi") or {}
        # 2.2.21 review: only a real TOI answer goes into the files ("TOI status unknown" was a moment's outage)
        meta["toi_status"] = toi.get("text", "") if toi.get("state") == "toi" else ""
        meta["toi_url"] = toi.get("url", "") if toi.get("state") == "toi" else ""
        meta["exoclock_status"] = (st.get("exoclock") or {}).get("text", "")
        v = (self.result or {}).get("verdict")
        state = _state(v) if v else "detected"

        def ascii_(text):
            return (text.replace("Δ", "d").replace("±", "+/-").replace("σ", "sigma").replace("°", " deg")
                    .replace("−", "-").replace("×", "x").replace("²", "^2").replace("–", "-").replace("→", "->"))
        # 2.4.0 (Fable P2-15): the NOTES items are gathered with a rank and written most important first (the
        # verdict, the flip time report_flip_time reads back, O − C, the error scale Multi-night reads back); the long
        # diagnostics (robustness check, the two error terms, the time-curve depth, settings and gain) go to the
        # settings file written beside the report, with one pointer here. A flip night with everything on had
        # grown one #NOTES line past 2,000 characters.
        items = []

        def add(rank, text):
            if text:
                items.append((rank, len(items), text))
        moved = []
        wf = (self.result or {}).get("with_flagged")
        if wf:
            add(4, f"SHOBS-P: fit INCLUDES {wf['n']} frames flagged {wf['label']} (error bars x{wf['factor']:g})")
        rc = ((self.result or {}).get("excluded") or {}).get("ring_cut") if not wf else None
        if rc and rc.get("n"):   # 2.4.0 (#146): the frames left out because the target's sky ring is cut
            add(4, ascii_("SHOBS-P: " + tc.ring_cut_note(rc, ascii_only=True, report=True)))
        rin = (self.result or {}).get("ring_cut_in_fit")
        if rin and rin.get("n"):   # 2.4.0 (#146, Fable R1 m2)
            add(4, ascii_("SHOBS-P: " + tc.ring_cut_in_fit_note(rin, ascii_only=True, report=True)))
        own = self._own_time_system()
        if own and self.result is not None:
            # 2.2.17 review: never a silent mis-time: the times stayed JD_UTC (m812: or another system, named).
            add(1, f"SHOBS-P: times are {own} from the source report (not converted"
                   + ("; star position unknown)" if own == "JD_UTC" else ")"))
        trim = (self.result or {}).get("trim")
        if trim:
            add(4, ascii_(trim["report_note"]))   # 2.2.17 (item 5): the trimmed span(s)
        left = (self.result or {}).get("left_out")
        if left:   # 2.4.0 fit-in F3 (#117): points left out as single-point outliers
            add(4, ascii_(left["report_note"]))
        add(1, tc.grazing_note(self.result))   # 2.4.0 (John 30 Dec): beside the report's (Rp/R*)^2 Depth
        o = tc.oc_summary(self.result or {})
        if o is not None and state != "none" and not own:
            add(2, "SHOBS-P " + tc.oc_text(o, ascii_only=True))   # 2.2.19 (#29): Tc against the prediction
        # independent review R2-6: moved to the settings file only when that file is written and holds it: never for
        # the ExoFOP package (it has no settings file), and the robustness check / two error terms only with the
        # run's settings (a report's refit has none)
        with_settings = not package
        with_repro = with_settings and bool(meta.get("repro"))
        cnote = tc.curve_depth_note(self.result or {}, ascii_only=True)
        if cnote and with_settings:
            moved.append("the time-curve depth")   # 2.4.0 (John 19 Nov): in the settings file (Fit input detrend note)
        elif cnote:
            add(5, ascii_("SHOBS-P: " + cnote))
        add(5, ascii_(tc.detrend_report_note(self.result or {})))   # 2.4.0 (#103)
        enote = tc.err_scaled_note(self.result or {})
        if enote:   # 2.4.0 fit-in F4 (nit): the report's ERR column is the scaled error; Multi-night reads S back
            add(3, ascii_("SHOBS-P: " + enote))
        two = tc.two_term_text(self.result or {}, ascii_only=True)
        if two and with_repro:
            moved.append("the two error terms")   # 2.4.0 fit-in F4 (#35): in the settings file
        elif two:
            ref = tc.comp_reference_text((self.result or {}).get("comp_loo"), ascii_only=True)
            add(6, ascii_("SHOBS-P: " + two + (f" ({ref})" if ref else "")))
        rob = (self.result or {}).get("robust")
        if rob and with_repro:
            moved.append("the robustness check")   # 2.4.0 step 6b (#35): in the settings file
        elif rob:
            add(6, ascii_("SHOBS-P " + tc.robustness_text(rob, ascii_only=True)))
        add(1, ascii_(tc.flip_report_note(self.result or {})))
        snote = self.settings_note(meta, self.result or {})
        if snote and with_settings:
            moved.append("the settings and gain")   # 2.2.19 (#39, #40): in the settings file
        elif snote:
            add(5, ascii_(snote))   # independent review R2-6: the package keeps the compact settings item
        for bf in [f for f in (self.result or {}).get("bound_flags") or [] if f.get("level", "warn") == "warn"]:
            add(5, ascii_("SHOBS-P: " + bf["text"]))   # 2.2.19 (#31): a parameter pinned by its allowed range
        if state == "detected" and v and v.get("size_caution"):   # 2.4.0 (#70)
            add(0, ascii_("SHOBS-P: detected; size caution: " + v["size_caution"]))
        if state == "detected" and v and v.get("depth_unreliable"):
            add(0, ascii_("SHOBS-P: timing usable, depth unreliable: " + v["depth_unreliable"]))
        if state != "detected":
            label = "INCONCLUSIVE" if state == "inconclusive" else "NO TRANSIT MEASURED"
            add(0, ascii_(f"SHOBS-P verdict {label}: " + v["reason"].replace("\n", " ")))
        if moved:
            words = moved[0] if len(moved) == 1 else ", ".join(moved[:-1]) + " and " + moved[-1]
            add(9, "SHOBS-P: " + words + (" is" if len(moved) == 1 else " are")
                + " in the settings file saved beside this report")
        old = meta.get("notes") or ""
        if self.report is not None and self.result is not None:
            old = notes_without_old_fit(old, [t for _r, _i, t in items])
        parts = ([old] if old else []) + [t for _r, _i, t in sorted(items)]
        meta["notes"] = " | ".join(parts)
        return meta

    def save_png(self):
        """2.2.7: the transit plot as shown, with the planet, source, verdict and results table above it. Works for a
        fit of photometry or of an EXOTIC report."""
        if not self.result or self.fig is None:
            return   # 2.4.0 fit-in F2 (m827): the button is greyed until a fit is shown
        if self._still_checking("plot PNG"):
            return
        fname = self.family_names()[1]
        # 2.2.17 (item 9 nit): one number for the report, CSV and PNG of one fit (the PNG had its own _N counter).
        path = self.app.output_path(fname, title="Save transit plot PNG", defaultextension=".png",
                                    filetypes=[("PNG", "*.png")], parent=self.app, family=True)
        if not path:
            return
        try:
            self._write_png(path)
        except Exception as exc:
            messagebox.showerror("SHOBS-P", f"Could not save the PNG: {exc}\n\n{SAVE_ELSEWHERE}")
            return
        self.app.status.set(f"Wrote {path}" + self._aavso_older_fit_note())
        self.app.log(f"Transit plot PNG: {path}")
        self._save_corner_beside(path)

    def _aavso_older_fit_note(self) -> str:
        """2.4.0 fit-in F4 (nit, 6 Nov): the plot PNG and the CSVs of a new fit are saved while the AAVSO exoplanet
        report on disk (saved this session, same night) is still the earlier fit's: one plain sentence for the status
        line and the Log says so and names the button. '' when no report was saved or it is of this fit."""
        saved = self.__dict__.get("_aavso_saved")
        if not saved or not self.result:
            return ""
        if saved["serial"] == fit_serial(self.result) or saved["nights"] != tuple(self._fit_nights() or ()):
            return ""
        note = (f" The AAVSO exoplanet report saved earlier ({os.path.basename(saved['path'])}) is of the fit before "
                "this one: press Save AAVSO exoplanet report… to save this fit's.")
        self.app.log(note.strip(), keep_status=True)
        return note

    def _save_corner_beside(self, png_path: str) -> str:
        """2.2.19 (#31): the corner plot beside the transit PNG, as <stem>_corner.png. A failure here never costs the
        plot PNG (logged only)."""
        if not (self.result or {}).get("chain"):
            return ""
        path = os.path.splitext(png_path)[0] + "_corner.png"
        mine = self.__dict__.get("_corners", {}).get(os.path.normcase(os.path.abspath(path)))
        if os.path.exists(path) and not (mine and mine[0] == fit_serial(self.result or {})):
            path = self.app._unique_path(path)   # never over an older one of another fit
        # 2.3.2 review M2: this fit's own corner plot (saved from the corner window first) is replaced, not doubled
        try:
            tpost.save_corner(self.result, path)
        except Exception as exc:
            self.app.log(f"Corner plot not saved: {exc}")
            return ""
        self.app.log(f"Corner plot PNG: {path}")
        self._corner_written(path, False)
        return path

    def _corner_written(self, path: str, shape_only: bool) -> None:
        """2.3.2 (item 10): which fit (and which view) a corner PNG of this session holds, so a second Save of the
        same plot names that file instead of writing a _2 copy."""
        self.__dict__.setdefault("_corners", {})[os.path.normcase(os.path.abspath(path))] = (
            fit_serial(self.result or {}), bool(shape_only))

    def corner_save_target(self, shape_only: bool, claim: bool = False) -> tuple:
        """2.3.2 (item 10): (path, how) for the corner plot's Save PNG… With an Output folder, the name has the
        number of this fit's saved set (X_transit_2_corner.png beside X_transit_2.png), not a counter of its own (it
        gave X_transit_corner_2.png, and _corner.png + _corner_2.png for one fit). how: "new"; "same" (that file
        holds this fit in this view already: nothing to write); "replace" (it holds this fit in the other view,
        written this session: the view shown replaces it, one corner plot per fit). Without an Output folder,
        ("", "new"): the save dialog decides. claim: the save is happening now, so a new set number is taken for
        this fit (review M2: the plot PNG and report saved after it then share that number)."""
        folder = self.app._out_folder()
        if not folder:
            return "", "new"
        stem = os.path.splitext(self.family_names()[1])[0]
        name = stem + "_corner.png"
        state = self.app._set_state(name)   # step 6c: a report fit's own set
        key = self.app._set_key(folder, name)
        if state and state.get("key") == key:
            path = self.app._suffixed(os.path.join(folder, name), state["k"])   # the set this fit was saved in
        else:
            path = self.app._family_path(folder, name, peek=not claim)   # the number its set gets (taken on claim)
        if os.path.exists(path):
            mine = self.__dict__.get("_corners", {}).get(os.path.normcase(os.path.abspath(path)))
            if mine and mine[0] == fit_serial(self.result or {}):
                return path, ("same" if mine[1] == bool(shape_only) else "replace")
            path = self.app._unique_path(path)   # an older file of another fit: never written over
        return path, "new"

    def open_corner(self):
        """2.2.19 (#31): the corner plot of the shown fit's MCMC samples, in its own window."""
        if self._corner_why():
            return   # 2.4.0 fit-in F2: the button is greyed until a fit with MCMC samples is shown
        CornerWindow(self.app, self)

    # ---- 2.4.0 (#122, Joanna 5 Dec): which frames the shown fit used, for the light-curve CSV ------------
    FIT_STATUS_MATCH_DAYS = 2e-6   # a frame matches a fitted point within 0.17 s (both are the same BJD_TDB numbers)

    def _frame_status_source(self, t):
        """The night's frames (clear, then cloud-flagged) and their BJD_TDB, as this fit took them from the
        photometry, before any trim or left-out point; None for a fit of an opened report (no frames)."""
        if self.report is not None:
            return None
        ex = self._data_extra or {}
        objs = list(ex.get("obs")) if ex.get("obs") is not None else []
        ts = [float(x) for x in np.asarray(t, dtype=float)]
        fl = ex.get("flagged")
        if fl is not None and fl.get("obs") is not None and len(fl.get("t", [])) == len(fl["obs"]):
            objs += list(fl["obs"])
            ts += [float(x) for x in np.asarray(fl["t"], dtype=float)]
        if not objs or len(objs) != len(ts):
            return None
        return {"night": self.night.get(), "paths": [getattr(o, "path", "") for o in objs], "t": np.asarray(ts)}

    def frame_fit_status(self) -> dict | None:
        """2.4.0 (#122): {"night", "status": {frame path: "yes" | "trimmed" | "outlier" | "no"}} for the fit on
        the page, or None (no fit, a fit of an opened report, or a fit whose frames no longer match the photometry).
        yes = fitted (also a flagged frame put back with Refit with flagged frames); trimmed = in a trimmed span (Trim, Trim
        high airmass); outlier = left out as a single-point outlier; no = a frame of the night the fit did not use
        (flagged, trimmed on the light curve, or without airmass)."""
        r = self.result
        src = getattr(self, "_status_src", None)
        if r is None or self.report is not None or not src or not len(src.get("paths") or []):
            return None
        # Fable S1: photometry changed since the fit (catalog magnitudes, a rerun, flags) with the same frame times
        try:
            if self._signature() != self._fit_signature:
                return None
        except Exception:
            return None
        t_all = np.asarray(src["t"], dtype=float)
        order = np.argsort(t_all)
        t_sorted = t_all[order]
        status = {p: "no" for p in src["paths"] if p}
        trim = r.get("trim") or {}
        groups = [(r.get("t"), "yes"), (trim.get("t"), "trimmed"),
                  ((trim.get("flagged_cut") or {}).get("t"), "trimmed"), ((r.get("left_out") or {}).get("t"), "outlier")]
        for times, word in groups:
            if times is None:
                continue
            for x in np.asarray(times, dtype=float).ravel():
                if not math.isfinite(x):
                    continue
                k = int(np.searchsorted(t_sorted, x))
                best = None
                for j in (k - 1, k):
                    if 0 <= j < len(t_sorted) and (best is None or abs(t_sorted[j] - x) < abs(t_sorted[best] - x)):
                        best = j
                if best is None or abs(t_sorted[best] - x) > self.FIT_STATUS_MATCH_DAYS:
                    return None   # the fit is not of these frames (the photometry changed since): no column
                path = src["paths"][int(order[best])]
                if path:
                    status[path] = word
        return {"night": src.get("night", ""), "status": status}

    def save_csv(self):
        """2.2.18 (item 18): Save light-curve CSV on the Transit page: the magnitude CSV (the Output page's), and with a
        fit shown also the fit CSV next to it, numbered with the report, plot and CSV of this fit (one save, one
        suffix). A fit of an opened report (no photometry) saves the fit CSV alone."""
        app = self.app
        path = ""
        # step 6c (item d): a fit of an opened report saves its fit CSV alone: the Output page's light curve is
        # another run's (TOI-2046 b's save wrote WASP-49 b's light curve again, 20 Nov)
        own_lc = bool(app.observations) and self.report is None
        if own_lc:
            path = app.save_csv()
            if not path:
                return
        if not self.result:
            return   # 2.4.0 fit-in F2: greyed with neither photometry nor a fit (_save_csv_why)
        name = self.family_names()[2]
        if app._out_folder():
            app._save_one_night = getattr(app, "_last_csv_scope", "") == "night" if path else False
            try:
                fit_path = app.output_path(name, title="Save transit fit CSV", defaultextension=".csv",
                                           filetypes=[("CSV", "*.csv")], parent=app, family=True)
            finally:
                app._save_one_night = False
        elif path:
            # review: named after the CSV the user chose, so the pair matches (mine.csv -> mine_transit_fit.csv)
            stem = os.path.splitext(os.path.abspath(path))[0]
            fit_path = app._unique_path(stem + "_transit_fit.csv")
        else:
            fit_path = app.output_path(name, title="Save transit fit CSV", defaultextension=".csv",
                                       filetypes=[("CSV", "*.csv")], parent=app)
        if not fit_path:
            return
        try:
            n = write_fit_csv(fit_path, self.result, self._own_time_system(), meta=self.meta_for_files)
        except Exception as exc:
            messagebox.showerror("SHOBS-P", f"Could not save the fit CSV: {exc}\n\n{SAVE_ELSEWHERE}")
            return
        app.log(f"Transit fit CSV: {fit_path} ({n} rows)")
        # 2.2.21 (#44): the fit CSV is recorded in the series for its night, so Fit the series' nights… finds it
        # (recorded first, so a series-file note goes on this save's own status line)
        if self._fit_nights():
            import multinight
            app._remember_report(multinight.FIT_CSV_KEY, self._fit_nights(), fit_path)
        app.status.set(app._series_note(f"Wrote {os.path.basename(path) + ' and ' if path else ''}"
                                        f"{os.path.basename(fit_path)}") + self._aavso_older_fit_note())
        self._series_hint_after_save()

    def _write_png(self, path: str):
        import io

        import matplotlib.image as mpimg
        from matplotlib.figure import Figure as _Fig
        from matplotlib.backends.backend_agg import FigureCanvasAgg

        buf = io.BytesIO()
        self._save_fig(buf, format="png", dpi=130, facecolor="#ffffff")
        buf.seek(0)
        plot = mpimg.imread(buf)
        ph, pw = plot.shape[:2]
        lines = [(self.planet_text.get(), 9, "#33424d", "normal")]
        if self.banner.get():
            lines.append((self.banner.get(), 9, "#8a4b00", "bold"))
        elif self.source_text.get():
            lines.append((self.source_text.get(), 9, "#33424d", "normal"))
        lines.append((self.verdict.get(), 11, {"detected": "#2e7d32", "inconclusive": "#c26a00",
                                              "none": "#b00020"}.get(_state(self.result.get("verdict")), "black"),
                      "bold"))
        if (self.result.get("verdict") or {}).get("depth_unreliable") or \
                (self.result.get("verdict") or {}).get("size_caution"):   # 2.4.0 (#70)
            lines[-1] = (lines[-1][0], 11, "#c26a00", "bold")
        if self.quality.get():
            lines.append((self.quality.get(), 9, "#33424d", "normal"))   # 2.2.14 (GitHub #5)
        all_cols = ["param", "shobs", "free", "pub", "exotic"]
        cols = list(getattr(self, "_display_cols", None) or all_cols[:4])
        labels = {"param": "Parameter", "shobs": "SHOBS-P (MCMC)", "free": "Free shape", "pub": "Published / prior",
                  "exotic": self._report_column()}   # 2.2.17 (item 7)
        heads = [labels[c] for c in cols]
        rows = [heads]
        for iid in self.table.get_children():
            try:
                vals = list(self.table.item(iid).get("values") or [])
            except Exception:
                vals = []
            by_col = dict(zip(all_cols, [str(v) for v in vals]))
            rows.append([by_col.get(c, "") for c in cols])
        # 2.2.17 (item 4): the notes without the on-screen Comp health link.
        notes = [ln.replace(" " + COMP_LINK, "").strip() for ln in self.notes.get("1.0", END).split("\n") if ln.strip()]
        w_in = pw / 130.0
        # 2.2.12: lines are wrapped by their measured width at their own size and weight (the old estimate of
        # 13 characters an inch ran long bold verdicts off the edge), and notes are wrapped in full, not cut.
        avail = (w_in - 0.4) * 130.0
        wrapped = [(part, size, colour, weight) for text, size, colour, weight in lines
                   for part in (wrap_to_width(text, avail, size, weight, 130) or [""])]
        note_lines = []
        for ln in notes:
            colour = "#b35c00" if ln.startswith("⚠") else "#33424d"
            note_lines += [(part, colour) for part in wrap_to_width(ln, avail, 8, "normal", 130)]
        header_h = 0.24 * len(wrapped) + 0.2 * len(rows) + 0.17 * len(note_lines) + 0.5
        fig = _Fig(figsize=(w_in, header_h + ph / 130.0), dpi=130, facecolor="#ffffff")
        FigureCanvasAgg(fig)
        total = header_h + ph / 130.0
        y = 1.0 - 0.25 / total
        for part, size, colour, weight in wrapped:
            fig.text(0.02, y, part, fontsize=size, color=colour, fontweight=weight, va="top")
            y -= 0.24 / total
        y -= 0.06 / total
        width = [max(len(r[k]) if k < len(r) else 0 for r in rows) for k in range(len(cols))]
        xs, cell_size = png_columns(rows, avail / (w_in * 130.0), w_in * 130.0)
        for j, r in enumerate(rows):
            for k, cell in enumerate(r):
                fig.text(xs[k], y, cell, fontsize=cell_size, va="top", family="monospace" if k else None,
                         fontweight="bold" if j == 0 else "normal", color="#1a1a1a")
            y -= 0.2 / total
        for part, colour in note_lines:
            fig.text(0.02, y, part, fontsize=8, color=colour, va="top")
            y -= 0.17 / total
        ax = fig.add_axes([0, 0, 1, (ph / 130.0) / total])
        ax.imshow(plot)
        ax.axis("off")
        fig.text(0.98, 1.0 - 0.08 / total, f"Created {core.dtg()} · SHOBS-P {getattr(self.app, 'app_version', '')}",
                 fontsize=7, color="#7a8a94", ha="right", va="top")
        fig.savefig(path, dpi=130, facecolor="#ffffff")

    def save_aavso(self):
        if self._beta_stop():
            return
        if not self.result:
            return   # 2.4.0 fit-in F2 (m838): greyed until a fit is shown
        if self._still_checking("AAVSO exoplanet report"):
            return
        if not self._confirm_export():
            return
        if self.report is None and not self.app._notes_check():   # 2.2.20 (#46): notes naming another star
            return
        meta = self._file_meta()
        # 2.2.17 (item 9 nit): one number for the report, CSV and PNG of one fit.
        path = self.app.output_path(self.family_names()[0], title="Save AAVSO exoplanet report",
                                    defaultextension=".txt", filetypes=[("Text", "*.txt")], parent=self.app,
                                    family=True)
        if not path:
            return
        try:   # 2.3.6 (#79 smaller bugs): a save that fails says so instead of dying in the window
            with core.AsciiWriter(path, newline="\n") as fh:
                fh.write(tc.aavso_exoplanet_report(self.result, meta))
        except Exception as exc:
            messagebox.showerror("SHOBS-P", f"The AAVSO exoplanet report could not be saved:\n{exc}\n\n"
                                            f"{SAVE_ELSEWHERE}", parent=self.app)
            return
        self.app.log(f"AAVSO exoplanet report: {path}")
        # 2.4.0 fit-in F4 (nit, 6 Nov): which fit this report holds, so a later save of another fit's files can say
        # that the report is the earlier fit's (_aavso_older_fit_note)
        self._aavso_saved = {"serial": fit_serial(self.result), "path": path,
                             "nights": tuple(self._fit_nights() or ())}
        self._write_settings(path, meta)
        self.app._remember_report("exoplanet", self._fit_nights(), path)   # 2.2.18 (item 10)
        if self.report is None:
            self.app._field_image_with_report(path)   # 2.2.19 (#28): not for an opened EXOTIC report's fit
        # 2.2.15 (item 8): the status line names the file and offers the upload page.
        # 2.3.2 (item 3): the Results row's own Open AAVSO Exoplanet Database… button; no second one on the status bar
        self.app.offer_upload(path, "Open AAVSO Exoplanet Database…", core.AAVSO_EXOPLANET_URL,
                              "the AAVSO Exoplanet Database (check its current instructions)", page_button=True)
        self._series_hint_after_save()   # 2.2.21 (#44)

    def _write_settings(self, report_path: str, meta: dict) -> str:
        """2.2.19 (#40): <report stem>_settings.txt beside the report: the full settings block. Never costs the
        report (logged on failure)."""
        lines = self.settings_lines(meta, self.result)
        if not lines and (self.result or {}).get("left_out"):
            lines = [self.left_out_settings_line(meta, self.result)]   # 2.4.0 fit-in F3 (#117): a report's fit too
        # 2.4.0 (#93): the fit's exact inputs at full precision (for a report's fit too, which has no other settings)
        try:   # Fable nit: never costs the report (a fit-inputs line that cannot be written is left out)
            inputs = tc.fit_inputs_lines(self.result) if self.result else []
        except Exception as exc:
            traceback.print_exc()
            self.app.log(f"Fit inputs not written to the settings file ({type(exc).__name__}: {exc}).", keep_status=True)
            inputs = []
        if not lines and not inputs:
            return ""
        if self._findings_apply():   # 2.3.6 (#79 item 2): the run's ⚠ lines go with the result it made
            lines = lines + self.app.run_findings_lines()
        lines = lines + inputs
        path = self.app._unique_path(os.path.splitext(report_path)[0] + "_settings.txt")   # never over an older one
        try:
            with core.AsciiWriter(path, newline="\n") as fh:
                fh.write(f"SHOBS-P {getattr(self.app, 'app_version', '')} settings for "
                         f"{os.path.basename(report_path)}\n" + "\n".join(lines) + "\n")
        except Exception as exc:
            self.app.log(f"⚠ Settings file not written: {exc}", keep_status=True)   # 2.3.6 (review S4, as m588)
            try:   # 2.4.0 (John 16 Nov): the Log starts hidden now, so this one also gets a box
                from clearv_app import SETTINGS_NOT_WRITTEN
                messagebox.showwarning("SHOBS-P", SETTINGS_NOT_WRITTEN.format(
                    name=os.path.basename(report_path), exc=exc), parent=self.frame)
            except Exception:
                pass
            return ""
        self.app.log(f"Settings file: {path}")
        return path

    def _fit_nights(self) -> list:
        """2.2.18 (item 10): the series night the shown fit is of ([] for a fit of an opened report)."""
        if self.report is not None or not self.result:
            return []
        night = self.night.get()
        return [night] if night else []

    def open_aavso_exoplanet(self):
        """2.2.15 (item 8): AAVSO Exoplanet Database's submit page."""
        if self.app._beta_no_upload():
            return
        self.app.open_link(core.AAVSO_EXOPLANET_URL, "the AAVSO Exoplanet Database's submit page")

    def exofop_page(self) -> tuple[str, str]:
        """2.2.15 (item 9): (URL, what) of the target's ExoFOP-TESS page: by TOI, else by TIC, else ExoFOP's home."""
        app = self.app
        names = [app.planet_name.get().strip(), app.star_id.get().strip()]
        info = dict(app.planet_info or {})
        typed = names[0].replace(" ", "").lower()
        known = {str(info.get(k) or "").replace(" ", "").lower() for k in ("name", "typed")}
        if typed and typed not in known:
            info = {}   # the last lookup was for another planet
        if self.report is not None:
            rp = self.report.get("planet") or {}
            if rp.get("name") and _norm(rp.get("name")) != _norm(names[0]):
                # 2.4.0 (#105): a report of another planet: its own TOI / TIC, never the Input page planet's
                names, info = [], {}
            names += [str(rp.get("name") or ""), str(rp.get("host") or "")]
        toi, tic = tc.exofop_ids(info, *names)
        url = core.exofop_target_url(toi=toi, tic=tic)
        if url:
            return url, (f"ExoFOP's page for TOI-{toi}" if toi and f"toi={int(toi)}" in url else f"ExoFOP's page for TIC {tic}")
        return core.EXOFOP_TESS_URL, "ExoFOP-TESS"

    def open_exofop(self):
        """2.2.15 (item 9): open the target's ExoFOP-TESS page (TOI or TIC), else ExoFOP-TESS's home. The first time,
        a hint on how ExoFOP uploads work."""
        app = self.app
        url, what = self.exofop_page()
        home = url == core.EXOFOP_TESS_URL
        # The hint once on the first click, and once more the first time ExoFOP's home has to stand in.
        if not app.settings.get("exofop_hint_shown") or (home and not app.settings.get("exofop_home_hint_shown")):
            app.settings["exofop_hint_shown"] = True
            if home:
                app.settings["exofop_home_hint_shown"] = True
            try:
                app._save_settings()
            except Exception:
                pass
            messagebox.showinfo(
                "SHOBS-P",
                ("No TOI or TIC number is known for this target, so ExoFOP-TESS's home page opens: search for the star "
                 "there.\n\n" if home else "")
                # 2.4.0 fit-in F4 (m842): two lines; the upload steps are in the manual (chapter 19, Reports)
                + "ExoFOP-TESS is for TESS targets (TOIs and TIC stars) only, and uploading needs an ExoFOP account "
                  "(log in first).\n\n"
                  "The upload steps and the data tag are in the user's manual, chapter 19 (Reports), under "
                  "\"To upload it\".",
                parent=app)
        app.open_link(url, what)
        if home:
            app.status.set("Opened ExoFOP-TESS (no TOI or TIC number known for this target): search for the star there.")

    def _still_checking(self, what: str) -> bool:
        """2.2.16 (item 6, review): files written while the comp check runs would miss its comp-choice line and
        cautions. 2.4.0 fit-in F2 (m844, John 24 Nov): the save buttons are grayed while it runs, so this is only a
        backstop: a status line, no box, no queued save."""
        if not getattr(self, "_checking", False):
            return False
        try:
            self.app.status.set(f"{COMP_CHECK_RUNNING} Save the {what} when that is done, so it carries the "
                                "comp-choice result.")
        except Exception:
            pass
        return True

    # ---- 2.4.0 fit-in F2 (#79 item 6): why a button is greyed ('' = it can work) ---------------------------------
    def _save_why(self) -> str:
        """The AAVSO report, ExoFOP package, ExoClock file and plot PNG: a fit must be shown (m827 m838 m845 m045),
        and not while the comp check runs (m844)."""
        if not self.result:
            return FIT_FIRST
        if getattr(self, "fig", None) is None:   # review N4: no plot library, not "no fit"
            return "Saving needs the plot, and matplotlib is not installed (run the setup again)."
        if getattr(self, "_checking", False):
            return COMP_CHECK_RUNNING
        return ""

    def _submit_why(self) -> str:
        """2.4.0 beta: the three submission saves (AAVSO exoplanet report, ExoFOP package, ExoClock) are grayed in a
        beta copy, whatever else holds; otherwise the same reasons as the other saves."""
        return getattr(self.app, "beta_why", "") or self._save_why()

    def _beta_stop(self) -> bool:
        """2.4.0 beta: True (said on the status line) in a beta copy. A backstop: the buttons are grayed."""
        why = getattr(self.app, "beta_why", "")
        if why:
            try:
                self.app.status.set(why)
            except Exception:
                pass
        return bool(why)

    def _save_csv_why(self) -> str:
        """Save light-curve CSV: this session's photometry (the magnitude CSV), or a fit (the fit CSV)."""
        if (self.app.observations and self.report is None) or self.result:
            return ""
        return CSV_NEEDS

    def _corner_why(self) -> str:
        if not self.result or ((self.result.get("chain") or {}).get("flat")) is None:
            return CORNER_NEEDS
        return ""

    def save_package(self):
        if self._beta_stop():
            return
        if not self.result:
            return   # 2.4.0 fit-in F2 (m845): greyed until a fit is shown
        if self._still_checking("ExoFOP package"):
            return
        if not self._confirm_export():
            return
        if self.report is None and not self.app._notes_check():   # 2.2.20 (#46)
            return
        folder = self.app.output_directory("Folder for the ExoFOP package", parent=self.app)
        if not folder:
            return
        r = self.result
        meta = self._file_meta(package=True)   # independent review R2-6: no settings file in the package
        planet = _file_planet(r["planet"].get("name"))
        from datetime import datetime, timezone
        t_first = float(r["t"].min())
        if r.get("trim") is not None and len(r["trim"].get("t", [])):
            t_first = min(t_first, float(np.min(r["trim"]["t"])))   # review: a trim never moves the package's date
        lo = r.get("left_out") or {}
        if len(lo.get("t", [])):
            # 2.4.0 fit-in F3 (review nit): nor does a first frame left out as an outlier (across midnight UTC)
            t_first = min(t_first, float(np.min(lo["t"])))
        date = datetime.fromtimestamp((t_first - 2440587.5) * 86400.0, tz=timezone.utc).strftime("%Y%m%d")
        base = f"{planet}_{date}_{meta.get('obscode') or 'obs'}_SHOBS-P"
        # 2.2.17 (item 9): the folder is ExoFOP_<planet>_<tag>; the files inside keep <planet>_<tag> names.
        dir_prefix = "ExoFOP_"
        # Never write into an earlier package: a second save of the same night becomes ..._2 (2.2).
        # 2.2.16 (item 4): folder only (no zip; an old package's .zip still counts as taken).
        out, k = os.path.join(folder, dir_prefix + base), 2
        while True:
            stale = getattr(self, "_stale_parts", set())
            if os.path.normcase(os.path.abspath(out + ".part")) in stale:
                # 2.2.16 (review): a duplicate .part left by an "unchanged" save whose removal failed then
                if _remove_tree(out + ".part"):
                    stale.discard(os.path.normcase(os.path.abspath(out + ".part")))
            if not (os.path.exists(out) or os.path.exists(out + ".zip") or os.path.exists(out + ".part")):
                break
            out, k = os.path.join(folder, f"{dir_prefix}{base}_{k}"), k + 1
        base = os.path.basename(out)[len(dir_prefix):]
        final = out
        # 2.2.16 (item 4): written into <folder>.part first; kept (renamed) only when it differs from the last package
        # of this fit in this folder (a double-click had made identical _3 and _4).
        out = final + ".part"
        os.makedirs(out, exist_ok=True)
        try:
            files, png_print = self._write_package_files(out, base, r, meta, planet)
            fingerprint = package_fingerprint(files, png_print)
            last = getattr(self, "_last_package", None)
            if (last and last.get("print") == fingerprint and os.path.isdir(last.get("folder", ""))
                    and os.path.normcase(os.path.dirname(os.path.abspath(last["folder"])))
                    == os.path.normcase(os.path.abspath(folder))):
                if not _remove_tree(out):
                    self._stale_parts = getattr(self, "_stale_parts", set()) | {os.path.normcase(os.path.abspath(out))}
                self.app.log(f"ExoFOP package unchanged: {last['folder']} (same fit and files; nothing new written)")
                self.app.status.set(self.app._series_note(   # 2.2.21 (nit j): "Series file updated: <name>."
                    f"ExoFOP package unchanged: {os.path.basename(last['folder'])}"))
                return
        except Exception:
            shutil.rmtree(out, ignore_errors=True)
            raise
        # 2.2.16 (review): on Windows renaming a folder fails while a file in it is still held open (antivirus,
        # indexer right after writing): retry briefly; if it still fails, keep the .part folder and say so.
        renamed = False
        for k in range(8):
            try:
                os.replace(out, final)
                renamed = True
                break
            except OSError:
                import time as _time
                _time.sleep(0.25 * (k + 1))
        if not renamed:
            self.app.log(f"ExoFOP package written to {out}, but it could not be renamed to {os.path.basename(final)} "
                         "(a file in it was still open). Rename the folder yourself, or save the package again.")
            messagebox.showinfo("SHOBS-P", f"The ExoFOP package is complete in\n{out}\nbut the folder could not be "
                                              f"renamed to {os.path.basename(final)}. Rename it yourself, or save "
                                              "the package again.", parent=self.app)
            return
        self._last_package = {"print": fingerprint, "folder": final}
        out = final
        self.app.log(f"ExoFOP package folder: {out}")
        # 2.2.17 (item 9): no AAVSO report copy inside (John); Save AAVSO exoplanet report writes that one.
        self.app.saved_notice(out, "Package folder: light curve (CSV), fit and ExoFOP notes (text), and the plot.")
        self.app._series_note("")   # 2.2.21 (nit j): the series note was shown by saved_notice; not carried further

    def _write_package_files(self, out, base, r, meta, planet):
        """2.2.16 (item 4): the package's files in folder out; returns (paths, the plot's PNG bytes without its DTG
        stamp, for the fingerprint, or None without a plot)."""
        files = []
        lc = os.path.join(out, f"{base}_lightcurve.csv")
        with open(lc, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow([core.created_line()])
            enote = tc.err_scaled_note(r)
            if enote:   # 2.4.0 fit-in F4 (nit): rel_flux_err is the scaled error; say so (one more "#" line)
                fh.write(core.ascii_safe("# " + enote.replace("ERR is", "rel_flux_err is", 1)) + "\r\n")
            w.writerow(["BJD_TDB", "rel_flux", "rel_flux_err", "airmass", "detrended_flux", "model", "residual"])
            for row in zip(r["t"], r["flux"], r["err_scaled"], r["airmass"], r["detrended"], r["model"], r["residuals"]):
                w.writerow([f"{row[0]:.7f}"] + [f"{v:.6f}" if math.isfinite(v) else "" for v in row[1:]])
        files.append(lc)
        txt = os.path.join(out, f"{base}_fit.txt")
        with core.AsciiWriter(txt) as fh:
            fh.write(tc.fit_text(r, meta))
            # 2.2.15 (item 11): equipment from the headers and Optics box, pixel scale, aperture, coverage.
            fh.write(tc.exofop_notes(r, meta, mono=self.app.pattern.get() == core.MONO))
        files.append(txt)
        # 2.2.17 (item 9): the AAVSO exoplanet report is no longer copied into the package (John's choice).
        png_print = None
        if self.fig is not None:
            png = os.path.join(out, f"{base}_plot.png")
            self._save_fig(png, stamp=True, dpi=150)
            files.append(png)
            buf = io.BytesIO()
            self._save_fig(buf, stamp=False, dpi=150, format="png")
            png_print = buf.getvalue()
        return files, png_print


def _time_label(jd_utc) -> str:
    """The fit CSV's time column / Tc label: BJD_TDB; 'JD_UTC' for True (times left in JD_UTC); 2.4.0 fit-in F4
    (m812): a report's own time system, by name, when SHOBS-P did not convert it."""
    if not jd_utc:
        return "BJD_TDB"
    return "JD_UTC" if jd_utc is True else str(jd_utc)


def write_fit_csv(path: str, r: dict, jd_utc=False, meta: dict | None = None) -> int:
    """2.2.18 (item 18): the transit fit as a CSV: time, relative flux, its error (as the fit weighted it), the model,
    the residual, and a flag column, one row per point in time order. Trimmed points (2.2.17 Trim) are rows too,
    flagged "trimmed", with no error, model or residual (they were left out of the fit); frames put back from a flag
    (Refit with flagged frames) carry that flag ("trimmed cloud" when also trimmed). Returns the number of data rows.
    2.2.20 (#45): two more columns after the old six (so older readers still work): airmass (blank when the data had
    none, and on trimmed rows) and segment ("before flip" / "after flip" on a night with a meridian flip, else blank);
    the flip time and what rel_flux is (raw, not detrended) in the header comments."""
    t = np.asarray(r["t"], dtype=float)
    flux = np.asarray(r["flux"], dtype=float)
    err = np.asarray(r.get("err_scaled", r.get("err")), dtype=float)
    # 2.3.4 (#73): the raw (unscaled) error too, in a new last column, so the raw chi-square can be rebuilt from the file
    raw = r.get("err")
    raw = np.asarray(raw, dtype=float) if raw is not None and len(raw) == len(t) else np.full(len(t), np.nan)
    model = np.asarray(r["model"], dtype=float)
    resid = np.asarray(r["residuals"], dtype=float)
    am = r.get("airmass")
    am = np.asarray(am, dtype=float) if am is not None and len(am) == len(t) else np.full(len(t), np.nan)
    fmask = r.get("flagged")
    fmask = np.asarray(fmask, dtype=bool) if fmask is not None and len(fmask) == len(t) else np.zeros(len(t), bool)
    label = str((r.get("with_flagged") or {}).get("label") or "flagged")
    nan = float("nan")
    rows = [(t[k], flux[k], err[k], model[k], resid[k], label if fmask[k] else "", am[k], raw[k]) for k in range(len(t))]
    trim = r.get("trim") or {}
    med = float(r.get("flux_median") or 1.0)
    tt = np.asarray(trim.get("t", []), dtype=float)
    if tt.size:
        # review: trimmed rows have no error either (the fit never weighted them)
        ft = np.asarray(trim.get("flux", []), dtype=float) / med
        rows += [(tt[k], ft[k], nan, nan, nan, "trimmed", nan, nan) for k in range(tt.size)]
    left = r.get("left_out") or {}
    lt = np.asarray(left.get("t", []), dtype=float)
    if lt.size:
        # 2.4.0 fit-in F3 (#117): points left out as single-point outliers are rows too, flagged "trimmed outlier"
        # (never fitted; "trimmed" first so Multi-night and older readers leave them out as they do trimmed rows)
        lf = np.asarray(left.get("flux", []), dtype=float) / med
        rows += [(lt[k], lf[k], nan, nan, nan, "trimmed outlier", nan, nan) for k in range(lt.size)]
    fc = trim.get("flagged_cut") or {}
    if r.get("with_flagged") and len(fc.get("t", [])):
        # review: frames both flagged (put back with Refit with flagged frames) and trimmed: "trimmed" first, then the flag
        ff = np.asarray(fc["flux"], dtype=float) / med
        rows += [(float(fc["t"][k]), ff[k], nan, nan, nan, f"trimmed {fc.get('label')}", nan, nan)
                 for k in range(len(fc["t"]))]
    rows.sort(key=lambda row: row[0])
    t_flip = fit_csv_flip_time(r, meta)

    def num(v, fmt):
        return fmt.format(v) if v is not None and math.isfinite(v) else ""

    def seg(tk):
        if t_flip is None:
            return ""
        return "after flip" if tk >= t_flip else "before flip"
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow([core.created_line()])
        for line in fit_csv_comments(r, meta, jd_utc):     # 2.2.19 (#29, #18): unquoted, so each starts with "#"
            fh.write(line + "\r\n")
        w.writerow([_time_label(jd_utc), "rel_flux", "rel_flux_err", "model", "residual", "flag",
                    "airmass", "segment", "rel_flux_err_raw"])
        for row in rows:
            w.writerow([num(row[0], "{:.7f}")] + [num(v, "{:.6f}") for v in row[1:5]] + [row[5], num(row[6], "{:.4f}"),
                                                                                          seg(row[0]),
                                                                                          num(row[7], "{:.6f}")])
    return len(rows)


def fit_csv_error_line(r: dict) -> str:
    """2.3.4 (#73): what rel_flux_err is: the raw error x S, where S = sqrt(max(reduced chi-square, 1)) x red-noise
    beta (the error bars the MCMC used); the raw reduced chi-square, its N and free parameters, and beta, so the raw
    chi-square can't be mistaken for the one rebuilt from rel_flux_err. '' when the fit lacks the numbers."""
    r = r or {}
    try:
        S = float(r["error_scale"])
        rchi = float(r["rchi2"])
        beta = float(r["beta"])
    except (KeyError, TypeError, ValueError):
        return ""
    if not all(math.isfinite(v) for v in (S, rchi, beta)):
        return ""
    n = r.get("n_points")
    k = len(r.get("free_params") or [])
    nk = f" (N {int(n)}, {k} free)" if n else ""
    return (f"# Errors: rel_flux_err = rel_flux_err_raw x S (S = sqrt(max(chi2_nu, 1)) x beta = {S:.3f}, the error "
            f"bars the MCMC used); raw reduced chi-square {rchi:.2f}{nk}; red-noise beta {beta:.2f}")


def fit_csv_flip_time(r: dict, meta: dict | None = None):
    """2.2.20 (#45): the meridian flip time of the fitted night (BJD_TDB, or the file's times), or None: the fit's own
    flip step when it has one, else the flip the page knew from the data (meta "t_flip")."""
    flip = (r or {}).get("flip") or {}
    v = flip.get("t_flip")
    if v is None:
        v = (meta or {}).get("t_flip")
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def fit_csv_comments(r: dict, meta: dict | None = None, jd_utc=False) -> list:
    """2.2.19 (#29, #18): comment lines under the Created line of the fit CSV: the planet, filter and fitted Tc (so a
    multi-night analysis can read the night back), and Tc against the ephemeris prediction (O - C). ASCII only."""
    s = (r or {}).get("summary") or {}
    pl = (r or {}).get("planet") or {}
    filt = str((meta or {}).get("filter") or "").strip()
    out = []
    if "tc" in s:
        out.append(core.ascii_safe(f"# Transit fit: planet {pl.get('name') or ''}; filter {filt or 'unknown'}; Tc "
                                   f"{s['tc'][0]:.6f} +/- {s['tc'][1]:.6f} {_time_label(jd_utc)}; "
                                   f"verdict {_state((r or {}).get('verdict'))}"))
    o = tc.oc_summary(r or {})
    if o is not None and not jd_utc:
        out.append("# " + tc.oc_text(o, ascii_only=True))
    # 2.2.20 (#45): what the columns are, so a multi-night analysis (or another program) fits this night the same way
    # as the others: rel_flux is raw (only divided by its median), never detrended; the baseline is in "model".
    am = (r or {}).get("airmass")
    has_am = am is not None and bool(np.isfinite(np.asarray(am, dtype=float)).any())
    det = tc.tc_detrend_words(r or {})
    out.append(f"# Columns: rel_flux is the raw relative flux (divided by its median, NOT detrended); model = transit "
               f"x baseline (detrend: {det}); residual = rel_flux - model; airmass per point"
               + ("" if has_am else " (none in these data: blank)") + "; segment = before / after the meridian flip")
    # 2.4.0 (#122): the rows here are the fit's points; every measured frame is in the light-curve CSV (Fable S5: not
    # for a fit of an opened report, whose fit CSV is saved alone; the trimmed / outlier words only when there are any)
    extra_rows = []
    cut_rows = len((((r or {}).get("trim") or {}).get("flagged_cut") or {}).get("t", [])) if (r or {}).get(
        "with_flagged") else 0   # Fable r2: write_fit_csv writes those rows only with flagged frames put back
    if len(((r or {}).get("trim") or {}).get("t", [])) or cut_rows:
        extra_rows.append("the trimmed ones (flag 'trimmed')")
    if len(((r or {}).get("left_out") or {}).get("t", [])):
        extra_rows.append("those left out as single-point outliers (flag 'trimmed outlier')")
    rows_line = "# Rows: the points this fit used" + (
        (", plus " + " and ".join(extra_rows) + ", which have no error, model or residual") if extra_rows else "") + "."
    if not (meta or {}).get("from_report"):
        rows_line += (" Every measured frame of the night, with an in_fit column, is in the light-curve CSV saved with "
                      "this file (..._lightcurve.csv, with the same number as this file when numbered).")
    out.append(rows_line)
    sl = fit_csv_error_line(r)
    if sl:
        out.append(sl)
    two = tc.comp_error_line(r or {}, ascii_only=True)
    if two:   # 2.4.0 fit-in F4 (#35): the statistical and the comps error terms
        out.append("# Result with both error terms: " + two)
    if (r or {}).get("planet") is not None and "summary" in (r or {}):
        out += ["# " + ln for ln in tc.fit_inputs_lines(r)]   # 2.4.0 (#93): the exact inputs, full precision
    t_flip = fit_csv_flip_time(r, meta)
    if t_flip is not None:
        out.append(f"# Meridian flip at {_time_label(jd_utc)} {t_flip:.6f}")
    return [core.ascii_safe(x) for x in out]


# The DTG stamp lines only: "# Created 151200Z OCT 26 by SHOBS-P" (CSV, reports) and "Created        151200Z OCT 26"
# (fit file); a user line that merely starts with "Created" still counts.
def _remove_tree(path: str, tries: int = 5) -> bool:
    """2.2.16 (review): remove a folder, retried briefly (Windows: a file in it may still be open); True when gone."""
    import time as _time

    for k in range(tries):
        shutil.rmtree(path, ignore_errors=True)
        if not os.path.exists(path):
            return True
        _time.sleep(0.2 * (k + 1))
    return not os.path.exists(path)


_CREATED_LINE = re.compile(r"^#?\s*Created\s+\d{6}Z [A-Z]{3} \d{2}( by SHOBS-P.*)?\s*$")   # 2.4.0 beta: + its stamp


def package_fingerprint(files, png_print=None) -> str:
    """2.2.16 (item 4): what a package says, ignoring its DTG ("Created ...") lines and the files' names (a new
    package's names carry its _N): the text files' other lines in order, and the plot without its stamp."""
    h = hashlib.sha256()
    for path in files:
        ext = os.path.splitext(path)[1].lower()
        h.update(ext.encode() + b"\0")
        if ext == ".png":
            if png_print is not None:
                h.update(hashlib.sha256(png_print).digest())
            continue
        with open(path, "rb") as fh:
            for line in fh.read().decode("utf-8", "replace").splitlines():
                if not _CREATED_LINE.match(line):
                    h.update(line.encode("utf-8") + b"\n")
    return h.hexdigest()


# 2.4.0 (30 Dec, Fable): what SHOBS-P writes into a report's NOTES about its FIT. A report opened, refitted and saved again
# kept the first fit's beside the new one's: two dips, two O − C, two error scales (Multi-night read the old one).
_OLD_FIT_NOTE = re.compile(
    r"SHOBS-P(?:: (?:near-)?grazing fit; | O - C | verdict |: detected; size caution|: timing usable, depth unreliable"
    r"|:? Robustness|: .* is limited by its prior range: |: detrend chosen by BIC|: Auto chose |: depth .*\(stat\)|: .* in the settings file saved beside "
    r"this report$)")


def notes_without_old_fit(notes: str, new_items: list) -> str:
    """An opened report's NOTES without the items its own SHOBS-P fit wrote and this fit writes afresh. What is about
    the data stays (camera, processing bin, trimmed or left-out frames, the user's words). The error scale goes only when
    this fit gives its own, and of a flip this fit does not restate the time stays: a later refit reads them back."""
    def has(words):
        return any(words in t for t in new_items)
    flip, err = has("meridian flip at BJD_TDB"), has("ERR is each point's measured error")
    keep = []
    for part in str(notes or "").split(" | "):
        t = part.strip()
        if _OLD_FIT_NOTE.match(t) or (err and t.startswith("SHOBS-P: ERR is each point's measured error")):
            continue
        m = re.match(r"SHOBS-P: meridian flip at BJD_TDB \d+\.\d+", t)
        if m:
            if not flip:
                keep.append(m.group(0))
            continue
        if t.startswith("SHOBS-P settings:"):
            part = re.sub(r"(settings: )detrend [^;]*(?:; )?|; detrend [^;]*", r"\1", part)   # the first fit's
        keep.append(part)
    return " | ".join(keep)


def png_columns(rows: list, room: float, width_px: float, size: float = 8, dpi: float = 130) -> tuple:
    """2.4.0 (30 Dec, Fable): (where each column of the saved picture's table starts (figure fraction), font size). A
    column's share of the width follows its longest text and is at most 0.35, but it is never less than that text needs:
    "4.30 ± 8.67 (stat) ± 0.06 (comps), poorly constrained" ran into the next column. When the texts do not all fit on a
    narrow plot, they are drawn smaller (a file, so it can be enlarged)."""
    from matplotlib.backends.backend_agg import RendererAgg
    from matplotlib.font_manager import FontProperties
    n = max((len(r) for r in rows), default=0)
    renderer = RendererAgg(10, 10, dpi)

    def px(text, k, bold, size):
        prop = FontProperties(size=size, weight="bold" if bold else "normal", family="monospace" if k else None)
        return renderer.get_text_width_height_descent(str(text), prop, ismath=False)[0] if text else 0.0
    chars = [max(len(str(r[k])) if k < len(r) else 0 for r in rows) for k in range(n)]
    while True:
        need = [(max(px(r[k], k, j == 0, size) if k < len(r) else 0.0 for j, r in enumerate(rows)) + 14) / width_px
                for k in range(n)]
        if sum(need) <= room or size <= 3:   # 3 points only on a plot far narrower than the window can be
            break
        size -= 0.5
    share = [min(0.35, (c + 2) / max(sum(chars) + 2 * n, 1) * 0.96) for c in chars]
    wide = [max(a, b) for a, b in zip(share, need)]
    if sum(wide) > room:   # give up the spare width
        spare = sum(w - m for w, m in zip(wide, need))
        cut = min(1.0, (sum(wide) - room) / spare) if spare > 0 else 0.0
        wide = [w - cut * (w - m) for w, m in zip(wide, need)]
    xs, acc = [], 0.02
    for w in wide:
        xs.append(acc)
        acc += w
    return xs, size


def wrap_to_width(text: str, width_px: float, size: float, weight: str = "normal", dpi: float = 130) -> list:
    """2.2.12: greedy word wrap by the rendered width (matplotlib's Agg text metrics) at this font size and
    weight. A single word wider than the line is left whole on its own line."""
    from matplotlib.backends.backend_agg import RendererAgg
    from matplotlib.font_manager import FontProperties

    words = str(text or "").split()
    if not words:
        return []
    renderer = RendererAgg(10, 10, dpi)
    prop = FontProperties(size=size, weight=weight)

    def width(t):
        return renderer.get_text_width_height_descent(t, prop, ismath=False)[0]

    out, line = [], words[0]
    for w in words[1:]:
        trial = line + " " + w
        if width(trial) <= width_px:
            line = trial
        else:
            out.append(line)
            line = w
    out.append(line)
    return out


def _state(verdict) -> str:
    """'detected', 'inconclusive', or 'none' (fits made before 2.2.1 have only 'detected')."""
    if not verdict:
        return "detected"
    return verdict.get("state") or ("detected" if verdict.get("detected", True) else "none")


def frame_points_label(r: dict) -> str:
    """step 6c-2 (John 20 Nov, Joanna's Qatar-1 b): the frames' legend says what was taken out of them: "each frame,
    detrended" only when a detrend term (airmass, time slope or curve) was fitted, "each frame, flip step taken out"
    when only the flip step was, else just "each frame"."""
    flags = tuple(r.get("detrend_flags") or ())
    detrended = any(bool(f) for f in flags) if flags else bool(r.get("detrend") and r.get("detrend") != "none")
    step = bool(r.get("flip"))
    if detrended and step:
        return "each frame, detrended, flip step taken out"
    if detrended:
        return "each frame, detrended"
    if step:
        return "each frame, flip step taken out"
    return "each frame"


def _norm(name) -> str:
    return "".join(ch for ch in str(name or "").lower() if ch.isalnum())


# 2.2.17 (item 4): the comp-choice cautions (photometry_core.comp_noise_warning, transit_core.leave_one_comp_out) and
# the link the notes add after them.
COMP_CAUTION_PREFIXES = ("Comps limit the noise", "Leaving out ", "The comp choice moves")


def without_flagged_words(previous, result) -> str:
    """2.4.0 fit-in F3 (m779): "Without them: depth 1.52 %, Tc 2461000.51234." for a fit that includes flagged
    frames, when `previous` is the fit of the same night without them (its points are this fit's less the flagged
    ones, and the same planet); "" when that fit is not at hand."""
    wf = (result or {}).get("with_flagged")
    if not wf or not previous or previous.get("with_flagged"):
        return ""
    try:
        if len(previous["t"]) != len(result["t"]) - int(wf["n"]):
            return ""
        if (previous.get("planet") or {}).get("name") != (result.get("planet") or {}).get("name"):
            return ""
        s = previous["summary"]
        return f"Without them: depth {s['depth'][0] * 100:.2f} %, Tc {s['tc'][0]:.5f}."
    except Exception:
        return ""
COMP_LINK = "→ Open Comp health…"
NO_PLANET_WHY = "Enter the planet on the Input page first (name, then Lookup), or open an exoplanet report."
NEB_NEEDS_SOLVE = "Solve the image first (Photometry page). The check lists the labeled stars near the target."
_FIT_SERIAL = __import__("itertools").count(1)   # 2.2.17 review: one number per fit (id() can be reused)


def fit_serial(result) -> int:
    """2.2.17 review: the fit's serial for App._results_key, stamped by _finish_fit (a result set any other way, as
    in tests, falls back to its id)."""
    return result.get("_serial") or id(result)


def _float_or_none(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _shift_report_times(rep, t_old):
    """2.2.17 review round 2: after a report's points moved to BJD_TDB (rep["t"] from t_old), move its own JD-valued
    results (Tc, and any other value that is a full JD) and the ephemeris read from it (t0) by the same offset there."""
    t_old = np.asarray(t_old, dtype=float)
    t_new = np.asarray(rep["t"], dtype=float)
    ok = np.isfinite(t_old) & np.isfinite(t_new)
    if not ok.any():
        return
    order = np.argsort(t_old[ok])
    xs, offs = t_old[ok][order], (t_new[ok] - t_old[ok])[order]

    def moved(v):
        return float(v) + float(np.interp(float(v), xs, offs))
    res = rep.get("results") or {}
    for name, val in list(res.items()):
        if val and isinstance(val[0], (int, float)) and math.isfinite(val[0]) and val[0] > 2.4e6:
            res[name] = (moved(val[0]),) + tuple(val[1:])
    pl = rep.get("planet") or {}
    if isinstance(pl.get("t0"), (int, float)) and pl["t0"] > 2.4e6:
        pl["t0"] = moved(pl["t0"])


def report_software(header) -> str:
    """2.2.17 (item 7): the program that wrote an AAVSO exoplanet report, from #SOFTWARE: "EXOTIC v4.3.2" ->
    "EXOTIC 4.3.2", "SHOBS-P 2.2.16" -> "SHOBS-P 2.2.16"; '' when the header does not say."""
    raw = " ".join(str((header or {}).get("SOFTWARE", "") or "").split())
    if not raw:
        return ""
    words, name, version = raw.split(" "), [], ""
    for w in words:
        # Review: EXOTIC writes "v4.3.2.dev160+gd77c750dc.d20260911": the leading numbers are the version.
        m = re.match(r"[vV]?(\d+(?:\.\d+){0,2})", w)
        if m and name:
            version = m.group(1)
            break
        name.append(w)
    label = " ".join(name)[:40].strip()
    return (label + (f" {version}" if version else "")).strip()


def report_kind(header) -> str:
    """2.2.17 (item 7): "a SHOBS-P 2.2.16 report", "an EXOTIC 4.3.2 report", or "an AAVSO exoplanet report"."""
    sw = report_software(header)
    if not sw:
        return "an AAVSO exoplanet report"
    return ("an " if sw[0].lower() in "aeiou" else "a ") + sw + " report"


def _file_planet(name) -> str:
    """2.2.17 (item 9): the planet in file and folder names, one spelling everywhere: "KELT-16 b" -> "KELT-16b"."""
    return "".join(str(name or "planet").split()) or "planet"


def parse_clock(text):
    """2.2.11 (John): a clock time typed as 23:00, 2300, 23.00, 23h00, 23 or 130 (01:30) -> (hours, minutes), or
    (None, None) for an empty box. Anything else raises ValueError with a plain message."""
    raw = (text or "").strip()
    if not raw:
        return None, None
    t = raw.lower().replace("h", ":").replace(".", ":").replace(" ", "")

    def bad():   # 2.4.0 fit-in F3 (x280/x292/x297): the one message, raised from one place
        return ValueError(f"'{raw}' is not a time; use HHMM or HH:MM (for example 2300 or 23:00)")

    if ":" in t:
        hh, _, mm = t.partition(":")
        if not hh.isdigit() or (mm and (not mm.isdigit() or len(mm) != 2)):
            raise bad()
        h, m = int(hh), int(mm or 0)
    elif t.isdigit() and len(t) <= 2:
        h, m = int(t), 0
    elif t.isdigit() and len(t) in (3, 4):
        h, m = int(t[:-2]), int(t[-2:])
    else:
        raise bad()
    if h == 24 and m == 0:
        h = 0
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise bad()
    return h, m


# 2.3.2 (item 6): the Transit plot's bins, display only (Joanna's WASP-35 b, MicroObservatory ~4.4 min cadence: the
# legend said "10-minute bins" for 13-minute ones, and a 2-frame bin at +2.5 h blew up).
PLOT_BIN_CHOICES = ("Auto", "5 min", "10 min", "15 min", "30 min")
PLOT_BIN_MIN_FRAMES = 3


def plot_bin_width_h(choice: str, cadence_h: float) -> float:
    """Bin width in hours: Auto = max(10 min, 3 × cadence) (the rule before 2.3.2), else the minutes chosen."""
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*min", str(choice or ""))
    if m:
        return float(m.group(1)) / 60.0
    try:
        cad = float(cadence_h)
    except (TypeError, ValueError):
        cad = 0.0
    return max(10.0 / 60, 3 * cad if math.isfinite(cad) else 0.0)


def plot_bin_label(width_h: float) -> str:
    """The legend's words for the real bin width: "13-minute bins"."""
    return f"{max(1, int(round(width_h * 60)))}-minute bins"


def plot_bins_that_work(x, width_h: float, choice: str, cadence_h: float, y=None) -> tuple[float, str]:
    """2.4.0 step 6c (item f, John 20 Nov, MOBS WASP-50 b): (the bin width to draw in hours, a short note or ""). A
    width chosen in the Plot bins box whose bins mostly hold fewer than PLOT_BIN_MIN_FRAMES frames (5-min bins on
    frames 3 min apart: one bin drawn, the rest dropped silently, and it looked broken) gives way to the next
    width in the box that works, then to Auto's; the note says so for the legend. Auto is drawn as it is. y: the
    values plotted (only frames with a finite value count, as _bin counts them)."""
    x = np.asarray(x, dtype=float)
    ok = np.isfinite(x) if y is None else np.isfinite(x) & np.isfinite(np.asarray(y, dtype=float))
    x = x[ok]
    if not re.match(r"\s*\d", str(choice or "")) or x.size < 4 or not width_h > 0:
        return width_h, ""

    def works(w):
        edges = np.arange(x.min(), x.max() + w, w)
        counts = np.histogram(x, bins=edges)[0] if edges.size > 1 else np.array([x.size])
        held = counts[counts > 0]
        return held.size > 0 and int((held >= PLOT_BIN_MIN_FRAMES).sum()) * 2 >= held.size
    if works(width_h):
        return width_h, ""
    tries = sorted({plot_bin_width_h(c, cadence_h) for c in PLOT_BIN_CHOICES[1:]} | {plot_bin_width_h("Auto",
                                                                                                    cadence_h)})
    use = next((w for w in tries if w > width_h + 1e-9 and works(w)), None)
    if use is None:
        use = max(tries)
    if use <= width_h + 1e-9:
        return width_h, ""   # Fable S5: nothing wider in the box; drawn as chosen
    every = f" (one every {cadence_h * 60:.0f} min)" if math.isfinite(cadence_h) and cadence_h > 0 else ""
    return use, (f"{max(1, int(round(width_h * 60)))}-min bins hold under {PLOT_BIN_MIN_FRAMES} frames on this "
                 f"night{every}: showing {max(1, int(round(use * 60)))}-min bins")


def _bin(x, y, width, min_n: int = PLOT_BIN_MIN_FRAMES):
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if len(x) < 4 or width <= 0:
        return []
    edges = np.arange(x.min(), x.max() + width, width)
    out = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (x >= lo) & (x < hi) & np.isfinite(y)
        if m.sum() >= min_n:
            out.append((float(x[m].mean()), float(y[m].mean()), float(y[m].std() / math.sqrt(m.sum()))))
    return out


def frame_number(path: str, fallback: int) -> int:
    """2.2.19 (#40): a light's frame number from the digits at the end of its file name (..._0042.fit -> 42), else
    fallback (its place in the night)."""
    m = re.search(r"(\d+)\D*$", os.path.splitext(os.path.basename(str(path or "")))[0])
    return int(m.group(1)) if m and len(m.group(1)) <= 6 else fallback


def frame_numbers(paths) -> list:
    """2.2.19 (#40, review): frame numbers for a night's frames in time order: the file names' trailing digits when
    every frame has them and they are unique and increasing with time (…_0001.fit, …_0002.fit), else 1, 2, 3 … by
    place (time-stamp names such as Qatar-9261020090627.FITS give repeated or unordered numbers)."""
    nums = []
    for k, path in enumerate(paths):
        n = frame_number(path, -1)
        if n < 0:
            break
        nums.append(n)
    if len(nums) == len(paths) and all(b > a for a, b in zip(nums, nums[1:])):
        return nums
    return list(range(1, len(paths) + 1))


def frame_ranges(nums) -> str:
    """2.2.19 (#40): [1, 2, 3, 7, 97, 98, 99] -> '1-3, 7, 97-99'."""
    v = sorted({int(n) for n in nums})
    out, k = [], 0
    while k < len(v):
        j = k
        while j + 1 < len(v) and v[j + 1] == v[j] + 1:
            j += 1
        out.append(f"{v[k]}-{v[j]}" if j > k else f"{v[k]}")
        k = j + 1
    return ", ".join(out)


def sky_meas_words(pn: dict | None) -> str:
    """2.4.0 (#104): how the night's sky measured the gain, for the settings file (ASCII): "from 24 frame pairs; read
    + dark noise 1.16 units from the darks; method: background model and source mask, idea by Mike Fitzgerald"."""
    m = (pn or {}).get("sky_meas") or {}
    import sky_gain as sg
    parts = []
    if m.get("pairs"):
        if m.get("floor_source") == "ptc" and m.get("k_err"):   # Fable review N5: the line's own gain error
            parts.append(f"from {m['pairs']} frame pairs, +/- {m['k_err']:.2g}")
        else:
            # re-review nit: an infinite upper end is stored as None ("... or more (no upper bound)")
            rng = sg.range_words(m.get("k_lo"), m["k_hi"] if m.get("k_hi") is not None else float("inf")) \
                if m.get("k_lo") else ""
            parts.append(f"from {m['pairs']} frame pairs" + (f", {rng}" if rng else ""))
    if m.get("floor") is not None:   # re-review nit: on stacks, the stack's figure, said as such
        parts.append(sg.floor_text(math.sqrt(m["floor"]), m.get("floor_source", ""), int(m.get("stack_n") or 0)))
    if m.get("basis"):   # a stacked run: on the frames that went into the stacks, or on the stacks
        parts.append(sg.basis_words({"basis": m["basis"]}))
    if m.get("dropped"):   # Mike Fitzgerald's whiteness guard
        parts.append(sg.structure_words(int(m["dropped"]), int(m["dropped"]) > int(m.get("pairs") or 0)))
    if m.get("ptc_g"):
        parts.append(f"photon-transfer check {m['ptc_g']:.3g} +/- {m.get('ptc_g_err') or 0:.2g}")
    parts.append("method: " + sg.METHOD_WORDS)
    return "; ".join(parts)


def sky_check_line(pn: dict | None) -> str:
    """2.4.0 (#104): with EGAIN, the night's sky measurement as a settings-file line ("" when there is none)."""
    pn = pn or {}
    m = pn.get("sky_meas") or {}
    if pn.get("source") != "EGAIN" or not m.get("k"):
        return ""
    # step 3 regression (18 Nov): lead with e-/ADU, the unit of the EGAIN line just above, so the two are compared
    # like for like ("3 e- per image unit" beside "0.243 e-/ADU" read as a disagreement); the image-unit figure
    # (electrons per measured pixel at SHOBS-P's processing bin) follows in the bracket.
    # Fable review: the app's noise model keeps EGAIN's electrons per image unit as "k" (photon_noise_setup's
    # "k_median"); either is read. ratio = the sky's / EGAIN's electrons per image unit, the 1.5x caution's ratio.
    try:
        egain = float(pn.get("e_per_adu"))
        at = float(pn.get("k") if pn.get("k") is not None else pn.get("k_median"))
        ratio = float(m["k"]) / at if egain > 0 and at > 0 else float("nan")
    except (TypeError, ValueError):
        egain, ratio = float("nan"), float("nan")
    if math.isfinite(ratio):
        tail = f"({m['k']:.3g} e- per image unit; {sky_meas_words(pn)})"
        stored = pn.get("e_per_stored_adu")
        if pn.get("camera_bin_mode") == "averaged" and stored:
            # the camera averaged its binned pixels: a stored ADU holds cam_bin^2 x EGAIN electrons, as the Gain row says
            cb = pn.get("camera_bin") or 1
            return (f"Gain check from the night's sky: {ratio * float(stored):.3g} e- per stored ADU (camera bin "
                    f"{cb}x{cb} averaged), {ratio:.2f} x what the header EGAIN gives {tail}")
        return f"Gain check from the night's sky: {ratio * egain:.3g} e-/ADU, {ratio:.2f} x the header EGAIN {tail}"
    return f"Gain check from the night's sky: {m['k']:.3g} e- per image unit ({sky_meas_words(pn)})"


def gain_note(pn: dict | None) -> str:
    """2.2.19 (#39): the gain the photon-noise error bars used and where it came from (photometry_core.
    photon_noise_setup: header EGAIN, else the sky's own noise, else 1 e-/ADU assumed). ASCII."""
    pn = pn or {}
    src = pn.get("source")
    if src == "EGAIN" and pn.get("e_per_adu"):
        cb, how = pn.get("camera_bin") or 1, pn.get("camera_bin_mode") or ""
        step = int(pn.get("adu_step") or 1)
        if step > 1 and pn.get("e_per_adu_header"):   # 2.4.0 (#142): 12/14-bit camera scaled to 16 bits
            base = (f"Gain {pn['e_per_adu']:.3g} e-/ADU (header EGAIN) = EGAIN {float(pn['e_per_adu_header']):.3g} "
                    f"per the camera's own ADU / {step}, the step of its values")
            if cb > 1 and how == "averaged" and pn.get("e_per_stored_adu"):
                return (base + f"; camera bin {cb}x{cb} averaged, so {pn['e_per_stored_adu']:.3g} e- per stored "
                        "ADU used (from the sky's noise)")
            return base + (f"; camera bin {cb}x{cb} {how or 'summed or averaged not known'}" if cb > 1 else "")
        if cb > 1 and how == "averaged" and pn.get("e_per_stored_adu"):   # 2.3.0 (#53)
            return (f"Gain {pn['e_per_adu']:.3g} e-/ADU (header EGAIN); camera bin {cb}x{cb} averaged, so "
                    f"{pn['e_per_stored_adu']:.3g} e- per stored ADU used (from the sky's noise)")
        if cb > 1 and how == "summed":
            return f"Gain {pn['e_per_adu']:.3g} e-/ADU (header EGAIN); camera bin {cb}x{cb} summed, EGAIN used as is"
        if cb > 1:
            return (f"Gain {pn['e_per_adu']:.3g} e-/ADU (header EGAIN) used as is; camera bin {cb}x{cb}, summed or "
                    "averaged not known (no sky estimate)")
        return f"Gain {pn['e_per_adu']:.3g} e-/ADU (header EGAIN)"
    if src == "FLUX" and pn.get("e_per_adu"):   # Fable review D12: no EGAIN, no sky measurement tonight
        return (f"Gain {float(pn['e_per_adu']):.3g} e-/ADU from the SHOBS-FLUX camera profile (bench measurement; no "
                "EGAIN in the headers, and this night's sky could not measure it)")
    if src == "sky" and pn.get("k") and pn.get("sky_method") == "measured":
        # 2.4.0 (#104): measured from the night's sky (the NOTES keep the words before the first bracket)
        ig = pn.get("egain_ignored")   # 2.4.0 fit-in F4 (m473): EGAIN over 2x off the sky's measurement, not used
        return (f"Gain measured from the night's sky, {pn['k']:.3g} e- per image unit ({sky_meas_words(pn)})"
                + (f"; the header EGAIN {float(ig):.3g} e-/ADU is over 2x off it and was not used" if ig else ""))
    if src == "sky" and pn.get("k") and pn.get("sky_method") == "remembered":
        # 2.4.0 fit-in F4 (#79 item 8g): no EGAIN and no measurement this night: this camera's remembered sky gain
        rm = pn.get("remembered") or {}
        when = (f"the median of {rm['nights']} nights, the last {rm.get('last')}" if int(rm.get("nights") or 0) > 1
                and rm.get("last") else f"measured on {rm.get('last')}" if rm.get("last") else "an earlier night")
        g = f"{float(rm['e_per_adu']):.3g} e-/ADU, " if rm.get("e_per_adu") else ""
        return (f"Gain as the sky measured it with this camera before, {g}{pn['k']:.3g} e- per image unit ({when}; "
                "no EGAIN in the headers, and this night's sky could not measure it)")
    if src == "sky" and pn.get("k"):
        # 2.4.0 (#104): "a lower limit" before the bracket, so a report's NOTES say which one was used
        return (f"Gain from the sky's own noise, a lower limit of {pn['k']:.3g} e- per image unit (no EGAIN in the "
                "headers; error bars are on the safe side)")
    if src == "assumed":
        return ("Gain 1 e-/ADU assumed (no EGAIN in the headers, no usable sky estimate): photon-noise error bars "
                "scale as 1/sqrt(true gain); add EGAIN to the headers if the camera's gain is known")
    if src == "old":
        return "Gain: pre-2.2.17 error model (not in electrons)"
    return "Gain not recorded for this night (photometry from before 2.2.17)"


class CornerWindow:
    """2.2.19 (#31): the corner plot of the transit fit's MCMC samples (transit_posterior.corner_figure), with a Save
    PNG button. Parameters held fixed are left out; ⚠ marks one that piles up against its allowed range. Review: by
    default only the shape parameters (Tc, Rp/R*, a/R*, b, flip step), drawn at their own size in a scrolling body, so
    the panels stay readable on a small or scaled screen; "Show all parameters" adds the baseline and limb darkening."""

    def __init__(self, app, page: TransitPage):
        self.app = app
        self.page = page
        self.result = page.result
        r = self.result
        win = Toplevel(app)
        self.win = win
        name = (r.get("planet") or {}).get("name") or "transit"
        win.title(f"SHOBS-P — corner plot ({name})")
        top = ttk.Frame(win, style="Card.TFrame", padding=10)
        top.pack(fill=BOTH, expand=True)
        buttons = ttk.Frame(top, style="Card.TFrame")
        buttons.pack(fill=X, side="bottom", pady=(6, 0))
        ttk.Button(buttons, text="Save PNG…", command=self.save).pack(side=LEFT)
        self.show_all = BooleanVar(value=False)
        ttk.Checkbutton(buttons, text="Show all parameters (baseline, limb darkening)", variable=self.show_all,
                        command=self.redraw).pack(side=LEFT, padx=(12, 0))
        ttk.Button(buttons, text="Close", command=win.destroy).pack(side=RIGHT)
        intro = ttk.Label(top, text=("Each fitted parameter's MCMC samples: histograms on the diagonal (median and "
                                     "16/84 % lines; the title gives the value and its error), pairs below it (1σ and "
                                     "2σ contours). A round hump is a measurement; a histogram that piles up against "
                                     "an edge (⚠) is set by the allowed range, not by the data. Tc is in minutes from "
                                     "its median."), style="Hint.TLabel", wraplength=700, justify=LEFT)
        intro.pack(anchor=W, fill=X)
        labels = [intro]
        for bf in r.get("bound_flags") or []:
            warn = bf.get("level", "warn") == "warn"
            lab = ttk.Label(top, text=("⚠ " if warn else "• ") + bf["text"], style="Card.TLabel",
                            foreground="#b35c00" if warn else "#33424d", wraplength=700, justify=LEFT)
            lab.pack(anchor=W, fill=X, pady=(2, 0))
            labels.append(lab)
        top.bind("<Configure>", lambda e: [lb.configure(wraplength=max(e.width - 30, 300)) for lb in labels], add="+")
        self.fig = None
        if Figure is None:
            fit_to_content(win)
            return
        scroll_cls = getattr(sys.modules.get(type(app).__module__), "ScrollBody", None)
        if scroll_cls is not None:
            self.body = scroll_cls(top, horizontal=True)
            self.body.outer.pack(fill=BOTH, expand=True, pady=(6, 0))
            host = self.body.inner
        else:
            self.body, host = None, top
        self.fig = Figure(dpi=100, facecolor="#ffffff")
        self.canvas = FigureCanvasTkAgg(self.fig, master=host)
        self.canvas.get_tk_widget().pack(anchor=W)
        self._drawn_px = None
        # 2.2.21 (nit 2): when Tk gives the canvas another size than asked (screen scaling, a small screen), the plot
        # is laid out again at the size it really has, so nothing is clipped.
        self.canvas.get_tk_widget().bind("<Configure>", lambda _e: win.after_idle(self._relayout), add="+")
        self.redraw()
        fit_to_content(win)

    def _relayout(self):
        if self.fig is None:
            return
        try:
            w_in, h_in = self.fig.get_size_inches()
            px = (int(round(w_in * self.fig.dpi)), int(round(h_in * self.fig.dpi)))
        except Exception:
            return
        if self._drawn_px is None or abs(px[0] - self._drawn_px[0]) <= 2 and abs(px[1] - self._drawn_px[1]) <= 2:
            return
        n = len(tpost.corner_params(self.result, self._shape_only()))
        tpost.corner_figure(self.result, self.fig, font=9.0 if n <= 6 else 8.0, shape_only=self._shape_only(),
                            keep_size=True)
        self._drawn_px = px
        self.canvas.draw_idle()

    def _shape_only(self) -> bool:
        return not self.show_all.get()

    def redraw(self):
        """Draw the chosen parameters at the figure's own size (in pixels); the body scrolls when it is larger."""
        if self.fig is None:
            return
        n = len(tpost.corner_params(self.result, self._shape_only()))
        tpost.corner_figure(self.result, self.fig, font=9.0 if n <= 6 else 8.0, shape_only=self._shape_only())
        w_in, h_in = self.fig.get_size_inches()
        try:
            self.canvas.get_tk_widget().configure(width=int(w_in * self.fig.dpi), height=int(h_in * self.fig.dpi))
        except Exception:
            pass
        self._drawn_px = (int(round(w_in * self.fig.dpi)), int(round(h_in * self.fig.dpi)))
        self.canvas.draw_idle()
        if self.body is not None:
            self.body.fit()

    def save(self):
        page = self.page
        shape_only = self._shape_only()
        # 2.3.2 (item 10): named with the fit's set number; the same plot saved twice is not written again
        path, how = page.corner_save_target(shape_only, claim=True)
        if how == "same":
            self.app.log(f"Corner plot PNG already saved for this fit: {path}")
            self.app.saved_notice(path)
            return
        if not path:
            stem = os.path.splitext(page.family_names()[1])[0]
            path = self.app.output_path(stem + "_corner.png", title="Save corner plot PNG", defaultextension=".png",
                                        filetypes=[("PNG", "*.png")], parent=self.win)
        if not path:
            return
        try:
            tpost.save_corner(self.result, path, shape_only=shape_only)
        except Exception as exc:
            messagebox.showerror("SHOBS-P", f"Could not save the corner plot: {exc}\n\n{SAVE_ELSEWHERE}",
                                 parent=self.win)
            return
        page._corner_written(path, shape_only)
        self.app.log(f"Corner plot PNG: {path}" + (" (replaces this fit's corner plot saved with the plot PNG, now "
                                                    "in the view shown)" if how == "replace" else ""))
        self.app.saved_notice(path)


# 2.4.0 (#105): the NEB check with a report of another star open (one star's depth, position and field, never two)
NEB_OTHER_STAR = ("The NEB check works on one star: its transit depth, its position and the neighbors on the solved "
                  "image. The report shown is of {report}, but the Input page and the solved image are of {mine}.\n\n"
                  "To check {mine}, press Close report first. To check {report}, set it up on the Input page (type "
                  "its name and press Enter) and solve one of its frames.")


class RobustnessWindow:
    """2.4.0 (#171, John 31 Dec): the robustness check's results in their own window, laid out as the NEB check's: the
    outcome on top, then the night as fitted and every refit, one row each. (Before, the page had only the range, the
    spread and the choice that moved it most, at the end of the notes.)"""

    COLS = (("label", "What was changed", 260), ("depth", "Depth (%)", 90), ("ddepth", "Depth change (%)", 110),
            ("dtc", "Tc shift (min)", 110), ("rms", "rms (ppt)", 90), ("n", "Points", 70),
            ("detrend", "Detrend", 130), ("step", "Flip step", 80), ("note", "Note", 160))

    def __init__(self, app, page, result):
        rob = result["robust"]
        self.app, self.rob, self.result = app, rob, result
        self.rows = tc.robustness_rows(rob)
        self.flip = tc.robustness_has_flip(rob, result)
        win = Toplevel(app)
        self.win = win
        win.title("SHOBS-P — robustness check")
        win.after_idle(lambda: fit_to_content(win))
        top = ttk.Frame(win, style="Card.TFrame", padding=10)
        top.pack(fill=BOTH, expand=True)
        wrap = max(400, min(1300, int(0.9 * win.winfo_screenwidth()) - 40))
        nav = ttk.Frame(top, style="Card.TFrame")
        nav.pack(fill=X, side="bottom", pady=(8, 0))
        ttk.Button(nav, text="Close", command=win.destroy).pack(side=RIGHT)
        ttk.Label(top, text="Robustness check", font=(core.UI_FONT, 15, "bold"), style="Card.TLabel").pack(anchor=W)
        name = ((result.get("planet") or {}).get("name") or "").strip()
        s = result.get("summary") or {}
        fit = (f"The fit on the page{' of ' + name if name else ''}: depth {s['depth'][0] * 100:.2f} ± "
               f"{s['depth'][1] * 100:.2f} %, Tc {s['tc'][0]:.5f} ± {s['tc'][1] * 1440:.2f} min. "
               if "depth" in s and "tc" in s else "")
        ttk.Label(top, text=(
            fit + "Each row fits the night again (least squares) with one reasonable choice made differently, and shows "
            "how far the depth and Tc move from the night as fitted. Small moves mean the result does not hang on "
            "one choice."), style="Hint.TLabel", wraplength=wrap, justify=LEFT).pack(anchor=W, pady=(2, 6))
        self.verdict = StringVar(value=self.verdict_text(rob))
        warned = any(lv == "warn" for lv, _t in rob.get("flags") or [])
        self.verdict_label = ttk.Label(top, textvariable=self.verdict, wraplength=wrap, justify=LEFT,
                                       style="Warn.TLabel" if warned else "Card.TLabel")
        self.verdict_label.pack(anchor=W, pady=(0, 4))
        # the same table as the NEB check's: columns as wide as their words, a sideways bar only when needed
        self.cols = [c for c in self.COLS if c[0] != "step" or self.flip]
        box = ttk.Frame(top, style="Card.TFrame")
        self.tree = ttk.Treeview(box, columns=[c[0] for c in self.cols], show="headings",
                                 height=min(max(len(self.rows), 4), 20))
        for col, label, width in self.cols:
            _col(self.tree, col, label, width, stretch=(col == "note"))
        self.tree.tag_configure("ref", font=(core.UI_FONT, 10, "bold"))
        self.tree.tag_configure("most", foreground="#b35c00" if warned else "#33424d")
        self.tree.tag_configure("limit", foreground="#b00020")
        for row in self.rows:
            self.tree.insert("", END, values=[self.cell(row, c[0]) for c in self.cols],
                             tags=("ref",) if row["ref"] else ("limit",) if row["limit"] else
                             ("most",) if row["most"] else ())
        self.xscroll = ttk.Scrollbar(box, orient="horizontal", command=self.tree.xview)
        yscroll = ttk.Scrollbar(box, orient="vertical", command=self.tree.yview)
        self.tree.configure(xscrollcommand=self._xview, yscrollcommand=yscroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        self.xscroll.grid(row=1, column=0, sticky="ew")
        self.xscroll.grid_remove()
        box.rowconfigure(0, weight=1)
        box.columnconfigure(0, weight=1)
        box.pack(fill=BOTH, expand=True, pady=(2, 0))
        self._fit_columns()
        foot = self.foot_text(rob)
        if foot:
            ttk.Label(top, text=foot, style="Hint.TLabel", wraplength=wrap, justify=LEFT).pack(anchor=W, pady=(6, 0))

    @staticmethod
    def verdict_text(rob) -> str:
        """The outcome in words, then the spreads beside the formal errors. Under the cautions only the spreads they do
        not give themselves (John, 31 Dec: the last line said both again)."""
        sp, fe = rob["spread"], rob["formal"]

        def numbers(keys):
            return "; ".join(f"{'Depth' if k == 'depth' else 'Tc'} {tc.robust_pm(k, sp[k])} across the choices (formal "
                             f"error {tc.robust_pm(k, fe[k])})" for k in keys) + "."
        nums = numbers(("depth", "tc"))
        if rob.get("inconclusive"):
            why = ("no transit was measured, so this says nothing about the depth or Tc" if rob.get("no_transit") else
                   "the fit runs to a limit, so the numbers are limits, not measurements")
            return f"Inconclusive: {why}. {nums}"
        warns = [t for lv, t in rob.get("flags") or [] if lv == "warn"]
        if warns:
            left = [k for k, what in (("depth", "depth"), ("tc", "Tc"))
                    if not any(f"the {what} moves more across" in t for t in warns)]
            return "\n".join("⚠ " + t for t in warns) + ("\n" + numbers(left) if left else "")
        return "Within the formal errors: the result does not depend on any one of these choices. " + nums

    @staticmethod
    def foot_text(rob) -> str:
        """What was not tried and why, and what Auto did in the refits."""
        out = []
        if rob.get("detrend_auto"):
            out.append("The fit's detrend was Auto's choice, so a refit whose own data speak strongly against it (ΔBIC over 6) uses its own best one.")
        if rob.get("left_out"):
            out.append("Not tried (not reasonable choices here): " + "; ".join(rob["left_out"]) + ".")
        if rob.get("skipped"):
            out.append("No fit: " + "; ".join(rob["skipped"]) + ".")
        if rob.get("measure_note"):
            tried = any(r_["group"] in ("aperture", "sky") for r_ in rob["rows"])
            out.append((f"Aperture and sky ring: {rob['measure_note']}." if tried else
                        f"Aperture and sky ring not tried: {rob['measure_note']}."))
        out.append("Every row is in the Log, and in the settings file saved beside the report.")
        return " ".join(out)

    @staticmethod
    def cell(row: dict, col: str) -> str:
        if col == "label":
            return row["label"][:1].upper() + row["label"][1:]
        if col == "depth":
            return f"{row['depth']:.3f}"
        if col == "ddepth":
            return "" if row["ref"] else f"{round(row['ddepth'], 3) + 0.0:+.3f}"   # + 0.0: never "-0.000"
        if col == "dtc":
            return "" if row["ref"] else f"{round(row['dtc_min'], 1) + 0.0:+.1f}"
        if col == "rms":
            return f"{row['rms']:.2f}"
        if col == "n":
            return str(row["n"])
        if col == "note":
            return "; ".join(t for t in (f"on a fit limit: {row['limit']}" if row["limit"] else "",
                                         f"moves the {row['most']} most" if row["most"] else "") if t)
        return str(row[col])

    def _xview(self, first, last):
        try:
            self.xscroll.set(first, last)
            if float(first) > 0.0 or float(last) < 1.0:
                self.xscroll.grid()
            else:
                self.xscroll.grid_remove()
        except Exception:
            pass

    def _fit_columns(self):
        """Every column at least as wide as its longest text, in the font the rows are drawn in (bold: the first row)."""
        try:
            from tkinter import font as tkfont
            body = tkfont.Font(self.tree, font=(core.UI_FONT, 10, "bold"))
            for col, label, width in self.cols:
                texts = [str(self.tree.set(i, col)) for i in self.tree.get_children()]
                w = max([col_width(self.tree, label, 0)] + [body.measure(t) + 24 for t in texts])
                self.tree.column(col, width=w, minwidth=w)
        except Exception:
            pass


class NebWindow:
    """Nearby eclipsing binaries: could a neighbor star, blended in TESS's big pixels, make this signal?"""

    def __init__(self, app, page: TransitPage):
        self.app = app
        self.page = page
        planet = page.current_planet() or {}
        depth = tc.published_depth(planet)[0]
        if not depth and page.result:
            # 2.4.0 (30 Dec): with no published depth, the signal to explain is the dip as observed in a grazing fit
            depth = (tc.grazing_dip(page.result) or page.result["summary"]["depth"])[0]
        if not depth:
            messagebox.showinfo("SHOBS-P", "The NEB check needs the transit depth: enter the planet on the Input page "
                                           "(Lookup), or fit the transit first.")
            return
        if NebWindow.report_of_another_star(page):
            # 2.4.0 (#105): the depth, the position and the neighbors (the solved image) must be of one star: a report
            # of another star than the Input page's has none of its own here (it gave the report's depth against the
            # Input page's RA/Dec and field).
            rp = (page.report.get("planet") or {})
            name = rp.get("name") or rp.get("host") or "another planet"
            mine = app.planet_name.get().strip() or app.star_id.get().strip() or "the Input page's target"
            messagebox.showinfo("SHOBS-P", NEB_OTHER_STAR.format(report=name, mine=mine))
            return
        try:
            if page.report is not None:
                radec = page._report_radec()   # the report's star = the Input page's (checked above)
                if radec is None:
                    raise ValueError("the Input page has none for it yet (press Lookup, or type them)")
                self.ra, self.dec = radec
            else:
                self.ra, self.dec = app.target_radec_deg(planet)
        except Exception as exc:
            # 2.4.0 fit-in F4 (m856): an error box that leads with what to do (was an info box with the raw reason)
            messagebox.showerror("SHOBS-P", "The NEB check needs the target's RA and Dec. On the Input page press "
                                            "Look up (or type RA and Dec), then open the NEB check again.\n\n"
                                            f"({exc})")
            return
        if not app.chart_placed:   # Fable review S-2: the button is greyed with this reason; a backstop only
            app.status.set(NEB_NEEDS_SOLVE)
            return
        self.depth = depth
        self.planet = planet
        win = Toplevel(app)
        self.win = win
        win.title("SHOBS-P — nearby eclipsing binary check")
        win.after_idle(lambda: fit_to_content(win))
        top = ttk.Frame(win, style="Card.TFrame", padding=10)
        top.pack(fill=BOTH, expand=True)
        # 2.4.0 (30 Dec, Fable): never wider than the window can be (90 % of the screen), or the text is cut off
        wrap = max(400, min(1300, int(0.9 * win.winfo_screenwidth()) - 40))
        ttk.Label(top, text="Nearby eclipsing binary (NEB) check", font=(core.UI_FONT, 15, "bold"),
                  style="Card.TLabel").pack(anchor=W)
        ttk.Label(top, text=(
            f"TESS pixels are 21″ wide, so a faint eclipsing binary near the target can fake a transit. For each labeled "
            f"star within the radius, 'needed' is the eclipse depth it would need to make the whole "
            f"{depth * 100:.2f}% signal. Over 100% means it cannot. Neighbors that could are cleared by measuring them: "
            "Watch them, run photometry on a transit night, fit the transit, then open this check again. A neighbor is "
            "cleared when its measured drop at the transit time is more than 3σ below what it would need."),
            style="Hint.TLabel", wraplength=wrap, justify=LEFT).pack(anchor=W, pady=(2, 6))
        opts = ttk.Frame(top, style="Card.TFrame")
        opts.pack(fill=X)
        self.radius = DoubleVar(value=2.5)
        ttk.Label(opts, text="Radius (arcmin)", style="Card.TLabel").pack(side=LEFT)
        ttk.Entry(opts, textvariable=self.radius, width=6).pack(side=LEFT, padx=(4, 12))
        ttk.Button(opts, text="Update", command=self.update).pack(side=LEFT)
        ttk.Button(opts, text="Watch the neighbors that need checking", style="Accent.TButton",
                   command=self.watch_needed).pack(side=LEFT, padx=10)
        self.summary = StringVar(value="")
        ttk.Label(top, textvariable=self.summary, style="Card.TLabel", wraplength=wrap, justify=LEFT).pack(anchor=W, pady=(6, 0))
        cols = ("star", "sep", "mag", "dmag", "needed", "measured", "verdict")
        box = ttk.Frame(top, style="Card.TFrame")
        self.tree = ttk.Treeview(box, columns=cols, show="headings", height=16)
        for col, label, width in (("star", "Star", 260), ("sep", "Distance (″)", 100), ("mag", "Mag", 70),
                                  ("dmag", "Δmag", 70), ("needed", "Needed depth", 120),
                                  ("measured", "Measured drop", 150), ("verdict", "Verdict", 300)):
            _col(self.tree, col, label, width, stretch=(col == "verdict"))
        for tag, colour in (("cleared", "#2e7d32"), ("cannot", "#6b7a85"), ("possible", "#b00020"),
                            ("check", "#b35c00"), ("noisy", "#b35c00")):
            self.tree.tag_configure(tag, foreground=colour)
        # 2.4.0 (John 30 Dec): the Verdict column was cut off at the window's right edge. The columns are as wide as
        # their words (_fit_columns), and a sideways scroll bar shows when the window is narrower than that.
        self.xscroll = ttk.Scrollbar(box, orient="horizontal", command=self.tree.xview)
        yscroll = ttk.Scrollbar(box, orient="vertical", command=self.tree.yview)
        self.tree.configure(xscrollcommand=self._xview, yscrollcommand=yscroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        self.xscroll.grid(row=1, column=0, sticky="ew")
        self.xscroll.grid_remove()
        box.rowconfigure(0, weight=1)
        box.columnconfigure(0, weight=1)
        box.pack(fill=BOTH, expand=True, pady=(6, 0))
        self.rows = []
        self.update()

    @staticmethod
    def report_of_another_star(page) -> bool:
        """2.4.0 (#105): a report is shown on the page and SHOBS-P cannot tie its star to the Input page's (the
        Input page and the planet lookup name another star). Fable nit: a report of the Input page's star whose RA/Dec
        is not filled in yet is the same star (it gets 'needs the target's RA/Dec', not this)."""
        return page.report is not None and not page._report_same_star()

    def _target_mag(self):
        best = None
        for _x, _y, st in self.app.chart_placed:
            if st.get("ra") is None or st.get("mag") is None:
                continue
            d = core.sky_separation_arcsec(self.ra, self.dec, st["ra"], st["dec"])
            if d < 4 and (best is None or d < best[0]):
                best = (d, st["mag"])
        if best:
            return best[1]
        return self.planet.get("vmag") or self.planet.get("tmag")

    def update(self):
        app = self.app
        tmag = self._target_mag()
        if tmag is None:
            self.summary.set("The target's magnitude is unknown (solve the image so Gaia gives it, or Lookup the planet).")
            return
        limit = float(self.radius.get()) * 60
        res = self.page.result
        night_t = None
        if res is not None and self.page.report is None:
            night_t = (res["best"]["tc"], res["summary"]["t14"][0])
        stars = []
        hold = self._aperture_arcsec()
        for x, y, st in app.chart_placed:
            if st.get("ra") is None or st.get("mag") is None:
                continue
            d = core.sky_separation_arcsec(self.ra, self.dec, st["ra"], st["dec"])
            if d < 4 or d > limit + max(hold, tc.NEB_BLEND_ARCSEC):   # just outside: only for whose light is shared
                continue
            name = str(st.get("auid") or st.get("label") or f"{st['ra']:.5f} {st['dec']:+.5f}")
            stars.append({"d": d, "name": name, "st": st, "xy": (x, y), "ra": float(st["ra"]), "dec": float(st["dec"]),
                          "mag": float(st["mag"]), "drop": (float("nan"), float("nan")),
                          "gaia": any(str(n).startswith("Gaia") for n in core.star_names(st) + [name])})
        # 2.4.0 (#156): a catalog's one star that is really a close pair goes into its two Gaia stars' rows
        blends = tc.neb_blends(stars)
        self.folded = [(stars[i]["name"], [stars[j]["name"] for j in js]) for i, js in blends.items()
                       if stars[i]["d"] <= limit]
        single = [s for i, s in enumerate(stars) if i not in blends]
        if night_t is not None:
            for s in stars:
                w = self._watch_name(s)
                if w:
                    s["drop"] = self._measure(w, *night_t)
        rows = []
        for s in single:
            if s["d"] > limit:
                continue
            # the measurement: the star's own, else that of the nearest watched star whose aperture holds this one's
            # light (a folded blend's too)
            m = s if math.isfinite(s["drop"][0]) else min(
                (o for o in stars if o is not s and math.isfinite(o["drop"][0]) and self._apart(s, o) < hold),
                key=lambda o: self._apart(s, o), default=None)
            held = [] if m is None else [o["mag"] for o in single if o is not s and self._apart(m, o) < hold]
            drop, err = m["drop"] if m is not None else (float("nan"), float("nan"))
            needed = tc.neb_required_depth(self.depth, tmag, s["mag"])
            verdict, tag = tc.neb_verdict(self.depth, tmag, s["mag"], drop, err, held,
                                          target_held=m is not None and m["d"] < hold)
            if m is not None and m is not s and tag != "cannot":
                verdict += f"; its light is in {m['name']}'s aperture"
            rows.append((s["d"], s["name"], s["st"], needed, drop, err, verdict, tag, s["xy"]))
        rows.sort(key=lambda r: r[0])
        self.rows = rows
        self.tree.delete(*self.tree.get_children())
        for d, name, st, needed, drop, err, verdict, tag, _xy in rows:
            meas = f"{drop * 100:.2f} ± {err * 100:.2f}%" if math.isfinite(drop) else "—"
            self.tree.insert("", END, tags=(tag,), values=(
                name, f"{d:.0f}", f"{st['mag']:.2f}", f"{st['mag'] - tmag:+.2f}",
                f"{needed * 100:.1f}%" if needed <= 1 else ">100%", meas, verdict))
        self._fit_columns()
        counts = {t: sum(1 for r in rows if r[7] == t) for t in ("cleared", "cannot", "possible", "check", "noisy")}
        on_target = ""
        if res is not None:
            s = res["summary"]
            dip = tc.grazing_dip(res)   # 2.4.0 (John 30 Dec): "a 6.77 ± 10.90% transit (1σ)" read as no detection
            v, e = dip or s["depth"]
            on_target = (f"On target: the target itself shows a {v * 100:.2f} ± {e * 100:.2f}% "
                         f"{'dip' if dip else 'transit'} ({v / max(e, 1e-9):.0f}σ) at Tc {s['tc'][0]:.4f}"
                         + ("" if not dip else f" ({tc.grazing_word(res)}; (Rp/R*)² {s['depth'][0] * 100:.2f} ± "
                            f"{s['depth'][1] * 100:.2f}%" + (", poorly constrained" if tc.area_poor(res) else "") + ")")
                         + ". ")
        self.summary.set(on_target + f"{len(rows)} labeled neighbors within {limit / 60:g}′ (target mag {tmag:.2f}): "
                         f"{counts['cannot']} too faint to matter, {counts['cleared']} cleared, "
                         f"{counts['check'] + counts['noisy']} still to check, {counts['possible']} possible source(s)."
                         + ("" if not self.folded else " Not listed, because each is a close pair another catalog shows "
                            "as one star (the pair's own stars are listed): "
                            + "; ".join(n for n, _of in self.folded) + "."))

    def _xview(self, first, last):
        try:
            self.xscroll.set(first, last)
            if float(first) > 0.0 or float(last) < 1.0:
                self.xscroll.grid()
            else:
                self.xscroll.grid_remove()
        except Exception:
            pass

    def _fit_columns(self):
        """2.4.0 (30 Dec): Star and Verdict at least as wide as their longest text, in the font the rows are drawn in."""
        try:
            from tkinter import font as tkfont
            body = getattr(self, "_row_font", None)
            if body is None:
                spec = ttk.Style(self.tree).lookup("Treeview", "font")
                body = self._row_font = (tkfont.Font(self.tree, font=spec) if spec else
                                         tkfont.nametofont("TkDefaultFont"))
            for col, label, width in (("star", "Star", 260), ("verdict", "Verdict", 300)):
                texts = [str(self.tree.set(i, col)) for i in self.tree.get_children()]
                w = max([col_width(self.tree, label, width)] + [body.measure(t) + 24 for t in texts])
                self.tree.column(col, width=w, minwidth=w)
        except Exception:
            pass

    @staticmethod
    def _apart(a: dict, b: dict) -> float:
        return core.sky_separation_arcsec(a["ra"], a["dec"], b["ra"], b["dec"])

    def _aperture_arcsec(self) -> float:
        """2.4.0 (#156): the photometry aperture's radius on the sky: two stars closer than this are measured
        together. 0 when the scale is not known (every star then counts on its own)."""
        try:
            scale = self.app._arcsec_per_px()
            return float(self.app.radius.get()) * scale if scale else 0.0
        except Exception:
            return 0.0

    def _watch_name(self, s: dict) -> str:
        """2.4.0 (#156): the name this star is watched under (its own, another catalog's, or by its position)."""
        names = {s["name"], *core.star_names(s["st"])}
        for w in self.app.watch_list:
            if w.get("name") in names:
                return w["name"]
        near = [(core.sky_separation_arcsec(s["ra"], s["dec"], float(w["ra"]), float(w["dec"])), w["name"])
                for w in self.app.watch_list if w.get("ra") is not None and w.get("dec") is not None]
        near = [x for x in near if x[0] < 1.0]
        return min(near)[1] if near else ""

    def _measure(self, name, tcen, t14):
        app = self.app
        obs, mags = app.watch_series(name)
        night = self.page.night.get()
        pairs = [(o, m) for o, m in zip(obs, mags) if o.night == night]
        if len(pairs) < 10:
            return float("nan"), float("nan")
        try:
            ra, dec = app.target_radec_deg()
            t = core.convert_times(np.array([o.jd for o, _ in pairs]), "BJD_TDB", ra, dec,
                                   float(app.lat.get()), float(app.lon.get()))
        except Exception:
            return float("nan"), float("nan")
        m = np.array([mm for _, mm in pairs])
        flux = 10 ** (-0.4 * (m - np.median(m)))
        return tc.neb_measure(t, flux, tcen, t14)

    def watch_needed(self):
        added = 0
        for _d, name, _st, _needed, drop, _err, _verdict, tag, xy in self.rows:
            if tag in ("check", "noisy") and not any(w["name"] == name for w in self.app.watch_list):
                n = len(self.app.watch_list)
                self.app.add_watch_at(xy)
                added += len(self.app.watch_list) > n   # 2.4.0 (#156): only the ones really added are counted
        self.app.status.set(f"Watching {added} neighbor(s). They are measured from the next photometry run; fit the "
                            "transit on that night, then open the NEB check again.")
        self.update()
