"""2.4.0 #173 (John, 1 Jan 2027): Tycho-2 stars under 2 arcsec apart count as one star, their light added up, as Gaia's
pairs do. HD 219134's LCO comp TYC 4006-454-1 (V 7.109) with TYC 4006-454-2 (V 9.120) is V 6.950."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import photometry_core as core  # noqa: E402
import star_record as sr  # noqa: E402
from test_240_dec31_nits import RA, DEC, app_with  # noqa: E402

A, B = "TYC 4006-454-1", "TYC 4006-454-2"


def t(name, v, dra=0.0, ddec=0.0, b=True, cat="Tycho-2", **kw):
    """A catalog row as fetch_tycho2 makes it: V = VT - 0.09 (BT - VT), B - V = 0.85 (BT - VT), here BT - VT = 1."""
    ra, dec = RA + dra / 3600 / 0.538, DEC + ddec / 3600
    mags = {"V": v, "B": v + 0.85} if b else {}
    return dict({"auid": name, "label": f"{v:.1f}" if b else "", "ra": ra, "dec": dec, "mag": mags.get("V"), "mags": mags,
                 "band": "V", "catalog": cat, "bright": v + 0.09, "service": "VizieR I/259", "pm": (6.4, -23.8),
                 "pos0": (ra, dec, 2000.0)}, **kw)


def pair(sep=1.1, **kw):
    return [t(A, 7.10865), t(B, 9.11998, ddec=sep, **kw)]


class TychoPairs(unittest.TestCase):
    def one(self, by, band="V"):
        stars = core.merge_catalogs(by, band)
        self.assertEqual(len(stars), 1)
        return stars[0]

    def test_the_light_of_both(self):
        for rows in (pair(), pair()[::-1]):
            s = self.one({"Tycho-2": rows})
            self.assertEqual(s["auid"], A)
            self.assertAlmostEqual(s["mag"], 6.9505, 3)
            self.assertAlmostEqual(s["mags"]["B"] - s["mags"]["V"], 0.85, 6)
            src = s["sources"]["Tycho-2"]
            self.assertEqual(src["pair"]["names"], [B])
            self.assertAlmostEqual(src["pair"]["sep"], 1.1, 2)
            self.assertNotIn("mag_kind", src)
            self.assertNotIn("Gaia", src["service"])
            self.assertIn(B, core.star_names(s))

    def test_only_under_two_arcsec(self):
        self.assertEqual(len(core.merge_catalogs({"Tycho-2": pair(1.9)})), 1)
        two = core.merge_catalogs({"Tycho-2": pair(2.1)})
        self.assertEqual(sorted(round(s["mag"], 3) for s in two), [7.109, 9.12])

    def test_the_fainter_without_bt(self):   # its V is VT with the brighter star's color; its B is not known
        s = self.one({"Tycho-2": pair(b=False)})
        self.assertAlmostEqual(s["mag"], 6.9505, 3)
        self.assertNotIn("B", s["mags"])

    def test_the_brighter_without_bt(self):   # no V, as for a lone star without BT
        self.assertIsNone(self.one({"Tycho-2": [t(A, 7.10865, b=False), t(B, 9.11998, ddec=1.1)]})["mag"])

    def test_gaia_comes_first(self):
        def g(name, v, ddec):
            return t(name, v, ddec=ddec, cat="Gaia DR3", service="VizieR I/355 (V from G)")
        s = self.one({"Gaia DR3": [g("Gaia DR3 1", 7.17, 0.0), g("Gaia DR3 2", 9.15, 1.1)], "Tycho-2": pair()})
        self.assertAlmostEqual(s["mag"], core._sum_mags([7.17, 9.15]), 6)
        self.assertAlmostEqual(s["cat_mags"]["Tycho-2"]["V"], 6.9505, 3)
        self.assertEqual(s["auid"], A)

    def test_the_rows_are_not_changed(self):   # the field cache keeps the catalog's own rows
        rows = core.CatalogRows(pair())
        rows.incomplete = "cut"
        out = core.merge_close_tycho_pairs(rows)
        self.assertEqual((len(out), out.incomplete), (1, "cut"))
        self.assertEqual([r["mag"] for r in rows], [7.10865, 9.11998])
        lone = [t(A, 7.10865)]
        self.assertIs(core.merge_close_tycho_pairs(lone), lone)

    def test_a_series_of_either_half_finds_it(self):
        for sep in (1.1, 1.9):   # at 1.9 the fainter half's own place is over 1 arcsec from the pair's
            stars = core.merge_catalogs({"Tycho-2": pair(sep)})
            app = app_with(*stars)
            for key, off, used in ((A, 0.0, 7.109), (B, sep, 9.12)):
                rec = sr.new_record(key, RA, DEC + off / 3600, "comp", (), {"Tycho-2": used}, used, "Tycho-2")
                self.assertIs(app._chart_star_for_record(rec), stars[0], (sep, key))
                app._record_learn(rec, stars[0])
                self.assertEqual((rec["names"], rec["v_used"], rec["v"]["Tycho-2"]), ([key], used, used))
                self.assertAlmostEqual(rec["v"]["Tycho-2 (pair counted as one)"], stars[0]["mag"], 6)


if __name__ == "__main__":
    unittest.main()
