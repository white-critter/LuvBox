"""What a save says when X sends a page the engine cannot get ready with, and what it makes of X's own error texts."""

import logging
import os
import tempfile
import unittest
from unittest.mock import patch

import requests

from tests import app_data_isolation  # noqa: F401  (never this PC's real app data)
try:
    from . import test_core as support
except ImportError:
    import test_core as support
from luvbox.core import _GalleryLogHandler


SITE_CHANGED = ("X가 평소와 다른 화면을 보내 목록을 읽지 못했습니다. "
                "잠시 뒤 다시 해 보고, 계속되면 LuvBox를 새 버전으로 업데이트해 주세요.")
NOT_FOUND = "계정 또는 미디어를 찾지 못했습니다"
RECONNECT = "X 로그인이 만료됐습니다. ‘X 연결’에서 다시 연결해 주세요."
# The four things the engine reads from X's page before its first request, as it names them.
PREPARATION = ("Failed to extract 'twitter-site-verification' key",
               "Failed to extract 'ondemand.s.…a.js' key",
               "Failed to extract KEY_BYTE indices",
               "Failed to extract animation frame data")
SCRIPT_NOT_FOUND = ("HttpError: '404 Not Found' for "
                    "'https://abs.twimg.com/responsive-web/client-web/ondemand.s.Nonea.js'")
# X's page as the PC got it on 2026-12-20: the site key and the four frames, no script list.
PAGE_WITHOUT_SCRIPT_LIST = (
    '<html><head><meta name="twitter-site-verification" content="QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVo0NTY3ODkwMTIzNDU2Nzg5"/>'
    "</head><body>" + "".join(f'<svg id="loading-x-anim-{index}"><g><path d="M0 0"/><path d="M1 1 C 2 3 4 5 6 7"/></g></svg>'
                              for index in range(4)) + "</body></html>")


def record(name, level, text, *arguments):
    return logging.LogRecord(name, level, __file__, 1, text, arguments, None)


def reply(url, status=200, reason="OK", body=""):
    result = requests.Response()
    result.status_code = status
    result.reason = reason
    result.url = url
    result._content = body.encode("utf-8")
    result._content_consumed = True
    result.headers["Content-Type"] = "text/html; charset=utf-8"
    return result


class PreparationMessageTests(unittest.TestCase):
    def handler(self):
        events = []
        return _GalleryLogHandler(events.append), events

    def test_each_preparation_failure_is_told_as_a_changed_page(self):
        for text in PREPARATION:
            with self.subTest(text=text):
                handler, events = self.handler()
                handler.emit(record("twitter", logging.ERROR, text))
                self.assertEqual(handler.last_error, SITE_CHANGED)
                self.assertEqual([event["message"] for event in events], [SITE_CHANGED])
                # Every post would fail the same way: the run ends, also a retry of chosen files.
                self.assertTrue(handler.fatal)
                self.assertEqual(handler.auth_state, "")
                self.assertFalse(handler.rate_limited)

    def test_the_request_that_fails_next_is_not_blamed_on_the_account(self):
        # The order of 2026-12-20: no script list on the page, then "not found" for the script.
        handler, events = self.handler()
        handler.emit(record("twitter", logging.ERROR, PREPARATION[1]))
        handler.emit(record("twitter", logging.ERROR, SCRIPT_NOT_FOUND))
        handler.emit(record("twitter", logging.ERROR, "An unexpected error occurred: IndexError - list index out of range."))
        self.assertEqual(handler.last_error, SITE_CHANGED)
        messages = [event["message"] for event in events]
        self.assertEqual(messages, [SITE_CHANGED])
        self.assertFalse(any(NOT_FOUND in message for message in messages))

    def test_it_ends_a_retry_of_chosen_files_too(self):
        handler, events = self.handler()
        handler.per_tweet = True
        handler.emit(record("twitter", logging.ERROR, PREPARATION[0]))
        self.assertTrue(handler.fatal)
        self.assertEqual(handler.last_error, SITE_CHANGED)
        self.assertEqual([event["message"] for event in events], [SITE_CHANGED])

    def test_a_login_page_keeps_its_own_message(self):
        # X sends a signed-out session to its login page; the page then has none of the four things.
        handler, events = self.handler()
        handler.emit(record("twitter", logging.WARNING, "HTTP redirect to login page (%s)", "https://x.com/i/flow/login"))
        handler.emit(record("twitter", logging.WARNING, "Update your login session cookies!"))
        for text in PREPARATION:
            handler.emit(record("twitter", logging.ERROR, text))
        handler.emit(record("twitter", logging.ERROR, SCRIPT_NOT_FOUND))
        self.assertEqual(handler.last_error, RECONNECT)
        self.assertTrue(handler.fatal)
        # And only that one is shown: the changed-page line would send the person the wrong way.
        self.assertEqual([event["message"] for event in events], [RECONNECT])

    def test_a_cause_that_ends_the_run_is_still_told_after_it(self):
        handler, events = self.handler()
        handler.emit(record("twitter", logging.ERROR, PREPARATION[1]))
        handler.emit(record("twitter", logging.ERROR, "HttpError: '429 Too Many Requests' for 'https://x.com/i/jf/'"))
        self.assertIn("요청 한도", handler.last_error)
        self.assertEqual(len(events), 2)

    def test_other_extraction_failures_are_not_a_changed_page(self):
        # Only the engine's own four lines: another logger's, or a post's, stays what it was.
        for name, text in (("download", PREPARATION[0]),
                           ("twitter", "u123: Failed to extract extended user data"),
                           ("twitter", "Failed to extract something else")):
            with self.subTest(name=name, text=text):
                handler, _events = self.handler()
                handler.emit(record(name, logging.ERROR, text))
                self.assertNotEqual(handler.last_error, SITE_CHANGED)
                self.assertFalse(handler.fatal)


