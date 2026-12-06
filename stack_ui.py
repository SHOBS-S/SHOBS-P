"""2.3.0 (#54): the Stack step in the window (all modes): the Photometry page's Stack row (suggestion line, N, the
optional precision goal, Stack), the Points: Per frame / Stacked switch on the Stack row (2.3.2) with its "Results use: …"
line, and what follows a switch (Output page, transit fit, reports, series).

A mixin of the App (clearv_app.App): it uses the App's own photometry run, job lock, busy bar, log and pages. The
first photometry run (per frame) makes the frames' records; Stack stacks them (stack_core), then runs the same
photometry on the stacks. Both point sets are kept for the night; the Points switch swaps which one is the night's
points in the series, so the Output page, the period tools, the AAVSO report, the transit fit, the CSV and the
saved series all use the chosen one. The transit fit of each set is cached, so switching back is instant.
Nothing here needs a plate solution, header pointing or a color camera.
"""

from __future__ import annotations

import math
import os
import threading
import traceback
from tkinter import LEFT, RIGHT, W, X, StringVar, messagebox, ttk

import numpy as np

import gate   # 2.4.0 fit-in F2 review (S1): series_memo
import photometry_core as core
import stack_core

TITLE = "SHOBS-P"


def is_stack_path(path: str) -> bool:
    """A stack file made by the Stack step (in the stacks cache)."""
    try:
        p = os.path.normcase(os.path.abspath(str(path)))
        root = os.path.normcase(os.path.abspath(stack_core.STACK_CACHE_DIR))
        return p.startswith(root + os.sep) and os.path.basename(p).startswith("stack_")
    except Exception:
        return False


def load_frame(path: str, binning: int, masters):
    """(raw, header, calibrated binned mosaic) for photometry, the field scan and the aperture test. A stack is
    already calibrated and binned: it comes back as it is, with an empty raw (no raw counts: its frames' raw peaks
    were checked, and are carried by stack_core.apply_member_peaks)."""
    if is_stack_path(path):
        img, header = stack_core.read_stack(path)
        return np.empty((0, 0), dtype=np.float32), header, img
    raw, header = core.read_fits(path)
    return raw, header, core.calibrate_frame(core.bin_image(raw, binning), header, masters)


