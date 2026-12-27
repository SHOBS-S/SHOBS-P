"""2.4.0, 27 Dec 2026 (John): no tracking of what was uploaded. The Open buttons only open their page."""
from __future__ import annotations

import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import clearv_app as ca  # noqa: E402
import transit_ui as tui  # noqa: E402


class _Var:
    def __init__(self):
        self.text = ""

    def set(self, text):
        self.text = text


def fake(beta=""):
    """The few things the Open buttons need of the app (no window)."""
    app = types.SimpleNamespace(beta_why=beta, status=_Var(), opened=[], busy=False,
                                reports_sent={"JD1": [{"to": "webobs"}]})
    app.open_link = lambda url, what="": bool(app.opened.append(url)) or True
    app._beta_no_upload = types.MethodType(ca.App._beta_no_upload, app)
    return app


class TestNoSentTracking(unittest.TestCase):
    def test_open_buttons_only_open_the_page(self):
        app = fake()
        with mock.patch.object(ca.messagebox, "askyesno", side_effect=AssertionError("no question")):
            ca.App.open_webobs(app)
            ca.App.open_exoclock(app)
            tui.TransitPage.open_aavso_exoplanet(types.SimpleNamespace(app=app))
            app._status_offer = ("Saved x", ca.core.AAVSO_WEBOBS_URL)
            ca.App._open_status_link(app)
        self.assertEqual(app.opened, [ca.core.AAVSO_WEBOBS_URL, ca.EXOCLOCK_UPLOAD_URL, ca.core.AAVSO_EXOPLANET_URL,
                                      ca.core.AAVSO_WEBOBS_URL])
        self.assertEqual(app.reports_sent, {"JD1": [{"to": "webobs"}]}, "an old series' marks are left as they are")

    def test_a_beta_opens_no_upload_page(self):
        app = fake("a beta")
        ca.App.open_webobs(app)
        ca.App.open_exoclock(app)
        tui.TransitPage.open_aavso_exoplanet(types.SimpleNamespace(app=app))
        app._status_offer = ("Saved x", ca.core.AAVSO_WEBOBS_URL)
        ca.App._open_status_link(app)
        self.assertEqual(app.opened, [])
        self.assertEqual(app.status.text, "a beta")

    def test_no_sent_column_and_nothing_left_that_marks(self):
        self.assertNotIn("sent", [c for c, _label, _w in ca.App.SUMMARY_COLUMNS])
        for name in ("_mark_sent", "_upload_check", "_sent_text", "unmark_sent", "_note_report", "UPLOAD_PAGES"):
            self.assertFalse(hasattr(ca.App, name), name)


if __name__ == "__main__":
    unittest.main()
