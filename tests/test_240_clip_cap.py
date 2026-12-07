"""7 Dec 2026 (John): the outside-data bright-side clip is capped. When more than CLIP_MAX_FRACTION of the points
lie past the cut (a fifth: 10 % first, raised to 20 % the same morning) they are part of the light curve, not
outliers, so nothing is clipped and the survey line says so. Found on the first live Gaia DR4 DataLink answer
(7 Dec 2026). That answer has no rejected_by_* columns, so the DR4 transits Gaia itself left out of its mean G
(phot_ccd_proc_flags bit 6 or 7 on most AF CCDs) are dropped instead: on S033's faint DR4 component that is the 29
bright transits of the 0.20" split. Fixture: the live answer for Gaia DR4 440531844917447552, as delivered."""
import os
import unittest

import numpy as np

import outside_data as od

with open(os.path.join(os.path.dirname(__file__), "data_dr4_epoch_s033.csv"), encoding="utf-8") as _fh:
    DR4_S033 = _fh.read()


def _star(n_bright, n=100):
    m = 13.6 + np.random.default_rng(1).normal(0, 0.01, n)
    m[:n_bright] = 12.9
    return np.arange(float(n)), m, np.full(n, 0.01)


class TestClipCap(unittest.TestCase):
    def test_lone_bright_points_still_clipped(self):
        t, m, e = _star(2)
        t2, m2, e2, note = od._clip(t, m, e)
        self.assertEqual(m2.size, 98)
        self.assertEqual(note, "")

    def test_boundary_a_fifth_clipped_more_kept(self):
        t2, m2, e2, note = od._clip(*_star(20))
        self.assertEqual((m2.size, note), (80, ""))          # exactly a fifth: still outliers
        t2, m2, e2, note = od._clip(*_star(21))
        self.assertEqual(m2.size, 100)                        # more than a fifth: part of the light curve
        self.assertIn("bright points kept: 21 of 100", note)
        self.assertIn("too many to be outliers", note)

    def test_dimming_never_clipped(self):
        m = np.r_[np.full(80, 13.6), np.full(20, 14.4)]   # eclipses: faint side, never touched
        t2, m2, e2, note = od._clip(np.arange(100.0), m, np.full(100, 0.01))
        self.assertEqual((m2.size, note), (100, ""))

    def test_ztf_line_names_the_kept_points(self):
        rng = np.random.default_rng(3)
        rows = ["oid,hjd,mag,magerr,catflags,filtercode"]
        for i, ti in enumerate(np.sort(rng.uniform(58300, 60300, 120))):
            mag = (13.34 if i % 3 == 0 else 13.64) + rng.normal(0, 0.005)
            rows.append(f"1,{ti},{mag},0.01,0,zg")
        r = od.ztf(42.0508, 50.8819, 0.1, 0.02, 20.0, get=lambda url, data=None: ("\n".join(rows) + "\n").encode())
        self.assertIn("zg 120 points", r["detail"])
        self.assertIn("bright points kept: 40 of 120", r["detail"])

    def test_ztf_band_without_a_period_is_named(self):
        rows = ["oid,hjd,mag,magerr,catflags,filtercode"] + [f"1,{58300 + i},13.6,0.01,0,zr" for i in range(50)]
        real = od.search
        try:
            od.search = lambda *a, **k: {"period": None, "power": None, "fap": None, "n": 50}
            r = od.ztf(42.0, 50.0, 0.1, 0.02, 20.0, get=lambda url, data=None: ("\n".join(rows) + "\n").encode())
        finally:
            od.search = real
        self.assertEqual(r["status"], "none")
        self.assertIn("zr 50 points: no period found", r["detail"])


