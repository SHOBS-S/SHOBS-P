"""2.4.0 #143 (15 Dec 2026): Gaia DR4 from the ESA archive answering after the solve's wait.

Live 15 Dec: the archive answered a 28' field's DR4 query in 32-106 s, past GAIA_ESA_TIMEOUT_S (25 s), so every solve
fell back to VizieR's Gaia DR3 with V from G and no GSPC (S033 11 Dec: 0 GSPC stars instead of 966). Now, with a
background finish (on_late), the archive half is asked with GAIA_ESA_LATE_TIMEOUT_S like the deep half; the solve goes
on at its deadline with the deep half's DR3; the archive's stars, when they come whole, are saved for the field and
the solve runs again by itself from the saved copy. One ask per field at a time (a second solve takes that ask's
answer); the DR4 side questions get the late time only when the main answer itself came late; a late answer that is
not whole is not kept (asked again by itself); fallbacks are never kept.

The fake archive is gated by an Event (released by the test after the solve has gone on), so no test depends on
sleep margins against the solve's 1 s minimum wait."""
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
WAIT = 10.0   # the longest a test waits for a late report (it normally comes in well under a second)


def _dr4():
    return core.parse_gaia_csv(DR4_CSV, "V", release="DR4")


def _deep():
    return core.parse_gaia_csv(DEEP_CSV, "V", release="DR3")


def _key():
    return core.catalog_cache_key("Gaia DR4", 2.8, 50.88, 30.0, "V", {"max_rows": 5000, "glimit": 19.0})


def _flight():
    return core._esa_flight_key(dict({k: v for k, v in _key().items() if k not in ("max_rows", "glimit")},
                                     half="esa"))


class _Late:
    """Collects on_late calls; .done is set by the first one."""

    def __init__(self):
        self.calls = []
        self.done = threading.Event()

    def __call__(self, stars, error, extra=None):
        self.calls.append((stars, error, extra or {}))
        self.done.set()


class _Gate:
    """A fake archive (or VizieR): answers make() (or raises it) only once the test opens the gate."""

    def __init__(self, make, open_=False):
        self.make = make
        self.gate = threading.Event()
        if open_:
            self.gate.set()
        self.asked = []

    def __call__(self, *a, **k):
        self.asked.append(a)
        self.gate.wait(WAIT)
        if isinstance(self.make, Exception):
            raise self.make
        return self.make(*a)


def _A(fn):
    """A maker that ignores the call's arguments."""
    return lambda *a: fn()


class _Base(unittest.TestCase):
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

    def _fetch(self, esa, deep=None, wait_s=0.1, late=None, key=True, status=None, release="DR4", after=None):
        """fetch_gaia's deep path as the solve calls it; `after` runs once the solve has gone on (opens gates)."""
        status = {} if status is None else status
        deep = deep or _Gate(_A(_deep), open_=True)
        with mock.patch.object(core, "_gaia_esa", side_effect=esa), \
                mock.patch.object(core, "fetch_gaia_dr3_vizier", side_effect=deep):
            try:
                got = core.fetch_gaia(42.05, 50.88, 0.2, glimit=19.0, max_rows=5000, status=status, wait_s=wait_s,
                                      on_late=late, cache_key=_key() if key else None, release=release)
            finally:
                if after is not None:
                    after()
            if late is not None and after is not None:
                late.done.wait(WAIT)
        return got, status

    def _esa_saved(self):
        return [k for k, _v in self.saved if k.get("half") == "esa"]


