"""2.4.0 #143 (15 Dec 2026): Gaia DR4 from the ESA archive answering after the solve's wait.

Live 15 Dec: the archive answered a 28' field's DR4 query in 32-56 s, past GAIA_ESA_TIMEOUT_S (25 s), so every solve
fell back to VizieR's Gaia DR3 with V from G and no GSPC (S033 11 Dec: 0 GSPC stars instead of 966). Now, with a
background finish (on_late), the archive half is asked with GAIA_ESA_LATE_TIMEOUT_S like the deep half; the solve goes
on at its deadline with the deep half's DR3; the archive's stars, when they come whole, are saved for the field and
the solve runs again by itself from the saved copy. One ask per field at a time; the DR4 side questions get the late
time too; a late answer that is not whole is not kept (asked again by itself); fallbacks are never kept."""
import os
import sys
import threading
import time
import types
import unittest

import numpy as np
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import photometry_core as core    # noqa: E402
import clearv_app                 # noqa: E402

App = clearv_app.App

DR4_CSV = ("source_id,ra,dec,pmra,pmdec,ref_epoch,phot_g_mean_mag,bp_rp,phot_variable_flag,phot_variable_score,"
           "v_jkc_mag,b_jkc_mag,r_jkc_mag\n"
           "440531741836581248,42.0501,50.8812,10.0,-5.0,2017.5,14.82201,1.163761,NON_VARIABLE,6.181131E-5,"
           "15.086153,15.92708,14.6\n"
           "440578745958665344,42.0530,50.8830,0,0,2017.5,16.540537,1.199468,NON_VARIABLE,2.502616E-5,,,\n")
DEEP_CSV = ("source_id,ra,dec,pmra,pmdec,ref_epoch,phot_g_mean_mag,bp_rp,phot_variable_flag,phot_variable_score,"
            "v_jkc_mag,b_jkc_mag,r_jkc_mag\n"
            "440500000000000001,42.0600,50.8900,0,0,2016.0,18.2,1.0,NOT_AVAILABLE,,,,\n")
KEY = None


def _dr4():
    return core.parse_gaia_csv(DR4_CSV, "V", release="DR4")


def _deep():
    return core.parse_gaia_csv(DEEP_CSV, "V", release="DR3")


def _key():
    return core.catalog_cache_key("Gaia DR4", 2.8, 50.88, 30.0, "V", {"max_rows": 5000, "glimit": 19.0})


class _Late:
    """Collects on_late calls; .done is set by the first one."""

    def __init__(self):
        self.calls = []
        self.done = threading.Event()

    def __call__(self, stars, error, extra=None):
        self.calls.append((stars, error, extra or {}))
        self.done.set()


def _slow(result, delay, asked=None):
    def esa(*a):
        if asked is not None:
            asked.append(a)
        time.sleep(delay)
        if isinstance(result, Exception):
            raise result
        return result() if callable(result) else result
    return esa


