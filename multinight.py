"""Multi-night transit analysis (2.2.19, GitHub #18).

Several nights of one planet fitted together: one transit shape (Rp/R*, a/R*, b and limb darkening; optionally
Rp/R* and limb darkening per filter) with each night's own mid-transit time and baseline (the same detrending
choices as the single-night fit, and the flip step where a night has one). Uncertainties from the same MCMC sampler
as the single-night fit (transit_core.run_mcmc). Then the timing: O − C of every epoch against the input ephemeris,
an optional typed one (e.g. Exoplanet Watch's) and the nights' own weighted least-squares linear ephemeris.

Sources: SHOBS-P/EXOTIC AAVSO exoplanet reports (#TYPE=EXOPLANET), SHOBS-P transit-fit CSVs (<stem>_transit_fit.csv),
and the fit shown on the Transit fit page. The fitting and timing functions use NumPy/SciPy only; the window
(MultiNightWindow, at the end) is opened from the Transit fit page's Multi-night… button.
"""
from __future__ import annotations

import shobs_data_link as data_link   # 2.4.0 step 9 (SHOBS-DATA M6)
import csv
import math
import time
import os
import re
import threading
import traceback

import numpy as np

import photometry_core as core
import fit_process  # 2.4.0 cleanup (#118)
import transit_core as tc

# ---- Model for the joint fit ------------------------------------------------------------------------------------
# 2.4.0 fit-in F3: every night's points go straight through transit_core.occultation (the exact analytic model).
# Before that the joint fit interpolated the model on a grid of 126 separations per evaluation (about 1.3e-6 in
# flux off the exact curve for Rp/R* 0.12), because the exact model was slow; it no longer is.
MIN_POINTS = 20
OUTLIER_SIGMA = 3.0
DEFAULT_STEPS = 1500
MCMC_STEPS_PER_PARAM = 150   # 2.4.0 (Fable P2-5): the joint MCMC runs at least this many steps per free parameter
MCMC_TAU_FACTOR = 50         # ... and says so when the chain is shorter than this many autocorrelation times
MCMC_MAX_STEPS = 8000        # independent review R2-2: ... but never more than Thorough's 8,000
MCMC_KEEP_SAMPLES = 100_000  # ... and the stored chain is thinned to about this many samples before it is kept
# independent review R2-2/R2-14: the Multi-night window's menu (the joint fit raises a short choice by itself)
MN_MCMC_CHOICES = {"Quick (≥1,500 steps)": 1500, "Standard (≥3,000 steps)": 3000, "Thorough (8,000 steps)": 8000}


def norm_name(name) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name or "").lower())


# ---- Loading nights ---------------------------------------------------------------------------------------------
class NightError(ValueError):
    pass


FIT_CSV_NAME = re.compile(r"^(?P<planet>.+?)_(?P<filter>[^_]+)_(?P<date>\d{1,2}-[A-Za-z]{3}-\d{4})_SHOBS-P_transit_fit"
                          r"(?:_\d+)?\.csv$", re.I)


def to_bjd_tdb(t, date_type: str, radec=None, lat=None, lon=None):
    """(times in BJD_TDB, note) from a file's time system. Reuses the single-night page's rules (transit_ui
    _report_time_system): HJD_UTC + 69.184 s (TDB − UTC; the helio/bary difference is a few seconds); JD_UTC needs
    the star's RA/Dec (Astropy's conversion with the file's site when given, else the low-precision approximation, good
    to a few seconds). Raises NightError when the conversion is impossible, so a night is never fitted in the wrong
    time system."""
    t = np.asarray(t, dtype=float)
    dt = str(date_type or "").strip().upper().replace(" ", "_")
    if not dt or dt.startswith("BJD"):
        return t, ""
    if dt.startswith("HJD"):
        # Fable P2-12: 69.184 s is TT − UTC since 2017; before then it was 1–5 s less (fewer leap seconds), inside
        # the "few seconds" the note gives
        return t + 69.184 / 86400.0, "HJD_UTC moved to BJD_TDB (+69.184 s; good to a few seconds)"
    if dt.startswith("JD"):
        if radec is None:
            raise NightError(JD_UTC_NO_RADEC + ", then add the file again")
        out = None
        if lat is not None and lon is not None:
            try:
                out = np.asarray(core.convert_times(t, "BJD_TDB", radec[0], radec[1], lat, lon), dtype=float)
            except Exception:
                out = None
        if out is None:
            out = t + np.asarray(tc.bjd_minus_jd_days(t, radec[0], radec[1]), dtype=float)
            return out, "JD_UTC converted to BJD_TDB (approximate, good to a few seconds: no site in the file)"
        return out, "JD_UTC converted to BJD_TDB"
    raise NightError(f"times are {dt}, which SHOBS-P does not convert (it reads BJD_TDB, HJD_UTC and JD_UTC): save "
                     "the report with one of those")   # 2.4.0 fit-in F4 (sheet sweep): what to do


def _float(v):
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _finish_night(n: dict) -> dict:
    t = np.asarray(n["t"], dtype=float)
    flux = np.asarray(n["flux"], dtype=float)
    err = np.asarray(n["err"], dtype=float)
    am = n.get("airmass")
    am = np.asarray(am, dtype=float) if am is not None else None
    raw = n.get("err_raw")
    raw = np.asarray(raw, dtype=float) if raw is not None and len(raw) == len(err) else None
    ok = np.isfinite(t) & np.isfinite(flux) & np.isfinite(err) & (err > 0)
    if raw is not None:
        ok &= np.isfinite(raw) & (raw > 0)
    t, flux, err = t[ok], flux[ok], err[ok]
    raw = raw[ok] if raw is not None else None
    am = am[ok] if am is not None and len(am) == len(ok) else None
    if am is not None and not (np.isfinite(am).all() and np.ptp(am) > 1e-4):
        am = None
    order = np.argsort(t)
    n.update(t=t[order], flux=flux[order], err=err[order], airmass=am[order] if am is not None else None,
             err_raw=raw[order] if raw is not None else None)
    if len(t):
        med = float(np.median(n["flux"]))
        if med > 0:
            n["flux"], n["err"] = n["flux"] / med, n["err"] / med
            if n["err_raw"] is not None:
                n["err_raw"] = n["err_raw"] / med
    n.setdefault("notes", [])
    # 2.2.20 (#45): no "info" note for a missing airmass any more: check_nights says it (⚠) when the other nights
    # have airmass, since only then does it change the fit.
    return n


# 2.2.20 (#45): a night without airmass among nights with it (and airmass detrending on).
# 2.4.0 fit-in F3 (x094/x095, x108/x111): one wording each
NOT_FIT_CSV = "not a SHOBS-P transit-fit CSV (it needs time, rel_flux and rel_flux_err columns)"
JD_UTC_NO_RADEC = ("times are JD_UTC and the star's RA/Dec is not known, so they cannot be put on BJD_TDB: look the "
                   "planet up on the Input page (or in this window)")
# 2.4.0 fit-in F4 (m655, m677, m701; John 26 Nov): a night without airmass is simply fitted against time. Auto picks
# its baseline among none, a time slope and a time curve by BIC, exactly as the Transit fit page does for such a
# night, so there is nothing for the user to do: a plain status, ONE plain note, no ⚠ and no button.
NO_AIRMASS_STATUS = "no airmass in the file: baseline fitted against time"
PER_FILTER_LABEL = "Depth and limb darkening per filter"
FIT_NIGHTS_FIRST = "Fit the nights first (Fit nights)."
# 2.4.0 step 9d (#127, beta, Joanna): the nights, detrending or depth-per-filter choice changed after the last fit
STALE_FIT = ("Out of date: the nights, the fit options or the planet's values changed since this fit. Press Fit nights "
             "to update the results.")
STALE_SAVE = "The results are out of date (the nights, fit options or planet's values changed): press Fit nights first."


# the planet keys the joint fit reads (joint_fit, transit_core.prepare_priors, lsq_fit's starting values, the limb-
# darkening guess); T0 is not one (it only places the O − C and a starting guess). Fable 9d round 2: exactly these.
_FIT_PLANET_KEYS = ("period", "k", "depth", "a_rs", "a_rs_err", "a_rs_derived", "b", "b_err", "b_assumed", "t14",
                    "teff", "saved_priors")


def _night_checksum(n: dict) -> tuple:
    """2.4.0 step 9d (Fable): the night's data themselves (the same file name and point count can hold new data: a
    refit on the Transit fit page, a file saved again)."""
    def _f(key):
        v = n.get(key)
        if v is None:
            return None
        try:
            a = np.asarray(v, dtype=float)
            if not a.size:
                return None
            a = np.nan_to_num(a.ravel(), nan=0.0, posinf=0.0, neginf=0.0)   # (Fable r2: NaN never equals itself)
            return (round(float(a[0]), 9), round(float(a[-1]), 9), round(float(np.sum(a)), 9))
        except Exception:
            return None
    return (_f("t"), _f("flux"), _f("err"))


def fit_inputs_sig(nights: list, detrend_key, per_filter: bool, planet: dict | None = None) -> tuple:
    """2.4.0 step 9d (#127): what a joint fit depends on, to tell whether the shown fit still matches the window: the
    nights in use (file, night, number of points and a checksum of the data), the detrend choice, depth-per-filter
    and the planet values the fit reads (a lookup that changes P or a/R*). The ephemeris T0s are not in it: changing
    them only re-reads the same fit (O − C), it never needs a refit."""
    def _n(n):
        t = n.get("t")
        return 0 if t is None else len(t)
    use = sorted((str(n.get("source", "")), str(n.get("label") or (night_label(n) if _n(n) else "")), _n(n),
                  _night_checksum(n)) for n in nights if n.get("use"))
    pl = []
    for key in _FIT_PLANET_KEYS:
        v = (planet or {}).get(key)
        if v is None or isinstance(v, bool):
            pl.append((key, v))
            continue
        try:
            pl.append((key, round(float(v), 12)))
        except (TypeError, ValueError):
            pl.append((key, repr(sorted(v.items())) if isinstance(v, dict) else str(v)))
    return (tuple(use), str(detrend_key), bool(per_filter), tuple(pl))


def no_airmass_note(labels, mode: str | None = tc.DETREND_AUTO) -> str:
    """The one plain note for every night without airmass among nights with it (the window's line under the table
    and the summary). mode: "auto", a transit_core.DETREND_CHOICES key, or None (the two flags of before 2.4.0)."""
    one = len(labels) == 1
    its = "its" if one else "their"
    if mode == tc.DETREND_AUTO:
        how = (f"{its} baseline is fitted against time instead (Auto picks none, a time slope or a time curve "
               f"for {'it' if one else 'each'}, as the Transit fit page does)")
    elif mode is None:
        how = f"{its} baseline has no airmass term"
    else:
        how = f"{its} baseline gets a time slope in place of the airmass term"
    return f"No airmass in the file for {', '.join(labels)}: {how}."


def mixed_filter_note(nights, per_filter: bool) -> str:
    """2.4.0 fit-in F4 (m660): the one plain note for nights in more than one filter; '' with one filter."""
    f = known_filters(nights)
    if len(f) < 2:
        return ""
    if per_filter:
        return (f"Nights in {len(f)} filters ({', '.join(f)}): each filter gets its own depth and limb darkening; "
                f"a/R*, b and the timing are shared. Untick “{PER_FILTER_LABEL}” for one depth for all.")
    return (f"Nights in {len(f)} filters ({', '.join(f)}) are fitted with one depth and one limb darkening, as "
            f"chosen. Tick “{PER_FILTER_LABEL}” to give each filter its own.")


def mixed_airmass(nights: list, detrend_airmass: bool = True) -> list:
    """2.2.20 (#45): the nights in use that have no airmass while other nights in use do (with airmass detrending on):
    their baseline cannot follow airmass while the others' does, so their Tc may shift. [] when all nights are fitted
    the same way."""
    if not detrend_airmass:
        return []
    use = [n for n in nights if n.get("use")]
    without = [n for n in use if n.get("airmass") is None]
    return without if without and len(without) < len(use) else []