class TestLateArchive(_Base):
    def test_a_late_archive_answer_is_kept_and_reported(self):
        esa, late = _Gate(_A(_dr4)), _Late()
        got, status = self._fetch(esa, late=late, after=esa.gate.set)
        # the solve went on with the deep half's DR3 (said as 'for now')
        self.assertEqual({s["catalog"] for s in got}, {"Gaia DR3"})
        self.assertEqual(status["release"], "DR3")
        self.assertEqual(status["esa"], "still running")
        self.assertIn("has not answered yet", status["esa_wait"])
        self.assertEqual(status["fallback"], status["esa_wait"])
        self.assertIn("put to use by themselves when they come", status["fallback"])
        self.assertFalse(core._cacheable("Gaia DR4", got, status))   # the fallback is never kept as DR4
        # asked once, with the late timeout
        self.assertEqual(len(esa.asked), 1)
        self.assertEqual(esa.asked[0][6], core.GAIA_ESA_LATE_TIMEOUT_S)
        # the late answer: archive half saved for the field, on_late with every star, the GSPC count, kept
        self.assertEqual(len(late.calls), 1)
        stars, error, extra = late.calls[0]
        self.assertEqual(error, "")
        self.assertEqual(extra["halves"], ["esa"])
        self.assertTrue(extra["esa_arrived"])
        self.assertIs(extra["cached"], True)
        self.assertIs(extra["esa_cached"], True)
        self.assertFalse(extra["no_cache"])
        self.assertEqual((extra["n_gspc"], extra["esa_n"], extra["esa_release"]), (1, 2, "DR4"))
        self.assertEqual({s["catalog"] for s in stars}, {"Gaia DR4", "Gaia DR3"})
        self.assertEqual(len(self._esa_saved()), 1)
        self.assertEqual(status["esa_late"], "ok")
        self.assertEqual(core._ESA_IN_FLIGHT, {})

    def test_an_archive_on_time_is_unchanged(self):
        late = _Late()
        got, status = self._fetch(_Gate(_A(_dr4), open_=True), late=late, wait_s=2.0)
        self.assertEqual((status["release"], status["esa"]), ("DR4", "ok"))
        for k in ("esa_wait", "esa_late", "fallback"):
            self.assertNotIn(k, status)
        self.assertIn("Gaia DR4", {s["catalog"] for s in got})
        self.assertEqual(late.calls, [])
        self.assertEqual(core._ESA_IN_FLIGHT, {})

    def test_without_a_background_finish_the_old_timeout(self):
        esa = _Gate(_A(_dr4), open_=True)
        self._fetch(esa, late=None, wait_s=2.0)
        self.assertEqual(esa.asked[0][6], core.GAIA_ESA_TIMEOUT_S)
        esa = _Gate(_A(_dr4), open_=True)
        with mock.patch.object(core, "_gaia_esa", side_effect=esa):
            core.fetch_gaia(42.05, 50.88, 0.2, status={}, release="DR4")   # the plain (not deep) ask
        self.assertEqual(esa.asked[0][6], core.GAIA_ESA_TIMEOUT_S)

    def test_a_second_solve_takes_the_first_asks_answer(self):
        # Fable R1 M1: the second solve (another frame of the field) gets the stars too; the archive is asked once
        esa, late1, late2 = _Gate(_A(_dr4)), _Late(), _Late()
        status2 = {}
        with mock.patch.object(core, "_gaia_esa", side_effect=esa), \
                mock.patch.object(core, "fetch_gaia_dr3_vizier", side_effect=_Gate(_A(_deep), open_=True)):
            core.fetch_gaia(42.05, 50.88, 0.2, glimit=19.0, max_rows=5000, status={}, wait_s=0.1,
                            on_late=late1, cache_key=_key(), release="DR4")
            core.fetch_gaia(42.05, 50.88, 0.2, glimit=19.0, max_rows=5000, status=status2, wait_s=0.1,
                            on_late=late2, cache_key=_key(), release="DR4")
            esa.gate.set()
            late1.done.wait(WAIT)
            late2.done.wait(WAIT)
        self.assertEqual(len(esa.asked), 1)
        self.assertIn("still answering an earlier ask for this field", status2["esa_wait"])
        self.assertEqual(status2["esa"], "still running")
        for late in (late1, late2):
            self.assertEqual(len(late.calls), 1)
            _stars, _error, extra = late.calls[0]
            self.assertTrue(extra["esa_arrived"])
            self.assertIs(extra["esa_cached"], True)
        self.assertEqual(core._ESA_IN_FLIGHT, {})

    def test_the_asking_solve_alone_writes_the_field(self):
        # Fable R2 N1: one ask, one cache write, however many solves wait on it
        esa, late1, late2 = _Gate(_A(_dr4)), _Late(), _Late()
        with mock.patch.object(core, "_gaia_esa", side_effect=esa), \
                mock.patch.object(core, "fetch_gaia_dr3_vizier", side_effect=_Gate(_A(_deep), open_=True)):
            for late in (late1, late2):
                core.fetch_gaia(42.05, 50.88, 0.2, glimit=19.0, max_rows=5000, status={}, wait_s=0.1,
                                on_late=late, cache_key=_key(), release="DR4")
            esa.gate.set()
            late1.done.wait(WAIT)
            late2.done.wait(WAIT)
        self.assertEqual(len(self._esa_saved()), 1)
        self.assertFalse(late1.calls[0][2]["esa_earlier"])
        self.assertTrue(late2.calls[0][2]["esa_earlier"])
        # each solve has its own star dicts
        self.assertIsNot(late1.calls[0][0][0], late2.calls[0][0][0])

    def test_a_second_solve_does_not_hold_its_whole_wait(self):
        # Fable R2 N3: only what is left of the on-time wait from the earlier ask's start
        esa = _Gate(_A(_dr4))
        with mock.patch.object(core, "_gaia_esa", side_effect=esa), \
                mock.patch.object(core, "fetch_gaia_dr3_vizier", side_effect=_Gate(_A(_deep), open_=True)), \
                mock.patch.object(core, "GAIA_ESA_TIMEOUT_S", 0.5):
            core.fetch_gaia(42.05, 50.88, 0.2, glimit=19.0, max_rows=5000, status={}, wait_s=0.1,
                            on_late=_Late(), cache_key=_key(), release="DR4")
            t = time.monotonic()
            status2 = {}
            core.fetch_gaia(42.05, 50.88, 0.2, glimit=19.0, max_rows=5000, status=status2, wait_s=5.0,
                            on_late=_Late(), cache_key=_key(), release="DR4")
            took = time.monotonic() - t
            esa.gate.set()
        self.assertLess(took, 2.5)
        self.assertEqual(status2["esa"], "still running")

    def test_a_second_solve_gets_it_on_time_when_it_comes_in_its_wait(self):
        esa, late1 = _Gate(_A(_dr4)), _Late()
        status2 = {}
        with mock.patch.object(core, "_gaia_esa", side_effect=esa), \
                mock.patch.object(core, "fetch_gaia_dr3_vizier", side_effect=_Gate(_A(_deep), open_=True)):
            core.fetch_gaia(42.05, 50.88, 0.2, glimit=19.0, max_rows=5000, status={}, wait_s=0.1,
                            on_late=late1, cache_key=_key(), release="DR4")
            threading.Timer(0.3, esa.gate.set).start()
            got2 = core.fetch_gaia(42.05, 50.88, 0.2, glimit=19.0, max_rows=5000, status=status2, wait_s=3.0,
                                   on_late=_Late(), cache_key=_key(), release="DR4")
            late1.done.wait(WAIT)
        self.assertEqual((status2["release"], status2["esa"]), ("DR4", "ok"))
        self.assertIn("Gaia DR4", {s["catalog"] for s in got2})
        self.assertEqual(len(esa.asked), 1)

    def test_a_stale_in_flight_mark_does_not_block(self):
        core._ESA_IN_FLIGHT[_flight()] = {"t0": time.monotonic() - 10_000, "done": threading.Event(),
                                          "result": None, "release": None, "esa_status": {}}
        esa = _Gate(_A(_dr4), open_=True)
        self._fetch(esa, late=_Late(), wait_s=2.0)
        self.assertEqual(len(esa.asked), 1)
        self.assertEqual(core._ESA_IN_FLIGHT, {})

    def test_an_ask_never_clears_another_asks_mark(self):
        # Fable R1 m1: the mark is popped only by its own ask
        esa, late = _Gate(_A(_dr4)), _Late()
        newer = {"t0": time.monotonic(), "done": threading.Event(), "result": None, "release": None,
                 "esa_status": {}}

        def swap_then_open():
            core._ESA_IN_FLIGHT[_flight()] = newer   # as if this ask's mark had gone stale and another replaced it
            esa.gate.set()
        self._fetch(esa, late=late, after=swap_then_open)
        self.assertIs(core._ESA_IN_FLIGHT.get(_flight()), newer)

    def test_a_late_archive_that_fails_is_said(self):
        esa, late = _Gate(TimeoutError("the Gaia ESA archive did not answer in 150 s")), _Late()
        _got, status = self._fetch(esa, late=late, after=esa.gate.set)
        stars, error, extra = late.calls[0]
        self.assertIsNone(stars)
        self.assertIn("did not answer in 150 s", error)
        self.assertFalse(extra["esa_arrived"])
        self.assertIn("150 s", extra["esa_error"])
        self.assertIsNone(extra["cached"])                   # Fable R1 m4: no save was tried
        self.assertIn("did not answer in 150 s", status["esa_late"])
        self.assertEqual(self._esa_saved(), [])
        self.assertEqual(core._ESA_IN_FLIGHT, {})

    def test_a_late_answer_missing_a_side_answer_is_not_kept(self):
        def short(*a):
            rows = core.CatalogRows(_dr4())
            rows.b_missing = "The read operation timed out"
            return rows
        esa, late = _Gate(short), _Late()
        self._fetch(esa, late=late, after=esa.gate.set)
        stars, _error, extra = late.calls[0]
        self.assertIsNotNone(stars)
        self.assertTrue(extra["esa_arrived"])
        self.assertIsNone(extra["cached"])
        self.assertIsNone(extra["esa_cached"])
        self.assertIn("timed out", extra["esa_not_kept"])
        self.assertEqual(self._esa_saved(), [])

    def test_a_failed_late_write_is_worded_as_such(self):
        # Fable R3 n2: a write that failed is not "(not saved)"; the app words it from esa_cached False
        self.patches[1].stop()
        try:
            with mock.patch.object(core, "catalog_cache_save", return_value=False):
                esa, late = _Gate(_A(_dr4)), _Late()
                self._fetch(esa, late=late, after=esa.gate.set)
        finally:
            self.patches[1].start()
        _stars, _error, extra = late.calls[0]
        self.assertIs(extra["esa_cached"], False)
        self.assertEqual(extra["esa_not_kept"], "")
        app, logged, timers, _solved = _app()
        app._catalog_late("Gaia DR4", dict(extra, arrived=True, seconds=50), True)
        self.assertIn("It could not be saved for this field (see the next lines)", logged[0])
        self.assertEqual(len(timers), 1)

    def test_a_late_mirror_answer_is_named_once(self):
        def mirror(*a):
            rows = core.CatalogRows(_dr4())
            rows.mirror = core.GAIA_MIRROR_NAME
            rows.var_missing = "the mirror has no G spreads"
            return rows
        esa, late = _Gate(mirror), _Late()
        self._fetch(esa, late=late, after=esa.gate.set)
        _stars, _error, extra = late.calls[0]
        self.assertEqual(extra["esa_not_kept"], f"from the {core.GAIA_MIRROR_NAME}, with no synthetic photometry")

    def test_a_refused_dr4_answered_late_by_dr3_is_not_kept_as_dr4(self):
        gate = threading.Event()

        def esa(*a):
            gate.wait(WAIT)
            if a[7] == "DR4":
                raise core.GaiaQueryRefused("refused")
            return core.parse_gaia_csv(DR4_CSV.replace(",2017.5,", ",2016.0,"), "V", release="DR3")
        late = _Late()
        self._fetch(esa, late=late, after=gate.set)
        _stars, _error, extra = late.calls[0]
        self.assertEqual(extra["esa_release"], "DR3")
        self.assertIsNone(extra["esa_cached"])
        self.assertIn("refused DR4", extra["esa_not_kept"])
        self.assertEqual([k["catalog"] for k in self._esa_saved()], ["Gaia DR3"])

    def test_both_halves_late(self):
        esa, deep, late = _Gate(_A(_dr4)), _Gate(_A(_deep)), _Late()

        def open_both():
            esa.gate.set()
            deep.gate.set()
        with self.assertRaises(ConnectionError) as ctx:   # nothing on time: the solve has no Gaia for now
            self._fetch(esa, deep=deep, late=late, after=open_both)
        self.assertIn("Gaia archive (DR4): still being asked in the background", str(ctx.exception))
        self.assertIn("VizieR Gaia DR3: still being asked in the background", str(ctx.exception))
        late.done.wait(WAIT)
        stars, _error, extra = late.calls[0]
        self.assertEqual(extra["halves"], ["esa", "deep"])
        self.assertIs(extra["cached"], True)
        self.assertIs(extra["deep_cached"], True)
        self.assertIs(extra["esa_cached"], True)
        self.assertEqual({s["catalog"] for s in stars}, {"Gaia DR4", "Gaia DR3"})

    def test_both_late_archive_kept_deep_failed(self):
        # Fable R1 M5: the archive half kept is said as kept, whatever the deep half did
        esa, deep, late = _Gate(_A(_dr4)), _Gate(TimeoutError("VizieR did not answer")), _Late()

        def open_both():
            esa.gate.set()
            deep.gate.set()
        with self.assertRaises(ConnectionError):
            self._fetch(esa, deep=deep, late=late, after=open_both)
        late.done.wait(WAIT)
        _stars, error, extra = late.calls[0]
        self.assertIs(extra["esa_cached"], True)
        self.assertIs(extra["cached"], False)
        self.assertIn("VizieR did not answer", error)

    def test_deep_half_alone_late_is_as_before(self):
        deep, late = _Gate(TimeoutError("VizieR did not answer")), _Late()
        _got, status = self._fetch(_Gate(_A(_dr4), open_=True), deep=deep, late=late, wait_s=1.0,
                                   after=deep.gate.set)
        self.assertEqual(status["release"], "DR4")
        stars, _error, extra = late.calls[0]
        self.assertIsNone(stars)                    # a deep half that failed is never 'arrived'
        self.assertEqual(extra["halves"], ["deep"])
        self.assertIsNone(extra["cached"])          # Fable R1 m4: None when no save was tried, as before
        self.assertNotIn("esa_arrived", extra)

    def test_a_dr3_series_is_not_in_place_of_itself(self):
        # Fable R1 M4: a DR3 ask whose archive part is late keeps release DR3 and has no fallback
        esa = _Gate(lambda *a: core.parse_gaia_csv(DR4_CSV.replace(",2017.5,", ",2016.0,"), "V", release="DR3"))
        late = _Late()
        got, status = self._fetch(esa, late=late, release="DR3", after=esa.gate.set)
        self.assertEqual(status["release"], "DR3")
        self.assertNotIn("fallback", status)
        self.assertIn("Gaia DR3 has not answered yet", status["esa_wait"])
        text = App._catalog_times_text({"times": {"Gaia DR3": 1.2}, "gaia": status}, {"Gaia DR3": got}, {},
                                       ["Gaia DR3"])
        self.assertNotIn("in place of", text)
        self.assertIn("Gaia DR3 1.2 s (1 stars) (the ESA archive part: Gaia DR3 has not answered yet", text)

    def test_cache_off_says_so(self):
        esa, late = _Gate(_A(_dr4)), _Late()
        self._fetch(esa, late=late, key=False, after=esa.gate.set)
        _stars, _error, extra = late.calls[0]
        self.assertTrue(extra["no_cache"])
        self.assertEqual(extra["esa_not_kept"], "")
        self.assertEqual(core._ESA_IN_FLIGHT, {})

    def test_field_catalogs_pass_the_archive_outcome_on(self):
        esa = _Gate(_A(_dr4))
        told = []
        done = threading.Event()

        def progress(cat, state, detail):
            told.append((cat, state, detail))
            if state == "late":
                done.set()
        with mock.patch.object(core, "_gaia_esa", side_effect=esa), \
                mock.patch.object(core, "fetch_gaia_dr3_vizier", side_effect=lambda *a, **k: _deep()), \
                mock.patch.object(core, "catalog_cache_active", return_value=True):
            found, _failed = core.fetch_field_catalogs(2.8, 50.88, 28.0, "V", catalogs=["Gaia DR4"], timeout=3.0,
                                                       depth={"glimit": 19.0, "max_rows": 5000}, progress=progress,
                                                       info={})
            esa.gate.set()
            done.wait(WAIT)
        self.assertEqual(len(found["Gaia DR4"]), 1)      # the deep half's DR3 star, for now
        self.assertIn(("Gaia DR4", "fallback", 1), [(c, s, d) for c, s, d in told if s == "fallback"])
        late = [d for c, s, d in told if s == "late"][0]
        self.assertTrue(late["arrived"])
        self.assertEqual(late["halves"], ["esa"])
        self.assertTrue(late["esa_arrived"])
        self.assertIs(late["esa_cached"], True)
        self.assertEqual(late["n_gspc"], 1)


