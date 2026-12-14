"""2.4.0 #135 (John, 14 Dec 2026 08:39): a comp's catalog magnitude goes by WHERE IT CAME FROM.

Order for the Johnson-Cousins bands: AAVSO sequence > Gaia DR4 synthetic (GSPC) > Gaia DR3 synthetic (GSPC) >
APASS DR9 > Gaia V from G and BP-RP > Tycho-2. A GSPC magnitude Gaia flags outside its validated range keeps the GSPC
place (John 14 Dec, after the Landolt check) and its note. Sloan keeps the order it had (AAVSO > APASS > Gaia >
Tycho)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import photometry_core as core    # noqa: E402

RA, DEC = 42.0, 50.0


def gaia(release="DR4", v=12.30, service=None, kind=None, notes=None, b=None, ra=RA, sid="1", bright=12.1):
    rec = {"auid": f"Gaia {release} {sid}", "catalog": f"Gaia {release}", "ra": ra, "dec": DEC, "bright": bright,
           "mags": {"V": v}, "service": service or f"ESA Gaia archive ({release})"}
    if b is not None:
        rec["mags"]["B"] = b
    if kind:
        rec["mag_kind"] = kind
    if notes:
        rec["mag_notes"] = notes
    return rec


def apass(v=12.10, b=None, sloan=None):
    mags = {"V": v}
    if b is not None:
        mags["B"] = b
    mags.update(sloan or {})
    return {"auid": "APASS 1", "catalog": "APASS DR9", "ra": RA + 0.5 / 3600, "dec": DEC, "bright": v,
            "mags": mags, "service": "VizieR II/336"}


def seq(v=12.05):
    return {"auid": "000-BBB-111", "label": "120", "catalog": "AAVSO sequence", "ra": RA, "dec": DEC + 0.4 / 3600,
            "bright": v, "mags": {"V": v}, "service": "AAVSO VSP"}


def tycho(v=12.50):
    return {"auid": "TYC 1-2-1", "catalog": "Tycho-2", "ra": RA, "dec": DEC - 0.4 / 3600, "bright": v,
            "mags": {"V": v}, "service": "VizieR I/259"}


def merged(cats, band="V"):
    out = core.merge_catalogs(cats, band)
    assert len(out) == 1, out
    return out[0]


class MergeOrder(unittest.TestCase):
    def test_sequence_first(self):
        st = merged({"Gaia DR4": [gaia(kind={"V": core.GAIA_SYNTH})], "APASS DR9": [apass()],
                     "AAVSO sequence": [seq()], "Tycho-2": [tycho()]})
        self.assertEqual(st["mag_source"]["V"], "AAVSO sequence")
        self.assertAlmostEqual(st["mag"], 12.05)

    def test_gspc_before_apass(self):
        for rel in ("DR4", "DR3"):
            st = merged({f"Gaia {rel}": [gaia(rel, kind={"V": core.GAIA_SYNTH})], "APASS DR9": [apass()],
                         "Tycho-2": [tycho()]})
            self.assertEqual(st["mag_source"]["V"], f"Gaia {rel}")
            self.assertAlmostEqual(st["mag"], 12.30)
            self.assertEqual(st["catalog"], f"Gaia {rel}")

    def test_apass_before_v_from_g(self):
        for rel, svc in (("DR4", "ESA Gaia archive (DR4) (V from G, DR3 relation)"),
                         ("DR4", "Gaia DR4 (ARI Heidelberg mirror) (V from G, DR3 relation)"),
                         ("DR3", "VizieR I/355 (V from G and BP-RP)")):
            # with the record's own kind, and without it (a catalog cache written before #135: the service line)
            for kind in ({"V": core.GAIA_FROM_G}, None):
                st = merged({f"Gaia {rel}": [gaia(rel, service=svc, kind=kind)], "APASS DR9": [apass()]})
                self.assertEqual(st["mag_source"]["V"], "APASS DR9", (svc, kind))
                self.assertAlmostEqual(st["mag"], 12.10)

    def test_v_from_g_before_tycho(self):
        st = merged({"Gaia DR4": [gaia(kind={"V": core.GAIA_FROM_G})], "Tycho-2": [tycho()]})
        self.assertEqual(st["mag_source"]["V"], "Gaia DR4")

    def test_gspc_outside_range_keeps_the_gspc_place(self):
        out = {"V": core.GAIA_OUT_OF_RANGE}
        for rel in ("DR4", "DR3"):
            for kind in ({"V": core.GAIA_SYNTH_OUT}, None):   # own kind, or the note alone (an old cache)
                st = merged({f"Gaia {rel}": [gaia(rel, kind=kind, notes=out)], "APASS DR9": [apass()],
                             "Tycho-2": [tycho()]})
                self.assertEqual(st["mag_source"]["V"], f"Gaia {rel}")
                self.assertEqual(st["mag_notes"]["V"], core.GAIA_OUT_OF_RANGE)
                st = merged({f"Gaia {rel}": [gaia(rel, kind=kind, notes=out)], "AAVSO sequence": [seq()]})
                self.assertEqual(st["mag_source"]["V"], "AAVSO sequence")
                self.assertNotIn("V", st.get("mag_notes") or {})

    def test_b_band_follows_the_same_order(self):
        st = merged({"Gaia DR4": [gaia(b=13.0, kind={"V": core.GAIA_SYNTH, "B": core.GAIA_SYNTH})],
                     "APASS DR9": [apass(b=12.8)]}, "B")
        self.assertEqual(st["mag_source"]["B"], "Gaia DR4")
        self.assertAlmostEqual(st["mag"], 13.0)

    def test_sloan_keeps_apass_first(self):
        g = gaia(kind={"V": core.GAIA_SYNTH})
        g["mags"]["SR"] = 12.2
        g["mag_notes"] = {"SR": "Gaia synthetic SDSS (GSPC)"}
        st = merged({"Gaia DR4": [g], "APASS DR9": [apass(sloan={"SR": 12.0})]}, "SR")
        self.assertEqual(st["mag_source"]["SR"], "APASS DR9")
        self.assertEqual(st["mag_source"]["V"], "Gaia DR4")   # V still by #135

    def test_r_and_i_and_a_nan_gspc(self):
        g = gaia(kind={"V": core.GAIA_SYNTH, "R": core.GAIA_SYNTH, "I": core.GAIA_SYNTH})
        g["mags"].update(R=11.8, I=11.4)
        a = apass()
        a["mags"].update(R=11.7, I=11.3)   # (APASS has no R or I; a stand-in for any catalog after Gaia)
        for band, want in (("R", 11.8), ("I", 11.4)):
            st = merged({"Gaia DR4": [dict(g)], "APASS DR9": [dict(a)]}, band)
            self.assertEqual(st["mag_source"][band], "Gaia DR4")
            self.assertAlmostEqual(st["mags"][band], want)
        nan = gaia(v=float("nan"), kind={"V": core.GAIA_SYNTH})
        st = merged({"Gaia DR4": [nan], "APASS DR9": [apass()]})
        self.assertEqual(st["mag_source"]["V"], "APASS DR9")

    def test_every_v_from_g_service_line(self):
        for rel, svc in (("DR3", "ESA Gaia archive (DR3) (V from G)"),
                         ("DR3", "VizieR I/355 (ESA archive unavailable; V from G only)"),
                         ("DR3", "VizieR I/355 (V from G and BP-RP)"),
                         ("DR4", "ESA Gaia archive (DR4) (V from G, DR3 relation)")):
            self.assertEqual(core.gaia_mag_kind(gaia(rel, service=svc), "V"), core.GAIA_FROM_G, svc)
            st = merged({f"Gaia {rel}": [gaia(rel, service=svc)], "APASS DR9": [apass()]})
            self.assertEqual(st["mag_source"]["V"], "APASS DR9", svc)

    def test_unreliable_g_goes_after_apass(self):
        g = gaia(kind={"V": core.GAIA_SYNTH})
        g["gaia_unreliable_g"] = True
        st = merged({"Gaia DR4": [g], "APASS DR9": [apass()]})
        self.assertEqual(st["mag_source"]["V"], "APASS DR9")
        st = merged({"Gaia DR4": [dict(g)], "Tycho-2": [tycho()]})
        self.assertEqual(st["mag_source"]["V"], "Gaia DR4")

    def test_b_minus_v_follows_the_same_order(self):
        # Fable R1 finding 1, John 14 Dec: V, B and B-V from one catalog
        g = gaia(b=13.05, kind={"V": core.GAIA_SYNTH, "B": core.GAIA_SYNTH})
        st = merged({"Gaia DR4": [g], "APASS DR9": [apass(b=12.80)]})
        self.assertEqual(st["mag_source"]["V"], "Gaia DR4")
        self.assertEqual(st["colors"]["bv"][1], "Gaia DR4")
        self.assertAlmostEqual(st["colors"]["bv"][0], 0.75)
        # a V from G has no B: the color stays APASS's
        st = merged({"Gaia DR4": [gaia(kind={"V": core.GAIA_FROM_G})], "APASS DR9": [apass(b=12.80)]})
        self.assertEqual(st["colors"]["bv"][1], "APASS DR9")

    def test_order_constants(self):
        self.assertEqual(core.MAG_ORDER, ("AAVSO sequence", "Gaia DR4", "Gaia DR3", "APASS DR9", "Tycho-2"))
        cats = [c for c, _k in core.MAG_SLOTS]
        self.assertLess(cats.index("Gaia DR3"), cats.index("APASS DR9"))
        self.assertGreater(len(cats) - 1 - cats[::-1].index("Gaia DR3"), cats.index("APASS DR9"))


class Kinds(unittest.TestCase):
    CSV = ("source_id,ra,dec,pmra,pmdec,ref_epoch,phot_g_mean_mag,bp_rp,v_jkc_mag,b_jkc_mag,r_jkc_mag,i_jkc_mag,"
           "v_jkc_flag,b_jkc_flag,r_jkc_flag,i_jkc_flag\n"
           "1,42.0,50.0,0,0,2017.5,12.0,0.8,12.2,12.9,11.8,11.4,true,false,true,true\n"
           "2,42.1,50.0,0,0,2017.5,18.0,0.8,,,,,,,,\n")

    def test_parse_gaia_csv_records_where_each_came_from(self):
        a, b = core.parse_gaia_csv(self.CSV, "V", release="DR4")
        self.assertEqual(a["mag_kind"], {"V": core.GAIA_SYNTH, "B": core.GAIA_SYNTH_OUT, "R": core.GAIA_SYNTH,
                                         "I": core.GAIA_SYNTH})
        self.assertEqual(b["mag_kind"], {"V": core.GAIA_FROM_G})
        self.assertEqual(core.gaia_mag_kind(b, "V"), core.GAIA_FROM_G)

    def test_vizier_rows_are_from_g(self):
        rows = [{"RA_ICRS": "42.0", "DE_ICRS": "50.0", "Gmag": "15.0", "BP-RP": "0.9", "Source": "9",
                 "pmRA": "0", "pmDE": "0"}]
        st, = core.parse_gaia_vizier_rows(rows, "V", glimit=19.0)
        self.assertEqual(st["mag_kind"], {"V": core.GAIA_FROM_G})

    def test_pair_takes_its_worst_member(self):
        def pair(mate_v):
            head = gaia(v=12.0, kind={"V": core.GAIA_SYNTH}, bright=12.0)
            mate = gaia(v=mate_v, kind={"V": core.GAIA_FROM_G}, sid="2", ra=RA + 0.5 / 3600, bright=mate_v)
            return head, mate
        out = core.merge_close_gaia_pairs(list(pair(13.0)))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["mag_kind"]["V"], core.GAIA_FROM_G)   # the mate gives 28 % of the light
        st = merged({"Gaia DR4": list(pair(13.0)), "APASS DR9": [apass(v=11.9)]})
        self.assertEqual(st["mag_source"]["V"], "APASS DR9")
        # Fable R1 finding 2: a faint mate (0.4 % of the light) does not make the pair's V a V from G
        out = core.merge_close_gaia_pairs(list(pair(18.0)))
        self.assertEqual(out[0]["mag_kind"]["V"], core.GAIA_SYNTH)
        # old-cache members (no mag_kind): the service line decides
        head = gaia(v=12.0, bright=12.0)
        mate = gaia(v=12.5, sid="2", ra=RA + 0.5 / 3600, bright=12.5, service="VizieR I/355 (V from G and BP-RP)")
        out = core.merge_close_gaia_pairs([head, mate])
        self.assertEqual(out[0]["mag_kind"]["V"], core.GAIA_FROM_G)

    def test_pair_service_line_and_summed_share(self):
        # Fable R2 findings 1 and 3
        head = gaia(v=12.0, kind={"V": core.GAIA_SYNTH}, bright=12.0)
        faint = gaia(v=18.0, kind={"V": core.GAIA_FROM_G}, sid="2", ra=RA + 0.5 / 3600, bright=18.0)
        out, = core.merge_close_gaia_pairs([dict(head), faint])
        self.assertEqual(out["mag_kind"]["V"], core.GAIA_SYNTH)
        self.assertNotIn("V from G", out["service"])
        bright = gaia(v=13.0, kind={"V": core.GAIA_FROM_G}, sid="3", ra=RA + 0.5 / 3600, bright=13.0)
        out, = core.merge_close_gaia_pairs([dict(head), bright])
        self.assertIn("V from G for part of the pair", out["service"])
        # three mates at ~1.9 % each: 5.7 % together moves the V
        dm = -2.5 * __import__("math").log10(0.019 / 0.943)
        mates = [gaia(v=12.0 + dm, kind={"V": core.GAIA_FROM_G}, sid=str(10 + k), ra=RA + (0.3 + 0.2 * k) / 3600,
                      bright=12.0 + dm) for k in range(3)]
        out, = core.merge_close_gaia_pairs([dict(head)] + mates)
        self.assertEqual(out["mag_kind"]["V"], core.GAIA_FROM_G)
        # an out-of-range GSPC mate at 10 %: the pair is GSPC outside range (still the GSPC place)
        dm10 = -2.5 * __import__("math").log10(0.1 / 0.9)
        oor = gaia(v=12.0 + dm10, kind={"V": core.GAIA_SYNTH_OUT}, sid="20", ra=RA + 0.5 / 3600, bright=12.0 + dm10)
        out, = core.merge_close_gaia_pairs([dict(head), oor])
        self.assertEqual(out["mag_kind"]["V"], core.GAIA_SYNTH_OUT)
        self.assertEqual(core.gaia_slot_kind(out, "V"), core.GAIA_SYNTH)

    def test_unreliable_g_color_after_apass(self):
        # Fable R2 finding 2
        g = gaia(b=13.05, kind={"V": core.GAIA_SYNTH, "B": core.GAIA_SYNTH})
        g["gaia_unreliable_g"] = True
        st = merged({"Gaia DR4": [g], "APASS DR9": [apass(b=12.80)]})
        self.assertEqual(st["mag_source"]["V"], "APASS DR9")
        self.assertEqual(st["colors"]["bv"][1], "APASS DR9")
        # with only Tycho-2 besides, Gaia still comes first (magnitude and color)
        ty = tycho()
        ty["mags"]["B"] = 13.2
        st = merged({"Gaia DR4": [dict(g)], "Tycho-2": [ty]})
        self.assertEqual(st["mag_source"]["V"], "Gaia DR4")
        self.assertEqual(st["colors"]["bv"][1], "Gaia DR4")

    def test_mag_kind_survives_the_catalog_cache(self):
        import json
        a, _b = core.parse_gaia_csv(self.CSV, "V", release="DR4")
        back = json.loads(json.dumps(a))
        self.assertEqual(core.gaia_mag_kind(back, "B"), core.GAIA_SYNTH_OUT)
        self.assertEqual(core.gaia_slot_kind(back, "B"), core.GAIA_SYNTH)

    def test_dr3_b_fill_records_its_kind(self):
        from unittest import mock
        st = {"auid": "Gaia DR4 77", "catalog": "Gaia DR4", "mags": {"V": 12.0}, "service": "ESA Gaia archive (DR4)",
              "band": "V"}
        body = b"source_id,b_jkc_mag,b_jkc_flag\n77,12.6,0\n"
        with mock.patch.object(core, "_http_post", return_value=body):
            core.add_dr3_b([st], 5.0)
        self.assertEqual(st["mags"]["B"], 12.6)
        self.assertEqual(st["mag_kind"]["B"], core.GAIA_SYNTH_OUT)


if __name__ == "__main__":
    unittest.main()