class TestLateArchive(unittest.TestCase):
    def setUp(self):
        core._ESA_IN_FLIGHT.clear()
        self.saved = []
        self.patches = [mock.patch.object(core, "catalog_cache_load", return_value=None),
                        mock.patch.object(core, "catalog_cache_save",
                                          side_effect=lambda k, v: self.saved.append((dict(k), v)) or True)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        core._ESA_IN_FLIGHT.clear()

    def _fetch(self, esa, deep=None, wait_s=0.3, late=None, key=True, status=None):
        status = {} if status is None else status
        with mock.patch.object(core, "_gaia_esa", side_effect=esa), \
                mock.patch.object(core, "fetch_gaia_dr3_vizier", side_effect=deep or (lambda *a, **k: _deep())):
            got = core.fetch_gaia(42.05, 50.88, 0.2, glimit=19.0, max_rows=5000, status=status, wait_s=wait_s,
                                  on_late=late, cache_key=_key() if key else None, release="DR4")
            if late is not None:
                late.done.wait(8.0)
        return got, status

    def test_a_late_archive_answer_is_kept_and_reported(self):
        asked, late = [], _Late()
        got, status = self._fetch(_slow(_dr4, 1.8, asked), late=late)
        # the solve goes on with the deep half's DR3 (said as 'for now')
        self.assertEqual({s["catalog"] for s in got}, {"Gaia DR3"})
        self.assertEqual(status["release"], "DR3")
        self.assertEqual(status["esa"], "still running")
        self.assertEqual(status["esa_late"], "ok")            # (filled in by the finish)
        self.assertIn("has not answered yet", status["fallback"])
        self.assertIn("put to use by themselves when they come", status["fallback"])
        self.assertFalse(core._cacheable("Gaia DR4", got, status))   # the fallback is never kept as DR4
        # asked once, with the late timeout
        self.assertEqual(len(asked), 1)
        self.assertEqual(asked[0][6], core.GAIA_ESA_LATE_TIMEOUT_S)
        # the late answer: archive half saved for the field, on_late with every star, the GSPC count, kept
        self.assertEqual(len(late.calls), 1)
        stars, error, extra = late.calls[0]
        self.assertEqual(error, "")
        self.assertEqual(extra["halves"], ["esa"])
        self.assertTrue(extra["esa_arrived"])
        self.assertIs(extra["cached"], True)
        self.assertEqual(extra["n_gspc"], 1)
        self.assertEqual(extra["esa_n"], 2)
        self.assertEqual(extra["esa_release"], "DR4")
        self.assertIn("Gaia DR4", {s["catalog"] for s in stars})
        self.assertIn("Gaia DR3", {s["catalog"] for s in stars})
        esa_saved = [k for k, _v in self.saved if k.get("half") == "esa"]
        self.assertEqual(len(esa_saved), 1)
        self.assertEqual(core._ESA_IN_FLIGHT, {})

    def test_an_archive_on_time_is_unchanged(self):
        late = _Late()
        got, status = self._fetch(_slow(_dr4, 0.0), late=late, wait_s=2.0)
        self.assertEqual(status["release"], "DR4")
        self.assertEqual(status["esa"], "ok")
        self.assertNotIn("esa_late", status)
        self.assertNotIn("fallback", status)
        self.assertIn("Gaia DR4", {s["catalog"] for s in got})
        self.assertEqual(late.calls, [])

    def test_without_a_background_finish_the_old_timeout(self):
        asked = []
        got, status = self._fetch(_slow(_dr4, 0.0, asked), late=None, wait_s=2.0)
        self.assertEqual(asked[0][6], core.GAIA_ESA_TIMEOUT_S)
        asked = []
        with mock.patch.object(core, "_gaia_esa", side_effect=_slow(_dr4, 0.0, asked)):
            core.fetch_gaia(42.05, 50.88, 0.2, status={}, release="DR4")   # the plain (not deep) ask
        self.assertEqual(asked[0][6], core.GAIA_ESA_TIMEOUT_S)

    def test_one_ask_per_field_at_a_time(self):
        asked, late1, late2 = [], _Late(), _Late()
        status1, status2 = {}, {}
        with mock.patch.object(core, "_gaia_esa", side_effect=_slow(_dr4, 3.0, asked)), \
                mock.patch.object(core, "fetch_gaia_dr3_vizier", side_effect=lambda *a, **k: _deep()):
            core.fetch_gaia(42.05, 50.88, 0.2, glimit=19.0, max_rows=5000, status=status1, wait_s=0.2,
                            on_late=late1, cache_key=_key(), release="DR4")
            core.fetch_gaia(42.05, 50.88, 0.2, glimit=19.0, max_rows=5000, status=status2, wait_s=0.2,
                            on_late=late2, cache_key=_key(), release="DR4")
            late1.done.wait(8.0)
        self.assertEqual(len(asked), 1)                      # the second solve did not ask again
        self.assertEqual(status2["esa_late"], "earlier")
        self.assertIn("still answering an earlier ask", status2["fallback"])
        self.assertEqual(status2["esa"], "still running")
        self.assertEqual(late2.calls, [])                    # the first ask's finish reports it
        self.assertEqual(len(late1.calls), 1)
        # once that ask is over, the next solve asks again
        self.assertEqual(core._ESA_IN_FLIGHT, {})

    def test_a_stale_in_flight_mark_does_not_block(self):
        flight = core._esa_flight_key(dict({k: v for k, v in _key().items() if k not in ("max_rows", "glimit")},
                                           half="esa"))
        core._ESA_IN_FLIGHT[flight] = time.monotonic() - 10_000
        asked = []
        self._fetch(_slow(_dr4, 0.0, asked), late=_Late(), wait_s=2.0)
        self.assertEqual(len(asked), 1)

    def test_a_late_archive_that_fails_is_said(self):
        late = _Late()
        got, status = self._fetch(_slow(TimeoutError("the Gaia ESA archive did not answer in 150 s"), 1.8), late=late)
        stars, error, extra = late.calls[0]
        self.assertIsNone(stars)
        self.assertIn("did not answer in 150 s", error)
        self.assertFalse(extra["esa_arrived"])
        self.assertIn("150 s", extra["esa_error"])
        self.assertIn("did not answer in 150 s", status["esa_late"])
        self.assertEqual([k for k, _v in self.saved if k.get("half") == "esa"], [])
        self.assertEqual(core._ESA_IN_FLIGHT, {})

    def test_a_late_answer_missing_a_side_answer_is_not_kept(self):
        def short():
            rows = core.CatalogRows(_dr4())
            rows.b_missing = "The read operation timed out"
            return rows
        late = _Late()
        self._fetch(_slow(short, 1.8), late=late)
        stars, error, extra = late.calls[0]
        self.assertIsNotNone(stars)
        self.assertTrue(extra["esa_arrived"])
        self.assertIs(extra["cached"], False)
        self.assertIn("timed out", extra["esa_not_kept"])
        self.assertEqual([k for k, _v in self.saved if k.get("half") == "esa"], [])

    def test_a_refused_dr4_answered_late_by_dr3_is_not_kept_as_dr4(self):
        def esa(*a):
            time.sleep(1.8)
            if a[7] == "DR4":
                raise core.GaiaQueryRefused("refused")
            return core.parse_gaia_csv(DR4_CSV.replace(",2017.5,", ",2016.0,"), "V", release="DR3")
        late = _Late()
        self._fetch(esa, late=late)
        late.done.wait(8.0)
        _stars, _error, extra = late.calls[0]
        self.assertEqual(extra["esa_release"], "DR3")
        self.assertIs(extra["cached"], False)
        self.assertIn("refused DR4", extra["esa_not_kept"])
        self.assertEqual([k["catalog"] for k, _v in self.saved if k.get("half") == "esa"], ["Gaia DR3"])

    def test_both_halves_late(self):
        def deep(*a, **k):
            time.sleep(2.0)
            return _deep()
        late = _Late()
        with self.assertRaises(ConnectionError) as ctx:   # nothing on time: the solve has no Gaia for now
            self._fetch(_slow(_dr4, 1.6), deep=deep, late=late)
        self.assertIn("still running in the background", str(ctx.exception))
        late.done.wait(8.0)
        stars, error, extra = late.calls[0]
        self.assertEqual(extra["halves"], ["esa", "deep"])
        self.assertIs(extra["cached"], True)
        self.assertIs(extra["deep_cached"], True)
        self.assertEqual({s["catalog"] for s in stars}, {"Gaia DR4", "Gaia DR3"})

    def test_deep_half_alone_late_is_as_before(self):
        def deep(*a, **k):
            time.sleep(1.8)
            raise TimeoutError("VizieR did not answer")
        late = _Late()
        got, status = self._fetch(_slow(_dr4, 0.0), deep=deep, late=late, wait_s=0.3)
        self.assertEqual(status["release"], "DR4")
        stars, error, extra = late.calls[0]
        self.assertIsNone(stars)                    # a deep half that failed is never 'arrived'
        self.assertEqual(extra["halves"], ["deep"])
        self.assertNotIn("esa_arrived", extra)

    def test_field_catalogs_pass_the_archive_outcome_on(self):
        told = []
        with mock.patch.object(core, "_gaia_esa", side_effect=_slow(_dr4, 2.5)), \
                mock.patch.object(core, "fetch_gaia_dr3_vizier", side_effect=lambda *a, **k: _deep()), \
                mock.patch.object(core, "fetch_tycho2", return_value=[]), \
                mock.patch.object(core, "fetch_apass9", return_value=[]), \
                mock.patch.object(core, "catalog_cache_active", return_value=True):
            done = threading.Event()

            def progress(cat, state, detail):
                told.append((cat, state, detail))
                if state == "late":
                    done.set()
            found, failed = core.fetch_field_catalogs(2.8, 50.88, 28.0, "V", catalogs=["Gaia DR4"], timeout=1.0,
                                                      depth={"glimit": 19.0, "max_rows": 5000}, progress=progress,
                                                      info={})
            done.wait(8.0)
        self.assertIn(("Gaia DR4", "fallback", 1), [(c, s, d) for c, s, d in told if s == "fallback"])
        late = [d for c, s, d in told if s == "late"][0]
        self.assertTrue(late["arrived"])
        self.assertEqual(late["halves"], ["esa"])
        self.assertTrue(late["esa_arrived"])
        self.assertEqual(late["n_gspc"], 1)
        self.assertIs(late["cached"], True)


class TestLateSideQuestions(unittest.TestCase):
    def test_is_late(self):
        self.assertFalse(core._esa_is_late(core.GAIA_ESA_TIMEOUT_S))
        self.assertTrue(core._esa_is_late(core.GAIA_ESA_LATE_TIMEOUT_S))
        self.assertFalse(core._esa_is_late(None))

    def _main(self, timeout):
        seen = {}

        class Job:
            def result(self, t, after=core.GAIA_VAR_AFTER_S):
                seen["after"] = after
                return ({}, "")

        def b(stars, t):
            seen["b"] = t
            return stars
        with mock.patch.object(core, "_http_get", return_value=DR4_CSV.encode()), \
                mock.patch.object(core, "_start_gaia_var_details", return_value=Job()), \
                mock.patch.object(core, "add_dr3_b", side_effect=b), \
                mock.patch.object(core, "add_gaia_var_details", side_effect=lambda s, r: s), \
                mock.patch.object(core, "gaia_archive_held", return_value=0.0):
            core._gaia_esa_main(42.05, 50.88, 0.2, "V", 17.0, 3000, timeout, "DR4")
        return seen

    def test_side_questions_get_the_late_time_on_a_late_ask(self):
        seen = self._main(core.GAIA_ESA_LATE_TIMEOUT_S)
        self.assertEqual(seen["b"], core.GAIA_ESA_LATE_SIDE_S)
        self.assertEqual(seen["after"], core.GAIA_ESA_LATE_SIDE_S)

    def test_side_questions_keep_their_times_on_time(self):
        seen = self._main(core.GAIA_ESA_TIMEOUT_S)
        self.assertLessEqual(seen["b"], core.GAIA_DR3_B_TIMEOUT_S)
        self.assertEqual(seen["after"], core.GAIA_VAR_AFTER_S)

    def test_extra_question_gets_the_late_time(self):
        src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "photometry_core.py"),
                   encoding="utf-8").read()
        body = src[src.index("def _start_gaia_var_details"):src.index("def _ask_gaia_var_extra")]
        self.assertIn("GAIA_ESA_LATE_SIDE_S if _esa_is_late(timeout)", body)