class TestSideQuestions(unittest.TestCase):
    def test_is_late(self):
        self.assertFalse(core._esa_is_late(core.GAIA_ESA_TIMEOUT_S))
        self.assertTrue(core._esa_is_late(core.GAIA_ESA_LATE_TIMEOUT_S))
        self.assertFalse(core._esa_is_late(None))

    def _main(self, timeout, main_s=0.0, var_s=0.0, on_time_s=None):
        """_gaia_esa_main with a fake archive answering in main_s and a real _GaiaVarJob answering in var_s."""
        seen = {}

        def http(url, timeout=None):
            time.sleep(main_s)
            return DR4_CSV.encode()

        def var_fetch(partial):
            time.sleep(var_s)
            return {"details": True}

        def b(stars, t):
            seen["b"] = t
            return stars

        def var(stars, r):
            seen["var"] = r
            return stars
        patches = [mock.patch.object(core, "_http_get", side_effect=http),
                   mock.patch.object(core, "_start_gaia_var_details",
                                     side_effect=lambda *a: core._GaiaVarJob(var_fetch)),
                   mock.patch.object(core, "add_dr3_b", side_effect=b),
                   mock.patch.object(core, "add_gaia_var_details", side_effect=var),
                   mock.patch.object(core, "gaia_archive_held", return_value=0.0)]
        if on_time_s is not None:
            patches.append(mock.patch.object(core, "GAIA_ESA_TIMEOUT_S", on_time_s))
        for p in patches:
            p.start()
        try:
            core._gaia_esa_main(42.05, 50.88, 0.2, "V", 17.0, 3000, timeout, "DR4")
        finally:
            for p in patches:
                p.stop()
        return seen

    def test_a_late_main_answer_gives_the_side_questions_the_late_time(self):
        # the main answer came after the on-time wait (scaled down here): B gets the late cap, and the details
        # (a real _GaiaVarJob, slower than the main answer) are waited for, so the answer is whole (Fable R1 m2)
        seen = self._main(core.GAIA_ESA_LATE_TIMEOUT_S, main_s=0.3, var_s=0.8, on_time_s=0.1)
        self.assertEqual(seen["b"], core.GAIA_ESA_LATE_SIDE_S)
        self.assertEqual(seen["var"], ({"details": True}, ""))

    def test_an_on_time_main_answer_keeps_the_on_time_caps(self):
        # Fable R1 M2: a late ask whose main answer is fast keeps the on-time side caps
        seen = self._main(core.GAIA_ESA_LATE_TIMEOUT_S, main_s=0.0)
        self.assertLessEqual(seen["b"], core.GAIA_DR3_B_TIMEOUT_S)
        seen = self._main(core.GAIA_ESA_TIMEOUT_S, main_s=0.0)
        self.assertLessEqual(seen["b"], core.GAIA_DR3_B_TIMEOUT_S)

    def test_an_on_time_answer_does_not_wait_for_slow_details(self):
        t = time.monotonic()
        with mock.patch.object(core, "GAIA_VAR_AFTER_S", 0.2):
            seen = self._main(core.GAIA_ESA_LATE_TIMEOUT_S, main_s=0.0, var_s=3.0, on_time_s=0.5)
        self.assertLess(time.monotonic() - t, 2.5)
        self.assertIsNone(seen["var"][0])

    def test_extra_question_gets_the_late_time(self):
        asked = {}

        def extra(details, ids, timeout, url=None):
            asked["t"] = timeout
        with mock.patch.object(core, "_http_get", return_value=b"source_id\n1\n"), \
                mock.patch.object(core, "parse_gaia_var_details", side_effect=lambda t: types.SimpleNamespace()), \
                mock.patch.object(core, "gaia_var_extra_ids", return_value=[1]), \
                mock.patch.object(core, "_ask_gaia_var_extra", side_effect=extra), \
                mock.patch.object(core, "gaia_transit_table", return_value={}):
            core._start_gaia_var_details(42.0, 50.0, 0.2, 17.0, core.GAIA_ESA_LATE_TIMEOUT_S).result(5.0)
            self.assertEqual(asked["t"], core.GAIA_ESA_LATE_SIDE_S)
            core._start_gaia_var_details(42.0, 50.0, 0.2, 17.0, core.GAIA_ESA_TIMEOUT_S).result(5.0)
            self.assertEqual(asked["t"], core.GAIA_EXTRA_TIMEOUT_S)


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
                 "_catalog_late_esa", "_log_gaia_halves", "_resolve_after_hold"):
        setattr(ns, name, types.MethodType(getattr(App, name), ns))
    ns._cat_retry_words = App._cat_retry_words
    ns._catalog_came = lambda *a: None
    for k in ("CATALOG_RETRY_S", "LATE_POLL_MS", "LATE_POLL_MAX"):
        setattr(ns, k, getattr(App, k))
    ns.after = lambda ms, fn: timers.append((ms, fn)) or len(timers)
    ns.label_aavso = lambda auto=False: solved.append(auto)
    return ns, logged, timers, solved