class ErrorTextEchoTests(unittest.TestCase):
    """Since 1.32.2x the engine repeats every error text of an X reply as a warning, also for
    replies it then goes on with. Those lines are no diagnosis: what a reply means is told by
    the request protection, or by the error the engine raises for it."""

    def handler(self):
        events = []
        return _GalleryLogHandler(events.append), events

    def test_an_echoed_error_text_changes_nothing(self):
        for text in ("Authorization: Denied by access control: Missing TwitterUserNotSuspended",
                     "Rate limit exceeded", "Could not authenticate you", "Dependency: Unspecified",
                     "_Missing: No status found with that ID.", "permission denied"):
            with self.subTest(text=text):
                handler, events = self.handler()
                handler.emit(record("twitter", logging.WARNING, "'%s'", text))
                self.assertEqual(events, [])
                self.assertEqual(handler.last_error, "")
                self.assertFalse(handler.fatal)
                self.assertFalse(handler.rate_limited)
                self.assertEqual(handler.auth_state, "")

    def test_the_error_raised_for_such_a_reply_is_still_told(self):
        handler, _events = self.handler()
        handler.emit(record("twitter", logging.WARNING, "'%s'", "Could not authenticate you"))
        handler.emit(record("twitter", logging.ERROR, "AbortExtraction: 'Could not authenticate you'"))
        self.assertEqual(handler.last_error, RECONNECT)
        self.assertTrue(handler.fatal)

    def test_post_notices_in_quotes_are_still_shown(self):
        # A withheld post's text ends with its id; an age-restricted notice is in double quotes.
        handler, events = self.handler()
        handler.emit(record("twitter", logging.WARNING, "'%s' (%s)", "Withheld in: KR", "1840412345"))
        handler.emit(record("twitter", logging.WARNING, '"%s"', "Age-restricted adult content. This content might not be appropriate"))
        self.assertEqual([event["message"] for event in events],
                         ["국가·지역 제한 등으로 볼 수 없는 게시물은 건너뜁니다.",
                          "연령 제한 게시물은 X 계정의 민감한 콘텐츠 설정에 따라 보이지 않을 수 있습니다."])

    def test_a_quoted_line_of_another_logger_or_level_is_read_as_before(self):
        handler, events = self.handler()
        handler.emit(record("download", logging.WARNING, "'%s'", "permission denied"))
        self.assertEqual(len(events), 1)
        self.assertTrue(handler.fatal)
        handler, events = self.handler()
        handler.emit(record("twitter", logging.ERROR, "'%s'", "Unavailable"))
        self.assertEqual(len(events), 1)


class PreparationWorkerTests(unittest.TestCase):
    """The engine's own preparation, through a real save job, on the page of 2026-12-20."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="luvbox-engine-ready-")
        self.addCleanup(temporary.cleanup)
        environment = patch.dict(os.environ, {"LOCALAPPDATA": temporary.name})
        environment.start()
        self.addCleanup(environment.stop)
        self.fixture = support.CoreTests(methodName="runTest")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.addCleanup(self.fixture.tearDown)

    def save(self, answer):
        asked = []

        def send(_session, request, **_arguments):
            asked.append(request.url)
            return answer(request.url)

        def prepare(extractor, _row):
            # The stand-in for the likes list has no site address of its own.
            extractor.root = "https://x.com"
            extractor.utils("transaction_id").ClientTransaction().initialize(extractor)

        with patch("requests.Session.send", autospec=True, side_effect=send), \
                patch("luvbox.protection.API_INTERVAL", 0.0), patch("luvbox.core.API_INTERVAL", 0.0):
            code, events = self.fixture.worker([("100", 1, "photo", "alice")], before_row=prepare)
        return code, events, asked

    def test_a_page_without_the_script_list_ends_the_save_with_the_changed_page_message(self):
        def answer(url):
            if url.startswith("https://abs.twimg.com/"):
                return reply(url, 404, "Not Found")
            return reply(url, body=PAGE_WITHOUT_SCRIPT_LIST)

        code, events, asked = self.save(answer)
        self.assertNotEqual(code, 0)
        self.assertEqual(events[-1]["status"], "error")
        self.assertEqual(events[-1]["message"], SITE_CHANGED)
        messages = [event["message"] for event in events if event["type"] == "log"]
        self.assertIn(SITE_CHANGED, messages)
        self.assertFalse(any(NOT_FOUND in message for message in messages), messages)
        # Nothing about the account: its connection is not touched.
        self.assertNotIn("auth_state", events[-1])
        self.assertNotIn("error_kind", events[-1])
        # The page it reads is the one that still carries the list for everyone.
        self.assertEqual(asked[0], "https://x.com/i/jf/")
        self.assertEqual(self.fixture.runs()[-1]["status"], "error")


if __name__ == "__main__":
    unittest.main()
