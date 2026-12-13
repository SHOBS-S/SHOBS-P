"""Outside data: what ZTF, TESS and ATLAS hold at a star's position, and whether they agree with our period.

A plain tool (2.4.0 step 7d; John, 22 Nov 2026): it reports, and the observer decides. From one site a short-period
star's best peak and its 1 c/d alias can be nearly equal (S033: 0.497 vs 0.443); a survey with other sampling that
finds the same period is good evidence for it.

- ZTF: the IRSA light-curve service (DR light curves at the position, 2"), each filter searched with Lomb-Scargle
  over the same period range as ours; the filter with the strongest peak gives the survey's period.
- TESS: the TIC star at the position (MAST), the sectors that covered it (TESScut), and the MIT Quick-Look Pipeline
  (QLP) light curves of those sectors (MAST HLSP); one search over every sector. TESS pixels are 21", so a
  neighbor's light shares the pixel: TESS can confirm a period, not which star carries it (Check neighbors does).
- ATLAS: the ATLAS variable-star catalog (Heinze et al. 2018, VizieR J/AJ/156/241): its periods and class.
- Gaia (2.4.0 Fable G-5): the Gaia DR4 star at the position (ESA archive): its variability flag, class and the
  class table's period, then its epoch G photometry (about 80 transits over 5.5 years) searched like ZTF. Gaia
  resolves stars far below an arcsecond, so it answers what TESS cannot: which star varies. A star whose G variation
  Gaia's own indicators tie to the instrument (|IPD| or |flux excess| correlation >= 0.5) never counts. Gaia's times
  are TCB, about 20 s from TDB: harmless for a period, never used as timings. John 6 Dec: Gaia's answer is a note,
  the scan's "possible new" mark is not changed by it (new means new to VSX).

A survey agrees when it answered, its peak is significant (ZTF, TESS) and it finds the same period within 1%. A star
ATLAS classes "dubious" never counts as agreement.

Fail softly only when a service is down or has nothing at the position (status "down" / "none"), never to hide a bug:
a parsing or programming error raises.

result = check(ra, dec, period) -> {"utc", "period": ours, "surveys": {"ZTF": {...}, "TESS": {...}, "ATLAS": {...}},
"agree": [surveys that find our period within 1%], "alias": [surveys that find our +-1 c/d alias instead],
"summary": text}. Each survey: {"status": "ok" | "none" | "down" | "error", "period", "power", "fap", "n", "detail",
"note", "relation": "same" | "alias" | "harmonic" | "other" | None}.
"""
from __future__ import annotations

import http.client
import importlib
import io
import math
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import numpy as np

import period_grid   # 2.4.0 (#134)

try:
    from astropy.timeseries import LombScargle
except Exception:   # pragma: no cover - astropy is a requirement
    LombScargle = None

AGREE_TOL = 0.01          # a survey agrees when it finds the same period within 1%
AGREE_FAP = 1e-3          # a ZTF / TESS peak must be significant to count
ZTF_RADIUS_ARCSEC = 2.0
TESS_MATCH_ARCSEC = 5.0
ATLAS_RADIUS_ARCSEC = 5.0
MIN_POINTS = 40
TIMEOUT_S = 60
USER_AGENT = "SHOBS-P outside-data check"
ZTF_URL = "https://irsa.ipac.caltech.edu/cgi-bin/ZTF/nph_light_curves"
MAST_API = "https://mast.stsci.edu/api/v0/invoke"
TESSCUT_SECTORS = "https://mast.stsci.edu/tesscut/api/v0.1/sector"
QLP_URL = ("https://archive.stsci.edu/hlsps/qlp/s{s:04d}/{a}/{b}/{c}/{d}/"
           "hlsp_qlp_tess_ffi_s{s:04d}-{tic:016d}_tess_v01_llc.fits")
TESS_NOTE = "TESS pixels are 21″: a neighbor's light shares them, so TESS confirms the period, not which star has it."
SURVEYS = ("ZTF", "TESS", "ATLAS", "Gaia")
GAIA_TAP = "https://gea.esac.esa.int/tap-server/tap/sync"
GAIA_DATALINK = "https://gea.esac.esa.int/data-server/data"
GAIA_MATCH_ARCSEC = 2.0
GAIA_PAIR_TIE_ARCSEC = 0.5   # independent review R3-5: about the scan position's error


def gaia_flag_words(flag) -> str:
    """Gaia's phot_variable_flag in the scan's words (independent review R3-11)."""
    return {"VARIABLE": "variable", "POSSIBLE": "possibly variable", "NON_VARIABLE": "not variable",
            "NOT_AVAILABLE": "not assessed"}.get(str(flag or "").strip().upper(), "no variability flag")
GAIA_SPURIOUS_CORR = 0.5   # as photometry_core.GAIA_SPURIOUS_CORR
GAIA_CLASS_WORDS = {"S": "short-timescale", "SOLARLIKE": "solar-like", "ECL": "eclipsing binary",
                    "LPV": "long-period variable", "DSCT|SXPHE": "δ Scuti / SX Phe", "RR": "RR Lyrae",
                    "CEP": "Cepheid", "ELL": "ellipsoidal", "ACV": "α² CVn", "YSO": "young stellar object"}