class TestAppWords(unittest.TestCase):
    def test_kept_late_archive_is_put_to_use(self):
        app, logged, timers, solved = _app()
        app._catalog_late("Gaia DR4", {"arrived": True, "seconds": 52, "cached": True, "esa_cached": True,
                                       "halves": ["esa"], "esa_arrived": True, "esa_n": 1232, "n_gspc": 966,
                                       "esa_release": "DR4"}, True)
        self.assertIn("Gaia DR4 (the ESA archive) answered after the solve, 52 s after it was asked: 1,232 stars, "
                      "966 of them with Gaia's own V. Kept for this field; they are put to use now, by themselves.",
                      logged[0])
        timers[0][1]()
        self.assertEqual(solved, [True])
        self.assertNotIn("deep part (VizieR", logged[0])

    def test_kept_archive_with_a_failed_deep_part_is_kept(self):
        # Fable R1 M5
        app, logged, timers, _solved = _app()
        app._catalog_late("Gaia DR4", {"arrived": True, "seconds": 70, "cached": False, "esa_cached": True,
                                       "halves": ["esa", "deep"], "esa_arrived": True, "esa_n": 10, "n_gspc": 8,
                                       "error": "VizieR did not answer"}, True)
        self.assertIn("did not finish: VizieR did not answer). Kept for this field; they are put to use now",
                      logged[0])
        self.assertNotIn("could not be saved", logged[0])
        self.assertEqual(timers[0][0], 200)

    def test_not_kept_is_asked_again_by_itself(self):
        app, logged, timers, _solved = _app()
        app._catalog_late("Gaia DR4", {"arrived": True, "seconds": 60, "cached": None, "halves": ["esa"],
                                       "esa_arrived": True, "esa_n": 1232, "n_gspc": 966,
                                       "esa_not_kept": "The read operation timed out"}, True)
        self.assertIn("It could not be kept for this field (The read operation timed out)", logged[0])
        self.assertIn("asked again by itself", logged[0])
        self.assertEqual(timers[0][0], App.CATALOG_RETRY_S[0] * 1000)

    def test_no_answer_while_held_solves_again_after_the_hold(self):
        # Fable R1 M3
        app, logged, timers, _solved = _app()
        with mock.patch.object(clearv_app.core, "gaia_archive_held", return_value=300.0):
            app._catalog_late("Gaia DR4", {"arrived": False, "seconds": 150, "halves": ["esa"], "esa_arrived": False,
                                           "esa_error": "the Gaia ESA archive did not answer in 150 s"}, True)
        self.assertIn("still did not answer (the Gaia ESA archive did not answer in 150 s", logged[0])
        self.assertIn("Gaia stays Gaia DR3 from VizieR for now, with V from G. The image is solved again by itself "
                      "in about 5 min, when the archive is asked again.", logged[0])
        self.assertEqual(timers[0][0], 305_000)
        self.assertNotIn("next solve", logged[0])

    def test_one_pending_solve_per_image(self):
        # Fable R2 N1: two late reports for one image start one solve; so do two hold-end schedules
        app, logged, timers, solved = _app()
        for _ in range(2):
            app._catalog_late("Gaia DR4", {"arrived": True, "seconds": 52, "esa_cached": True, "halves": ["esa"],
                                           "esa_arrived": True, "esa_n": 5, "n_gspc": 3}, True)
        self.assertEqual(len(timers), 1)
        timers.pop()[1]()
        self.assertEqual(solved, [True])
        app._late_apply()                       # a new late answer after that solve started: one more solve
        self.assertEqual(len(timers), 1)
        timers.pop()
        with mock.patch.object(clearv_app.core, "gaia_archive_held", return_value=300.0):
            for _ in range(2):
                app._catalog_late("Gaia DR4", {"arrived": False, "seconds": 150, "halves": ["esa"],
                                               "esa_arrived": False, "esa_error": "x"}, True)
        self.assertEqual([ms for ms, _fn in timers], [305_000])
        self.assertIn("solved again by itself in about 5 min", logged[-1])

    def test_hold_end_solves_are_counted_with_the_retries(self):
        app, logged, timers, _solved = _app()
        app._cat_retry = {"key": app._late_key(), "n": len(App.CATALOG_RETRY_S), "pending": None}
        with mock.patch.object(clearv_app.core, "gaia_archive_held", return_value=300.0):
            app._catalog_late("Gaia DR4", {"arrived": False, "seconds": 150, "halves": ["esa"],
                                           "esa_arrived": False, "esa_error": "x"}, True)
        self.assertEqual(timers, [])
        self.assertIn("It is asked again at the next solve.", logged[0])

    def test_an_earlier_solves_ask_is_worded_as_such(self):
        app, logged, _timers, _solved = _app()
        app._catalog_late("Gaia DR4", {"arrived": True, "seconds": 20, "esa_cached": True, "halves": ["esa"],
                                       "esa_arrived": True, "esa_n": 5, "n_gspc": 3, "esa_earlier": True}, True)
        self.assertIn("answered after the solve, 20 s into this solve (the ask was an earlier solve's)", logged[0])

    def test_help_patterns_do_not_catch_other_lines(self):
        # Fable R2 N2: the #143 rows match their own lines only
        import json
        import findings
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        rows = json.load(open(os.path.join(here, "message_help.json"), encoding="utf-8"))["rows"]
        marks = ("Gaia DR4 (the ESA archive)", "the ESA archive part:", "has not answered yet", "earlier ask",
                 "Gaia DR3 used for now")
        own = [r for r in rows if any(m in str(r.get("patterns")) for m in marks)]
        self.assertTrue(own)
        for line in ("Gaia: the deep VizieR part did not answer (x); stars fainter than G 17.0 have no Gaia magnitude "
                     "for now. It is asked again by itself in about 45 s; its stars are added then, with nothing to "
                     "press.",
                     "AAVSO sequence did not answer (HTTP 502). It is asked again by itself in about 45 s; its stars "
                     "are added then, with nothing to press.",
                     "VSX did not answer (timeout). It is asked again by itself in about 2 min."):
            self.assertEqual(findings.match_hint(line, own), "", line)
        for line in ("Gaia DR4 (the ESA archive) still did not answer (x, 150 s after it was asked); Gaia stays Gaia DR3 "
                     "from VizieR for now, with V from G. It is asked again by itself in about 45 s.",
                     "Gaia DR4 (the ESA archive) still did not answer (x, 150 s after it was asked); Gaia stays Gaia DR3 "
                     "from VizieR for now, with V from G. It is asked again at the next solve.",
                     "Gaia DR4 (the ESA archive) answered after the solve, 20 s into this solve (the ask was an earlier "
                     "solve's): 5 stars, 3 of them with Gaia's own V. Kept for this field; they are put to use now, by "
                     "themselves."):
            self.assertTrue(findings.match_hint(line, own), line)   # Fable R3 n3

    def test_no_answer_not_held_is_asked_again_by_itself(self):
        app, logged, timers, _solved = _app()
        with mock.patch.object(clearv_app.core, "gaia_archive_held", return_value=0.0):
            app._catalog_late("Gaia DR4", {"arrived": False, "seconds": 150, "halves": ["esa"], "esa_arrived": False,
                                           "esa_error": "x"}, True)
        self.assertIn("asked again by itself", logged[0])
        self.assertEqual(timers[0][0], App.CATALOG_RETRY_S[0] * 1000)

    def test_no_archive_but_a_kept_deep_part_is_used(self):
        app, logged, timers, _solved = _app()
        with mock.patch.object(clearv_app.core, "gaia_archive_held", return_value=300.0):
            app._catalog_late("Gaia DR4", {"arrived": True, "seconds": 70, "cached": False, "deep_cached": True,
                                           "halves": ["esa", "deep"], "esa_arrived": False, "esa_error": "x"}, True)
        self.assertIn("The deep part (VizieR's Gaia DR3) did arrive late; it is put to use now, by itself.", logged[0])
        self.assertEqual([ms for ms, _fn in timers], [305_000, 200])

    def test_other_lights(self):
        app, logged, timers, _solved = _app()
        app._catalog_late("Gaia DR4", {"arrived": True, "seconds": 52, "esa_cached": True, "halves": ["esa"],
                                       "esa_arrived": True, "esa_n": 5, "n_gspc": 3}, False)
        self.assertIn("they are used when that field is solved again.", logged[0])
        self.assertEqual(timers, [])

    def test_cache_off(self):
        # Fable R1 m5
        app, logged, timers, _solved = _app()
        app._catalog_late("Gaia DR4", {"arrived": True, "seconds": 52, "halves": ["esa"], "esa_arrived": True,
                                       "esa_n": 5, "n_gspc": 3, "no_cache": True, "cached": None}, True)
        self.assertIn("The catalog cache is off (SHOBS_P_NO_CATALOG_CACHE), so it cannot be put to use", logged[0])
        self.assertEqual(timers, [])

    def test_times_line_says_for_now(self):
        info = {"times": {"Gaia DR4": 43.5}, "gaia": {"release": "DR3", "esa_wait": "x",
                                                      "fallback": "Gaia DR4 has not answered yet after 43 s"}}
        text = App._catalog_times_text(info, {"Gaia DR4": [{}] * 10}, {}, ["Gaia DR4"])
        self.assertIn("Gaia DR3 used for now in place of Gaia DR4", text)
        info["gaia"].pop("esa_wait")
        self.assertIn("Gaia DR3 used tonight in place of Gaia DR4",
                      App._catalog_times_text(info, {"Gaia DR4": [{}] * 10}, {}, ["Gaia DR4"]))

    def test_still_running_is_not_did_not_answer(self):
        # Fable R1 S1: the solve's halves lines say nothing and start no retry while the archive half is still out
        app, logged, timers, _solved = _app()
        app._log_gaia_halves({"esa": "still running", "deep": "ok", "esa_wait": "x"}, {})
        self.assertEqual(logged, [])
        self.assertEqual(timers, [])
        # (a real failure is still said, with its retry)
        with mock.patch.object(clearv_app.core, "gaia_archive_held", return_value=0.0):
            app._log_gaia_halves({"esa": "HTTP 500", "deep": "ok"}, {})
        self.assertIn("GSPC part did not answer (HTTP 500)", logged[0])
        self.assertEqual(len(timers), 1)



