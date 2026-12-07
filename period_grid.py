"""2.4.0 (#134): a Lomb-Scargle search whose memory cannot run away.

Lomb-Scargle's grid step is 1/(samples_per_peak x time span), so the number of frequencies grows with the span: one
night is ~100, but two nights seven years apart (Joanna's WASP-50 b series, 2,571 days) with the 0.02-20 d range is
1,027,453. Searched in one go that took ~1.2 GB and closed SHOBS-P on a laptop. Here a grid up to CHUNK frequencies is
searched exactly as before (astropy's autopower). A longer one is searched on the very same frequencies, CHUNK at a
time: every frequency is still tried, so the best peak is the one the whole grid gives, but only one chunk is in memory
at once. What comes back is a line thinned to a screen's worth (each bucket's lowest and highest point, so every peak
stays, plus both ends) with the best peak and its full-grid neighbors included, for the parabola refinement.
(A coarse grid would not do: two nights years apart give a comb of near-equal peaks 1/span apart, and sampling it
coarsely picks a different tooth.)

search(ls, fmin, fmax, samples_per_peak) -> (frequency ascending, power, parts): parts is 1 for the one-go grid.
thin(x, y, n) keeps a line's shape for plotting.
"""
import numpy as np

CHUNK = 100_000           # frequencies in memory at once (~30 MB; the 1.03 million in one go took ~1.2 GB)
PLOT_POINTS = 4000        # buckets for a periodogram line and its hover (two points each)


def _grid_size(fmin: float, fmax: float, df: float) -> int:
    # astropy's autofrequency: 1 + round((fmax - fmin) / df)
    return 1 + int(round((fmax - fmin) / df)) if fmax > fmin and df > 0 else 1


def _span(ls) -> float:
    t = ls.t.value if hasattr(ls.t, "value") else ls.t
    span = float(np.ptp(np.asarray(t, float)))
    return span if span > 0 else 1.0


def thin_indices(y, n: int = PLOT_POINTS):
    """Indices (ascending) of each of n buckets' lowest and highest finite point, plus both ends."""
    y = np.asarray(y, float)
    if y.size <= 2 * n:
        return np.arange(y.size)
    edges = np.linspace(0, y.size, n + 1).astype(int)
    keep = {0, y.size - 1}
    for a, b in zip(edges[:-1], edges[1:]):
        if b <= a:
            continue
        seg = y[a:b]
        if not np.isfinite(seg).any():
            keep.add(a)
            continue
        keep.add(a + int(np.nanargmin(seg)))
        keep.add(a + int(np.nanargmax(seg)))
    return np.asarray(sorted(keep), int)


def thin(x, y, n: int = PLOT_POINTS):
    """(x, y) with about 2 n points at most, in the original order; short arrays come back unchanged."""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    idx = thin_indices(y, n)
    return x[idx], y[idx]


def search(ls, fmin: float, fmax: float, samples_per_peak: int = 8, chunk: int = CHUNK):
    """(frequency, power, parts) for a LombScargle object over [fmin, fmax]; frequency ascending."""
    df = 1.0 / (samples_per_peak * _span(ls))   # astropy's autofrequency step
    n = _grid_size(fmin, fmax, df)
    if n <= chunk:
        freq, power = ls.autopower(minimum_frequency=fmin, maximum_frequency=fmax, samples_per_peak=samples_per_peak)
        return np.asarray(freq, float), np.asarray(power, float), 1
    per_chunk = max(16, int(round(PLOT_POINTS * chunk / n)))
    keep_i, keep_p = [], []
    best_i, best_p = 0, -np.inf
    parts = 0
    for a in range(0, n, chunk):
        b = min(n, a + chunk)
        idx = np.arange(a, b)
        p = np.asarray(ls.power(fmin + df * idx, assume_regular_frequency=True), float)
        parts += 1
        if np.isfinite(p).any():
            j = int(np.nanargmax(p))
            if p[j] > best_p:
                best_i, best_p = a + j, float(p[j])
        sel = thin_indices(p, per_chunk)
        keep_i.append(idx[sel])
        keep_p.append(p[sel])
    # the best peak with its two full-grid neighbors each side (lomb_scargle's parabola uses the nearest two)
    near = np.arange(max(0, best_i - 2), min(n, best_i + 3))
    keep_i.append(near)
    keep_p.append(np.asarray(ls.power(fmin + df * near, assume_regular_frequency=False), float))
    i_all = np.concatenate(keep_i)
    p_all = np.concatenate(keep_p)
    i_all, first = np.unique(i_all, return_index=True)
    p_all = p_all[first]
    # the neighbors' own values win over a chunk's (computed alike, but keep one source for the peak's parabola)
    pos = np.searchsorted(i_all, near)
    p_all[pos] = keep_p[-1]
    return fmin + df * i_all.astype(float), p_all, parts