def load_report(path: str, radec=None) -> dict:
    """A night from an AAVSO exoplanet report (SHOBS-P or EXOTIC)."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        rep = tc.parse_exoplanet_report(fh.read())
    h = rep["header"]
    t_old = np.asarray(rep["t"], dtype=float)
    try:
        t, note = to_bjd_tdb(t_old, h.get("DATE_TYPE", ""), radec, _float(h.get("OBSLAT")), _float(h.get("OBSLON")))
    except NightError as exc:
        # review (#18): the planet still comes from the header, so the window can look it up and load this again
        exc.planet, exc.host = h.get("EXOPLANET_NAME", ""), h.get("STAR_NAME", "")
        raise
    shift = float(np.nanmedian(t - t_old)) if len(t) else 0.0
    rplanet = tc.planet_from_report(rep)
    if rplanet.get("t0") and shift:
        rplanet["t0"] = rplanet["t0"] + shift      # review (#18): the report's own T0 moves with its times
    single = rep["results"].get("Tc")
    flip = tc.report_flip_time(h)
    # 2.4.0 (Fable P2-1): a SHOBS-P report's ERR is the measured error x S (its NOTES say S); step 1's detrend and
    # flip-step choices are made on the measured errors, as the Transit fit page made them
    err_raw = None
    S = tc.report_error_scale(h)
    if S:
        err_raw = np.asarray(rep["err"], dtype=float) / S
    night = {"kind": "report", "path": path, "source": os.path.basename(path), "planet": h.get("EXOPLANET_NAME", ""),
             "host": h.get("STAR_NAME", ""), "filter": h.get("FILTER", "") or "CV", "obsdate": h.get("OBSDATE", ""),
             "software": h.get("SOFTWARE", ""), "t": t, "flux": rep["flux"], "err": rep["err"], "err_raw": err_raw,
             # 2.4.0 close-out (Multi-night pass, 7 Dec): who took it and how, to know one observation reduced twice
             "obscode": str(h.get("OBSCODE", "") or "").strip().upper(),
             "exptime": _float(h.get("EXPOSURE_TIME")), "binning": str(h.get("BINNING", "") or "").strip().lower(),
             "airmass": rep["airmass"], "t_flip": (flip + shift) if flip is not None else None,
             "single_tc": ((single[0] + shift, single[1]) if single and single[0] is not None else None),
             "time_note": note, "report_planet": rplanet, "notes": []}
    if "NO TRANSIT MEASURED" in str(h.get("NOTES", "")).upper():
        night.update(user_off=True, off_reason="its single-night fit found no transit")
    return _finish_night(night)


def load_fit_csv(path: str, radec=None) -> dict:
    """A night from a SHOBS-P transit-fit CSV (time, rel_flux, rel_flux_err, model, residual, flag). Trimmed rows
    (no error; never fitted) stay out; frames put back from a flag keep their (doubled) errors."""
    comments, rows, head = [], [], None
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as fh:
        for row in csv.reader(fh):
            if not row or not any(c.strip() for c in row):
                continue
            if row[0].lstrip().startswith("#"):
                comments.append(",".join(row))
                continue
            if head is None:
                head = [c.strip() for c in row]
                continue
            rows.append(row)
    if head is None or len(head) < 3:
        raise NightError(NOT_FIT_CSV)
    low = [c.lower() for c in head]
    if "rel_flux" not in low or "rel_flux_err" not in low:
        raise NightError(NOT_FIT_CSV)
    i_t, i_f, i_e = 0, low.index("rel_flux"), low.index("rel_flux_err")
    i_flag = low.index("flag") if "flag" in low else None
    # 2.2.20 (#45): CSVs from 2.2.20 on carry airmass and the flip segment (older ones: neither)
    i_am = low.index("airmass") if "airmass" in low else None
    i_seg = low.index("segment") if "segment" in low else None
    # 2.4.0 (Fable P2-1): the measured errors (rel_flux_err_raw, 2.3.x on) for step 1's choices
    i_raw = low.index("rel_flux_err_raw") if "rel_flux_err_raw" in low else None
    t, f, e, a, after = [], [], [], [], []
    raw_e = []
    for row in rows:
        if i_flag is not None and len(row) > i_flag and "trimmed" in row[i_flag]:
            continue
        vals = [_float(row[i]) if len(row) > i else None for i in (i_t, i_f, i_e)]
        if None in vals:
            continue
        t.append(vals[0]); f.append(vals[1]); e.append(vals[2])
        rv = _float(row[i_raw]) if i_raw is not None and len(row) > i_raw else None
        raw_e.append(rv if rv is not None else np.nan)
        av = _float(row[i_am]) if i_am is not None and len(row) > i_am else None
        a.append(av if av is not None else np.nan)
        after.append(i_seg is not None and len(row) > i_seg and row[i_seg].strip().lower() == "after flip")
    if not t:
        raise NightError("the CSV has no fitted rows (every row is trimmed or has no error): save the fit CSV again "
                         "from the Transit fit page")   # 2.4.0 fit-in F4 (sheet sweep): what to do
    t_old = np.asarray(t)
    tcol = head[0].strip().upper()
    t_new, note = to_bjd_tdb(t_old, tcol if tcol in ("BJD_TDB", "JD_UTC", "HJD_UTC") else "BJD_TDB", radec)
    shift = float(np.median(t_new - t_old))
    planet = filt = date = ""
    single = None
    verdict = ""
    t_flip = None
    for c in comments:
        m = re.search(r"Transit fit: planet ([^;]*);\s*filter ([^;]*);\s*Tc ([0-9.]+) \+/- ([0-9.]+)", c)
        if m:
            planet, filt = m.group(1).strip(), m.group(2).strip()
            single = (float(m.group(3)) + shift, float(m.group(4)))
            v = re.search(r"verdict (\w+)", c)
            verdict = v.group(1) if v else ""
        m = re.search(r"Meridian flip at (?:BJD_TDB|JD_UTC|HJD_UTC)\s+([0-9.]+)", c)
        if m:
            t_flip = float(m.group(1)) + shift
    aft = np.asarray(after, dtype=bool)
    if t_flip is None and aft.any() and (~aft).any():
        t_flip = 0.5 * (float(t_new[~aft].max()) + float(t_new[aft].min()))
    am = np.asarray(a, dtype=float)
    am = am if np.isfinite(am).all() else None
    m = FIT_CSV_NAME.match(os.path.basename(path))
    if m:
        planet = planet or m.group("planet")
        filt = filt if filt and filt != "unknown" else m.group("filter")
        date = m.group("date").upper()
    err_raw = None
    if i_raw is not None and np.isfinite(raw_e).all():
        err_raw = np.asarray(raw_e, dtype=float)
    else:
        for c in comments:
            m_s = re.search(r"rel_flux_err_raw x S \(S = [^=]*= ([0-9.]+)", c)
            if m_s:
                try:
                    S = float(m_s.group(1))
                    if S > 0:
                        err_raw = np.asarray(e, dtype=float) / S
                except ValueError:
                    pass
                break
    night = {"kind": "csv", "path": path, "source": os.path.basename(path), "planet": planet, "host": "",
             "filter": filt or "", "obsdate": date, "software": "SHOBS-P", "t": t_new, "flux": f, "err": e,
             "err_raw": err_raw,
             "airmass": am, "t_flip": t_flip, "single_tc": single, "single_from": "the CSV" if single else "",
             "time_note": note, "notes": []}
    if verdict == "none":
        night.update(user_off=True, off_reason="its single-night fit found no transit")
    return _finish_night(night)


def load_night(path: str, radec=None) -> dict:
    """A report (.txt) or a fit CSV (.csv), by content."""
    if path.lower().endswith(".csv"):
        return load_fit_csv(path, radec)
    try:
        return load_report(path, radec)
    except NightError:
        raise
    except ValueError as exc:
        raise NightError(str(exc)) from exc


def night_from_result(result: dict, meta: dict | None = None, label: str = "current fit") -> dict:
    """The night of the fit shown on the Transit fit page (its points, the fit's scaled errors, airmass and flip)."""
    r = result
    meta = meta or {}
    flip = r.get("flip") or {}
    am = np.asarray(r.get("airmass"), dtype=float) if r.get("airmass") is not None else None
    night = {"kind": "current", "path": "", "source": label, "planet": (r.get("planet") or {}).get("name", ""),
             "host": (r.get("planet") or {}).get("host", ""), "filter": meta.get("filter") or "",
             "obsdate": meta.get("obsdate", ""), "software": "SHOBS-P", "t": np.asarray(r["t"], dtype=float),
             "flux": np.asarray(r["flux"], dtype=float), "err": np.asarray(r.get("err_scaled", r["err"]), dtype=float),
             "err_raw": np.asarray(r["err"], dtype=float),   # Fable P2-1: the measured errors, for step 1's choices
             # 2.3.0 (#8): the flip time also when the night's BIC test left the step out (the joint fit tests it again)
             "airmass": am, "t_flip": flip.get("t_flip") or (r.get("flip_test") or {}).get("t_flip"),
             "single_tc": tuple(r["summary"]["tc"]) if "tc" in (r.get("summary") or {}) else None, "time_note": "",
             "notes": [],
             # 2.4.0 close-out: who took it and how (the words of a second reduction's status)
             "obscode": str(meta.get("obscode") or "").strip().upper(), "exptime": _float(meta.get("exposure")),
             "binning": str(meta.get("binning") or "").strip().lower()}
    return _finish_night(night)


def night_label(n: dict) -> str:
    """'15-OCT-2026' (or the first point's UT date) for tables, plots and files."""
    if n.get("obsdate"):
        return str(n["obsdate"])
    if len(n.get("t", [])):
        # review (#18): the reports' convention: the UT date of the first point
        from datetime import datetime, timezone
        return datetime.fromtimestamp((float(n["t"][0]) - 2440587.5) * 86400.0, tz=timezone.utc).strftime(
            "%d-%b-%Y").upper()
    return n.get("source", "")


def check_nights(nights: list, planet_name: str, eph: dict | None = None, detrend_airmass: bool = True,
                 per_filter: bool = False) -> None:
    """Sets each night's "use" and "status" (level, text): ✖ another planet, the same night twice, too few points or
    no predicted transit in the data (left out). Nights the user left out by hand ("user_off") stay out.
    2.4.0 fit-in F4 (m655, m660): a filter other than most nights' and a night with no airmass among nights with it
    are plain words in the status (they were ⚠): the fit handles both by itself (per_filter; see mixed_airmass)."""
    want = norm_name(planet_name)
    kept = []
    for n in nights:
        n["status"], n["use"] = ("ok", "✔ ready"), True
        n["twin_of"] = ""          # set again below when it overlaps a night kept before it
        if n.get("error"):
            n["status"], n["use"] = ("bad", "✖ " + n["error"]), False
            continue
        if want and n.get("planet") and norm_name(n["planet"]) != want:
            n["status"], n["use"] = ("off", f"another planet ({n['planet']}), left out"), False
            continue
        if len(n["t"]) < MIN_POINTS:
            n["status"], n["use"] = ("bad", f"✖ only {len(n['t'])} points (needs {MIN_POINTS})"), False
            continue
        lo, hi = float(n["t"].min()), float(n["t"].max())
        # 2.4.0 (Fable P2-9): overlapping in time is the same night only when it is the same data (the same file,
        # or the same points: a fit CSV and the report of one fit, a series night and its own file); a second
        # observer's or a second filter's data of the same transit is fitted too, each with its own Tc
        over = [k for k in kept if not (hi < k["t"].min() or lo > k["t"].max())]
        dup = next((k for k in over if same_data(n, k)), None)
        if dup is not None:
            n["status"], n["use"] = ("off", f"same night as {dup['source']}, left out"), False
            continue
        twin = next((k for k in over if same_observation(n, k)), None)
        n["twin_of"] = twin["source"] if twin is not None else ""
        if twin is None:
            n["twin_on"] = False   # Fable close-out review M2: never a stale put-back once it is no longer a twin
        if twin is not None and not n.get("twin_on") and not n.get("user_off"):
            n["status"], n["use"] = ("off", f"— the same observation as {twin['source']} ({_twin_words(n)}), reduced "
                                            "again: left out so the transit counts once (Leave out / put back "
                                            "includes it)"), False
            continue
        if twin is not None and n.get("twin_on"):
            n["same_transit"] = (f"the same observation as {twin['source']}, reduced again, put back by you: this "
                                 "transit counts twice in the timing")
        else:
            n["same_transit"] = (f"the same transit as {over[0]['source']} ({_same_transit_words(n, over[0])}); "
                                 "both are fitted, each with its own Tc") if over else ""
        if eph and eph.get("t0") and eph.get("period"):
            chk = tc.transit_window_check(lo, hi, {"t0": eph["t0"], "t0_err": eph.get("t0_err"),
                                                   "period": eph["period"], "period_err": eph.get("period_err"),
                                                   "t14": eph.get("t14")})
            if chk is not None and not chk["overlap"]:
                n["status"], n["use"] = ("bad", "✖ no transit predicted during these data, left out"), False
                continue
        if n.get("user_off"):
            why = n.get("off_reason")
            n["status"], n["use"] = ("off", f"— left out: {why} (Leave out / put back includes it)" if why else
                                     "— left out by you"), False
            continue
        if any(lvl == "info" for lvl, _t in n.get("notes", [])) or n.get("time_note") or n.get("same_transit"):
            # 2.3.6 (#79 smaller bugs): brackets, so a night with a time note keeps its info notes too
            n["status"] = ("ok", "✔ ready (" + "; ".join(([n["time_note"]] if n.get("time_note") else [])
                                                         + [t for lvl, t in n.get("notes", []) if lvl == "info"]
                                                         + ([n["same_transit"]] if n.get("same_transit") else []))
                           + ")")
        kept.append(n)
    # review (#18): the filter most of the nights in use have (left-out nights do not count)
    # 2.2.20: a night whose filter is not known (an older fit CSV) neither votes nor counts as another filter
    filters = [str(n.get("filter") or "").upper() for n in kept if str(n.get("filter") or "").strip()]
    main_filter = max(sorted(set(filters)), key=filters.count) if filters else ""
    for n in kept:
        if main_filter and str(n.get("filter") or "").strip() and str(n.get("filter") or "").upper() != main_filter:
            words = (f"filter {n.get('filter') or '?'}: its own depth and limb darkening" if per_filter else
                     f"filter {n.get('filter') or '?'}, most nights {main_filter}: one depth for all, as chosen")
            n["status"] = ("ok", _ready_with(n["status"][1], words))
    for n in mixed_airmass(kept, detrend_airmass):
        n["status"] = ("ok", _ready_with(n["status"][1], NO_AIRMASS_STATUS))


def _nearest_within(ta: np.ndarray, tb: np.ndarray, tol: float):
    """independent review R2-15: for each time in ta, the index of the nearest time in tb and whether it is within
    tol (searchsorted on sorted tb: no len(ta) x len(tb) matrix)."""
    order = np.argsort(tb)
    sb = tb[order]
    i = np.clip(np.searchsorted(sb, ta), 1, max(len(sb) - 1, 1))
    lo = sb[i - 1] if len(sb) > 1 else sb[np.zeros(len(ta), int)]
    hi = sb[np.minimum(i, len(sb) - 1)]
    pick = np.where(np.abs(ta - lo) <= np.abs(hi - ta), i - 1, np.minimum(i, len(sb) - 1))
    if len(sb) == 1:
        pick = np.zeros(len(ta), int)
    near = np.abs(ta - sb[pick]) <= tol
    return order[pick], near


def same_data(a: dict, b: dict) -> bool:
    """2.4.0 (Fable P2-9): two nights hold the same data: the same file, or 90 % of the smaller one's points at the
    other's times (within a quarter of the cadence). Overlap in time alone no longer counts as the same night.
    Independent review R2-4: matching times are not enough: the filter must be the same (a one-shot-color camera's
    channels share their time stamps) and the fluxes must agree (median |difference| under half the median error):
    two observers on one cadence, or two channels of the same frames, are both fitted."""
    if a.get("path") and a.get("path") == b.get("path"):
        return True
    fa, fb = str(a.get("filter") or "").strip().upper(), str(b.get("filter") or "").strip().upper()
    if fa and fb and fa != fb:
        return False
    ta, tb = np.asarray(a.get("t"), dtype=float), np.asarray(b.get("t"), dtype=float)
    if not len(ta) or not len(tb):
        return False
    small, big = (a, b) if len(ta) <= len(tb) else (b, a)
    ta, tb = np.asarray(small.get("t"), dtype=float), np.asarray(big.get("t"), dtype=float)
    cad = [float(np.median(np.diff(np.sort(x)))) for x in (ta, tb) if len(x) > 2]
    tol = max(2.0 / 86400.0, 0.25 * min(cad)) if cad else 2.0 / 86400.0   # mid-exposure conventions differ a little
    idx, near = _nearest_within(ta, tb, tol)
    if float(near.mean()) < 0.9:
        return False
    try:
        fs, fbig = np.asarray(small.get("flux"), float), np.asarray(big.get("flux"), float)
        es, ebig = np.asarray(small.get("err"), float), np.asarray(big.get("err"), float)
        if len(fs) == len(ta) and len(fbig) == len(tb):
            # each night's flux to its own median, so two normalizations of the same data still agree
            ds = fs[near] / np.nanmedian(fs) - fbig[idx[near]] / np.nanmedian(fbig)
            err = np.nanmedian(np.concatenate([es[near] / abs(np.nanmedian(fs)),
                                               ebig[idx[near]] / abs(np.nanmedian(fbig))])) \
                if len(es) == len(ta) and len(ebig) == len(tb) else np.nan
            # the same data agree point by point up to at most a smooth trend (a detrended copy); other data carry
            # their own noise: the point-to-point jitter of the difference shows which
            dd = np.diff(ds[np.isfinite(ds)])
            if np.isfinite(err) and err > 0 and len(dd) >= 5:
                jitter = 1.4826 * float(np.median(np.abs(dd - np.median(dd)))) / math.sqrt(2.0)
                if jitter > 0.3 * err:
                    return False   # other fluxes at the same times: other data
    except (TypeError, ValueError):
        pass
    return True


TWIN_MIN_SHARE = 0.8      # of the smaller night's points on the other's frame times
TWIN_TOL_S = 3.0          # seconds, after the two files' common offset (start vs mid-exposure) is taken out


def same_observation(a: dict, b: dict) -> bool:
    """2.4.0 close-out (Multi-night pass, 7 Dec 2026: an EXOTIC report and a SHOBS-P report of Joanna's HAT-P-32 b
    MOBS night of 17-18 Nov, 63 of 68 points on the other's frame times within 3 s at a 180 s cadence): two nights
    that are not the same data (same_data: other comps, other software, other frames left out) but whose time stamps
    are the same frames are one observation reduced twice; fitting both would count one transit twice in the timing.
    Known by the frame times (Fable close-out review M1), so it holds for any kind of night (the Transit fit page's,
    a fit CSV, a series night, a report) and for two observers' reductions of the same shared frames
    (MicroObservatory) under other codes. The tolerance is TWIN_TOL_S, or a tenth of the cadence when that is smaller
    (verify V1: at a few seconds' cadence any two clocks land within 3 s of some frame). A common offset of up to half
    an exposure (one file stamps the start, the other the middle) is allowed when a night says its exposure, unless
    that would reach a whole half-cadence (then no offset at all), and not between two different observer codes
    (another observer's telescope with a like cadence: verify V2). Two setups of one observer code with the same
    regular cadence and stamps within the tolerance can still look alike: the status says why, and Leave out / put
    back puts it back. Filters must agree when both are known (a color camera's channels share their stamps); a fit
    CSV that names no filter is compared on its times alone. A reduction binned in time is not caught."""
    fa, fb = str(a.get("filter") or "").strip().upper(), str(b.get("filter") or "").strip().upper()
    if fa and fb and fa != fb:
        return False
    ea, eb = a.get("exptime"), b.get("exptime")
    if ea is not None and eb is not None and float(ea) > 0 and float(eb) > 0 and abs(float(ea) - float(eb)) > 0.5:
        return False                                   # verify V5: other exposures are other frames
    ta, tb = np.asarray(a.get("t"), dtype=float), np.asarray(b.get("t"), dtype=float)
    ta, tb = ta[np.isfinite(ta)], tb[np.isfinite(tb)]
    if len(ta) < 10 or len(tb) < 10:
        return False
    small, big = (np.sort(ta), np.sort(tb)) if len(ta) <= len(tb) else (np.sort(tb), np.sort(ta))
    cad_s = float(np.median(np.diff(big))) * 86400.0 if len(big) > 2 else 0.0
    if cad_s <= 0:
        return False
    tol = min(TWIN_TOL_S, 0.1 * cad_s)
    j = np.clip(np.searchsorted(big, small), 1, len(big) - 1)
    near = np.where(np.abs(big[j - 1] - small) <= np.abs(big[j] - small), big[j - 1], big[j])
    dt = (small - near) * 86400.0
    off = float(np.median(dt))
    exps = [float(x) for x in (ea, eb) if x is not None and float(x) > 0]
    max_off = (0.5 * max(exps) if exps else 0.0) + tol
    if max_off >= 0.45 * cad_s:
        max_off = tol                                  # an offset could be any frame's: none allowed
    oa, ob = str(a.get("obscode") or "").strip().upper(), str(b.get("obscode") or "").strip().upper()
    if oa and ob and oa != ob:
        max_off = tol                                  # two observers: only stamps that agree (shared frames)
    if abs(off) > max_off:
        return False
    return float(np.mean(np.abs(dt - off) <= tol)) >= TWIN_MIN_SHARE


def _twin_words(n: dict) -> str:
    """What the two have in common, as far as the night says: always the frame times."""
    bits = ["the same frame times"]
    if n.get("obscode"):
        bits.append(f"observer {n['obscode']}")
    if n.get("filter"):
        bits.append(str(n["filter"]))
    if n.get("exptime") is not None:
        bits.append(f"{float(n['exptime']):g} s")
    return ", ".join(bits)


def _same_transit_words(n: dict, k: dict) -> str:
    """Which kind of other data of the same transit: said only as far as the files tell (Multi-night pass, 7 Dec)."""
    oa, ob = str(n.get("obscode") or "").upper(), str(k.get("obscode") or "").upper()
    fa, fb = str(n.get("filter") or "").upper(), str(k.get("filter") or "").upper()
    kinds = []
    if oa and ob and oa != ob:
        kinds.append("another observer")
    if fa and fb and fa != fb:
        kinds.append("another filter")
    return " and ".join(kinds) if kinds else "other data"


def _ready_with(status: str, words: str) -> str:
    """'✔ ready (a; b)': one more plain remark in a ready night's status."""
    if status.endswith(")") and " (" in status:
        return status[:-1] + "; " + words + ")"
    return status + " (" + words + ")"


# ---- Joint model ------------------------------------------------------------------------------------------------
class JointProblem:
    """Several nights, one shape. Parameters: a_rs, b, and per filter group k, q1, q2 (Kipping); per night tc
    (days from that night's t_ref), c0, c_am, c_t, c_t2 and the flip step, as in transit_core.TransitProblem.
    Gaussian priors on a_rs and b (from the planet, as the single-night fit) and on u1, u2 per group (sigma
    ld_sigma). 2.4.0 fit-in F4 (#103 for Multi-night): night_detrend, one (airmass, time slope, time curve) per
    night, gives each night its own baseline terms (the time curve c_t2 is quadratic in time and always comes with
    its slope; nothing above quadratic); without it every night gets detrend_airmass / detrend_time as before."""

    def __init__(self, nights: list, period: float, priors: dict, ld_priors: dict, groups: list, start: dict,
                 detrend_airmass: bool = True, detrend_time: bool = False, night_detrend=None):
        self.period = float(period)
        self.priors = dict(priors)
        self.ld_priors = dict(ld_priors)
        self.groups = list(groups)
        self.nights = []
        names = ["a_rs", "b"]
        for g in self.groups:
            names += [f"k:{g}", f"q1:{g}", f"q2:{g}"]
        for j, n in enumerate(nights):
            t_ref = float(math.floor(n["t"].min()))
            t = n["t"] - t_ref
            am = n.get("airmass")
            fa, ft, fq = (night_detrend[j] if night_detrend is not None else (detrend_airmass, detrend_time, False))
            has_am = am is not None and bool(fa)
            amc = (am - float(np.mean(am))) if has_am else np.zeros_like(t)
            t_flip = n.get("t_flip")
            after = None
            # 2.2.20 (review): the flip step is fitted only when the single-night fit fits one (transit_core
            # FLIP_STEP_ENABLED, off since 2.2.13), so a night's joint Tc is made the same way as its single-night Tc.
            # 2.3.0 (#8): and only on a night whose own BIC test kept it (joint_fit sets "flip_step" False otherwise).
            if (tc.FLIP_STEP_ENABLED and t_flip is not None and n.get("flip_step") is not False
                    and (n["t"] < t_flip).any() and (n["t"] >= t_flip).any()):
                after = (n["t"] >= t_flip).astype(float)
            d = {"t": t, "t_ref": t_ref, "flux": n["flux"], "err": n["err"].copy(), "am": amc,
                 "t_mid": float(np.mean(t)), "after": after, "group": n.get("group", self.groups[0])}
            names += [f"tc:{j}", f"c0:{j}"]
            if has_am:
                names.append(f"c_am:{j}")
            if ft:
                names.append(f"c_t:{j}")
            if ft and fq:
                names.append(f"c_t2:{j}")
            if after is not None:
                names.append(f"step:{j}")
            d["detrend"] = (bool(has_am), bool(ft), bool(ft and fq))
            self.nights.append(d)
        self.free = names
        self.index = {nm: i for i, nm in enumerate(names)}
        self.start = np.array([float(start.get(nm, 0.0)) for nm in names])
        self._ig = {g: (self.index[f"k:{g}"], self.index[f"q1:{g}"], self.index[f"q2:{g}"]) for g in self.groups}
        self._in = []
        for j, d in enumerate(self.nights):
            # c_t2 last, so the first five keep their places (tc, c0, c_am, c_t, step)
            self._in.append(tuple(self.index.get(f"{p}:{j}") for p in ("tc", "c0", "c_am", "c_t", "step", "c_t2")))

    def full(self, x) -> dict:
        return {nm: float(v) for nm, v in zip(self.free, x)}

    def set_errors(self, scales):
        for d, s in zip(self.nights, scales):
            d["err"] = d["err"] * float(s)

    def _shape(self, x):
        out = {}
        for g, (ik, i1, i2) in self._ig.items():
            u1, u2 = tc.kipping_to_u(x[i1], x[i2])
            # one call of the exact model for all of the group's nights together (much cheaper than one per night)
            js = [j for j, d in enumerate(self.nights) if d["group"] == g]
            z = [tc.separation(self.nights[j]["t"], x[self._in[j][0]], self.period, x[0], x[1]) for j in js]
            occ = np.split(tc.occultation(np.concatenate(z), x[ik], u1, u2), np.cumsum([len(v) for v in z])[:-1])
            out[g] = (x[ik], u1, u2, dict(zip(js, occ)))
        return out

    def in_bounds(self, x) -> bool:
        a, b = x[0], x[1]
        if not (1.2 < a < 200 and 0.0 <= b < a):
            return False
        for g, (ik, i1, i2) in self._ig.items():
            k = x[ik]
            if not (0.005 < k < 0.6 and b < 1.0 + k and 0.0 < x[i1] < 1.0 and 0.0 < x[i2] < 1.0):
                return False
        for d, (itc, _c0, _cam, _ct, ist, _ct2) in zip(self.nights, self._in):
            if not (d["t"][0] - 0.2 < x[itc] < d["t"][-1] + 0.2):
                return False
            if ist is not None and abs(x[ist]) >= 0.5:
                return False
            # review (#18): the same limits as the least-squares bounds
            if not 0.5 < x[_c0] < 1.5 or (_cam is not None and abs(x[_cam]) >= 1.0) or \
                    (_ct is not None and abs(x[_ct]) >= 1.0) or (_ct2 is not None and abs(x[_ct2]) >= 20.0):
                return False
        return True

    def night_model(self, x, j: int, t=None, shape=None, transit_only: bool = False, exact: bool = False):
        d = self.nights[j]
        itc, ic0, icam, ict, ist, _ict2 = self._in[j]
        shape = shape or self._shape(x)
        k, u1, u2, night_occ = shape[d["group"]]
        if t is None:
            occ = night_occ[j]                # the exact model at the night's own times, from _shape
        else:                                 # always exact from 2.4.0 fit-in F3 (`exact` is kept for callers)
            occ = tc.occultation(tc.separation(np.asarray(t, dtype=float), x[itc], self.period, x[0], x[1]), k, u1, u2)
        if transit_only:
            return occ
        return occ * self.baseline(x, j, t)

    def baseline(self, x, j: int, t=None):
        d = self.nights[j]
        _itc, ic0, icam, ict, ist, ict2 = self._in[j]
        own = t is None
        tt = d["t"] if own else np.asarray(t, dtype=float)
        base = x[ic0] + np.zeros_like(tt)
        if icam is not None:
            am = d["am"] if own else np.interp(tt, d["t"], d["am"])
            base = base + x[icam] * am
        if ict is not None:
            base = base + x[ict] * (tt - d["t_mid"])
        if ict2 is not None:
            base = base + x[ict2] * np.square(tt - d["t_mid"])
        if ist is not None:
            after = d["after"] if own else (tt >= d["t"][d["after"].argmax()]).astype(float)
            base = base * (1.0 + x[ist] * after)
        return base

    def _prior_resid(self, x) -> list:
        out = []
        for name, idx in (("a_rs", 0), ("b", 1)):
            if name in self.priors:
                mean, sigma = self.priors[name]
                if sigma and sigma > 0:
                    out.append((x[idx] - mean) / sigma)
        for g, (ik, i1, i2) in self._ig.items():
            if g in self.ld_priors:
                m1, m2, s = self.ld_priors[g]
                u1, u2 = tc.kipping_to_u(x[i1], x[i2])
                out += [(u1 - m1) / s, (u2 - m2) / s]
        return out

    def log_prob(self, x) -> float:
        x = np.asarray(x, dtype=float)
        if not self.in_bounds(x):
            return -np.inf
        shape = self._shape(x)
        chi2 = 0.0
        for j, d in enumerate(self.nights):
            r = (d["flux"] - self.night_model(x, j, shape=shape)) / d["err"]
            chi2 += float(np.dot(r, r))
        pr = self._prior_resid(x)
        return -0.5 * (chi2 + float(np.dot(pr, pr)))

    def night_chi2(self, x) -> list:
        x = np.asarray(x, dtype=float)
        shape = self._shape(x)
        out = []
        for j, d in enumerate(self.nights):
            r = (d["flux"] - self.night_model(x, j, shape=shape)) / d["err"]
            out.append(float(np.dot(r, r)))
        return out

    def residual_vector(self, x) -> np.ndarray:
        x = np.asarray(x, dtype=float)
        shape = self._shape(x)
        parts = [(d["flux"] - self.night_model(x, j, shape=shape)) / d["err"] for j, d in enumerate(self.nights)]
        parts.append(np.asarray(self._prior_resid(x), dtype=float))
        return np.concatenate(parts)

    def scales(self) -> np.ndarray:
        s = {"a_rs": 0.3, "b": 0.03, "k": 0.01, "q1": 0.05, "q2": 0.05, "tc": 1e-3, "c0": 1e-3, "c_am": 1e-3,
             "c_t": 1e-3, "c_t2": 1e-2, "step": 1e-3}
        return np.array([s[nm.split(":")[0]] for nm in self.free])

    def bounds(self):
        lo = {"a_rs": 1.3, "b": 0.0, "k": 0.006, "q1": 1e-4, "q2": 1e-4, "c0": 0.5, "c_am": -1.0, "c_t": -1.0,
              "c_t2": -20.0, "step": -0.49}
        hi = {"a_rs": 199.0, "b": 1.5, "k": 0.59, "q1": 0.9999, "q2": 0.9999, "c0": 1.5, "c_am": 1.0, "c_t": 1.0,
              "c_t2": 20.0, "step": 0.49}
        los, his = [], []
        for nm in self.free:
            base, _sep, j = nm.partition(":")
            if base == "tc":
                d = self.nights[int(j)]
                los.append(d["t"][0] - 0.2)
                his.append(d["t"][-1] + 0.2)
            else:
                los.append(lo[base])
                his.append(hi[base])
        return np.array(los), np.array(his)


def _least_squares(prob: JointProblem, x0, extra_starts=()):
    from scipy.optimize import least_squares
    lo, hi = prob.bounds()
    best = None
    for trial in [x0] + list(extra_starts):
        xs = np.clip(np.asarray(trial, dtype=float), lo + 1e-9, hi - 1e-9)
        try:
            sol = least_squares(prob.residual_vector, xs, bounds=(lo, hi), x_scale=prob.scales(), max_nfev=6000)
        except Exception:
            continue
        if not prob.in_bounds(sol.x):
            continue
        if best is None or sol.cost < best.cost:
            best = sol
    if best is None:
        raise ValueError("the joint least-squares fit did not converge")
    return best.x


def _ld_band_key(filt) -> str:
    return str(filt or "").strip().upper() or "CV"


DETREND_DEFAULT = tc.DETREND_AUTO   # 2.4.0 fit-in F4: the Multi-night window starts on Auto (BIC), as the Transit page


def night_detrend_flags(night: dict, key: str) -> tuple:
    """2.4.0 fit-in F4 (m655): the (airmass, time slope, time curve) one night gets under a detrend chosen by hand
    for all nights. A night whose file has no airmass cannot follow airmass, so its airmass term becomes a time
    slope (the nearest thing a night without airmass can be given); the time terms are as chosen."""
    da, dt, dq = tc.detrend_flags(key)
    if da and not tc.airmass_usable(night.get("airmass")):
        da, dt = False, True
    return bool(da), bool(dt), bool(dt and dq)


def known_filters(nights) -> list:
    """The filters of the nights in use, upper case, without the nights whose filter is not known (older fit CSVs)."""
    return sorted({str(n.get("filter") or "").strip().upper() for n in nights
                   if n.get("use") and str(n.get("filter") or "").strip()})


def per_filter_default(nights) -> bool:
    """2.4.0 fit-in F4 (m660): nights in more than one filter get a depth and limb darkening per filter unless the
    user unticks it (the depth and the limb darkening do differ with the filter)."""
    return len(known_filters(nights)) > 1


def joint_fit(nights: list, planet: dict, detrend_airmass: bool = True, detrend_time: bool = False,
              per_filter: bool = False, mcmc_steps: int = DEFAULT_STEPS, progress=None, cancel=None, log=None,
              seed: int = 11, detrend: str | None = None, min_steps_per_param: bool = True) -> dict:
    """The joint fit of the nights marked "use". min_steps_per_param=False (tests only) runs mcmc_steps as given. planet: the period (and the shape priors, as for one night: a/R*
    and b from the published values, limb darkening from Teff and the filter). Steps:
    1. each night alone (transit_core.lsq_fit) for start values;
    2. the joint least-squares fit on the files' errors;
    3. each night's errors scaled by max(1, sqrt(chi2_nu) * beta) from its joint residuals (beta = red-noise
       time-averaging factor). The files already carry the single-night fit's scaled errors, so the usual
       max(1, chi2_nu) * beta would count beta twice; this way an already-scaled night stays at x1;
    4. least squares again, then MCMC (transit_core.run_mcmc) for the values and uncertainties.
    2.4.0 fit-in F4 (#103 for Multi-night; RESULTS-CHANGING): detrend = "auto" gives each night the baseline its
    own single-night Auto picks (transit_core.choose_detrend: none / airmass / time slope / time curve (quadratic) /
    airmass + slope / airmass + curve by BIC, the flip step tested inside each choice; the quadratic is the most a
    night can get), made in step 1 and held in the joint fit; a transit_core.DETREND_CHOICES key gives every night
    that choice (night_detrend_flags: a night without airmass gets a time slope for the airmass term). detrend None
    = the two flags detrend_airmass / detrend_time for every night, as before 2.4.0."""
    say = log or (lambda _m: None)
    if detrend is not None and detrend != tc.DETREND_AUTO and detrend not in {c[0] for c in tc.DETREND_CHOICES}:
        raise ValueError(f"unknown detrend choice {detrend!r}")
    use = [n for n in nights if n.get("use")]
    if len(use) < 2:
        raise ValueError("a joint fit needs at least two usable nights")
    if not planet or not planet.get("period"):
        raise ValueError("the planet's period is not known: look the planet up first")
    period = float(planet["period"])
    # 2.4.0 fit-in F4 (m660): a night whose filter is not known (an older fit CSV) joins the filter most nights
    # have: it has no depth of its own to claim
    main = _ld_band_key(_majority_filter([n for n in use if str(n.get("filter") or "").strip()] or use))
    for n in use:
        n["group"] = (_ld_band_key(n.get("filter")) if str(n.get("filter") or "").strip() else main) \
            if per_filter else "all"
    groups = sorted({n["group"] for n in use}) if per_filter else ["all"]
    # 1. Each night alone, least squares (start values only).
    say(f"Multi-night fit: {len(use)} nights of {planet.get('name') or 'the planet'}; each night alone first…")
    singles = []
    for i, n in enumerate(use):
        if cancel is not None and cancel.is_set():
            raise RuntimeError("Canceled")
        after = (n["t"] >= n["t_flip"]) if n.get("t_flip") is not None else None
        am = n["airmass"] if n.get("airmass") is not None else np.full(len(n["t"]), np.nan)
        try:
            if detrend == tc.DETREND_AUTO:
                s = tc.lsq_fit(n["t"], n["flux"], choice_err(n), am, planet, after_flip=after, detrend_auto=True)
            elif detrend is not None:
                fa, ft, fq = night_detrend_flags(n, detrend)
                s = tc.lsq_fit(n["t"], n["flux"], choice_err(n), am, planet, fa, ft, after_flip=after, detrend_curve=fq)
            else:
                s = tc.lsq_fit(n["t"], n["flux"], choice_err(n), am, planet, detrend_airmass, detrend_time,
                               after_flip=after)
        except RuntimeError:
            raise
        except Exception as exc:
            raise ValueError(f"{n['source']}: the night alone could not be fitted ({exc})") from exc
        singles.append(s)
        if detrend is not None:
            ch = s.get("detrend_choice")
            say(f"  {night_label(n)}: baseline {tc.detrend_text(s.get('detrend'))}"
                + (" (" + tc.detrend_choice_text(ch) + ")" if ch else ""))
        if progress is not None:
            progress("prep", i + 1, len(use))
    # 2.3.0 (#8): each night's flip step is kept in the joint fit only when that night's own BIC test kept it (the
    # single-night rule, transit_core.flip_step_test); the nights handed in are not changed.
    # 2.4.0 (Fable P2-10): a night whose step test could not be made has no step (the single-night rule), never an
    # untested one
    use = [dict(n, flip_step=bool((s.get("flip_test") or {}).get("kept"))) if s.get("flip_test")
           else dict(n, flip_step=False) if s.get("flip_gate_error") else n
           for n, s in zip(use, singles)]
    ks = [s["p"]["k"] for s in singles]
    start = {"a_rs": float(np.median([s["p"]["a_rs"] for s in singles])),
             "b": float(np.median([s["p"]["b"] for s in singles]))}
    priors = tc.prepare_priors(planet, start["a_rs"])
    if "a_rs" in priors:
        start["a_rs"] = float(priors["a_rs"][0])
    if "b" in priors:
        start["b"] = float(min(priors["b"][0], 0.95))
    ld_priors = {}
    for g in groups:
        band = (use[[n["group"] for n in use].index(g)].get("filter")) if per_filter else _majority_filter(use)
        u1, u2 = tc.limb_darkening_guess(planet.get("teff"), band)
        ld_priors[g] = (u1, u2, 0.1)
        q1, q2 = tc.u_to_kipping(u1, u2)
        kg = [k for k, n in zip(ks, use) if n["group"] == g] or ks
        start.update({f"k:{g}": float(np.median(kg)), f"q1:{g}": q1, f"q2:{g}": q2})
    for j, (n, s) in enumerate(zip(use, singles)):
        t_ref = float(math.floor(n["t"].min()))
        start[f"tc:{j}"] = s["p"]["tc"] - t_ref
        start[f"c0:{j}"] = s["p"]["c0"]
        start[f"c_am:{j}"] = s["p"].get("c_am", 0.0)
        start[f"c_t:{j}"] = s["p"].get("c_t", 0.0)
        start[f"c_t2:{j}"] = s["p"].get("c_t2", 0.0)
        start[f"step:{j}"] = s["p"].get("step", 0.0)
    # each night's own baseline terms (from its single-night fit) when a detrend choice was given
    night_detrend = [tuple(bool(v) for v in s["detrend_flags"]) for s in singles] if detrend is not None else None
    prob = JointProblem(use, period, priors, ld_priors, groups, start, detrend_airmass, detrend_time,
                        night_detrend=night_detrend)
    # 2. Joint least squares on the files' errors.
    if progress is not None:
        progress("joint", 0, 1)
    say(f"  joint least squares: {len(prob.free)} parameters ({len(groups)} shape set"
        f"{'s' if len(groups) > 1 else ''}, {len(use)} nights)…")
    alt = []
    for bb in (0.1, 0.5, 0.8):
        x = prob.start.copy()
        x[1] = bb
        alt.append(x)
    x = _least_squares(prob, prob.start, alt)
    # 3. Each night's errors from its joint residuals.
    scales, rchis, betas, rules = [], [], [], []
    for j, d in enumerate(prob.nights):
        resid = d["flux"] - prob.night_model(x, j)
        npar = 1 + sum(1 for i in prob._in[j][1:] if i is not None)   # counts the time curve too
        rchi = float(np.sum((resid / d["err"]) ** 2) / max(len(resid) - npar - 1, 1))
        cad = float(np.median(np.diff(d["t"]))) if len(d["t"]) > 1 else 1e-3
        beta = tc.red_noise_beta(d["t"], resid, cad)
        rchis.append(rchi)
        betas.append(beta)
        # review (#18): SHOBS-P files (and the page's fit) carry the single-night fit's scaled errors already, so
        # max(1, sqrt(chi2_nu) * beta) keeps beta from counting twice; other software (EXOTIC) gets the single-night
        # rule sqrt(max(chi2_nu, 1)) * beta.
        pre = prescaled(use[j])
        rules.append("pre-scaled (SHOBS-P)" if pre else "single-night rule")
        scales.append(max(1.0, math.sqrt(rchi) * beta) if pre else math.sqrt(max(rchi, 1.0)) * beta)
    prob.set_errors(scales)
    say("  error bars x" + ", x".join(f"{s:.2f}" for s in scales) + " (χ²ν " + ", ".join(f"{r:.2f}" for r in rchis)
        + "; β " + ", ".join(f"{b:.2f}" for b in betas) + ")")
    x = _least_squares(prob, x)
    # 4. MCMC.
    # 2.4.0 (Fable P2-5): the chain grows with the number of free parameters (at least MCMC_STEPS_PER_PARAM each):
    # an 8-night fit (29 parameters) at 1,500 steps had R-hat 1.2 and error bars ~10 % low
    asked = int(mcmc_steps)
    floor = min(MCMC_STEPS_PER_PARAM * len(prob.free), MCMC_MAX_STEPS) if min_steps_per_param else 0
    mcmc_steps = max(asked, floor)
    n_burn = max(500, mcmc_steps // 3)
    say(f"  MCMC: {max(2 * len(prob.free) + 2, 20)} walkers, {n_burn} burn-in + {mcmc_steps} steps…"
        + (f" (raised from {asked:,}: at least {MCMC_STEPS_PER_PARAM} per free parameter, {len(prob.free)} here, "
           f"at most {MCMC_MAX_STEPS:,})" if mcmc_steps > asked else ""))
    chain = tc.run_mcmc(prob, x, n_walkers=20, n_burn=n_burn, n_steps=mcmc_steps, seed=seed, progress=progress,
                        cancel=cancel)
    tau = float(chain.get("tau", float("nan")))
    mcmc_info = {"asked": asked, "steps": mcmc_steps, "tau": tau, "longest": mcmc_steps >= MCMC_MAX_STEPS,
                 "short": bool(math.isfinite(tau) and mcmc_steps < MCMC_TAU_FACTOR * tau)}
    if math.isfinite(tau):
        say(f"  MCMC autocorrelation time about {tau:.0f} steps (the chain is {mcmc_steps / tau:.0f} times as long)")
    flat_all = np.asarray(chain["flat"])
    if len(flat_all) > MCMC_KEEP_SAMPLES:
        # independent review R2-2: every k-th step of every walker, so a many-night chain is not carried whole
        walkers = int(chain.get("walkers") or 1)
        k = -(-len(flat_all) // MCMC_KEEP_SAMPLES)
        chain = dict(chain, flat=flat_all.reshape(-1, walkers, flat_all.shape[1])[::k].reshape(-1, flat_all.shape[1]),
                     thinned=k)
    flat = chain["flat"]
    summ = {}
    for i, nm in enumerate(prob.free):
        lo, med, hi = np.percentile(flat[:, i], [15.865, 50, 84.135])
        summ[nm] = (float(med), float((hi - lo) / 2.0))
    best = np.array([summ[nm][0] for nm in prob.free])
    pick = flat[np.random.default_rng(3).integers(0, len(flat), min(len(flat), 4000))]
    shape = {"a_rs": summ["a_rs"], "b": summ["b"]}
    inc = np.degrees(np.arccos(np.clip(pick[:, 1] / pick[:, 0], 0, 1)))
    shape["inc"] = _med_err(inc)
    for g in groups:
        ik, i1, i2 = prob._ig[g]
        k = pick[:, ik]
        u = np.array([tc.kipping_to_u(a, b) for a, b in zip(pick[:, i1], pick[:, i2])])
        t14 = np.array([tc.total_duration(period, a, min(b, a * 0.999), kk) for a, b, kk in
                        zip(pick[:, 0], pick[:, 1], k)])
        shape[g] = {"k": summ[f"k:{g}"], "depth": _med_err(k ** 2), "u1": _med_err(u[:, 0]), "u2": _med_err(u[:, 1]),
                    "t14": _med_err(t14)}
    chi2s = prob.night_chi2(best)
    out_nights = []
    for j, (n, d) in enumerate(zip(use, prob.nights)):
        itc = prob._in[j][0]
        model = prob.night_model(best, j, exact=True)
        base = prob.baseline(best, j)
        resid = d["flux"] - model
        out_nights.append({
            "source": n["source"], "label": night_label(n), "filter": n.get("filter", ""), "kind": n.get("kind"),
            "tc": (summ[f"tc:{j}"][0] + d["t_ref"], summ[f"tc:{j}"][1]), "single_tc": n.get("single_tc"),
            "t": d["t"] + d["t_ref"], "flux": d["flux"], "err": d["err"], "model": model, "baseline": base,
            "detrended": d["flux"] / base, "residuals": resid, "rms": float(np.std(resid)),
            "rms_bin10": tc.binned_rms(d["t"], resid, 10.0), "n_points": len(d["t"]), "error_scale": scales[j],
            "rchi2_raw": rchis[j], "beta": betas[j], "chi2": chi2s[j], "group": d["group"], "scale_rule": rules[j],
            "airmass": n.get("airmass") is not None and prob._in[j][2] is not None,
            "flip": prob._in[j][4] is not None, "time_note": n.get("time_note", ""), "index": j,
            # 2.3.0 (#8): the night's flip step (joint MCMC) when kept, and its own with/without-step test
            "flip_step": summ.get(f"step:{j}") if prob._in[j][4] is not None else None,
            "flip_test": singles[j].get("flip_test"),
            # 2.4.0 fit-in F4: the night's own baseline terms ('airmass', 'time', 'time2') and, with Auto, how its
            # single-night BIC choice came out; has_airmass = the file carries airmass at all
            "detrend": tc.detrend_names(d["detrend"]), "detrend_choice": singles[j].get("detrend_choice"),
            "has_airmass": n.get("airmass") is not None,
            "series_night": n.get("series_night", "")})   # 2.2.21 (#44)
        _ = itc
    n_data = sum(len(d["t"]) for d in prob.nights)
    say("  joint fit done: " + ", ".join(f"{o['label']} Tc {o['tc'][0]:.5f} ± {o['tc'][1]:.5f}" for o in out_nights))
    return {"nights": out_nights, "shape": shape, "groups": groups, "summary": summ, "best": best,
            "free": list(prob.free), "chain": chain, "problem": prob, "period": period, "priors": priors,
            "ld_priors": ld_priors, "planet": dict(planet), "chi2": float(sum(chi2s)), "n_data": n_data,
            "rchi2": float(sum(chi2s)) / max(n_data - len(prob.free), 1),
            # "detrend": every term some night was given (before F4: the two boxes); "detrend_mode": "auto", a
            # DETREND_CHOICES key, or None for the two flags
            "detrend": ([nm for nm in ("airmass", "time", "time2") if any(nm in o["detrend"] for o in out_nights)]
                        if detrend is not None else
                        [nm for nm, on in (("airmass", detrend_airmass), ("time", detrend_time)) if on]),
            "detrend_mode": detrend, "per_filter": per_filter, "mcmc": mcmc_info}


def page_airmass_default(page) -> bool:
    """The Multi-night window's starting 'airmass' tick: the Transit fit page's own choice. When the page has
    grayed and unticked its box because the night it shows has no airmass (#96), that untick is not the user's
    choice: the nights fitted here may well have airmass, so the user's wanted value is read instead."""
    if page is None:
        return True
    try:
        if getattr(page, "_airmass_off_why", ""):
            return bool(getattr(page, "_airmass_wanted", True))
        return bool(page.detrend_airmass.get())
    except Exception:
        return True


def choice_err(n: dict) -> np.ndarray:
    """2.4.0 (Fable P2-1): the errors a night's own detrend and flip-step choices (BIC) are made on: the measured
    errors when the night carries them (a SHOBS-P fit CSV, report or the page's night hand in errors already x S, and
    the BIC on those inflated errors chose otherwise on 11 of 40 test nights), else its errors."""
    raw = n.get("err_raw")
    return raw if raw is not None and len(raw) == len(n["err"]) else n["err"]


def quick_single_tc(n: dict, planet: dict, detrend_airmass: bool = True, detrend_time: bool = False,
                    detrend: str | None = None) -> tuple:
    """2.2.20 (#45): (Tc, sigma) of one night alone by least squares (transit_core.lsq_fit: Jacobian errors after the
    usual rescaling), for the Single-night Tc column of a file that does not carry its own Tc. About a quarter of a
    second per night."""
    after = (n["t"] >= n["t_flip"]) if n.get("t_flip") is not None else None
    am = n["airmass"] if n.get("airmass") is not None else np.full(len(n["t"]), np.nan)
    if detrend == tc.DETREND_AUTO:      # 2.4.0 fit-in F4: the window's detrend choice, as joint_fit's step 1
        s = tc.lsq_fit(n["t"], n["flux"], choice_err(n), am, planet, after_flip=after, detrend_auto=True)
    elif detrend is not None:
        fa, ft, fq = night_detrend_flags(n, detrend)
        s = tc.lsq_fit(n["t"], n["flux"], choice_err(n), am, planet, fa, ft, after_flip=after, detrend_curve=fq)
    else:
        s = tc.lsq_fit(n["t"], n["flux"], choice_err(n), am, planet, detrend_airmass, detrend_time, after_flip=after)
    e = float(s["err"].get("tc", float("nan")))
    if not math.isfinite(e) or e <= 0:
        raise ValueError("no finite Tc error")
    return float(s["p"]["tc"]), e


def prescaled(night: dict) -> bool:
    """Review (#18): errors already scaled by a SHOBS-P single-night fit (SHOBS-P reports, fit CSVs, the page)."""
    return night.get("kind") in ("csv", "current") or str(night.get("software") or "").upper().startswith("SHOBS-P")


def _majority_filter(nights) -> str:
    f = [str(n.get("filter") or "") for n in nights]
    return max(set(f), key=f.count) if f else ""


def _med_err(v):
    lo, med, hi = np.percentile(np.asarray(v, dtype=float), [15.865, 50, 84.135])
    return float(med), float((hi - lo) / 2.0)


# ---- Timing: O − C and linear ephemerides -----------------------------------------------------------------------
# 2.4.0 fit-in F4 (m663): an ephemeris with no ± cannot be judged against: which one to compare with instead
TIMING_COMPARE = ("Compare with one that gives its ±: read the line for the input ephemeris, or type Exoplanet "
                  "Watch's or ExoClock's (with its ±) as the alternative.")
ALT_EPH_FORM = ("Type T0 as a BJD_TDB (for example 2460123.45678) and the period in days, each with its ± "
                "(leave a ± empty when the source gives none).")


def parse_ephemeris(t0, t0_err, period, period_err, source: str = "") -> dict:
    """A typed ephemeris (strings or numbers). T0 must be a BJD_TDB (2,4xx,xxx.x); a reduced JD (BJD − 2,400,000, e.g.
    60217.71769) is accepted and said so (an MJD, 2,400,000.5 lower, is not: type the full BJD). Uncertainties may
    be blank (then not known: O − C sigma has the fit's part only)."""
    def num(v, what, required=True):
        s = str(v if v is not None else "").strip().replace("±", "").replace("+/-", "").replace(",", ".")
        if not s:
            if required:
                raise ValueError(f"{what} is empty")
            return None
        try:
            return float(s)
        except ValueError:
            raise ValueError(f"{what} is not a number: {s!r}") from None
    t0v = num(t0, "T0")
    pv = num(period, "Period")
    note = ""
    if 40000 < t0v < 100000:
        t0v += 2400000.0
        note = "T0 read as a reduced BJD (+2,400,000); type the full BJD_TDB if it was an MJD"
    if not 2.3e6 < t0v < 2.6e6:
        raise ValueError(f"T0 {t0v} is not a BJD_TDB (expected 2,4xx,xxx.x)")
    if not 0.05 < pv < 1000:
        raise ValueError(f"Period {pv} d is not a planet's period")
    te, pe = num(t0_err, "T0 ±", False), num(period_err, "Period ±", False)
    return {"t0": t0v, "t0_err": abs(te) if te is not None else None, "period": pv,
            "period_err": abs(pe) if pe is not None else None, "source": (source or "typed ephemeris").strip(),
            "note": note}


def oc_rows(tcs, sigs, eph: dict) -> list:
    """O − C of each Tc against one ephemeris: epoch n (that ephemeris's own count), the predicted Tc and its
    sqrt(sigma_T0² + (n sigma_P)²), O − C in minutes, sigma = fit and ephemeris in quadrature, and in units of it."""
    out = []
    for t, s in zip(tcs, sigs):
        p = tc.predicted_tc(t, eph["t0"], eph["period"], eph.get("t0_err"), eph.get("period_err"))
        oc = (t - p["tc"]) * 1440.0
        sig = math.hypot(s, p["err"]) * 1440.0
        out.append({"epoch": p["epoch"], "pred": p["tc"], "pred_err_min": p["err"] * 1440.0, "oc_min": oc,
                    "fit_err_min": s * 1440.0, "sigma_min": sig, "nsigma": oc / sig if sig > 0 else float("nan")})
    return out


def linear_ephemeris(epochs, tcs, sigs, prior: dict | None = None) -> dict | None:
    """Weighted least-squares Tc = T0 + (n − n_ref) P. n_ref is the epoch nearest the weighted center of the data,
    so T0 and P are nearly uncorrelated there. With prior (an ephemeris dict), its T0 (at its epoch 0 in the same
    count) and P enter as two more measurements (treated as independent). Errors are scaled by sqrt(chi2_nu) when
    chi2_nu > 1 (the scatter is then larger than the error bars say). None with fewer than 2 points."""
    n = np.asarray(epochs, dtype=float)
    y = np.asarray(tcs, dtype=float)
    s = np.asarray(sigs, dtype=float)
    if len(n) < 2 or len(np.unique(n)) < 2:
        if prior is None or len(n) < 1:
            return None
    w = 1.0 / s ** 2
    n_ref = int(round(float(np.sum(w * n) / np.sum(w))))
    y0 = float(np.round(np.median(y), 1))
    rows_a, rows_y, rows_s = [[1.0, v - n_ref] for v in n], list(y - y0), list(s)
    used_prior = []
    if prior is not None:
        if prior.get("t0_err"):
            rows_a.append([1.0, 0.0 - n_ref])
            rows_y.append(prior["t0"] - y0)
            rows_s.append(prior["t0_err"])
            used_prior.append("T0")
        if prior.get("period_err"):
            rows_a.append([0.0, 1.0])
            rows_y.append(prior["period"])
            rows_s.append(prior["period_err"])
            used_prior.append("P")
    A = np.asarray(rows_a)
    Y = np.asarray(rows_y)
    S = np.asarray(rows_s)
    if np.linalg.matrix_rank(A) < 2:
        return None
    Wm = 1.0 / S ** 2
    ata = A.T @ (A * Wm[:, None])
    cov = np.linalg.inv(ata)
    par = cov @ (A.T @ (Wm * Y))
    resid = Y - A @ par
    chi2 = float(np.sum(resid ** 2 * Wm))
    dof = len(Y) - 2
    rchi = chi2 / dof if dof > 0 else float("nan")
    scaled = bool(dof > 0 and rchi > 1.0)
    cov_out = cov * rchi if scaled else cov
    t0, per = float(par[0] + y0), float(par[1])
    e0, ep = math.sqrt(cov_out[0, 0]), math.sqrt(cov_out[1, 1])
    return {"t0": t0, "t0_err": e0, "period": per, "period_err": ep, "cov": float(cov_out[0, 1]),
            "corr": float(cov_out[0, 1] / (e0 * ep)) if e0 > 0 and ep > 0 else float("nan"), "n_ref": n_ref,
            "chi2": chi2, "dof": dof, "chi2_red": rchi, "scaled": scaled, "n_points": len(n), "prior": used_prior,
            "cov_matrix": cov_out}


def linear_prediction(lin: dict, n) -> tuple:
    """(Tc, sigma) of a linear_ephemeris at epoch n (same count), with the full covariance."""
    dn = np.asarray(n, dtype=float) - lin["n_ref"]
    pred = lin["t0"] + dn * lin["period"]
    c = lin["cov_matrix"]
    var = c[0, 0] + 2 * dn * c[0, 1] + dn * dn * c[1, 1]
    return pred, np.sqrt(np.clip(var, 0, None))


def timing_analysis(nights: list, eph_in: dict | None, eph_alt: dict | None = None, period: float | None = None,
                    bound: set | None = None, use_bound: bool = False) -> dict:
    """Per-epoch timing table and the plain-words reading of it. nights: joint_fit's "nights" (tc = (value,
    sigma)). Epochs are counted from the input ephemeris's T0 (negative before it).
    2.4.0 step 9d (#126, beta, Joanna): bound = the indices (night["index"]) of nights whose Tc the joint fit's corner
    plot flags as set by its allowed window, not the data (tc_bound_nights; by index, as two nights can share a date
    label: one night in two filters). Their error bar describes the window, so by default
    (use_bound False) they are left out of the updated and comparison ephemerides and of the on-time/scatter
    reading; they stay in the table and the plots with a ⚠ flag. use_bound puts them back."""
    tcs = np.array([n["tc"][0] for n in nights])
    sig = np.array([n["tc"][1] for n in nights])
    order = np.argsort(tcs)
    tcs, sig = tcs[order], sig[order]
    labels = [nights[i]["label"] for i in order]
    is_bound = np.array([nights[i].get("index", i) in (bound or set()) for i in order], dtype=bool)
    in_eph = np.ones(len(labels), dtype=bool) if use_bound else ~is_bound
    out = {"tc": tcs, "sig": sig, "labels": labels, "order": order, "input": None, "alt": None, "own": None,
           "combined": None, "statements": [], "bound": is_bound, "in_eph": in_eph, "use_bound": bool(use_bound)}
    if eph_in and eph_in.get("t0") and eph_in.get("period"):
        rows = oc_rows(tcs, sig, eph_in)
        epochs = np.array([r["epoch"] for r in rows])
        out["input"] = {"eph": eph_in, "rows": rows}
        out["epochs"] = epochs
    else:
        # No input ephemeris: count from the first night with the joint fit's period.
        p = period
        epochs = np.round((tcs - tcs[0]) / p).astype(int) if p else np.arange(len(tcs))
        out["epochs"] = epochs
    if eph_alt and eph_alt.get("t0") and eph_alt.get("period"):
        out["alt"] = {"eph": eph_alt, "rows": oc_rows(tcs, sig, eph_alt)}
    m_ = in_eph
    lin = linear_ephemeris(np.asarray(out["epochs"])[m_], tcs[m_], sig[m_])
    if lin is not None:
        pred, psig = linear_prediction(lin, out["epochs"])
        rows = []
        for t, s, p_, ps in zip(tcs, sig, pred, psig):
            oc = (t - p_) * 1440.0
            rows.append({"oc_min": oc, "fit_err_min": s * 1440.0, "sigma_min": s * 1440.0,
                         "nsigma": oc / (s * 1440.0) if s > 0 else float("nan"), "pred_err_min": ps * 1440.0})
        lin["source"] = "this joint fit (weighted least squares)"
        out["own"] = {"eph": lin, "rows": rows}
    out["counted_from"] = "input" if out["input"] else "first night"
    if lin is not None:
        lin["count"] = out["counted_from"]
    # Review (#18): an EXOTIC report's QC-XC mid-time is EXOTIC's prediction for one of these very nights, not an
    # independent measurement, so it never enters the combined ephemeris.
    if eph_in and eph_in.get("t0") and eph_in.get("period") and not eph_in.get("is_prediction"):
        comb = linear_ephemeris(np.asarray(out["epochs"])[m_], tcs[m_], sig[m_], prior=eph_in)
        if comb is not None and comb["prior"]:
            comb["source"] = "this joint fit with the input ephemeris's T0 and P as two more measurements"
            comb["count"] = "input"
            out["combined"] = comb
    out["statements"] = timing_statements(out)
    return out


def _wmean(v, s):
    w = 1.0 / np.asarray(s, dtype=float) ** 2
    m = float(np.sum(w * v) / np.sum(w))
    return m, float(1.0 / math.sqrt(np.sum(w)))


def timing_statements(a: dict) -> list:
    """Plain words (level, text): on time or not against each ephemeris, and whether an offset is the ephemeris's
    own error (stale ephemeris) or the data's; the scatter about the nights' own linear ephemeris; outlier nights."""
    out = []
    # 2.4.0 step 9d (#126): only the nights that count in the ephemerides (a window-bound Tc is left out by default)
    in_eph = np.asarray(a.get("in_eph", np.ones(len(a["tc"]), dtype=bool)), dtype=bool)
    left = [a["labels"][i] for i in range(len(a["tc"])) if not in_eph[i]]
    put_back = [a["labels"][i] for i in range(len(a["tc"])) if a.get("use_bound") and a.get("bound") is not None
                and a["bound"][i]]
    if left:
        out.append(("info", f"Night{'s' if len(left) > 1 else ''} {', '.join(left)}: Tc set by its allowed window, "
                            "not by the data (see the corner plot), so left out of the updated ephemeris and this "
                            "reading. Tick 'Use window-bound nights' under the table to put "
                            f"{'them' if len(left) > 1 else 'it'} back."))
    elif put_back:
        out.append(("info", f"Night{'s' if len(put_back) > 1 else ''} {', '.join(put_back)} (Tc set by its window, "
                            "not the data) put back in the updated ephemeris by hand."))
    n = int(in_eph.sum())
    for key in ("input", "alt"):
        block = a.get(key)
        if not block or n < 1:
            continue
        eph, rows = block["eph"], [r for i, r in enumerate(block["rows"]) if in_eph[i]]
        oc = np.array([r["oc_min"] for r in rows])
        fit = np.array([r["fit_err_min"] for r in rows])
        epe = np.array([r["pred_err_min"] for r in rows])
        m, sm = _wmean(oc, fit)
        chi_c = float(np.sum(((oc - m) / fit) ** 2))
        rchi_c = chi_c / (n - 1) if n > 1 else float("nan")
        name = f"the {'input' if key == 'input' else 'alternative'} ephemeris ({eph.get('source') or 'no source'})"
        eph_txt = (f"±{np.mean(epe):.1f} min" if eph.get("t0_err") is not None else "an unstated uncertainty")
        who = "the nights are" if n > 1 else "the one measured night is"
        if n < 2:   # Fable 9d: one measured night left (the others window-bound): no scatter to speak of
            agree = "it is the only measured night (no check of the scatter)"
        else:
            agree = (f"the nights agree with each other (scatter about their mean χ²ν {rchi_c:.2f})" if rchi_c < 3
                     else f"the nights scatter about their mean more than their error bars (χ²ν {rchi_c:.1f})")
        if abs(m) <= 3 * sm:
            out.append(("ok", f"✔ On time against {name}: mean O − C {m:+.1f} ± {sm:.1f} min (fit errors only); "
                              f"{agree}."))
        elif eph.get("t0_err") is not None and abs(m) <= 2.0 * float(np.mean(epe)):
            out.append(("info", f"Against {name} " + (f"all {n} nights run" if n > 1 else "the one measured night runs")
                                + f" {'late' if m > 0 else 'early'} by "
                                f"{m:+.1f} ± {sm:.1f} min on average (fit errors only), and {agree}. The offset is within "
                                f"what that ephemeris can predict ({eph_txt} at these epochs): most likely the "
                                "ephemeris, not the data."))   # 2.4.0 fit-in F4 (sheet row m662): two sentences
        elif eph.get("t0_err") is None:
            out.append(("warn", f"⚠ Against {name} {who} {'late' if m > 0 else 'early'} by {m:+.1f} ± "
                                f"{sm:.1f} min (fit errors only), and {agree}. That ephemeris states no uncertainty, "
                                "so this cannot tell an out-of-date ephemeris from a timing problem. "
                                + TIMING_COMPARE))   # 2.4.0 fit-in F4 (m663): the comparison to make, named
        else:
            # 2.4.0 fit-in F4 (m664): leads with the action
            out.append(("warn", "⚠ Check the time system of every night first (BJD_TDB, and the ephemeris in BJD_TDB "
                                f"too): against {name} {who} {'late' if m > 0 else 'early'} by {m:+.1f} ± "
                                f"{sm:.1f} min (fit errors only), more than that ephemeris's own uncertainty "
                                f"({eph_txt} at these epochs). A real period change needs many more epochs to show."))
    own = a.get("own")
    if own:
        lin = own["eph"]
        if lin["dof"] <= 0:
            out.append(("info", "Two nights: their own linear ephemeris passes through both exactly (no check of the "
                                "scatter; a third night gives one)."))
        # 2.4.0 fit-in F3 (m666/m668): one line. The scatter ⚠ names its outlier nights itself; a night that is
        # out while the scatter test passes is a plain note.
        bad = [a["labels"][i] for i, r in enumerate(own["rows"]) if lin["dof"] > 0 and in_eph[i]
               and abs(r["oc_min"]) > OUTLIER_SIGMA * r["sigma_min"]]
        if lin["dof"] <= 0:
            pass
        elif lin["chi2_red"] > 3.0:
            out.append(("warn", f"⚠ The nights scatter about their own linear ephemeris more than their error bars "
                                f"allow (χ²ν {lin['chi2_red']:.1f}); "
                                + (f"outlier night{'s' if len(bad) > 1 else ''}: {', '.join(bad)}" if bad else
                                   "no single night stands out, so the Tc errors are too small (red noise, a "
                                   "partial transit)")
                                + f". Its errors are scaled by √χ²ν = {math.sqrt(lin['chi2_red']):.2f}."))
        else:
            out.append(("ok", f"✔ The nights fit a linear ephemeris (χ²ν {lin['chi2_red']:.2f}, {lin['dof']} degree"
                              f"{'' if lin['dof'] == 1 else 's'} of freedom): no sign of timing variations at this "
                              "precision."))
            if bad:
                out.append(("info", f"Night{'s' if len(bad) > 1 else ''} {', '.join(bad)} "
                                    f"{'are' if len(bad) > 1 else 'is'} more than {OUTLIER_SIGMA:g}σ from the nights' "
                                    "own ephemeris."))
    return out


BOUND_FLAG = "Tc set by its window"   # Fable review S-13 (John, 6 Dec): information, handled automatically: no ⚠
BOUND_LEFT_OUT = " (left out of the updated ephemeris)"


def outlier_flags(a: dict) -> list:
    """Per epoch (time order): '' or '⚠ outlier' (|O − C| > 3σ against the nights' own linear ephemeris).
    2.4.0 step 9d (#126, beta, Joanna): '⚠ Tc set by its window (left out of the updated ephemeris)' for a Tc the
    corner plot flags as set by its allowed window, not the data (the table and the timing CSV said nothing); such a
    night is never also called an outlier (its error bar is the window's)."""
    n = len(a["tc"])
    bound = a.get("bound")
    bound = [bool(x) for x in bound] if bound is not None else [False] * n
    in_eph = a.get("in_eph")
    in_eph = [bool(x) for x in in_eph] if in_eph is not None else [True] * n
    own = a.get("own")
    out = []
    for i in range(n):
        if bound[i]:
            out.append(BOUND_FLAG + ("" if in_eph[i] else BOUND_LEFT_OUT))
        elif own and own["eph"]["dof"] > 0 and abs(own["rows"][i]["oc_min"]) > OUTLIER_SIGMA * own["rows"][i]["sigma_min"]:
            out.append("⚠ outlier")
        else:
            out.append("")
    return out


def tc_bound_nights(fit: dict) -> set:
    """2.4.0 step 9d (#126): the indices (night["index"]) of the nights whose Tc the corner plot flags (⚠) as set by
    its allowed window, not by the data (the same test as the corner plot: transit_posterior.prior_bound_flags on
    'tc:j', j = the night's index)."""
    try:
        flags = corner_result(fit).get("bound_flags") or []
    except Exception:
        return set()
    known = {n.get("index") for n in fit.get("nights") or []}
    out = set()
    for f in flags:
        base, _sep, rest = str(f.get("name", "")).partition(":")
        if base == "tc" and f.get("level", "warn") == "warn" and rest.isdigit() and int(rest) in known:
            out.add(int(rest))
    return out


# ---- Files ------------------------------------------------------------------------------------------------------
def eph_line(e: dict) -> str:
    te = f" +/- {e['t0_err']:.7f}" if e.get("t0_err") is not None else " (no uncertainty given)"
    pe = f" +/- {e['period_err']:.9f}" if e.get("period_err") is not None else " (no uncertainty given)"
    return f"T0 {e['t0']:.7f}{te} BJD_TDB, P {e['period']:.9f}{pe} d"


COMBINED_CAVEAT = ("for comparison only: the input T0 and P are taken as independent measurements; not valid if the "
                   "input ephemeris already includes these nights")


def lin_line(lin: dict) -> str:
    count = "of the input ephemeris's count" if lin.get("count", "input") == "input" else "counted from the first night"
    return (f"T0 {lin['t0']:.7f} +/- {lin['t0_err']:.7f} BJD_TDB (epoch {lin['n_ref']} {count}), "
            f"P {lin['period']:.9f} +/- {lin['period_err']:.9f} d, cov(T0,P) {lin['cov']:.4e} d^2 (correlation "
            f"{lin['corr']:+.3f}), chi2_red {lin['chi2_red']:.2f} ({lin['dof']} dof)"
            + (", errors scaled by sqrt(chi2_red)" if lin["scaled"] else ""))


def twice_words(labels: list) -> str:
    """2.4.0 close-out: the plain line for second reductions of one observation the user put back."""
    return (f"⚠ {', '.join(labels)}: the same observation as another night here, reduced again and put back by you: "
            "that transit counts twice in the timing and the ephemerides, so their errors are too small.")


def write_timing_csv(path: str, fit: dict, a: dict, meta: dict | None = None) -> int:
    """Per-epoch timings with the ephemerides in the header (BJD_TDB mid-times with 1-sigma errors; not ExoClock's
    upload file, which takes light curves: Fable P2-14).
    First line '# Created <DTG> by SHOBS-P' as every SHOBS-P CSV. Returns the number of rows."""
    meta = meta or {}
    pl = fit.get("planet") or {}
    lines = [core.created_line(),
             f"# SHOBS-P {meta.get('version', '')} multi-night transit timing: {pl.get('name', '')}, "
             f"{len(fit['nights'])} nights, joint fit (common shape, per-night Tc and baseline; MCMC)"]
    sh = fit["shape"]
    for g in fit["groups"]:
        s = sh[g]
        lines.append(f"# Shape{'' if g == 'all' else ' ' + g}: Rp/R* {s['k'][0]:.5f} +/- {s['k'][1]:.5f}, depth "
                     f"{s['depth'][0] * 100:.3f} +/- {s['depth'][1] * 100:.3f} %, T14 {s['t14'][0] * 24:.4f} +/- "
                     f"{s['t14'][1] * 24:.4f} h")
    lines.append(f"# a/R* {sh['a_rs'][0]:.3f} +/- {sh['a_rs'][1]:.3f}, b {sh['b'][0]:.3f} +/- {sh['b'][1]:.3f}, inc "
                 f"{sh['inc'][0]:.2f} +/- {sh['inc'][1]:.2f} deg; detrending: {detrend_words(fit)}")
    if a.get("input"):
        e = a["input"]["eph"]
        lines.append(f"# Input ephemeris (oc_input columns): {eph_line(e)}; {e.get('source', '')}")
    if a.get("alt"):
        e = a["alt"]["eph"]
        lines.append(f"# Alternative ephemeris (oc_alt columns; epoch_alt is its own count): {eph_line(e)}; "
                     f"{e.get('source', '')}")
    if a.get("own"):
        lines.append(f"# Updated ephemeris from these nights (oc_own columns; weighted least squares): "
                     f"{lin_line(a['own']['eph'])}")
    # 2.4.0 step 9d (#126): which nights the ephemerides above leave out, and why
    left = [lab for lab, ok in zip(a.get("labels") or [], a.get("in_eph") if a.get("in_eph") is not None else [])
            if not ok]
    if left:
        lines.append(f"# Left out of the updated and comparison ephemerides: {', '.join(left)} (Tc set by its allowed "
                     "window, not by the data; flag column)")
    if fit.get("counted_twice"):   # 2.4.0 close-out: a second reduction put back by hand
        lines.append("# " + twice_words(fit["counted_twice"]).lstrip("⚠ "))
    if a.get("combined"):
        lines.append(f"# Comparison ephemeris, these nights + input T0 and P ({COMBINED_CAVEAT}): "
                     f"{lin_line(a['combined'])}")
    if meta.get("series"):
        lines.append(f"# Nights from the series {meta['series']}")   # 2.2.21 (#44)
    lines.append("# O-C sigma: oc_*_err_min = Tc error and the ephemeris's propagated error "
                 "sqrt(sigma_T0^2 + (n sigma_P)^2) in quadrature (oc_own: Tc error only)")
    lines = [core.ascii_safe(x) for x in lines]
    head = ["epoch", "tc_bjd_tdb", "tc_err_d", "tc_err_min", "oc_input_min", "oc_input_err_min", "oc_input_sigma",
            "epoch_alt", "oc_alt_min", "oc_alt_err_min", "oc_alt_sigma", "oc_own_min", "oc_own_err_min",
            "oc_own_sigma", "flag", "night", "filter", "n_points", "rms_pct", "single_night_tc", "source"]
    flags = outlier_flags(a)
    nights = [fit["nights"][i] for i in a["order"]]

    def f(v, fmt):
        return fmt.format(v) if v is not None and isinstance(v, (int, float)) and math.isfinite(v) else ""
    with open(path, "w", newline="", encoding="utf-8") as fh:
        for x in lines:
            fh.write(x + "\r\n")
        w = csv.writer(fh)
        w.writerow(head)
        for i, n in enumerate(nights):
            ri = a["input"]["rows"][i] if a.get("input") else {}
            ra = a["alt"]["rows"][i] if a.get("alt") else {}
            ro = a["own"]["rows"][i] if a.get("own") else {}
            w.writerow([int(a["epochs"][i]), f"{a['tc'][i]:.6f}", f"{a['sig'][i]:.6f}", f(a["sig"][i] * 1440, "{:.2f}"),
                        f(ri.get("oc_min"), "{:+.2f}"), f(ri.get("sigma_min"), "{:.2f}"), f(ri.get("nsigma"), "{:+.2f}"),
                        ra.get("epoch", ""), f(ra.get("oc_min"), "{:+.2f}"), f(ra.get("sigma_min"), "{:.2f}"),
                        f(ra.get("nsigma"), "{:+.2f}"), f(ro.get("oc_min"), "{:+.2f}"), f(ro.get("sigma_min"), "{:.2f}"),
                        f(ro.get("nsigma"), "{:+.2f}"), core.ascii_safe(flags[i].replace("⚠ ", "")), n["label"],
                        n.get("filter", ""), n["n_points"], f(n["rms"] * 100, "{:.3f}"),
                        f((n.get("single_tc") or (None,))[0], "{:.6f}"), core.ascii_safe(n["source"])])
    return len(nights)


# ---- Plots ------------------------------------------------------------------------------------------------------
OC_COLORS = {"input": "#1565c0", "alt": "#c2185b", "own": "#0b6e4f"}


def draw(fig, fit: dict, a: dict, title: str = "", stale: bool = False) -> None:
    """O − C panels (one per ephemeris: input, alternative, the nights' own) on the left; the nights stacked with the
    joint model, and all nights folded and binned at the bottom, on the right. Sizes in points, so it reads at any
    display scaling.
    2.2.20 (item 1, TOI-2046 b, 4 nights): few y ticks on the O − C panels (labels never overlap), titles that fit,
    ONE legend for all panels below them (never over a point), the nights' offset set from their number, depth and
    scatter so they never overlap, and each night's label in the right margin beside its own curve."""
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    from matplotlib.ticker import MaxNLocator

    fig.clear()
    # titles sized to the panels' width (an 8.5 pt character is about 4.7 pt wide): never clipped
    fig_w_pt = float(fig.get_size_inches()[0]) * 72.0
    oc_chars = max(int(fig_w_pt * 0.40 / 4.9), 18)
    lc_chars = max(int(fig_w_pt * 0.44 / 4.9), 24)
    panels = [k for k in ("input", "alt", "own") if a.get(k)]
    # the bottom row holds the shared legend (outside every axes)
    gs = fig.add_gridspec(max(len(panels), 1) + 1, 2, width_ratios=(1.0, 1.25),
                          height_ratios=[1.0] * max(len(panels), 1) + [0.16])
    ep = np.asarray(a["epochs"], dtype=float)
    span = max(ep.max() - ep.min(), 1.0)
    xs = np.linspace(ep.min() - 0.08 * span, ep.max() + 0.08 * span, 200)
    flags = outlier_flags(a)
    ax0 = None
    handles = {}
    titles = []   # 2.4.0 step 9d: (axes, title Text, full text) for _fit_titles
    for i, key in enumerate(panels):
        ax = fig.add_subplot(gs[i, 0], sharex=ax0)
        ax0 = ax0 or ax
        block = a[key]
        rows = block["rows"]
        eph = block["eph"]
        oc = np.array([r["oc_min"] for r in rows])
        fe = np.array([r["fit_err_min"] for r in rows])
        color = OC_COLORS[key]
        band_drawn = False
        if key == "own":
            pred, psig = linear_prediction(eph, xs)
            ax.fill_between(xs, -psig * 1440, psig * 1440, color=color, alpha=0.12, lw=0)
            band_drawn = True
            lab = "vs the nights' own ephemeris"
        else:
            if eph.get("t0_err") is not None or eph.get("period_err") is not None:
                # the ephemeris's propagated ±1σ, in its own epoch count (an alternative counts from its own T0)
                off = rows[0]["epoch"] - ep[0]
                band = np.hypot(eph.get("t0_err") or 0.0, (xs + off) * (eph.get("period_err") or 0.0)) * 1440
                ax.fill_between(xs, -band, band, color=color, alpha=0.12, lw=0)
                band_drawn = True
            lab = "vs " + ("input" if key == "input" else "alternative") + f": {eph.get('source', '')}"
        ax.axhline(0, color="#555", lw=0.8)
        ax.errorbar(ep, oc, yerr=fe, fmt="o", color=color, ms=5, capsize=3, lw=1.2)
        handles[f"pt:{key}"] = Line2D([], [], marker="o", ls="", color=color, ms=5,
                                      label=("Tc ± fit σ, " + ("own" if key == "own" else key)))
        if band_drawn:
            handles["band"] = Patch(facecolor="#7a8a94", alpha=0.25, lw=0, label="ephemeris ±1σ (shaded)")
        if key == "own":
            for x_, y_, fl in zip(ep, oc, flags):
                if fl == "⚠ outlier":
                    ax.plot(x_, y_, "x", color="#c62828", ms=11, mew=2)
                    handles["out"] = Line2D([], [], marker="x", ls="", color="#c62828", ms=8, mew=2,
                                            label="outlier (> 3σ)")
        # 2.4.0 step 9d (#126): a Tc set by its window, not the data: a hollow ring (in every O − C panel)
        for x_, y_, fl in zip(ep, oc, flags):
            if fl.startswith(BOUND_FLAG):
                ax.plot(x_, y_, "o", mfc="none", mec="#b35c00", ms=11, mew=1.8)
                handles["bound"] = Line2D([], [], marker="o", ls="", mfc="none", mec="#b35c00", ms=8, mew=1.8,
                                          label="Tc set by its window" + ("" if a.get("use_bound") else
                                                                          " (not in own fit)"))
        # short title (a long ephemeris source no longer runs off the panel; the full one is in the summary)
        titles.append((ax, ax.set_title(_short(lab, oc_chars), fontsize=8.5, loc="left", pad=3), lab))
        ax.set_ylabel("O − C (min)", fontsize=8.5)
        ax.tick_params(labelsize=7.5)
        ax.yaxis.set_major_locator(MaxNLocator(nbins=4, symmetric=True, prune="both"))
        ax.xaxis.set_major_locator(MaxNLocator(nbins=6, integer=True))
        lim = max(float(np.max(np.abs(oc) + fe)) * 1.3, 1.0)
        if key != "own" and eph.get("t0_err") is not None:
            off = rows[0]["epoch"] - ep[0]
            bmax = float(np.max(np.hypot(eph.get("t0_err") or 0.0, (xs + off) * (eph.get("period_err") or 0.0)))) * 1440
            lim = max(lim, min(1.1 * bmax, 3 * lim))
        ax.set_ylim(-lim, lim)
        if i < len(panels) - 1:
            ax.tick_params(labelbottom=False)
        else:
            ax.set_xlabel("Epoch (input ephemeris count)" if a.get("counted_from", "input") == "input" else
                          "Epoch (counted from the first night)", fontsize=8.5)
    if handles:
        lax = fig.add_subplot(gs[-1, 0])
        lax.axis("off")
        order = [h for k in ("pt:input", "pt:alt", "pt:own", "band", "out", "bound") for kk, h in handles.items()
                 if kk == k]
        lax.legend(handles=order, loc="center", ncol=min(len(order), 3), fontsize=7.5, frameon=False,
                   handletextpad=0.4, columnspacing=1.2, borderaxespad=0.0)
    # Stacked light curves.
    axl = fig.add_subplot(gs[:, 1])
    nights = [fit["nights"][i] for i in a["order"]]
    g0 = fit["shape"][fit["groups"][0]]
    depth = g0["depth"][0]
    step = lc_offset(fit, nights)
    prob = fit["problem"]
    best = fit["best"]
    hours_all, flux_all = [], []
    label_y = []
    for row, n in enumerate(nights + [None]):
        off = -row * step
        if n is None:
            if len(nights) < 2:
                break
            h = np.concatenate(hours_all)
            f = np.concatenate(flux_all)
            o = np.argsort(h)
            hb, fb = _bin(h[o], f[o], 5.0 / 60.0)
            axl.plot(hb, fb + off, "o", color="#0b6e4f", ms=3.5)
            j = nights[0]["index"]
            hh = np.linspace(h.min(), h.max(), 600)
            tc_rel = best[prob._in[j][0]]
            mod = prob.night_model(best, j, t=tc_rel + hh / 24.0, transit_only=True, exact=True)
            axl.plot(hh, mod + off, color="#c2185b", lw=1.6)
            label_y.append((1.0 + off - depth / 2, "all nights\n5-min bins", "#0b6e4f"))
            continue
        j = n["index"]
        h = (n["t"] - n["tc"][0]) * 24.0
        hours_all.append(h)
        flux_all.append(n["detrended"])
        axl.plot(h, n["detrended"] + off, ".", color="#9aa7b0", ms=2.5)
        hb, fb = _bin(h, n["detrended"], 5.0 / 60.0)
        axl.plot(hb, fb + off, "o", color="#33424d", ms=2.8)
        hh = np.linspace(h.min(), h.max(), 400)
        tc_rel = best[prob._in[j][0]]
        mod = prob.night_model(best, j, t=tc_rel + hh / 24.0, transit_only=True, exact=True)
        axl.plot(hh, mod + off, color="#c2185b", lw=1.3)
        ep_i = int(a["epochs"][row])
        label_y.append((1.0 + off - depth / 2, f"{n['label']}\nepoch {ep_i}" + (f" · {n.get('filter')}"
                                                                                  if n.get("filter") else ""),
                        "#33424d"))
    # 2.2.20 (item 1): the labels in the right margin, each beside its own curve (outside the data)
    for y, text, color in label_y:
        axl.annotate(text, xy=(1.0, y), xycoords=("axes fraction", "data"), xytext=(4, 0),
                     textcoords="offset points", ha="left", va="center", fontsize=7.5, color=color,
                     annotation_clip=False)
    axl.set_xlabel("Hours from each night's Tc", fontsize=8.5)
    axl.set_ylabel("Detrended relative flux (offset per night)", fontsize=8.5)
    axl.tick_params(labelsize=7.5)
    k = g0["k"]
    head = (f"joint: Rp/R* {k[0]:.4f} ± {k[1]:.4f}, a/R* {fit['shape']['a_rs'][0]:.2f}, "
            f"b {fit['shape']['b'][0]:.2f}")
    full = ((_short(title, 30) + " — ") if title else "") + head
    if len(full) > lc_chars:
        full = ((_short(title, lc_chars) + "\n") if title else "") + _short(head, lc_chars)
    titles.append((axl, axl.set_title(full, fontsize=8.5, loc="left", pad=3), None))
    # room on the right for the night labels (constrained layout keeps annotations outside the axes in view)
    try:
        fig.get_layout_engine().set(w_pad=0.04, h_pad=0.04)
    except Exception:
        pass
    if stale:
        stale_banner(fig)   # 2.4.0 step 9d (#127): in the same layout pass
    _fit_titles(fig, [(ax, t, full_) for ax, t, full_ in titles if full_ is not None])


def _fit_titles(fig, titles) -> None:
    """2.4.0 step 9d (beta, Joanna): the character-count estimate could still let a long O − C title (a long ephemeris
    source) run past its panel into the light-curve title. Measure each (axes, title Text, full text) against its own
    axes after the layout and shorten it with '…' until it fits; the full source stays in the summary and the CSV.
    Needs a canvas that can measure (Agg, TkAgg); without one the estimate stands."""
    if not titles:
        return
    try:
        renderer = fig.canvas.get_renderer()
        fig.draw_without_rendering()
    except Exception:
        return
    for ax, t, text in titles:
        room = ax.get_window_extent(renderer).width
        if room <= 0:
            continue
        n = len(text)
        t.set_text(text if n <= 400 else _short(text, 400))
        while n > 12 and t.get_window_extent(renderer).width > room:
            n -= max(1, n // 20)
            t.set_text(_short(text, n))

def lc_offset(fit: dict, nights: list) -> float:
    """2.2.20 (item 1): the vertical step between stacked nights: the widest night's own spread (its lowest to its
    highest point, 0.2-99.8 %, so one wild point does not push everything apart) plus a gap of a tenth of that, so a
    night's lowest points never reach the next night's highest; at least the depth plus 4× the worst scatter, a
    little more as the number of nights grows (fewer pixels per night), and never less than half a percent."""
    g0 = fit["shape"][fit["groups"][0]]
    depth = max(float(g0["depth"][0]), 0.0)
    rms = max((float(n["rms"]) for n in nights), default=0.0)
    spread = 0.0
    for nt in nights:
        d = np.asarray(nt.get("detrended", []), dtype=float)
        d = d[np.isfinite(d)]
        if d.size:
            lo, hi = np.percentile(d, [0.2, 99.8])
            spread = max(spread, float(hi - lo))
    n = len(nights) + (1 if len(nights) >= 2 else 0)
    return max(1.1 * spread, depth + 4.0 * rms, 1.6 * depth, 0.005) * (1.0 + 0.04 * max(n - 3, 0))


def _short(text: str, n: int) -> str:
    text = str(text)
    return text if len(text) <= n else text[: n - 1] + "…"


def _bin(x, y, width):
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if not len(x):
        return x, y
    idx = np.floor((x - x.min()) / width).astype(int)
    xs, ys = [], []
    for k in np.unique(idx):
        m = idx == k
        if m.sum() >= 2:
            xs.append(x[m].mean())
            ys.append(y[m].mean())
    return np.array(xs), np.array(ys)


# ---- The window (Transit fit page → Multi-night…) ---------------------------------------------------------------
# 2.4.0 (Fable P2, seen in passing): the fit helper process (fit_process) runs joint_fit from this module but never
# opens a window, so it does not load Tk, the Transit page or the Tk canvas for it (SHOBS_FIT_HELPER is set there).
_IN_FIT_HELPER = os.environ.get("SHOBS_FIT_HELPER") == "1"
import transit_posterior as tpost  # noqa: E402
if not _IN_FIT_HELPER:
    from tkinter import BOTH, END, LEFT, RIGHT, W, X, BooleanVar, StringVar, Text, Toplevel, filedialog, messagebox, ttk  # noqa: E402,E501
    import transit_ui as tui  # noqa: E402
    from busy_bar import BusyBar  # noqa: E402   2.2.20: the one delay indicator
else:   # pragma: no cover (helper process only)
    BOTH = END = LEFT = RIGHT = W = X = BooleanVar = StringVar = Text = Toplevel = filedialog = messagebox = ttk = None
    tui = BusyBar = None

try:
    from matplotlib.figure import Figure
    if _IN_FIT_HELPER:
        FigureCanvasTkAgg = None
    else:
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
except ImportError:      # pragma: no cover
    FigureCanvasTkAgg = None
    Figure = None

LEVEL_COLORS = {"ok": "#2e7d32", "info": "#33424d", "warn": "#b35c00", "bad": "#c62828", "off": "#7a8a94"}


def progress_words(n_nights: int, phase: str, done: int, total: int) -> str:
    """2.2.20 (busy bar): the busy bar's words for each step of the joint fit, counts in the words."""
    head = f"Fitting {n_nights} nights…"
    if phase == "prep":
        return f"{head} each night alone ({min(done + 1, total):,} of {total:,})" if done < total else \
            f"{head} each night alone done"
    if phase == "joint":
        return f"{head} joint least-squares fit (a few seconds)"
    if phase == "burn-in":
        return f"{head} MCMC burn-in {done:,} of {total:,}"
    if phase == "step":
        return f"{head} step {done:,} of {total:,}"
    return f"{head} {phase} {done:,} of {total:,}"


def corner_result(fit: dict, title: str = "") -> dict:
    """2.2.20 (item 5): the joint fit in the shape transit_posterior.corner_figure reads (as a single-night result):
    the chain, the free parameter names ("k:all", "tc:0", …), each night's Tc reference day, plain labels ("Tc
    15-OCT-2026", "Rp/R* SG" with depth per filter) and the prior-bound ⚠ flags (same rules as one night)."""
    prob = fit["problem"]
    labels, short, t_refs = {}, {}, {}
    by_index = {n["index"]: n for n in fit["nights"]}
    days = [str(n.get("label") or "")[:6] for n in fit["nights"]]
    for nm in fit["free"]:
        base, _sep, rest = nm.partition(":")
        if base in ("tc", "c0", "c_am", "c_t", "c_t2", "step"):
            j = int(rest)
            lab = by_index.get(j, {}).get("label") or f"night {j + 1}"
            labels[nm] = f"{tpost.LABELS.get(base, base)} {lab}"
            # axes: "Tc 15-OCT" (the year only when two nights share a day and month)
            day = lab[:6] if days.count(lab[:6]) == 1 and len(lab) > 6 else lab
            short[nm] = f"{tpost.LABELS.get(base, base) if base == 'tc' else base} {day}"
            if base == "tc":
                t_refs[nm] = prob.nights[j]["t_ref"]
        elif base in ("k", "q1", "q2"):
            labels[nm] = tpost.LABELS.get(base, base) + ("" if rest == "all" else f" {rest}")
    out = {"chain": fit["chain"], "free_params": list(fit["free"]), "labels": labels, "short_labels": short,
           "t_refs": t_refs,
           "planet": dict(fit.get("planet") or {}, name=title or (fit.get("planet") or {}).get("name") or ""),
           "corner_title": f"joint MCMC posterior, {len(fit['nights'])} nights"}
    try:
        out["bound_flags"] = tpost.prior_bound_flags(prob, fit["chain"]["flat"], labels)
    except Exception:
        out["bound_flags"] = []
    return out


# ---- 2.2.21 (#44): the nights of the open Transits series --------------------------------------------------------
# Upload-page key under which the Transit fit page's Save light-curve CSV… records a night's fit CSV in the series'
# reports_saved, for Fit the series' nights….
FIT_CSV_KEY = "fitcsv"
SERIES_BUTTON = "Fit the series' nights…"


def series_transit_nights(app) -> list:
    """2.2.21 (#44): the night keys of the open series when it is a Transits series (Transits mode, every night a
    transit night); [] otherwise (Variables-mode series, nothing open)."""
    if getattr(app, "mode_key", "") != "transits":
        return []
    if getattr(app, "series_mode", "") not in ("", "transits"):
        return []
    obs = getattr(app, "observations", None) or []
    return sorted({o.night for o in obs if getattr(o, "night", "")})


def series_saved_files(app, night: str) -> dict:
    """2.2.21 (#44): the newest fit CSV and AAVSO exoplanet report recorded in the series for a night:
    {"fitcsv": path, "exoplanet": path} (only those recorded)."""
    out = {}
    for e in (getattr(app, "reports_saved", None) or {}).get(night, []) or []:
        if not isinstance(e, dict) or e.get("to") not in (FIT_CSV_KEY, "exoplanet"):
            continue
        path = e.get("path") or ""
        if path and os.path.isabs(str(path)):
            out[e["to"]] = str(path)   # later entries are newer
    return out


def night_from_points(obs: list, radec, lat: float, lon: float, scint=None, planet: str = "",
                      source: str = "") -> dict:
    """2.2.21 (#44): one series night from its points, as the Transit fit page makes it (TransitPage._data): times
    to BJD_TDB, magnitudes to relative flux with their errors (scintillation as set), airmass, and the flip segment
    as t_flip (fitted where FLIP_STEP_ENABLED and the night's own BIC test keep it, 2.3.0 #8). The errors are the measured ones (not scaled
    by a single-night fit), so the joint fit scales them with the single-night rule."""
    if len(obs) < MIN_POINTS:
        raise NightError(f"only {len(obs)} usable points in the series (needs {MIN_POINTS})")
    if radec is None or lat is None or lon is None:
        raise NightError("the star's RA/Dec or your site's latitude and longitude is not known (Input page), so "
                         "its times cannot be put on BJD_TDB")
    obs = sorted(obs, key=lambda o: o.jd)
    jd = np.array([o.jd for o in obs], dtype=float)
    t = np.asarray(core.convert_times(jd, "BJD_TDB", radec[0], radec[1], lat, lon), dtype=float)
    mag = np.array([o.mag for o in obs], dtype=float)
    merr = np.array([core.point_err(o, scint) for o in obs], dtype=float)
    flux = 10 ** (-0.4 * (mag - np.median(mag)))
    err = np.abs(flux * merr * 0.4 * math.log(10))
    am = np.array([o.airmass if o.airmass is not None else np.nan for o in obs], dtype=float)
    after = np.array([getattr(o, "segment", "") == "flip" for o in obs], dtype=bool)
    t_flip = None
    if after.any() and (~after).any():
        t_flip = 0.5 * (float(t[~after].max()) + float(t[after].min()))
    night = {"kind": "series", "path": "", "source": source, "planet": planet, "host": "",
             "filter": getattr(obs[0], "filt", "") or "CV", "obsdate": "", "software": "",
             "t": t, "flux": flux, "err": err, "airmass": am if np.isfinite(am).all() else None, "t_flip": t_flip,
             "single_tc": None, "time_note": "", "notes": []}
    return _finish_night(night)


def fit_csv_cut_times(path: str, radec=None) -> np.ndarray:
    """2.4.0 (Fable P2-7): the BJD_TDB times of a fit CSV's rows the Transit fit page left out (flag "trimmed …":
    trimmed spans, single-point outliers), so a series night can leave out the same points."""
    times, tcol = [], None
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as fh:
        head = None
        for row in csv.reader(fh):
            if not row or row[0].lstrip().startswith("#") or not any(c.strip() for c in row):
                continue
            if head is None:
                head = [c.strip().lower() for c in row]
                tcol = row[0].strip().upper()
                if "flag" not in head:
                    return np.array([])
                i_flag = head.index("flag")
                continue
            if len(row) > i_flag and "trimmed" in row[i_flag]:
                v = _float(row[0])
                if v is not None:
                    times.append(v)
    if not times:
        return np.array([])
    t = np.asarray(times, dtype=float)
    if tcol in ("JD_UTC", "HJD_UTC") and radec is not None:
        try:
            t, _note = to_bjd_tdb(t, tcol, radec)
        except Exception:
            pass
    return np.asarray(t, dtype=float)


def apply_page_cuts(n: dict, spans=(), times=(), source: str = "") -> dict:
    """2.4.0 (Fable P2-7): a series night without the points the Transit fit page left out of that night's fit
    (trim spans [(from, to)] and single times, BJD_TDB; a time matches a point within 2 s), with a note saying so.
    The joint fit used to put them back silently while the Single-night Tc came from the trimmed fit."""
    t = np.asarray(n.get("t"), dtype=float)
    if not len(t) or (not spans and not len(times)):
        return n
    keep = np.ones(t.shape, dtype=bool)
    for lo, hi in spans or ():
        keep &= ~((t >= float(lo)) & (t <= float(hi)))
    tt = np.asarray(times, dtype=float)
    if tt.size:
        keep &= ~_nearest_within(t, np.asarray(tt, dtype=float), 2.0 / 86400.0)[1]   # review R2-15
    cut = int((~keep).sum())
    if not cut:
        return n
    out = dict(n)
    for k in ("t", "flux", "err", "err_raw", "airmass"):
        v = out.get(k)
        if v is not None and len(v) == len(t):
            out[k] = np.asarray(v)[keep]
    out = _finish_night(out)
    out["notes"] = list(out.get("notes") or []) + [
        ("info", f"{cut} point{'s' if cut != 1 else ''} left out as on the Transit fit page (trim or outlier"
                 + (f", from {source}" if source else "") + ")")]
    out["page_cut"] = cut
    return out


def nights_from_series(app) -> tuple:
    """2.2.21 (#44): (nights, messages) for every night of the open Transits series. Each night comes from the
    series' own points (one reduction: same comps and apertures). Its Single-night Tc comes from the fit CSV (or
    else the AAVSO exoplanet report) recorded for it, when that file is still there. A night whose points cannot be
    used (no RA/Dec or site, too few points) is loaded from that file instead. A recorded file that is no longer on
    disk is named in the messages; the other nights load anyway."""
    keys = series_transit_nights(app)
    try:
        radec = app.target_radec_deg()
    except Exception:
        radec = None
    try:
        lat, lon = float(app.lat.get()), float(app.lon.get())
    except Exception:
        lat = lon = None
    try:
        scint = app._scint_setup()
    except Exception:
        scint = None
    try:
        usable = app._usable()
    except Exception:
        usable = [o for o in app.observations if math.isfinite(o.mag)]
    try:
        planet = app.planet_name.get().strip()
    except Exception:
        planet = ""
    nights, messages = [], []
    for key in keys:
        try:
            label = app.night_label(key, short=True)
        except Exception:
            label = key
        files = series_saved_files(app, key)
        missing = [p for p in files.values() if not os.path.isfile(p)]
        present = {k: p for k, p in files.items() if os.path.isfile(p)}
        for p in missing:
            messages.append(f"Night of {label}: {os.path.basename(p)} is not found (moved or deleted)"
                            + ("; the night is loaded from the series' own points." if radec else "."))
        pts = [o for o in usable if o.night == key]
        try:
            n = night_from_points(pts, radec, lat, lon, scint, planet, f"series: night of {label}")
            n["series_night"] = key
            # 2.4.0 (Fable P2-7): the Transit fit page's trims and left-out points for this night: the page's own
            # when it shows this night now, else the rows its saved fit CSV marks as trimmed
            page = getattr(app, "transit_page", None)
            try:
                on_page = (page is not None and getattr(page, "report", None) is None
                           and page.night.get() == key)
            except Exception:
                on_page = False
            if on_page:
                # independent review R2-5: the page's own cuts, even none (taken off since the last fit CSV)
                n = apply_page_cuts(n, list(getattr(page, "_trims", None) or []),
                                    [rec["t"] for rec in (getattr(page, "_left_out", None) or [])
                                     if rec.get("t") is not None],
                                    "the page now")
            elif FIT_CSV_KEY in present:
                try:
                    fcsv = present[FIT_CSV_KEY]
                    when = time.strftime("%d %b %Y %H:%M", time.localtime(os.path.getmtime(fcsv)))
                    n = apply_page_cuts(n, (), fit_csv_cut_times(fcsv, radec),
                                        f"{os.path.basename(fcsv)}, saved {when}")
                except Exception:
                    pass
            for kind in (FIT_CSV_KEY, "exoplanet"):   # the single-night fit's Tc, for the Single-night Tc column
                if kind in present:
                    try:
                        f = load_night(present[kind], radec)
                        if f.get("single_tc"):
                            n["single_tc"], n["single_from"] = f["single_tc"], os.path.basename(present[kind])
                            break
                    except Exception:
                        pass
        except NightError as exc:
            n = None
            for kind in (FIT_CSV_KEY, "exoplanet"):
                if kind in present:
                    try:
                        n = load_night(present[kind], radec)
                        n["series_night"] = key
                        n["source"] = f"series: {os.path.basename(present[kind])}"
                        messages.append(f"Night of {label}: {exc}; loaded from {os.path.basename(present[kind])}.")
                        break
                    except Exception:
                        n = None
            if n is None:
                why = str(exc)
                if missing:
                    why += f", and its file {', '.join(os.path.basename(p) for p in missing)} is not found"
                n = {"kind": "series", "path": "", "source": f"series: night of {label}", "error": why,
                     "t": np.array([]), "notes": [], "planet": planet, "series_night": key}
                messages.append(f"✖ Night of {label} not loaded: {why}.")
        nights.append(n)
    return nights, messages


def _eph_from_planet(p: dict | None) -> dict | None:
    if not p or not p.get("t0") or not p.get("period"):
        return None
    return {"t0": float(p["t0"]), "t0_err": p.get("t0_err"), "period": float(p["period"]),
            "period_err": p.get("period_err"), "t14": p.get("t14"), "source": tc.ephemeris_source(p),
            # review (#18): EXOTIC's QC-XC predicted mid-time for one of the nights, not a measurement
            "is_prediction": "QC-XC" in str(p.get("eph_source") or "")}


class MultiNightWindow:
    """Several nights of one planet: joint fit, timing per epoch, O − C against the input, a typed and the nights'
    own ephemeris, plots and a timing CSV (mid-times; not ExoClock's upload file)."""

    def __init__(self, app, page):
        self.app = app
        self.page = page
        self.nights = []          # loaded files (dicts from load_night; "error" when a file could not be used)
        self.fit = None
        self.analysis = None
        self.eph_alt = None
        self._running = False
        self._fit_sig = None      # 2.4.0 step 9d (#127): what the shown fit was made from
        self._stale = False
        self._token = None
        p = page.current_planet() if page is not None else None
        self.planet = dict(p) if p else None
        win = Toplevel(app)
        self.win = win
        win.title("SHOBS-P — multi-night transit analysis")
        top = ttk.Frame(win, style="Card.TFrame", padding=10)
        top.pack(fill=BOTH, expand=True)
        self.title = StringVar(value="")
        ttk.Label(top, textvariable=self.title, font=(core.UI_FONT, 15, "bold"), style="Card.TLabel").pack(anchor=W)
        hint = ttk.Label(top, style="Hint.TLabel", justify=LEFT, wraplength=900, text=(
            "Fits several nights of one planet together: one transit shape, each night's own mid-transit time and "
            "baseline. Add AAVSO exoplanet reports (SHOBS-P or EXOTIC, .txt) or SHOBS-P transit-fit CSVs "
            "(_transit_fit.csv); the night fitted on the Transit fit page can join them. With a Transits series open, "
            "Use the series' nights loads every night of the series. Then Fit nights."))
        hint.pack(anchor=W, fill=X, pady=(2, 6))
        top.bind("<Configure>", lambda e: hint.configure(wraplength=max(e.width - 30, 300)), add="+")

        row = ttk.Frame(top, style="Card.TFrame")
        row.pack(fill=X)
        self.series_row = row
        ttk.Button(row, text="Add reports or fit CSVs…", command=self.add_files).pack(side=LEFT)
        ttk.Button(row, text="Leave out / put back", command=self.toggle_selected).pack(side=LEFT, padx=(6, 0))
        ttk.Button(row, text="Remove", command=self.remove_selected).pack(side=LEFT, padx=(6, 0))
        self.use_current = BooleanVar(value=bool(page is not None and page.result is not None))
        self.current_check = ttk.Checkbutton(row, text="Include the Transit fit page's night", variable=self.use_current,
                                             command=self.refresh_nights)
        self.current_check.pack(side=LEFT, padx=(14, 0))
        # 2.2.21 (#44): the open Transits series' nights, straight from the series (enabled with 2 or more nights)
        self.series_button = ttk.Button(row, text="Use the series' nights", command=self.load_series_nights)
        self.series_button.pack(side=LEFT, padx=(14, 0))
        self._series_n = 0
        # 2.4.0 fit-in F2 (#79 item 6): one gate for its state (it was set by hand in _series_state)
        tui._gate(app, self.series_button, lambda: "" if self._series_n >= 2 else (
            "Open a Transits series with at least two nights first (Load series on the Input or Output page)."))
        self.series_note = StringVar(value="")
        self.series_note_label = ttk.Label(top, textvariable=self.series_note, style="Card.TLabel", justify=LEFT,
                                           foreground=LEVEL_COLORS["warn"], wraplength=900)
        top.bind("<Configure>", lambda e: self.series_note_label.configure(wraplength=max(e.width - 30, 300)),
                 add="+")
        self._series_state()

        # 2.2.20 (item 1): the results row and the window's own busy bar (lower left; house rule) at the bottom, then
        # everything else in two panes with a draggable divider: the tables and settings above, the plots below
        # (the plots take the free height when the window grows).
        bottom = ttk.Frame(top, style="Card.TFrame")
        bottom.pack(fill=X, side="bottom", pady=(6, 0))
        self.busy = BusyBar(bottom, label_style="Hint.TLabel", frame_style="Card.TFrame")
        self.busy.pack(side=LEFT)
        ttk.Label(bottom, text="Results", style="Hint.TLabel").pack(side=LEFT, padx=(0, 6))
        # 2.4.0 fit-in F4 (sheet sweep, house rule): greyed until the nights are fitted (it was a box: "Fit the
        # nights first."), with the reason on hover
        self.save_csv_button = ttk.Button(bottom, text="Save timing CSV…", style="Accent.TButton",
                                          command=self.save_csv)
        self.save_csv_button.pack(side=LEFT)
        self.save_png_button = ttk.Button(bottom, text="Save plot PNG…", command=self.save_png)
        self.save_png_button.pack(side=LEFT, padx=6)
        for b_ in (self.save_csv_button, self.save_png_button):
            tui._gate(app, b_, self._save_why, busy=False)   # 2.4.0 step 9d (#127): also greyed when out of date
            if getattr(app, "gates", None) is None:   # an app without gates: greyed by hand (see _saves_state)
                b_.state(["disabled"])
        # 2.2.20 (item 5): the joint fit's corner plot (enabled once the nights are fitted)
        self.corner_button = ttk.Button(bottom, text="Corner plot…", command=self.open_corner)
        self.corner_button.pack(side=LEFT)
        self.corner_button.state(["disabled"])
        # 2.4.0 step 9d (Fable): the same gate as the saves (the reason on hover: not fitted yet, or out of date)
        tui._gate(app, self.corner_button, self._save_why, busy=False)
        self._corner_windows = []
        ttk.Button(bottom, text="Close", command=self.close).pack(side=RIGHT)
        panes = ttk.PanedWindow(top, orient="vertical")
        panes.pack(fill=BOTH, expand=True, pady=(6, 0))
        self.panes = panes
        upper = ttk.Frame(panes, style="Card.TFrame")
        lower = ttk.Frame(panes, style="Card.TFrame")
        panes.add(upper, weight=0)
        panes.add(lower, weight=1)
        self.upper = upper

        cols = ("use", "night", "source", "points", "filter", "single", "status")
        tbox = ttk.Frame(upper, style="Card.TFrame")
        tbox.pack(fill=X, pady=(0, 2))
        self.tree = ttk.Treeview(tbox, columns=cols, show="headings", height=4, selectmode="extended")
        for col, label, width, stretch in (("use", "Use", 44, False), ("night", "Night", 110, False),
                                           ("source", "File", 230, True), ("points", "Points", 60, False),
                                           ("filter", "Filter", 60, False),
                                           ("single", "Single-night Tc (BJD_TDB)", 190, False),
                                           ("status", "Status", 420, True)):
            tui._col(self.tree, col, label, width, stretch=stretch)
        # 2.2.20 (item 1): the File and Status columns give way and stretch (Status was cut off); the sideways
        # scroll bar reaches the rest, and the line under the table spells out every caution in full.
        for col, least in (("source", 110), ("status", 200)):
            try:
                self.tree.column(col, minwidth=least)
            except Exception:
                pass
        hbar = ttk.Scrollbar(tbox, orient="horizontal", command=self.tree.xview)
        self.tree.configure(xscrollcommand=hbar.set)
        for lvl, color in LEVEL_COLORS.items():
            self.tree.tag_configure(lvl, foreground=color)
        self.tree.pack(fill=X)
        hbar.pack(fill=X)
        try:
            self.tree.bind("<Double-1>", lambda _e: self.toggle_selected())
        except Exception:
            pass
        # 2.2.20 (#45): the nights' cautions in full, and the way to fit every night the same way
        nbox = ttk.Frame(upper, style="Card.TFrame")
        nbox.pack(fill=X, pady=(0, 2))
        self.night_note = StringVar(value="")
        # 2.4.0 fit-in F4 (m655, m660): plain notes (no ⚠, no button): the fit handles both cases by itself
        self.night_note_label = ttk.Label(nbox, textvariable=self.night_note, style="Card.TLabel",
                                          foreground=LEVEL_COLORS["info"], justify=LEFT, wraplength=700)
        self.night_note_label.pack(side=LEFT, anchor=W, fill=X, expand=True)
        top.bind("<Configure>", lambda e: self.night_note_label.configure(wraplength=max(e.width - 40, 300)),
                 add="+")

        eph = ttk.Frame(upper, style="Card.TFrame")
        eph.pack(fill=X, pady=(2, 2))
        self.eph_text = StringVar(value="")
        ttk.Label(eph, text="Input ephemeris", style="Card.TLabel", font=(core.UI_FONT, 10, "bold")).pack(side=LEFT)
        ttk.Label(eph, textvariable=self.eph_text, style="Card.TLabel").pack(side=LEFT, padx=(6, 6))
        self.lookup_button = ttk.Button(eph, text="Look up (NASA Exoplanet Archive)", command=self.lookup)
        self.lookup_button.pack(side=LEFT)
        self._lookup_running = 0      # lookups not answered yet (2.4.0 fit-in F2, m681)
        self._lookup_outcome = None   # m698: "found", "no_t0" (the archive has no T0) or "failed"; None = none made
        tui._gate(app, self.lookup_button, lambda: "Looking up the planet…" if self._lookup_running else (
            "" if self.planet_name() else "Add a night first (its report names the planet), or enter the planet on "
                                          "the Input page."), busy=False)
        alt = ttk.Frame(upper, style="Card.TFrame")
        alt.pack(fill=X, pady=(2, 2))
        ttk.Label(alt, text="Alternative ephemeris", style="Card.TLabel", font=(core.UI_FONT, 10, "bold")).pack(side=LEFT)
        self.alt_vars = {k: StringVar(value="") for k in ("t0", "t0_err", "period", "period_err", "source")}
        for key, label, width in (("t0", "T0 (BJD_TDB)", 16), ("t0_err", "±", 10), ("period", "P (d)", 14),
                                  ("period_err", "±", 11), ("source", "Source", 18)):
            ttk.Label(alt, text=label, style="Card.TLabel").pack(side=LEFT, padx=(8 if label != "±" else 2, 2))
            box = ttk.Entry(alt, textvariable=self.alt_vars[key], width=width)
            box.pack(side=LEFT)
            try:
                box.bind("<Return>", lambda _e: self.apply_alt())
            except Exception:
                pass
        ttk.Button(alt, text="Apply", command=self.apply_alt).pack(side=LEFT, padx=(8, 0))
        ttk.Button(alt, text="Clear", command=self.clear_alt).pack(side=LEFT, padx=(4, 0))
        self.alt_text = StringVar(value="Optional: e.g. Exoplanet Watch's or ExoClock's current ephemeris, typed or "
                                        "pasted; T0 as a full BJD_TDB (or reduced, BJD − 2,400,000); blank ± = not "
                                        "known.")
        ttk.Label(upper, textvariable=self.alt_text, style="Hint.TLabel").pack(anchor=W)

        opts = ttk.Frame(upper, style="Card.TFrame")
        opts.pack(fill=X, pady=(6, 2))
        self.detrend_airmass = BooleanVar(value=page_airmass_default(page))
        self.detrend_time = BooleanVar(value=bool(page.detrend_time.get()) if page is not None else False)
        ttk.Label(opts, text="Detrend", style="Card.TLabel").pack(side=LEFT)
        # 2.4.0 fit-in F4 (#103 for Multi-night; John 26 Nov): the Transit fit page's choices, Auto (BIC) first:
        # each night gets the baseline its own BIC test picks (the time curve, quadratic, is the most). The two
        # boxes of before (airmass, time slope) are read-only mirrors of the choice now.
        self.detrend = StringVar(value=tc.detrend_label(DETREND_DEFAULT))
        self.detrend_box = ttk.Combobox(opts, textvariable=self.detrend, state="readonly", width=30, values=[
            tc.DETREND_AUTO_LABEL] + [lab for _k, lab, _f in tc.DETREND_CHOICES])
        self.detrend_box.pack(side=LEFT, padx=(4, 0))
        try:
            self.detrend_box.bind("<<ComboboxSelected>>", lambda _e: self._detrend_clicked())
        except Exception:
            pass
        self._sync_detrend_mirrors()
        # 2.4.0 fit-in F4 (m660): ticked by itself when the nights are in more than one filter, until the user
        # sets it by hand (_per_filter_by_hand)
        self.per_filter = BooleanVar(value=False)
        self._per_filter_by_hand = False
        self.per_filter_check = ttk.Checkbutton(opts, text=PER_FILTER_LABEL, variable=self.per_filter,
                                                command=self._per_filter_clicked)
        self.per_filter_check.pack(side=LEFT, padx=(12, 0))
        tui._gate(app, self.per_filter_check, lambda: "" if len(known_filters(getattr(self, "_shown", []))) > 1 else
                  "The nights in use are all in one filter.", busy=False)
        ttk.Label(opts, text="MCMC", style="Card.TLabel").pack(side=LEFT, padx=(14, 4))
        self.mcmc = StringVar(value=next(iter(MN_MCMC_CHOICES)))
        ttk.Combobox(opts, textvariable=self.mcmc, values=list(MN_MCMC_CHOICES), width=22,
                     state="readonly").pack(side=LEFT)
        self.fit_button = ttk.Button(opts, text="Fit nights", style="Accent.TButton", command=self.run_fit)
        self.fit_button.pack(side=LEFT, padx=10)
        # 2.4.0 fit-in F2 (#79 item 6): greyed while a job runs (this fit or one in the main window). A press while
        # the planet is being looked up waits for it (m681).
        tui._gate(app, self.fit_button, self._fit_why)   # Fable review S-2: also its own needs, said on hover
        ttk.Button(opts, text="Cancel", command=self.cancel).pack(side=LEFT)
        # 2.2.20 (busy bar): the result line only (✔ / ✖ / counts); the delay itself shows in the busy bar below
        self.prog_text = StringVar(value="")
        ttk.Label(upper, textvariable=self.prog_text, style="Hint.TLabel").pack(anchor=W, pady=(4, 2))

        tcols = ("epoch", "night", "tc", "oc_in", "oc_alt", "oc_own", "flag")
        self.ttree = ttk.Treeview(upper, columns=tcols, show="headings", height=3)
        for col, label, width, stretch in (("epoch", "Epoch", 60, False), ("night", "Night", 110, False),
                                           ("tc", "Tc (BJD_TDB) ± min", 190, False),
                                           ("oc_in", "O − C input (min, σ)", 170, False),
                                           ("oc_alt", "O − C alternative", 160, False),
                                           ("oc_own", "O − C own fit", 150, False),
                                           ("flag", "Flag", 80, True)):
            tui._col(self.ttree, col, label, width, stretch=stretch)
        self.ttree.tag_configure("warn", foreground="#b35c00")
        self.ttree.pack(fill=X, pady=(4, 2))
        # 2.4.0 step 9d (#126, beta, Joanna): a Tc set by its window is left out of the updated ephemeris by
        # default; this puts it back (greyed, with the reason on hover, when no night is window-bound)
        self.use_bound = BooleanVar(value=False)
        self.use_bound_check = ttk.Checkbutton(upper, text="Use window-bound nights in the updated ephemeris",
                                               variable=self.use_bound, command=self._analyse)
        self.use_bound_check.pack(anchor=W)
        tui._gate(app, self.use_bound_check, lambda: "" if (self.fit or {}).get("tc_bound") else
                  "No night's Tc is set by its window in this fit.", busy=False)
        self.use_bound_check.state(["disabled"])
        # The plain-words reading (on time / the ephemeris is out of date / outliers) right under the table.
        rbox = ttk.Frame(upper, style="Card.TFrame")
        rbox.pack(fill=X, pady=(2, 2))
        self.reading = Text(rbox, height=3, wrap="word", font=(core.UI_FONT, 10), relief="flat", bg="#ffffff")
        for lvl, color in LEVEL_COLORS.items():
            self.reading.tag_configure(lvl, foreground=color)
        rscroll = ttk.Scrollbar(rbox, orient="vertical", command=self.reading.yview)
        self.reading.configure(yscrollcommand=rscroll.set)
        rscroll.pack(side=RIGHT, fill="y")
        self.reading.pack(side=LEFT, fill=X, expand=True)

        # Plots and the full summary (shape, the ephemerides each O − C column uses, notes) in two tabs.
        tabs = ttk.Notebook(lower)
        tabs.pack(fill=BOTH, expand=True, pady=(4, 0))
        self.tabs = tabs
        plot_tab = ttk.Frame(tabs, style="Card.TFrame")
        text_tab = ttk.Frame(tabs, style="Card.TFrame")
        tabs.add(plot_tab, text="Plots")
        tabs.add(text_tab, text="Summary and ephemerides")
        self.summary = Text(text_tab, height=10, width=60, wrap="word", font=(core.UI_FONT, 10), relief="flat",
                            bg="#ffffff")
        for lvl, color in LEVEL_COLORS.items():
            self.summary.tag_configure(lvl, foreground=color)
        self.summary.tag_configure("head", font=(core.UI_FONT, 10, "bold"))
        sscroll = ttk.Scrollbar(text_tab, orient="vertical", command=self.summary.yview)
        self.summary.configure(yscrollcommand=sscroll.set)
        sscroll.pack(side=RIGHT, fill="y")
        self.summary.pack(fill=BOTH, expand=True)
        # 2.2.20 (item 1): "Pop out" opens the plots in a window of their own (any size; several screens)
        pbar = ttk.Frame(plot_tab, style="Card.TFrame")
        pbar.pack(fill=X, side="top")
        self.popout_button = ttk.Button(pbar, text="Pop out", command=self.pop_out)
        self.popout_button.pack(side=RIGHT)
        ttk.Label(pbar, text="Drag the bar above the tabs to give the plots more room, or pop them out.",
                  style="Hint.TLabel").pack(side=LEFT)
        self.fig = None
        self._popouts = []
        if Figure is not None:
            self.fig = Figure(figsize=(11, 5.4), dpi=100, facecolor="#ffffff", layout="constrained")
            self.canvas = FigureCanvasTkAgg(self.fig, master=plot_tab)
            # 2.2.20 (item 1): only a small request; the canvas fills its tab and follows every resize
            self.canvas.get_tk_widget().configure(width=520, height=280)
            self.canvas.get_tk_widget().pack(fill=BOTH, expand=True)
            follow_resize(self.canvas, self._draw)
            self._placeholder("Add nights, then Fit nights.")
        try:
            win.protocol("WM_DELETE_WINDOW", self.close)
        except Exception:
            pass
        self._show_planet()
        self.refresh_nights()
        win.after_idle(self._first_size)
        if self.planet and not _eph_from_planet(self.planet):
            self.lookup()


    # ---- planet and ephemerides ---------------------------------------------------------------------------------
    def planet_name(self) -> str:
        if self.planet and self.planet.get("name"):
            return self.planet["name"]
        named = [n for n in self.nights if n.get("planet")]
        return named[0]["planet"] if named else ""

    def eph_in(self) -> dict | None:
        return _eph_from_planet(self.planet)

    def _show_planet(self):
        name = self.planet_name()
        self.title.set(f"Multi-night transit analysis: {name}" if name else "Multi-night transit analysis")
        e = self.eph_in()
        if e:
            te = f" ± {e['t0_err'] * 1440:.2f} min" if e.get("t0_err") is not None else " (± not given)"
            pe = f" ± {e['period_err']:.7f}" if e.get("period_err") is not None else " (± not given)"
            # 2.2.21 (#44): say where it came from (the open series keeps the planet's lookup with it)
            kept = " (kept with the series)" if getattr(self, "_from_series", False) else ""
            self.eph_text.set(f"T0 {e['t0']:.5f}{te}, P {e['period']:.7f}{pe} d — {e['source']}{kept}")
        elif self.planet and self.planet.get("period"):
            self.eph_text.set(f"P {self.planet['period']:.7f} d; no T0, so no O − C against it (Look up)")
        else:
            self.eph_text.set("none yet: Look up, or enter the planet on the Input page")

    def lookup(self):
        name = self.planet_name()
        if not name:
            # 2.4.0 fit-in F2: Look up is greyed with these words until a planet is named
            self.prog_text.set("Add a night first (its report names the planet), or enter the planet on the Input "
                               "page.")
            return
        self._lookup_tok = self.busy.begin(f"Looking up {name} at the NASA Exoplanet Archive…")
        self._lookup_running = getattr(self, "_lookup_running", 0) + 1   # 2.4.0 fit-in F2 (m681): Fit waits for it
        app = self.app

        def work():
            try:
                got = tc.lookup_planet(name)
                app.call_ui(self._looked_up, name, got, "")
            except Exception as exc:
                app.call_ui(self._looked_up, name, None, str(exc).splitlines()[0] if str(exc) else type(exc).__name__)

        threading.Thread(target=work, daemon=True).start()

    def _looked_up(self, name, got, why):
        if getattr(self, "_closed", False):
            return
        self.busy.end(getattr(self, "_lookup_tok", None))
        self._lookup_running = max(0, int(getattr(self, "_lookup_running", 0)) - 1)
        queued = getattr(self, "_fit_after_lookup", False) if not self._lookup_running else False
        if queued:
            self._fit_after_lookup = False
            # 2.4.0 fit-in F2 review (S3): the queue is for the planet named when Fit nights was pressed
            if isinstance(queued, str) and norm_name(queued) != norm_name(self.planet_name()):
                queued = False
                self._queue_note = ("Fit nights called off: the planet changed while it waited for the ephemeris. "
                                    "Press Fit nights again for this planet.")
        # m698: what the lookup found, for the summary's ephemeris line
        self._lookup_outcome = ("found" if got and got.get("period") and got.get("t0") else
                                "no_t0" if got and got.get("period") else "failed")
        if got and got.get("period"):
            if self.planet and norm_name(self.planet.get("name")) == norm_name(got.get("name")) \
                    and self.planet.get("period"):
                # keep the shape priors the page used; take the (most precise) ephemeris and position
                self.planet.update({k: got.get(k) for k in ("t0", "t0_err", "period", "period_err", "ra", "dec",
                                                              "reference", "source") if got.get(k) is not None})
                self.planet.pop("eph_source", None)
                # 2.4.0 (30 Dec): the lookup's T0 and period now, not typed ones; one it did not give stays the user's
                got_now = {w for w, key in (("T0", "t0"), ("t0", "t0"), ("period", "period")) if got.get(key) is not None}
                for k in ("eph_typed", "typed_over"):
                    left = [w for w in self.planet.pop(k, None) or () if w not in got_now]
                    if left:
                        self.planet[k] = left
                self.planet["from_cache"] = got.get("from_cache")   # 2.2.21 (#21): "from cache (fetched …)"
                # review (#18): a planet from a report lacks Teff (limb darkening), b and the rest: fill what is
                # missing from the lookup, never overwrite what the page or the report gave.
                for k in ("teff", "logg", "b", "b_err", "k", "k_err", "t14", "a_rs", "a_rs_err", "inc", "host",
                          "depth", "tic"):
                    if self.planet.get(k) is None and got.get(k) is not None:
                        self.planet[k] = got[k]
            else:
                self.planet = dict(got)
            self.prog_text.set(f"Ephemeris: {tc.ephemeris_source(self.planet)}.")
        else:
            self.prog_text.set(f"⚠ No ephemeris found for {name}" + (f" ({why})" if why else "")
                               + "; type one as the alternative to see O − C.")
        self._show_planet()
        self._reload_failed()
        self.refresh_nights()
        note, self._queue_note = getattr(self, "_queue_note", ""), ""
        if note:
            self.prog_text.set(note)
        if queued:
            # 2.4.0 fit-in F2 (m681): Fit nights was pressed during the lookup: it runs now; after a failed lookup
            # its own message says what is missing
            self.run_fit()

    def drop_queued_fit(self) -> bool:
        """2.4.0 fit-in F2 review (S3): call off a Fit nights waiting for the lookup (Cancel). True when one was."""
        if not getattr(self, "_fit_after_lookup", False):
            return False
        self._fit_after_lookup = False
        try:
            self.prog_text.set("Fit nights called off (it was waiting for the ephemeris).")
        except Exception:
            pass
        return True

    def _reload_failed(self):
        """Review (#18): files refused for want of the star's RA/Dec (JD_UTC times) load again once it is known."""
        if self._radec() is None:
            return
        for i, n in enumerate(list(self.nights)):
            if n.get("error") and "RA/Dec" in n["error"] and n.get("path"):
                try:
                    self.nights[i] = load_night(n["path"], self._radec())
                except Exception as exc:
                    n["error"] = str(exc)

    def apply_alt(self):
        v = self.alt_vars
        if not v["t0"].get().strip() and not v["period"].get().strip():
            self.clear_alt()
            return
        try:
            self.eph_alt = parse_ephemeris(v["t0"].get(), v["t0_err"].get(), v["period"].get(), v["period_err"].get(),
                                           v["source"].get())
        except ValueError as exc:
            # 2.4.0 fit-in F4 (m673): the expected form beside the reason
            self.alt_text.set(f"✖ Alternative ephemeris not used: {exc}. {ALT_EPH_FORM}")
            return
        e = self.eph_alt
        self._keep_alt_in_series()   # 2.2.21 (#44)
        self.alt_text.set("✔ Alternative ephemeris: " + eph_line(e).replace("+/-", "±") + f" — {e['source']}"
                          + (f" ({e['note']})" if e.get("note") else "")
                          + ("" if e.get("t0_err") is not None else "; no T0 ± given, so its O − C σ is the fit's only"))
        self._analyse()

    def clear_alt(self):
        for var in self.alt_vars.values():
            var.set("")
        self.eph_alt = None
        self.alt_text.set("No alternative ephemeris.")
        self._keep_alt_in_series()   # 2.2.21 (#44)
        self._analyse()

    def _keep_alt_in_series(self):
        """2.2.21 (#44): with the series' nights loaded, the typed (alternative) ephemeris is kept in the series
        (saved with it when it has a file), so the next Fit the series' nights… compares with the same one."""
        if not getattr(self, "_from_series", False) or not series_transit_nights(self.app):
            return
        typed = {k: v.get().strip() for k, v in self.alt_vars.items()} if self.eph_alt else None
        if typed == getattr(self.app, "multinight_alt_eph", None):
            return
        self.app.multinight_alt_eph = typed
        if getattr(self.app, "series_path", ""):
            try:
                # 2.2.21 review: with the series' own site and observer (nit j), not the Input page's
                override = self.app._report_series_override() if hasattr(self.app, "_report_series_override") else None
                # re-review 4: bookkeeping, so never the cleared-comp question (it could re-derive the nights)
                if self.app._write_series(self.app.series_path, override, ask=False) is None and \
                        self.app._other_version_words():
                    self.app.log("Multi-night: the alternative ephemeris is kept in the open series;"
                                 + self.app._other_version_words(), keep_status=True)   # 2.4.0 (review S2)
            except Exception as exc:
                self.app.log(f"Multi-night: the alternative ephemeris was not saved in the series ({exc}).")

    # ---- nights -------------------------------------------------------------------------------------------------
    def _radec(self):
        p = self.planet or {}
        if p.get("ra") is not None and p.get("dec") is not None:
            return float(p["ra"]), float(p["dec"])
        info = getattr(self.app, "planet_info", None) or {}
        names = {norm_name(self.planet_name())} - {""}
        if names & ({norm_name(info.get("name")), norm_name(info.get("host"))} - {""}) and info.get("ra") is not None:
            return float(info["ra"]), float(info["dec"])
        mine = {norm_name(self.app.planet_name.get()), norm_name(self.app.star_id.get())} - {""} \
            if hasattr(self.app, "planet_name") else set()
        host = norm_name((self.planet or {}).get("host"))
        if names & mine or (host and host in mine):
            try:
                return self.app.target_radec_deg()
            except Exception:
                return None
        return None

    def _start_dir(self):
        """Where Add files opens (2.4.0 step 9, M6 review N5): the folder of the last night added, else the app's Output
        folder, else SHOBS-DATA's library, else the picker's own default."""
        for n in reversed(self.nights):
            d = os.path.dirname(str(n.get("path") or ""))
            if d and os.path.isdir(d):
                return d
        try:
            out = self.app.output_folder()   # Fable review S-9: the default beside Lights too
        except Exception:
            out = ""
        if out and os.path.isdir(out):
            return out
        return data_link.library() or None

    def add_files(self, paths=None):
        if paths is None:
            paths = filedialog.askopenfilenames(parent=self.win, title="AAVSO exoplanet reports or transit-fit CSVs",
                                                initialdir=self._start_dir(),   # 2.4.0 step 9 (DATA M6)
                                                filetypes=[("Reports and fit CSVs", "*.txt *.csv"),
                                                           ("All files", "*.*")])
        for path in list(paths or []):
            if any(os.path.abspath(n.get("path", "")) == os.path.abspath(path) for n in self.nights):
                continue
            try:
                night = load_night(path, self._radec())
            except Exception as exc:
                night = {"kind": "file", "path": path, "source": os.path.basename(path), "error": str(exc),
                         "t": np.array([]), "notes": [], "planet": getattr(exc, "planet", ""),
                         "host": getattr(exc, "host", "")}
            self.nights.append(night)
            if self.planet is None and night.get("planet"):
                rp = night.get("report_planet") or {"name": night["planet"]}
                self.planet = dict(rp) if rp.get("period") else None
                if self.planet is not None:
                    # independent review R2-11: one night's saved priors (its filter's limb darkening, its b) are
                    # never the whole joint fit's
                    self.planet.pop("saved_priors", None)
                if self.planet is None:
                    self.planet = {"name": night["planet"]}
        self._show_planet()
        self.refresh_nights()
        if self.planet and not self.eph_in() and self.planet_name():
            self.lookup()

    # ---- 2.2.21 (#44): the open Transits series --------------------------------------------------------------------
    def _series_state(self):
        """Enable "Use the series' nights" when a Transits series with 2 or more nights is open."""
        n = len(series_transit_nights(self.app))
        self._series_n = n
        tui._refresh_gates(self.app)
        gates = getattr(self.app, "gates", None)
        if gates is None or not gates.is_gated(self.series_button):   # a stand-in app (tests): by hand
            try:
                self.series_button.state(["!disabled"] if n >= 2 else ["disabled"])
            except Exception:
                pass
        return n

    def load_series_nights(self):
        """2.2.21 (#44): one row per night of the open Transits series (the series' own points; see
        nights_from_series), replacing series rows loaded before. Files added by hand stay. The Transit fit page's
        night is unticked (it is one of these nights)."""
        if self._series_state() < 2:
            # 2.4.0 fit-in F2 review (N2): the button is greyed with these words; a silent backstop (a line, no box)
            self.prog_text.set("Open a Transits series with at least two nights first (Load series on the Input or "
                               "Output page).")
            return []
        nights, messages = nights_from_series(self.app)
        self.nights = [n for n in self.nights if n.get("kind") != "series" and not n.get("series_night")] + nights
        self.use_current.set(False)
        self._from_series = True
        typed = getattr(self.app, "multinight_alt_eph", None)
        if isinstance(typed, dict) and not self.eph_alt:   # the series' alternative ephemeris, typed last time
            for k, var in self.alt_vars.items():
                var.set(str(typed.get(k) or ""))
            self.apply_alt()
        self.series_note.set("\n".join(messages))
        if messages and not self.series_note_label.winfo_manager():
            self.series_note_label.pack(anchor=W, fill=X, pady=(0, 4), after=self.series_row)
        elif not messages:
            self.series_note_label.pack_forget()
        for m in messages:
            self.app.log("Multi-night: " + m.lstrip("⚠✖ "))
        self._show_planet()
        self.refresh_nights()
        if self.planet and not self.eph_in() and self.planet_name():
            self.lookup()
        return nights

    def _all_nights(self) -> list:
        out = []
        r = getattr(self.page, "result", None) if self.page is not None else None
        if self.use_current.get() and r is not None:
            try:
                if (self.page.report or {}).get("date_type") == "JD_UTC":
                    raise NightError("the page's " + JD_UTC_NO_RADEC)
                own = str((self.page.report or {}).get("date_type") or "BJD_TDB")
                if own not in ("BJD_TDB", "JD_UTC"):   # 2.4.0 fit-in F4 (m812): a system SHOBS-P does not convert
                    raise NightError(f"the page's report has {own} times, which SHOBS-P does not convert (it reads "
                                     "BJD_TDB, HJD_UTC and JD_UTC): save the report with one of those")
                cur = night_from_result(r, getattr(self.page, "meta_for_files", {}), "Transit fit page")
                if tui._state(r.get("verdict")) == "none":
                    raise NightError("the page's fit found no transit")
            except Exception as exc:
                cur = {"kind": "current", "source": "Transit fit page", "error": str(exc), "t": np.array([]),
                       "notes": []}
            cur["user_off"] = getattr(self, "_current_off", False)
            out.append(cur)
        return out + self.nights

    def detrend_key(self) -> str:
        """'auto' or a transit_core.DETREND_CHOICES key, from the Detrend box."""
        text = self.detrend.get()
        if text == tc.DETREND_AUTO_LABEL:
            return tc.DETREND_AUTO
        for key, label, _f in tc.DETREND_CHOICES:
            if text == label:
                return key
        return tc.DETREND_OLD_LABELS.get(text, DETREND_DEFAULT)

    def set_detrend(self, key: str):
        self.detrend.set(tc.detrend_label(key))
        self._detrend_clicked()

    def _sync_detrend_mirrors(self):
        key = self.detrend_key()
        da, dt, _dq = (True, False, False) if key == tc.DETREND_AUTO else tc.detrend_flags(key)
        self.detrend_airmass.set(bool(da))
        self.detrend_time.set(bool(dt))

    def _detrend_clicked(self):
        self._sync_detrend_mirrors()
        self.refresh_nights()

    def _per_filter_clicked(self):
        self._per_filter_by_hand = True
        self.refresh_nights()

    def refresh_nights(self):
        nights = self._all_nights()
        da = bool(self.detrend_airmass.get())
        check_nights(nights, self.planet_name(), self.eph_in(), da)
        # 2.4.0 fit-in F4 (m660): more than one filter: a depth per filter unless the user chose otherwise
        many = per_filter_default(nights)
        if not self._per_filter_by_hand or not many:
            self.per_filter.set(many)
        check_nights(nights, self.planet_name(), self.eph_in(), da, bool(self.per_filter.get()))
        self._shown = nights
        self.tree.delete(*self.tree.get_children())
        self._iids = {}
        for n in nights:
            single = n.get("single_tc")
            if single:
                stext = f"{single[0]:.5f} ± {single[1] * 1440:.2f} min"
            elif n.get("single_busy"):
                stext = "fitting…"
            else:
                stext = n.get("single_why", "")
            iid = self.tree.insert("", END, tags=(n["status"][0],), values=(
                "✔" if n.get("use") else "—", night_label(n) if len(n.get("t", [])) else "",
                n.get("source", ""), len(n.get("t", [])) or "", n.get("filter", ""), stext, n["status"][1]))
            self._iids[iid] = n
        # 2.4.0 fit-in F4 (m655, m660): one plain note under the table (it was a ⚠ per night and a button)
        mixed = mixed_airmass(nights, da)
        note = [no_airmass_note([night_label(n) for n in mixed], self.detrend_key())] if mixed else []
        note.append(mixed_filter_note(nights, bool(self.per_filter.get())))
        self.night_note.set(" ".join(x for x in note if x))
        self._fill_single_tc(nights)
        try:
            self.tree.configure(height=min(max(len(nights), 3), 8))
        except Exception:
            pass
        try:   # greyed with one filter (the gate gives the reason on hover; this covers an app without gates)
            self.per_filter_check.state(["!disabled"] if many else ["disabled"])
        except Exception:
            pass
        tui._refresh_gates(self.app)
        n_use = sum(1 for n in nights if n.get("use"))
        if not self._running:
            # 2.4.0 fit-in F4 (m677): always "ready": a night without airmass needs nothing from the user
            self.prog_text.set(f"{n_use} night{'s' if n_use != 1 else ''} ready" + (": add at least two to fit."
                                                                                     if n_use < 2 else "."))
        self._check_stale(nights)

    def _check_stale(self, nights):
        """2.4.0 step 9d (#127, beta, Joanna): after Leave out / put back, Remove, Add, the Transit-page night, the
        detrend choice or depth-per-filter, a fit that no longer matches the window is marked out of date: a plain
        line, its plots marked, and Save timing CSV / Save plot PNG / Corner plot grayed until Fit nights runs again
        (they would have saved the old fit). Going back to exactly the fitted set clears the mark."""
        if not self.fit or self._fit_sig is None:
            return
        stale = fit_inputs_sig(nights, self.detrend_key(), bool(self.per_filter.get()), self.planet) != self._fit_sig
        changed = stale != self._stale
        self._stale = stale
        if self._running:
            # Fable 9d: mid-run, only remember it (the old plots must not come back over "Fitting…", nor the saves
            # light up); _done checks again when the new fit lands
            return
        if stale:
            self.prog_text.set(STALE_FIT)
        elif changed:
            self.prog_text.set(f"✔ Fit up to date: {len(self.fit['nights'])} nights.")
        if changed:
            self._saves_state()
            self._draw()
            for cw in list(getattr(self, "_corner_windows", [])):
                try:
                    cw.refresh_state()
                except Exception:
                    pass

    TWO_NIGHTS = "A joint fit needs at least two usable nights of the same planet (see the Status column)."
    NO_PERIOD = "The planet's period is not known yet: press Look up first."

    def _fit_why(self) -> str:
        """Fable review S-2: why Fit nights cannot work ('' = live). The table's own Status column decides."""
        if self._running:
            return "The nights are being fitted."
        if sum(1 for n in (getattr(self, "_shown", None) or []) if n.get("use")) < 2:
            return self.TWO_NIGHTS
        planet = getattr(self, "planet", None)
        if (not planet or not planet.get("period")) and not getattr(self, "_lookup_running", False):
            return self.NO_PERIOD
        return ""

    def _save_why(self) -> str:
        """2.4.0 step 9d (#127): why the saves are grayed ('' = live)."""
        if not self.fit:
            return FIT_NIGHTS_FIRST
        if getattr(self, "_running", False):   # Fable 9d: a new fit is on its way (the old one may be replaced)
            return "A fit is running: wait for it to finish."
        if getattr(self, "_stale", False):
            return STALE_SAVE
        return ""

    def _fill_single_tc(self, nights):
        """2.2.20 (#45): the Single-night Tc column for a file that does not carry one (an older fit CSV): a quick
        least-squares fit of that night alone (in the background; the same baseline choices as the window), once per
        file. Needs the planet's period."""
        if getattr(self, "_closed", False) or not self.planet or not self.planet.get("period"):
            return
        key = self.detrend_key()
        for n in nights:   # 2.2.20 (review): a quick fit made with other baseline choices is redone
            if (n.get("single_from") == "a quick fit of this night alone" and not n.get("single_busy")
                    and n.get("single_choice") != key):
                n["single_tc"], n["single_from"], n["single_why"] = None, "", ""
        # 2.2.21 (#44): a series night with no fit CSV or report recorded gets the same quick fit
        todo = [n for n in nights if n.get("use") and not n.get("single_tc") and not n.get("single_busy")
                and not n.get("single_why") and n.get("kind") in ("csv", "series") and len(n.get("t", [])) >= MIN_POINTS]
        if not todo:
            return
        planet = dict(self.planet, ld_band=_majority_filter(todo))
        for n in todo:
            n["single_busy"] = True
            n["single_choice"] = key
        tok = self.busy.begin(f"Fitting {len(todo)} night{'s' if len(todo) != 1 else ''} alone for the "
                              "Single-night Tc column…")
        app = self.app

        def work():
            out = []
            for n in todo:
                try:
                    out.append((n, fit_process.call(quick_single_tc, n, planet, detrend=key,
                                                                 fallback_note=lambda w: app.call_ui(self.prog_text.set, w)), ""))
                except Exception as exc:
                    out.append((n, None, str(exc).splitlines()[0] if str(exc) else type(exc).__name__))
            app.call_ui(self._single_done, tok, out)

        threading.Thread(target=work, daemon=True).start()

    def _single_done(self, tok, out):
        if getattr(self, "_closed", False):
            return
        self.busy.end(tok)
        for n, single, why in out:
            n["single_busy"] = False
            if single is not None:
                n["single_tc"] = single
                n["single_from"] = "a quick fit of this night alone"
            else:
                n["single_why"] = "not fitted"
                self.app.log(f"Multi-night: {n.get('source')}: the quick single-night fit failed ({why}).")
        self.refresh_nights()

    def _selected(self) -> list:
        try:
            return [self._iids[i] for i in self.tree.selection() if i in self._iids]
        except Exception:
            return []

    def toggle_selected(self):
        for n in self._selected():
            if n.get("kind") == "current":
                self._current_off = not getattr(self, "_current_off", False)
            elif n.get("use") and n.get("twin_on") and n.get("twin_of"):
                n["twin_on"] = False                           # back to its default: left out as a second reduction
            elif n.get("use"):
                n["user_off"], n["twin_on"] = True, False      # leave it out
            else:
                # put it back: one press, whatever left it out by default (by hand, "no transit measured", the same
                # observation reduced again); a night left out for another planet or too few points stays out
                n["user_off"] = False
                if n.get("twin_of"):
                    n["twin_on"] = True
        self.refresh_nights()

    def remove_selected(self):
        sel = self._selected()
        for n in sel:
            if n.get("kind") == "current":
                self.use_current.set(False)
            elif n in self.nights:
                self.nights.remove(n)
        self.refresh_nights()

    # ---- fit ----------------------------------------------------------------------------------------------------
    def run_fit(self):
        if self._running:
            return
        nights = self._all_nights()
        check_nights(nights, self.planet_name(), self.eph_in(), bool(self.detrend_airmass.get()),
                     bool(self.per_filter.get()))
        use = [n for n in nights if n.get("use")]
        if len(use) < 2:   # S-2: greyed with this reason; a backstop only
            self.prog_text.set(self.TWO_NIGHTS)
            return
        if not self.planet or not self.planet.get("period"):
            if getattr(self, "_lookup_running", False):
                # 2.4.0 fit-in F2 (m681): the lookup that runs by itself is not in yet: the fit waits for it
                self._fit_after_lookup = self.planet_name() or True   # review S3: tied to this planet
                self.prog_text.set("Fit nights: waiting for the ephemeris…")
                return
            self.prog_text.set(self.NO_PERIOD)   # S-2: greyed with this reason; a backstop only
            return
        # 2.2.20 (busy bar): only this window's own bar shows (bar=False skips the main window's)
        if not self.app._start_job("Multi-night transit fit…", bar=False):
            return
        try:
            self._start_fit_thread(use)
        except Exception:
            # 2.2.20 (review): nothing may leave the run lock or the busy bar stuck
            self._running = False
            self._saves_state()
            self.busy.end(getattr(self, "_fit_tok", None))
            self.app._end_job()
            raise

    def _start_fit_thread(self, use):
        self._running = True
        self._saves_state()   # 2.4.0 step 9d (Fable): greyed while the new fit runs
        token = object()
        self._token = token
        steps = MN_MCMC_CHOICES.get(self.mcmc.get(), DEFAULT_STEPS)
        key, pf = self.detrend_key(), bool(self.per_filter.get())
        self._pending_sig = fit_inputs_sig(use, key, pf, self.planet)   # 2.4.0 step 9d (#127)
        # 2.4.0 close-out (Fable close-out review): a second reduction the user put back is said in the results too
        self._pending_twins = [night_label(n) for n in use if n.get("twin_on") and n.get("twin_of")]
        filt = _majority_filter(use)
        planet = dict(self.planet, ld_band=filt)
        cancel = self.app._cancel
        app = self.app
        # 2.2.20 (busy bar): the words carry the step and the counts; the bar only goes back and forth
        self._n_fit = len(use)
        self.busy.end(getattr(self, "_fit_tok", None))
        self._fit_tok = self.busy.begin(f"Fitting {len(use)} nights… each night alone first (1 of {len(use)})")
        self.prog_text.set("")
        try:
            self.corner_button.state(["disabled"])
        except Exception:
            pass
        self._placeholder(f"Fitting {len(use)} nights together…")

        def progress(phase, done, total):
            app.call_ui(self._progress, token, phase, done, total)

        def work():
            try:
                # 2.4.0 cleanup (#118): in the helper process, so the window keeps its speed
                fit = fit_process.call(joint_fit, use, planet,
                                       fallback_note=lambda w: app.call_ui(self.prog_text.set, w),   # (review S7)
                                       per_filter=pf, mcmc_steps=steps, progress=progress, cancel=cancel,
                                log=lambda m: app.call_ui(app.log, m), detrend=key)
                app.call_ui(self._done, token, fit, None)
            except Exception as exc:
                app.call_ui(self._done, token, None, (str(exc), traceback.format_exc()))

        threading.Thread(target=work, daemon=True).start()

    def _progress(self, token, phase, done, total):
        if token is not self._token or getattr(self, "_closed", False):
            return
        self.busy.words(getattr(self, "_fit_tok", None), progress_words(getattr(self, "_n_fit", 0), phase, done,
                                                                        total))

    def cancel(self):
        if self.drop_queued_fit() and not self._running:   # 2.4.0 fit-in F2 review (S3)
            return
        if self._running:
            self.app.cancel_job()

    def _done(self, token, fit, error):
        if token is not self._token:
            return
        self._running = False
        self.app._end_job()
        if getattr(self, "_closed", False):
            return
        self._saves_state()   # Fable r2: a canceled or failed refit gives the buttons back (the old fit stands)
        self.busy.end(getattr(self, "_fit_tok", None))
        if error is not None:
            if error[0] == "Canceled":
                self.app._discard_job_findings()   # 2.4.0 (#102, review S2)
                self.prog_text.set("Canceled.")
                self._placeholder("Canceled: Fit nights runs it again.")
            else:
                todo = tc.fit_failed_help(error[0])   # 2.4.0 fit-in F4 (sheet sweep): what to do, on the same line
                self.prog_text.set("✖ Fit failed: " + error[0] + (". " + todo if todo else ""))
                self.app.log(error[1])
                self._placeholder("The joint fit failed: " + error[0])
            return
        fit["counted_twice"] = list(getattr(self, "_pending_twins", []) or [])
        self.fit = fit
        self._fit_sig = getattr(self, "_pending_sig", None)   # 2.4.0 step 9d (#127)
        self._stale = False
        try:
            self.use_bound.set(False)   # Fable 9d: a new fit's window-bound nights start left out again
        except Exception:
            pass
        self._saves_state()
        self.prog_text.set(f"✔ Done: {len(fit['nights'])} nights, MCMC acceptance {fit['chain']['acceptance']:.2f}.")
        try:
            self.corner_button.state(["!disabled"])     # 2.2.20 (item 5)
        except Exception:
            pass
        self.app.status.set("Multi-night transit fit done.")
        self._analyse()
        # 2.4.0 step 9d (#127): nights changed while this fit ran: it is out of date the moment it lands
        self._check_stale(getattr(self, "_shown", None) or self._all_nights())

    def _analyse(self):
        if not self.fit:
            return
        # 2.4.0 step 9d (#126): nights whose Tc is set by its window (worked out once per fit)
        if "tc_bound" not in self.fit:
            self.fit["tc_bound"] = tc_bound_nights(self.fit)
        bound = self.fit["tc_bound"]
        self.analysis = timing_analysis(self.fit["nights"], self.eph_in(), self.eph_alt, self.fit["period"],
                                        bound=bound, use_bound=bool(self.use_bound.get()))
        tw = self.fit.get("counted_twice") or []
        if tw:
            self.analysis["statements"] = [("warn", twice_words(tw))] + list(self.analysis.get("statements") or [])
        try:
            self.use_bound_check.state(["!disabled"] if bound else ["disabled"])
        except Exception:
            pass
        self._fill_results()
        self._draw()

    # ---- display ------------------------------------------------------------------------------------------------
    def _fill_results(self):
        a, fit = self.analysis, self.fit
        self.ttree.delete(*self.ttree.get_children())
        flags = outlier_flags(a)
        nights = [fit["nights"][i] for i in a["order"]]

        def cell(block, i):
            if not block:
                return ""
            r = block["rows"][i]
            ns = f" ({r['nsigma']:+.1f}σ)" if math.isfinite(r["nsigma"]) else ""
            return f"{r['oc_min']:+.2f} ± {r['sigma_min']:.2f}{ns}"
        for i, n in enumerate(nights):
            self.ttree.insert("", END, tags=(("warn",) if str(flags[i]).startswith("⚠") else ()), values=(
                int(a["epochs"][i]), n["label"], f"{a['tc'][i]:.5f} ± {a['sig'][i] * 1440:.2f}",
                cell(a.get("input"), i), cell(a.get("alt"), i), cell(a.get("own"), i), flags[i]))
        try:
            self.ttree.configure(height=min(max(len(nights), 3), 8))
        except Exception:
            pass
        t = self.summary
        t.configure(state="normal")
        t.delete("1.0", END)
        for lvl, text in summary_lines(fit, a, looked_up=getattr(self, "_lookup_outcome", None)):
            t.insert(END, text + "\n", lvl)
        t.configure(state="disabled")
        t = self.reading
        t.configure(state="normal")
        t.delete("1.0", END)
        st = list(a.get("statements") or [])
        for lvl, text in st:
            t.insert(END, text + "\n", lvl)
        t.configure(state="disabled", height=min(max(len(st) + 1, 2), 8))
        # review (#18): as many lines as the wrapped text needs (up to 8; the scroll bar reaches the rest)
        try:
            t.update_idletasks()
            n_lines = int(t.count("1.0", "end", "displaylines")[0])
            t.configure(height=min(max(n_lines, 2), 8))
        except Exception:
            pass

    def _placeholder(self, text):
        if self.fig is None:
            return
        self.fig.clear()
        ax = self.fig.add_subplot(111)
        ax.axis("off")
        ax.text(0.5, 0.5, text, ha="center", va="center", fontsize=11, color="#7a8a94", transform=ax.transAxes)
        try:
            self.canvas.draw_idle()
        except Exception:
            pass

    def _draw(self):
        if self.fig is None or not self.fit:
            return
        draw(self.fig, self.fit, self.analysis, self.planet_name(), stale=getattr(self, "_stale", False))
        try:
            self.canvas.draw_idle()
        except Exception:
            pass
        for pop in list(self._popouts):
            pop.redraw()

    # ---- 2.2.20 (item 1): size, pop out; (item 5): corner plot -----------------------------------------------------
    def _first_size(self):
        """Open at the contents' size, then give the plots at least about 45 % of the window's height."""
        win = self.win
        tui.fit_to_content(win, 900, 700)
        # 2.2.21 (nit g): the divider opened at the very top (the nights table and Fit nights hidden): sashpos set
        # before the window was mapped is lost. Set it once the panes are on screen and have their height.
        self._sash_tries = 0
        self._place_sash()
        try:
            self.panes.bind("<Map>", lambda _e: self.win.after_idle(self._place_sash), add="+")
        except Exception:
            pass

    def _place_sash(self):
        """2.2.21 (nit g): the divider under the nights table, timing table and reading (all of the upper part when
        it fits in 55 % of the panes' height), the plots taking the rest. Retried until the panes have a height."""
        if getattr(self, "_closed", False) or getattr(self, "_sash_placed", False):
            return
        try:
            self.win.update_idletasks()
            h = int(self.panes.winfo_height())
            if h <= 1 or not self.panes.winfo_ismapped():
                raise ValueError("not on screen yet")
            up = int(self.upper.winfo_reqheight())
            want = max(min(up, int(0.55 * h)), min(120, h // 2))
            self.panes.sashpos(0, want)
            if int(self.panes.sashpos(0)) >= min(want, 60):
                self._sash_placed = True
                return
        except Exception:
            pass
        self._sash_tries = getattr(self, "_sash_tries", 0) + 1
        if self._sash_tries < 40:
            try:
                self.win.after(50, self._place_sash)
            except Exception:
                pass

    def pop_out(self):
        """The plots in a window of their own, resizable (or maximized on a second screen); they follow every fit."""
        if Figure is None:
            return
        self._popouts.append(PlotWindow(self))

    def open_corner(self):
        if getattr(self, "_stale", False):   # 2.4.0 step 9d (#127): backstop, the button is greyed
            self.prog_text.set(STALE_SAVE)
            return
        if not self.fit or (self.fit.get("chain") or {}).get("flat") is None:   # S-2: greyed; a backstop only
            self.prog_text.set("Fit the nights first: the corner plot shows that fit's MCMC samples.")
            return
        try:
            res = corner_result(self.fit, self.planet_name())
        except Exception as exc:
            messagebox.showerror("SHOBS-P", f"Could not make the corner plot: {exc}", parent=self.win)
            return
        cw = MultiCornerWindow(self.app, res, self._stem(), self.win, is_stale=lambda: getattr(self, "_stale", False))
        self._corner_windows = [w for w in self._corner_windows if w.alive()] + [cw]

    # ---- files --------------------------------------------------------------------------------------------------
    def _stem(self) -> str:
        nights = [self.fit["nights"][i] for i in self.analysis["order"]]
        first, last = nights[0]["label"], nights[-1]["label"]
        return f"{tui._file_planet(self.planet_name())}_{first}_to_{last}_SHOBS-P_multinight"

    def _saves_state(self):
        """The saves and Corner plot follow the fit (grayed until the nights are fitted, and while out of date)."""
        tui._refresh_gates(self.app)
        if getattr(self.app, "gates", None) is None:
            buttons = [self.save_csv_button, self.save_png_button, self.corner_button]
            buttons += [p.save_button for p in self._popouts if getattr(p, "save_button", None) is not None]
            for b_ in buttons:
                try:
                    b_.state(["!disabled"] if not self._save_why() else ["disabled"])
                except Exception:
                    pass
        for cw in list(getattr(self, "_corner_windows", [])):   # Fable r2: also after a cancel
            try:
                if cw.alive():
                    cw.refresh_state()
            except Exception:
                pass

    def save_csv(self):
        if self._save_why():
            self.prog_text.set(self._save_why())   # backstop: the button is greyed until there is an up-to-date fit
            return
        path = self.app.output_path(results=False, filename=self._stem() + "_timings.csv", title="Save multi-night timing CSV",
                                    defaultextension=".csv", filetypes=[("CSV", "*.csv")], parent=self.win)
        if not path:
            return
        try:
            meta = {"version": getattr(self.app, "app_version", "")}
            if any(n.get("series_night") for n in self.fit["nights"]):   # 2.2.21 (#44)
                meta["series"] = os.path.basename(getattr(self.app, "series_path", "") or "") or "open (not saved)"
            n = write_timing_csv(path, self.fit, self.analysis, meta)
        except Exception as exc:
            messagebox.showerror("SHOBS-P", f"Could not save the CSV: {exc}\n\n{tui.SAVE_ELSEWHERE}",
                                 parent=self.win)
            return
        self.app.log(f"Multi-night timing CSV: {path} ({n} epochs)")
        self.app.saved_notice(path, "Per-epoch mid-times (BJD_TDB) with the ephemerides in the header.")

    def save_png(self):
        if self._save_why() or self.fig is None:
            self.prog_text.set(self._save_why() or FIT_NIGHTS_FIRST)   # backstop: greyed until an up-to-date fit
            return
        path = self.app.output_path(results=False, filename=self._stem() + ".png", title="Save multi-night plot PNG",
                                    defaultextension=".png", filetypes=[("PNG", "*.png")], parent=self.win)
        if not path:
            return
        try:
            save_figure(self.fig, path, self.fit, self.analysis, self.planet_name(),
                        getattr(self.app, "app_version", ""))
        except Exception as exc:
            messagebox.showerror("SHOBS-P", f"Could not save the PNG: {exc}\n\n{tui.SAVE_ELSEWHERE}",
                                 parent=self.win)
            return
        for pop in list(self._popouts):   # save_figure already redrew the window's own figure
            pop.redraw()
        self.app.log(f"Multi-night plot PNG: {path}")
        self.app.saved_notice(path)

    def close(self):
        # review (#18): a fit still running is canceled; the app stays busy until its thread really ends (_done),
        # so no second job starts beside a least-squares step that cannot stop mid-way.
        self._closed = True
        if self._running:
            self.app.cancel_job()
        try:
            self.busy.end_all()
        except Exception:
            pass
        for pop in list(self._popouts):
            pop.close()
        try:
            self.win.destroy()
        except Exception:
            pass
        if self.page is not None and getattr(self.page, "_multinight", None) is self:
            self.page._multinight = None


def follow_resize(canvas, redraw, delay_ms: int = 250) -> None:
    """2.2.20 (item 1): the Tk canvas already resizes the figure with its widget (FigureCanvasTkAgg); this also redraws
    the plots once a resize has settled, so titles and the legend are laid out for the new size."""
    widget = canvas.get_tk_widget()
    state = {"job": None, "size": None}

    def settled():
        state["job"] = None
        try:
            redraw()
        except Exception:
            pass

    def on_configure(event):
        size = (int(event.width), int(event.height))
        if size == state["size"] or min(size) < 20:
            return
        state["size"] = size
        try:
            if state["job"] is not None:
                widget.after_cancel(state["job"])
            state["job"] = widget.after(delay_ms, settled)
        except Exception:
            pass
    widget.bind("<Configure>", on_configure, add="+")


class PlotWindow:
    """2.2.20 (item 1): the Multi-night plots in a window of their own ("Pop out"): any size, the figure fills it and
    follows every resize; redrawn after each fit; closed with its Multi-night window."""

    def __init__(self, owner: "MultiNightWindow"):
        self.owner = owner
        win = Toplevel(owner.win)
        self.win = win
        name = owner.planet_name()
        win.title(f"SHOBS-P — multi-night plots ({name})" if name else "SHOBS-P — multi-night plots")
        top = ttk.Frame(win, style="Card.TFrame", padding=6)
        top.pack(fill=BOTH, expand=True)
        buttons = ttk.Frame(top, style="Card.TFrame")
        buttons.pack(fill=X, side="bottom", pady=(4, 0))
        # Fable 9d: greyed like the main window's (not fitted yet, or out of date), the reason on hover
        self.save_button = ttk.Button(buttons, text="Save plot PNG…", command=owner.save_png)
        self.save_button.pack(side=LEFT)
        tui._gate(owner.app, self.save_button, owner._save_why, busy=False)
        if getattr(owner.app, "gates", None) is None:
            self.save_button.state(["!disabled"] if not owner._save_why() else ["disabled"])
        ttk.Button(buttons, text="Close", command=self.close).pack(side=RIGHT)
        self.fig = Figure(figsize=(12, 6.5), dpi=100, facecolor="#ffffff", layout="constrained")
        self.canvas = FigureCanvasTkAgg(self.fig, master=top)
        self.canvas.get_tk_widget().configure(width=640, height=360)
        self.canvas.get_tk_widget().pack(fill=BOTH, expand=True)
        follow_resize(self.canvas, self.redraw)
        try:
            win.protocol("WM_DELETE_WINDOW", self.close)
        except Exception:
            pass
        self.redraw()
        try:
            sw, sh = int(win.winfo_screenwidth()), int(win.winfo_screenheight())
            w, h = int(0.8 * sw), int(0.75 * sh)
            win.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 4}")
            win.minsize(480, 320)
        except Exception:
            pass

    def redraw(self):
        o = self.owner
        try:
            if o.fit and o.analysis:
                draw(self.fig, o.fit, o.analysis, o.planet_name(), stale=getattr(o, "_stale", False))
            else:
                self.fig.clear()
                ax = self.fig.add_subplot(111)
                ax.axis("off")
                ax.text(0.5, 0.5, "Fit nights first; the plots show here after each fit.", ha="center",
                        va="center", fontsize=11, color="#7a8a94", transform=ax.transAxes)
            self.canvas.draw_idle()
        except Exception:
            pass

    def close(self):
        if self in self.owner._popouts:
            self.owner._popouts.remove(self)
        try:
            self.win.destroy()
        except Exception:
            pass


class MultiCornerWindow:
    """2.2.20 (item 5): the corner plot of the joint fit's MCMC samples, the same window as the single-night one
    (transit_ui.CornerWindow): by default the shared shape (Rp/R*, a/R*, b) and each night's Tc; "Show all
    parameters" adds the baselines and limb darkening; ⚠ marks a parameter set by its allowed range."""

    def __init__(self, app, result: dict, stem: str, parent=None, is_stale=None):
        self.app = app
        self.result = result
        self.stem = stem
        self.is_stale = is_stale or (lambda: False)   # 2.4.0 step 9d (Fable): the fit it shows went out of date
        win = Toplevel(parent or app)
        self.win = win
        name = (result.get("planet") or {}).get("name") or "transit"
        win.title(f"SHOBS-P — multi-night corner plot ({name})")
        top = ttk.Frame(win, style="Card.TFrame", padding=10)
        top.pack(fill=BOTH, expand=True)
        buttons = ttk.Frame(top, style="Card.TFrame")
        buttons.pack(fill=X, side="bottom", pady=(6, 0))
        self.save_button = ttk.Button(buttons, text="Save PNG…", command=self.save)
        self.save_button.pack(side=LEFT)
        self.stale_text = StringVar(value="")
        ttk.Label(buttons, textvariable=self.stale_text, style="Card.TLabel", foreground="#8a5a00").pack(
            side=LEFT, padx=(12, 0))
        self.show_all = BooleanVar(value=False)
        ttk.Checkbutton(buttons, text="Show all parameters (baselines, limb darkening)", variable=self.show_all,
                        command=self.redraw).pack(side=LEFT, padx=(12, 0))
        ttk.Button(buttons, text="Close", command=win.destroy).pack(side=RIGHT)
        intro = ttk.Label(top, text=("The joint fit's MCMC samples: histograms on the diagonal (median and 16/84 % "
                                     "lines; the title gives the value and its error), pairs below it (1σ and 2σ "
                                     "contours). Shown: the shared shape (Rp/R*, a/R*, b) and each night's Tc, in "
                                     "minutes from its median. A round hump is a measurement; a histogram that piles "
                                     "up against an edge (⚠) is set by the allowed range, not by the data."),
                          style="Hint.TLabel", wraplength=700, justify=LEFT)
        intro.pack(anchor=W, fill=X)
        labels = [intro]
        for bf in result.get("bound_flags") or []:
            warn = bf.get("level", "warn") == "warn"
            lab = ttk.Label(top, text=("⚠ " if warn else "• ") + bf["text"], style="Card.TLabel",
                            foreground="#b35c00" if warn else "#33424d", wraplength=700, justify=LEFT)
            lab.pack(anchor=W, fill=X, pady=(2, 0))
            labels.append(lab)
        top.bind("<Configure>", lambda e: [lb.configure(wraplength=max(e.width - 30, 300)) for lb in labels], add="+")
        self.fig = None
        if Figure is None:
            tui.fit_to_content(win)
            return
        import sys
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
        self.redraw()
        tui.fit_to_content(win)

    def _shape_only(self) -> bool:
        return not self.show_all.get()

    def redraw(self):
        if self.fig is None:
            return
        n = len(tpost.corner_params(self.result, self._shape_only()))
        tpost.corner_figure(self.result, self.fig, font=9.0 if n <= 6 else 8.0, shape_only=self._shape_only())
        w_in, h_in = self.fig.get_size_inches()
        try:
            self.canvas.get_tk_widget().configure(width=int(w_in * self.fig.dpi), height=int(h_in * self.fig.dpi))
        except Exception:
            pass
        self.canvas.draw_idle()
        if self.body is not None:
            self.body.fit()

    def alive(self) -> bool:
        try:
            return bool(self.win.winfo_exists())
        except Exception:
            return False

    def refresh_state(self):
        """2.4.0 step 9d (Fable): the joint fit behind this corner plot went out of date (the nights changed): say so
        and gray Save PNG… (it would save the old fit's posterior); back again when the window matches the fit."""
        stale = bool(self.is_stale())
        self.stale_text.set("Out of date: the nights changed since this fit." if stale else "")
        try:
            self.save_button.state(["disabled"] if stale else ["!disabled"])
        except Exception:
            pass

    def save(self):
        if self.is_stale():   # backstop: greyed while out of date
            self.stale_text.set("Out of date: the nights changed since this fit. Fit nights first.")
            return
        path = self.app.output_path(results=False, filename=self.stem + "_corner.png", title="Save corner plot PNG", defaultextension=".png",
                                    filetypes=[("PNG", "*.png")], parent=self.win)
        if not path:
            return
        try:
            tpost.save_corner(self.result, path, shape_only=self._shape_only())
        except Exception as exc:
            messagebox.showerror("SHOBS-P", f"Could not save the corner plot: {exc}\n\n{tui.SAVE_ELSEWHERE}",
                                 parent=self.win)
            return
        self.app.log(f"Multi-night corner plot PNG: {path}")
        self.app.saved_notice(path)


def save_figure(fig, path: str, fit: dict, a: dict, name: str, version: str = "", stale: bool = False) -> None:
    """The plot at a fixed 13 × 6.5 in, 130 dpi, with a DTG stamp, whatever its size on screen."""
    old = fig.get_size_inches().copy()
    mark = eph_mark = None
    try:
        # 2.4.0 step 9d (beta, Joanna): sized FIRST, then drawn, so the titles are fitted to the saved width (drawn
        # at the window's width and then shrunk, the O − C title ran into the light-curve title)
        fig.set_size_inches(13, 6.5, forward=False)
        foot = _wrap_footer(ephemeris_used_line(a), 150)
        n_lines = foot.count("\n") + 1
        try:   # room at the bottom for the footer's lines (constrained layout does not count figure texts)
            fig.get_layout_engine().set(rect=(0, 0.012 + 0.014 * n_lines, 1, 1 - (0.012 + 0.014 * n_lines)))
        except Exception:
            pass
        draw(fig, fit, a, name)
        mark = fig.text(0.995, 0.002, f"Created {core.dtg()} · SHOBS-P {version}", fontsize=6, color="#7a8a94",
                        ha="right", va="bottom")
        # 2.2.21 (#44): the ephemeris the O − C used, in the saved PNG too; 2.4.0 step 9d: never cut short (a long
        # source wraps onto a second line instead of ending in "…")
        eph_mark = fig.text(0.005, 0.002, foot, fontsize=6, color="#7a8a94",
                            ha="left", va="bottom", linespacing=1.15)
        fig.savefig(path, dpi=130)
    finally:
        if mark is not None:
            mark.remove()
        if eph_mark is not None:
            eph_mark.remove()
        fig.set_size_inches(old, forward=False)
        try:
            fig.get_layout_engine().set(rect=(0, 0, 1, 1))
        except Exception:
            pass
        try:
            draw(fig, fit, a, name, stale=stale)   # back to the window's own size (titles refitted to it)
        except Exception:
            pass


def stale_banner(fig) -> None:
    """2.4.0 step 9d (#127): the old fit's plots stay up for comparison, marked out of date across the top."""
    # a suptitle, so the constrained layout makes room for it above the panel titles (never over them)
    fig.suptitle("OUT OF DATE: the nights, fit options or planet's values changed. Press Fit nights to update.",
                 fontsize=10,
                 fontweight="bold", color="#8a5a00",
                 bbox=dict(boxstyle="round,pad=0.3", facecolor="#fff4d6", edgecolor="#c58a00", lw=1.0))


def _wrap_footer(text: str, width: int, max_lines: int = 3) -> str:
    """2.4.0 step 9d: the saved plot's ephemeris line, wrapped rather than cut with '…' (at most three lines of width
    characters each; only a source longer than that is shortened, at the end of the last line)."""
    import textwrap
    lines = textwrap.wrap(text, width) or [""]
    if len(lines) > max_lines:
        lines = lines[:max_lines - 1] + [_short(" ".join(lines[max_lines - 1:]), width)]
    return "\n".join(lines)


def ephemeris_used_line(a: dict) -> str:
    """2.2.21 (#44): one line naming the input ephemeris the O − C used: "Ephemeris used: T0 … ± … BJD_TDB, P … ± … d
    — NASA Exoplanet Archive (Ivshina & Winn 2022)" (plus the alternative's source when one was typed)."""
    e = (a.get("input") or {}).get("eph") if a else None
    if not e:
        return "Ephemeris used: none (no T0; epochs counted from the first night)"
    out = "Ephemeris used: " + eph_line(e).replace("+/-", "±") + f" — {e.get('source') or 'source not known'}"
    alt = (a.get("alt") or {}).get("eph")
    if alt:
        out += f"; alternative: {alt.get('source') or 'typed'}"
    return out


def detrend_words(fit: dict, ascii_only: bool = False) -> str:
    """2.4.0 fit-in F4: how the nights were detrended, for the summary and the timing CSV: 'Auto (BIC), each night
    its own: 12-OCT-2026 airmass; 15-OCT-2026 time curve' / 'time slope for every night' / 'airmass, time' (flags)."""
    mode = fit.get("detrend_mode")
    if mode is None:
        return ", ".join(fit.get("detrend") or []) or "none"
    per = "; ".join(f"{n['label']} {tc.detrend_text(n.get('detrend'))}" for n in fit["nights"])
    if mode == tc.DETREND_AUTO:
        return f"{tc.DETREND_AUTO_LABEL}, each night its own ({per})"
    same = len({tuple(n.get("detrend") or []) for n in fit["nights"]}) == 1
    return f"{tc.detrend_label(mode)}" + (" for every night" if same else f" ({per})")


def night_detrend_words(n: dict) -> str:
    """'airmass, time curve (Auto: next airmass ΔBIC +6.3)' for one night of the joint fit."""
    text = tc.detrend_text(n.get("detrend"))
    ch = n.get("detrend_choice")
    if ch:
        others = sorted((r for r in ch["rows"] if r["key"] != ch["key"]), key=lambda r: r["dbic"])
        text += " (Auto" + (f": next {others[0]['label']} ΔBIC {others[0]['dbic']:+.1f}" if others else "") + ")"
    return text


def summary_lines(fit: dict, a: dict, looked_up: str | None = None) -> list:
    """(level, text) lines for the window's summary: the shape, the ephemerides (which O − C column uses which), the
    plain-words reading, and per-night notes. looked_up: what this window's lookup found ("found", "no_t0",
    "failed", None = none made); 2.4.0 fit-in F2 (m698): a lookup that found the planet with no T0 is a plain note,
    the ⚠ with "Look up" only when no lookup answered."""
    out = [("head", "Joint shape (MCMC median ± 68 %)")]
    sh = fit["shape"]
    for g in fit["groups"]:
        s = sh[g]
        out.append(("info", f"{'' if g == 'all' else g + ': '}Rp/R* {s['k'][0]:.4f} ± {s['k'][1]:.4f}, depth "
                            f"{s['depth'][0] * 100:.2f} ± {s['depth'][1] * 100:.2f} %, T14 {s['t14'][0] * 24:.3f} ± "
                            f"{s['t14'][1] * 24:.3f} h"))
    out.append(("info", f"a/R* {sh['a_rs'][0]:.2f} ± {sh['a_rs'][1]:.2f}, b {sh['b'][0]:.3f} ± {sh['b'][1]:.3f}, "
                        f"inc {sh['inc'][0]:.2f} ± {sh['inc'][1]:.2f}°; χ²ν {fit['rchi2']:.2f} over {fit['n_data']} "
                        f"points; detrending {detrend_words(fit)}"))
    out.append(("head", "Ephemerides (O − C σ = Tc error and the ephemeris's propagated error in quadrature)"))
    out.append(("info", ephemeris_used_line(a)))   # 2.2.21 (#44)
    if a.get("input"):
        e = a["input"]["eph"]
        out.append(("info", "O − C input: " + eph_line(e).replace("+/-", "±") + f" — {e.get('source', '')}"))
    elif looked_up == "no_t0":
        out.append(("info", "No published ephemeris: epochs counted from the first night."))
    else:
        out.append(("warn", "⚠ No input ephemeris (no T0): epochs are counted from the first night; Look up."))
    if a.get("alt"):
        e = a["alt"]["eph"]
        out.append(("info", "O − C alternative: " + eph_line(e).replace("+/-", "±") + f" — {e.get('source', '')} "
                            "(its own epoch count)"))
    if a.get("own"):
        out.append(("info", "O − C own fit (Tc error only): updated ephemeris " + lin_line(a["own"]["eph"])
                    .replace("+/-", "±")))
    if a.get("combined"):
        out.append(("off", f"Comparison ({COMBINED_CAVEAT}): these nights with the input T0 and P "
                           + lin_line(a["combined"]).replace("+/-", "±")))
    out.append(("head", "Reading"))
    out += list(a.get("statements") or [])
    notes = []
    # 2.2.20 (#45): nights fitted differently (some baselines follow airmass, some cannot).
    # 2.4.0 fit-in F3 (m701): one note naming all of them, where each night had its own line.
    # 2.4.0 fit-in F4 (m655, m660): plain (the fit handles it by itself), and one plain line on mixed filters.
    no_am = [n for n in fit["nights"] if not n.get("has_airmass", n.get("airmass"))]
    mode = fit.get("detrend_mode")
    wants_am = mode == tc.DETREND_AUTO or (tc.detrend_flags(mode)[0] if mode else "airmass" in fit["detrend"])
    mixed = bool(wants_am and no_am and len(no_am) < len(fit["nights"]))
    if mixed:
        notes.append(("info", no_airmass_note([n["label"] for n in no_am], mode)))
    fnote = mixed_filter_note([dict(n, use=True) for n in fit["nights"]], bool(fit.get("per_filter")))
    if fnote:
        notes.append(("info", fnote))
    for n in fit["nights"]:
        bits = []
        if mode is not None:
            bits.append("baseline " + night_detrend_words(n))
        bits.append(f"error bars ×{n['error_scale']:.2f} ({n.get('scale_rule', '')}; χ²ν {n['rchi2_raw']:.2f}, "
                    f"β {n['beta']:.2f})")
        if n.get("time_note"):
            bits.append(n["time_note"])
        if not n.get("has_airmass", n.get("airmass")) and wants_am and not mixed:
            bits.append("no airmass in the file")
        ft = n.get("flip_test")
        if ft and n.get("flip_step"):
            st, se = n["flip_step"]
            bits.append(f"flip step fitted: {st * 1000:+.1f} ± {se * 1000:.1f} ppt (ΔBIC {ft['dbic']:.0f}), kept")
        elif ft:
            bits.append(f"flip step not needed (ΔBIC {ft['dbic']:.0f}; kept only at {tc.FLIP_STEP_DBIC:g} or more)")
        if n.get("single_tc"):
            d = (n["tc"][0] - n["single_tc"][0]) * 86400
            bits.append(f"joint Tc {d:+.0f} s from the single-night fit")
        if bits:
            notes.append(("info", f"{n['label']}: " + "; ".join(bits)))
    mc = fit.get("mcmc") or {}
    if mc.get("short"):
        # 2.4.0 (Fable P2-5): a chain short for its autocorrelation time gives error bars that wobble
        # independent review R2-2: "Choose Thorough" only when it is not already the longest chain
        notes.insert(0, ("info", f"MCMC: {mc['steps']:,} steps, about {mc['steps'] / mc['tau']:.0f} times its "
                                 f"autocorrelation time ({mc['tau']:.0f} steps; {MCMC_TAU_FACTOR} or more is steady): "
                                 "the error bars may come out up to ~10 % low."
                                 + (" This is already the longest chain SHOBS-P runs." if mc.get("longest")
                                    else " Choose Thorough and fit again.")))
    elif mc.get("steps", 0) > mc.get("asked", 0):
        notes.insert(0, ("info", f"MCMC: {mc['steps']:,} steps, not {mc['asked']:,}: at least "
                                 f"{MCMC_STEPS_PER_PARAM} per free parameter, so the chain settles with many nights."))
    if notes:
        out.append(("head", "Nights"))
        out += notes
    return out