GAIA_TCB_NOTE = "Gaia's times are TCB (about 20 s from TDB): fine for a period, never used as timings."
# class table -> (column, "freq" (cycles/day) or "period" (days))
# independent review R3-2: the specific class tables first; short timescale (its frequency is the most often an alias)
# last, so a star in two tables gets its specific table's period
GAIA_CLASS_PERIODS = (("vari_eclipsing_binary", "frequency", "freq"), ("vari_rrlyrae", "fund_freq1", "freq"),
                      ("vari_cepheid", "fund_freq1", "freq"),
                      ("vari_rotation_modulation", "best_rotation_period", "period"),
                      ("vari_long_period_variable", "model_phot_frequency", "freq"),
                      ("vari_short_timescale", "frequency", "freq"))


class ServiceDown(Exception):
    """The service did not answer (network, timeout, HTTP 5xx, a cut-off reply): a soft failure."""


class BadAnswer(Exception):
    """The service answered with something SHOBS-P cannot read (an HTML error page, changed columns): not a soft
    failure, the survey is reported as an error so a changed service never passes as "nothing there"."""


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _bundled_context():
    """An SSL context on a bundled list of root certificates (certifi, else the copy pip carries), or None.

    22 Nov 2026: on John's PC Python's check against the Windows certificate store failed for IRSA
    (ZTF) and MAST (TESS) with CERTIFICATE_VERIFY_FAILED, while VizieR worked. The certificate is still checked; only
    the list of trusted roots changes."""
    for name in ("certifi", "pip._vendor.certifi"):
        try:
            return ssl.create_default_context(cafile=importlib.import_module(name).where())
        except Exception:
            continue
    return None