class TestGaiaDR4File(unittest.TestCase):
    def test_flags_read(self):
        self.assertTrue(od.gaia_transit_rejected("(0, 128, 128, 128, 128, 128, 128, 128, 128, 128, 7680, 7680)"))
        self.assertTrue(od.gaia_transit_rejected("(0, 64, 64, 64, 64, 64, 0, 0, 0, 0, 7680, 7680)"))   # 5 of 9
        self.assertFalse(od.gaia_transit_rejected("(0, 128, 128, 128, 128, 0, 0, 0, 0, 0, 7680, 7680)"))  # 4 of 9
        self.assertFalse(od.gaia_transit_rejected("(0, 0, 72, 0, 0, 0, 0, 0, 0, 0, 7680, 7680)"))
        for junk in (None, "", "(1, 2)", "(a, b, c)"):
            self.assertFalse(od.gaia_transit_rejected(junk))

    def test_live_s033_file(self):
        self.assertNotIn("rejected_by", DR4_S033)          # DR4 delivers none
        t, m, e = od.parse_gaia_epoch_csv(DR4_S033)
        self.assertEqual(t.size, 49)                         # 78 transits, 29 Gaia-rejected
        self.assertGreater(m.min(), 13.45)                   # the bright (split) level is gone
        self.assertIsNotNone(e)

    def test_gaia_line_through_the_real_path(self):
        star = ("source_id,phot_g_mean_mag,phot_variable_flag,phot_variable_best_class,dist\n"
                "440531844917447552,13.64,VARIABLE,S,0.00002\n").encode()

        def get(url, data=None):
            if "data-server" in url:
                return DR4_S033.encode()
            if b"TOP" in (data or b"") or b"CIRCLE" in (data or b""):
                return star
            return b"source_id\n"                            # the details question: nothing more known

        r = od.gaia(42.0508, 50.8819, 0.1, 0.02, 20.0, get=get, held=lambda: 0)
        # 78 visits, 29 Gaia rejects; the 5 part-blended visits left are cleaned (5 of 49, under a fifth), and the
        # search then finds S033's own period (0.10297 d), not its half
        self.assertIn("epoch photometry 44 points: P 0.1029", r["detail"])
        self.assertIn("29 of 78 visits left out: Gaia's own rejects", r["detail"])
        self.assertNotIn("bright points kept", r["detail"])

    def _gaia_with(self, csv_text):
        star = ("source_id,phot_g_mean_mag,phot_variable_flag,phot_variable_best_class,dist\n"
                "1,13.64,VARIABLE,S,0.00002\n").encode()

        def get(url, data=None):
            if "data-server" in url:
                return csv_text.encode()
            return star if (b"TOP" in (data or b"") or b"CIRCLE" in (data or b"")) else b"source_id\n"
        return od.gaia(42.0508, 50.8819, 0.1, 0.02, 20.0, get=get, held=lambda: 0)

    def _two_level_csv(self, n=78):
        rng = np.random.default_rng(2)
        rows = ["solution_id,source_id,transit_id,g_n_obs,g_obs_time,g_flux,g_flux_error,g_mag"]   # no flags column
        for i, ti in enumerate(np.sort(rng.uniform(1700, 3650, n))):
            mi = (13.34 if i % 3 == 0 else 13.64) + rng.normal(0, 0.003)
            f = 10 ** (-0.4 * (mi - 25.7))
            rows.append(f"1,1,{i},8,{ti},{f},{f / 300},{mi}")
        return "\n".join(rows) + "\n"

    def test_gaia_line_names_kept_points(self):
        r = self._gaia_with(self._two_level_csv())
        self.assertIn("epoch photometry 78 points", r["detail"])
        self.assertIn("bright points kept: 26 of 78", r["detail"])

    def test_gaia_no_period_is_said(self):
        real = od.search
        try:
            od.search = lambda *a, **k: {"period": None, "power": None, "fap": None, "n": 78}
            r = self._gaia_with(self._two_level_csv())
        finally:
            od.search = real
        self.assertIn("epoch photometry 78 points: no period found (bright points kept", r["detail"])

    def test_too_few_after_cleaning(self):
        rows = ["oid,hjd,mag,magerr,catflags,filtercode"]
        rng = np.random.default_rng(5)
        for i in range(42):
            rows.append(f"1,{58300 + i},{(12.9 if i < 3 else 13.6) + rng.normal(0, 0.005)},0.01,0,zg")
        r = od.ztf(42.0, 50.0, 0.1, 0.02, 20.0, get=lambda url, data=None: ("\n".join(rows) + "\n").encode())
        self.assertIn("zg 39 points (too few after cleaning)", r["detail"])
        lines = self._two_level_csv(42).splitlines()
        body = [ln.rsplit(",", 1) for ln in lines[1:]]
        mags = [12.9 if i < 3 else 13.6 + 0.005 * np.sin(i) for i in range(42)]
        csv_text = "\n".join([lines[0]] + [f"{a},{m}" for (a, _), m in zip(body, mags)]) + "\n"
        r = self._gaia_with(csv_text)
        self.assertIn("epoch photometry 39 points (too few after cleaning)", r["detail"])

    def test_too_few_says_the_rejects(self):
        head, *rows = DR4_S033.splitlines()
        r = self._gaia_with("\n".join([head] + rows[:60]) + "\n")   # 60 visits, some rejected, under 40 left
        self.assertRegex(r["detail"], r"epoch photometry \d+ points \(too few\) \(\d+ of 60 visits left out: "
                                      r"Gaia's own rejects\)")

    def test_flags_other_spellings(self):
        self.assertTrue(od.gaia_transit_rejected("[0 128.0 128.0 128.0 128.0 128.0 0 0 0 0 7680 7680]"))


if __name__ == "__main__":
    unittest.main()