class _Var:
    def __init__(self, v):
        self.v = v

    def get(self):
        return self.v

    def set(self, v):
        self.v = v


def _app():
    logged, timers, solved = [], [], []
    ns = types.SimpleNamespace(
        logged=logged, log=lambda t, **k: logged.append(t), status=_Var(""), busy=False, _solving=False,
        preview=np.zeros((4, 4)), preview_is_debayered=True, preview_path="/x/Light_0001.fits", _preview_token=3)
    for name in ("_late_key", "_catalog_retry_later", "_late_apply", "_late_resolve", "_catalog_late",
                 "_catalog_late_esa"):
        setattr(ns, name, types.MethodType(getattr(App, name), ns))
    ns._cat_retry_words = App._cat_retry_words
    for k in ("CATALOG_RETRY_S", "LATE_POLL_MS", "LATE_POLL_MAX"):
        setattr(ns, k, getattr(App, k))
    ns.after = lambda ms, fn: timers.append((ms, fn)) or len(timers)
    ns.label_aavso = lambda auto=False: solved.append(auto)
    return ns, logged, timers, solved


class TestAppWords(unittest.TestCase):
    def test_kept_late_archive_is_put_to_use(self):
        app, logged, timers, solved = _app()
        app._catalog_late("Gaia DR4", {"arrived": True, "seconds": 52, "cached": True, "halves": ["esa"],
                                       "esa_arrived": True, "esa_n": 1232, "n_gspc": 966, "esa_release": "DR4"}, True)
        self.assertIn("Gaia DR4 (the ESA archive) answered after the solve, 52 s after it was asked: 1,232 stars, "
                      "966 of them with Gaia's own V. Kept for this field; they are put to use now, by themselves.",
                      logged[0])
        timers[0][1]()
        self.assertEqual(solved, [True])
        self.assertNotIn("deep part (VizieR", logged[0])

    def test_not_kept_is_asked_again_by_itself(self):
        app, logged, timers, solved = _app()
        app._catalog_late("Gaia DR4", {"arrived": True, "seconds": 60, "cached": False, "halves": ["esa"],
                                       "esa_arrived": True, "esa_n": 1232, "n_gspc": 966,
                                       "esa_not_kept": "The read operation timed out"}, True)
        self.assertIn("It could not be kept for this field (The read operation timed out)", logged[0])
        self.assertIn("asked again by itself", logged[0])
        self.assertEqual(timers[0][0], App.CATALOG_RETRY_S[0] * 1000)

    def test_no_answer_waits_for_the_next_solve(self):
        app, logged, timers, solved = _app()
        app._catalog_late("Gaia DR4", {"arrived": False, "seconds": 150, "halves": ["esa"], "esa_arrived": False,
                                       "esa_error": "the Gaia ESA archive did not answer in 150 s"}, True)
        self.assertIn("still did not answer (the Gaia ESA archive did not answer in 150 s", logged[0])
        self.assertIn("V from G. It is asked again at the next solve.", logged[0])
        self.assertEqual(timers, [])

    def test_no_archive_but_a_kept_deep_part_is_used(self):
        app, logged, timers, solved = _app()
        app._catalog_late("Gaia DR4", {"arrived": True, "seconds": 70, "cached": False, "deep_cached": True,
                                       "halves": ["esa", "deep"], "esa_arrived": False, "esa_error": "x"}, True)
        self.assertIn("The deep part (VizieR's Gaia DR3) did arrive late; it is put to use now, by itself.", logged[0])
        self.assertEqual(len(timers), 1)

    def test_other_lights(self):
        app, logged, timers, solved = _app()
        app._catalog_late("Gaia DR4", {"arrived": True, "seconds": 52, "cached": True, "halves": ["esa"],
                                       "esa_arrived": True, "esa_n": 5, "n_gspc": 3}, False)
        self.assertIn("they are used when that field is solved again.", logged[0])
        self.assertEqual(timers, [])

    def test_times_line_says_for_now(self):
        info = {"times": {"Gaia DR4": 43.5}, "gaia": {"release": "DR3", "esa_late": "asking",
                                                      "fallback": "Gaia DR4 has not answered yet after 43 s"}}
        text = App._catalog_times_text(info, {"Gaia DR4": [{}] * 10}, {}, ["Gaia DR4"])
        self.assertIn("Gaia DR3 used for now in place of Gaia DR4", text)
        info["gaia"].pop("esa_late")
        self.assertIn("Gaia DR3 used tonight in place of Gaia DR4",
                      App._catalog_times_text(info, {"Gaia DR4": [{}] * 10}, {}, ["Gaia DR4"]))


if __name__ == "__main__":
    unittest.main()