def _cert_failed(exc) -> bool:
    reason = getattr(exc, "reason", exc)
    return isinstance(reason, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(reason)


def http_get(url: str, timeout: float = TIMEOUT_S, data: bytes | None = None) -> bytes:
    """GET (or POST with data); a network failure, timeout or 5xx is ServiceDown; 404 returns b"" (nothing there).
    A certificate the computer's own store cannot check is tried once more against the bundled roots."""
    req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
    context = None
    for attempt in (0, 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=context) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return b""
            if exc.code >= 500 or exc.code in (408, 429):
                raise ServiceDown(f"HTTP {exc.code}") from exc
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            if _cert_failed(exc):
                if attempt == 0:
                    context = _bundled_context()
                    if context is not None:
                        continue
                raise ServiceDown("certificate problem: this computer could not check the site's security "
                                  "certificate" + (" (with Windows' list and SHOBS-P's own)" if attempt else "")) from exc
            raise ServiceDown(str(getattr(exc, "reason", exc))) from exc
        except http.client.HTTPException as exc:   # IncompleteRead and the like: the reply was cut off
            raise ServiceDown(f"{type(exc).__name__}") from exc
    raise ServiceDown("no answer")   # pragma: no cover - the loop always returns or raises


# ---- the period search -----------------------------------------------------------------------------------------
def search(t, y, dy=None, min_period: float = 0.02, max_period: float = 20.0) -> dict:
    """Lomb-Scargle over [min_period, max_period] (max capped at half the span). {"period", "power", "fap", "n"}."""
    t = np.asarray(t, float)
    y = np.asarray(y, float)
    ok = np.isfinite(t) & np.isfinite(y)
    if dy is not None:
        dy = np.asarray(dy, float)
        ok &= np.isfinite(dy) & (dy > 0)
    t, y = t[ok], y[ok]
    dy = dy[ok] if dy is not None else None
    if t.size < MIN_POINTS or LombScargle is None:
        return {"period": None, "power": None, "fap": None, "n": int(t.size)}
    span = float(t.max() - t.min())
    pmax = min(float(max_period), max(span / 2.0, 2.0 * float(min_period)))
    ls = LombScargle(t, y, dy)
    # 2.4.0 (#134): capped grid (ZTF and Gaia span years: autopower's grid alone could be a million frequencies)
    freq, power, _k = period_grid.search(ls, 1.0 / pmax, 1.0 / float(min_period), samples_per_peak=10)
    k = int(np.argmax(power))
    f = float(freq[k])
    # refine the peak (a long baseline makes the grid step matter)
    df = 1.0 / (10.0 * span) if span > 0 else f * 1e-4   # 2.4.0 (#134): the full grid's step (freq may be thinned)
    fine = np.linspace(f - df, f + df, 201)
    pf = ls.power(fine)
    j = int(np.argmax(pf))
    f, pk = float(fine[j]), float(pf[j])
    try:
        fap = float(ls.false_alarm_probability(pk, minimum_frequency=1.0 / pmax,
                                               maximum_frequency=1.0 / float(min_period), method="baluev"))
    except Exception:
        fap = None
    return {"period": 1.0 / f, "power": pk, "fap": fap, "n": int(t.size)}


DAILY_TOL = 0.01          # days: a survey period this close to 1 d (or 1 sidereal day) is the daily alias
SIDEREAL_DAY = 0.99727


def relation(found: float | None, ours: float | None) -> str | None:
    """How a survey's period stands to ours: "same" (within 1%), "alias" (our +-1 or +-2 c/d alias), "harmonic"
    (2x or 1/2), "daily" (about one day: the daily sampling alias of a ground survey, not a period; 7d nit),
    "other"."""
    if not found or not ours:
        return None
    if abs(found - ours) / ours <= AGREE_TOL:
        return "same"
    f, f0 = 1.0 / found, 1.0 / ours
    for k in (-2, -1, 1, 2):
        fa = f0 + k
        if fa > 0 and abs(f - fa) / fa <= AGREE_TOL:
            return "alias"
    for m in (2.0, 0.5):
        if abs(found - m * ours) / (m * ours) <= AGREE_TOL:
            return "harmonic"
    if abs(found - 1.0) <= DAILY_TOL or abs(found - SIDEREAL_DAY) <= DAILY_TOL:
        return "daily"
    return "other"


# ---- ZTF -------------------------------------------------------------------------------------------------------
def parse_ztf_csv(text: str) -> dict:
    """{filtercode: (hjd, mag, magerr)} from the IRSA light-curve CSV, catflags == 0 only. Fable review P4 (seen in
    passing): light curves of different ZTF object IDs (field / CCD) in one filter are put on the zero point of the
    longest one (each one's median offset taken out) before they are merged."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return {}
    head = [h.strip() for h in lines[0].split(",")]
    need = ("hjd", "mag", "magerr", "catflags", "filtercode")
    if not all(n in head for n in need):
        raise BadAnswer("IRSA's reply is not a ZTF light-curve table: " + lines[0][:80])
    ix = {n: head.index(n) for n in need}
    i_oid = head.index("oid") if "oid" in head else None
    out: dict = {}
    for ln in lines[1:]:
        p = ln.split(",")
        if len(p) < len(head):
            continue
        try:
            if int(float(p[ix["catflags"]])) != 0:
                continue
            row = (float(p[ix["hjd"]]), float(p[ix["mag"]]), float(p[ix["magerr"]]))
        except ValueError:
            continue
        oid = p[i_oid].strip() if i_oid is not None else ""
        out.setdefault(p[ix["filtercode"]].strip(), {}).setdefault(oid, []).append(row)
    bands = {}
    for fc, by_oid in out.items():
        parts = {o: tuple(np.asarray(c, float) for c in zip(*v)) for o, v in by_oid.items()}
        if len(parts) > 1:
            ref = max(parts, key=lambda o: parts[o][0].size)
            ref_med = float(np.median(parts[ref][1]))
            parts = {o: (t, m - float(np.median(m)) + ref_med, e) for o, (t, m, e) in parts.items()}
        t = np.concatenate([v[0] for v in parts.values()])
        m = np.concatenate([v[1] for v in parts.values()])
        e = np.concatenate([v[2] for v in parts.values()])
        order = np.argsort(t)
        bands[fc] = (t[order], m[order], e[order])
    return bands


# 7 Dec 2026 (John): a bright-side clip that would drop more than this is not clipping outliers (10 % first; raised
# to 20 % the same morning: S033's Gaia file has 5 of 49 part-blended visits)
CLIP_MAX_FRACTION = 0.20


def _clip(t, m, e, k: float = 4.0):
    """2.4.0 Fable review P4-2: only the BRIGHT side is clipped (cosmic rays and bad subtractions brighten a point;
    eclipses dim it). The symmetric clip removed every in-eclipse point of an Algol, so ZTF could never confirm one.
    7 Dec 2026 (John): when more than CLIP_MAX_FRACTION of the points lie beyond the cut they are part of the light
    curve, not outliers (S033's Gaia DR4 G sits on two levels, 29 of 78 points bright): nothing is clipped and the
    returned note says so. Returns (t, m, e, note); note is "" when the clip ran normally."""
    med = np.median(m)
    mad = 1.4826 * np.median(np.abs(m - med))
    keep = (m - med) > -k * mad if mad > 0 else np.ones(m.size, bool)
    out = int(m.size - np.count_nonzero(keep))
    if m.size and out > CLIP_MAX_FRACTION * m.size:
        return t, m, e, (f"bright points kept: {out} of {m.size} lie past the outlier cut, too many to be "
                         "outliers")
    return t[keep], m[keep], e[keep], ""


def alias_k(found: float | None, ours: float | None) -> int | None:
    """2.4.0 Fable review P4-16 (a): which c/d alias of ours a survey's period is (-2, -1, 1 or 2), or None."""
    if not found or not ours:
        return None
    f, f0 = 1.0 / found, 1.0 / ours
    for k in (-1, 1, -2, 2):
        fa = f0 + k
        if fa > 0 and abs(f - fa) / fa <= AGREE_TOL:
            return k
    return None


def ztf(ra: float, dec: float, period: float | None, min_period: float, max_period: float, get=http_get) -> dict:
    q = urllib.parse.urlencode({"POS": f"CIRCLE {ra:.6f} {dec:.6f} {ZTF_RADIUS_ARCSEC / 3600.0:.6f}",
                                "FORMAT": "csv"})
    try:
        text = get(f"{ZTF_URL}?{q}").decode("utf-8", "replace")
    except ServiceDown as exc:
        return {"status": "down", "detail": f"IRSA did not answer ({exc})"}
    try:
        bands = parse_ztf_csv(text)
    except BadAnswer as exc:
        return {"status": "error", "detail": str(exc)}
    if not bands:
        return {"status": "none", "detail": "no ZTF light curve at the position"}
    best, rows = None, []
    for fc in sorted(bands):
        t, m, e = bands[fc]
        if t.size < MIN_POINTS:
            rows.append(f"{fc} {t.size} points (too few)")
            continue
        t, m, e, cnote = _clip(t, m, e)
        if t.size < MIN_POINTS:   # 7 Dec 2026 review: a normal clip can take a band under the floor
            rows.append(f"{fc} {t.size} points (too few after cleaning)")
            continue
        r = search(t, m, e, min_period, max_period)
        if r["period"]:
            rows.append(f"{fc} {r['n']} points: P {r['period']:.6f} d (power {r['power']:.2f})"
                        + (f" ({cnote})" if cnote else ""))
            r["band"] = fc
            if best is None or r["power"] > best["power"]:
                best = r
        else:   # 7 Dec 2026 review: a band with no period is still named, never left out of the line
            rows.append(f"{fc} {r.get('n') or t.size} points: no period found" + (f" ({cnote})" if cnote else ""))
    if best is None:
        return {"status": "none", "detail": "; ".join(rows) if rows else "no usable ZTF points"}
    return {"status": "ok", "period": best["period"], "power": best["power"], "fap": best["fap"], "n": best["n"],
            "band": best["band"], "detail": "; ".join(rows), "relation": relation(best["period"], period)}


# ---- TESS (QLP) ------------------------------------------------------------------------------------------------
def tic_at(ra: float, dec: float, get=http_get):
    """(TIC id, Tmag, separation arcsec) of the TIC star nearest the position within TESS_MATCH_ARCSEC, or None."""
    import json
    req = {"service": "Mast.Catalogs.Tic.Cone", "format": "json", "pagesize": 20, "page": 1,
           "params": {"ra": ra, "dec": dec, "radius": TESS_MATCH_ARCSEC / 3600.0}}
    body = urllib.parse.urlencode({"request": json.dumps(req)}).encode()
    raw = get(MAST_API, data=body)
    if not raw:
        return None
    rows = (json.loads(raw.decode("utf-8", "replace")) or {}).get("data") or []
    best = None
    for r in rows:
        try:
            dra = ((float(r["ra"]) - ra + 180.0) % 360.0 - 180.0) * math.cos(math.radians(dec)) * 3600.0   # RA 0h/24h
            dde = (float(r["dec"]) - dec) * 3600.0
            sep = math.hypot(dra, dde)
            if best is None or sep < best[2]:
                best = (int(r["ID"]), float(r["Tmag"]) if r.get("Tmag") is not None else None, sep)
        except (KeyError, TypeError, ValueError):
            continue
    return best


def tess_sectors(ra: float, dec: float, get=http_get) -> list[int]:
    import json
    raw = get(f"{TESSCUT_SECTORS}?{urllib.parse.urlencode({'ra': ra, 'dec': dec, 'radius': '0m'})}")
    if not raw:
        return []
    return sorted({int(r["sector"]) for r in (json.loads(raw.decode("utf-8", "replace")) or {}).get("results") or []})


def qlp_url(tic: int, sector: int) -> str:
    s = f"{int(tic):016d}"
    return QLP_URL.format(s=int(sector), a=s[0:4], b=s[4:8], c=s[8:12], d=s[12:16], tic=int(tic))


def read_qlp(data: bytes):
    """(time BJD, relative mag, cadence d) from one QLP light-curve file: the detrended KSPSAP_FLUX when there,
    else SAP_FLUX, QUALITY == 0 only."""
    from astropy.io import fits
    with fits.open(io.BytesIO(data)) as hdul:
        d = hdul[1].data
        cols = d.columns.names
        col = "KSPSAP_FLUX" if "KSPSAP_FLUX" in cols else "SAP_FLUX"
        t = np.asarray(d["TIME"], float) + 2457000.0
        fl = np.asarray(d[col], float)
        q = np.asarray(d["QUALITY"]) if "QUALITY" in cols else np.zeros(t.size)
    ok = (q == 0) & np.isfinite(t) & np.isfinite(fl) & (fl > 0)
    t, fl = t[ok], fl[ok]
    if t.size < MIN_POINTS:
        return t, np.array([]), float("nan")
    m = -2.5 * np.log10(fl / np.nanmedian(fl))
    return t, m, float(np.median(np.diff(t)))


def tess(ra: float, dec: float, period: float | None, min_period: float, max_period: float, get=http_get) -> dict:
    try:
        hit = tic_at(ra, dec, get)
        if hit is None:
            return {"status": "none", "detail": f"no TIC star within {TESS_MATCH_ARCSEC:.0f}″"}
        sectors = tess_sectors(ra, dec, get)
    except ServiceDown as exc:
        return {"status": "down", "detail": f"MAST did not answer ({exc})"}
    tic, tmag, _sep = hit
    if not sectors:
        return {"status": "none", "detail": f"TIC {tic}: no TESS sector covered it"}
    ts, ms, used, cad, missing = [], [], [], [], []
    for s in sectors:
        try:
            data = get(qlp_url(tic, s))
        except ServiceDown as exc:
            return {"status": "down", "detail": f"MAST HLSP did not answer ({exc})"}
        if not data:
            missing.append(s)
            continue
        t, m, c = read_qlp(data)
        if m.size:
            ts.append(t)
            ms.append(m - np.median(m))
            used.append(s)
            cad.append(c)
    tm = f", T {tmag:.1f}" if tmag is not None else ""
    if not used:
        return {"status": "none", "detail": f"TIC {tic}{tm}: sectors {', '.join(map(str, sectors))}, but no QLP "
                                            "light curve (QLP covers stars to about T 13.5)"}
    # 2.4.0 Fable review P4-15: one slow (30-minute) sector no longer blocks short periods in the fast sectors: a
    # sector whose cadence cannot test our period (or the range's top) is left out when faster sectors are there
    want = float(period) if period else float(max_period)
    can = [i for i, c in enumerate(cad) if 2.0 * c * 1.02 < want]
    slow = []
    if can and len(can) < len(used):
        slow = [used[i] for i in range(len(used)) if i not in can]
        ts, ms, used, cad = [ts[i] for i in can], [ms[i] for i in can], [used[i] for i in can], [cad[i] for i in can]
    t = np.concatenate(ts)
    m = np.concatenate(ms)
    nyq_p = 2.0 * max(cad) if cad else min_period
    lo = max(float(min_period), nyq_p * 1.02)
    detail = (f"TIC {tic}{tm}: QLP sectors {', '.join(map(str, used))}"
              + (f" (no QLP light curve for {', '.join(map(str, missing))})" if missing else "")
              + (f" (sectors {', '.join(map(str, slow))} left out: their cadence is too slow for this period)"
                 if slow else ""))
    if lo >= float(max_period):
        return {"status": "none", "detail": detail + f": TESS's cadence ({max(cad) * 1440:.0f} min) is too slow for "
                                                     "this period range"}
    r = search(t, m, None, lo, max_period)
    if not r["period"]:
        return {"status": "none", "detail": detail + ": too few good points"}
    note = TESS_NOTE
    if period and period < lo:
        note += f" Our period is shorter than the longest sector cadence allows ({lo * 1440:.0f} min)."
    return {"status": "ok", "period": r["period"], "power": r["power"], "fap": r["fap"], "n": r["n"],
            "detail": detail, "note": note, "relation": relation(r["period"], period), "tic": tic}


# ---- ATLAS (catalog) --------------------------------------------------------------------------------------------
def atlas(ra: float, dec: float, period: float | None, query=None) -> dict:
    """The ATLAS variable catalog entry at the position (via photometry_core._vizier_query, with its mirrors)."""
    if query is None:
        import photometry_core as core

        def query(src, r, d, rad, cols, sort, n):
            return core._vizier_query(src, r, d, rad, cols, sort, n)
    try:
        rows = query("J/AJ/156/241/table4", ra, dec, ATLAS_RADIUS_ARCSEC / 3600.0,
                     ["ATOID", "RAJ2000", "DEJ2000", "fp-LSper", "fp-period", "fp-lngfitper", "Class"], "_r", 5)
    except (OSError, ConnectionError, TimeoutError, ServiceDown, http.client.HTTPException) as exc:
        return {"status": "down", "detail": f"VizieR did not answer ({_first_line(exc)})"}
    except ValueError as exc:   # _vizier_query: every mirror failed or answered damaged
        return {"status": "down", "detail": f"VizieR did not answer ({_first_line(exc)})"}
    if not rows:
        return {"status": "none", "detail": "not in the ATLAS variable catalog"}
    r = rows[0]
    # 2.4.0 Fable review P4-20: a changed table is an unreadable answer (✖), never "did not answer"
    if not isinstance(r, dict) or "ATOID" not in r or "Class" not in r:
        raise BadAnswer("VizieR's ATLAS table came back without its ATOID / Class columns")

    def num(k):
        try:
            v = float(str(r.get(k, "")).strip())
            return v if math.isfinite(v) and v > 0 else None
        except ValueError:
            return None
    periods = [p for p in (num("fp-period"), num("fp-LSper"), num("fp-lngfitper")) if p]
    cls = str(r.get("Class") or "").strip()
    name = str(r.get("ATOID") or "").strip()
    rel = None
    best = periods[0] if periods else None
    for p in periods:   # the catalog lists up to three periods: one that matches ours counts
        if relation(p, period) == "same":
            best, rel = p, "same"
            break
    if rel is None and best:
        rel = relation(best, period)
    listed = ", ".join(f"{p:.6g} d" for p in periods) or "no period"
    dubious = cls.lower() == "dubious"
    return {"status": "ok" if best else "none", "period": best, "relation": rel, "counts": not dubious,
            "detail": f"ATO {name}: class {cls or '—'}, periods {listed}",
            "note": ("ATLAS classes it dubious, so it does not count" if dubious else "")}   # P4-16 (b)


def _first_line(exc) -> str:
    """2.4.0 Fable review P4-16 (e): the first line of an error (VizieR's lists every mirror on its own line)."""
    return (str(exc).strip().splitlines() or [""])[0].rstrip(".")


# ---- Gaia DR4 (2.4.0 Fable G-5) ---------------------------------------------------------------------------------
def _tap(adql: str, get=http_get) -> list[dict]:
    import csv
    data = urllib.parse.urlencode({"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "csv",
                                   "QUERY": adql}).encode("ascii")
    raw = get(GAIA_TAP, data=data)
    text = raw.decode("utf-8", "replace") if raw else ""
    reader = csv.DictReader(io.StringIO(text))
    if "source_id" not in (reader.fieldnames or []):
        if "Server overloaded" in text or "Service Unavailable" in text:
            raise ServiceDown("the archive is overloaded")
        raise BadAnswer("the Gaia archive's reply is not a table: " + (text.strip()[:80] or "an empty answer"))
    return list(reader)


def gaia_star_adql(ra: float, dec: float) -> str:
    r = GAIA_MATCH_ARCSEC / 3600.0
    return ("SELECT TOP 5 g.source_id, g.phot_g_mean_mag, g.phot_variable_flag, g.phot_variable_best_class, "
            f"DISTANCE(POINT('ICRS', g.ra, g.dec), POINT('ICRS', {ra:.7f}, {dec:.7f})) AS dist "
            "FROM gaiadr4.gaia_source AS g "
            f"WHERE 1 = CONTAINS(POINT('ICRS', g.ra, g.dec), CIRCLE('ICRS', {ra:.7f}, {dec:.7f}, {r:.7f})) "
            "ORDER BY dist")


def gaia_details_adql(source_id) -> str:
    """By source_id (fast; the same joins by position took 42 s, live 6 Dec): spread, instrumental indicators and
    every class table's period."""
    sid = int(source_id)
    cols = ", ".join(f"t{k}.{c} AS p{k}" for k, (_t, c, _u) in enumerate(GAIA_CLASS_PERIODS))
    joins = " ".join(f"LEFT OUTER JOIN gaiadr4.{t} AS t{k} ON t{k}.source_id = g.source_id"
                     for k, (t, _c, _u) in enumerate(GAIA_CLASS_PERIODS))
    return ("SELECT g.source_id, v.iqr_mag_g_fov, sp.phot_g_corr_ipd, sp.phot_g_corr_exf, " + cols + " "
            "FROM gaiadr4.gaia_source AS g "
            "LEFT OUTER JOIN gaiadr4.vari_summary AS v ON v.source_id = g.source_id "
            "LEFT OUTER JOIN gaiadr4.spurious_signal AS sp ON sp.source_id = g.source_id " + joins +
            f" WHERE g.source_id = {sid}")


def _f(v):
    try:
        x = float(str(v).strip())
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def gaia_class_period(row: dict):
    """(period in days, class table) from the details row, or (None, "")."""
    for k, (t, _c, unit) in enumerate(GAIA_CLASS_PERIODS):
        v = _f(row.get(f"p{k}"))
        if v and v > 0:
            return (1.0 / v if unit == "freq" else v), t.replace("vari_", "").replace("_", " ")
    return None, ""


GAIA_CCD_REJECT_BITS = 0xC0   # DR4 phot_ccd_proc_flags bit 6 (pre-filtered out) and bit 7 (rejected in accumulation)


def gaia_transit_rejected(flags) -> bool:
    """True when a DR4 phot_ccd_proc_flags array ("(SM, AF1, ..., AF9, BP, RP)") marks more than half of the AF1-AF9
    CCDs as left out of Gaia's own mean G (bit 6 or 7). A missing or unreadable field rejects nothing."""
    try:
        vals = [int(float(x)) for x in re.split(r"[,\s]+", str(flags or "").strip().strip("()[]{}")) if x.strip()]
    except (ValueError, OverflowError):
        return False
    af = vals[1:10]
    if len(af) < 9:
        return False
    return 2 * sum(1 for v in af if v & GAIA_CCD_REJECT_BITS) > len(af)


def parse_gaia_epoch_csv(text: str):
    """(time d, G mag, G mag error or None): parse_gaia_epoch_counted() without the counts."""
    t, m, err, _rej, _all = parse_gaia_epoch_counted(text)
    return t, m, err


def parse_gaia_epoch_counted(text: str):
    """(time d, G mag, G mag error or None) from DataLink's epoch photometry CSV (DATAMODEL_STANDARD). Rows without a
    G magnitude are dropped, and so are the transits Gaia itself rejected: a rejected_by_* column true (older files),
    or, in the DR4 file (live 7 Dec 2026, no rejected_by_* columns), a transit whose phot_ccd_proc_flags mark more
    than half of its AF1-AF9 CCDs bit 6 (excluded by pre-filtering) or bit 7 (rejected in the source accumulation).
    S033's faint DR4 component: 29 of 78 transits, all on the bright level, are Gaia-rejected (the 0.20" split).
    Returns (t, m, err, visits Gaia rejected, visits in the file)."""
    import csv
    reader = csv.DictReader(io.StringIO(text))
    head = reader.fieldnames or []
    if "g_obs_time" not in head or "g_mag" not in head:
        raise BadAnswer("Gaia's epoch photometry came back without g_obs_time / g_mag: " + ",".join(head)[:80])
    rej = [h for h in head if h.startswith("rejected_by")]
    t, m, e = [], [], []
    n_all = n_rej = 0
    for row in reader:
        n_all += 1
        if any(str(row.get(h) or "").strip().lower() in ("true", "1", "t") for h in rej) \
                or gaia_transit_rejected(row.get("phot_ccd_proc_flags")):
            n_rej += 1
            continue
        ti, mi = _f(row.get("g_obs_time")), _f(row.get("g_mag"))
        if ti is None or mi is None:
            continue
        t.append(ti)
        m.append(mi)
        fl, fe = _f(row.get("g_flux")), _f(row.get("g_flux_error"))
        e.append(1.0857 * fe / fl if fl and fe and fl > 0 else None)
    t, m = np.asarray(t, float), np.asarray(m, float)
    err = None if any(x is None for x in e) or not e else np.asarray(e, float)
    return t, m, err, n_rej, n_all


def gaia(ra: float, dec: float, period: float | None, min_period: float, max_period: float, get=http_get,
         held=None) -> dict:
    """Gaia DR4 at the position: catalog answer (flag, class, class period) and its own epoch-photometry search.
    held(): seconds the busy ESA archive is still left alone (photometry_core.gaia_archive_held); asked then = down."""
    if held is None:
        try:
            import photometry_core as core
            held = core.gaia_archive_held
        except Exception:
            held = None
    if held is not None and held() > 0:
        try:   # Fable P240-14: a time-out hold is not "busy"
            import photometry_core as core
            why = "did not answer in time" if core._GAIA_HELD_WHY[0] == "no answer" else "is busy (too many requests)"
        except Exception:
            why = "is busy (too many requests)"
        return {"status": "down", "detail": f"the Gaia archive {why}: asked again later"}
    try:
        rows = _tap(gaia_star_adql(ra, dec), get)
    except ServiceDown as exc:
        return {"status": "down", "detail": f"the Gaia archive did not answer ({exc})"}
    if not rows:
        return {"status": "none", "detail": f"no Gaia DR4 star within {GAIA_MATCH_ARCSEC:.0f}″"}
    # independent review R3-5: a star nearer by less than the scan position's error is not surely the one: of the
    # stars within GAIA_PAIR_TIE_ARCSEC of the nearest, the brightest is asked (it is what the aperture measured)
    d0 = (_f(rows[0].get("dist")) or 0.0) * 3600.0
    tied = [r for r in rows if (_f(r.get("dist")) or 0.0) * 3600.0 - d0 <= GAIA_PAIR_TIE_ARCSEC]
    star = min(tied, key=lambda r: _f(r.get("phot_g_mean_mag")) if _f(r.get("phot_g_mean_mag")) is not None
               else 99.0)
    rows = [star] + [r for r in rows if r is not star]
    sid = str(star.get("source_id") or "").strip()
    gmag = _f(star.get("phot_g_mean_mag"))
    flag = str(star.get("phot_variable_flag") or "").strip()
    cls = str(star.get("phot_variable_best_class") or "").strip()
    sep = (_f(star.get("dist")) or 0.0) * 3600.0
    head = f"Gaia DR4 {sid}" + (f", G {gmag:.2f}" if gmag is not None else "") + f", {sep:.2f}″ off"
    others = [f"Gaia DR4 {r.get('source_id')} ({(_f(r.get('dist')) or 0) * 3600:.2f}″"
              + (f", G {_f(r.get('phot_g_mean_mag')):.2f}" if _f(r.get("phot_g_mean_mag")) is not None else "")
              + f", {gaia_flag_words(r.get('phot_variable_flag'))}"
              + (f", class {str(r.get('phot_variable_best_class')).strip()}"
                 if str(r.get("phot_variable_best_class") or "").strip() else "") + ")"
              for r in rows[1:]]   # independent review R3-5: each with G, flag and class
    words = [gaia_flag_words(flag)]   # independent review R3-11 (b)
    if cls:
        words.append("class " + cls + (f" ({GAIA_CLASS_WORDS[cls]})" if cls in GAIA_CLASS_WORDS else ""))
    try:
        det = _tap(gaia_details_adql(sid), get)
    except ServiceDown as exc:
        return {"status": "down", "detail": f"{head}: the Gaia archive did not answer the details ({exc})"}
    det = det[0] if det else {}
    iqr = _f(det.get("iqr_mag_g_fov"))
    if iqr is not None:
        words.append(f"G spread {iqr * 1000:.0f} mmag")
    cat_p, table = gaia_class_period(det)
    if cat_p:
        words.append(f"{table} period {cat_p:.6g} d")
    instrumental = any(abs(_f(det.get(k)) or 0.0) >= GAIA_SPURIOUS_CORR for k in ("phot_g_corr_ipd", "phot_g_corr_exf"))
    notes = [GAIA_TCB_NOTE]
    if others:
        notes.insert(0, "Gaia lists more stars here: " + ", ".join(others) + "; the "
                     + ("brightest of the nearest" if len(tied) > 1 else "nearest") + " is the one asked.")
    if instrumental:
        notes.insert(0, "Gaia's own indicators tie this star's G variation to the instrument (scan pattern or a "
                        "neighbor's light), so it does not count.")
    # the epoch photometry and our own search
    ls, ep_words = None, ""
    try:
        q = urllib.parse.urlencode({"ID": f"Gaia DR4 {sid}", "RETRIEVAL_TYPE": "EPOCH_PHOTOMETRY",
                                    "DATA_STRUCTURE": "DATAMODEL_STANDARD", "FORMAT": "csv"})
        raw = get(f"{GAIA_DATALINK}?{q}")
        if raw:
            t, m, e, n_rej, n_all = parse_gaia_epoch_counted(raw.decode("utf-8", "replace"))
            # 7 Dec 2026 review: the line says how many visits Gaia's own rejects took out
            notes_ep = [f"{n_rej} of {n_all} visits left out: Gaia's own rejects"] if n_rej else []
            if t.size >= MIN_POINTS:
                t, m, e2, cnote = _clip(t, m, e if e is not None else np.ones(t.size))
                notes_ep += [cnote] if cnote else []
                tail = f" ({'; '.join(notes_ep)})" if notes_ep else ""
                if t.size < MIN_POINTS:
                    ep_words = f"epoch photometry {t.size} points (too few after cleaning){tail}"
                else:
                    ls = search(t, m, e2 if e is not None else None, min_period, max_period)
                    if ls.get("period"):
                        ep_words = (f"epoch photometry {ls['n']} points: P {ls['period']:.6f} d "
                                    f"(power {ls['power']:.2f}){tail}")
                    else:   # 7 Dec 2026 review: said, never silent
                        ep_words = f"epoch photometry {ls.get('n') or t.size} points: no period found{tail}"
            else:
                tail = f" ({'; '.join(notes_ep)})" if notes_ep else ""
                ep_words = f"epoch photometry {t.size} points (too few){tail}"
        else:
            ep_words = "no epoch photometry"
    except ServiceDown as exc:
        ep_words = f"epoch photometry not reached ({exc})"
    except BadAnswer as exc:
        # independent review R3-10: an unreadable epoch answer never costs the catalog answer already in hand
        ep_words = f"epoch photometry unreadable ({str(exc)[:80]})"
    detail = head + ": " + ", ".join(words) + (f"; {ep_words}" if ep_words else "")
    # the period that answers: Gaia's own class period first (its classification used every band), else our search.
    # Independent review R3-2: when our search of Gaia's epochs finds the night's period and the class period does
    # not, the search answers (its FAP must still be significant); the detail names both.
    ls_p = (ls or {}).get("period")
    use_ls = bool(cat_p and ls_p and period and relation(ls_p, period) == "same"
                  and relation(cat_p, period) != "same")
    if use_ls:
        notes.insert(0, f"Gaia's class table gives {cat_p:.6g} d; its epoch photometry, searched here, gives the "
                        "night's period.")
        cat_p = None
    found, fap = (cat_p, None) if cat_p else (ls_p, (ls or {}).get("fap"))
    if not found:
        return {"status": "none", "detail": detail, "note": " ".join(notes), "counts": not instrumental,
                "gaia_class": cls, "source_id": sid}
    out = {"status": "ok", "period": found, "relation": relation(found, period), "detail": detail,
           "note": " ".join(notes), "counts": not instrumental, "gaia_class": cls, "source_id": sid}
    if not cat_p:
        out.update(power=ls.get("power"), fap=fap, n=ls.get("n"))   # a search: its FAP must be significant
    return out


# ---- the whole check -------------------------------------------------------------------------------------------
def check(ra: float, dec: float, period: float | None, *, min_period: float = 0.02, max_period: float = 20.0,
          surveys=SURVEYS, get=http_get, vizier=None, progress=None) -> dict:
    """progress(text) (2.4.0 Fable review P4-17): called as each survey is asked, so the busy bar's words move."""
    out = {"utc": utc_now(), "period": period, "ra": ra, "dec": dec, "surveys": {}, "agree": [], "alias": [],
           "harmonic": []}
    for n, s in enumerate(surveys, 1):
        if progress is not None:
            try:
                progress(f"asking {s} ({n} of {len(surveys)})…")
            except Exception:
                pass
        try:
            if s == "ZTF":
                r = ztf(ra, dec, period, min_period, max_period, get)
            elif s == "TESS":
                r = tess(ra, dec, period, min_period, max_period, get)
            elif s == "ATLAS":
                r = atlas(ra, dec, period, vizier)
            elif s == "Gaia":
                r = gaia(ra, dec, period, min_period, max_period, get)   # 2.4.0 Fable G-5
            else:
                continue
        except Exception as exc:   # an answer we cannot read (or a bug): said as ✖, never passed as "none", and
            r = {"status": "error", "detail": f"{type(exc).__name__}: {exc}"}   # the other surveys still run
        out["surveys"][s] = r
        if counts(r) and r.get("relation") == "same":
            out["agree"].append(s)
        elif counts(r) and r.get("relation") == "alias":
            out["alias"].append(s)
        elif counts(r) and r.get("relation") == "harmonic":   # P4-2: support, said as such
            out["harmonic"].append(s)
    out["summary"] = summary(out)
    return out


def counts(r: dict) -> bool:
    """A survey's answer counts as evidence: it answered, its peak is significant (ZTF, TESS: FAP < AGREE_FAP), and
    ATLAS does not class the star dubious."""
    if not r or r.get("status") != "ok" or not r.get("period"):
        return False
    if r.get("counts") is False:
        return False
    fap = r.get("fap")
    if "fap" in r and (fap is None or not (fap < AGREE_FAP)):
        return False
    return True


def summary(res: dict) -> str:
    """2.4.0 Fable review P4-2 / P4-3 / P4-16: half or twice our period is named as support (usual for an eclipsing
    binary); with no period of ours (a drifting star) the surveys' periods are listed with no verdict; when no survey
    answered the head says so instead of "No outside survey confirms"."""
    parts = []
    ours = res.get("period")
    for s, r in (res.get("surveys") or {}).items():
        st = r.get("status")
        if st == "down":
            parts.append(f"{s} did not answer")
        elif st == "error":
            parts.append(f"{s}: unreadable answer ({r.get('detail')})")
        elif not counts(r) and r.get("period"):
            why = ("dubious in ATLAS" if r.get("counts") is False and s == "ATLAS" else
                   "Gaia ties its variation to the instrument" if r.get("counts") is False else
                   "peak not significant")
            parts.append(f"{s} finds {r['period']:.6g} d, not counted ({why})")
        elif st == "none":
            parts.append(f"{s}: nothing usable")
        elif r.get("relation") == "same":
            parts.append(f"{s} finds the same period ({r['period']:.6f} d)")
        elif not ours:
            parts.append(f"{s} finds {r['period']:.6g} d")
        elif r.get("relation") == "alias":
            k = alias_k(r["period"], ours)
            parts.append(f"{s} finds our {'+' if (k or 1) > 0 else '−'}{abs(k or 1)} c/d alias ({r['period']:.6f} d)")
        elif r.get("relation") == "harmonic":
            half = r["period"] < ours
            parts.append(f"{s} finds {'half' if half else 'twice'} our period ({r['period']:.6f} d): usual for an "
                         "eclipsing binary")
        elif r.get("relation") == "daily":
            parts.append(f"{s} finds {r['period']:.6g} d (about 1 day: the daily sampling alias, not a period)")
        elif r.get("period"):
            parts.append(f"{s} finds {r['period']:.6g} d ({r.get('relation') or 'other'})")
    answered = [r for r in (res.get("surveys") or {}).values() if r.get("status") in ("ok", "none", "error")]
    if not answered and res.get("surveys"):
        head = "No outside survey could be asked: try again later."
    elif not ours:
        head = "No period of ours to compare (the scan lists none for this star): here is what each survey finds."
    elif res.get("agree"):
        head = "Outside data agrees: " + " and ".join(res.get("agree") or []) + "."
    elif res.get("harmonic"):
        head = ("Outside data supports the period: " + " and ".join(res["harmonic"])
                + " find half or twice it (usual for an eclipsing binary).")
    else:
        head = "No outside survey confirms the period."
    return head + (" " + "; ".join(parts) + "." if parts else "")

