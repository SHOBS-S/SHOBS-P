"""2.3.5: the labelled-button questions (clearv_app.ask_choice) never wait for a click under test.

Many tests stand messagebox.askyesno in with a mock to answer SHOBS-P's questions. Several of those questions now use
ask_choice (buttons that say what they do, with the safe one as the default), which opens a real window and would
wait forever. This stand-in answers them the way the tests already answer: when the test has mocked askyesno, its
Yes picks the first non-safe button (the old Yes) and its No the safe one; otherwise the safe button, as Enter or
Escape would."""
import os
from unittest import mock

import pytest


@pytest.fixture(autouse=True, scope="session")
def _ask_choice_without_a_window():
    try:
        import clearv_app as ca
    except Exception:
        yield
        return

    def answer(parent, title, message, choices, safe, cancel=None):
        ask = ca.messagebox.askyesno
        if isinstance(ask, mock.Mock):
            if ask(title, message):
                return next((v for v, _t in choices if v != safe), safe)
        return safe

    with mock.patch.object(ca, "ask_choice", answer):
        yield


@pytest.fixture(autouse=True, scope="session")
def _settings_file_of_its_own(tmp_path_factory):
    """2.4.0 step 6c: the tests never read or write the user's own ~/.shobs_p_settings.json. A test that set the
    Mount to alt-az saved it there, and every later App (in this run, or the next) started alt-az, which failed two
    drift tests run on their own (and would change a tester's real settings)."""
    try:
        import clearv_app as ca
    except Exception:
        yield
        return
    path = str(tmp_path_factory.mktemp("settings") / ".shobs_p_settings.json")
    with mock.patch.object(ca, "SETTINGS_FILE", path):
        yield


@pytest.fixture(autouse=True)
def _settings_start_fresh(_settings_file_of_its_own):
    """step 6c: and what one test saved (an alt-az Mount) does not reach the next test's new App."""
    yield
    try:
        import clearv_app as ca
        path = ca.SETTINGS_FILE
        if os.path.exists(path) and os.path.basename(os.path.dirname(path)).startswith("settings"):
            os.remove(path)   # only the session's own temp file (a test's own patched file is left to it)
    except Exception:
        pass


@pytest.fixture(autouse=True, scope="session")
def _aperture_question_without_a_window():
    """2.4.0 fit-in F4 (m143): the telescope aperture question is a box with a number field now, which would wait
    for a key under test. Answered as the tests already answer the old Yes/No: a mocked askyesno's Yes confirms the
    value shown, its No (or no mock) is Cancel. A test of the box itself patches App._ask_aperture_mm on its own."""
    try:
        import clearv_app as ca
    except Exception:
        yield
        return

    def answer(self, text, cur):
        ask = ca.messagebox.askyesno
        if isinstance(ask, mock.Mock):
            return float(cur) if ask(ca.APP_TITLE, text) else None
        return None

    with mock.patch.object(ca.App, "_ask_aperture_mm", answer):
        yield


@pytest.fixture(autouse=True, scope="session")
def _load_series_in_line():
    """2.4.0 fit-in F4 (#100 item 4): Load series reads the file and searches the period on a worker thread. The
    tests call load_series() and look at the result on the next line, so they run the same steps in line (the
    threaded path has its own test, which switches this off)."""
    try:
        import clearv_app as ca
    except Exception:
        yield
        return
    with mock.patch.object(ca.App, "SERIES_SYNC", True):
        yield


@pytest.fixture(autouse=True, scope="session")
def _ask_night_without_a_window():
    """2.4.0 fit-in F4 (m456, m482): the night chooser of Planet transits… / Transmission loss… is a real window
    and would wait for a click; under test it answers Cancel unless a test stands its own answer in."""
    try:
        import clearv_app as ca
    except Exception:
        yield
        return
    with mock.patch.object(ca, "ask_night", lambda *a, **k: None):
        yield


@pytest.fixture(autouse=True)
def _no_real_shobs_data_library(tmp_path_factory, monkeypatch):
    """Combined 9b+data review N3: no test reads the real SHOBS-DATA library (~/.shobs) on a PC that has one;
    tests that need a library set SHOBS_DATA_HOME themselves (their own value wins)."""
    import os
    if not os.environ.get("SHOBS_DATA_HOME"):
        monkeypatch.setenv("SHOBS_DATA_HOME", str(tmp_path_factory.mktemp("no_shobs_data")))
    try:
        import shobs_data_link
        shobs_data_link.forget_library()
    except Exception:
        pass
    yield
    try:
        import shobs_data_link
        shobs_data_link.forget_library()
    except Exception:
        pass


@pytest.fixture(autouse=True)
def _gaia_release_back_to_dr4():
    """2.4.0 step 9b (review S6): the Gaia release is module state (a loaded pre-9b series sets DR3); every test
    starts, and leaves the next one, at DR4, also when its own asserts fail."""
    def reset():
        try:
            import photometry_core as core
            core.set_gaia_release("DR4")
            core._GAIA_BUSY_UNTIL[0] = 0.0   # 9b regression (Fable S2): a 429 in one test never holds the next
            core._GAIA_BUSY_LAST[0] = -1e9
            core._GAIA_HELD_WHY[0] = "busy"   # P240-9: a time-out hold's words never reach the next test
        except Exception:
            pass
    reset()
    yield
    reset()


@pytest.fixture(autouse=True, scope="session")
def _a_saved_site():
    """Fable review S-6 (John, 6 Dec 2026): Run photometry is grayed until the Site box has a latitude and longitude
    (or Site unknown is ticked). A real user has a site saved; a test App starts from empty settings, so every App
    made here gets one, as the user's saved site would fill it. Tests of the site rule clear the boxes themselves."""
    try:
        import clearv_app as ca
    except Exception:
        yield
        return
    orig = ca.App.__init__

    def init(self, *a, **k):
        orig(self, *a, **k)
        try:
            if not self.lat.get().strip() and not self.lon.get().strip():
                self.lat.set("35.37")
                self.lon.set("-81.96")
        except Exception:
            pass

    with mock.patch.object(ca.App, "__init__", init):
        yield


@pytest.fixture(autouse=True)
def _no_real_gaia_extra_post(monkeypatch):
    """2.4.0 Fable G-2/G-10: the gate's second question (binaries, instrumental signal) is a POST to the ESA archive.
    Tests that mock _http_get for the details would otherwise send it for real; here it answers 'not reachable' (the
    gate then judges by class and spread alone). A test that wants an answer patches _http_post itself."""
    try:
        import photometry_core as core
    except Exception:
        return

    def no_post(url, data, timeout=None):
        raise OSError("no network in the tests")
    monkeypatch.setattr(core, "_http_post", no_post)


@pytest.fixture(autouse=True)
def _dr3_gspc_store_of_its_own(tmp_path, monkeypatch):
    """2.4.0 #144: the DR3 synthetic-magnitude store (kept by DR4 source id) starts empty in each test and is never
    the user's own."""
    import photometry_core as core
    monkeypatch.setattr(core, "CATALOG_CACHE_DIR", str(tmp_path / "catalogs"))
    core._DR3_GSPC_MEMO.clear()
    yield
    core._DR3_GSPC_MEMO.clear()