def _seeing_widths(paths, pattern, mode, ref_img) -> tuple:
    """(star FWHM on the middle stack, on one frame) in px, NaN when not measurable. Worker thread (no Tk)."""
    nan = float("nan")
    try:
        img = core.debayer(stack_core.read_stack(paths[len(paths) // 2])[0], pattern, mode)
        f_stack = float(core.field_fwhm(img)["fwhm"])
        del img
    except Exception:
        return (nan, nan)
    try:
        f_ref = float(core.field_fwhm(ref_img)["fwhm"]) if ref_img is not None else nan
    except Exception:
        f_ref = nan
    return (f_stack, f_ref)


def _ui_scale(widget) -> float:
    """The display's scaling against 96 dpi (1.0 at least): clearv_app.ui_scale's rule (not imported: no cycle)."""
    try:
        return max(float(widget.tk.call("tk", "scaling")) / 1.3333, 1.0)
    except Exception:
        return 1.0


class StackMixin:
    """The App's stacking methods (see the module text)."""

    # ---- the page parts --------------------------------------------------------------------------------------
    def _stack_build_ui(self, card, options, view_box):
        """Called by _page_photo once the View box is built (options and view_box are no longer used: 2.3.2 put the
        Points box on the Stack row)."""
        self.stack_n = StringVar(value="")
        self.stack_goal = StringVar(value="")
        self.points_choice = StringVar(value="frame")
        self.stack_line = StringVar(value="")
        self.results_use = StringVar(value="Results use: Per frame")
        self._stack_sets = {}       # night -> {"frame": [Obs], "stack": [Obs], "meta": summary, "paths": [...]}
        self._stack_source = None   # the last per-frame run: {"night", "points", "mode"} (or a Discovery scan)
        self._stack_fit_cache = {}
        self._stack_shown = False
        self._stack_run_ctx = None
        self._stack_n_typed = False
        # The Stack row: shown in the column under the settings once a run has points.
        srow = ttk.Frame(card, style="Card.TFrame")
        self.stack_line_label = ttk.Label(srow, textvariable=self.stack_line, style="Hint.TLabel", justify=LEFT)
        self.stack_line_label.pack(side="top", anchor=W, fill=X)
        ctl = ttk.Frame(srow, style="Card.TFrame")
        ctl.pack(side="top", anchor=W, pady=(2, 0))
        ttk.Label(ctl, text="Stack N", style="Card.TLabel").pack(side=LEFT, padx=(0, 2))
        # 2.4.0 fit-in F2 (m727, m726): a spin box from 2 frames up (to the night's frames, set with the suggestion),
        # pre-filled with the suggested N, so no "type N" / "N must be 2 or more" boxes are needed
        n_entry = ttk.Spinbox(ctl, textvariable=self.stack_n, width=6, from_=2, to=9999, increment=1,
                              command=lambda: setattr(self, "_stack_n_typed", True))
        n_entry.pack(side=LEFT)
        n_entry.bind("<Key>", lambda _e: setattr(self, "_stack_n_typed", True), add="+")
        self.stack_n_box = n_entry
        ttk.Label(ctl, text="frames   Precision goal", style="Card.TLabel").pack(side=LEFT, padx=(8, 2))
        ttk.Entry(ctl, textvariable=self.stack_goal, width=6).pack(side=LEFT)
        ttk.Label(ctl, text="ppt per point (optional)", style="Card.TLabel").pack(side=LEFT, padx=(2, 8))
        self.stack_button = ttk.Button(ctl, text="Stack", command=self.start_stack)
        self.stack_button.pack(side=LEFT)
        # 2.4.0 fit-in F2 (#79 item 6: m724, m725, m728): greyed while a job runs, or until it can work
        self.gate(self.stack_button, self._stack_why, busy=True)
        # The Points switch, its own small box (Option A, John 3 Nov). 2.3.2 (John, run-through): on the Stack row,
        # right after the Stack button, so it comes and goes with the row and leaves the View box its width.
        box = ttk.LabelFrame(ctl, text="Points", style="Group.TLabelframe", padding=(8, 2, 8, 4))
        row = ttk.Frame(box, style="Card.TFrame")
        row.pack(side="top", anchor=W)
        self.points_frame_button = ttk.Radiobutton(row, text="Per frame", value="frame", variable=self.points_choice,
                                                   command=self._points_switched)
        self.points_frame_button.pack(side=LEFT)
        self.points_stack_button = ttk.Radiobutton(row, text="Stacked", value="stack", variable=self.points_choice,
                                                   command=self._points_switched)
        self.points_stack_button.pack(side=LEFT, padx=(8, 0))
        # 2.4.0 fit-in F2 (m745): the switch is greyed while a job runs (it would change the data under it); Stacked
        # also until this night has stacks (was set by hand in _stack_ui_update)
        self.gate(self.points_frame_button, None, busy=True)
        self.gate(self.points_stack_button, self._points_stack_why, busy=True)
        use = ttk.Label(box, textvariable=self.results_use, style="Hint.TLabel", justify=LEFT)
        use.pack(side="top", anchor=W, pady=(2, 0))
        # the line wraps at the switch's own width, so the box never needs more room than the two buttons
        row.bind("<Configure>", lambda e: use.configure(wraplength=max(int(e.width), int(100 * _ui_scale(self)))),
                 add="+")
        box.pack(side=LEFT, padx=(int(16 * _ui_scale(self)), 0))
        self._points_box = box
        # 2.3.0 review fix (high DPI): the margin and the floor scale with the display (clearv_app.ui_scale)
        srow.bind("<Configure>", lambda e: self.stack_line_label.configure(
            wraplength=max(int(e.width) - int(20 * _ui_scale(self)), int(300 * _ui_scale(self)))), add="+")
        self._stack_row, self._stack_ctl = srow, ctl   # 2.3.2 review: ctl = the one-line part (_layout_view_box)
        self.stack_goal.trace_add("write", lambda *_a: self.after_idle(lambda: self._stack_refresh_line(fill_n=True)))

    def _stack_place_points_box(self):
        """2.3.2 (John, run-through): the Points box sits on the Stack row after the Stack button, so it is shown
        exactly when that row is; this only keeps the left column / status-line frame packed after the boxes."""
        try:
            self._meas_col_last()   # 2.3.2 (item 10): the left column stays packed after the boxes
            self._meas_side_last()  # 2.3.2: so does the status-line frame on the View box's own line
        except Exception:
            pass

    def _stack_ui_update(self):
        """Show or hide the Stack row and the Points box, and say what the results use."""
        if not hasattr(self, "_stack_row"):
            return
        src = self._stack_source_live()
        night = src["night"] if src else None
        live = night is not None and self._stack_set_live(night)
        if not live and self.points_choice.get() != "frame":
            self.points_choice.set("frame")
        shown = src is not None
        changed = shown != self._stack_shown
        self._stack_shown = shown
        if changed:
            try:
                self._layout_meas_col()   # 2.3.2 (item 10): in the column beside the Points / View boxes
            except Exception:
                pass
        self._stack_place_points_box()
        try:
            self.gates.refresh()   # 2.4.0 fit-in F2: Stacked follows _points_stack_why (no hand-set state)
        except Exception:
            pass
        self.results_use.set(self.results_use_text(night))
        lab = getattr(self, "out_points_label", None)
        if lab is not None:
            try:
                lab.configure(text=self.results_use.get() if shown else "")
                self.out_groups.boxes["view"].flow()   # 2.4.0 (#98): the label sits in the View group's row
            except Exception:
                pass

    def _stack_why(self) -> str:
        """2.4.0 fit-in F2 (m725, m728): why Stack is greyed ("" when it can work; the busy lock is the gate's)."""
        if not self._stack_source_live():
            return "Run photometry first (Scan field in Discovery): the Stack step uses that run's frames."
        if self.masters is None:
            return "Calibrate first (Calibrate page): the stacks are made of calibrated frames."
        return self._bin_mismatch_why() if hasattr(self, "_bin_mismatch_why") else ""   # review S5

    def _points_stack_why(self) -> str:
        src = self._stack_source_live()
        if src is None or not self._stack_set_live(src["night"]):
            return "Press Stack first: this night has no stacks yet."
        return ""

    def results_use_text(self, night=None) -> str:
        """'Results use: Stacked (40 frames)' / 'Results use: Per frame'."""
        if night and self.points_choice.get() == "stack" and self._stack_set_live(night):
            meta = self._stack_sets[night].get("meta") or {}
            return f"Results use: Stacked ({int(meta.get('n') or 0)} frames)"
        return "Results use: Per frame"

    # ---- which night, and is it still the one on screen ------------------------------------------------------
    def _stack_source_live(self):
        src = getattr(self, "_stack_source", None)
        if not src:
            return None
        if src.get("scan"):
            return src if self.mode_key == "discovery" else None
        night = src["night"]
        sets = self._stack_sets.get(night)

        def work():
            now = {id(o) for o in self.observations if o.night == night}
            if not now:
                return False
            return now == {id(o) for o in src["points"]} or bool(sets and now == {id(o) for o in sets["stack"]})
        # 2.4.0 fit-in F2 review (S1): kept until the series or the stacks change (the Stack gates ask 4 times a second)
        live = gate.series_memo(self, "stack_source_live", work,
                                refs=(src, src.get("points"), sets, (sets or {}).get("stack")),
                                vals=(night, len(src.get("points") or ()), len((sets or {}).get("stack") or ())))
        return src if live else None

    def _stack_set_live(self, night) -> bool:
        sets = getattr(self, "_stack_sets", {}).get(night)
        if not sets:
            return False
        if sets.get("scan"):
            return self.mode_key == "discovery"

        def work():
            now = {id(o) for o in self.observations if o.night == night}
            return bool(now) and (now == {id(o) for o in sets["frame"]} or now == {id(o) for o in sets["stack"]})
        # 2.4.0 fit-in F2 review (S1): kept until the series or the night's stacks change
        return gate.series_memo(self, ("stack_set_live", night), work,
                                refs=(sets, sets.get("frame"), sets.get("stack")),
                                vals=(len(sets.get("frame") or ()), len(sets.get("stack") or ())))

    def stack_meta(self, night) -> dict | None:
        """The night's stacking record (series night setup "stack"), or None when its points are per frame."""
        try:
            info = self._night_info(night) if night else {}
        except Exception:
            info = {}
        meta = info.get("stack") if isinstance(info, dict) else None
        return meta if isinstance(meta, dict) and int(meta.get("n") or 1) > 1 else None

    # ---- after the per-frame run -----------------------------------------------------------------------------
    def _stack_after_run(self, night, night_points):
        """_photometry_done: a new per-frame run is the source of any stacks (earlier stacks of the night go)."""
        if not hasattr(self, "_stack_row"):
            return
        self._stack_source = {"night": night, "points": list(night_points), "mode": self.mode_key}
        self._stack_sets.pop(night, None)
        self._stack_fit_cache = {}
        self.points_choice.set("frame")
        try:
            self._night_info(night, create=True).pop("stack", None)
        except Exception:
            pass
        self._stack_n_typed = False
        self._stack_shown = False   # re-shown below
        self._stack_ui_update()
        self._stack_refresh_line(fill_n=True, log=True)

    def _stack_after_scan(self, result):
        """_scan_done (Discovery): the per-frame scan is the source of any stacks."""
        if not hasattr(self, "_stack_row") or self.mode_key != "discovery":
            return
        if not result.get("stack_frames"):
            return
        self._stack_source = {"night": "scan", "scan": result, "points": [], "mode": "discovery"}
        self._stack_sets.pop("scan", None)
        self.points_choice.set("frame")
        self._stack_n_typed = False
        self._stack_shown = False
        self._stack_ui_update()
        self._stack_refresh_line(fill_n=True, log=True)

    def _stack_records(self, src=None):
        src = src or self._stack_source_live()
        if not src:
            return []
        if src.get("scan"):
            return [dict(r) for r in src["scan"].get("stack_frames") or []]
        return [stack_core.frame_record(o) for o in src["points"]]

    def _stack_goal_value(self):
        text = self.stack_goal.get().strip() if hasattr(self, "stack_goal") else ""
        if not text:
            return None
        try:
            v = float(text)
            return v if math.isfinite(v) and v > 0 else None
        except ValueError:
            return None

    def _stack_cap(self, mode):
        planet = None
        if mode == "transits":
            try:
                planet = self.planet_from_fields()
            except Exception:
                planet = None
        period = getattr(self, "catalog_period", None) if mode == "variables" else None
        try:
            period = float(period) if period else None
        except (TypeError, ValueError):
            period = None
        return stack_core.time_cap(mode, planet, period)

    def _stack_refresh_line(self, fill_n: bool = False, log: bool = False):
        """The suggestion line (and N, unless the user typed one) from the per-frame run's own noise numbers."""
        src = self._stack_source_live() if hasattr(self, "_stack_row") else None
        if not src:
            return None
        mode = src["mode"]
        recs = self._stack_records(src)
        kept = [r for r in recs if r["keep"]]
        cadence = stack_core.cadence_seconds(recs)
        cap = self._stack_cap(mode)
        noise = None
        if not src.get("scan"):
            try:
                noise = stack_core.noise_check(src["points"], self._scint_setup(), core.point_err)
            except Exception:
                noise = None
        goal = self._stack_goal_value()
        sug = stack_core.suggest_n(noise, cadence, cap, len(kept), goal)
        if mode == "discovery":
            # no comps to judge: up to the cap, leaving at least MIN_POINTS stacks (a scan needs 10 frames)
            sug["n"] = max(1, min(sug["n_cap"] or 1, len(kept) // stack_core.MIN_POINTS or 1))
            sug["n_stacks"] = int(math.ceil(len(kept) / sug["n"])) if kept else 0
            sug["span_s"] = sug["n"] * cadence if math.isfinite(cadence) else float("nan")
        text, warn = stack_core.suggest_text(mode, noise, sug, cap, len(kept), goal)
        out = recs and len(kept) < len(recs)
        if out:
            parts = ", ".join(f"{n} {why}" for why, n in sorted(stack_core.left_out_counts(recs).items()))
            n_out = len(recs) - len(kept)   # 2.4.0 (nit): "1 frame", "2 frames"
            text += f" ({n_out} frame{'s' if n_out != 1 else ''} left out of stacks: {parts}.)"
        self.stack_line.set(text)
        try:
            self.stack_line_label.configure(style="Warn.TLabel" if warn else "Hint.TLabel")
        except Exception:
            pass
        box = getattr(self, "stack_n_box", None)
        if box is not None:   # 2.4.0 fit-in F2 (m727): up to the frames that can be stacked
            try:
                box.configure(to=max(2, len(kept)))
            except Exception:
                pass
        if fill_n and (not self._stack_n_typed or goal):
            self.stack_n.set(str(max(2, int(sug["n"]))))   # m727: the box starts at 2 (1 = no stacking: Per frame)
            self._stack_n_typed = False
        self._stack_sug = {"sug": sug, "noise": noise, "cap": cap, "cadence": cadence}
        if log:
            if noise:
                self.log(f"Noise check (per frame): target {noise['sig_t'] * 1000:.1f} mmag (SNR {noise['snr_t']:.0f}), "
                         f"comp ensemble {noise['sig_c'] * 1000:.1f} mmag (SNR {noise['snr_c']:.0f}; each comp "
                         + ", ".join(f"{s:.0f}" for s in noise["comp_snr"]) + ") over "
                         f"{noise['n']} frames; comp noise {noise['ratio']:.2f}× the target's.", keep_status=True)
            self.log(text if text.startswith("Stacking") else "Stacking: " + text, keep_status=True)
        return sug

    # ---- Stack -----------------------------------------------------------------------------------------------
    def start_stack(self):
        # 2.4.0 fit-in F2 (#79 item 6: m724, m725, m728): Stack is greyed while a job runs and until it can work,
        # so these are silent backstops (a key or a code path)
        if self.busy:
            return
        src = self._stack_source_live()
        if not src or self.masters is None:
            return
        recs = self._stack_records(src)
        kept = [r for r in recs if r["keep"]]
        # m726, m727: the Stack N spin box starts at 2; anything else typed is clamped silently (the suggestion
        # when it is not a number), and the box shows the N used
        try:
            n = int(float(self.stack_n.get().strip()))
        except (ValueError, OverflowError):   # Fable review P1b-8: "inf" / "1e999" too
            n = int((getattr(self, "_stack_sug", None) or {}).get("sug", {}).get("n") or 2)
        n = max(2, min(n, max(2, len(kept))))
        if self.stack_n.get().strip() != str(n):
            self.stack_n.set(str(n))
        if len(kept) < 2:
            # 2.4.0 fit-in F4 (sheet sweep, m729): how many frames of each kind, and what to do
            out = [r for r in recs if not r["keep"]]
            n_al = sum(1 for r in out if r.get("why") == "not aligned")
            n_mag = sum(1 for r in out if r.get("why") == "no magnitude")
            n_fl = len(out) - n_al - n_mag
            counts = ", ".join(f"{k} {w}" for k, w in ((n_fl, "flagged"), (n_al, "could not be aligned"),
                                                       (n_mag, "gave no magnitude")) if k)
            messagebox.showerror(TITLE, "Fewer than 2 frames can be stacked"
                                        + (f" (of {len(recs)} frames: {counts})" if counts else "")
                                        + ". Use the per-frame points, or un-flag frames on the Output page "
                                          "(Leave flagged points out) and press Stack again.")
            return
        try:
            binning = max(int(self.binning.get()), 1)
        except (TypeError, ValueError):
            binning = 1
        if self.masters_binning is not None and binning != self.masters_binning:
            # 2.4.0 fit-in F2 review (S5, N2): Stack is greyed with the reason; a status-line backstop
            self.status.set(f"The masters were built at bin {self.masters_binning}: Calibrate again (or set Binning "
                            f"back to {self.masters_binning}).")
            return
        cadence = stack_core.cadence_seconds(recs)
        cap = self._stack_cap(src["mode"])
        if math.isfinite(cadence) and n * cadence > 1.5 * cap["seconds"]:
            # 2.3.5 (m731): default No, and the largest N the time resolution allows.
            n_ok = int(1.5 * cap["seconds"] // cadence) if cadence > 0 else 0
            hint = f" N = {n_ok} keeps the time resolution." if n_ok >= 2 else ""
            if not messagebox.askyesno(TITLE, f"Stacks of {n} frames last about {stack_core._dur(n * cadence)}, longer "
                                              f"than the time resolution allows ({cap['text']}): they may blur the "
                                              f"signal.{hint}\n\nStack anyway?", default=messagebox.NO):
                return
        groups = stack_core.plan_groups(recs, n, cadence)
        if src.get("scan") and len(groups) < stack_core.MIN_POINTS:
            # 2.4.0 fit-in F4 (sheet sweep, m732): the largest N that still gives enough stacks is named
            n_ok = next((k for k in range(n - 1, 1, -1)
                         if len(stack_core.plan_groups(recs, k, cadence)) >= stack_core.MIN_POINTS), 0)
            messagebox.showerror(TITLE, f"That makes only {len(groups)} stacks; a field scan needs at least "
                                        f"{stack_core.MIN_POINTS}. "
                                        + (f"Use a smaller N: N = {n_ok} is the largest that gives "
                                           f"{stack_core.MIN_POINTS} or more." if n_ok else
                                           "No N gives that many with these frames: scan the frames one by one."))
            return
        if src["mode"] == "transits" and len(groups) < 20:
            # 2.3.5 (m733): default No, and the largest N that still leaves 20 points.
            n_ok = next((k for k in range(n - 1, 1, -1) if len(stack_core.plan_groups(recs, k, cadence)) >= 20), 0)
            hint = f" N = {n_ok} leaves 20 or more." if n_ok else ""
            if not messagebox.askyesno(TITLE, f"That makes only {len(groups)} stacked points; the transit fit needs "
                                              f"20 or more.{hint}\n\nStack anyway?", default=messagebox.NO):
                return
        pattern, mode = self.pattern.get(), self.debayer_mode.get()
        scale = 1 if pattern == core.MONO else 2
        masters = self.masters
        key = [[r["path"] for r in g["members"]] for g in groups] + [binning, pattern, n, stack_core.STACK_VERSION,
                                                                     stack_core.CLIP_SIGMA,
                                                                     stack_core.masters_fingerprint(masters)]
        folder = stack_core.stack_folder(key)
        total = sum(len(g["members"]) for g in groups)
        if not self._start_job(f"Stacking {total} frames into {len(groups)} stacks…"):
            return
        self._progress_start(len(groups), "Stacking")
        cancel = self._cancel
        ref_img = self.preview   # one frame, for the aperture check after the stacks (read in the worker)
        dropped = stack_core.left_out_counts(recs)
        self.log(f"Stacking {total} frames into {len(groups)} stacks of up to {n} (sigma-clipped mean; whole-pixel "
                 "shifts from the measured drift; never across a meridian flip or a gap)"
                 + (": left out first: " + ", ".join(f"{k} {w}" for w, k in sorted(dropped.items())) if dropped else "")
                 + ".")

        def work():
            paths, meta, turns, clipped, shifts_max = [], {}, [], [], 0
            try:
                os.makedirs(folder, exist_ok=True)
                for gi, g in enumerate(groups, 1):
                    if cancel.is_set():
                        raise RuntimeError("Canceled")
                    members = g["members"]
                    out = os.path.join(folder, f"stack_{gi:04d}.fits")
                    shifts, anchor, turn = stack_core.group_shifts(members, scale)
                    shifts_max = max([shifts_max] + [max(abs(a), abs(b)) // scale for a, b in shifts])
                    turns.append(turn)
                    reuse = False
                    if os.path.isfile(out):
                        try:
                            head = core.read_header(out)
                            reuse = (int(head.get("STACKN", 0)) == len(members)
                                     and int(head.get("SHOBSSTK", 0)) == stack_core.STACK_VERSION)
                            info = {"clipped": float(head.get("STACKREJ", 0.0)), "plain": not head.get("STACKCLP")}
                        except Exception:
                            reuse = False
                    if not reuse:
                        img, info = stack_core.combine(lambda p: load_frame(p, binning, masters)[2], members, shifts,
                                                       cancel=cancel, bayer=pattern != core.MONO)
                        try:
                            anchor_head = core.read_header(members[anchor]["path"])
                        except Exception:
                            anchor_head = {}
                        labels = core.frame_labels_for([m["path"] for m in members])
                        head = stack_core.stack_header(anchor_head, members, info, [m["jd"] for m in members], gi,
                                                       len(groups), g["partial"], labels)
                        stack_core.write_stack(out, img, head)
                        del img
                    clipped.append(float(info.get("clipped", 0.0)))
                    paths.append(out)
                    meta[out] = {"members": members, "partial": g["partial"]}
                    self.call_ui(self._progress, gi)
                summ = stack_core.summary(groups, n)
                summ.update(turn=float(max(turns) if turns else 0.0), clipped=float(np.mean(clipped) if clipped else 0),
                            shift=int(shifts_max), mode=src["mode"])
                # 2.3.0 review fix: the aperture check's star widths are measured here, not on the window's thread
                summ["_seeing"] = _seeing_widths(paths, pattern, mode, ref_img)
                self.call_ui(self._stack_made, src, paths, meta, summ, folder, None)
            except Exception as exc:
                if str(exc) != "Canceled":
                    traceback.print_exc()
                self.call_ui(self._stack_made, src, [], {}, {}, folder, str(exc))

        threading.Thread(target=work, daemon=True).start()

    def _stack_made(self, src, paths, meta, summ, folder, error):
        self._end_job()
        if error:
            self._progress_end("Canceled." if error == "Canceled" else "Failed.")
            if error == "Canceled":
                self._discard_job_findings()   # 2.4.0 (#102, review S2)
                self.log("Stacking canceled; the points stay per frame.")
            else:
                self.log(f"✖ Stacking failed: {error}. The points stay per frame.")
                # 2.4.0 fit-in F4 (sheet sweep): the box says what the Log says, and what to do
                messagebox.showerror(TITLE, f"Stacking failed: {error}\n\nThe points stay per frame. Press Stack "
                                            "to try again, or carry on with the per-frame points.")
            return
        self._progress_end(f"{len(paths)} stacks.")
        seeing = summ.pop("_seeing", None)
        stack_core.prune_folders(folder)
        words = stack_core.stack_words(summ)
        self.log(f"Stacks made: {summ['frames']} frames → {summ['stacks']} {words}; {summ['clipped'] * 100:.3f}% of the "
                 f"pixel values clipped (cosmic rays, satellite trails, hot pixels); shifts up to {summ['shift']} px."
                 + (" The last stack of a run (before a flip, a gap, or the end) can be partial." if summ["partial"]
                    else ""))
        if summ.get("turn", 0.0) > 0.05 and self.preview is not None:
            h, w = self.preview.shape[:2]
            px = math.radians(summ["turn"]) * math.hypot(h, w) / 2.0
            if px > 1.0:
                self.log(f"  The field turned by up to {summ['turn']:.2f}° inside a stack (about {px:.1f} px at "
                         "the frame's corners): stars far from the center are slightly smeared in the stacks.")
        # 2.4.0 fit-in F3 (m740): "a stack hides events faster than itself" is said on the Stack row, the one place
        run = {"paths": paths, "meta": meta, "night": src["night"], "summary": summ, "src": src, "seeing": seeing}
        self._stack_run_ctx = run
        if src.get("scan"):
            self.scan_field(stack_run=run)
        else:
            self.run_photometry(stack_run=run)
        if self._stack_run_ctx is run and not self.busy:
            self._stack_run_ctx = None   # the run did not start (a check said no)

    def _stack_skip_reason(self) -> str:
        """2.4.0 fit-in F4 (sheet sweep, m742): 'most stacks were skipped for: <reason> (N of M)' from the run's
        skip list, or '' when it holds nothing."""
        skips = [s for s in (getattr(self, "_run_skipped", None) or []) if isinstance(s, dict)]
        if not skips:
            return ""
        count: dict = {}
        for s in skips:
            word = core.skip_reason_word(s.get("why", "")) or "no reason given"
            count[word] = count.get(word, 0) + 1
        word, n = max(count.items(), key=lambda kv: kv[1])
        return (f"every stack was skipped for the same reason, {word}" if n == len(skips) and n > 1 else
                f"the most common reason was {word} ({n} of {len(skips)} stacks skipped)")

    # ---- after photometry on the stacks ----------------------------------------------------------------------
    def _stack_done(self, night_points, mode, color_info=None, cancelled=False, error=None):
        """The photometry worker's end for a stack run (in place of _photometry_done)."""
        self._end_job()
        run, self._stack_run_ctx = self._stack_run_ctx, None
        measured = list(self.comps_used)
        if run is not None and run.get("saved"):
            saved = run["saved"]
            self._prev_stars = saved["prev_stars"]
            self.comps_used = list(saved["comps_used"])
            self.check_used = saved["check_used"]
        if cancelled or run is None:
            self._discard_job_findings()   # 2.4.0 (#102, review S1/S2): its ⚠ go; the ✖ stop line below stays
            self._progress_end("Canceled." if not error else "Stopped by an error.")
            # 2.4.0 fit-in F4 (sheet sweep, m741): the error line says what to do
            self.log(("✖ " if error else "") + "Photometry on the stacks " + (f"stopped by an error ({error})" if error else "canceled")
                     + "; the points stay per frame." + (" Press Stack to try again." if error else ""))
            if error:   # (m741) the error has the same box as a failed stack; a cancel stays a plain line
                messagebox.showerror(TITLE, f"Photometry on the stacks stopped by an error: {error}\n\nThe points "
                                            "stay per frame. Press Stack to try again, or carry on with the "
                                            "per-frame points.")
            return
        self._progress_end(f"{len(night_points)} stacked points.")
        if not night_points:
            # 2.4.0 fit-in F4 (sheet sweep, m742): says what to do
            why = self._stack_skip_reason()   # (m742) the most common reason, in the box itself
            what = ("No stack produced a magnitude"
                    + (f": {why}" if why else " (no frame in any stack could be measured)") + ". The points stay per frame.")
            self.log("✖ " + what + " Try a smaller Stack N.")   # Fable review P1b-8: the Log is the full record
            messagebox.showerror(TITLE, what + "\n\nTry a smaller Stack N, or carry on with the per-frame points.")
            return
        night = run["night"]
        filt = self._filter_code()
        for o in night_points:
            o.night = night
            o.filt = filt
        layout = list(self.comps_used)
        if measured and measured != layout:
            core.remap_night_comps(night_points, measured, layout)
        frames_now = [o for o in self.observations if o.night == night]
        if not frames_now:
            self.log("Stacks: the night is no longer in the series; nothing changed.")
            return
        # 2.3.0 review fix: the per-frame set is the run's source, never the stacks on screen (pressing Stack again
        # while Points: Stacked is shown used to store the old stacks as the night's "Per frame" points).
        frame_set = self._stack_frame_set(night, run.get("src"), frames_now)
        prior_cat = ((self._stack_sets.get(night) or {}).get("cat") or {}).get("frame")
        self._stack_sets[night] = {"frame": frame_set, "stack": night_points, "meta": run["summary"],
                                   "paths": list(run["paths"]), "cat": {"frame": prior_cat} if prior_cat else {}}
        self.points_choice.set("stack")
        self._apply_points(night, "stack", announce=False)
        words = stack_core.stack_words(run["summary"])
        flagged = sum(1 for o in night_points if o.flag)
        self.log(f"Photometry on the stacks done: {len(night_points)} points ({words}), {flagged} flagged. "
                 "Points: Stacked is selected; Per frame (on the Stack row) switches back.")
        self._stack_seeing_note(run)
        try:
            self.show_step(self.STACK_STEP_OUTPUT)
        except Exception:
            pass

    def _stack_frame_set(self, night, src, frames_now):
        """The night's per-frame points for a new stack set: the earlier set's per-frame points, else the run's
        source points, else the night's points on screen when they are not stacks."""
        prior = self._stack_sets.get(night)
        if prior and not prior.get("scan") and prior.get("frame"):
            return list(prior["frame"])
        if src and src.get("points") and not src.get("scan"):
            return list(src["points"])
        return [o for o in frames_now if not is_stack_path(getattr(o, "path", ""))] or frames_now

    def _stack_seeing_note(self, run):
        """Re-check the aperture against the stacks (stars in a stack are a little wider than in one frame). The
        widths were measured in the Stack worker (run["seeing"]); only the words are made here."""
        try:
            f_stack, f_ref = run.get("seeing") or (float("nan"), float("nan"))
            f_stack, f_ref = float(f_stack), float(f_ref)
        except Exception:
            return
        if not (math.isfinite(f_stack) and math.isfinite(f_ref) and f_ref > 0):
            return
        try:
            r = float(self.radius.get())
        except (TypeError, ValueError):
            r = float("nan")
        prop, prop1 = core.suggest_apertures(f_stack), core.suggest_apertures(f_ref)
        text = (f"Aperture check on the stacks: star FWHM {f_stack:.1f} px (one frame: {f_ref:.1f} px), so the "
                f"suggestion is r {prop['radius']:g} px on the stacks, r {prop1['radius']:g} px on one frame")
        if f_stack > 1.15 * f_ref:
            text = ("⚠ " + text + f". The stacks' stars are {f_stack / f_ref - 1:.0%} wider (drift or seeing inside a "
                    f"stack). Suggest… (with Points: Stacked) tests apertures on the stacks"
                    + (f" (this run used r {r:g})" if math.isfinite(r) else "")
                    + "; with a new aperture, press Stack again (the stacks are reused, only the photometry is redone).")
        else:
            text += "; the aperture chosen for the frames suits the stacks."
        self.log(text)

    # ---- the Points switch -----------------------------------------------------------------------------------
    def _points_switched(self):
        src = self._stack_source_live()
        which = self.points_choice.get()
        if not src or not self._stack_set_live(src["night"]):
            self.points_choice.set("frame")
            self._stack_ui_update()
            return
        if self.busy:
            # a run or a fit is going on: the switch waits (it would change the data under it). 2.4.0 fit-in F2
            # (m745): the switch is greyed during a job, so this is a silent backstop
            self.points_choice.set("stack" if which == "frame" else "frame")
            return
        self._apply_points(src["night"], which)

    def _apply_points(self, night, which, announce: bool = True):
        sets = self._stack_sets.get(night)
        if not sets:
            return
        if sets.get("scan"):
            result = sets[which]
            self.last_scan = result
            try:
                self._show_scan_on_output(result)
            except Exception:
                pass
            self._stack_ui_update()
            if announce:
                self.log(self.results_use.get() + ".")
            return
        tp = getattr(self, "transit_page", None)
        before = "stack" if which == "frame" else "frame"
        current = {id(o) for o in self.observations if o.night == night}
        if current == {id(o) for o in sets[which]}:
            before = which
        # 2.3.0 review fix: only the set really on screen is recorded (after Stack again, the old stacks are on
        # screen and are neither of the night's two sets)
        on_screen = current == {id(o) for o in sets[before]}
        if on_screen and tp is not None and getattr(tp, "report", None) is None \
                and getattr(tp, "result", None) is not None \
                and getattr(tp, "night", None) is not None and tp.night.get() == night:
            self._stack_fit_cache[before] = (tp._fit_signature, tp.result, tp.meta_for_files)
        try:
            cat_now = dict(self._comp_catalog())
        except Exception:
            cat_now = None
        cats = sets.setdefault("cat", {})
        if on_screen and cat_now is not None:
            cats[before] = dict(cat_now)   # the catalog magnitudes the set on screen is derived with
        new = sets[which]
        recomputed = False
        if self.active_comps and set(self.active_comps) != set(self.comps_used):
            try:
                core.recompute_with_comps(new, self.active_comps, self.comps_used, self._comp_catalog(),
                                          self._star_aliases())
                recomputed = True
            except Exception as exc:
                self.log(f"⚠ Could not apply the chosen comps to the {which} points: {exc}. They keep the comps "
                         "they were measured with: open Use comps… (Output page) and press Apply.")   # F4 sweep
        self.observations = core.merge_nights([o for o in self.observations if o.night != night], new)
        info = self._night_info(night, create=True)
        # 2.3.0 review fix: what was changed on the set on screen follows to the set now shown: catalog magnitudes
        # typed in Use comps… (shifted by the same deltas, as set_catalog_mags does) and the night's planet-transit
        # flags (Variables campaign rule).
        old_cat = cats.get(which)
        if not recomputed and cat_now is not None and old_cat:
            pairs = {k: (old_cat[k], v) for k, v in cat_now.items()
                     if old_cat.get(k) is not None and v is not None and float(old_cat[k]) != float(v)}
            if pairs:
                try:
                    comps = info.get("comps") if isinstance(info, dict) else None
                    default = list(self.active_comps or (comps if isinstance(comps, list) and comps
                                                         else self.comps_used))
                    res = core.apply_catalog_mags(new, pairs, {}, default, self._star_aliases())
                    if res.get("changed"):
                        self.log(f"  The catalog magnitudes changed in Use comps… applied to the {which} points too "
                                 f"({res['changed']} points).")
                except Exception as exc:
                    self.log(f"⚠ Could not apply the changed catalog magnitudes to the {which} points: {exc}. "
                             "Open Use comps… (Output page) and press Apply to bring them in line.")   # F4 sweep
        if cat_now is not None:
            cats[which] = dict(cat_now)
        if info.get("planet_transits") and "transit_flagged" in info:
            try:
                self._set_transit_flags(night, bool(info["transit_flagged"]), quiet=True)
            except Exception:
                traceback.print_exc()
        if which == "stack":
            info["stack"] = {k: v for k, v in (sets.get("meta") or {}).items() if k != "mode"}
            # 2.4.0 fit-in F4 (nit left from 2.3.6): how many per-frame points the stacks stand for, kept with the
            # night, so a stacked night saved and loaded again counts its frames exactly as it did in the session
            # (the skipped-frames 10 % share; see App._night_frame_count)
            if sets.get("frame"):
                info["stack"]["frame_points"] = len(sets["frame"])
        else:
            info.pop("stack", None)
        self._refresh_period()
        if tp is not None and getattr(tp, "report", None) is None:
            cached = self._stack_fit_cache.get(which)
            try:
                on_screen = bool(getattr(self, "transit_page_on_screen", lambda: False)())
                # a set without a cached fit is fitted at once while the Transit fit page is on screen
                tp.refresh(shown=on_screen and cached is None)
                if cached is not None and cached[0] is not None and tp._signature() == cached[0] \
                        and tp.night.get() == night:
                    import transit_core as tc
                    tp.result, tp._fit_signature, tp.meta_for_files = cached[1], cached[0], cached[2]
                    tp._fill_table()
                    tp._count_text()
                    tp._notes_text(tc.cautions(tp.result["flags"], tp.result.get("verdict")))
                    tp.draw()
                    tp.prog_text.set("✔ Fit of the " + ("stacked" if which == "stack" else "per-frame")
                                     + " points (kept from before).")
            except Exception:
                traceback.print_exc()
        try:
            self.draw_output()
        except Exception:
            traceback.print_exc()
        self._stack_ui_update()
        if announce:
            self.log(self.results_use.get() + f" for {night}.")
        if self.series_path:   # 2.3.5 (#81): a held night is kept out by _write_series itself
            try:
                if self._write_series(self.series_path) is None and self._other_version_words():
                    self.status.set(self.status.get() + self._other_version_words())   # 2.4.0 (review S2)
            except OSError as exc:
                self.log(f"⚠ Could not auto-save the series: {exc}. The change is in the open series only: press "
                         "Save series (under the plot on the Output page).")   # 2.4.0 fit-in F4 (sheet sweep)

    def _stack_drop_after_remeasure(self, night, night_points):
        """2.3.0 review fix: Measure skipped frames added frames to the night's per-frame points: its stacks no longer
        match them and are dropped; the per-frame points (with the new frames) are the source of any new stacks."""
        if not hasattr(self, "_stack_row"):
            return
        had = self._stack_sets.pop(night, None)
        src = getattr(self, "_stack_source", None)
        if src and not src.get("scan") and src.get("night") == night:
            src["points"] = list(night_points)
        try:
            self._night_info(night, create=True).pop("stack", None)
        except Exception:
            pass
        self._stack_fit_cache = {}
        self.points_choice.set("frame")
        if had:
            self.log(f"Stacks of {night} dropped (they do not hold the frames just measured); press Stack to stack the "
                     "night again.")
        self._stack_ui_update()
        self._stack_refresh_line(fill_n=False)

    # ---- Discovery: the scan on the stacks -------------------------------------------------------------------
    def _stack_scan_done(self, result):
        """_scan_done: a per-frame scan becomes the source of stacks; a scan on stacks is kept beside it."""
        run = getattr(self, "_scan_stack_run", None)
        self._scan_stack_run = None
        if run is None:
            self._stack_after_scan(result)
            return
        self._stack_run_ctx = None
        result["stack"] = dict(run["summary"])
        self._stack_sets["scan"] = {"scan": True, "frame": run["src"]["scan"], "stack": result,
                                    "meta": run["summary"], "paths": list(run["paths"])}
        self.points_choice.set("stack")
        self._stack_ui_update()
        self.log(f"Field scan on the stacks ({stack_core.stack_words(run['summary'])}). Points: Per frame (on the "
                 "Stack row) shows the per-frame scan again.")   # Fable review P1b-8

    def _stack_test_paths(self):
        """The stacks, for Suggest…'s aperture test, while Points: Stacked is chosen; else None (the lights)."""
        src = self._stack_source_live() if hasattr(self, "_stack_row") else None
        if src and self.points_choice.get() == "stack" and self._stack_set_live(src["night"]):
            return list(self._stack_sets[src["night"]].get("paths") or []) or None
        return None

    def _stack_files_note(self, observations=None) -> list:
        """2.3.0 review fix: after a series is loaded, nights whose points are stacks whose files are no longer in
        the stacks cache (it keeps only the latest set) get one Log line. Nothing needs those files: the points, their
        values and the stacking record are in the series; the files would only be needed to measure the stacks
        again. Returns the lines logged."""
        obs = self.observations if observations is None else observations
        lines = []
        for night in sorted({o.night for o in obs}):
            meta = self.stack_meta(night)
            if not meta:
                continue
            paths = [o.path for o in obs if o.night == night and is_stack_path(getattr(o, "path", ""))]
            gone = sum(1 for p in paths if not os.path.isfile(p))
            if paths and gone:
                lines.append(f"{self.label_nights(night)}: the points are {stack_core.stack_words(meta)}; "
                             f"{gone} of the {len(paths)} stack files are no longer in SHOBS-P's cache (only the "
                             "latest stacks are kept). Nothing needs them: the points are in the series. To measure "
                             "the stacks again, run photometry on that night's frames and Stack.")
        for line in lines:
            self.log(line)
        return lines

    # ---- reports ---------------------------------------------------------------------------------------------
    def stack_report_note(self, points, lead: bool = True) -> str:
        """The AAVSO report notes part: '; points are stacks of 40 frames (effective exposure 30 s)' when the
        reported points are stacks (one note when the nights agree, else per night). ASCII, no commas."""
        nights = sorted({o.night for o in points or []})
        notes = {}
        for n in nights:
            text = stack_core.report_note(self.stack_meta(n))
            if text:
                notes[n] = text
        if not notes:
            return ""
        if len(set(notes.values())) == 1 and len(notes) == len(nights):
            body = next(iter(notes.values()))
        else:
            body = "; ".join(f"{n}: {t}" for n, t in notes.items())
        body = body.replace(",", ";").replace("|", ";")
        return ("; " if lead else "") + body