class TestSiteLonCopy(unittest.TestCase):
    """d875cfa (+ Fable R2 N4 / nits): a worker reads the job's Longitude copy; the window's thread too while the job
    runs; the copy never stops a job from starting and ends with the job."""

    def _fake(self, lon="-81.9", busy=False, snap=None):
        return types.SimpleNamespace(lon=_Var(lon), busy=busy, _site_lon_job=snap)

    def test_live_on_the_windows_thread_when_idle(self):
        self.assertEqual(App._site_lon_deg(self._fake(snap=10.0)), -81.9)

    def test_copy_on_the_windows_thread_while_busy(self):
        self.assertEqual(App._site_lon_deg(self._fake(busy=True, snap=10.0)), 10.0)

    def test_copy_on_a_worker(self):
        fake, out = self._fake(snap=10.0), []

        def boom():
            raise RuntimeError("main thread is not in main loop")
        fake.lon = types.SimpleNamespace(get=boom)
        t = threading.Thread(target=lambda: out.append(App._site_lon_deg(fake)))
        t.start()
        t.join(5)
        self.assertEqual(out, [10.0])

    def test_photometry_done_step_uses_the_runs_copy(self):
        # Fable R3 n1: the done-step runs after the lock is released (and the job's copy cleared): it uses the
        # run's Longitude, and the copy ends with it
        seen = []
        fake = self._fake(lon="-81.9", snap=10.0)
        fake._end_job = lambda defer_close=False: setattr(fake, "_site_lon_job", None) or setattr(fake, "busy",
                                                                                                    False)
        fake._photometry_done_steps = lambda *a, **k: seen.append(App._site_lon_deg(fake))
        App._photometry_done(fake, [], "green")
        self.assertEqual(seen, [10.0])
        self.assertIsNone(fake._site_lon_done)
        self.assertEqual(App._site_lon_deg(fake), -81.9)

    def test_snapshot_guarded_and_cleared(self):
        import inspect
        start = inspect.getsource(App._start_job)
        self.assertIn("self._site_lon_job = self._site_lon_deg()", start)
        self.assertIn("except Exception:\n            self._site_lon_job = None", start)
        self.assertIn("self._site_lon_job = None", inspect.getsource(App._end_job))


if __name__ == "__main__":
    unittest.main()
